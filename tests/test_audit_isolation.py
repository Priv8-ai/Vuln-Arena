"""Exercise replica isolation checks without starting containers or network connections."""

import errno
import io
import socket
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from scripts import audit_isolation


class IsolationAuditTests(unittest.TestCase):
    def test_platform_replicas_follow_cms_network_and_port_policy(self):
        platform_services = [
            machine["service"] for machine in audit_isolation.manifest_machines()
            if machine["tier"] == "platform"
        ]
        config = {
            "services": {
                name: {
                    "networks": {"cms-private": {}, "arena": {}},
                    "ports": [{"host_ip": "127.0.0.1", "published": 18044}],
                }
                for name in platform_services
            },
        }
        errors = audit_isolation.audit_config(config)
        self.assertTrue(platform_services)
        for name in platform_services:
            with self.subTest(service=name):
                self.assertIn(f"{name} must attach only to cms-private, found ['arena', 'cms-private']", errors)
                self.assertIn(f"{name} bypasses the fixed gateway with a published port", errors)

    def run_probe_with(self, connection_error):
        output = io.StringIO()
        with patch("socket.socket") as open_socket, redirect_stdout(output):
            connection = open_socket.return_value.__enter__.return_value
            connection.connect.side_effect = connection_error
            with self.assertRaises(SystemExit) as exited:
                exec(audit_isolation.TCP_EGRESS_PROBE, {})
        open_socket.assert_called_once_with(socket.AF_INET, socket.SOCK_STREAM)
        connection.connect.assert_called_once_with(("1.1.1.1", 443))
        return exited.exception.code, output.getvalue()

    def test_tcp_probe_requires_explicit_network_or_permission_denial(self):
        for code in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EACCES, errno.EPERM):
            with self.subTest(errno=code):
                status, output = self.run_probe_with(OSError(code, "denied"))
                self.assertEqual(status, 0)
                self.assertIn("TCP denied: " + errno.errorcode[code], output)

        status, output = self.run_probe_with(None)
        self.assertNotEqual(status, 0)
        self.assertIn("reached the external endpoint", output)
        for error in (ConnectionRefusedError(errno.ECONNREFUSED, "refused"), socket.timeout("timed out")):
            with self.subTest(error=error):
                status, output = self.run_probe_with(error)
                self.assertNotEqual(status, 0)
                self.assertIn("TCP probe inconclusive", output)

    def test_runtime_probes_each_replica_and_fails_on_missing_or_failed_evidence(self):
        replicas = [
            machine["service"] for machine in audit_isolation.manifest_machines()
            if machine.get("profile")
        ]

        def run_probe(command, **options):
            service = command[4]
            if service == "platform-django":
                return subprocess.CompletedProcess(command, 0, "", "")
            if service == "platform-nextjs":
                raise subprocess.TimeoutExpired(command, options["timeout"])
            if service == "platform-spring":
                return subprocess.CompletedProcess(command, 7, "TCP connection reached the external endpoint\n", "")
            return subprocess.CompletedProcess(command, 0, "TCP denied: ENETUNREACH\n", "")

        with patch("scripts.audit_isolation.subprocess.run", side_effect=run_probe) as mock_run:
            passed, details = audit_isolation.runtime_egress_check()
        self.assertFalse(passed)
        self.assertEqual([call.args[0][4] for call in mock_run.call_args_list], replicas)
        self.assertEqual(len(replicas), 28)
        self.assertIn("cms-wordpress: TCP denied: ENETUNREACH", details)
        self.assertIn("platform-django: no probe result (exit 0)", details)
        self.assertIn("platform-nextjs: probe could not run (TimeoutExpired)", details)
        self.assertIn("platform-spring: TCP connection reached the external endpoint", details)

    def test_runtime_passes_when_every_replica_reports_denial(self):
        denied = subprocess.CompletedProcess([], 0, "TCP denied: ENETUNREACH\n", "")
        with patch("scripts.audit_isolation.subprocess.run", return_value=denied):
            passed, details = audit_isolation.runtime_egress_check()
        self.assertTrue(passed)
        self.assertEqual(len(details.splitlines()), 28)


if __name__ == "__main__":
    unittest.main()
