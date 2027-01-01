"""Tests for connecting Zotero with OAuth 1.0a: signing, the callback's ties to user, session and time, and what leaks."""
from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pytest
from conftest import register_user
from test_zotero import mock_zotero  # noqa: F401

from backend import config, db
from backend.services import zotero, zotero_oauth


class _MockOAuth:
    """zotero.org/oauth: hands out temporary tokens and trades a confirmed one for an API key."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.api_key = "alice-key"
        self.reply: httpx.Response | None = None

    def handler(self, req: httpx.Request) -> httpx.Response:
        params = {k: unquote(v) for k, v in re.findall(r'(\w+)="([^"]*)"', req.headers["Authorization"])}
        self.calls.append((str(req.url), params))
        if self.reply:
            return self.reply
        token_secret = "" if str(req.url) == zotero_oauth.REQUEST_URL else f"secret-of-{params['oauth_token']}"
        sent = params.pop("oauth_signature")
        if req.method != "POST" or sent != zotero_oauth._signature(str(req.url), params, "app-secret", token_secret):
            return httpx.Response(401, text="oauth_problem=signature_invalid")
        if not token_secret:
            token = f"tmp{len(self.calls)}"
            return httpx.Response(200, text=f"oauth_token={token}&oauth_token_secret=secret-of-{token}&oauth_callback_confirmed=true")
        if params["oauth_verifier"] != "good":
            return httpx.Response(401, text="oauth_problem=verifier_invalid")
        return httpx.Response(200, text=f"oauth_token={self.api_key}&oauth_token_secret={self.api_key}&userID=1001")


@pytest.fixture()
def oauth(monkeypatch, mock_zotero) -> _MockOAuth:  # noqa: F811
    monkeypatch.setenv("ZOTERO_CLIENT_KEY", "app-key")
    monkeypatch.setenv("ZOTERO_CLIENT_SECRET", "app-secret")
    monkeypatch.setattr(zotero_oauth, "_flows", {})
    mo = _MockOAuth()
    monkeypatch.setattr(zotero_oauth, "_http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(mo.handler)))
    return mo


def _start(c, access: str = "read") -> dict[str, str]:
    r = c.post("/api/zotero/oauth/start", json={"access": access})
    assert r.status_code == 200, r.text
    assert r.json()["url"].startswith("https://www.zotero.org/oauth/authorize?")
    return {k: v[0] for k, v in parse_qs(urlsplit(r.json()["url"]).query).items()}


def _back(c, token: str, verifier: str = "good") -> str:
    """Follow Zotero's redirect to the callback and return the result the app shows."""
    r = c.get("/api/zotero/oauth/callback", params={"oauth_token": token, **({"oauth_verifier": verifier} if verifier else {})},
              follow_redirects=False)
    assert r.status_code == 303
    return r.headers["location"].removeprefix("/?zotero=")


def _connected(c) -> bool:
    return c.get("/api/zotero/status").json()["connected"]


def test_signature_matches_the_rfc_5849_example():
    params = {"oauth_consumer_key": "dpf43f3p2l4k3l03", "oauth_token": "hh5s93j4hdidpola", "oauth_signature_method": "HMAC-SHA1",
              "oauth_timestamp": "137131201", "oauth_nonce": "walatlh", "oauth_verifier": "hfdp7dh39dks9884"}
    got = zotero_oauth._signature("https://photos.example.net/token", params, "kd94hf93k423kf44", "hdhd0244k9j7ao03")
    assert got == "gKgrFCywp7rO0OXSjdot/IHF7IU="


@pytest.mark.parametrize("env", [{}, {"ZOTERO_CLIENT_KEY": "app-key"}])
def test_without_an_app_only_the_key_field_stays(c, mock_zotero, monkeypatch, env):  # noqa: F811
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    register_user(c, "alice")
    assert c.get("/api/zotero/status").json()["oauth"] is False
    assert c.post("/api/zotero/oauth/start", json={}).status_code == 404
    assert c.post("/api/zotero/connect", json={"api_key": "alice-key"}).status_code == 200


@pytest.mark.parametrize(("access", "write", "groups"), [("read", "0", "read"), ("write", "1", "write")])
def test_connect_asks_for_the_chosen_access_and_saves_the_key_encrypted(c, oauth, access, write, groups):
    register_user(c, "alice")
    assert c.get("/api/zotero/status").json()["oauth"] is True
    sent = _start(c, access)
    assert (sent["library_access"], sent["write_access"], sent["all_groups"]) == ("1", write, groups)
    assert oauth.calls[0][1]["oauth_callback"] == "http://testserver/api/zotero/oauth/callback"

    assert _back(c, sent["oauth_token"]) == "connected"
    st = c.get("/api/zotero/status").json()
    assert (st["connected"], st["zotero_username"]) == (True, "alice_zot")
    assert [x["type"] for x in c.get("/api/zotero/libraries").json()["libraries"]] == ["user", "group"]
    assert zotero._load_creds("alice")[2] == "alice-key"
    con = db.connect()
    try:
        assert "alice-key" not in con.execute("SELECT api_key_enc FROM zotero_accounts").fetchone()[0]
    finally:
        con.close()


def test_configured_callback_url_wins_over_the_request(c, oauth, monkeypatch):
    monkeypatch.setenv("ZOTERO_REDIRECT_URI", "https://typst.example.com/api/zotero/oauth/callback")
    register_user(c, "alice")
    _start(c)
    assert oauth.calls[0][1]["oauth_callback"] == "https://typst.example.com/api/zotero/oauth/callback"


def test_callback_works_once(c, oauth):
    register_user(c, "alice")
    token = _start(c)["oauth_token"]
    assert _back(c, token) == "connected"
    c.delete("/api/zotero/disconnect")
    assert _back(c, token) == "expired"
    assert not _connected(c)
    assert len(oauth.calls) == 2  # the replay never reached Zotero


def test_callback_belongs_to_the_user_and_session_that_started_it(c, oauth):
    register_user(c, "bob")
    register_user(c, "alice")
    cookies = dict(c.cookies)
    token = _start(c)["oauth_token"]

    c.cookies.clear()
    assert _back(c, token) == "expired"  # signed out
    for other in ("bob", "alice"):  # another user, then another session of the same user
        c.cookies.clear()
        assert c.post("/api/login", json={"username": other, "password": "pass1234"}).status_code == 200
        assert _back(c, token) == "expired"
        assert not _connected(c)
    assert len(oauth.calls) == 1

    c.cookies.clear()
    c.cookies.update(cookies)
    assert _back(c, token) == "connected"  # strangers could not use it up either


def test_callback_expires_and_a_second_start_keeps_the_first(c, oauth, monkeypatch):
    register_user(c, "alice")
    first, second = _start(c)["oauth_token"], _start(c)["oauth_token"]
    assert _back(c, first) == "connected"  # a double click or a second tab
    c.delete("/api/zotero/disconnect")
    now = zotero_oauth.time.monotonic()
    monkeypatch.setattr(zotero_oauth.time, "monotonic", lambda: now + zotero_oauth.FLOW_TTL + 1)
    assert _back(c, second) == "expired"
    assert not zotero_oauth._flows
    assert not _connected(c)


def test_failures_keep_the_existing_connection(c, oauth):
    register_user(c, "alice")
    assert c.post("/api/zotero/connect", json={"api_key": "alice-key"}).status_code == 200
    assert _back(c, _start(c)["oauth_token"], "") == "denied"
    assert _back(c, _start(c)["oauth_token"], "wrong") == "failed"
    oauth.api_key = "noread-key"
    assert _back(c, _start(c)["oauth_token"]) == "no_access"
    oauth.api_key = "unknown-key"
    assert _back(c, _start(c)["oauth_token"]) == "failed"
    assert zotero._load_creds("alice")[2] == "alice-key"


@pytest.mark.parametrize("reply", [
    httpx.Response(401, text="oauth_problem=consumer_key_unknown"),
    httpx.Response(200, text="oauth_token=only"),
    httpx.Response(200, text="oauth_token=a&oauth_token_secret=" + "x" * 70_000),
    httpx.Response(302, headers={"location": "https://evil.example"}),
])
def test_start_reports_a_bad_answer_from_zotero(c, oauth, reply):
    register_user(c, "alice")
    oauth.reply = reply
    assert c.post("/api/zotero/oauth/start", json={}).status_code == 502
    assert not zotero_oauth._flows


def test_no_secret_reaches_the_browser_or_the_log(c, oauth, caplog):
    caplog.set_level(logging.DEBUG)
    register_user(c, "alice")
    answer: Any = c.post("/api/zotero/oauth/start", json={})
    token = parse_qs(urlsplit(answer.json()["url"]).query)["oauth_token"][0]
    caplog.clear()  # the test client logs its own request URLs
    back = c.get("/api/zotero/oauth/callback", params={"oauth_token": token, "oauth_verifier": "good"}, follow_redirects=False)
    seen = answer.text + str(back.headers) + back.text + c.get("/api/zotero/status").text
    logged = "\n".join(r.getMessage() for r in caplog.records if "testserver" not in r.getMessage())
    for secret in ("app-secret", f"secret-of-{token}", "alice-key"):
        assert secret not in seen
        assert secret not in logged

    access = logging.getLogger("uvicorn.access")
    path = f"{zotero_oauth.CALLBACK_PATH}?oauth_token={token}&oauth_verifier=good"
    record = access.makeRecord(access.name, logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', ("127.0.0.1:1", "GET", path, "1.1", 303), None)
    assert access.filter(record)
    assert record.getMessage() == f'127.0.0.1:1 - "GET {zotero_oauth.CALLBACK_PATH} HTTP/1.1" 303'


def test_startup_refuses_a_callback_url_without_scheme():
    cfg = config.Config(ZOTERO_CLIENT_KEY="k", ZOTERO_CLIENT_SECRET="s", ZOTERO_REDIRECT_URI="typst.example.com/cb")
    with pytest.raises(SystemExit):
        zotero_oauth.startup_check(cfg)
