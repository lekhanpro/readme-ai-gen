"""Serve the web studio and its API locally, without the Vercel CLI.

Usage: python scripts/dev_server.py [port]
"""

from __future__ import annotations

import json
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api.generate import handler as ApiHandler  # noqa: E402

STATIC_FILES = {"/", "/index.html", "/app.js", "/styles.css"}
HEADERS = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))["headers"][0]["headers"]


class DevHandler(SimpleHTTPRequestHandler):
    """Route /api/generate to the serverless handler and serve the static page."""

    _read_json = ApiHandler._read_json
    _write_json = ApiHandler._write_json
    do_OPTIONS = ApiHandler.do_OPTIONS
    do_POST = ApiHandler.do_POST

    def do_GET(self) -> None:  # noqa: N802
        """Serve the health payload or one of the public static files."""
        path = self.path.split("?", 1)[0]
        if path == "/api/generate":
            ApiHandler.do_GET(self)
        elif path in STATIC_FILES:
            super().do_GET()
        else:
            self.send_error(404)

    def end_headers(self) -> None:
        """Send the production headers, so that Content-Security-Policy problems show up locally."""
        for header in HEADERS:
            self.send_header(header["key"], header["value"])
        super().end_headers()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(DevHandler, directory=str(ROOT)))
    print(f"readme-ai-gen studio: http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
