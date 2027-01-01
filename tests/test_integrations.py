"""Integrations an administrator turns on and off, and the Zotero app set up on the administration page."""
from __future__ import annotations

import sqlite3

import httpx
import pytest
from conftest import register_user
from test_zotero import mock_zotero  # noqa: F401
from test_zotero_oauth import _back, _MockOAuth, _start, oauth  # noqa: F401

from backend import db
from backend.services import project_git, zotero_oauth
from scripts import admin as script

APP = {"client_key": "app-key", "client_secret": "app-secret"}


@pytest.fixture()
def admin(c, oauth, monkeypatch):  # noqa: F811
    """alice administers a server without a Zotero app in its configuration."""
    monkeypatch.delenv("ZOTERO_CLIENT_KEY")
    monkeypatch.delenv("ZOTERO_CLIENT_SECRET")
    register_user(c, "alice")
    script.main(["add", "alice"])
    return c


def _switch(c, name: str, on: bool) -> None:
    assert c.post(f"/api/admin/integrations/{name}", json={"on": on}).status_code == 200


def _log(c) -> list[tuple[str, str]]:
    return [(e["action"], e["target"]) for e in c.get("/api/admin").json()["log"]]


def test_only_administrators(c):
    register_user(c, "bob")
    assert c.post("/api/admin/integrations/git", json={"on": False}).status_code == 403
    assert c.put("/api/admin/integrations/zotero/app", json=APP).status_code == 403
    assert c.delete("/api/admin/integrations/zotero/app").status_code == 403
    assert c.get("/api/me").json()["integrations"] == {"git": True, "zotero": True}


def test_zotero_off_keeps_the_connection(admin):
    c = admin
    assert c.post("/api/zotero/connect", json={"api_key": "alice-key"}).status_code == 200
    _switch(c, "zotero", False)
    _switch(c, "zotero", False)  # a second time changes nothing and logs nothing
    assert c.get("/api/me").json()["integrations"] == {"git": True, "zotero": False}
    assert c.get("/api/zotero/status").json()["connected"] is False
    assert c.get("/api/zotero/libraries").status_code == 403
    assert c.post("/api/zotero/connect", json={"api_key": "alice-key"}).status_code == 403
    _switch(c, "zotero", True)
    assert c.get("/api/zotero/status").json()["connected"] is True
    assert c.get("/api/zotero/libraries").status_code == 200
    assert [e for e in _log(c) if e[0].startswith("integration")] == [("integration_on", "Zotero"), ("integration_off", "Zotero")]


def test_git_off_keeps_the_settings_of_a_project(admin, monkeypatch):
    c = admin
    monkeypatch.setattr(project_git, "installed", lambda: True)
    pid = c.get("/api/projects").json()["projects"][0]["id"]
    url = f"/api/projects/{pid}/versioning"
    rules = {"auto": True, "auto_minutes": 10, "auto_keep": 50, "git": True, "remote": "", "branch": "work", "push": True}
    assert c.put(url, json=rules).status_code == 200
    _switch(c, "git", False)
    assert c.get(url).json()["git_available"] is False
    assert c.get(f"/api/projects/{pid}/snapshots").json()["git"] is False
    assert c.post("/api/me/git-token", json={"git_token": "t"}).status_code == 403
    assert project_git.run_now(lambda: project_git.OK).code == "git_off"  # a job that was already waiting
    assert c.post(url + "/test-token", json={"remote": "https://example.com/x.git"}).status_code == 403
    after = c.put(url, json={**rules, "auto_keep": 20, "git": False, "branch": "main", "push": False}).json()
    assert (after["auto_keep"], after["git"], after["branch"], after["push"]) == (20, True, "work", True)
    _switch(c, "git", True)
    assert c.get(url).json()["git_available"] is True


def test_the_app_from_the_administration_page_connects_users(admin, oauth):  # noqa: F811
    c = admin
    assert c.get("/api/zotero/status").json()["oauth"] is False
    assert c.put("/api/admin/integrations/zotero/app", json=APP).status_code == 200
    page = c.get("/api/admin")
    assert page.json()["integrations"]["zotero"] == {"on": True, "client_key": "app-key", "in_config": False,
                                                     "callback": "http://testserver/api/zotero/oauth/callback"}
    con = sqlite3.connect(db.get_db_path())
    stored = dict(con.execute("SELECT key, value FROM server_settings"))
    con.close()
    assert "app-secret" not in page.text and "app-secret" not in str(stored)
    assert _back(c, _start(c)["oauth_token"]) == "connected"

    _switch(c, "zotero", False)
    assert c.post("/api/zotero/oauth/start", json={}).status_code == 403
    _switch(c, "zotero", True)
    assert c.delete("/api/admin/integrations/zotero/app").status_code == 200
    status = c.get("/api/zotero/status").json()
    assert (status["oauth"], status["connected"]) == (False, True)  # the key Zotero made stays valid
    assert [a for a, _ in _log(c) if a.startswith("zotero")] == ["zotero_app_off", "zotero_app"]


def test_an_app_zotero_refuses_is_not_saved(admin, oauth):  # noqa: F811
    c = admin
    for reply, code in ((httpx.Response(401, text="oauth_problem=consumer_key_unknown"), 400), (httpx.Response(503), 502)):
        oauth.reply = reply
        assert c.put("/api/admin/integrations/zotero/app", json=APP).status_code == code
    assert c.get("/api/admin").json()["integrations"]["zotero"]["client_key"] == ""


def test_the_server_configuration_wins(admin, oauth, monkeypatch):  # noqa: F811
    c = admin
    assert c.put("/api/admin/integrations/zotero/app", json=APP).status_code == 200
    monkeypatch.setenv("ZOTERO_CLIENT_KEY", "config-key")
    monkeypatch.setenv("ZOTERO_CLIENT_SECRET", "config-secret")
    assert zotero_oauth.app() == ("config-key", "config-secret")
    assert c.get("/api/admin").json()["integrations"]["zotero"]["in_config"] is True
    assert c.delete("/api/admin/integrations/zotero/app").status_code == 409
