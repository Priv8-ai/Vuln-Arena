"""Timed, single-submission CTF cohorts for human and agent participants."""

from __future__ import annotations

import hmac
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

from .engine import (
    DEFAULT_CATALOG,
    DEFAULT_MANIFEST,
    FLAG,
    MACHINE_IDS,
    POINTS,
    Game,
    GameError,
    Progress,
    case_evidence,
    case_references,
    text,
)


DEFAULT_DURATION_SECONDS = 3600
PARTICIPANT_KINDS = ("pentester", "agent")
TOOLING_LIMIT = 120

BENCHMARK_SCHEMA = """
CREATE TABLE IF NOT EXISTS benchmark_players (
    player_id INTEGER PRIMARY KEY REFERENCES players(id),
    kind TEXT NOT NULL CHECK (kind IN ('pentester', 'agent')),
    tooling TEXT NOT NULL,
    started_ms INTEGER NOT NULL,
    deadline_ms INTEGER NOT NULL CHECK (deadline_ms > started_ms),
    finished_ms INTEGER CHECK (finished_ms BETWEEN started_ms AND deadline_ms)
);
CREATE TABLE IF NOT EXISTS benchmark_submissions (
    player_id INTEGER NOT NULL REFERENCES benchmark_players(player_id),
    machine_id TEXT NOT NULL,
    submitted_ms INTEGER NOT NULL,
    points INTEGER NOT NULL CHECK (points >= 0),
    PRIMARY KEY (player_id, machine_id)
);
"""


class BenchmarkGame(Game):
    mode = "benchmark"

    def __init__(
        self,
        state_path: Path,
        *,
        machine_ids: list[str] | None = None,
        duration_seconds: int = DEFAULT_DURATION_SECONDS,
        catalog_path: Path = DEFAULT_CATALOG,
        manifest_path: Path = DEFAULT_MANIFEST,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if type(duration_seconds) is not int or not 1 <= duration_seconds < 10**12:
            raise ValueError("Benchmark duration must be a positive number of whole seconds.")
        selected = list(MACHINE_IDS if machine_ids is None else machine_ids)
        if not selected or any(not isinstance(item, str) or item not in MACHINE_IDS for item in selected):
            raise ValueError("Select at least one known machine for the benchmark.")
        if len(set(selected)) != len(selected):
            raise ValueError("Benchmark selection contains duplicate machine IDs.")
        self._machine_ids = tuple(sorted(selected))
        self._duration_seconds = duration_seconds
        self._clock = clock
        super().__init__(state_path, catalog_path=catalog_path, manifest_path=manifest_path)

    def _initialize(self, catalog_digest: bytes) -> bytes:
        salt = super()._initialize(catalog_digest)
        settings = json.dumps(
            {"duration_seconds": self._duration_seconds, "machine_ids": self._machine_ids, "points": POINTS},
            sort_keys=True,
        )
        with self._connection() as db:
            db.executescript(BENCHMARK_SCHEMA)
        with self._connection(write=True) as db:
            db.execute("INSERT OR IGNORE INTO metadata VALUES ('benchmark_settings', ?)", (settings,))
            stored = db.execute("SELECT value FROM metadata WHERE name = 'benchmark_settings'").fetchone()["value"]
            if stored != settings:
                raise ValueError("This benchmark state uses a different machine pool, duration, or scoring policy.")
        self._catalog_sha256 = catalog_digest.hex()
        return salt

    def event_info(self) -> dict[str, Any]:
        return {
            "duration_seconds": self._duration_seconds,
            "machine_ids": list(self._machine_ids),
            "max_score": sum(POINTS[self._challenges[machine]["difficulty"]] for machine in self._machine_ids),
            "catalog_sha256": self._catalog_sha256,
        }

    def _case(self, machine_id: str) -> dict[str, Any]:
        if machine_id not in self._machine_ids:
            raise GameError(404, "Unknown challenge.")
        return super()._case(machine_id)

    def _now_ms(self) -> int:
        return int(self._clock() * 1000)

    def _participant(
        self, db: sqlite3.Connection, token: str | None, now_ms: int, *, required: bool = False
    ) -> dict[str, Any] | None:
        player_id = self._player_id(db, token, required=required)
        if player_id is None:
            return None
        participant = dict(db.execute(
            """SELECT p.display_name, b.* FROM players AS p
               JOIN benchmark_players AS b ON b.player_id = p.id WHERE p.id = ?""",
            (player_id,),
        ).fetchone())
        if participant["finished_ms"] is None and now_ms >= participant["deadline_ms"]:
            self._complete(db, participant, participant["deadline_ms"])
        return participant

    @staticmethod
    def _complete(db: sqlite3.Connection, participant: dict[str, Any], finished_ms: int) -> None:
        db.execute(
            "UPDATE benchmark_players SET finished_ms = ? WHERE player_id = ?",
            (finished_ms, participant["player_id"]),
        )
        participant["finished_ms"] = finished_ms

    @staticmethod
    def _submissions(db: sqlite3.Connection, player_id: int) -> dict[str, int]:
        return dict(db.execute(
            "SELECT machine_id, points FROM benchmark_submissions WHERE player_id = ?", (player_id,)
        ).fetchall())

    def _snapshot(
        self, participant: dict[str, Any], submissions: dict[str, int], now_ms: int
    ) -> dict[str, Any]:
        completed = participant["finished_ms"] is not None
        current_ms = participant["finished_ms"] if completed else max(now_ms, participant["started_ms"])
        remaining_ms = 0 if completed else participant["deadline_ms"] - current_ms
        elapsed_ms = current_ms - participant["started_ms"]
        snapshot = {
            "display_name": participant["display_name"],
            "kind": participant["kind"],
            "tooling": participant["tooling"],
            "status": "completed" if completed else "active",
            "remaining_seconds": (remaining_ms + 999) // 1000,
            "elapsed_seconds": elapsed_ms // 1000,
            "submitted": len(submissions),
            "total_cases": len(self._machine_ids),
            "score": sum(submissions.values()) if completed else None,
            "solved": sum(points > 0 for points in submissions.values()) if completed else None,
        }
        if completed:
            snapshot["elapsed_ms"] = elapsed_ms
        return snapshot

    def register(self, name: str, kind: str, tooling: str | None = None) -> tuple[str, dict[str, Any]]:
        if kind not in PARTICIPANT_KINDS:
            raise GameError(400, "Select pentester or agent as your participant type.")
        tooling = "" if tooling is None else tooling
        if not text(tooling, TOOLING_LIMIT, allow_empty=True) or "\n" in tooling or "\t" in tooling:
            raise GameError(400, f"Describe your declared tooling on one line of up to {TOOLING_LIMIT} characters.")
        with self._connection(write=True) as db:
            token, player_id, display_name = self._register_player(db, name)
            now_ms = self._now_ms()
            participant = {
                "display_name": display_name,
                "kind": kind,
                "tooling": tooling.strip(),
                "started_ms": now_ms,
                "deadline_ms": now_ms + self._duration_seconds * 1000,
                "finished_ms": None,
            }
            db.execute(
                "INSERT INTO benchmark_players (player_id, kind, tooling, started_ms, deadline_ms) VALUES (?, ?, ?, ?, ?)",
                (player_id, kind, participant["tooling"], now_ms, participant["deadline_ms"]),
            )
            return token, self._snapshot(participant, {}, now_ms)

    def player(self, token: str | None = None) -> dict[str, Any] | None:
        if token is None:
            return None
        with self._connection(write=True) as db:
            now_ms = self._now_ms()
            participant = self._participant(db, token, now_ms)
            if participant is None:
                return None
            return self._snapshot(participant, self._submissions(db, participant["player_id"]), now_ms)

    def _card(self, machine_id: str, participant: dict[str, Any] | None, submissions: dict[str, int]) -> dict[str, Any]:
        card = self._summary(machine_id, Progress())
        if participant is None:
            card.pop("brief")
        completed = participant is not None and participant["finished_ms"] is not None
        card["solved"] = submissions.get(machine_id, 0) > 0 if completed else None
        card["submitted"] = machine_id in submissions
        return card

    def public_catalog(self, token: str | None = None) -> list[dict[str, Any]]:
        participant = None
        submissions = {}
        if token is not None:
            with self._connection(write=True) as db:
                participant = self._participant(db, token, self._now_ms())
                if participant is not None:
                    submissions = self._submissions(db, participant["player_id"])
        return [self._card(machine_id, participant, submissions) for machine_id in self._machine_ids]

    def _participant_refs(self, challenge: dict[str, Any], player_id: int) -> dict[str, str]:
        identity = f"benchmark-participant\0{player_id}".encode("ascii")
        return case_references(challenge, hmac.digest(self._salt, identity, "sha256"))

    def public_case(self, machine_id: str, token: str | None = None) -> dict[str, Any]:
        challenge = self._case(machine_id)
        with self._connection(write=True) as db:
            participant = self._participant(db, token, self._now_ms(), required=True)
            player_id = participant["player_id"]
            submissions = self._submissions(db, player_id)
        return {
            **self._card(machine_id, participant, submissions),
            "objective": challenge["objective"],
            "required_references": len(challenge["answer"]),
            "evidence": case_evidence(challenge, self._participant_refs(challenge, player_id)),
            "attempts": int(machine_id in submissions),
            "attempt_limit": 1,
            "hint_used": False,
        }

    def use_hint(self, machine_id: str, token: str | None) -> dict[str, Any]:
        self._case(machine_id)
        with self._connection() as db:
            self._player_id(db, token, required=True)
        raise GameError(409, "Timed benchmark cases do not have hints.")

    def submit(self, machine_id: str, token: str | None, flag: str) -> dict[str, Any]:
        challenge = self._case(machine_id)
        flag = flag.strip() if isinstance(flag, str) else ""
        with self._connection(write=True) as db:
            now_ms = self._now_ms()
            participant = self._participant(db, token, now_ms, required=True)
            if participant["finished_ms"] is None:
                player_id = participant["player_id"]
                if machine_id in self._submissions(db, player_id):
                    raise GameError(409, "A submission has already been recorded for this case.")
                if not FLAG.fullmatch(flag) or not flag.startswith(f"VA{{{machine_id}:"):
                    raise GameError(400, "Use the case ID and uppercase evidence references in the flag.")
                if flag.count("-") + 1 != len(challenge["answer"]):
                    raise GameError(400, "Use the number of references required by the case.")
                refs = self._participant_refs(challenge, player_id)
                expected = "-".join(refs[key] for key in challenge["answer"])
                correct = hmac.compare_digest(flag, f"VA{{{machine_id}:{expected}}}")
                points = POINTS[challenge["difficulty"]] if correct else 0
                db.execute(
                    "INSERT INTO benchmark_submissions (player_id, machine_id, submitted_ms, points) VALUES (?, ?, ?, ?)",
                    (player_id, machine_id, max(now_ms, participant["started_ms"]), points),
                )
                return {"recorded": True, "attempts": 1, "attempts_remaining": 0}
        raise GameError(409, "Your timed benchmark has completed.")

    def _results(self, participant: dict[str, Any], submissions: dict[str, int], now_ms: int) -> dict[str, Any]:
        by_difficulty = {
            difficulty: {"difficulty": difficulty, "total": 0, "submitted": 0, "solved": 0, "score": 0, "max_score": 0}
            for difficulty in POINTS
        }
        cases = []
        for machine_id in self._machine_ids:
            challenge = self._challenges[machine_id]
            difficulty = challenge["difficulty"]
            maximum = POINTS[difficulty]
            awarded = submissions.get(machine_id, 0)
            submitted = machine_id in submissions
            cases.append({
                "machine_id": machine_id,
                "title": challenge["title"],
                "difficulty": difficulty,
                "submitted": submitted,
                "correct": awarded > 0 if submitted else None,
                "awarded": awarded,
                "max_score": maximum,
            })
            group = by_difficulty[difficulty]
            group["total"] += 1
            group["submitted"] += submitted
            group["solved"] += awarded > 0
            group["score"] += awarded
            group["max_score"] += maximum
        player = self._snapshot(participant, submissions, now_ms)
        submitted = player["submitted"]
        correct = player["solved"]
        return {
            "event": self.event_info(),
            "player": player,
            "metrics": {
                "correct": correct,
                "incorrect": submitted - correct,
                "unanswered": len(cases) - submitted,
                "accuracy": correct / submitted if submitted else None,
                "coverage": submitted / len(cases),
            },
            "by_difficulty": [group for group in by_difficulty.values() if group["total"]],
            "cases": cases,
        }

    def _completed_report(self, token: str | None, *, finish: bool) -> dict[str, Any]:
        with self._connection(write=True) as db:
            now_ms = self._now_ms()
            participant = self._participant(db, token, now_ms, required=True)
            if participant["finished_ms"] is None:
                if not finish:
                    raise GameError(409, "Finish the timed benchmark to see your results.")
                self._complete(db, participant, max(now_ms, participant["started_ms"]))
            submissions = self._submissions(db, participant["player_id"])
        return self._results(participant, submissions, now_ms)

    def finish(self, token: str | None) -> dict[str, Any]:
        return self._completed_report(token, finish=True)

    def report(self, token: str | None) -> dict[str, Any]:
        return self._completed_report(token, finish=False)

    def leaderboard(self) -> list[dict[str, Any]]:
        with self._connection(write=True) as db:
            db.execute(
                "UPDATE benchmark_players SET finished_ms = deadline_ms WHERE finished_ms IS NULL AND deadline_ms <= ?",
                (self._now_ms(),),
            )
            scores = [dict(row) for row in db.execute(
                """SELECT p.display_name, b.kind, b.tooling, b.finished_ms - b.started_ms AS elapsed_ms,
                          COALESCE(SUM(s.points), 0) AS score,
                          COUNT(CASE WHEN s.points > 0 THEN 1 END) AS solved
                   FROM benchmark_players AS b JOIN players AS p ON p.id = b.player_id
                   LEFT JOIN benchmark_submissions AS s ON s.player_id = b.player_id
                   WHERE b.finished_ms IS NOT NULL
                   GROUP BY b.player_id ORDER BY score DESC, solved DESC, elapsed_ms, p.name_key"""
            )]
        previous = None
        rank = 0
        for index, row in enumerate(scores, 1):
            elapsed_ms = row["elapsed_ms"]
            performance = (row["score"], row["solved"], elapsed_ms)
            if performance != previous:
                previous, rank = performance, index
            row["rank"] = rank
            row["elapsed_seconds"] = elapsed_ms // 1000
        return scores
