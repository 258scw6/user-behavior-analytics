"""Small offline HTTP server for the single-page dashboard (stdlib only)."""

from __future__ import annotations

import json
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import __version__
from .service import WarehouseNotReady, get_dashboard_payload, get_health

WEB_DIR = Path(__file__).resolve().parent / "web"

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/static/favicon.svg": ("favicon.svg", "image/svg+xml"),
}


class DashboardServer(ThreadingHTTPServer):
    """Threaded localhost server carrying the warehouse path and web root."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        *,
        database_path: str | Path,
        web_dir: str | Path = WEB_DIR,
        verbose: bool = False,
    ) -> None:
        self.database_path = Path(database_path)
        self.web_dir = Path(web_dir)
        self.verbose = verbose
        super().__init__(server_address, DashboardHandler)

class DashboardHandler(BaseHTTPRequestHandler):
    """Serve static assets, a JSON API, and no user-controlled file paths."""

    server_version = f"UBA/{__version__}"
    server: DashboardServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        if self.server.verbose:
            sys.stderr.write("[http] " + (format % args) + "\n")

    def _common_headers(self, content_type: str, length: int, *, cache: bool = False) -> None:
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; base-uri 'none'",
        )
        self.send_header("Cache-Control", "no-cache" if cache else "no-store")

    def _send_bytes(self, status: int, body: bytes, content_type: str, *, cache: bool = False) -> None:
        self.send_response(status)
        self._common_headers(content_type, len(body), cache=cache)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        path = urlsplit(self.path).path
        if path == "/api/health":
            try:
                self._send_json(HTTPStatus.OK, get_health(self.server.database_path))
            except WarehouseNotReady as exc:
                self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"status": "not_ready", "detail": str(exc)})
            except Exception as exc:  # pragma: no cover - defensive boundary
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"status": "error", "detail": str(exc)})
            return
        if path == "/api/dashboard":
            try:
                self._send_json(HTTPStatus.OK, get_dashboard_payload(self.server.database_path))
            except WarehouseNotReady as exc:
                self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"status": "not_ready", "detail": str(exc)})
            except Exception as exc:  # pragma: no cover - defensive boundary
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"status": "error", "detail": str(exc)})
            return
        static_entry = STATIC_FILES.get(path)
        if static_entry is not None:
            filename, content_type = static_entry
            asset = self.server.web_dir / filename
            try:
                body = asset.read_bytes()
            except OSError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                return
            self._send_bytes(HTTPStatus.OK, body, content_type, cache=True)
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found", "path": path})


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    database_path: str | Path = "data/warehouse/uba.duckdb",
    *,
    web_dir: str | Path = WEB_DIR,
    verbose: bool = False,
) -> DashboardServer:
    """Create (but do not start) a configured dashboard server."""
    return DashboardServer(
        (host, port),
        database_path=database_path,
        web_dir=web_dir,
        verbose=verbose,
    )
