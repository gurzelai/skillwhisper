"""Local web dashboard: a tiny JSON API plus one static page, bound to 127.0.0.1 only."""

from __future__ import annotations

import json
import re
import secrets
import threading
import webbrowser
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from skillwhisper.scanner import Skill, index_path, read_index_extras
from skillwhisper.store import check_editable, load, rescan
from skillwhisper.tags import (
    FileChangedError,
    TagEditError,
    UnsupportedFormatError,
    normalize_tag,
    set_tags,
)

LOCALHOST = "127.0.0.1"
MAX_BODY = 64 * 1024
MAX_DRAIN = 1024 * 1024
SOCKET_TIMEOUT = 10  # seconds
TOKEN_HEADER = "X-Skillwhisper-Token"
TOKEN_PLACEHOLDER = "__SKILLWHISPER_TOKEN__"
ROUTE_RE = re.compile(r"^/api/skills/([0-9a-f]{12})/(content|tags)$")
PAGE_CSP = (
    "default-src 'none'; style-src 'self'; script-src 'self'; img-src data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
# the only files served, by URL path: a request can never name a file on disk
STATIC = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/markdown.js": ("markdown.js", "text/javascript"),
}


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        pass  # a client that hangs up mid-answer is not worth a traceback on the terminal

    def __init__(self, home: Path, port: int) -> None:
        super().__init__((LOCALHOST, port), Handler)
        self.home = home
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()  # one index read/rescan/edit at a time

    @property
    def port(self) -> int:
        return int(self.server_address[1])


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def public(skill: Skill) -> dict[str, Any]:
    data = asdict(skill)
    del data["sha256"]  # internal: only the server needs it
    return data


class Handler(BaseHTTPRequestHandler):
    server: DashboardServer
    timeout = SOCKET_TIMEOUT  # a client that stalls cannot hold a thread forever

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass  # keep the terminal quiet

    # -- plumbing -----------------------------------------------------
    def send_bytes(
        self, status: int, body: bytes, ctype: str, extra: dict[str, str] | None = None
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_bytes(status, body, "application/json; charset=utf-8")

    def single_header(self, name: str) -> str | None:
        """The header's value, or None if it is absent; repeated headers are refused."""
        values = self.headers.get_all(name) or []
        if len(values) > 1:
            raise ApiError(400, f"repeated {name} header")
        return values[0] if values else None

    def check_host(self) -> None:
        port = self.server.port
        if self.single_header("Host") not in (f"{LOCALHOST}:{port}", f"localhost:{port}"):
            raise ApiError(403, "forbidden host")

    def check_write(self) -> None:
        port = self.server.port
        if self.single_header("Origin") not in (
            f"http://{LOCALHOST}:{port}",
            f"http://localhost:{port}",
        ):
            raise ApiError(403, "forbidden origin")
        sent = self.single_header(TOKEN_HEADER) or ""
        if not secrets.compare_digest(sent.encode(), self.server.token.encode()):
            raise ApiError(403, "missing or wrong token")

    def read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise ApiError(411, "Content-Length required") from None
        if length < 0 or length > MAX_BODY:
            self.rfile.read(min(max(length, 0), MAX_DRAIN))  # so the client sees our answer
            raise ApiError(413, f"body larger than {MAX_BODY} bytes")
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise ApiError(400, "body is not valid JSON") from None
        if not isinstance(data, dict):
            raise ApiError(400, "body must be a JSON object")
        return data

    def dispatch(self, method: str) -> None:
        try:
            self.check_host()
            path = urlsplit(self.path).path
            if method != "GET":
                self.check_write()
            self.route(method, path)
        except ApiError as exc:
            self.send_json(exc.status, {"error": str(exc)})
        except TimeoutError:
            self.send_json(408, {"error": "request timed out"})
        except Exception as exc:  # last resort: JSON error, never a dropped connection
            self.send_json(500, {"error": f"internal error: {type(exc).__name__}"})

    def do_GET(self) -> None:  # noqa: N802
        self.dispatch("GET")

    def do_PUT(self) -> None:  # noqa: N802
        self.dispatch("PUT")

    def do_POST(self) -> None:  # noqa: N802
        self.dispatch("POST")

    # -- routes -------------------------------------------------------
    def route(self, method: str, path: str) -> None:
        home = self.server.home
        if method == "GET" and path in STATIC:
            return self.send_static(*STATIC[path])
        if method == "GET" and path == "/api/skills":
            with self.server.lock:
                skills = [public(s) for s in load(home)]
                _, warnings = read_index_extras(index_path(home))
            return self.send_json(200, {"skills": skills, "warnings": warnings})
        if method == "POST" and path == "/api/scan":
            with self.server.lock:
                result = rescan(home)
            skills = [public(s) for s in result.skills]
            return self.send_json(200, {"skills": skills, "warnings": result.warnings})
        if method == "POST" and path == "/api/tags/rename":
            return self.send_json(200, self.rename_tag())
        match = ROUTE_RE.match(path)
        if not match:
            raise ApiError(404, "not found")
        skill_id, action = match.groups()
        if (method, action) == ("GET", "content"):
            return self.send_content(skill_id)
        if (method, action) == ("PUT", "tags"):
            return self.send_json(200, self.edit_tags(skill_id))
        raise ApiError(405, "method not allowed")

    def send_static(self, name: str, ctype: str) -> None:
        text = resources.files("skillwhisper").joinpath(f"static/{name}").read_text("utf-8")
        if name == "index.html":
            text = text.replace(TOKEN_PLACEHOLDER, self.server.token)
        self.send_bytes(
            200,
            text.encode("utf-8"),
            f"{ctype}; charset=utf-8",
            {"Content-Security-Policy": PAGE_CSP},
        )

    def find(self, skill_id: str) -> Skill:
        skill = next((s for s in load(self.server.home) if s.id == skill_id), None)
        if skill is None:
            raise ApiError(404, "unknown skill")
        return skill

    def send_content(self, skill_id: str) -> None:
        with self.server.lock:
            skill = self.find(skill_id)
        try:
            text = Path(skill.path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ApiError(404, f"cannot read file: {exc.strerror or exc}") from exc
        self.send_json(200, {"content": text})

    def edit_tags(self, skill_id: str) -> dict[str, Any]:
        tags = self.read_json().get("tags")
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise ApiError(400, "tags must be a list of strings")
        with self.server.lock:
            skill = self.find(skill_id)
            try:
                check_editable(skill)
            except ValueError as exc:
                raise ApiError(403, str(exc)) from exc
            try:
                set_tags(Path(skill.path), tags, skill.sha256)
            except FileChangedError as exc:
                raise ApiError(409, str(exc)) from exc
            except (UnsupportedFormatError, ValueError) as exc:
                raise ApiError(400, str(exc)) from exc
            except (TagEditError, OSError) as exc:
                raise ApiError(500, str(exc)) from exc
            updated = next(
                (s for s in rescan(self.server.home).skills if s.path == skill.path), None
            )
        if updated is None:
            raise ApiError(404, "skill disappeared after the edit")
        return public(updated)

    def rename_tag(self) -> dict[str, Any]:
        """Rename a tag in every editable skill; an empty `to` removes it."""
        body = self.read_json()
        old, new = body.get("from"), body.get("to", "")
        if not isinstance(old, str) or not isinstance(new, str) or not old.strip():
            raise ApiError(400, "from and to must be strings")
        old, new = normalize_tag(old), normalize_tag(new)
        changed, failed = 0, []
        with self.server.lock:
            for skill in load(self.server.home):
                if old not in skill.tags or not skill.editable:
                    continue
                tags = [new if t == old else t for t in skill.tags if t != old or new]
                try:
                    set_tags(Path(skill.path), list(dict.fromkeys(tags)), skill.sha256)
                    changed += 1
                except (TagEditError, ValueError, OSError) as exc:
                    failed.append(f"{skill.name}: {exc}")
            skills = [public(s) for s in rescan(self.server.home).skills]
        return {"changed": changed, "failed": failed, "skills": skills, "warnings": []}


def serve(home: Path, port: int, open_browser: bool) -> int:
    try:
        server = DashboardServer(home, port)
    except OSError as exc:
        raise OSError(f"cannot listen on {LOCALHOST}:{port} ({exc.strerror}); try --port") from exc
    url = f"http://{LOCALHOST}:{server.port}/"
    print(f"Dashboard at {url} (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    return 0
