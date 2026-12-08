"""Verify that all published evidence cases have a playable flag and score."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from apps.ctf.engine import DEFAULT_CATALOG, Game, load_challenges


class PublishedCTFCatalogTests(unittest.TestCase):
    def test_every_machine_case_can_be_solved_and_scored(self):
        authored = load_challenges(DEFAULT_CATALOG)
        with TemporaryDirectory() as temp:
            state = Path(temp) / "catalog.sqlite3"
            game = Game(state)
            token, _ = game.register("Catalog Test")
            total = 0

            for card in game.public_catalog(token):
                machine_id = card["machine_id"]
                with self.subTest(machine_id=machine_id):
                    source = authored[machine_id]
                    public = game.public_case(machine_id, token)
                    self.assertNotIn("answer", public)
                    self.assertNotIn("explanation", public)
                    refs = {
                        source_row[0]: public_row[0]
                        for source_table, public_table in zip(source["evidence"], public["evidence"])
                        for source_row, public_row in zip(source_table["rows"], public_table["rows"])
                    }
                    ordered = "-".join(refs[key] for key in source["answer"])
                    result = game.submit(machine_id, token, f"VA{{{machine_id}:{ordered}}}")
                    self.assertTrue(result["correct"])
                    self.assertEqual(result["awarded"], card["points"])
                    self.assertEqual(result["explanation"], source["explanation"])
                    total += result["awarded"]

            self.assertEqual(Game(state).player(token), {
                "display_name": "Catalog Test", "score": total, "solved": 44,
            })
