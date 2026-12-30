"""API keys: creation, expiry, revocation and who may manage them."""
import re

from conftest import login, register_user

from backend import db
from backend.services.apikeys import verify_api_key

KEY_RE = re.compile(r"^tpe_[0-9a-f]{8}_[0-9a-f]{32}$")


def make_key(c, role="editor", expires=None, name="agent"):
    body = {"name": name, "role": role}
    if expires is not None:
        body["expires_in_days"] = expires
    r = c.post("/api/keys", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_key_is_shown_once_and_stored_as_hash(c):
    register_user(c, "u1")
    created = make_key(c, role="editor")
    assert KEY_RE.fullmatch(created["key"])
    assert created["prefix"] in created["key"]
    listed = c.get("/api/keys").json()["keys"]
    assert [k["prefix"] for k in listed] == [created["prefix"]] and "key" not in listed[0]
    con = db.connect()
    try:
        row = con.execute("SELECT key_hash, prefix FROM api_keys WHERE id=?",
                          (created["id"],)).fetchone()
        assert row["key_hash"] != created["key"] and len(row["key_hash"]) == 64
        assert row["prefix"] == created["prefix"]
    finally:
        con.close()
    hit = verify_api_key(created["key"])
    assert hit and (hit["user"], hit["role"]) == ("u1", "editor")
    assert verify_api_key("tpe_deadbeef_deadbeefdeadbeefdeadbeefdeadbeef") is None


def test_a_key_cannot_manage_keys(c):
    # Otherwise a leaked key could make a second one and outlive its own revocation.
    register_user(c, "u1")
    k = make_key(c, role="editor")
    c.post("/api/logout")
    hdr = {"Authorization": f"Bearer {k['key']}"}
    kid = k["id"]
    for method, path, body in (("GET", "/api/keys", None), ("POST", "/api/keys", {"name": "child", "role": "reviewer"}),
                               ("PATCH", f"/api/keys/{kid}", {"mode": "direct"}), ("POST", f"/api/keys/{kid}/webhook/test", None),
                               ("DELETE", f"/api/keys/{kid}", None)):
        assert c.request(method, path, json=body, headers=hdr).status_code == 401, (method, path)
        assert c.request(method, path, json=body).status_code == 401, (method, path)
    login(c, "u1")
    assert [(x["id"], x["mode"]) for x in c.get("/api/keys").json()["keys"]] == [(kid, "auto")]


def test_keys_revoke_and_expiry(c):
    register_user(c, "u1")
    created = make_key(c)
    assert verify_api_key(created["key"])
    assert c.delete(f"/api/keys/{created['id']}").status_code == 200
    assert verify_api_key(created["key"]) is None
    assert c.get("/api/keys").json()["keys"] == []  # gone from list
    created2 = make_key(c, name="short", expires=1)
    assert created2["expires_at"] and verify_api_key(created2["key"])
    con = db.connect()
    try:
        con.execute("UPDATE api_keys SET expires_at=? WHERE id=?", ("2000-01-01T00:00:00", created2["id"]))
        con.commit()
    finally:
        con.close()
    assert verify_api_key(created2["key"]) is None


def test_keys_role_update_keeps_secret(c):
    register_user(c, "u1")
    k = make_key(c, role="reviewer")
    for role in ("editor", "reviewer"):
        r = c.patch(f"/api/keys/{k['id']}", json={"role": role})
        assert r.status_code == 200 and r.json()["role"] == role
        assert verify_api_key(k["key"])["role"] == role  # same secret, no reissue


def test_keys_role_update_guards(c):
    register_user(c, "u1")
    k = make_key(c, role="reviewer")
    assert c.patch(f"/api/keys/{k['id']}", json={"role": "owner"}).status_code == 400
    assert c.post("/api/keys", json={"name": "x", "role": "owner"}).status_code == 400
    assert c.patch("/api/keys/k_missing", json={"role": "editor"}).status_code == 404
    register_user(c, "u2")
    assert c.patch(f"/api/keys/{k['id']}", json={"role": "editor"}).status_code == 404
    assert c.delete(f"/api/keys/{k['id']}").status_code == 404
    login(c, "u1")
    assert c.delete(f"/api/keys/{k['id']}").status_code == 200
    assert c.patch(f"/api/keys/{k['id']}", json={"role": "editor"}).status_code == 404


def test_key_mode_is_stored_listed_and_changeable(c):
    register_user(c, "u1")
    k = make_key(c)
    assert c.get("/api/keys").json()["keys"][0]["mode"] == "auto"
    assert c.post("/api/keys", json={"name": "careful", "role": "editor", "mode": "propose"}).json()["mode"] == "propose"
    assert c.post("/api/keys", json={"name": "bad", "role": "editor", "mode": "yolo"}).status_code == 400
    r = c.patch(f"/api/keys/{k['id']}", json={"mode": "direct"})
    assert r.status_code == 200 and r.json() == {"ok": True, "id": k["id"], "role": "editor", "mode": "direct"}
    assert c.patch(f"/api/keys/{k['id']}", json={}).status_code == 400
