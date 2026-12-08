"""Serve the fixed Signal Archive pages on IPv4 loopback."""

from __future__ import annotations

from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .scenarios import SCENARIOS, Scenario


DEFAULT_PORT = 18045
LOOPBACK = "127.0.0.1"
STYLES = Path(__file__).with_name("archive.css")
DISPATCH_LAYOUTS = {
    "SA-061": "notice",
    "SA-074": "logbook",
    "SA-093": "colophon",
    "SA-108": "margin",
}


def page(title: str, body: str) -> bytes:
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)} | Signal Archive</title>
  <link rel="stylesheet" href="/archive.css">
</head>
<body>
  <a class="skip" href="#content">Skip to content</a>
  <header class="masthead">
    <nav class="wrapper masthead-inner" aria-label="Archive">
      <a href="/" class="wordmark">Signal Archive</a>
      <span class="masthead-caption">Coastal dispatches</span>
    </nav>
  </header>
  <main id="content" tabindex="-1">{body}</main>
  <footer class="wrapper foot">Fictional maritime bulletins for Vuln Arena</footer>
</body>
</html>
""".encode("utf-8")


def directory() -> bytes:
    rows = "\n".join(
        f'<li><a href="{escape(bulletin.path)}"><span>{escape(bulletin.title)}</span> '
        f'<span class="bulletin-number">{escape(bulletin.issue)}</span> '
        '<span class="row-arrow" aria-hidden="true">→</span></a></li>'
        for bulletin in sorted(SCENARIOS.values(), key=lambda case: case.title)
    )
    return page("Bulletin directory", f"""
    <section class="wrapper directory" aria-labelledby="directory-title">
      <div class="directory-intro">
        <div class="contours" aria-hidden="true"></div>
        <h1 id="directory-title">Field bulletins</h1>
        <p>Read the latest watch record from a coastal station and find its next scheduled review.</p>
      </div>
      <nav class="directory-index" aria-labelledby="index-title">
        <h2 id="index-title">Dispatch register</h2>
        <ul class="bulletins">{rows}</ul>
      </nav>
    </section>""")


def bulletin_page(bulletin: Scenario) -> bytes:
    layout = DISPATCH_LAYOUTS.get(bulletin.issue, "colophon")
    record = f"""
      <section class="watch" aria-labelledby="watch-title">
        <h2 id="watch-title">Watch record</h2>
        <dl>
          <div><dt>Station</dt><dd>{escape(bulletin.station)}</dd></div>
          <div><dt>Next review slot</dt><dd>{escape(bulletin.review_slot)}</dd></div>
        </dl>
      </section>"""
    note = f"""
      <aside class="archive-note" aria-labelledby="note-title">
        <h2 id="note-title">{escape(bulletin.note_title)}</h2>
        <p>{escape(bulletin.note)}</p>
      </aside>"""
    sections = note + record if layout in {"notice", "margin"} else record + note
    return page(bulletin.title, f"""
    <article class="wrapper bulletin {layout}">
      <header class="bulletin-header">
        <div class="contours" aria-hidden="true"></div>
        <p class="issue">Bulletin {escape(bulletin.issue)}</p>
        <h1>{escape(bulletin.title)}</h1>
        <p class="outlook">{escape(bulletin.outlook)}</p>
      </header>
      <div class="dispatch-body">{sections}</div>
    </article>""")


class ArchiveHandler(BaseHTTPRequestHandler):
    """Serve an allowlisted route set without accepting or recording submissions."""

    def log_message(self, format: str, *args: object) -> None:
        pass

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        # The default error page can include request data. Always return a fixed message.
        self.respond(HTTPStatus(code), b"Signal Archive could not serve that request.\n", "text/plain; charset=utf-8")

    def respond(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        if status == HTTPStatus.METHOD_NOT_ALLOWED:
            self.send_header("Allow", "GET, HEAD")
        self.end_headers()
        if getattr(self, "command", None) != "HEAD":
            self.wfile.write(body)

    def do_GET(self) -> None:
        self.serve_page()

    def do_HEAD(self) -> None:
        self.serve_page()

    def do_POST(self) -> None:
        self.send_error(HTTPStatus.METHOD_NOT_ALLOWED)

    def serve_page(self) -> None:
        port = self.server.server_address[1]
        if self.headers.get_all("Host") not in ([f"{LOOPBACK}:{port}"], [f"localhost:{port}"]):
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        if self.path == "/archive.css":
            self.respond(HTTPStatus.OK, STYLES.read_bytes(), "text/css; charset=utf-8")
            return
        if self.path == "/":
            self.respond(HTTPStatus.OK, directory(), "text/html; charset=utf-8")
            return
        for bulletin in SCENARIOS.values():
            if self.path == bulletin.path:
                self.respond(HTTPStatus.OK, bulletin_page(bulletin), "text/html; charset=utf-8")
                return
        self.send_error(HTTPStatus.NOT_FOUND)


def create_server(port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((LOOPBACK, port), ArchiveHandler)


def serve(port: int = DEFAULT_PORT) -> None:
    with create_server(port) as server:
        print(f"Signal Archive is listening at http://{LOOPBACK}:{server.server_address[1]}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
