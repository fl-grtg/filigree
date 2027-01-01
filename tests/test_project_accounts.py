import asyncio
import sqlite3

import pytest
from conftest import login, register_user

from backend import db
from backend.services import accounts
from backend.services.notifications import create_notification, unread_count


def test_owner_rename_and_account_deletion_preserve_project_integrity(c):
    register_user(c, "alice")
    pid = c.post("/api/projects", json={"title": "Team"}).json()["id"]
    did = c.post(f"/api/projects/{pid}/docs", json={"title": "Report"}).json()["id"]
    c.put(f"/api/projects/{pid}/files/module.typ", content=b"Shared")
    register_user(c, "bob")
    login(c, "alice")
    c.post(f"/api/projects/{pid}/members", json={"username": "bob", "role": "editor"})
    nid = create_notification("alice", "system", did, "Keep inbox")
    renamed = c.post("/api/me/name", json={"name": "alice_new", "password": "pass1234"})
    assert renamed.status_code == 200, renamed.text
    login(c, "alice_new")
    assert unread_count("alice_new") == 1
    assert unread_count("alice") == 0
    with db.tx() as con:
        assert con.execute("SELECT recipient FROM notifications WHERE id=?", (nid,)).fetchone()[0] == "alice_new"
    assert c.get(f"/api/projects/{pid}").json()["owner"] == "alice_new"
    assert c.get(f"/api/docs/{did}").json()["owner"] == "alice_new"
    deleted = c.post("/api/me/delete", json={"password": "pass1234"})
    assert deleted.status_code == 200, deleted.text
    con = db.connect()
    try:
        assert con.execute("SELECT COUNT(*) FROM projects WHERE owner='alice_new'").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM project_files").fetchone()[0] == 0
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        con.close()


def test_renamed_author_keeps_checkpoint_rights(c):
    register_user(c, "alice")
    register_user(c, "bob")
    login(c, "alice")
    did = c.post("/api/docs/create", json={"title": "Doc"}).json()["id"]
    pid = c.get(f"/api/docs/{did}").json()["project_id"]
    assert c.post(f"/api/projects/{pid}/members", json={"username": "bob", "role": "editor"}).status_code == 200
    login(c, "bob")
    sid = c.post(f"/api/projects/{pid}/snapshots", json={"label": "Bob base"}).json()["id"]
    assert c.post("/api/me/name", json={"name": "bobby", "password": "pass1234"}).status_code == 200
    login(c, "bobby")
    listed = c.get(f"/api/projects/{pid}/snapshots").json()["snapshots"]
    assert next(s["author"] for s in listed if s["id"] == sid) == "bobby"
    assert c.delete(f"/api/projects/{pid}/snapshots/{sid}").status_code == 200


@pytest.mark.parametrize("by_admin", [False, True])
def test_new_account_does_not_inherit_the_inbox_of_a_deleted_one(c, by_admin):
    register_user(c, "alice")
    did = c.post("/api/docs/create", json={"title": "Secret plan"}).json()["id"]
    pid = c.get(f"/api/docs/{did}").json()["project_id"]
    register_user(c, "bob")
    login(c, "alice")
    assert c.post(f"/api/projects/{pid}/members", json={"username": "bob", "role": "editor"}).status_code == 200
    assert c.post(f"/api/docs/{did}/comments", json={"text": "@bob the password is hunter2"}).status_code == 200
    if by_admin:
        with db.tx() as con:
            con.execute("UPDATE users SET is_admin=1 WHERE name='alice'")
        asyncio.run(accounts.delete("bob", "alice"))
    else:
        login(c, "bob")
        assert "hunter2" in c.get("/api/notifications").text
        assert c.post("/api/me/delete", json={"password": "pass1234"}).status_code == 200
    c.post("/api/logout")
    register_user(c, "bob", "other-pass")
    assert c.get("/api/notifications").json() == {"unread": 0, "items": []}
    login(c, "alice")
    assert c.post(f"/api/projects/{pid}/members", json={"username": "bob", "role": "editor"}).status_code == 200
    login(c, "bob", "other-pass")
    assert [n["type"] for n in c.get("/api/notifications").json()["items"]] == ["share"]  # new items still arrive


def test_inbox_item_needs_an_existing_account(c):
    # Also covers a notification whose recipient is deleted between the check and the insert.
    with pytest.raises(sqlite3.IntegrityError), db.tx() as con:
        con.execute("INSERT INTO notifications (id, recipient, created_at) VALUES ('n_x', 'gone', 'now')")


def test_upgrade_drops_inboxes_of_deleted_accounts_and_keeps_the_others(c):
    register_user(c, "alice")
    register_user(c, "veteran")
    item = {"id": "n_keep", "recipient": "alice", "type": "mention", "doc_id": "d1", "text": "Hi", "is_read": 1,
            "created_at": db.now_iso(), "project_id": "p1", "ref": "c1", "actor": "bob"}
    before = "2026-01-01T00:00:00+00:00"
    undated = {**item, "id": "n_undated", "recipient": "veteran", "created_at": before}
    with db.tx() as con:
        con.execute("UPDATE users SET created_at='' WHERE name='veteran'")  # registered before accounts had a date
        con.execute("DROP TABLE notifications")
        db._migrate_v13(con)
        db._migrate_v29(con)
        for row in (item, undated, {**item, "id": "n_orphan", "recipient": "gone"}, {**item, "id": "n_inherited", "created_at": before}):
            con.execute(f"INSERT INTO notifications ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
        con.execute("DELETE FROM schema_version WHERE v=66")
    db.init_db()
    db.init_db()
    with db.tx() as con:
        assert [dict(r) for r in con.execute("SELECT * FROM notifications ORDER BY rowid")] == [item, undated]
        assert "idx_notifications_recipient" in {r["name"] for r in con.execute("PRAGMA index_list(notifications)")}
        assert con.execute("PRAGMA foreign_key_list(notifications)").fetchone()["on_delete"] == "CASCADE"
