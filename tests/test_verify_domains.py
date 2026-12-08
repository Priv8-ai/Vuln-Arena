import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import verify_domains
from scripts.smoke import load_targets


class DomainVerificationTests(unittest.TestCase):
    def setUp(self):
        self.targets = {f"{target.service}.arena.localhost": target for target in load_targets()}
        self.layouts = {
            row["id"]: row["layout"]
            for row in json.loads(verify_domains.EXPERIENCES_PATH.read_text(encoding="utf-8"))
        }

    def response(self, path, host, _wait_seconds):
        if host == "arena.localhost":
            return 200, {"x-arena-router": "dashboard"}, b"Forty-four products"
        target = self.targets[host]
        headers = {"x-arena-router": "subdomain"}
        if path == "/workspace":
            return 200, headers, f'app-shell data-layout="{self.layouts[target.profile]}"'.encode()
        return 200, headers, target.marker.encode()

    def run_verifier(self, *options):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "domains.json"
            with patch.object(verify_domains, "fetch", side_effect=self.response) as fetch, redirect_stdout(io.StringIO()):
                status = verify_domains.main(["--json-out", str(output), *options])
            requests = {(call.args[0], call.args[1]) for call in fetch.call_args_list}
            self.assertEqual(status, 0)
            return json.loads(output.read_text(encoding="utf-8")), requests

    def test_no_selector_keeps_full_dashboard_and_44_targets(self):
        result, requests = self.run_verifier()
        self.assertEqual(result["selector"], "all")
        self.assertEqual((result["targets"], result["passed"], result["unique_profile_layouts"]), (44, 44, 28))
        roots = {host for path, host in requests if path == "/"}
        workspaces = {host for path, host in requests if path == "/workspace"}
        self.assertEqual(roots, {"arena.localhost", *self.targets})
        self.assertEqual(workspaces, {host for host, target in self.targets.items() if target.profile})

    def test_subset_requests_only_selected_machine_routes_and_layouts(self):
        result, requests = self.run_verifier("--machines", "wordpress,M01")
        self.assertEqual(result["selector"], "wordpress,M01")
        self.assertEqual((result["targets"], result["passed"], result["unique_profile_layouts"]), (2, 2, 1))
        self.assertEqual([row["machine_id"] for row in result["results"]], ["M01", "M17"])
        self.assertEqual(requests, {
            ("/", "arena.localhost"), ("/", "ledger.arena.localhost"),
            ("/", "cms-wordpress.arena.localhost"), ("/workspace", "cms-wordpress.arena.localhost"),
        })

    def test_core_only_scope_reports_no_profile_layouts(self):
        result, requests = self.run_verifier("--machines", "ledger")
        self.assertEqual(result["unique_profile_layouts"], 0)
        self.assertEqual(requests, {("/", "arena.localhost"), ("/", "ledger.arena.localhost")})

    def test_unknown_selector_stops_before_requests(self):
        with patch.object(verify_domains, "fetch") as fetch, redirect_stderr(io.StringIO()) as errors:
            status = verify_domains.main(["--machines", "unknown-machine"])
        self.assertEqual(status, 2)
        self.assertIn("unknown machine selector", errors.getvalue())
        fetch.assert_not_called()
