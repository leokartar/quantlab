"""HTTP server: localhost only, one random token for every request."""
from __future__ import annotations

import hmac
import http.client
import json
import secrets
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from qlab.manager import api, backup_api, library, preferences
from qlab.manager.api import App, Busy

ROUTES = {**api.ROUTES, **library.ROUTES, **preferences.ROUTES, **backup_api.ROUTES}
HOST = "127.0.0.1"
TOKEN_HEADER = "X-QL-Token"
MAX_BODY_BYTES = 1 << 20
PAGE = Path(__file__).with_name("manager.html")


class ManagerServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, app: App, port: int = 0) -> None:
        super().__init__((HOST, port), Handler)
        self.app, self.token = app, secrets.token_urlsafe(32)

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.server_port}/?token={self.token}"


class Handler(BaseHTTPRequestHandler):
    server: ManagerServer

    def log_message(self, *args: object) -> None:
        """Keep the terminal quiet."""

    def _send(self, status: HTTPStatus, body: bytes, kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: HTTPStatus, data: dict) -> None:
        self._send(status, json.dumps(data).encode())

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= MAX_BODY_BYTES:
            raise ValueError("Request is too large")
        body = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(body, dict):
            raise ValueError("Request body must be a JSON object")
        return body

    def _handle(self, method: str) -> None:
        url = urlsplit(self.path)
        allowed = {f"{HOST}:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        if self.headers.get("Host") not in allowed:  # blocks DNS rebinding
            self._json(HTTPStatus.FORBIDDEN, {"error": "Wrong host"})
            return
        page = method == "GET" and url.path == "/"
        given = parse_qs(url.query).get("token", [""])[0] if page else self.headers.get(TOKEN_HEADER, "")
        if not hmac.compare_digest(given.encode(), self.server.token.encode()):
            self._json(HTTPStatus.UNAUTHORIZED, {"error": "Missing or wrong token"})
            return
        if page:
            self._send(HTTPStatus.OK, PAGE.read_bytes(), "text/html")
            return
        route = ROUTES.get((method, url.path))
        if route is None:
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        try:
            self._json(HTTPStatus.OK, route(self.server.app, self._body() if method == "POST" else {}))
        except Busy as error:
            self._json(HTTPStatus.CONFLICT, {"error": str(error)})
        except ValueError as error:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        except (OSError, http.client.HTTPException) as error:
            self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(error)})

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")
