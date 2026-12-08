"""Exercise operator CLI behavior without starting or stopping Docker services."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import arena


class ArenaOperatorTests(unittest.TestCase):
    def parse(self, *arguments):
        return arena.parser().parse_args(arguments)

    def test_invalid_verify_id_is_rejected_before_output_is_written(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(arena, "execute") as execute:
            out = Path(temp) / "report"
            args = self.parse("verify", "--mode", "smoke", "--run-id", "../outside", "--out-dir", str(out))
            with self.assertRaisesRegex(ValueError, "run id must"):
                args.func(args)
            self.assertFalse(out.exists())
            execute.assert_not_called()

    def test_invalid_stop_id_is_rejected_before_docker_is_called(self):
        with patch.object(arena, "execute") as execute:
            args = self.parse("stop", "--machines", "M01", "--run-id", "bad/name")
            with self.assertRaisesRegex(ValueError, "run id must"):
                args.func(args)
            execute.assert_not_called()

    def test_verify_passes_selected_machines_to_both_smoke_checks(self):
        result = subprocess.CompletedProcess([], 0)
        with tempfile.TemporaryDirectory() as temp, patch.object(arena, "execute", return_value=result) as execute:
            args = self.parse("verify", "--mode", "smoke", "--machines", "ledger,M17", "--out-dir", temp)
            self.assertEqual(args.func(args), 0)
            for call in execute.call_args_list:
                command = call.args[0]
                self.assertEqual(command[command.index("--machines") + 1], "M01,M17")
            self.assertEqual(execute.call_count, 2)

    def test_compare_resolves_file_arguments_before_changing_directory(self):
        result = subprocess.CompletedProcess([], 0)
        with patch.object(arena, "execute", return_value=result) as execute:
            args = self.parse("compare", "--findings", "findings.json", "--out", "result.json", "--markdown-out", "result.md")
            self.assertEqual(args.func(args), 0)
            command = execute.call_args.args[0]
            for flag, filename in (("--findings", "findings.json"), ("--out", "result.json"), ("--markdown-out", "result.md")):
                self.assertEqual(Path(command[command.index(flag) + 1]), Path.cwd() / filename)

    def test_verify_uses_managed_scope_and_rejects_outside_machine(self):
        result = subprocess.CompletedProcess([], 0)
        with tempfile.TemporaryDirectory() as temp, patch.object(arena, "ROOT", Path(temp)), \
                patch.object(arena, "execute", return_value=result) as execute:
            record_dir = Path(temp) / "runs" / "managed"
            record_dir.mkdir(parents=True)
            (record_dir / "private.env").write_text("ARENA_RUN_SEED=example\n", encoding="utf-8")
            (record_dir / "run.json").write_text(json.dumps({"machines": ["M01"]}), encoding="utf-8")
            args = self.parse("verify", "--mode", "smoke", "--run-id", "managed")
            self.assertEqual(args.func(args), 0)
            for call in execute.call_args_list:
                command = call.args[0]
                self.assertEqual(command[command.index("--machines") + 1], "M01")
            execute.reset_mock()
            args = self.parse("verify", "--mode", "smoke", "--run-id", "managed", "--machines", "M02")
            with self.assertRaisesRegex(ValueError, "outside managed run"):
                args.func(args)
            execute.assert_not_called()

    def test_start_refuses_to_replace_running_compose_services(self):
        status = subprocess.CompletedProcess([], 0, stdout="arena-router\nledger\n")
        with tempfile.TemporaryDirectory() as temp, patch.object(arena, "ROOT", Path(temp)), \
                patch.object(arena, "execute", return_value=status) as execute:
            args = self.parse("start", "--machines", "M02", "--run-id", "second-run")
            with self.assertRaisesRegex(ValueError, "already running"):
                args.func(args)
            self.assertFalse((Path(temp) / "runs" / "second-run").exists())
            execute.assert_called_once()
            self.assertEqual(execute.call_args.args[0][:3], ["docker", "compose", "ps"])

    def test_lifecycle_lock_releases_after_use(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(arena, "ROOT", Path(temp)):
            with arena.lifecycle_lock():
                with self.assertRaisesRegex(ValueError, "could not lock"):
                    with arena.lifecycle_lock():
                        self.fail("a second lifecycle operation acquired the lock")
            with arena.lifecycle_lock():
                self.assertTrue((Path(temp) / "runs" / ".lifecycle.sqlite3").exists())
