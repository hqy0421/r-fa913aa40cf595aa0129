from __future__ import annotations

import argparse
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from intake.fields import DocumentError, decode_document
from service.routes import Response, Router
from service.workbench import Workbench


ROOT = Path(__file__).resolve().parents[1]
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/print.css": ("print.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/ui.js": ("ui.js", "text/javascript; charset=utf-8"),
    "/library.js": ("library.js", "text/javascript; charset=utf-8"),
    "/review.js": ("review.js", "text/javascript; charset=utf-8"),
    "/history.js": ("history.js", "text/javascript; charset=utf-8"),
    "/source-detail.js": ("source-detail.js", "text/javascript; charset=utf-8"),
    "/archive-audit.js": ("archive-audit.js", "text/javascript; charset=utf-8"),
    "/footprint.js": ("footprint.js", "text/javascript; charset=utf-8"),
    "/reconcile.js": ("reconcile.js", "text/javascript; charset=utf-8"),
}


class DeskHandler(BaseHTTPRequestHandler):
    server_version = "ArtifactOrigin/1"

    def log_message(self, fmt, *args):
        sys.stderr.write(f"{self.log_date_time_string()} {fmt % args}\n")

    def send_result(self, result, head=False):
        self.send_response(result.status)
        self.send_header("Content-Type", result.media)
        self.send_header("Content-Length", str(len(result.body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'",
        )
        for name, value in result.headers.items():
            self.send_header(name, value)
        self.end_headers()
        if not head:
            self.wfile.write(result.body)

    def read_result(self):
        path = urlsplit(self.path).path
        if path in ASSETS:
            filename, mime = ASSETS[path]
            return Response(200, mime, (ROOT / "web" / filename).read_bytes())
        if path == "/favicon.ico":
            return Response(204, "image/x-icon", b"")
        return self.server.router.dispatch("GET", self.path)

    def serve_read(self, head=False):
        try:
            result = self.read_result()
        except (OSError, sqlite3.Error) as error:
            self.log_error("%s", error)
            result = Response.problem(503, "storage", "local storage unavailable")
        self.send_result(result, head)

    def do_GET(self):
        self.serve_read()

    def do_HEAD(self):
        self.serve_read(head=True)

    def do_POST(self):
        origin = self.headers.get("Origin")
        local = f"http://127.0.0.1:{self.server.server_port}"
        if origin is not None and origin != local:
            self.send_result(Response.problem(403, "origin", "local workbench required"))
            return
        if self.headers.get_content_type() != "application/json":
            self.send_result(Response.problem(415, "type", "JSON body required"))
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= 131072:
                raise ValueError()
        except ValueError:
            self.send_result(Response.problem(400, "length", "invalid request length"))
            return
        try:
            payload = decode_document(self.rfile.read(length), "body")
            result = self.server.router.dispatch("POST", self.path, payload)
        except DocumentError as error:
            result = Response.problem(400, "document", error.detail)
        except sqlite3.Error as error:
            self.log_error("%s", error)
            result = Response.problem(503, "storage", "ledger unavailable")
        self.send_result(result)


def create_server(library, database, port):
    desk = Workbench(library, database)
    server = ThreadingHTTPServer(("127.0.0.1", port), DeskHandler)
    server.router = Router(desk)
    return server


def main():
    parser = argparse.ArgumentParser(description="Local build attribution desk")
    parser.add_argument("--port", type=int, default=8120)
    parser.add_argument("--db", type=Path, default=ROOT / ".local" / "editions.sqlite")
    args = parser.parse_args()
    with create_server(ROOT / "samples", args.db, args.port) as server:
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
