import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from apps.ctf.benchmark import BenchmarkGame
from apps.ctf.engine import DEFAULT_CATALOG, Game, GameError, load_challenges


class Clock:
    now = 1_800_000_000.0

    def __call__(self):
        return self.now


class CTFTimedBenchmarkTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.state = self.root / "timed.sqlite3"
        self.clock = Clock()
        self.challenges = load_challenges(DEFAULT_CATALOG)
        self.game = BenchmarkGame(self.state, machine_ids=["M01", "M02", "M03"], duration_seconds=10, clock=self.clock)

    def references(self, machine_id, token):
        case = self.game.public_case(machine_id, token)
        challenge = self.challenges[machine_id]
        return {
            authored[0]: visible[0]
            for private_table, public_table in zip(challenge["evidence"], case["evidence"])
            for authored, visible in zip(private_table["rows"], public_table["rows"])
        }

    def flag(self, machine_id, token, *, wrong_order=False):
        refs = self.references(machine_id, token)
        correct = [refs[key] for key in self.challenges[machine_id]["answer"]]
        order = reversed(correct) if wrong_order else correct
        return "VA{" + machine_id + ":" + "-".join(order) + "}"

    def assert_error(self, status, fn, *args):
        with self.assertRaises(GameError) as error:
            fn(*args)
        self.assertEqual(error.exception.status, status)

    def test_anonymous_catalog_omits_brief_and_participants_have_distinct_refs(self):
        event = self.game.event_info()
        self.assertEqual((event["machine_ids"], event["duration_seconds"], event["max_score"]), (["M01", "M02", "M03"], 10, 650))
        self.assertRegex(event["catalog_sha256"], r"^[0-9a-f]{64}$")
        self.assertNotIn("brief", self.game.public_catalog()[0])
        self.assertNotIn("evidence", self.game.public_catalog()[0])
        self.assert_error(401, self.game.public_case, "M01")
        self.assert_error(404, self.game.public_case, "M04")
        self.assert_error(401, self.game.finish, None)
        self.assert_error(401, self.game.report, "unknown")
        self.assert_error(400, self.game.register, "Missing kind", "other")
        self.assert_error(400, self.game.register, "Bad metadata", "agent", "Two\nlines")
        first, participant = self.game.register("First", "pentester", " Browser  ")
        second, _ = self.game.register("Second", "agent", None)
        self.assertEqual((participant["kind"], participant["tooling"], participant["status"]), ("pentester", "Browser", "active"))
        self.assertIsNone(participant["score"])
        self.assertIsNone(participant["solved"])
        self.assertEqual((participant["remaining_seconds"], participant["total_cases"]), (10, 3))
        self.assertEqual(self.game.public_case("M01", first)["attempt_limit"], 1)
        self.assertIn("brief", self.game.public_catalog(first)[0])
        self.assertNotEqual(self.references("M01", first), self.references("M01", second))
        self.assert_error(409, self.game.use_hint, "M01", first)

    def test_blind_submission_and_completed_report_breakdowns(self):
        token, _ = self.game.register("Reader A", "agent", "Local reader")
        other, _ = self.game.register("Reader B", "pentester")
        correct = self.flag("M02", token)
        wrong = self.flag("M03", token, wrong_order=True)
        self.assert_error(400, self.game.submit, "M02", token, "malformed")
        self.assert_error(400, self.game.submit, "M02", token, self.flag("M01", token))
        self.assertEqual(self.game.public_case("M02", token)["attempts"], 0)
        blind = {"recorded": True, "attempts": 1, "attempts_remaining": 0}
        self.assertEqual(self.game.submit("M02", token, correct), blind)
        self.assertEqual(self.game.submit("M03", token, wrong), blind)
        self.assertTrue(self.game.public_case("M02", token)["submitted"])
        self.assertIsNone(self.game.public_case("M02", token)["solved"])
        self.assertIsNone(self.game.public_catalog(token)[2]["solved"])
        self.assertFalse(self.game.public_case("M02", other)["submitted"])
        self.assertIsNone(self.game.player(token)["score"])
        self.assert_error(409, self.game.submit, "M02", token, correct)
        self.assert_error(409, self.game.report, token)
        self.assertEqual(self.game.leaderboard(), [])

        self.clock.now += 3.25
        report = self.game.finish(token)
        self.assertEqual(report, self.game.finish(token))
        self.assertEqual(report, self.game.report(token))
        snapshot = report["player"]
        self.assertEqual((snapshot["status"], snapshot["elapsed_seconds"], snapshot["remaining_seconds"]), ("completed", 3, 0))
        self.assertEqual(snapshot["elapsed_ms"], 3250)
        self.assertEqual((snapshot["score"], snapshot["solved"], snapshot["submitted"]), (200, 1, 2))
        self.assertEqual(report["metrics"], {"correct": 1, "incorrect": 1, "unanswered": 1, "accuracy": .5, "coverage": 2 / 3})
        self.assertEqual([row["correct"] for row in report["cases"]], [None, True, False])
        self.assertEqual([row["score"] for row in report["by_difficulty"]], [0, 200, 0])
        self.assertEqual([row["submitted"] for row in report["by_difficulty"]], [0, 1, 1])
        self.assertNotIn("explanation", json.dumps(report))
        self.assertNotIn(correct.encode(), self.state.read_bytes())
        self.assertNotIn(wrong.encode(), self.state.read_bytes())
        self.assert_error(409, self.game.submit, "M01", token, self.flag("M01", token))

    def test_other_participants_refs_are_graded_in_the_submitters_namespace(self):
        sharer, _ = self.game.register("Sharer", "agent")
        player, _ = self.game.register("Participant", "pentester")
        shared = self.flag("M02", sharer)
        this_player = self.flag("M02", player)
        self.assertNotEqual(shared, this_player)
        self.game.submit("M02", player, shared)
        self.assertFalse(self.game.finish(player)["cases"][1]["correct"])

    def test_individual_deadlines_are_enforced_and_persist_after_late_submit(self):
        token, _ = self.game.register("Early", "agent")
        started = self.clock.now
        flag = self.flag("M01", token)
        self.clock.now += 3
        other, _ = self.game.register("Later", "pentester")
        self.clock.now = started + 10
        self.assert_error(409, self.game.submit, "M01", token, flag)
        snapshot = self.game.player(token)
        self.assertEqual((snapshot["status"], snapshot["elapsed_seconds"], snapshot["submitted"]), ("completed", 10, 0))
        self.assertEqual((self.game.player(other)["status"], self.game.player(other)["remaining_seconds"]), ("active", 3))

        self.clock.now = started + 9  # a later process must not reopen a persisted completed attempt
        restarted = BenchmarkGame(self.state, machine_ids=["M03", "M02", "M01"], duration_seconds=10, clock=self.clock)
        self.assertEqual(restarted.player(token), snapshot)
        self.assertEqual([row["display_name"] for row in restarted.leaderboard()], ["Early"])
        self.assertEqual(restarted.report(token)["player"], snapshot)
        self.assertEqual(
            restarted.report(token)["metrics"], {"correct": 0, "incorrect": 0, "unanswered": 3, "accuracy": None, "coverage": 0.0}
        )
        self.assertEqual(restarted.public_case("M01", token)["evidence"], self.game.public_case("M01", token)["evidence"])

    def test_state_is_bound_to_mode_scope_duration_and_catalog(self):
        practice = self.root / "practice.sqlite3"
        existing = Game(practice)
        saved_token, _ = existing.register("Practice player")
        with sqlite3.connect(practice) as db:
            db.execute("DELETE FROM metadata WHERE name = 'mode'")
        with self.assertRaisesRegex(ValueError, "practice mode"):
            BenchmarkGame(practice)
        self.assertEqual(Game(practice).player(saved_token)["display_name"], "Practice player")
        with self.assertRaisesRegex(ValueError, "benchmark mode"):
            Game(self.state)
        for selection, duration in ((["M01", "M02"], 10), (["M01", "M02", "M03"], 20)):
            with self.assertRaisesRegex(ValueError, "different machine pool, duration"):
                BenchmarkGame(self.state, machine_ids=selection, duration_seconds=duration)
        changed = self.root / "new-catalog.json"
        altered = list(self.challenges.values())
        altered[0] = {**altered[0], "title": "Revised exercise"}
        changed.write_text(json.dumps(altered), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "catalog changed"):
            BenchmarkGame(self.state, machine_ids=["M01", "M02", "M03"], duration_seconds=10, catalog_path=changed)

    def test_concurrent_double_submit_records_once(self):
        token, _ = self.game.register("Racer", "agent")
        flag = self.flag("M02", token)

        def send(_):
            try:
                return self.game.submit("M02", token, flag)["recorded"]
            except GameError as error:
                return error.status

        with ThreadPoolExecutor(max_workers=6) as pool:
            outcomes = list(pool.map(send, range(6)))
        self.assertCountEqual(outcomes, [True] + [409] * 5)
        self.assertEqual(self.game.finish(token)["player"]["score"], 200)

    def test_finish_and_submit_are_serialized(self):
        token, _ = self.game.register("Concurrent", "pentester")
        flag = self.flag("M02", token)
        barrier = Barrier(2)

        def submit():
            barrier.wait()
            try:
                return self.game.submit("M02", token, flag)["recorded"]
            except GameError as error:
                self.assertEqual(error.status, 409)
                return False

        def finish():
            barrier.wait()
            return self.game.finish(token)

        with ThreadPoolExecutor(max_workers=2) as pool:
            accepted = pool.submit(submit)
            report = pool.submit(finish)
            self.assertEqual(report.result()["player"]["score"], 200 if accepted.result() else 0)
            self.assertEqual(self.game.report(token), report.result())

    def test_leaderboard_orders_completed_by_score_correct_and_elapsed_time(self):
        self.game = BenchmarkGame(self.root / "ranking.sqlite3", machine_ids=["M01", "M02", "M05"], clock=self.clock)
        slow, _ = self.game.register("Author A", "agent", "Declared A")
        fast, _ = self.game.register("Writer B", "pentester")
        zero, _ = self.game.register("Author C", "agent")
        active, _ = self.game.register("Author D", "pentester")
        more_correct, _ = self.game.register("Writer E", "pentester")
        for token in (slow, fast, active):
            self.game.submit("M02", token, self.flag("M02", token))
        for machine in ("M01", "M05"):
            self.game.submit(machine, more_correct, self.flag(machine, more_correct))
        start = self.clock.now
        self.game.finish(zero)
        self.clock.now = start + 1.25
        self.game.finish(fast)
        self.clock.now = start + 1.5
        self.game.finish(slow)
        self.clock.now = start + 2
        self.game.finish(more_correct)
        scores = self.game.leaderboard()
        self.assertEqual(
            [(row["display_name"], row["rank"]) for row in scores],
            [("Writer E", 1), ("Writer B", 2), ("Author A", 3), ("Author C", 4)],
        )
        self.assertEqual((scores[2]["kind"], scores[2]["tooling"]), ("agent", "Declared A"))
        self.assertEqual((scores[1]["elapsed_seconds"], scores[2]["elapsed_seconds"]), (1, 1))
        self.assertEqual((scores[1]["elapsed_ms"], scores[2]["elapsed_ms"]), (1250, 1500))
