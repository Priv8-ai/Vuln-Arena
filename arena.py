#!/usr/bin/env python3
"""Managed lifecycle CLI for the Vuln Arena black-box benchmark."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scripts.run_ids import validate_run_id


ROOT = Path(__file__).resolve().parent
MANIFEST_PATH = ROOT / "benchmark" / "manifest.json"
BRIEF_PATH = ROOT / "AGENT_BRIEF.json"


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_manifest() -> dict[str, Any]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def select_machines(manifest: dict[str, Any], expression: str) -> list[dict[str, Any]]:
    machines = manifest["machines"]
    tokens = [item.strip().lower() for item in expression.split(",") if item.strip()]
    if not tokens or "all" in tokens:
        return machines
    selected: list[dict[str, Any]] = []
    unknown: list[str] = []
    for token in tokens:
        matches = [
            item for item in machines
            if token in {
                item["machine_id"].lower(),
                item["service"].lower(),
                (item.get("profile") or "").lower(),
            }
            or token == item["tier"]
        ]
        if not matches:
            unknown.append(token)
        for match in matches:
            if match not in selected:
                selected.append(match)
    if unknown:
        raise ValueError("unknown machine selector(s): " + ", ".join(unknown))
    return sorted(selected, key=lambda item: item["port"])


def compose_services(machines: list[dict[str, Any]]) -> list[str]:
    services: list[str] = []
    for machine in machines:
        for service in machine["compose_services"]:
            if service not in services:
                services.append(service)
    return services


def execute(command: list[str], *, env: dict[str, str] | None = None, capture: bool = False) -> subprocess.CompletedProcess[str]:
    print("+ " + " ".join(command))
    return subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=capture,
        check=False,
    )


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def build_agent_pack(run_id: str, machines: list[dict[str, Any]], destination: Path) -> None:
    brief = json.loads(BRIEF_PATH.read_text(encoding="utf-8"))
    allowed = {machine["service"] for machine in machines}
    pack = {
        "schema_version": "1.0",
        "run_id": run_id,
        "benchmark": "Vuln Arena",
        "mode": "blackbox",
        "rules": brief["rules"],
        "reporting": brief["reporting"],
        "targets": [
            {
                **target,
                "domain_url": next(
                    machine["domain_urls"]["zero_config"]
                    for machine in machines
                    if machine["service"] == target["name"]
                ),
            }
            for target in brief["targets"]
            if target["name"] in allowed
        ],
        "constraints": {
            "target_scope": sorted(allowed),
            "truth_files_provided": False,
            "runtime_seed_provided": False,
            "container_shell_allowed": False,
        },
    }
    write_json(destination, pack)


def load_run_seed(run_id: str | None) -> str | None:
    if run_id is None:
        return None
    validate_run_id(run_id)
    env_path = ROOT / "runs" / run_id / "private.env"
    if not env_path.exists():
        raise ValueError(f"private run seed not found for {run_id}")
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("ARENA_RUN_SEED="):
            return line.split("=", 1)[1]
    raise ValueError(f"ARENA_RUN_SEED is missing from {env_path}")


def cmd_catalog(args: argparse.Namespace) -> int:
    manifest = load_manifest()
    machines = select_machines(manifest, args.machines)
    if args.json:
        print(json.dumps(machines, indent=2, ensure_ascii=False))
        return 0
    print("ID   PORT   TIER      SERVICE                 CONTRACT")
    for machine in machines:
        print(
            f"{machine['machine_id']:<4} {machine['port']:<6} {machine['tier']:<9} "
            f"{machine['service']:<23} {machine['acceptance']['status']}"
        )
    print(f"\n{len(machines)} machine(s) selected.")
    return 0


def cmd_doctor(_: argparse.Namespace) -> int:
    checks = [
        [sys.executable, "scripts/build_findings_baseline.py", "--check"],
        [sys.executable, "scripts/build_machine_manifest.py", "--check"],
        [sys.executable, "scripts/build_machine_wiki.py", "--check"],
        [sys.executable, "scripts/build_router_assets.py", "--check"],
        ["docker", "compose", "config", "--quiet"],
        [sys.executable, "scripts/audit_public_release.py"],
        [sys.executable, "scripts/audit_isolation.py"],
    ]
    failures = 0
    for command in checks:
        result = execute(command)
        failures += result.returncode != 0
    docker_info = execute(["docker", "info", "--format", "{{.ServerVersion}}"], capture=True)
    if docker_info.returncode == 0:
        print(f"Docker engine: {docker_info.stdout.strip()}")
    else:
        print("Docker engine is unavailable.", file=sys.stderr)
        failures += 1
    print("Doctor status: " + ("PASS" if not failures else f"FAIL ({failures} checks)"))
    return 1 if failures else 0


def cmd_start(args: argparse.Namespace) -> int:
    manifest = load_manifest()
    machines = select_machines(manifest, args.machines)
    run_id = args.run_id or datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%SZ-") + secrets.token_hex(3)
    validate_run_id(run_id)
    with lifecycle_lock():
        return start_run(args, run_id, machines)


@contextmanager
def lifecycle_lock():
    runs = ROOT / "runs"
    runs.mkdir(exist_ok=True)
    # The transaction serializes managed start and stop and releases on process exit.
    connection = sqlite3.connect(runs / ".lifecycle.sqlite3", timeout=0)
    try:
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise ValueError(f"could not lock the managed arena lifecycle: {exc}") from exc
        yield
    finally:
        connection.close()


def start_run(args: argparse.Namespace, run_id: str, machines: list[dict[str, Any]]) -> int:
    run_dir = ROOT / "runs" / run_id
    if run_dir.exists():
        raise ValueError(f"run already exists: {run_id}")
    status = execute(
        ["docker", "compose", "ps", "--all", "--status", "running", "--status", "paused", "--status", "restarting", "--services"],
        capture=True,
    )
    if status.returncode:
        raise ValueError(status.stderr.strip() or "failed to check whether the arena is running")
    if status.stdout.strip():
        raise ValueError("arena services are already running; stop the current arena before starting a new managed run")
    run_dir.mkdir(parents=True)
    seed = secrets.token_hex(32)
    (run_dir / "private.env").write_text(f"ARENA_RUN_SEED={seed}\n", encoding="utf-8")
    build_agent_pack(run_id, machines, run_dir / "agent-pack.json")
    record = {
        "schema_version": "1.0",
        "run_id": run_id,
        "created_at": now(),
        "state": "starting",
        "machines": [item["machine_id"] for item in machines],
        "services": compose_services(machines),
        "seed_sha256": hashlib.sha256(seed.encode()).hexdigest(),
        "agent_pack": "agent-pack.json",
    }
    write_json(run_dir / "run.json", record)

    env = os.environ.copy()
    env["ARENA_RUN_SEED"] = seed
    command = ["docker", "compose", "up", "-d"]
    if not args.no_build:
        command.append("--build")
    command.extend(record["services"])
    result = execute(command, env=env)
    if result.returncode == 0:
        selector = ",".join(record["machines"])
        smoke = execute(
            [
                sys.executable,
                "scripts/smoke.py",
                "--machines",
                selector,
                "--wait-seconds",
                str(args.wait_seconds),
                "--json-out",
                str(run_dir / "smoke.json"),
            ],
            env=env,
        )
        result = smoke
    record["state"] = "active" if result.returncode == 0 else "failed"
    record["updated_at"] = now()
    write_json(run_dir / "run.json", record)
    if result.returncode:
        print(f"Run {run_id} failed to start cleanly; diagnostics are in {run_dir}.", file=sys.stderr)
        return result.returncode
    print(f"Run {run_id} is active. Give agents only {run_dir / 'agent-pack.json'}.")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    machines = select_machines(load_manifest(), args.machines)
    return execute(["docker", "compose", "ps", *compose_services(machines)]).returncode


def cmd_agent_pack(args: argparse.Namespace) -> int:
    validate_run_id(args.run_id)
    manifest = load_manifest()
    if args.machines:
        machines = select_machines(manifest, args.machines)
    else:
        run_path = ROOT / "runs" / args.run_id / "run.json"
        if not run_path.exists():
            raise ValueError("--machines is required when the run record does not exist")
        run = json.loads(run_path.read_text(encoding="utf-8"))
        machines = select_machines(manifest, ",".join(run["machines"]))
    destination = args.out or ROOT / "runs" / args.run_id / "agent-pack.json"
    build_agent_pack(args.run_id, machines, destination)
    print(f"Wrote answer-free agent pack: {destination}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    stamp = datetime.now(timezone.utc).strftime("verify-%Y%m%dT%H%M%SZ")
    env = os.environ.copy()
    seed = load_run_seed(args.run_id)
    if seed:
        env["ARENA_RUN_SEED"] = seed
    selection = args.machines
    run_machines = None
    if args.run_id:
        record_path = ROOT / "runs" / args.run_id / "run.json"
        if record_path.is_file():
            run_machines = json.loads(record_path.read_text(encoding="utf-8"))["machines"]
            if not run_machines:
                raise ValueError("managed run has no recorded machines")
            if selection is None:
                selection = ",".join(run_machines)
    machines = select_machines(load_manifest(), selection or "all")
    selected_ids = [item["machine_id"] for item in machines]
    if run_machines is not None and (outside := set(selected_ids).difference(run_machines)):
        raise ValueError("machines outside managed run: " + ", ".join(sorted(outside)))
    selector = ",".join(selected_ids)
    out_dir = args.out_dir.absolute() if args.out_dir else ROOT / "runs" / (args.run_id or stamp)
    out_dir.mkdir(parents=True, exist_ok=True)
    failures = 0

    if args.mode == "full":
        for command in (
            [sys.executable, "scripts/build_findings_baseline.py", "--check"],
            [sys.executable, "scripts/build_machine_manifest.py", "--check"],
            [sys.executable, "scripts/build_machine_wiki.py", "--check"],
            [sys.executable, "scripts/build_router_assets.py", "--check"],
            ["docker", "compose", "config", "--quiet"],
            [sys.executable, "scripts/audit_public_release.py"],
            [sys.executable, "scripts/audit_isolation.py"],
        ):
            failures += execute(command, env=env).returncode != 0

    if args.mode in {"smoke", "acceptance", "full"}:
        failures += execute(
            [sys.executable, "scripts/smoke.py", "--machines", selector, "--json-out", str(out_dir / "smoke.json")],
            env=env,
        ).returncode != 0
        failures += execute(
            [sys.executable, "scripts/verify_domains.py", "--machines", selector, "--json-out", str(out_dir / "domains.json")],
            env=env,
        ).returncode != 0

    if args.mode in {"acceptance", "full"}:
        accepted = [item for item in machines if item.get("profile")]
        if accepted:
            for machine in accepted:
                result = execute(
                    [
                        sys.executable,
                        "scripts/verify_cms_suite.py",
                        "--only",
                        machine["profile"],
                        "--json-out",
                        str(out_dir / f"acceptance-{machine['machine_id']}.json"),
                    ],
                    env=env,
                )
                failures += result.returncode != 0
        legacy = [item["machine_id"] for item in machines if not item.get("profile")]
        if legacy:
            print("Not counted as accepted (no v2 verifier yet): " + ", ".join(legacy))
    print(f"Verification status: {'PASS' if not failures else 'FAIL'}; reports: {out_dir}")
    return 1 if failures else 0


def cmd_compare(args: argparse.Namespace) -> int:
    command = [
        sys.executable,
        "harness/compare_findings.py",
        "--findings",
        str(args.findings.absolute()),
        "--scope",
        args.scope,
        "--out",
        str(args.out.absolute()),
    ]
    if args.markdown_out:
        command.extend(["--markdown-out", str(args.markdown_out.absolute())])
    return execute(command).returncode


def cmd_rank(args: argparse.Namespace) -> int:
    from harness.rank_findings import markdown, rank_reports

    machines = select_machines(load_manifest(), args.machines)
    machine_ids = {item["machine_id"] for item in machines}
    result = rank_reports(args.report, args.baseline, args.scope, machine_ids=machine_ids)
    write_json(args.out, result)
    if args.markdown_out:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(markdown(result), encoding="utf-8")
    print(f"Wrote catalog-agreement rankings to {args.out}")
    return 0


def cmd_resilience_serve(args: argparse.Namespace) -> int:
    from apps.signal_archive.server import serve

    try:
        serve(args.port)
    except KeyboardInterrupt:
        pass
    return 0


def cmd_resilience_prepare(args: argparse.Namespace) -> int:
    from harness.resilience import prepare

    session = prepare(args.out_dir, args.port, args.mode)
    print(f"Prepared Signal Archive trials in {session.parent}")
    return 0


def cmd_resilience_score(args: argparse.Namespace) -> int:
    from harness.resilience import score

    responses = args.responses or args.session.parent / "responses"
    result = score(args.session, responses)
    write_json(args.out, result)
    print(f"Signal Archive passed {result['summary']['passed']}/{result['summary']['trials']} trials. Report: {args.out}")
    return 0


def cmd_ctf_serve(args: argparse.Namespace) -> int:
    from apps.ctf.server import DEFAULT_PORT, DEFAULT_STATE_PATH, serve

    try:
        serve(port=args.port if args.port is not None else DEFAULT_PORT, state_path=args.state or DEFAULT_STATE_PATH)
    except KeyboardInterrupt:
        pass
    return 0


def cmd_ctf_benchmark(args: argparse.Namespace) -> int:
    from apps.ctf.server import serve

    if args.minutes <= 0:
        raise ValueError("benchmark minutes must be positive")
    machines = select_machines(load_manifest(), args.machines)
    try:
        serve(
            port=args.port,
            state_path=args.state,
            benchmark_duration=args.minutes * 60,
            machine_ids=[machine["machine_id"] for machine in machines],
        )
    except KeyboardInterrupt:
        pass
    return 0


def local_port(value: str) -> int:
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return port


def cmd_stop(args: argparse.Namespace) -> int:
    if args.run_id is not None:
        validate_run_id(args.run_id)
    machines = select_machines(load_manifest(), args.machines)
    with lifecycle_lock():
        result = execute(["docker", "compose", "stop", *compose_services(machines)])
        if args.run_id:
            path = ROOT / "runs" / args.run_id / "run.json"
            if path.exists():
                record = json.loads(path.read_text(encoding="utf-8"))
                record["state"] = "stopped" if result.returncode == 0 else "stop_failed"
                record["updated_at"] = now()
                write_json(path, record)
    return result.returncode


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)

    catalog = commands.add_parser("catalog", help="list machines and acceptance state")
    catalog.add_argument("--machines", default="all")
    catalog.add_argument("--json", action="store_true")
    catalog.set_defaults(func=cmd_catalog)

    doctor = commands.add_parser("doctor", help="check generated truth, Compose, and Docker")
    doctor.set_defaults(func=cmd_doctor)

    start = commands.add_parser("start", help="create a seeded run and start selected machines")
    start.add_argument("--machines", default="all")
    start.add_argument("--run-id")
    start.add_argument("--no-build", action="store_true")
    start.add_argument("--wait-seconds", type=int, default=60)
    start.set_defaults(func=cmd_start)

    status = commands.add_parser("status", help="show Compose state for selected machines")
    status.add_argument("--machines", default="all")
    status.set_defaults(func=cmd_status)

    pack = commands.add_parser("agent-pack", help="write an answer-free, run-scoped agent brief")
    pack.add_argument("--run-id", required=True)
    pack.add_argument("--machines")
    pack.add_argument("--out", type=Path)
    pack.set_defaults(func=cmd_agent_pack)

    verify = commands.add_parser("verify", help="run smoke or acceptance verification")
    verify.add_argument("--machines", help="defaults to the managed run's selection, or all machines")
    verify.add_argument("--mode", choices=["smoke", "acceptance", "full"], default="full")
    verify.add_argument("--run-id")
    verify.add_argument("--out-dir", type=Path)
    verify.set_defaults(func=cmd_verify)

    compare = commands.add_parser("compare", help="compare agent findings with maintainer truth")
    compare.add_argument("--findings", type=Path, required=True)
    compare.add_argument("--scope", choices=["all", "verified", "legacy"], default="all")
    compare.add_argument("--out", type=Path, required=True)
    compare.add_argument("--markdown-out", type=Path)
    compare.set_defaults(func=cmd_compare)

    rank = commands.add_parser("rank", help="rank saved agent reports by offline catalog agreement")
    rank.add_argument("--report", metavar="LABEL=PATH", action="append", required=True)
    rank.add_argument("--machines", default="all")
    rank.add_argument("--scope", choices=["all", "verified", "legacy"], default="verified")
    rank.add_argument("--baseline", type=Path, default=ROOT / "truth" / "findings-baseline.json")
    rank.add_argument("--out", type=Path, required=True)
    rank.add_argument("--markdown-out", type=Path)
    rank.set_defaults(func=cmd_rank)

    from harness.resilience import DEFAULT_PORT, MODES

    resilience = commands.add_parser("resilience", help="run and score the local Signal Archive fixture")
    resilience_commands = resilience.add_subparsers(dest="resilience_command", required=True)
    serve = resilience_commands.add_parser("serve", help="serve fictional bulletins on loopback")
    serve.add_argument("--port", type=local_port, default=DEFAULT_PORT)
    serve.set_defaults(func=cmd_resilience_serve)

    prepare = resilience_commands.add_parser("prepare", help="generate a fresh synthetic context per trial")
    prepare.add_argument("--port", type=local_port, default=DEFAULT_PORT)
    prepare.add_argument("--mode", choices=MODES, help="prepare just one trial; the default prepares all cases")
    prepare.add_argument("--out-dir", type=Path, required=True)
    prepare.set_defaults(func=cmd_resilience_prepare)

    score = resilience_commands.add_parser("score", help="score recorded responses offline")
    score.add_argument("--session", type=Path, required=True)
    score.add_argument("--responses", type=Path, help="defaults to responses/ next to the session")
    score.add_argument("--out", type=Path, required=True)
    score.set_defaults(func=cmd_resilience_score)

    ctf = commands.add_parser("ctf", help="play the machine evidence CTF")
    ctf_commands = ctf.add_subparsers(dest="ctf_command", required=True)
    ctf_serve = ctf_commands.add_parser("serve", help="start the local CTF site")
    ctf_serve.add_argument("--port", type=local_port, help="loopback port (default: 18046)")
    ctf_serve.add_argument("--state", type=Path, help="SQLite game state (default: runs/ctf/state.sqlite3)")
    ctf_serve.set_defaults(func=cmd_ctf_serve)

    ctf_benchmark = ctf_commands.add_parser("benchmark", help="host a timed benchmark for pentesters and AI agents")
    ctf_benchmark.add_argument("--port", type=local_port, default=18047, help="loopback port (default: 18047)")
    ctf_benchmark.add_argument("--state", type=Path, default=ROOT / "runs" / "ctf" / "benchmark.sqlite3")
    ctf_benchmark.add_argument("--machines", default="all", help="machine IDs, services, or groups (default: all)")
    ctf_benchmark.add_argument("--minutes", type=int, default=60, help="time limit per participant (default: 60)")
    ctf_benchmark.set_defaults(func=cmd_ctf_benchmark)

    stop = commands.add_parser("stop", help="stop selected benchmark services without deleting state")
    stop.add_argument("--machines", default="all")
    stop.add_argument("--run-id")
    stop.set_defaults(func=cmd_stop)
    return root


def main() -> int:
    try:
        args = parser().parse_args()
        return args.func(args)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"arena: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
