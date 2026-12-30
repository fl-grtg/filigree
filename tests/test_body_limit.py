"""Request bodies are capped while they arrive, and large ones need a session."""
import asyncio

import pytest
from conftest import register_user

import backend.main as main
from backend import auth
from backend.constants import MAX_REQUEST_BYTES, PROJECT_ZIP_MAX
from backend.services.body_limit import ANONYMOUS_MAX

MB = 1024 * 1024


def _send(method, path, size, cookie="", declared=None):
    """Offer `size` bytes in 1 MB pieces without a length header -> (status, bytes the server took)."""
    taken, status = 0, 0
    headers = [(b"host", b"testserver"), (b"content-type", b"multipart/form-data; boundary=x" if "zip" in path else b"application/json")]
    if cookie:
        headers.append((b"cookie", cookie.encode()))
    if declared is not None:
        headers.append((b"content-length", str(declared).encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http", "path": path,
             "raw_path": path.encode(), "query_string": b"", "root_path": "", "headers": headers, "client": ("127.0.0.1", 1), "server": ("testserver", 80)}

    async def receive():
        nonlocal taken
        if taken >= size:
            return {"type": "http.request", "body": b"", "more_body": False}
        taken += MB
        head = b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.zip"\r\n\r\n' if taken == MB and "zip" in path else b""
        return {"type": "http.request", "body": head + b"a" * (MB - len(head)), "more_body": True}

    async def send(message):
        nonlocal status
        status = message.get("status", status)

    asyncio.run(main.app(scope, receive, send))
    return status, taken


@pytest.mark.parametrize("path", ["/api/login", "/api/register", "/api/docs/import-zip", "/api/zip-preview", "/api/projects/p_1/import-zip", "/api/docs/create"])
def test_a_stranger_cannot_make_the_server_store_a_large_body(c, path):
    assert _send("POST", path, 200 * MB) == (401, ANONYMOUS_MAX + MB)
    assert _send("POST", path, 0, declared=30 * MB) == (401, 0)
    assert _send("POST", path, 200 * MB, cookie=f"{auth.COOKIE}={'0' * 64}")[0] == 401


def test_signed_in_bodies_stop_at_the_limit_of_their_route(c):
    register_user(c, "alice")
    cookie = f"{auth.COOKIE}={c.cookies.get(auth.COOKIE)}"
    assert _send("POST", "/api/docs/create", 200 * MB, cookie) == (413, MAX_REQUEST_BYTES + MB)
    assert _send("POST", "/api/docs/import-zip", 200 * MB, cookie) == (413, PROJECT_ZIP_MAX + 2 * MB)
    assert _send("POST", "/api/docs/create", 0, cookie, declared=MAX_REQUEST_BYTES + 1) == (413, 0)
    # a false length does not help
    assert _send("POST", "/api/docs/create", 200 * MB, cookie, declared=10)[0] == 413


def test_ordinary_requests_pass(c):
    register_user(c, "alice")
    r = c.post("/api/docs/create", content=iter([b'{"title": "Big", ', b'"content": "' + b"a" * 900_000 + b'"}']), headers={"content-type": "application/json"})
    assert r.status_code == 200, r.text
    c.post("/api/logout")
    assert c.post("/api/login", content=iter([b'{"username": "alice", ', b'"password": "pass1234"}']), headers={"content-type": "application/json"}).status_code == 200


def test_links_and_agents_are_not_asked_for_a_session(c):
    # Both prove themselves inside their route, before it reads the body.
    status, taken = _send("PUT", "/api/transfer/unknown", 40 * MB)
    assert (status, taken) == (404, 0)
    status, taken = _send("POST", "/mcp", 200 * MB)
    assert status in (401, 403, 413) and taken <= MAX_REQUEST_BYTES + MB
