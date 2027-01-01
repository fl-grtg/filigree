"""Storage limit per user, set by an administrator. None = the one of the server."""
import pytest
from conftest import make_doc, project_of, put_file, register_user
from test_agent import make_agent

from backend.services import accounts, quota
from scripts import admin as script

MB = 1_048_576


@pytest.fixture()
def team(c):
    """bob owns a project that alice may edit. alice is an administrator and signed in."""
    register_user(c, "bob")
    c.pid = project_of(c, make_doc(c, "Shared"))
    c.bob = dict(c.cookies)
    c.cookies.clear()
    register_user(c, "alice")
    script.main(["add", "alice"])
    c.alice = dict(c.cookies)
    as_(c, c.bob)
    assert c.post(f"/api/projects/{c.pid}/members", json={"username": "alice", "role": "editor"}).status_code == 200
    as_(c, c.alice)
    return c


def as_(c, cookies):
    c.cookies.clear()
    c.cookies.update(cookies)


def set_limit(c, limit, **kw):
    return c.post("/api/admin/users/bob/storage-limit", json={"limit": limit}, **kw).status_code


def test_set_reset_and_log(team):
    c = team
    for limit in (3 * MB, 2**50, None):
        assert set_limit(c, limit) == 200
        data = c.get("/api/admin").json()
        assert [u["limit"] for u in data["users"] if u["name"] == "bob"] == [limit or quota.quota_cap()]
        assert (data["log"][0]["action"], data["log"][0]["target"], data["log"][0]["detail"]) == ("storage_limit", "bob", str(limit or ""))
    for bad in (0, -1, False, "5000000", 2**50 + 1):
        assert set_limit(c, bad) == 400
    assert c.post("/api/admin/users/bob/storage-limit", json={}).status_code == 400  # a forgotten field is no reset


def test_only_administrators_in_a_browser(team):
    key = team.post("/api/keys", json={"name": "bot"}).json()["key"]
    as_(team, team.bob)
    assert set_limit(team, 2**50) == 403
    team.cookies.clear()
    assert set_limit(team, 2**50, headers={"Authorization": f"Bearer {key}"}) == 401


def test_the_limit_of_the_owner_counts(team):
    c, agent = team, make_agent(team)
    accounts.set_limit("alice", "bob", quota.user_bytes("bob"))
    accounts.set_limit("alice", "alice", 2**50)
    assert put_file(c, c.pid, "a.png", b"x" * 100).status_code == 413  # alice has room, but the project is bob's
    assert c.post(f"/api/projects/{c.pid}/snapshots", json={"label": "v"}).status_code == 413
    assert agent.fail("write", path="/Shared/b.typ", content="x" * 100)["code"] == "too_large"
    accounts.set_limit("alice", "bob", 2**50)
    assert put_file(c, c.pid, "a.png", b"x" * 100).status_code == 200
    assert put_file(c, c.pid, "big.png", b"x" * (10 * MB + 1)).status_code == 413  # the limit per file stays


def test_below_the_use_nothing_is_deleted_and_a_new_name_keeps_the_limit(team):
    c = team
    version = put_file(c, c.pid, "a.png", b"x" * 3 * MB).json()["version"]
    assert set_limit(c, 2 * MB) == 200
    as_(c, c.bob)
    assert c.get(f"/api/projects/{c.pid}/files/a.png").content == b"x" * 3 * MB
    assert put_file(c, c.pid, "b.png", b"x").status_code == 413
    assert c.delete(f"/api/projects/{c.pid}/files/a.png", params={"version": version}).status_code == 200
    assert c.delete("/api/trash").status_code == 200
    assert put_file(c, c.pid, "b.png", b"x").status_code == 200
    assert c.post("/api/me/name", json={"name": "bert", "password": "pass1234"}).status_code == 200
    assert c.get("/api/me").json()["storage"]["limit"] == 2 * MB
