"""Passkeys (WebAuthn): a signed challenge instead of the password. The cryptography is the library's (py_webauthn).

A passkey signs in alone, without a code: the device has checked its owner (PIN, fingerprint, face), which is
required here. It is an extra of accounts with a password, so taking one away never locks anybody out, and it never
gets around single sign-on. Nothing here tells whether an account or a passkey exists.
"""
from __future__ import annotations

import logging
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass

import webauthn
from fastapi import HTTPException, Request
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url, options_to_json_dict, parse_client_data_json
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from backend import auth, config, db
from backend.schemas import PasskeyAnswer, PasskeyNew

log = logging.getLogger("typst.accounts")

APP = "Typst Editor"
PROMPT = 300  # seconds the browser shows its prompt
TTL = 2 * PROMPT  # a challenge outlives its prompt, which may be opened a second time
MAX_OPEN = 10_000  # challenges waiting for an answer, all clients together
MAX_PER_USER = 20
_HOST = re.compile(r"([a-z0-9-]+(?:\.[a-z0-9-]+)*)(?::\d{1,5})?")


@dataclass(frozen=True)
class _Open:
    until: float
    owner: str  # '' = signing in, else the session that may add a passkey
    handle: str = ""


_open: dict[bytes, _Open] = {}  # in memory like the rate limits: the app is one process, a restart only voids open prompts
_lock = threading.Lock()


def _ask(owner: str = "", handle: str = "") -> bytes:
    challenge, now = secrets.token_bytes(32), time.monotonic()
    with _lock:
        while len(_open) >= MAX_OPEN:  # the oldest goes: refusing would let anybody switch passkeys off for all by asking often
            del _open[next(iter(_open))]
        _open[challenge] = _Open(now + TTL, owner, handle)
    return challenge


def _take(client_data: str, owner: str = "") -> tuple[bytes, _Open]:
    """The challenge this answer signed. It is gone afterwards, whatever comes of the answer."""
    challenge = parse_client_data_json(base64url_to_bytes(client_data)).challenge
    with _lock:
        found = _open.pop(challenge, None)
    if not found or found.until <= time.monotonic() or found.owner != owner:
        raise ValueError("challenge unknown, used, expired or made for something else")
    return challenge, found


def _address(req: Request) -> tuple[str, list[str]]:
    """RP ID and the origins the browser may report at this address.

    Browsers offer passkeys over HTTPS and on localhost only, so the scheme needs no word from a proxy; the host has to
    arrive unchanged, as for every other write (see the CSRF check in main). Parent domains never count as RP ID:
    another app on a sibling domain must not be able to ask for these passkeys.
    """
    host = (req.headers.get("host") or "").strip().lower()
    m = _HOST.fullmatch(host)
    if not m or m[1].rsplit(".", 1)[-1].isdigit():
        raise HTTPException(400, {"code": "passkey_address", "message": "Passkeys need a domain name with HTTPS, or localhost"})
    local = m[1] == "localhost" or m[1].endswith(".localhost")
    return m[1], [f"https://{host}"] + ([f"http://{host}"] if local else [])


def _failed(why: object) -> HTTPException:
    log.warning("passkey rejected: %r", str(why)[:200])  # the reason is for the log only; it may quote what the client sent
    return HTTPException(401, {"code": "passkey_failed", "message": "This passkey was not accepted"})


def _password_account(con: sqlite3.Connection, user: str) -> sqlite3.Row | None:
    """Accounts that sign in through a provider only have no passkeys: those would work after the provider said no."""
    row = con.execute("SELECT hash, blocked_at FROM users WHERE name=?", (user,)).fetchone()
    return row if row and auth.has_password(row["hash"]) and not config.load().DISABLE_PASSWORD_LOGIN else None


def listing(user: str) -> list[dict]:
    with closing(db.connect()) as con:
        return [dict(r) for r in con.execute("SELECT id, name, origin, created_at, last_used FROM passkeys WHERE username=? ORDER BY created_at, id", (user,))]


def begin_new(req: Request, user: str, session_hash: str) -> dict:
    """What the browser needs to make a passkey. The caller has checked password and code; only this session may finish."""
    rp_id, origins = _address(req)
    with closing(db.connect()) as con:
        rows = con.execute("SELECT credential_id, user_handle, origin FROM passkeys WHERE username=?", (user,)).fetchall()
    if len(rows) >= MAX_PER_USER:
        raise HTTPException(409, {"code": "passkey_many", "message": f"At most {MAX_PER_USER} passkeys"})
    here = [r for r in rows if r["origin"] in origins]
    # Not the name, which can change. One per address: with the same one a device drops its passkey of another port
    handle = here[0]["user_handle"] if here else bytes_to_base64url(secrets.token_bytes(32))
    return options_to_json_dict(webauthn.generate_registration_options(
        rp_id=rp_id, rp_name=APP, user_id=base64url_to_bytes(handle), user_name=user, user_display_name=user,
        challenge=_ask(session_hash, handle), timeout=PROMPT * 1000,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(r["credential_id"])) for r in here]))


def finish_new(req: Request, user: str, session_hash: str, b: PasskeyNew) -> None:
    rp_id, origins = _address(req)
    try:
        challenge, asked = _take(b.client_data, session_hash)
        made = webauthn.verify_registration_response(
            credential={"id": b.id, "rawId": b.id, "type": "public-key", "response": {"clientDataJSON": b.client_data, "attestationObject": b.attestation}},
            expected_challenge=challenge, expected_rp_id=rp_id, expected_origin=origins, require_user_verification=True)
        origin = parse_client_data_json(base64url_to_bytes(b.client_data)).origin
    except Exception as e:  # whatever a made-up answer breaks in the parsers is a refusal too
        raise _failed(f"{type(e).__name__}: {e}") from None
    name = b.name.strip() or auth.detect_os(req.headers) or "Passkey"
    try:
        with db.tx() as con:
            if not _password_account(con, user):
                raise HTTPException(403, "Passkeys need an account with a password")
            if con.execute("SELECT COUNT(*) FROM passkeys WHERE username=?", (user,)).fetchone()[0] >= MAX_PER_USER:
                raise HTTPException(409, {"code": "passkey_many", "message": f"At most {MAX_PER_USER} passkeys"})
            con.execute("INSERT INTO passkeys (id, username, credential_id, public_key, sign_count, user_handle, origin, name, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (db.new_id("pk_"), user, bytes_to_base64url(made.credential_id), made.credential_public_key, made.sign_count, asked.handle, origin, name, db.now_iso()))
    except sqlite3.IntegrityError as e:
        raise _failed(e) from None


def rename(user: str, pid: str, name: str) -> None:
    with db.tx() as con:
        if not con.execute("UPDATE passkeys SET name=? WHERE id=? AND username=?", (name, pid, user)).rowcount:
            raise HTTPException(404, "Passkey not found")


def remove(user: str, pid: str) -> None:
    with db.tx() as con:
        if not con.execute("DELETE FROM passkeys WHERE id=? AND username=?", (pid, user)).rowcount:
            raise HTTPException(404, "Passkey not found")


def begin_login(req: Request) -> dict:
    """The same for everybody: the browser finds the passkeys of this address itself, nobody is asked for a name."""
    rp_id, _origins = _address(req)
    return options_to_json_dict(webauthn.generate_authentication_options(
        rp_id=rp_id, challenge=_ask(), timeout=PROMPT * 1000, user_verification=UserVerificationRequirement.REQUIRED))


def login(req: Request, b: PasskeyAnswer) -> tuple[str, str]:
    """The only way from a passkey to a session: (user, session token)."""
    rp_id, origins = _address(req)
    try:
        challenge, _asked = _take(b.client_data)
        with closing(db.connect()) as con:
            row = con.execute("SELECT * FROM passkeys WHERE credential_id=?", (b.id,)).fetchone()
        # The address is the one it was made at, not just the one of this request: a Host header can be made up.
        if not row or row["origin"] not in origins:
            raise ValueError("unknown passkey, or one of another address")
        if b.user_handle and b.user_handle != row["user_handle"]:
            raise ValueError("passkey of another account")
        seen = webauthn.verify_authentication_response(
            credential={"id": b.id, "rawId": b.id, "type": "public-key",
                        "response": {"clientDataJSON": b.client_data, "authenticatorData": b.authenticator_data, "signature": b.signature}},
            expected_challenge=challenge, expected_rp_id=rp_id, expected_origin=row["origin"], credential_public_key=row["public_key"],
            credential_current_sign_count=row["sign_count"], require_user_verification=True)
    except Exception as e:
        raise _failed(f"{type(e).__name__}: {e}") from None
    user = row["username"]
    with closing(db.connect()) as con:
        account = _password_account(con, user)
    if not account:
        raise _failed("account without password sign-in")
    if account["blocked_at"]:
        raise auth.Blocked
    if b.username and b.username != user:  # signing in again on top of somebody's open work
        raise HTTPException(409, {"code": "passkey_other", "message": "This passkey belongs to another account"})
    try:
        return user, auth.mint(user, auth.detect_os(req.headers), passkey=(row["id"], row["sign_count"], seen.new_sign_count))
    except auth.PasskeyGone:
        raise _failed("removed or used meanwhile") from None
