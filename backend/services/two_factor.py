"""Second step after the password: codes of an authenticator app (TOTP, RFC 6238) and one-time backup codes.

The secret is stored encrypted, backup codes only as hashes. Every code works once. Single sign-on leaves
the second step to the provider, API keys have none. Nothing here logs a code or a secret.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import re
import secrets
import sqlite3
import time
from urllib.parse import quote, urlencode

from fastapi import HTTPException

from backend import auth, db, ratelimit
from backend.services import project_git

log = logging.getLogger("typst.accounts")

ISSUER = "Typst Editor"
STEP = 30  # seconds one code is shown
DRIFT = 1  # a clock may be off by this many steps
BACKUP_CODES = 10
_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # none that look alike; 16 of them are 79 bits, so a plain hash is enough
WRONG_CODES, WRONG_WINDOW = 10, 3600  # per account: six digits must not be guessable by somebody who has the password


def _code(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
    at = digest[-1] & 15
    return f"{(int.from_bytes(digest[at:at + 4], 'big') & 0x7FFFFFFF) % 1_000_000:06d}"


def _matching_step(sealed: str, code: str, after: int) -> int:
    """The time step this code belongs to, 0 if it is wrong or not newer than the last one used."""
    secret = project_git.unseal(sealed)
    if not secret:  # .secret_key is gone: no code may match an empty secret
        log.warning("two-factor secret unreadable, only backup codes work")
        return 0
    now, hit = int(time.time()) // STEP, 0
    try:
        for step in range(now - DRIFT, now + DRIFT + 1):
            if hmac.compare_digest(_code(secret, step), code) and step > after:
                hit = step
    except (binascii.Error, ValueError):
        return 0
    return hit


def _plain(code: str) -> str:
    return re.sub(r"[\s-]", "", code).lower()


def _wrong() -> HTTPException:
    log.warning("two-factor code rejected")
    return HTTPException(401, {"code": "two_factor_wrong", "message": "Wrong or already used code"})


def require(user: str, code: str) -> None:
    """Use up a code of the app or a backup code. The caller has checked the password."""
    plain = _plain(code)
    if not re.fullmatch(r"[0-9]{6}", plain):
        with db.tx() as con:
            if not con.execute("DELETE FROM backup_codes WHERE username=? AND code_hash=?", (user, auth.sha(plain))).rowcount:
                raise _wrong()
        return
    # Counted before looking, so that parallel guesses cannot slip through. Backup codes cannot be guessed
    # and keep working: somebody who knows the password cannot lock the owner out.
    if not ratelimit.allow(f"two-factor:{user}", WRONG_CODES, WRONG_WINDOW):
        log.warning("rate-limit two-factor codes")
        raise HTTPException(429, {"code": "two_factor_wait", "message": "Too many wrong codes. Wait an hour or use a backup code."})
    with db.tx() as con:
        row = con.execute("SELECT secret, last_step FROM two_factor WHERE username=? AND enabled_at<>''", (user,)).fetchone()
        step = _matching_step(row["secret"], plain, row["last_step"]) if row else 0
        if not step:
            raise _wrong()
        con.execute("UPDATE two_factor SET last_step=? WHERE username=?", (step, user))
    ratelimit.forget(f"two-factor:{user}")


def begin(user: str) -> dict:
    """A new secret for the app. It counts only after enable() has seen a code made with it."""
    secret = base64.b32encode(secrets.token_bytes(20)).decode()
    with db.tx() as con:
        if auth.two_factor_on(con, user):
            raise HTTPException(409, "Two-factor sign-in is already on")
        con.execute("INSERT OR REPLACE INTO two_factor (username, secret) VALUES (?,?)", (user, project_git.seal(secret)))
    label = quote(f"{ISSUER}:{user}", safe=":")
    return {"secret": secret, "uri": f"otpauth://totp/{label}?{urlencode({'secret': secret, 'issuer': ISSUER}, quote_via=quote)}"}


def new_backup_codes(con: sqlite3.Connection, user: str) -> list[str]:
    con.execute("DELETE FROM backup_codes WHERE username=?", (user,))
    codes = ["-".join("".join(secrets.choice(_LETTERS) for _ in range(4)) for _ in range(4)) for _ in range(BACKUP_CODES)]
    con.executemany("INSERT INTO backup_codes (username, code_hash) VALUES (?,?)", [(user, auth.sha(_plain(c))) for c in codes])
    return codes


def enable(user: str, code: str, session_hash: str) -> tuple[list[str], list[str]]:
    """Turn it on. Returns the backup codes and the sessions that ended with it.

    Whoever only knew the password must be out: all other sessions and the permanent login links go.
    """
    with db.tx() as con:
        row = con.execute("SELECT secret, enabled_at FROM two_factor WHERE username=?", (user,)).fetchone()
        if not row or row["enabled_at"]:
            raise HTTPException(409, "Start the setup again")
        step = _matching_step(row["secret"], _plain(code), 0)
        if not step:
            raise _wrong()
        con.execute("UPDATE two_factor SET enabled_at=?, last_step=? WHERE username=?", (db.now_iso(), step, user))
        codes = new_backup_codes(con, user)
        ended = [r[0] for r in con.execute("DELETE FROM sessions WHERE username=? AND token_hash<>? RETURNING token_hash", (user, session_hash)).fetchall()]
        con.execute("DELETE FROM login_tokens WHERE username=?", (user,))
    return codes, ended
