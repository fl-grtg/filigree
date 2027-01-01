"""Passkeys: a device made of plain keys signs in, and everything that must not get it a session."""
import base64
import hashlib
import json
import secrets
from types import SimpleNamespace

import cbor2
import pytest
from conftest import login, register_user
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from backend import auth, db, main, ratelimit
from backend.services import accounts, passkeys, two_factor
from scripts import admin as admin_script
from scripts.reset_password import reset_password

PW = "pass1234"
SITE = "https://typst.example.com"
UP, UV, AT = 1, 4, 64


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class Device:
    """An authenticator with one passkey. What a real one or a browser refuses to do is an argument here."""

    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id = secrets.token_bytes(20)
        self.count = 0
        self.handle = ""

    def _client(self, kind, options, origin):
        return json.dumps({"type": f"webauthn.{kind}", "challenge": options["challenge"], "origin": origin, "crossOrigin": False}).encode()

    def _head(self, rp_id, flags):
        return hashlib.sha256(rp_id.encode()).digest() + bytes([flags]) + self.count.to_bytes(4, "big")

    def make(self, options, origin=SITE, rp_id=None, flags=UP | UV, name=""):
        self.handle = options["user"]["id"]
        n = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})
        data = self._head(rp_id or options["rp"]["id"], flags | AT) + bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cose
        return {"id": b64(self.id), "client_data": b64(self._client("create", options, origin)),
                "attestation": b64(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})), "name": name}

    def sign(self, options, origin=SITE, rp_id=None, flags=UP | UV, kind="get", **more):
        client, data = self._client(kind, options, origin), self._head(rp_id or options["rpId"], flags)
        signature = self.key.sign(data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return {"id": b64(self.id), "client_data": b64(client), "authenticator_data": b64(data), "signature": b64(signature), "user_handle": self.handle, **more}


@pytest.fixture()
def c(c, monkeypatch):
    for bucket in ("LOGIN", "PW", "AUTH"):
        monkeypatch.setenv(f"RATE_{bucket}_PER_MIN", "1000")
    c.base_url = SITE
    return c


@pytest.fixture()
def clock(monkeypatch):
    k = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(passkeys, "time", SimpleNamespace(monotonic=lambda: k.now))
    return k


def add(c, device=None, pw=PW, code="", **more):
    device = device or Device()
    r = c.post("/api/me/passkeys/options", json={"password": pw, "code": code})
    assert r.status_code == 200, r.text
    r = c.post("/api/me/passkeys", json=device.make(r.json(), **more))
    assert r.status_code == 200, r.text
    return device


def ask(c):
    r = c.post("/api/login/passkey/options")
    assert r.status_code == 200, r.text
    return r.json()


def sign_in(c, device, **more):
    c.cookies.clear()
    return c.post("/api/login/passkey", json=device.sign(ask(c), **more))


def reason(r):
    detail = r.json()["detail"]
    return detail["code"] if isinstance(detail, dict) else detail


def refused(c, r):
    return r.status_code == 401 and reason(r) == "passkey_failed" and "set-cookie" not in r.headers and c.get("/api/me").status_code == 401


def run(sql, *args):
    with db.tx() as con:
        return [tuple(r) for r in con.execute(sql, args).fetchall()]


@pytest.fixture()
def alice(c):
    """alice with one passkey, signed out: (client, device)."""
    register_user(c, "alice")
    device = add(c, name="Laptop")
    c.post("/api/logout")
    return c, device


# --- the own passkeys ---

def test_add_name_use_and_remove_several(c):
    register_user(c, "alice")
    first, second = add(c, name="Laptop"), add(c)
    assert first.handle == second.handle and "alice" not in base64.urlsafe_b64decode(first.handle + "==").decode("latin1")
    mine = c.get("/api/me/passkeys").json()["passkeys"]
    assert [k["name"] for k in mine] == ["Laptop", "Passkey"] and all(k["created_at"] and not k["last_used"] and k["origin"] == SITE for k in mine)
    assert set(mine[0]) == {"id", "name", "origin", "created_at", "last_used"}
    mine = c.patch(f"/api/me/passkeys/{mine[1]['id']}", json={"name": "Phone"}).json()["passkeys"]
    assert [k["name"] for k in mine] == ["Laptop", "Phone"]
    r = sign_in(c, second)
    assert r.json() == {"user": "alice"} and c.get("/api/me").json()["user"] == "alice"
    assert [bool(k["last_used"]) for k in c.get("/api/me/passkeys").json()["passkeys"]] == [False, True]
    for path in ("/api/me/passkeys/options", f"/api/me/passkeys/{mine[1]['id']}/remove"):
        assert [c.post(path, json=body).status_code for body in ({}, {"password": "wrong-one"})] == [401, 401]
    left = c.post(f"/api/me/passkeys/{mine[1]['id']}/remove", json={"password": PW}).json()["passkeys"]
    assert [k["name"] for k in left] == ["Laptop"]
    assert refused(c, sign_in(c, second))
    assert sign_in(c, first).status_code == 200


def test_adding_and_removing_need_the_code_too(c, monkeypatch):
    """Else somebody with the password and an open session could make a way past the second step."""
    now = 1_800_000_000
    monkeypatch.setattr(two_factor, "time", SimpleNamespace(time=lambda: now))
    register_user(c, "alice")
    secret = c.post("/api/me/two-factor/setup", json={"password": PW}).json()["secret"]
    codes = c.post("/api/me/two-factor/enable", json={"code": two_factor._code(secret, now // 30)}).json()["backup_codes"]
    assert reason(c.post("/api/me/passkeys/options", json={"password": PW})) == "two_factor"
    assert reason(c.post("/api/me/passkeys/options", json={"password": PW, "code": "aaaa-aaaa-aaaa-aaaa"})) == "two_factor_wrong"
    device = add(c, code=codes[0])
    pid = c.get("/api/me/passkeys").json()["passkeys"][0]["id"]
    assert reason(c.post(f"/api/me/passkeys/{pid}/remove", json={"password": PW})) == "two_factor"
    assert sign_in(c, device).status_code == 200 and c.get("/api/me").json()["two_factor"] is True  # no code asked
    c.cookies.clear()
    assert reason(c.post("/api/login", json={"username": "alice", "password": PW})) == "two_factor"  # the password still needs it
    sign_in(c, device)
    assert c.post(f"/api/me/passkeys/{pid}/remove", json={"password": PW, "code": codes[1]}).json()["passkeys"] == []


def test_only_the_session_that_proved_itself_can_finish(c):
    register_user(c, "alice")
    options = c.post("/api/me/passkeys/options", json={"password": PW}).json()
    with TestClient(main.app, base_url=SITE) as other:
        login(other, "alice")
        assert reason(other.post("/api/me/passkeys", json=Device().make(options))) == "passkey_failed"
    assert reason(c.post("/api/me/passkeys", json=Device().make(options))) == "passkey_failed"  # and that used it up
    register_user(c, "bob")
    asked = ask(c)
    assert reason(c.post("/api/me/passkeys", json=Device().make({**options, "challenge": asked["challenge"]}))) == "passkey_failed"  # one for signing in
    assert run("SELECT COUNT(*) FROM passkeys") == [(0,)]


def test_a_device_that_does_not_check_its_owner_cannot_be_added(c):
    register_user(c, "alice")
    for bad in ({"flags": UP}, {"flags": UV}, {"origin": "https://evil.example"}, {"origin": "http://typst.example.com"}, {"rp_id": "example.com"}):
        options = c.post("/api/me/passkeys/options", json={"password": PW}).json()
        assert options["authenticatorSelection"]["userVerification"] == "required" and options["authenticatorSelection"]["residentKey"] == "required"
        assert reason(c.post("/api/me/passkeys", json=Device().make(options, **bad))) == "passkey_failed", bad


def test_others_cannot_touch_or_take_over_a_passkey(alice):
    c, device = alice
    pid = run("SELECT id FROM passkeys")[0][0]
    register_user(c, "bob")
    assert c.get("/api/me/passkeys").json()["passkeys"] == []
    assert c.patch(f"/api/me/passkeys/{pid}", json={"name": "x"}).status_code == 404
    assert c.post(f"/api/me/passkeys/{pid}/remove", json={"password": PW}).status_code == 404
    options = c.post("/api/me/passkeys/options", json={"password": PW}).json()
    assert reason(c.post("/api/me/passkeys", json=device.make(options))) == "passkey_failed"  # the same credential ID again
    assert run("SELECT username FROM passkeys") == [("alice",)]


def test_no_more_than_the_limit(c, monkeypatch):
    monkeypatch.setattr(passkeys, "MAX_PER_USER", 2)
    register_user(c, "alice")
    late = c.post("/api/me/passkeys/options", json={"password": PW}).json()
    add(c)
    options = c.post("/api/me/passkeys/options", json={"password": PW}).json()
    assert len(options["excludeCredentials"]) == 1  # the same device is not offered twice
    add(c)
    assert reason(c.post("/api/me/passkeys/options", json={"password": PW})) == "passkey_many"
    assert reason(c.post("/api/me/passkeys", json=Device().make(late))) == "passkey_many"


# --- what must not open a session ---

def test_a_challenge_works_once_and_not_for_long(alice, clock):
    c, device = alice
    answer = device.sign(ask(c))
    assert c.post("/api/login/passkey", json=answer).status_code == 200
    c.cookies.clear()
    assert refused(c, c.post("/api/login/passkey", json=answer))
    late = ask(c)
    clock.now += passkeys.TTL
    assert refused(c, c.post("/api/login/passkey", json=device.sign(late)))
    wasted, other = ask(c), ask(c)
    assert {**wasted, "challenge": ""} == {**other, "challenge": ""} and not wasted.get("allowCredentials")  # tells nobody who exists
    assert refused(c, c.post("/api/login/passkey", json=device.sign(wasted, flags=UP)))
    assert refused(c, c.post("/api/login/passkey", json=device.sign(wasted)))  # a failed try uses it up as well
    assert refused(c, c.post("/api/login/passkey", json=device.sign({**wasted, "challenge": b64(secrets.token_bytes(32))})))


def test_wrong_signature_address_or_kind_is_refused(alice):
    c, device = alice
    stranger = Device()
    stranger.id, stranger.handle = device.id, device.handle
    assert refused(c, sign_in(c, stranger))
    for bad in ({"flags": UP}, {"flags": UV}, {"kind": "create"}, {"rp_id": "example.com"}, {"origin": "https://evil.example"}, {"origin": "http://typst.example.com"},
                {"origin": SITE + ":8443"}, {"origin": "https://sub.typst.example.com"}, {"user_handle": b64(b"somebody else")}):
        assert refused(c, sign_in(c, device, **bad)), bad
    for junk in ({"client_data": ""}, {"client_data": b64(b"[]")}, {"client_data": b64(b"\xff")}, {"authenticator_data": "AAAA"}, {"signature": ""}):
        assert refused(c, sign_in(c, device, **junk)), junk
    assert sign_in(c, device).status_code == 200


def test_a_made_up_host_header_opens_nothing(alice):
    """A page on another port or a sibling domain can get a signature, but not one the server takes, whatever Host it sends along."""
    c, device = alice
    for host in ("typst.example.com:8443", "sub.typst.example.com", "example.com"):
        r = c.post("/api/login/passkey/options", headers={"host": host})
        assert r.json()["rpId"] == host.split(":")[0]
        answer = device.sign(r.json(), origin=f"https://{host}", rp_id="typst.example.com")
        assert refused(c, c.post("/api/login/passkey", json=answer, headers={"host": host})), host


def test_behind_a_proxy(c):
    """TLS ends at the proxy and the app sees plain HTTP. Only Host counts, forwarded headers of a client change nothing."""
    c.base_url = "http://typst.example.com"
    register_user(c, "alice")
    forged = {"x-forwarded-host": "evil.example", "x-forwarded-proto": "http"}
    options = c.post("/api/me/passkeys/options", json={"password": PW}, headers=forged).json()
    assert options["rp"]["id"] == "typst.example.com"
    device = Device()
    assert c.post("/api/me/passkeys", json=device.make(options), headers={**forged, "origin": SITE}).status_code == 200
    assert sign_in(c, device).status_code == 200
    assert refused(c, sign_in(c, device, origin="http://typst.example.com"))


def test_which_addresses_can_have_passkeys(c):
    register_user(c, "alice")
    for host in ("192.168.1.20", "127.0.0.1:8978", "[::1]:8978", "a_b", "x y", "evil.example/typst.example.com"):
        assert reason(c.post("/api/login/passkey/options", headers={"host": host})) == "passkey_address", host
    c.base_url = "http://localhost:8978"
    login(c, "alice")
    device = add(c, origin="http://localhost:8978")
    assert sign_in(c, device, origin="http://localhost:8978").status_code == 200


def test_a_new_domain_leaves_them_listed_but_useless(alice):
    c, device = alice
    c.base_url = "https://new.example.com"
    assert refused(c, sign_in(c, device, origin="https://new.example.com"))
    login(c, "alice")
    assert [k["origin"] for k in c.get("/api/me/passkeys").json()["passkeys"]] == [SITE]
    options = c.post("/api/me/passkeys/options", json={"password": PW}).json()
    assert options["excludeCredentials"] == [] and options["user"]["id"] != device.handle  # else a device drops the one of another port
    pid = c.get("/api/me/passkeys").json()["passkeys"][0]["id"]
    assert c.post(f"/api/me/passkeys/{pid}/remove", json={"password": PW}).status_code == 200


def test_a_copied_device_is_noticed(alice):
    c, device = alice
    device.count = 5
    assert sign_in(c, device).status_code == 200
    device.count = 5
    assert refused(c, sign_in(c, device))
    device.count = 6
    assert sign_in(c, device).status_code == 200


def test_blocked_users_stay_out(alice):
    c, device = alice
    accounts.set_blocked("", "alice", True)
    r = sign_in(c, device)
    assert r.status_code == 403 and "blocked" in reason(r) and "set-cookie" not in r.headers
    assert refused(c, sign_in(c, device, flags=UP))  # only the owner of the passkey learns that
    accounts.set_blocked("", "alice", False)
    assert sign_in(c, device).status_code == 200


def test_single_sign_on_only_has_no_passkeys(alice, monkeypatch):
    c, device = alice
    asked = ask(c)
    monkeypatch.setenv("DISABLE_PASSWORD_LOGIN", "true")
    assert c.post("/api/login/passkey/options").status_code == 403
    assert c.post("/api/login/passkey", json=device.sign(asked)).status_code == 403
    c.cookies.set(auth.COOKIE, auth.mint("alice"))
    assert c.get("/api/me").status_code == 200
    assert c.post("/api/me/passkeys/options", json={"password": PW}).status_code == 403


def test_accounts_of_a_provider_have_no_passkeys(alice):
    """Without a password the provider alone decides, also on a server that has both."""
    c, device = alice
    c.cookies.set(auth.COOKIE, auth.mint("alice"))
    late = c.post("/api/me/passkeys/options", json={"password": PW}).json()
    run("UPDATE users SET hash=? WHERE name='alice'", auth.OIDC_HASH_SENTINEL)
    assert c.post("/api/me/passkeys", json=Device().make(late)).status_code == 403
    assert c.post("/api/me/passkeys/options", json={"password": ""}).status_code == 401
    assert refused(c, sign_in(c, device))


def test_signing_in_again_takes_only_the_same_account(alice):
    c, device = alice
    r = sign_in(c, device, username="bob")
    assert r.status_code == 409 and reason(r) == "passkey_other" and "set-cookie" not in r.headers
    assert refused(c, sign_in(c, Device(), username="bob"))
    assert sign_in(c, device, username="alice").json() == {"user": "alice"}


def test_removed_while_signing_in(alice, monkeypatch):
    c, device = alice
    real = auth.mint

    def late(*args, **kwargs):
        run("DELETE FROM passkeys")
        return real(*args, **kwargs)

    monkeypatch.setattr(auth, "mint", late)
    assert refused(c, sign_in(c, device))
    assert run("SELECT COUNT(*) FROM sessions") == [(0,)]


def test_tries_are_limited(alice, monkeypatch):
    c, device = alice
    ratelimit.clear()
    monkeypatch.setenv("RATE_LOGIN_PER_MIN", "5")
    limit = 5
    codes = [c.post("/api/login/passkey/options").status_code for _ in range(limit + 1)]
    assert codes == [200] * limit + [429]
    assert c.post("/api/login/passkey", json=device.sign({"challenge": "AAAA", "rpId": "typst.example.com"})).status_code == 429


def test_open_challenges_are_bounded(alice, monkeypatch):
    c, device = alice
    monkeypatch.setattr(passkeys, "_open", {})
    monkeypatch.setattr(passkeys, "MAX_OPEN", 2)
    first, _second, third = ask(c), ask(c), ask(c)
    assert len(passkeys._open) == 2
    assert refused(c, c.post("/api/login/passkey", json=device.sign(first)))  # the oldest made room
    assert c.post("/api/login/passkey", json=device.sign(third)).status_code == 200


# --- what happens around it ---

def test_password_and_name_changes_keep_them(alice):
    c, device = alice
    login(c, "alice")
    assert c.post("/api/me/password", json={"old": PW, "new": "another-pw"}).status_code == 200
    assert c.post("/api/me/name", json={"name": "alicia", "password": "another-pw"}).status_code == 200
    assert sign_in(c, device).json() == {"user": "alicia"}
    assert c.post("/api/me/delete", json={"password": "another-pw"}).status_code == 200
    assert run("SELECT COUNT(*) FROM passkeys") == [(0,)]
    register_user(c, "alicia")
    assert refused(c, sign_in(c, device))


@pytest.mark.parametrize("way", ["link", "script"])
def test_a_password_set_from_outside_removes_the_passkeys_of_that_account_only(alice, way):
    c, device = alice
    register_user(c, "bob")
    bobs = add(c)
    if way == "link":
        admin_script.main(["add", "bob"])
        token = c.post("/api/admin/users/alice/reset-link").json()["token"]
        assert sign_in(c, device).status_code == 200  # the link alone changes nothing
        assert c.post("/api/password-reset", json={"token": token, "password": "another-pw"}).json() == {"user": "alice"}
    else:
        reset_password("alice", "another-pw")
    assert refused(c, sign_in(c, device))
    assert sign_in(c, bobs).json() == {"user": "bob"}


def test_administrator_resets_them_with_a_log_entry(alice):
    c, device = alice
    register_user(c, "bob")
    assert c.post("/api/admin/users/alice/reset-passkeys").status_code == 403
    admin_script.main(["add", "bob"])
    assert [u["passkeys"] for u in c.get("/api/admin").json()["users"]] == [1, 0]
    assert c.post("/api/admin/users/bob/reset-passkeys").status_code == 409  # the own ones: settings
    assert c.post("/api/admin/users/nobody/reset-passkeys").status_code == 404
    for _ in range(2):
        assert c.post("/api/admin/users/alice/reset-passkeys").status_code == 200
    log = [(e["actor"], e["action"], e["target"], e["detail"]) for e in c.get("/api/admin").json()["log"]]
    assert [e for e in log if e[1] == "passkeys_off"] == [("bob", "passkeys_off", "alice", "1")]
    assert refused(c, sign_in(c, device))
    login(c, "alice")
