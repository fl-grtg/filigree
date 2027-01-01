"""Two-factor sign-in: the codes themselves, and that no way to a session gets around them."""
import base64
import logging
from types import SimpleNamespace

import pytest
from conftest import register_user
from fastapi.testclient import TestClient

from backend import auth, db, main, ratelimit
from backend.services import accounts, project_git, two_factor
from backend.services.apikeys import verify_api_key
from scripts import admin as admin_script
from scripts import reset_password

PW = "pass1234"
NOW = 1_800_000_000


@pytest.fixture()
def clock(monkeypatch):
    """The server's clock, moved by hand: every step shows a new code."""
    k = SimpleNamespace(now=NOW)
    k.next = lambda steps=1: setattr(k, "now", k.now + 30 * steps)
    monkeypatch.setattr(two_factor.time, "time", lambda: k.now)
    return k


def code(secret, clock, steps=0):
    return two_factor._code(secret, clock.now // 30 + steps)


def turn_on(c, clock):
    r = c.post("/api/me/two-factor/setup", json={"password": PW})
    assert r.status_code == 200, r.text
    secret = r.json()["secret"]
    r = c.post("/api/me/two-factor/enable", json={"code": code(secret, clock)})
    assert r.status_code == 200, r.text
    clock.next()
    return secret, r.json()["backup_codes"]


@pytest.fixture()
def alice(c, clock):
    """alice with two-factor sign-in, signed out: (client, secret, backup codes)."""
    register_user(c, "alice")
    secret, codes = turn_on(c, clock)
    c.cookies.clear()
    return c, secret, codes


def sign_in(c, name="alice", pw=PW, **more):
    c.cookies.clear()
    return c.post("/api/login", json={"username": name, "password": pw, **more})


def reason(r):
    detail = r.json()["detail"]
    return detail["code"] if isinstance(detail, dict) else detail


def rows(sql, *args):
    con = db.connect()
    try:
        return [tuple(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


def test_codes_match_the_rfc_6238_examples():
    secret = base64.b32encode(b"12345678901234567890").decode()
    for at, want in ((59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (1234567890, "005924"), (2000000000, "279037"), (20000000000, "353130")):
        assert two_factor._code(secret, at // 30) == want


# --- turning it on ---

def test_setup_needs_password_and_counts_only_after_a_code(c, clock):
    register_user(c, "alice")
    assert c.post("/api/me/two-factor/setup", json={"password": "wrong-one"}).status_code == 401
    assert c.post("/api/me/two-factor/enable", json={"code": "123456"}).status_code == 409  # nothing was set up
    data = c.post("/api/me/two-factor/setup", json={"password": PW}).json()
    assert data["uri"] == f"otpauth://totp/Typst%20Editor:alice?secret={data['secret']}&issuer=Typst%20Editor"
    assert c.get("/api/me").json()["two_factor"] is False
    wrong = f"{(int(code(data['secret'], clock)) + 1) % 1_000_000:06d}"
    assert reason(c.post("/api/me/two-factor/enable", json={"code": wrong})) == "two_factor_wrong"
    with TestClient(main.app) as other:
        assert sign_in(other).status_code == 200  # an unfinished setup locks nobody out
    r = c.post("/api/me/two-factor/enable", json={"code": code(data["secret"], clock)})
    assert len(set(r.json()["backup_codes"])) == 10
    assert c.get("/api/me").json()["two_factor"] is True  # this session goes on
    assert c.post("/api/me/two-factor/setup", json={"password": PW}).status_code == 409  # no silent replacement


def test_turning_it_on_ends_other_sessions_and_login_links(c, clock):
    register_user(c, "alice")
    key = c.post("/api/keys", json={"name": "bot"}).json()["key"]
    _tid, link = auth.mint_login_token("alice")
    with TestClient(main.app) as other:
        assert sign_in(other).status_code == 200
        turn_on(c, clock)
        assert other.get("/api/me").status_code == 401
        assert other.post("/api/login/token", json={"token": link}).status_code == 401
    assert c.get("/api/me").status_code == 200
    assert verify_api_key(key)


def test_only_accounts_with_a_password(c, monkeypatch):
    register_user(c, "alice")
    with db.tx() as con:
        con.execute("UPDATE users SET hash=? WHERE name='alice'", (auth.OIDC_HASH_SENTINEL,))
    assert c.post("/api/me/two-factor/setup", json={"password": ""}).status_code == 401
    monkeypatch.setenv("DISABLE_PASSWORD_LOGIN", "true")
    assert c.post("/api/me/two-factor/setup", json={"password": PW}).status_code == 403


# --- signing in ---

def test_password_alone_opens_no_session(alice, clock):
    c, secret, _codes = alice
    r = sign_in(c)
    assert r.status_code == 401 and reason(r) == "two_factor"
    assert "set-cookie" not in r.headers and rows("SELECT COUNT(*) FROM sessions WHERE username='alice'") == [(1,)]
    assert reason(sign_in(c, pw="wrong-one")) == "Invalid login"
    assert reason(sign_in(c, pw="wrong-one", code=code(secret, clock))) == "Invalid login"  # says nothing about the code
    r = sign_in(c, name="ALICE", code=code(secret, clock))
    assert r.json() == {"user": "alice"} and c.get("/api/me").status_code == 200


def test_a_code_works_once_and_only_around_its_time(alice, clock):
    c, secret, _codes = alice
    clock.next(10)
    now = code(secret, clock)
    assert reason(sign_in(c, code=code(secret, clock, -2))) == "two_factor_wrong"
    assert reason(sign_in(c, code=code(secret, clock, 2))) == "two_factor_wrong"
    assert sign_in(c, code=f"{now[:3]} {now[3:]}").status_code == 200  # as the app shows it
    assert reason(sign_in(c, code=now)) == "two_factor_wrong"
    assert reason(sign_in(c, code=code(secret, clock, -1))) == "two_factor_wrong"  # older than the used one
    assert sign_in(c, code=code(secret, clock, 1)).status_code == 200  # a fast clock


def test_the_code_of_the_setup_does_not_sign_in(c, clock):
    register_user(c, "alice")
    secret = c.post("/api/me/two-factor/setup", json={"password": PW}).json()["secret"]
    used = code(secret, clock)
    assert c.post("/api/me/two-factor/enable", json={"code": used}).status_code == 200
    assert reason(sign_in(c, code=used)) == "two_factor_wrong"


def test_backup_codes_work_once(alice):
    c, _secret, codes = alice
    assert sign_in(c, code=codes[0].upper().replace("-", " ")).status_code == 200
    assert c.get("/api/me").json()["two_factor"] is True
    assert reason(sign_in(c, code=codes[0])) == "two_factor_wrong"
    assert reason(sign_in(c, code="aaaa-aaaa-aaaa-aaaa")) == "two_factor_wrong"


def test_wrong_codes_are_limited_per_account_but_backup_codes_still_work(alice, clock, monkeypatch):
    c, secret, codes = alice
    monkeypatch.setenv("RATE_LOGIN_PER_MIN", "1000")
    wrong = f"{(int(code(secret, clock)) + 1) % 1_000_000:06d}"
    assert [sign_in(c, code=wrong).status_code for _ in range(two_factor.WRONG_CODES + 1)] == [401] * two_factor.WRONG_CODES + [429]
    assert reason(sign_in(c, code=code(secret, clock))) == "two_factor_wait"  # even the right one
    assert sign_in(c, code=codes[0]).status_code == 200
    ratelimit.clear()
    for _ in range(two_factor.WRONG_CODES - 1):
        sign_in(c, code=wrong)
    assert sign_in(c, code=code(secret, clock)).status_code == 200  # and starts the count anew
    assert sign_in(c, code=wrong).status_code == 401


def test_without_the_secret_key_no_app_code_works(alice, monkeypatch):
    c, _secret, codes = alice
    monkeypatch.setattr(project_git, "unseal", lambda stored: "")
    empty = two_factor._code("", NOW // 30 + 1)
    assert reason(sign_in(c, code=empty)) == "two_factor_wrong"
    assert sign_in(c, code=codes[0]).status_code == 200


# --- ways around it ---

def test_a_new_password_leaves_it_on_and_opens_no_session(alice, clock):
    c, secret, _codes = alice
    r = c.post("/api/password-reset", json={"token": accounts.reset_link("", "alice")["token"], "password": "by-link-pw"})
    assert r.status_code == 200 and "set-cookie" not in r.headers
    assert reason(sign_in(c, pw="by-link-pw")) == "two_factor"
    reset_password.reset_password("alice", "by-script-pw")
    assert reason(sign_in(c, pw="by-script-pw")) == "two_factor"
    assert sign_in(c, pw="by-script-pw", code=code(secret, clock)).status_code == 200
    assert c.post("/api/me/password", json={"old": "by-script-pw", "new": "by-hand-pw"}).status_code == 200
    assert reason(sign_in(c, pw="by-hand-pw")) == "two_factor"


def test_a_new_name_keeps_it(alice, clock):
    c, secret, codes = alice
    assert sign_in(c, code=code(secret, clock)).status_code == 200
    assert c.post("/api/me/name", json={"name": "alicia", "password": PW}).status_code == 200
    assert c.get("/api/me").json()["two_factor"] is True
    assert reason(sign_in(c, name="alicia")) == "two_factor"
    assert reason(sign_in(c, name="alicia", code=code(secret, clock))) == "two_factor_wrong"  # still used
    assert sign_in(c, name="alicia", code=codes[0]).status_code == 200


def test_login_links_do_not_skip_it(alice):
    c, _secret, _codes = alice
    _tid, link = auth.mint_login_token("alice")  # one that got into the database all the same
    r = c.post("/api/login/token", json={"token": link})
    assert r.status_code == 401 and "set-cookie" not in r.headers


def test_a_sign_in_under_way_does_not_outrun_it(c, clock, monkeypatch):
    """The password was checked before two-factor sign-in went on, the session comes after."""
    register_user(c, "alice")
    _tid, link = auth.mint_login_token("alice")
    real = auth.mint

    def late(*args, **kwargs):
        with db.tx() as con:
            con.execute("INSERT OR REPLACE INTO two_factor (username, secret, enabled_at) VALUES ('alice', 'x', 'now')")
        return real(*args, **kwargs)

    monkeypatch.setattr(auth, "mint", late)
    assert reason(sign_in(c)) == "two_factor"
    with db.tx() as con:
        con.execute("DELETE FROM two_factor")
    assert c.post("/api/login/token", json={"token": link}).status_code == 401
    assert c.get("/api/me").status_code == 401


def test_every_mint_of_a_session_is_known():
    """A new way to a session has to decide about the second step: extend this list only then."""
    found = {}
    for path in sorted((db.ROOT / "backend").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if n := text.count("auth.mint(") + text.count("auth.mint,") + text.count("return mint("):
            found[path.relative_to(db.ROOT / "backend").as_posix()] = n
    # auth.py: password; routers/auth.py: login link, registration, new password; oidc.py: the provider's own second step;
    # services/passkeys.py: the device asked for a PIN, fingerprint or face, which is a second factor of its own
    assert found == {"auth.py": 1, "routers/auth.py": 3, "routers/oidc.py": 1, "services/passkeys.py": 1}


# --- turning it off, new backup codes ---

def test_turning_it_off_needs_password_and_code(alice, clock):
    c, secret, codes = alice
    sign_in(c, code=code(secret, clock))
    clock.next()
    off = "/api/me/two-factor/disable"
    assert c.post(off, json={"password": "wrong-one", "code": codes[0]}).status_code == 401
    assert reason(c.post(off, json={"password": PW, "code": "000000x"})) == "two_factor_wrong"
    assert c.get("/api/me").json()["two_factor"] is True  # a wrong password used up no code
    assert c.post(off, json={"password": PW, "code": code(secret, clock)}).status_code == 200
    assert c.get("/api/me").json()["two_factor"] is False
    assert sign_in(c).status_code == 200


def test_new_backup_codes_replace_the_old(alice, clock):
    c, secret, codes = alice
    sign_in(c, code=code(secret, clock))
    clock.next()
    path = "/api/me/two-factor/backup-codes"
    assert c.post(path, json={"password": "wrong-one", "code": code(secret, clock)}).status_code == 401
    assert c.post(path, json={"password": PW, "code": "nope"}).status_code == 401
    new = c.post(path, json={"password": PW, "code": code(secret, clock)}).json()["backup_codes"]
    assert len(new) == 10 and not set(new) & set(codes)
    assert sign_in(c, code=codes[0]).status_code == 401
    assert sign_in(c, code=new[0]).status_code == 200


def test_api_keys_work_on_but_manage_nothing(alice, clock):
    c, secret, codes = alice
    sign_in(c, code=code(secret, clock))
    key = c.post("/api/keys", json={"name": "bot"}).json()["key"]
    c.cookies.clear()
    head = {"Authorization": f"Bearer {key}"}
    assert verify_api_key(key)
    for path in ("setup", "enable", "disable", "backup-codes"):
        assert c.post(f"/api/me/two-factor/{path}", json={"password": PW, "code": codes[0]}, headers=head).status_code == 401


# --- somebody else helps ---

def test_administrator_resets_it_with_a_log_entry(alice):
    c, _secret, _codes = alice
    register_user(c, "bob")
    assert c.post("/api/admin/users/alice/reset-two-factor").status_code == 403
    admin_script.main(["add", "bob"])
    assert [u["two_factor"] for u in c.get("/api/admin").json()["users"]] == [True, False]
    assert c.post("/api/admin/users/bob/reset-two-factor").status_code == 409  # the own one: settings
    assert c.post("/api/admin/users/nobody/reset-two-factor").status_code == 404
    while ratelimit.allow("two-factor:alice", two_factor.WRONG_CODES, two_factor.WRONG_WINDOW):
        pass  # alice has tried too many codes
    for _ in range(2):  # the second time there is nothing left to do, nor to log
        assert c.post("/api/admin/users/alice/reset-two-factor").status_code == 200
    log = [(e["actor"], e["action"], e["target"]) for e in c.get("/api/admin").json()["log"]]
    assert log.count(("bob", "two_factor_off", "alice")) == 1
    assert rows("SELECT * FROM backup_codes") == []
    assert ratelimit.allow("two-factor:alice", 1, two_factor.WRONG_WINDOW)  # and a new setup is not locked
    assert sign_in(c).status_code == 200


def test_the_only_administrator_gets_back_in_with_the_script(alice, capsys):
    c, _secret, _codes = alice
    admin_script.main(["add", "alice"])
    admin_script.main(["reset-2fa", "ALICE"])
    assert "turned off: alice" in capsys.readouterr().out
    assert sign_in(c).status_code == 200
    assert ("", "two_factor_off") in [(e["actor"], e["action"]) for e in c.get("/api/admin").json()["log"]]
    with pytest.raises(SystemExit, match="not on"):
        admin_script.main(["reset-2fa", "alice"])
    with pytest.raises(SystemExit, match="unknown user"):
        admin_script.main(["reset-2fa", "nobody"])


# --- what is stored and written ---

def test_nothing_secret_is_stored_or_logged(c, clock, caplog):
    caplog.set_level(logging.DEBUG)
    register_user(c, "alice")
    secret, codes = turn_on(c, clock)
    now = code(secret, clock)
    for tried in ("", "999999", codes[1], now, now):
        sign_in(c, code=tried)
    con = db.connect()
    dump = "\n".join(con.iterdump())
    con.close()
    assert project_git.unseal(rows("SELECT secret FROM two_factor")[0][0]) == secret
    for word in (secret, *codes, *(x.replace("-", "") for x in codes)):
        assert word not in dump and word not in caplog.text
    assert now not in caplog.text
