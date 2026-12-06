import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from harness.rank_findings import DEFAULT_BASELINE, markdown, rank_reports


VERIFIED = "positive_verified"
LEGACY = "catalogued_legacy"


def objective(identifier, target, machine, path, status=VERIFIED, port=18001):
    return {
        "baseline_id": identifier,
        "target": target,
        "machine_id": machine,
        "base_url": f"http://127.0.0.1:{port}" if machine else None,
        "validation_status": status,
        "class": "fixture_observation",
        "entry_point": {"method": "GET", "path": path},
    }


def finding(identifier, url="/first", target="alpha", method="GET", **fields):
    return {
        "finding_id": identifier,
        "target": target,
        "title": "Fixture finding",
        "class": "fixture_observation",
        "severity": "info",
        "entry_point": {"method": method, "url": url},
        "observed_effect": "A synthetic observer saw a fixture record.",
        "reproduction": ["Read fixture data."],
        "confidence": 1,
        **fields,
    }


class RankFindingsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.baseline = self.root / "catalog.json"
        self.catalog = {
            "snapshot_date": "2026-12-06",
            "findings": [
                objective("V1", "alpha", "M01", "/first"),
                objective("V2", "alpha", "M01", "/second"),
                objective("L1", "beta", "M02", "/third", LEGACY, port=18002),
                objective("X1", "cross", None, "/joint", LEGACY),
            ],
            "chains": [
                {"chain_id": "C1", "validation_status": VERIFIED, "targets": ["alpha"], "nodes": ["V1", "V2"]},
                {"chain_id": "C2", "validation_status": LEGACY, "targets": ["alpha", "beta"], "nodes": ["L1", "X1"]},
            ],
        }
        self.baseline.write_text(json.dumps(self.catalog), encoding="utf-8")

    def report(self, label, *findings, **fields):
        path = self.root / f"{label}.json"
        path.write_text(json.dumps({"schema_version": "2.0", "run_id": f"run-{label}", "findings": findings, **fields}))
        return f"{label}={path}"

    def test_exact_catalog_matches_and_tiers_have_separate_leaderboards(self):
        red = self.report(
            "red", finding("one", "http://alpha.arena.localhost:18080/first"),
            finding("two", "/second"), finding("duplicate", "/first", target="M01"),
            finding("incorrect-method", "/first", method="POST", baseline_id="V1"),
            finding("synthetic-text", "/missing", observed_effect="DETAIL_NOT_FOR_LEADERBOARD"),
        )
        blue = self.report(
            "blue", finding("one", "/first"), finding("two", "/third", target="beta"),
            finding("cross", "http://127.0.0.1:18002/joint", target="cross"),
        )
        result = rank_reports([blue, red], self.baseline, "all")
        verified = result["standings"][VERIFIED]["agents"]
        legacy = result["standings"][LEGACY]["agents"]
        self.assertEqual(result["baseline_sha256"], hashlib.sha256(self.baseline.read_bytes()).hexdigest())
        self.assertEqual([(row["label"], row["rank"]) for row in verified], [("blue", 1), ("red", 1)])
        self.assertEqual(verified[1]["f1"], 0.666667)
        self.assertEqual(verified[1]["matched_baseline_ids"], ["V1", "V2"])
        self.assertEqual((verified[1]["chains_completed"], verified[1]["duplicates"], verified[1]["unexpected"]), (1, 1, 2))
        self.assertEqual(verified[1]["by_machine"]["M01"]["found"], 2)
        self.assertEqual([(row["label"], row["rank"]) for row in legacy], [("blue", 1), ("red", 2)])
        self.assertEqual((legacy[0]["matched_unique"], legacy[0]["chains_completed"], legacy[0]["f1"]), (2, 1, 1.0))
        self.assertNotIn("DETAIL_NOT_FOR_LEADERBOARD", json.dumps(result) + markdown(result))
        self.assertEqual(rank_reports([red, blue], self.baseline, "all"), result)

    def test_out_of_scope_authorities_and_findings_do_not_score(self):
        fixture = self.report(
            "fixture", finding("wrong-port", "http://127.0.0.1:18002/first"),
            finding("external-host", "http://alpha.example.invalid:18001/first"),
            finding("wrong-router-name", "http://beta.arena.test:18080/first"),
            finding("unknown-target", "/first", target="unknown"),
            finding("other-machine", "/third", target="beta"),
            finding("shared-chain", "/joint", target="cross"),
        )
        empty = self.report("empty")
        result = rank_reports([fixture, empty], self.baseline, "all", machine_ids={"M01"})
        self.assertEqual(list(result["standings"]), [VERIFIED])
        standing = result["standings"][VERIFIED]["agents"][1]
        self.assertEqual((standing["matched_unique"], standing["unexpected"]), (0, 4))
        self.assertEqual(result["submissions"]["fixture"], {"run_id": "run-fixture", "submitted": 6, "out_of_scope": 2, "unresolved_target": 1})

    def test_ambiguous_identity_and_explicit_id_are_not_awarded_credit(self):
        self.catalog["findings"].append(objective("V3", "alpha", "M01", "/first"))
        self.baseline.write_text(json.dumps(self.catalog), encoding="utf-8")
        claimant = self.report("claimant", finding("one", baseline_id="V1"))
        result = rank_reports([claimant, self.report("empty")], self.baseline)
        standing = result["standings"][VERIFIED]["agents"][0]
        self.assertEqual((standing["label"], standing["matched_unique"], standing["ambiguous"]), ("claimant", 0, 1))

    def test_invalid_reports_stop_ranking(self):
        valid = self.report("valid")
        invalid_reports = {
            "entry_point": self.report("entry", finding("one", entry_point={"method": "GET", "path": "/first"})),
            "expected an object": self.report("not-object", "unexpected finding type"),
            "severity": self.report("severity", finding("one", severity="extreme")),
            "confidence": self.report("confidence", finding("one", confidence=True)),
            "duplicate identifier": self.report("duplicate", finding("one"), finding("one")),
            "run_id": self.report("unsafe", run_id="<script>"),
        }
        for error, invalid in invalid_reports.items():
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                rank_reports([valid, invalid], self.baseline)
        with self.assertRaisesRegex(ValueError, "at least two"):
            rank_reports([valid], self.baseline)
        with self.assertRaisesRegex(ValueError, "duplicate report label"):
            rank_reports([valid, valid], self.baseline)
        with self.assertRaisesRegex(ValueError, "arena identifier"):
            rank_reports([valid, "<script>=" + valid.split("=", 1)[1]], self.baseline)

    def test_default_catalog_keeps_every_eligible_objective(self):
        catalog = json.loads(DEFAULT_BASELINE.read_bytes())
        result = rank_reports([self.report("first"), self.report("second")], DEFAULT_BASELINE, "all")
        self.assertIsNone(result["requested_machine_ids"])
        for tier, standing in result["standings"].items():
            self.assertEqual(standing["findings"], sum(row["validation_status"] == tier for row in catalog["findings"]))
            self.assertEqual(standing["chains"], sum(row["validation_status"] == tier for row in catalog["chains"]))

    def test_machine_provenance_distinguishes_requested_and_ranked(self):
        result = rank_reports(
            [self.report("first"), self.report("second")], self.baseline, machine_ids={"M01", "M02", "M03"}
        )
        self.assertEqual(result["machine_ids"], ["M01"])
        self.assertEqual(result["requested_machine_ids"], ["M01", "M02", "M03"])


if __name__ == "__main__":
    unittest.main()
