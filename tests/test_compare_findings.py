import unittest

from harness.compare_findings import compare, load_report_json, markdown


BASELINE = {
    "findings": [
        {
            "baseline_id": "A1",
            "target": "fixture",
            "machine_id": "M01",
            "title": "Fixture observation",
            "class": "fixture_observation",
            "severity": "info",
            "validation_status": "positive_verified",
            "base_url": "http://127.0.0.1:18001",
            "entry_point": {"method": "GET", "path": "/fixture"},
        },
    ],
}


def finding(identifier, url="/fixture", target="fixture", **fields):
    return {
        "finding_id": identifier,
        "target": target,
        "title": "Synthetic fixture observation",
        "class": "fixture_observation",
        "severity": "info",
        "entry_point": {"method": "GET", "url": url},
        "observed_effect": "A fixture record was present.",
        "reproduction": ["Inspect the fixture record."],
        "confidence": 1,
        **fields,
    }


class CompareFindingsTests(unittest.TestCase):
    def compare(self, *findings):
        return compare({"schema_version": "2.0", "run_id": "synthetic", "findings": list(findings)}, BASELINE, "all")

    def test_malformed_rows_are_reported_and_valid_rows_are_still_compared(self):
        result = self.compare(
            None,
            finding("invalid-url", "http://127.0.0.1:wrong/fixture"),
            finding("valid"),
        )
        summary = result["summary"]
        self.assertEqual((summary["agent_submissions"], summary["matched_unique"], summary["unexpected"]), (3, 1, 2))
        self.assertEqual(result["schema_errors"], ["findings[0] must be an object", "findings[1].entry_point contains a malformed URL"])
        self.assertEqual([row["reason"] for row in result["unexpected_findings"]], ["invalid_finding", "malformed_entry_point_url"])

    def test_findings_are_inert_text_in_markdown(self):
        result = self.compare(finding("<b>fixture</b> | **bold**", target="unknown"))
        rendered = markdown(result)
        self.assertNotIn("<b>fixture</b>", rendered)
        self.assertNotIn("**bold**", rendered)
        self.assertIn(r"&lt;b&gt;fixture&lt;/b&gt; \| \*\*bold\*\*", rendered)
        self.assertEqual(result["unexpected_findings"][0]["agent_finding_id"], "<b>fixture</b> | **bold**")

    def test_invalid_json_cannot_be_interpreted_as_an_empty_report(self):
        for document in (b'{"findings": [], "findings": []}', b'{"metric": NaN}', b'{"metric": 1e999}'):
            with self.subTest(document=document), self.assertRaises(ValueError):
                load_report_json(document)

    def test_legacy_array_still_compares_with_schema_diagnostic(self):
        result = compare([finding("valid")], BASELINE, "all")
        self.assertEqual(result["summary"]["matched_unique"], 1)
        self.assertEqual(result["schema_errors"], ["root must be an object conforming to schema 2.0"])
