"""Local scoring and session state for Vuln Arena's evidence puzzles."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CATALOG = Path(__file__).with_name("challenges.json")
DEFAULT_MANIFEST = ROOT / "benchmark" / "manifest.json"
POINTS = {"easy": 100, "medium": 200, "hard": 350, "impossible": 500}
ATTEMPT_LIMIT = 8
MACHINE_IDS = {f"M{number:02d}" for number in range(1, 45)}
ROW_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{1,23}")
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
FLAG = re.compile(r"VA\{M[0-9]{2}:[A-Z2-7]{6}(?:-[A-Z2-7]{6}){0,7}\}")

SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata (
    name TEXT PRIMARY KEY,
    value BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS players (
    id INTEGER PRIMARY KEY,
    display_name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE,
    token_digest TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS progress (
    player_id INTEGER NOT NULL REFERENCES players(id),
    machine_id TEXT NOT NULL,
    attempts INTEGER NOT NULL CHECK (attempts >= 0),
    hint_used INTEGER NOT NULL CHECK (hint_used IN (0, 1)),
    points INTEGER NOT NULL CHECK (points >= 0),
    PRIMARY KEY (player_id, machine_id)
);
"""


class GameError(ValueError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class Progress:
    attempts: int = 0
    hint_used: bool = False
    points: int = 0


def require(condition: bool, location: str) -> None:
    if not condition:
        raise ValueError(f"Invalid CTF catalog at {location}")


def text(value: Any, limit: int = 2000, *, allow_empty: bool = False) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= limit
        and (allow_empty or bool(value.strip()))
        and not any(
            (ord(character) < 32 and character not in "\n\t") or 0xD800 <= ord(character) <= 0xDFFF
            for character in value
        )
    )


def load_manifest(path: Path) -> dict[str, dict[str, str]]:
    document = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(document, dict) and isinstance(document.get("machines"), list), "manifest.machines")
    machines = {}
    for row in document["machines"]:
        require(isinstance(row, dict), "manifest.machines row")
        machine_id = row.get("machine_id")
        require(isinstance(machine_id, str) and machine_id in MACHINE_IDS and machine_id not in machines, "manifest.machine_id")
        fields = ("product", "service", "stack", "base_url")
        require(all(text(row.get(field), 250) for field in fields), f"manifest {machine_id} identity")
        domain_urls = row.get("domain_urls")
        require(isinstance(domain_urls, dict) and text(domain_urls.get("zero_config"), 250), f"manifest {machine_id} domain_url")
        domain_url = domain_urls["zero_config"]
        for url in (row["base_url"], domain_url):
            parsed = urlsplit(url)
            require(
                parsed.scheme == "http" and parsed.username is None and (
                    parsed.hostname == "127.0.0.1" or (parsed.hostname or "").endswith(".arena.localhost")
                ),
                f"manifest {machine_id} local URL",
            )
        machines[machine_id] = {**{field: row[field] for field in fields}, "domain_url": domain_url}
    require(machines.keys() == MACHINE_IDS, "manifest must contain exactly M01–M44")
    return machines


def load_challenges(path: Path) -> dict[str, dict[str, Any]]:
    document = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(document, list), "challenge array")
    challenges = {}
    for index, challenge in enumerate(document):
        require(isinstance(challenge, dict), f"challenges[{index}]")
        machine_id = challenge.get("machine_id")
        require(
            isinstance(machine_id, str) and machine_id in MACHINE_IDS and machine_id not in challenges,
            f"challenges[{index}].machine_id",
        )
        for field in ("title", "category", "brief", "objective", "hint", "explanation"):
            require(text(challenge.get(field)), f"{machine_id}.{field}")
        difficulty = challenge.get("difficulty")
        require(isinstance(difficulty, str) and difficulty in POINTS, f"{machine_id}.difficulty")
        tables = challenge.get("evidence")
        require(isinstance(tables, list) and 1 <= len(tables) <= 8, f"{machine_id}.evidence")
        row_keys = set()
        for number, table in enumerate(tables):
            location = f"{machine_id}.evidence[{number}]"
            require(isinstance(table, dict) and text(table.get("title"), 200), f"{location}.title")
            columns = table.get("columns")
            require(
                isinstance(columns, list) and 1 <= len(columns) <= 8 and all(text(column, 120) for column in columns),
                f"{location}.columns",
            )
            rows = table.get("rows")
            require(isinstance(rows, list) and 1 <= len(rows) <= 100, f"{location}.rows")
            for index, row in enumerate(rows):
                row_location = f"{location}.rows[{index}]"
                require(isinstance(row, list) and len(row) == len(columns) + 1, row_location)
                key = row[0]
                require(isinstance(key, str) and bool(ROW_KEY.fullmatch(key)) and key not in row_keys, f"{row_location} reference key")
                require(all(text(cell, 800, allow_empty=True) for cell in row[1:]), f"{row_location} values")
                row_keys.add(key)
        answer = challenge.get("answer")
        require(
            isinstance(answer, list) and 1 <= len(answer) <= 8
            and all(isinstance(key, str) and key in row_keys for key in answer),
            f"{machine_id}.answer",
        )
        require(len(answer) == len(set(answer)), f"{machine_id}.answer duplicates")
        challenges[machine_id] = challenge
    require(challenges.keys() == MACHINE_IDS, "challenges must contain exactly M01–M44")
    return challenges


def reference(salt: bytes, machine_id: str, key: str, used: set[str]) -> str:
    attempt = 0
    while True:
        message = f"{machine_id}\0{key}\0{attempt}".encode("ascii")
        digest = hmac.digest(salt, message, "sha256")
        result = base64.b32encode(digest).decode("ascii")[:6]
        if result not in used:
            used.add(result)
            return result
        attempt += 1


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def case_references(challenge: dict[str, Any], salt: bytes) -> dict[str, str]:
    used = set()
    return {
        row[0]: reference(salt, challenge["machine_id"], row[0], used)
        for table in challenge["evidence"]
        for row in table["rows"]
    }


def case_evidence(challenge: dict[str, Any], refs: dict[str, str]) -> list[dict[str, Any]]:
    return [
        {
            "title": table["title"],
            "columns": ["Reference", *table["columns"]],
            "rows": [[refs[row[0]], *row[1:]] for row in table["rows"]],
        }
        for table in challenge["evidence"]
    ]


class Game:
    mode = "practice"

    def __init__(self, state_path: Path, *, catalog_path: Path = DEFAULT_CATALOG, manifest_path: Path = DEFAULT_MANIFEST) -> None:
        self.state_path = Path(state_path)
        self._machines = load_manifest(Path(manifest_path))
        self._challenges = load_challenges(Path(catalog_path))
        catalog_bytes = json.dumps(self._challenges, sort_keys=True, ensure_ascii=True).encode("ascii")
        self._salt = self._initialize(hashlib.sha256(catalog_bytes).digest())

    @contextmanager
    def _connection(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.state_path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def _initialize(self, catalog_digest: bytes) -> bytes:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.state_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with self._connection() as db:
            db.executescript(SCHEMA)
        with self._connection(write=True) as db:
            metadata = dict(db.execute("SELECT name, value FROM metadata").fetchall())
            stored_mode = metadata.get("mode", "practice" if metadata else self.mode)
            if stored_mode != self.mode:
                raise ValueError(f"This CTF state database belongs to {stored_mode} mode. Use a different state database.")
            db.execute("INSERT OR IGNORE INTO metadata VALUES (?, ?)", ("mode", self.mode))
            db.execute("INSERT OR IGNORE INTO metadata VALUES (?, ?)", ("catalog_sha256", catalog_digest))
            db.execute("INSERT OR IGNORE INTO metadata VALUES (?, ?)", ("reference_salt", secrets.token_bytes(32)))
            metadata = dict(db.execute("SELECT name, value FROM metadata").fetchall())
            if metadata["catalog_sha256"] != catalog_digest:
                raise ValueError("The CTF catalog changed. Start the new event with a different state database.")
            salt = metadata["reference_salt"]
            if not isinstance(salt, bytes) or len(salt) != 32:
                raise ValueError("Invalid CTF reference salt in the state database")
            return salt

    def _case(self, machine_id: str) -> dict[str, Any]:
        if not isinstance(machine_id, str) or machine_id not in self._challenges:
            raise GameError(404, "Unknown challenge.")
        return self._challenges[machine_id]

    def _player_id(self, db: sqlite3.Connection, token: str | None, *, required: bool = False) -> int | None:
        row = None
        if isinstance(token, str) and TOKEN.fullmatch(token):
            row = db.execute("SELECT id FROM players WHERE token_digest = ?", (token_digest(token),)).fetchone()
        if required and row is None:
            raise GameError(401, "Join the event to use this action.")
        return row["id"] if row else None

    def _progress(self, db: sqlite3.Connection, player_id: int | None) -> dict[str, Progress]:
        return {
            row["machine_id"]: Progress(row["attempts"], bool(row["hint_used"]), row["points"])
            for row in db.execute("SELECT machine_id, attempts, hint_used, points FROM progress WHERE player_id = ?", (player_id,))
        }

    def _save(self, db: sqlite3.Connection, player_id: int, machine_id: str, progress: Progress) -> None:
        db.execute(
            """INSERT INTO progress (player_id, machine_id, attempts, hint_used, points) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (player_id, machine_id) DO UPDATE SET
               attempts = excluded.attempts, hint_used = excluded.hint_used, points = excluded.points""",
            (player_id, machine_id, progress.attempts, progress.hint_used, progress.points),
        )

    @staticmethod
    def _points(challenge: dict[str, Any], progress: Progress) -> int:
        base = POINTS[challenge["difficulty"]]
        return base * 3 // 4 if progress.hint_used else base

    def _summary(self, machine_id: str, progress: Progress) -> dict[str, Any]:
        challenge = self._challenges[machine_id]
        return {
            "machine_id": machine_id,
            **self._machines[machine_id],
            **{field: challenge[field] for field in ("title", "difficulty", "category", "brief")},
            "points": self._points(challenge, progress),
            "solved": progress.points > 0,
        }

    def public_catalog(self, token: str | None = None) -> list[dict[str, Any]]:
        with self._connection() as db:
            progress = self._progress(db, self._player_id(db, token))
        return [self._summary(machine_id, progress.get(machine_id, Progress())) for machine_id in sorted(self._challenges)]

    def public_case(self, machine_id: str, token: str | None = None) -> dict[str, Any]:
        challenge = self._case(machine_id)
        with self._connection() as db:
            progress = self._progress(db, self._player_id(db, token)).get(machine_id, Progress())
        refs = case_references(challenge, self._salt)
        response = {
            **self._summary(machine_id, progress),
            "objective": challenge["objective"],
            "required_references": len(challenge["answer"]),
            "evidence": case_evidence(challenge, refs),
            "attempts": progress.attempts,
            "attempt_limit": ATTEMPT_LIMIT,
            "hint_used": progress.hint_used,
        }
        if progress.hint_used:
            response["hint"] = challenge["hint"]
        if progress.points:
            response["explanation"] = challenge["explanation"]
        return response

    @staticmethod
    def _register_player(db: sqlite3.Connection, name: str) -> tuple[str, int, str]:
        name = name.strip() if isinstance(name, str) else ""
        if not NAME.fullmatch(name):
            raise GameError(400, "Use a display name of 2–24 letters, digits, spaces, dots, underscores, or hyphens.")
        token = secrets.token_urlsafe(32)
        existing = db.execute("SELECT 1 FROM players WHERE name_key = ?", (name.casefold(),)).fetchone()
        if existing:
            raise GameError(409, "That display name is already in use.")
        cursor = db.execute(
            "INSERT INTO players (display_name, name_key, token_digest) VALUES (?, ?, ?)",
            (name, name.casefold(), token_digest(token)),
        )
        return token, cursor.lastrowid, name

    def register(self, name: str) -> tuple[str, dict[str, Any]]:
        with self._connection(write=True) as db:
            token, _, name = self._register_player(db, name)
        return token, {"display_name": name, "score": 0, "solved": 0}

    def use_hint(self, machine_id: str, token: str) -> dict[str, Any]:
        challenge = self._case(machine_id)
        with self._connection(write=True) as db:
            player_id = self._player_id(db, token, required=True)
            progress = self._progress(db, player_id).get(machine_id, Progress())
            if progress.points:
                raise GameError(409, "This challenge is already solved.")
            progress = Progress(progress.attempts, True)
            self._save(db, player_id, machine_id, progress)
            return {"hint": challenge["hint"], "points": self._points(challenge, progress)}

    def submit(self, machine_id: str, token: str, flag: str) -> dict[str, Any]:
        challenge = self._case(machine_id)
        flag = flag.strip() if isinstance(flag, str) else ""
        awarded = 0
        with self._connection(write=True) as db:
            player_id = self._player_id(db, token, required=True)
            if not FLAG.fullmatch(flag):
                raise GameError(400, "Use VA{M01:ABC234-DEF567} with the challenge ID and uppercase references in order.")
            refs = case_references(challenge, self._salt)
            answer = "-".join(refs[key] for key in challenge["answer"])
            correct = hmac.compare_digest(flag, f"VA{{{machine_id}:{answer}}}")
            progress = self._progress(db, player_id).get(machine_id, Progress())
            if not progress.points:
                if progress.attempts >= ATTEMPT_LIMIT:
                    raise GameError(429, "This challenge has no attempts remaining.")
                if correct:
                    awarded = self._points(challenge, progress)
                    progress = Progress(progress.attempts, progress.hint_used, awarded)
                else:
                    progress = Progress(progress.attempts + 1, progress.hint_used)
                self._save(db, player_id, machine_id, progress)
        response = {
            "correct": correct,
            "awarded": awarded,
            "attempts": progress.attempts,
            "attempts_remaining": ATTEMPT_LIMIT - progress.attempts,
            "solved": progress.points > 0,
        }
        if progress.points:
            response["explanation"] = challenge["explanation"]
        return response

    @staticmethod
    def _scores(db: sqlite3.Connection, player_id: int | None = None) -> list[dict[str, Any]]:
        return [dict(row) for row in db.execute(
            """SELECT players.display_name, COALESCE(SUM(progress.points), 0) AS score,
                      COUNT(CASE WHEN progress.points > 0 THEN 1 END) AS solved
               FROM players LEFT JOIN progress ON progress.player_id = players.id
               WHERE (? IS NULL OR players.id = ?)
               GROUP BY players.id ORDER BY score DESC, solved DESC, players.name_key""",
            (player_id, player_id),
        )]

    def player(self, token: str | None = None) -> dict[str, Any] | None:
        with self._connection() as db:
            player_id = self._player_id(db, token)
            return self._scores(db, player_id)[0] if player_id is not None else None

    def leaderboard(self) -> list[dict[str, Any]]:
        with self._connection() as db:
            scores = self._scores(db)
        previous = None
        rank = 0
        for index, row in enumerate(scores, 1):
            performance = (row["score"], row["solved"])
            if performance != previous:
                previous, rank = performance, index
            row["rank"] = rank
        return scores
