"""API key creation, verification and role capping."""
from __future__ import annotations

import logging
import re
import secrets
import sqlite3
from datetime import UTC, datetime

from backend import auth, db

log = logging.getLogger("typst.main")


# --- API keys (MCP/agent access, M1) ---
KEY_RE = re.compile(r"^tpe_[0-9a-f]{8}_[0-9a-f]{32}$")

KEY_ROLES = ("reader", "reviewer", "editor", "manager")

_ROLE_RANK = {"reader": 0, "reviewer": 1, "editor": 2, "manager": 3, "owner": 4}


def cap_min(cap: str, role: str) -> str:
    # Effective rights = minimum of key sort and doc_role(); session cap
    # "owner" never restricts. Admin stays human UI: keys max out at editor.
    if cap == "manager":
        cap = "editor"  # project administration is separate from filesystem ownership
    if cap == "owner" or not role or role == "guest":
        return role
    return role if _ROLE_RANK.get(role, 0) < _ROLE_RANK.get(cap, 0) else cap


def mint_api_key() -> tuple[str, str, str]:
    prefix = secrets.token_hex(4)
    secret = secrets.token_hex(16)
    return db.new_id("k_"), f"tpe_{prefix}_{secret}", prefix


def _usable(r: sqlite3.Row | None) -> bool:
    """Neither revoked nor expired, with a known role."""
    if not r or r["revoked"] or r["role"] not in KEY_ROLES:
        return False
    if r["expires_at"]:
        try:
            exp = datetime.fromisoformat(r["expires_at"])
        except (ValueError, TypeError):
            return False  # corrupt expiry: fail closed
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=UTC)
        if exp <= datetime.now(UTC):
            return False
    return True


def still_valid(key_id: str, user: str) -> bool:
    """Whether a key that was verified earlier would still be accepted for this user."""
    con = db.connect()
    try:
        return _usable(con.execute("SELECT role, expires_at, revoked FROM api_keys k JOIN users u ON u.name=k.username "
                                   "WHERE k.id=? AND k.username=? AND u.blocked_at=''", (key_id, user)).fetchone())
    finally:
        con.close()


def verify_api_key(key: str) -> dict | None:
    if not key or not KEY_RE.fullmatch(key):
        return None
    con = db.connect()
    try:
        r = con.execute("SELECT id, username, COALESCE(a.display_name,k.name) AS name, role, mode, expires_at, revoked, scope_project, scope_folder, k.created_at "
                        "FROM api_keys k LEFT JOIN agent_profiles a ON k.id=a.key_id JOIN users u ON u.name=k.username WHERE key_hash=? AND u.blocked_at=''",
                        (auth.sha(key),)).fetchone()
        if not _usable(r):
            return None
        try:
            con.execute("UPDATE api_keys SET last_used=? WHERE id=?", (db.now_iso(), r["id"]))
            con.commit()
        except Exception as e:
            log.warning("api key last_used failed: %s", e)
        return {"id": r["id"], "user": r["username"], "role": r["role"], "mode": r["mode"], "key_name": r["name"] or "",
                "expires_at": r["expires_at"] or "", "scope_project": r["scope_project"], "scope_folder": r["scope_folder"], "created_at": r["created_at"]}
    finally:
        con.close()
