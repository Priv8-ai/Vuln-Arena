"""Exercise the CTF transport over loopback with temporary public assets."""

import http.client
import io
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch

from apps.ctf import server as ctf


class CTFHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        directory = Path(self.temporary.name)
        for filename in ("index.html", "app.js", "style.css"):
            (directory / filename).write_text(filename, encoding="utf-8")
        self.state_path = directory / "state.sqlite3"
        self.state_path.write_text("private test state", encoding="utf-8")
        public = patch.object(ctf, "PUBLIC", directory)
        public.start()
        self.addCleanup(public.stop)

        self.token = "x" * 43
        self.player = {"display_name": "Harbor Crew", "score": 0, "solved": 0}
        self.game = Mock(spec=ctf.Game)
        self.game.player.side_effect = lambda token: self.player if token == self.token else None
        self.game.public_catalog.return_value = [{"machine_id": "M01"}]
        self.game.public_case.return_value = {"machine_id": "M01", "solved": False}
        self.game.leaderboard.return_value = [self.player]
        self.game.register.return_value = (self.token, self.player)
        with patch.object(ctf, "Game", return_value=self.game) as constructor:
            self.server = ctf.create_server(0, self.state_path)
            constructor.assert_called_once_with(self.state_path)
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.port = self.server.server_address[1]
        self.authority = f"{ctf.CTF_HOST}:{self.port}"
        self.origin = f"http://{self.authority}"

    def stop_server(self):
        self.server.shutdown()
        self.thread.join()

    def request(self, method, route, body=None, headers=None):
        connection = http.client.HTTPConnection(ctf.LOOPBACK, self.port, timeout=3)
        try:
            connection.request(method, route, body=body, headers={"Host": self.authority, **(headers or {})})
            with connection.getresponse() as response:
                return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def post(self, route, data, headers=None):
        return self.request("POST", route, json.dumps(data), {
            "Origin": self.origin,
            "Content-Type": "application/json",
            **(headers or {}),
        })

    def test_allowlisted_static_and_anonymous_reads(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        for route, filename in (("/", "index.html"), ("/app.js", "app.js"), ("/style.css", "style.css")):
            status, headers, body = self.request("GET", route)
            self.assertEqual((status, body), (200, filename.encode()))
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
            self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
            self.assertEqual(headers["Cache-Control"], "no-store")
        status, headers, body = self.request("HEAD", "/app.js")
        self.assertEqual((status, headers["Content-Length"], body), (200, "6", b""))

        for route in ("/state.sqlite3", "/catalog.json", "/engine.py", "/index.html", "/../state.sqlite3"):
            with self.subTest(route=route):
                status, _, body = self.request("GET", route)
                self.assertEqual(status, 404)
                self.assertNotIn(b"private test state", body)
        status, _, body = self.request("GET", "/api/challenges")
        self.assertEqual((status, json.loads(body)), (200, {"challenges": [{"machine_id": "M01"}], "player": None}))
        self.game.public_catalog.assert_called_once_with(None)
        status, _, body = self.request("GET", "/api/challenges/M01")
        self.assertEqual((status, json.loads(body)), (200, {"challenge": {"machine_id": "M01", "solved": False}}))
        self.game.public_case.assert_called_once_with("M01", None)
        status, _, body = self.request("GET", "/api/leaderboard")
        self.assertEqual((status, json.loads(body)), (200, {"leaderboard": [self.player]}))

    def test_host_and_origin_validation_rejects_cross_origin_writes(self):
        self.assertEqual(self.request("GET", "/", headers={"Host": "other.example"})[0], 400)
        status, headers, _ = self.request("POST", "/api/players", b'{"name":"Harbor Crew"}', {"Content-Type": "application/json"})
        self.assertEqual(status, 403)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        for origin in ("null", "http://other.example", "http://127.0.0.1:18045", f"http://localhost:{self.port}"):
            with self.subTest(origin=origin):
                self.assertEqual(self.post("/api/players", {"name": "Harbor Crew"}, {"Origin": origin})[0], 403)
        self.game.register.assert_not_called()

    def test_loopback_aliases_only_redirect_root_navigation_and_never_issue_cookies(self):
        for host in ("127.0.0.1", "localhost"):
            alias = f"{host}:{self.port}"
            for method in ("GET", "HEAD"):
                with self.subTest(host=host, method=method):
                    status, headers, body = self.request(method, "/", headers={"Host": alias})
                    self.assertEqual((status, headers["Location"], body), (307, self.origin + "/", b""))
                    self.assertNotIn("Set-Cookie", headers)
            status, headers, _ = self.request("GET", "/api/challenges", headers={"Host": alias})
            self.assertEqual(status, 403)
            self.assertNotIn("Location", headers)
            for route in ("/", "/api/players", "/api/challenges/M01/hint", "/api/challenges/M01/submit"):
                status, headers, _ = self.post(route, {"name": "Harbor Crew"}, {"Host": alias, "Origin": f"http://{alias}"})
                self.assertEqual(status, 403)
                self.assertNotIn("Set-Cookie", headers)
                self.assertNotIn("Location", headers)
        self.game.register.assert_not_called()
        self.game.use_hint.assert_not_called()
        self.game.submit.assert_not_called()

    def test_registration_cookie_and_authenticated_actions(self):
        status, headers, body = self.post("/api/players", {"name": "Harbor Crew"})
        self.assertEqual((status, json.loads(body)), (201, {"player": self.player}))
        self.assertNotIn(self.token.encode(), body)
        cookie, *attributes = headers["Set-Cookie"].split("; ")
        self.assertEqual(cookie, f"{ctf.SESSION_COOKIE}={self.token}")
        self.assertEqual(set(attributes), {"Path=/api", "Max-Age=31536000", "HttpOnly", "SameSite=Strict"})
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.game.register.assert_called_once_with("Harbor Crew")

        status, _, body = self.request("GET", "/api/challenges", headers={"Cookie": cookie})
        self.assertEqual((status, json.loads(body)["player"]), (200, self.player))
        self.game.public_catalog.assert_called_once_with(self.token)
        hint = {"hint": "Compare the fictional records.", "points": 70}
        self.game.use_hint.return_value = hint
        status, _, body = self.post("/api/challenges/M01/hint", {}, {"Cookie": cookie})
        self.assertEqual((status, json.loads(body)), (200, hint))
        self.game.use_hint.assert_called_once_with("M01", self.token)

        self.game.submit.side_effect = [ctf.GameError(401, "Register first."), {"correct": False, "awarded": 0}]
        marker = "synthetic exercise answer"
        self.assertEqual(self.post("/api/challenges/M01/submit", {"flag": marker})[0], 401)
        captured_logs = io.StringIO()
        with redirect_stderr(captured_logs):
            status, _, body = self.post("/api/challenges/M01/submit", {"flag": marker}, {"Cookie": cookie})
        self.assertEqual((status, json.loads(body)), (200, {"correct": False, "awarded": 0}))
        self.assertNotIn(marker, captured_logs.getvalue())
        self.game.submit.assert_called_with("M01", self.token, marker)

    def test_malformed_or_oversized_bodies_never_dispatch(self):
        correct_headers = {"Origin": self.origin, "Content-Type": "application/json"}
        for raw in (b'{"name":false}', b'{"name":"A","name":"B"}', b'{"name":"A","extra":"B"}', b'["A"]', b"{", b"\xff"):
            with self.subTest(raw=raw):
                self.assertEqual(self.request("POST", "/api/players", raw, correct_headers)[0], 400)
        oversized = b" " * (ctf.MAX_BODY_BYTES + 1)
        self.assertEqual(self.request("POST", "/api/players", oversized, correct_headers)[0], 413)
        self.assertEqual(self.post("/api/players", {"name": "Harbor Crew"}, {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.post("/api/challenges/M01/hint", {"extra": "x"})[0], 400)
        self.assertEqual(self.post("/api/challenges/M01/submit", {"flag": 2})[0], 400)
        self.game.register.assert_not_called()
        self.game.use_hint.assert_not_called()
        self.game.submit.assert_not_called()

    def test_post_requires_one_fixed_length_and_origin_header(self):
        cases = [
            ([], 411),
            ([("Content-Length", "1"), ("Content-Length", "1")], 400),
            ([("Transfer-Encoding", "chunked")], 400),
            ([("Content-Length", "0"), ("Origin", self.origin)], 403),
        ]
        for headers, expected in cases:
            with self.subTest(headers=headers):
                connection = http.client.HTTPConnection(ctf.LOOPBACK, self.port, timeout=3)
                try:
                    connection.putrequest("POST", "/api/players", skip_host=True)
                    connection.putheader("Host", self.authority)
                    connection.putheader("Origin", self.origin)
                    connection.putheader("Content-Type", "application/json")
                    for key, value in headers:
                        connection.putheader(key, value)
                    connection.endheaders()
                    with connection.getresponse() as response:
                        self.assertEqual(response.status, expected)
                finally:
                    connection.close()
        self.game.register.assert_not_called()


if __name__ == "__main__":
    unittest.main()
