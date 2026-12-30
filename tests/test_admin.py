import asyncio

import pytest
from conftest import register_user
from fastapi import HTTPException

from backend import auth, db
from backend.services import accounts
from backend.services.apikeys import verify_api_key
from scripts import admin as script


@pytest.fixture()
def admin(c):
    """bob (with a key and a login link) and the administrator alice, who is signed in."""
    register_user(c, "bob")
    c.bob = dict(c.cookies)
    c.key = c.post("/api/keys", json={"name": "bot"}).json()["key"]
    c.link = auth.mint_login_token("bob")[1]
    c.cookies.clear()
    register_user(c, "alice")
    script.main(["add", "ALICE"])
    return c


def user(c, name):
    return next(u for u in c.get("/api/admin").json()["users"] if u["name"] == name)


def as_(c, cookies):
    c.cookies.clear()
    c.cookies.update(cookies)


def test_only_administrators(admin):
    c = admin
    assert c.get("/api/me").json()["is_admin"] is True
    calls = [("GET", "/api/admin", None), ("POST", "/api/admin/invites", {}), ("DELETE", "/api/admin/invites/x", None)]
    calls += [("POST", f"/api/admin/users/alice/{a}", b) for a, b in
              (("admin", {"on": False}), ("block", {"on": True}), ("sign-out", {}), ("reset-link", None), ("delete", {"confirm": "alice"}))]
    for cookies, code in ((c.bob, 403), ({}, 401)):
        as_(c, cookies)
        for method, path, body in calls:
            assert c.request(method, path, json=body, headers={"Authorization": f"Bearer {c.key}"}).status_code == code, path


def test_block_shuts_every_door_and_unblock_opens_them(admin):
    c = admin
    alice = dict(c.cookies)
    accounts.reset_link("alice", "bob")
    assert c.post("/api/admin/users/bob/block", json={"on": True}).status_code == 200
    assert user(c, "bob")["blocked"] and user(c, "bob")["projects"] == 1
    assert verify_api_key(c.key) is None
    as_(c, c.bob)
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/login/token", json={"token": c.link}).status_code == 401
    assert c.post("/api/login", json={"username": "bob", "password": "pass1234"}).status_code == 403
    assert c.post("/api/login", json={"username": "bob", "password": "wrong-one"}).status_code == 401  # says nothing about the block
    as_(c, alice)
    assert c.post("/api/admin/users/bob/reset-link").status_code == 409
    c.post("/api/admin/users/bob/block", json={"on": False})
    assert verify_api_key(c.key)
    c.cookies.clear()
    assert c.post("/api/login", json={"username": "bob", "password": "pass1234"}).status_code == 200


def test_reset_link_works_once_and_ends_sessions(admin):
    c = admin
    token = c.post("/api/admin/users/bob/reset-link").json()["token"]
    as_(c, c.bob)
    assert c.post("/api/password-reset", json={"token": token, "password": "short"}).status_code == 400
    assert c.post("/api/password-reset", json={"token": token, "password": "brand-new-pw"}).json() == {"user": "bob"}
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/password-reset", json={"token": token, "password": "brand-new-pw"}).status_code == 404
    assert c.post("/api/login", json={"username": "bob", "password": "brand-new-pw"}).status_code == 200


def test_expired_reset_link(admin):
    token = accounts.reset_link("alice", "bob")["token"]
    with db.tx() as con:
        con.execute("UPDATE password_resets SET expires_at='2020-01-01'")
    assert admin.post("/api/password-reset", json={"token": token, "password": "brand-new-pw"}).status_code == 404


def test_invitation_admits_one_account(admin, monkeypatch):
    c = admin
    monkeypatch.setenv("REGISTRATION", "invite-only")
    code = c.post("/api/admin/invites", json={"note": "Lisa"}).json()["token"]
    gone = c.post("/api/admin/invites", json={}).json()
    assert c.delete(f"/api/admin/invites/{gone['id']}").status_code == 200
    alice = dict(c.cookies)

    def join(name, invite):
        c.cookies.clear()
        return c.post("/api/register", json={"username": name, "password": "pass1234", "invite": invite}).status_code

    assert join("bob", code) == 400  # a taken name must not use up the invitation
    assert join("lisa", code) == 200
    assert join("max", code) == 403
    assert join("max", gone["token"]) == 403
    as_(c, alice)
    assert [(i["note"], i["used_by"]) for i in c.get("/api/admin").json()["invites"]] == [("Lisa", "lisa")]
    late = c.post("/api/admin/invites", json={}).json()["token"]
    with db.tx() as con:
        con.execute("UPDATE signup_invites SET expires_at='2020-01-01' WHERE used_at=''")
    assert join("max", late) == 403


def test_the_last_administrator_stays(admin):
    c = admin
    assert c.post("/api/admin/users/alice/admin", json={"on": False}).status_code == 409
    assert c.post("/api/me/delete", json={"password": "pass1234"}).status_code == 409
    assert c.post("/api/admin/users/alice/block", json={"on": True}).status_code == 409
    c.post("/api/admin/users/bob/admin", json={"on": True})
    c.post("/api/admin/users/bob/block", json={"on": True})
    assert c.post("/api/admin/users/alice/admin", json={"on": False}).status_code == 409  # a blocked one does not count
    c.post("/api/admin/users/bob/block", json={"on": False})
    assert c.post("/api/admin/users/alice/admin", json={"on": False}).status_code == 200
    assert c.get("/api/admin").status_code == 403


def test_delete_needs_the_name_and_is_logged(admin):
    c = admin
    assert c.post("/api/admin/users/bob/delete", json={"confirm": "bo"}).status_code == 400
    assert c.post("/api/admin/users/bob/delete", json={"confirm": "bob"}).status_code == 200
    data = c.get("/api/admin").json()
    assert [u["name"] for u in data["users"]] == ["alice"]
    assert [(e["actor"], e["action"], e["target"]) for e in data["log"]] == [("alice", "delete", "bob"), ("", "admin_on", "alice")]


def share(c, title, members, owner="bob"):
    """A project of `owner` with these members; returns its id."""
    did = c.post("/api/docs/create", json={"title": title, "content": f"= {title}", "folder": ""}).json()["id"]
    con = db.connect()
    pid = con.execute("SELECT project_id FROM docs WHERE id=?", (did,)).fetchone()[0]
    con.close()
    for name, role in members:
        assert c.post(f"/api/projects/{pid}/members", json={"username": name, "role": role}).status_code == 200
    return pid


def test_shared_projects_get_a_new_owner(admin, monkeypatch):
    c = admin
    alice = dict(c.cookies)
    for name in ("eve", "rita"):
        c.cookies.clear()
        register_user(c, name)
        if name == "eve":
            c.post("/api/docs/create", json={"title": "Thesis", "content": "mine", "folder": ""})  # same title as bob's
            eve = dict(c.cookies)
    as_(c, c.bob)
    thesis = share(c, "Thesis", [("rita", "reviewer"), ("eve", "editor")])
    assert c.put(f"/api/projects/{thesis}/files/a.txt", content=b"kept").status_code == 200
    share(c, "Only read", [("rita", "reviewer")])
    share(c, "Private", [])
    with db.tx() as con:
        con.execute("INSERT INTO project_invites VALUES ('t',?,'editor','',?)", (thesis, db.now_iso()))
    as_(c, alice)
    before = c.get("/api/admin").json()["log"]
    plan = c.get("/api/admin/users/bob/delete").json()
    assert plan == {"to": {"eve": 1}, "lost": 3, "others": 1}  # Only read, Private, Tutorial; rita loses one
    assert c.get("/api/admin").json()["log"] == before and user(c, "bob")["projects"] == 4  # looking changes nothing
    assert c.post("/api/admin/users/bob/delete", json={"confirm": "bob"}).status_code == 200
    assert [(e["action"], e["target"], e["detail"]) for e in c.get("/api/admin").json()["log"][:2]] == [("delete", "bob", ""), ("handover", "eve", "bob")]
    as_(c, eve)
    con = db.connect()
    assert tuple(con.execute("SELECT owner,title FROM projects WHERE id=?", (thesis,)).fetchone()) == ("eve", "Thesis (2)")
    assert [r[0] for r in con.execute("SELECT username FROM project_members WHERE project_id=?", (thesis,))] == ["rita"]
    assert not con.execute("SELECT 1 FROM project_invites").fetchone()
    assert not con.execute("PRAGMA foreign_key_check").fetchall()
    con.close()
    assert c.get(f"/api/projects/{thesis}/files/a.txt").content == b"kept"
    assert "owner" in [n["text"] for n in c.get("/api/notifications").json()["items"]]


def test_a_deleted_owner_keeps_no_way_in(admin):
    c = admin
    alice = dict(c.cookies)
    as_(c, c.bob)
    share(c, "Shared", [("alice", "editor")])
    did = next(d["id"] for d in c.get("/api/docs").json()["own"] if d["title"] == "Shared")
    with db.tx() as con:
        con.execute("INSERT INTO read_tokens (token_hash, doc_id, created_at) VALUES ('t',?,?)", (did, db.now_iso()))
    as_(c, alice)
    c.post("/api/admin/users/bob/delete", json={"confirm": "bob"})
    con = db.connect()
    assert con.execute("SELECT owner FROM docs WHERE id=?", (did,)).fetchone()[0] == "alice"
    assert not con.execute("SELECT 1 FROM read_tokens").fetchone()
    con.close()


def test_a_shared_document_does_not_open_the_project_to_its_editor(admin):
    c = admin
    as_(c, c.bob)
    share(c, "Letter", [])
    did = next(d["id"] for d in c.get("/api/docs").json()["own"] if d["title"] == "Letter")
    assert c.post(f"/api/docs/{did}/share", json={"username": "alice", "role": "editor"}).status_code == 200
    assert accounts.deletion_preview("bob") == {"to": {}, "lost": 2, "others": 1}  # old versions may hold deleted files


@pytest.mark.parametrize("path,body", [("admin", {"on": False}), ("block", {"on": True}), ("delete", {"confirm": "bob"})])
def test_links_of_a_former_administrator_stop_working(admin, path, body):
    c = admin
    c.post("/api/admin/users/bob/admin", json={"on": True})
    code, reset = accounts.invite("bob", "", 7)["token"], accounts.reset_link("bob", "alice")["token"]
    assert c.post(f"/api/admin/users/bob/{path}", json=body).status_code == 200
    assert c.post("/api/password-reset", json={"token": reset, "password": "brand-new-pw"}).status_code == 404
    with db.tx() as con:
        assert not accounts.take_invite(con, code, "x")


def test_password_link_ends_with_sign_out_and_password_change(admin):
    c = admin
    token = accounts.reset_link("alice", "bob")["token"]
    assert c.post("/api/admin/users/bob/sign-out").status_code == 200  # no body needed
    assert c.post("/api/password-reset", json={"token": token, "password": "brand-new-pw"}).status_code == 404
    token = accounts.reset_link("alice", "alice")["token"]
    assert c.post("/api/me/password", json={"old": "pass1234", "new": "pass12345"}).status_code == 200
    assert c.post("/api/password-reset", json={"token": token, "password": "brand-new-pw"}).status_code == 404


def test_a_rename_in_flight_does_not_undo_a_block(admin, monkeypatch):
    from backend.routers import auth as routes
    c = admin
    as_(c, c.bob)
    monkeypatch.setattr(routes, "check_pw", lambda *a, **k: accounts.set_blocked("alice", "bob", True))
    assert c.post("/api/me/name", json={"name": "bobby", "password": "pass1234"}).status_code == 403
    assert accounts.is_blocked("bob")


def test_a_password_change_in_flight_leaves_no_session_behind_a_block(admin, monkeypatch):
    from backend.routers import auth as routes
    c = admin
    as_(c, c.bob)
    mint, made = auth.mint, []
    monkeypatch.setattr(routes, "check_pw", lambda *a, **k: accounts.set_blocked("alice", "bob", True))
    monkeypatch.setattr(auth, "mint", lambda *a, **k: made.append(mint(*a, **k)) or made[-1])
    assert c.post("/api/me/password", json={"old": "pass1234", "new": "pass-new-1"}).status_code == 403
    accounts.set_blocked("alice", "bob", False)
    assert made and c.get("/api/me", headers={"Cookie": f"session={made[0]}"}).status_code == 401
    con = db.connect()
    assert not con.execute("SELECT 1 FROM sessions WHERE username='bob'").fetchone()
    con.close()


def test_a_role_that_ended_in_flight_does_nothing_more(admin):
    iid = accounts.invite("alice", "", 7)["id"]
    for act in (lambda: accounts.drop_invite("bob", iid), lambda: asyncio.run(accounts.delete("bob", "bob")), lambda: accounts.reset_link("bob", "alice"), lambda: accounts.invite("bob", "", 7), lambda: accounts.set_admin("bob", "bob", True)):
        with pytest.raises(HTTPException) as e:
            act()
        assert e.value.status_code == 403


def test_block_drops_transfer_links(admin):
    from types import SimpleNamespace

    from backend.routers import transfer
    token = transfer.offer_download(SimpleNamespace(user="bob"), "a.txt", "text/plain", b"x")
    assert admin.get(f"/api/transfer/{token}").status_code == 200
    admin.post("/api/admin/users/bob/block", json={"on": True})
    assert admin.get(f"/api/transfer/{token}").status_code == 404


def test_nobody_gets_a_project_that_does_not_fit(admin, monkeypatch):
    c = admin
    as_(c, c.bob)
    share(c, "Big", [("alice", "editor")])
    monkeypatch.setattr("backend.services.quota.quota_cap", lambda: 10)
    assert accounts.deletion_preview("bob") == {"to": {}, "lost": 2, "others": 1}


def test_sign_out_can_revoke_the_keys(admin):
    c = admin
    assert c.post("/api/admin/users/bob/sign-out", json={}).status_code == 200
    assert user(c, "bob")["sessions"] == 0 and verify_api_key(c.key)
    c.post("/api/admin/users/bob/sign-out", json={"keys": True})
    assert verify_api_key(c.key) is None


def test_first_user_with_the_server_code_is_the_administrator(c, monkeypatch):
    monkeypatch.setenv("REGISTRATION", "invite-only")
    monkeypatch.setenv("REGISTRATION_INVITE_TOKEN", "x" * 32)
    for name, admin in (("first", True), ("second", False)):
        c.cookies.clear()
        assert c.post("/api/register", json={"username": name, "password": "pass1234", "invite": "x" * 32}).status_code == 200
        assert c.get("/api/me").json()["is_admin"] is admin


def test_first_user_of_an_open_server_is_not(c):
    register_user(c, "stranger")
    assert c.get("/api/me").json()["is_admin"] is False


def test_rename_keeps_the_role_and_dates(admin):
    c = admin
    before = user(c, "alice")
    assert before["created"] and before["seen"]
    assert c.post("/api/me/name", json={"name": "anna", "password": "pass1234"}).status_code == 200
    after = user(c, "anna")
    assert after["admin"] and after["created"] == before["created"] and after["seen"]


def test_no_titles_in_the_overview(admin):
    assert "Tutorial" not in admin.get("/api/admin").text


def test_pages_are_served(admin):
    for path in ("/admin", "/set-password"):
        r = admin.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"


def test_migration_adds_the_columns_to_an_old_database(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "old.db")
    con = db.connect()
    con.execute("CREATE TABLE users (name TEXT PRIMARY KEY, hash TEXT NOT NULL)")
    db._migrate_v60(con)
    db._migrate_v60(con)
    assert {"is_admin", "blocked_at", "created_at", "last_seen"} <= db._cols(con, "users")
    con.close()
