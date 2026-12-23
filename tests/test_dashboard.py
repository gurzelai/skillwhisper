import hashlib
import http.client
import json
import re
import threading
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from plugins import install_plugin

from skillwhisper.cli import do_scan
from skillwhisper.dashboard import MAX_BODY, TOKEN_HEADER, DashboardServer

GOOD = "---\nname: {name}\ndescription: Does things\n{extra}---\nbody\n"


def make(base: Path, name: str, extra: str = "") -> Path:
    (base / name).mkdir(parents=True, exist_ok=True)
    file = base / name / "SKILL.md"
    file.write_text(GOOD.format(name=name, extra=extra))
    return file


class Api:
    def __init__(self, server: DashboardServer) -> None:
        self.server = server

    def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        host: str | None = None,
        origin: str | None = None,
        token: str | None = None,
        raw: bytes | None = None,
    ) -> tuple[int, Any]:
        port = self.server.port
        headers = {
            "Host": host or f"127.0.0.1:{port}",
            "Origin": origin or f"http://127.0.0.1:{port}",
        }
        if token != "":
            headers[TOKEN_HEADER] = token or self.server.token
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        payload = resp.read().decode()
        conn.close()
        ctype = resp.getheader("Content-Type") or ""
        return resp.status, json.loads(payload) if "json" in ctype else payload


@pytest.fixture
def env(tmp_path: Path) -> Iterator[tuple[Api, Path, dict[str, Path]]]:
    home = tmp_path / "home"
    g = home / ".claude" / "skills"
    files = {
        "alpha": make(g, "alpha", "metadata:\n  tags: ops\n"),
        "broken": make(g, "other", ""),
        "plug": make(install_plugin(home), "plug"),
    }
    files["broken"].write_text("no frontmatter")
    do_scan(home)
    server = DashboardServer(home, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield Api(server), home, files
    server.shutdown()
    server.server_close()


def ids(api: Api) -> dict[str, str]:
    _, data = api.call("GET", "/api/skills")
    return {s["name"]: s["id"] for s in data["skills"]}


def test_list_and_content(env: tuple[Api, Path, dict[str, Path]]) -> None:
    api, _, _ = env
    status, data = api.call("GET", "/api/skills")
    assert status == 200 and len(data["skills"]) == 3
    assert "sha256" not in data["skills"][0]
    status, content = api.call("GET", f"/api/skills/{ids(api)['alpha']}/content")
    assert status == 200 and "name: alpha" in content["content"]


def test_tag_ok_changes_file(env: tuple[Api, Path, dict[str, Path]]) -> None:
    api, _, files = env
    status, skill = api.call("PUT", f"/api/skills/{ids(api)['alpha']}/tags", {"tags": ["a", "B c"]})
    assert status == 200 and skill["tags"] == ["a", "b-c"]
    assert "a, b-c" in files["alpha"].read_text()


def test_unknown_readonly_changed_invalid(env: tuple[Api, Path, dict[str, Path]]) -> None:
    api, _, files = env
    assert api.call("PUT", "/api/skills/000000000000/tags", {"tags": []})[0] == 404
    assert api.call("GET", "/api/skills/000000000000/content")[0] == 404
    assert api.call("PUT", f"/api/skills/{ids(api)['plug']}/tags", {"tags": ["x"]})[0] == 403
    alpha = ids(api)["alpha"]
    assert api.call("PUT", f"/api/skills/{alpha}/tags", {"tags": ["bad/tag"]})[0] == 400
    assert api.call("PUT", f"/api/skills/{alpha}/tags", {"tags": "x"})[0] == 400
    assert api.call("PUT", f"/api/skills/{alpha}/tags", raw=b"nope")[0] == 400
    files["alpha"].write_text(files["alpha"].read_text() + "more\n")
    status, err = api.call("PUT", f"/api/skills/{alpha}/tags", {"tags": ["x"]})
    assert status == 409 and "error" in err


def test_unsupported_format_is_400(env: tuple[Api, Path, dict[str, Path]]) -> None:
    api, home, files = env
    files["alpha"].write_text("---\nname: alpha\ndescription: d\nmetadata: {tags: x}\n---\nb\n")
    do_scan(home)
    status, _ = api.call("PUT", f"/api/skills/{ids(api)['alpha']}/tags", {"tags": ["y"]})
    assert status == 400


def test_host_origin_token_checks(env: tuple[Api, Path, dict[str, Path]]) -> None:
    api, _, files = env
    path = f"/api/skills/{ids(api)['alpha']}/tags"
    before = files["alpha"].read_text()
    assert api.call("GET", "/api/skills", host="evil.com")[0] == 403
    assert api.call("GET", "/", host="evil.com:80")[0] == 403
    body = {"tags": ["x"]}
    assert api.call("PUT", path, body, token="")[0] == 403
    assert api.call("PUT", path, body, token="wrong")[0] == 403
    assert api.call("PUT", path, body, origin="http://evil.com")[0] == 403
    assert api.call("POST", "/api/scan", {}, token="wrong")[0] == 403
    assert files["alpha"].read_text() == before
    assert api.call("POST", "/api/scan", {})[0] == 200


def test_oversized_body_rejected(env: tuple[Api, Path, dict[str, Path]]) -> None:
    api, _, _ = env
    big = {"tags": ["x" * (MAX_BODY + 10)]}
    assert api.call("PUT", f"/api/skills/{ids(api)['alpha']}/tags", big)[0] == 413


def test_page_has_token_and_no_external_urls(env: tuple[Api, Path, dict[str, Path]]) -> None:
    api, _, _ = env
    status, page = api.call("GET", "/")
    assert status == 200 and api.server.token in page
    files = [page] + [api.call("GET", f"/{n}")[1] for n in ("style.css", "app.js", "markdown.js")]
    for text in files:
        assert not re.search(r"(?:src|href)=[\"']?https?:|url\(\s*[\"']?https?:|@import", text)
        assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(", text)
    assert not any(api.server.token in text for text in files[1:])
    assert not re.search(r"<script(?![^>]*\bsrc=)|<style|\son\w+=|\sstyle=", page)  # strict CSP


@pytest.mark.parametrize(
    "path",
    ["/index.html", "/static/app.js", "/../cli.py", "/%2e%2e/cli.py", "/app.js/"],
)
def test_only_listed_files_are_served(env: tuple[Api, Path, dict[str, Path]], path: str) -> None:
    assert env[0].call("GET", path)[0] == 404


def test_csp_forbids_inline_code(env: tuple[Api, Path, dict[str, Path]]) -> None:
    url = f"http://127.0.0.1:{env[0].server.port}/"
    with urllib.request.urlopen(url) as response:
        policy = response.headers["Content-Security-Policy"]
    assert "script-src 'self';" in policy and "unsafe-inline" not in policy


def test_rename_and_remove_tag_everywhere(env: tuple[Api, Path, dict[str, Path]]) -> None:
    api, _, files = env
    status, data = api.call("POST", "/api/tags/rename", {"from": "ops", "to": "Dev Ops"})
    assert status == 200 and data["changed"] == 1
    assert "dev-ops" in files["alpha"].read_text()
    status, data = api.call("POST", "/api/tags/rename", {"from": "dev-ops", "to": ""})
    assert status == 200 and data["changed"] == 1
    assert "dev-ops" not in files["alpha"].read_text()
    assert api.call("POST", "/api/tags/rename", {"from": 3})[0] == 400
    assert api.call("POST", "/api/tags/rename", {"from": "x"}, token="bad")[0] == 403


def test_ids_are_not_paths(env: tuple[Api, Path, dict[str, Path]]) -> None:
    api, _, _ = env
    for bad in ("../../etc/passwd", "..%2F..%2Fetc%2Fpasswd", "ZZZZZZZZZZZZ", "0" * 13):
        assert api.call("GET", f"/api/skills/{bad}/content")[0] == 404
        assert api.call("PUT", f"/api/skills/{bad}/tags", {"tags": []})[0] == 404


def test_hostile_origins_and_missing_host_parts(env: tuple[Api, Path, dict[str, Path]]) -> None:
    api, _, files = env
    path = f"/api/skills/{ids(api)['alpha']}/tags"
    before = files["alpha"].read_text()
    port = api.server.port
    for origin in ("null", f"http://127.0.0.1.evil.com:{port}", f"https://127.0.0.1:{port}"):
        assert api.call("PUT", path, {"tags": ["x"]}, origin=origin)[0] == 403
    assert api.call("GET", "/api/skills", host=f"127.0.0.1.evil.com:{port}")[0] == 403
    assert api.call("GET", "/api/skills", host="127.0.0.1")[0] == 403  # wrong/missing port
    assert files["alpha"].read_text() == before


def test_symlinked_skill_file_stays_a_symlink(tmp_path: Path) -> None:
    from skillwhisper.tags import set_tags

    real = tmp_path / "real.md"
    real.write_text("---\nname: s\ndescription: d\n---\nbody\n")
    link = tmp_path / "SKILL.md"
    link.symlink_to(real)
    set_tags(link, ["x"], hashlib.sha256(real.read_bytes()).hexdigest())
    assert link.is_symlink() and "tags" in real.read_text()


def raw_request(port: int, lines: list[str]) -> bytes:
    import socket

    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        return sock.recv(4096)


def test_repeated_host_origin_or_token_headers_are_refused(
    env: tuple[Api, Path, dict[str, Path]],
) -> None:
    api, _, _ = env
    port, token = api.server.port, api.server.token
    good = f"127.0.0.1:{port}"
    base = ["PUT /api/skills/aaaaaaaaaaaa/tags HTTP/1.1", "Content-Length: 2"]
    for dup in (
        [f"Host: {good}", "Host: evil.com", f"Origin: http://{good}", f"{TOKEN_HEADER}: {token}"],
        [
            f"Host: {good}",
            f"Origin: http://{good}",
            "Origin: http://evil.com",
            f"{TOKEN_HEADER}: {token}",
        ],
        [
            f"Host: {good}",
            f"Origin: http://{good}",
            f"{TOKEN_HEADER}: {token}",
            f"{TOKEN_HEADER}: x",
        ],
    ):
        assert b" 400 " in raw_request(port, base + dup).split(b"\r\n")[0] + b" "


def test_a_stalled_request_does_not_hold_the_server(
    env: tuple[Api, Path, dict[str, Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket

    from skillwhisper import dashboard

    api, _, _ = env
    monkeypatch.setattr(dashboard.Handler, "timeout", 0.5)
    port = api.server.port
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        head = (
            f"PUT /api/skills/aaaaaaaaaaaa/tags HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            f"Origin: http://127.0.0.1:{port}\r\n{TOKEN_HEADER}: {api.server.token}\r\n"
            "Content-Length: 50000\r\n\r\nxx"
        )
        sock.sendall(head.encode())
        sock.settimeout(5)
        assert b" 408 " in sock.recv(4096).split(b"\r\n")[0] + b" "  # answered, not hung
    assert api.call("GET", "/api/skills")[0] == 200  # still serving
