import hashlib
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from apps.ctf.engine import ATTEMPT_LIMIT, POINTS, Game, GameError


def challenge_fixture():
    difficulties = list(POINTS)
    return [
        {
            "machine_id": f"M{number:02d}",
            "title": "Fixture review",
            "difficulty": difficulties[(number - 1) % len(difficulties)],
            "category": "Records",
            "brief": "Review the fictional records.",
            "objective": "Arrange the records by the stated workflow.",
            "evidence": [
                {"title": "Incoming", "columns": ["Stage"], "rows": [["hidden-first", "Intake"], ["hidden-third", "Review"]]},
                {"title": "Outgoing", "columns": ["Stage"], "rows": [["hidden-second", "Dispatch"], ["hidden-extra", "Receipt"]]},
            ],
            "answer": ["hidden-first", "hidden-second", "hidden-third"][:min(number, 3)],
            "hint": "Check the intake before dispatch.",
            "explanation": "The original register establishes each stage.",
        }
        for number in range(1, 45)
    ]


class CTFEngineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.state = self.root / "game.sqlite3"
        self.catalog = self.root / "catalog.json"
        self.fixture = challenge_fixture()
        self.save_catalog()
        self.game = Game(self.state, catalog_path=self.catalog)

    def save_catalog(self):
        self.catalog.write_text(json.dumps(self.fixture), encoding="utf-8")

    def flag(self, machine_id):
        case = self.game.public_case(machine_id)
        first, second = case["evidence"]
        ordered = [first["rows"][0][0], second["rows"][0][0], first["rows"][1][0]]
        return "VA{" + machine_id + ":" + "-".join(ordered[:case["required_references"]]) + "}"

    def test_public_views_hide_private_fields_and_join_manifest(self):
        rows = self.game.public_catalog()
        self.assertEqual(len(rows), 44)
        self.assertEqual((rows[0]["service"], rows[0]["base_url"]), ("ledger", "http://127.0.0.1:18001"))
        self.assertEqual(rows[-1]["machine_id"], "M44")
        detail = self.game.public_case("M03")
        self.assertEqual((detail["required_references"], detail["points"]), (3, 350))
        self.assertEqual(detail["evidence"][0]["columns"], ["Reference", "Stage"])
        refs = [row[0] for table in detail["evidence"] for row in table["rows"]]
        self.assertEqual(len(set(refs)), 4)
        for ref in refs:
            self.assertRegex(ref, r"^[A-Z2-7]{6}$")
        for key in ("answer", "flag", "hint", "explanation"):
            self.assertNotIn(key, detail)
            self.assertNotIn(key, rows[0])
        self.assertNotIn("hidden-first", json.dumps(detail))
        self.assertNotIn("Check the intake", json.dumps(detail))

    def test_ordered_answer_hint_and_replay_award(self):
        token, player = self.game.register("Pine Desk")
        self.assertEqual(player, {"display_name": "Pine Desk", "score": 0, "solved": 0})
        answer = self.flag("M02")
        refs = answer.split(":")[1][:-1].split("-")
        incorrect = self.game.submit("M02", token, "VA{M02:" + "-".join(reversed(refs)) + "}")
        self.assertEqual((incorrect["correct"], incorrect["attempts"], incorrect["awarded"]), (False, 1, 0))
        hint = self.game.use_hint("M02", token)
        self.assertEqual(hint["points"], 150)
        self.assertEqual(self.game.use_hint("M02", token), hint)
        self.assertEqual(self.game.public_case("M02", token)["hint"], hint["hint"])
        self.assertNotIn("hint", self.game.public_case("M02"))
        correct = self.game.submit("M02", token, answer)
        self.assertEqual((correct["correct"], correct["attempts"], correct["awarded"]), (True, 1, 150))
        self.assertIn("explanation", correct)
        self.assertEqual(self.game.submit("M02", token, answer)["awarded"], 0)
        self.assertTrue(self.game.public_catalog(token)[1]["solved"])
        self.assertFalse(self.game.public_case("M02")["solved"])
        with self.assertRaises(GameError) as error:
            self.game.use_hint("M02", token)
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(self.game.player(token), {"display_name": "Pine Desk", "score": 150, "solved": 1})
        saved = self.state.read_bytes()
        self.assertNotIn(answer.encode(), saved)
        self.assertNotIn(token.encode(), saved)
        self.assertNotIn(b"hidden-first", saved)
        with sqlite3.connect(self.state) as db:
            self.assertEqual(db.execute("SELECT token_digest FROM players").fetchone()[0], hashlib.sha256(token.encode()).hexdigest())

    def test_concurrent_submissions_award_once_and_bound_misses(self):
        token, _ = self.game.register("Moss Desk")
        answer = self.flag("M01")
        with ThreadPoolExecutor(max_workers=8) as pool:
            awards = list(pool.map(lambda _: self.game.submit("M01", token, answer)["awarded"], range(12)))
        self.assertEqual(sorted(awards), [0] * 11 + [100])
        self.assertEqual(self.game.player(token)["solved"], 1)

        def attempt(_):
            try:
                return self.game.submit("M02", token, answer)["attempts"]
            except GameError as error:
                return error.status

        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(attempt, range(ATTEMPT_LIMIT + 4)))
        self.assertEqual(sorted(outcomes), list(range(1, ATTEMPT_LIMIT + 1)) + [429] * 4)
        with self.assertRaises(GameError) as error:
            self.game.submit("M02", token, self.flag("M02"))
        self.assertEqual(error.exception.status, 429)

    def test_sessions_and_references_persist_with_one_event_database(self):
        token, _ = self.game.register("Stone Desk")
        self.game.submit("M01", token, self.flag("M01"))
        original = self.game.public_case("M01")["evidence"]
        reopened = Game(self.state, catalog_path=self.catalog)
        self.assertEqual(reopened.public_case("M01")["evidence"], original)
        self.assertEqual(reopened.player(token)["score"], 100)
        new_event = Game(self.root / "new.sqlite3", catalog_path=self.catalog)
        self.assertNotEqual(new_event.public_case("M01")["evidence"], original)
        self.assertIsNone(new_event.player(token))
        self.fixture[0]["objective"] = "A different event rule."
        self.save_catalog()
        with self.assertRaisesRegex(ValueError, "catalog changed"):
            Game(self.state, catalog_path=self.catalog)

    def test_authentication_errors_and_leaderboard_shape(self):
        first, _ = self.game.register("Zeta")
        second, _ = self.game.register("Alpha")
        self.game.register("Bravo")
        for token in (first, second):
            self.game.submit("M01", token, self.flag("M01"))
        scores = self.game.leaderboard()
        self.assertEqual([(score["display_name"], score["rank"]) for score in scores], [("Alpha", 1), ("Zeta", 1), ("Bravo", 3)])
        self.assertEqual(set(scores[0]), {"display_name", "score", "solved", "rank"})
        for status, call in (
            (400, lambda: self.game.register("<b>test</b>")),
            (409, lambda: self.game.register("alpha")),
            (404, lambda: self.game.public_case("M99")),
            (401, lambda: self.game.use_hint("M02", "unknown")),
            (401, lambda: self.game.submit("M02", "unknown", "malformed")),
            (400, lambda: self.game.submit("M02", first, "malformed")),
        ):
            with self.subTest(status=status), self.assertRaises(GameError) as error:
                call()
            self.assertEqual(error.exception.status, status)
        self.assertEqual(self.game.public_case("M02", first)["attempts"], 0)

    def test_invalid_catalog_references_and_scope_fail_before_state_creation(self):
        bad_state = self.root / "invalid.sqlite3"
        for issue, replace in (
            ("M01.answer", lambda: self.fixture[0].update(answer=["missing-record"])),
            ("reference key", lambda: self.fixture[0]["evidence"][0]["rows"].append(["hidden-first", "Duplicate"])),
            ("exactly M01", lambda: self.fixture.pop()),
        ):
            self.fixture = challenge_fixture()
            replace()
            self.save_catalog()
            with self.subTest(issue=issue), self.assertRaisesRegex(ValueError, issue):
                Game(bad_state, catalog_path=self.catalog)
            self.assertFalse(bad_state.exists())
