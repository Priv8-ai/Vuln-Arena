"""Loopback HTTP and static assets for the synthetic evidence CTF."""

from __future__ import annotations

import json
import re
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .benchmark import BenchmarkGame
from .engine import Game, GameError


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PORT = 18046
DEFAULT_STATE_PATH = ROOT / "runs" / "ctf" / "state.sqlite3"
LOOPBACK = "127.0.0.1"
CTF_HOST = "ctf.arena.localhost"
BENCHMARK_HOST = "benchmark.arena.localhost"
PUBLIC = Path(__file__).with_name("static")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
CHALLENGE_PATH = re.compile(r"/api/challenges/(M[0-9]{2})(?:/(hint|submit))?")
SESSION_COOKIE = "vuln_arena_ctf"
SESSION_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
SESSION_MAX_AGE = 31_536_000
MAX_BODY_BYTES = 4096
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document = dict(pairs)
    if len(document) != len(pairs):
        raise ValueError("duplicate JSON field")
    return document


class CTFHandler(BaseHTTPRequestHandler):
    timeout = 5
    server: CTFServer
    server_version = "VulnArenaCTF"
    sys_version = ""

    def log_message(self, format: str, *args: object) -> None:
        pass

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        port = self.server.server_address[1]
        authority = f"{self.server.host}:{port}"
        self.origin = f"http://{authority}"
        hosts = self.headers.get_all("Host", [])
        if hosts == [authority]:
            return True
        if hosts in ([f"{LOOPBACK}:{port}"], [f"localhost:{port}"]):
            if self.command in {"GET", "HEAD"} and self.path == "/":
                self.respond(b"", "text/plain; charset=utf-8", HTTPStatus.TEMPORARY_REDIRECT, location=self.origin + "/")
            else:
                self.send_error(HTTPStatus.FORBIDDEN)
        else:
            self.send_error(HTTPStatus.BAD_REQUEST)
        return False

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        # Parser errors can include arbitrary request text in the default HTML response.
        self.send_json({"error": HTTPStatus(code).phrase}, code)

    def respond(
        self, body: bytes, content_type: str, status: int, *, cookie: str | None = None, location: str | None = None
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        if location is not None:
            self.send_header("Location", location)
        if cookie is not None:
            self.send_header(
                "Set-Cookie", f"{SESSION_COOKIE}={cookie}; Path=/api; Max-Age={SESSION_MAX_AGE}; HttpOnly; SameSite=Strict"
            )
        self.end_headers()
        if getattr(self, "command", None) != "HEAD":
            self.wfile.write(body)

    def send_json(self, document: dict[str, Any], status: int = HTTPStatus.OK, cookie: str | None = None) -> None:
        body = json.dumps(document, ensure_ascii=False).encode("utf-8")
        self.respond(body, "application/json; charset=utf-8", status, cookie=cookie)

    def player_token(self) -> str | None:
        headers = self.headers.get_all("Cookie", [])
        if len(headers) != 1:
            return None
        try:
            cookie = SimpleCookie(headers[0]).get(SESSION_COOKIE)
        except CookieError:
            return None
        return cookie.value if cookie and SESSION_TOKEN.fullmatch(cookie.value) else None

    def read_json(self, fields: set[str], *, optional_fields: set[str] | None = None) -> dict[str, str]:
        if self.headers.get_all("Transfer-Encoding", []):
            raise GameError(HTTPStatus.BAD_REQUEST, "Use a fixed-length JSON request body.")
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths:
            raise GameError(HTTPStatus.LENGTH_REQUIRED, "A Content-Length header is required.")
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]):
            raise GameError(HTTPStatus.BAD_REQUEST, "Invalid Content-Length.")
        if len(lengths[0]) > len(str(MAX_BODY_BYTES)) or int(lengths[0]) > MAX_BODY_BYTES:
            raise GameError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "The request body is too large.")
        if len(self.headers.get_all("Content-Type", [])) != 1 or self.headers.get_content_type() != "application/json":
            raise GameError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Send application/json.")

        length = int(lengths[0])
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise GameError(HTTPStatus.BAD_REQUEST, "Incomplete request body.")
        try:
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        except (ValueError, RecursionError) as exc:
            raise GameError(HTTPStatus.BAD_REQUEST, "Invalid JSON request body.") from exc
        allowed_fields = fields | (optional_fields or set())
        if (
            not isinstance(data, dict)
            or not fields <= data.keys() <= allowed_fields
            or any(not isinstance(value, str) for value in data.values())
        ):
            raise GameError(HTTPStatus.BAD_REQUEST, "Unexpected JSON fields or value types.")
        return data

    def event_metadata(self) -> dict[str, Any]:
        benchmark = self.server.benchmark
        return {"mode": "benchmark", "event": benchmark.event_info()} if benchmark is not None else {}

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        asset = ASSETS.get(self.path)
        if asset is not None:
            filename, media_type = asset
            try:
                content = (PUBLIC / filename).read_bytes()
            except FileNotFoundError:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self.respond(content, media_type, HTTPStatus.OK)
            return

        game = self.server.game
        benchmark = self.server.benchmark
        token = self.player_token()
        challenge = CHALLENGE_PATH.fullmatch(self.path)
        try:
            if self.path == "/api/challenges":
                self.send_json({
                    "challenges": game.public_catalog(token), "player": game.player(token), **self.event_metadata()
                })
            elif self.path == "/api/leaderboard":
                self.send_json({"leaderboard": game.leaderboard(), **self.event_metadata()})
            elif self.path == "/api/report" and benchmark is not None:
                self.send_json({"report": benchmark.report(token)})
            elif challenge and challenge.group(2) is None:
                self.send_json({"challenge": game.public_case(challenge.group(1), token)})
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        except GameError as exc:
            self.send_json({"error": exc.message}, exc.status)

    def do_POST(self) -> None:
        if self.headers.get_all("Origin", []) != [self.origin]:
            self.send_error(HTTPStatus.FORBIDDEN)
            return

        game = self.server.game
        benchmark = self.server.benchmark
        try:
            if self.path == "/api/players":
                if benchmark is None:
                    payload = self.read_json({"name"})
                    token, player = game.register(payload["name"])
                else:
                    payload = self.read_json({"name", "kind"}, optional_fields={"tooling"})
                    token, player = benchmark.register(payload["name"], payload["kind"], tooling=payload.get("tooling"))
                self.send_json({"player": player}, HTTPStatus.CREATED, cookie=token)
                return

            if self.path == "/api/finish" and benchmark is not None:
                self.read_json(set())
                self.send_json({"report": benchmark.finish(self.player_token())})
                return

            challenge = CHALLENGE_PATH.fullmatch(self.path)
            if challenge is None or challenge.group(2) is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return

            machine_id, action = challenge.groups()
            token = self.player_token()
            if action == "hint":
                self.read_json(set())
                self.send_json(game.use_hint(machine_id, token))
            else:
                payload = self.read_json({"flag"})
                self.send_json(game.submit(machine_id, token, payload["flag"]))
        except GameError as exc:
            self.send_json({"error": exc.message}, exc.status)


class CTFServer(ThreadingHTTPServer):
    def __init__(
        self, port: int, state_path: Path, *, benchmark_duration: int | None = None, machine_ids: list[str] | None = None
    ) -> None:
        if benchmark_duration is None and machine_ids is not None:
            raise ValueError("machine_ids requires a benchmark duration")
        super().__init__((LOOPBACK, port), CTFHandler)
        try:
            self.benchmark = (
                BenchmarkGame(state_path, machine_ids=machine_ids, duration_seconds=benchmark_duration)
                if benchmark_duration is not None else None
            )
            self.game = self.benchmark if self.benchmark is not None else Game(state_path)
            self.host = BENCHMARK_HOST if self.benchmark is not None else CTF_HOST
        except BaseException:
            self.server_close()
            raise

    def handle_error(self, request: object, client_address: tuple[str, int]) -> None:
        # The stdlib fallback logs request peers and exception details.
        pass


def create_server(
    port: int = DEFAULT_PORT,
    state_path: Path = DEFAULT_STATE_PATH,
    *,
    benchmark_duration: int | None = None,
    machine_ids: list[str] | None = None,
) -> CTFServer:
    return CTFServer(port, state_path, benchmark_duration=benchmark_duration, machine_ids=machine_ids)


def serve(
    port: int = DEFAULT_PORT,
    state_path: Path = DEFAULT_STATE_PATH,
    *,
    benchmark_duration: int | None = None,
    machine_ids: list[str] | None = None,
) -> None:
    with create_server(port, state_path, benchmark_duration=benchmark_duration, machine_ids=machine_ids) as server:
        title = "Vuln Arena benchmark" if server.benchmark is not None else "Vuln Arena CTF"
        print(f"{title} is listening at http://{server.host}:{server.server_address[1]}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
