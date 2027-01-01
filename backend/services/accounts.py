"""Accounts as an administrator sees them: roles, blocking, invitations, reset links, deletion and the log.

Nothing here reads the text or the titles of documents. Every change checks the
rules inside the transaction that writes it, and writes its log entry there too.
"""
from __future__ import annotations

import logging
import os
import secrets
import shutil
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import HTTPException

from backend import auth, config, db, ratelimit
from backend.services import quota
from backend.services.locks import _drop_user_locks

log = logging.getLogger("typst.accounts")

RESET_HOURS = 24
SEEN_EVERY = 15 * 60
LOG_ROWS = 200
_seen: dict[tuple[str, str], float] = {}  # (database, user) -> monotonic time of the last write


def _in(**delta: float) -> str:
    return (datetime.now(UTC) + timedelta(**delta)).isoformat()


def note(con: sqlite3.Connection, actor: str, action: str, target: str = "", detail: str = "") -> None:
    con.execute("INSERT INTO admin_log (at, actor, action, target, detail) VALUES (?,?,?,?,?)", (db.now_iso(), actor, action, target, detail))


def seen(user: str) -> None:
    """Remember that somebody uses the app. Never makes a request wait or fail."""
    key, now = (str(db.get_db_path()), user), time.monotonic()
    if now - _seen.get(key, float("-inf")) < SEEN_EVERY:
        return
    _seen[key] = now
    con = db.connect()
    try:
        con.execute("PRAGMA busy_timeout=0")
        con.execute("UPDATE users SET last_seen=? WHERE name=?", (db.now_iso(), user))
        con.commit()
    except sqlite3.Error as e:
        _seen.pop(key, None)
        log.info("last_seen skipped: %s", e)
    finally:
        con.close()


def is_admin(user: str) -> bool:
    con = db.connect()
    try:
        return con.execute("SELECT 1 FROM users WHERE name=? AND is_admin=1 AND blocked_at=''", (user,)).fetchone() is not None
    finally:
        con.close()


def is_blocked(user: str) -> bool:
    con = db.connect()
    try:
        return con.execute("SELECT 1 FROM users WHERE name=? AND blocked_at<>''", (user,)).fetchone() is not None
    finally:
        con.close()


def _row(con: sqlite3.Connection, name: str) -> sqlite3.Row:
    row = con.execute("SELECT * FROM users WHERE name=?", (name,)).fetchone()
    if not row:
        raise HTTPException(404, "User not found")
    return row


def _keep_an_admin(con: sqlite3.Connection, name: str) -> None:
    if not con.execute("SELECT 1 FROM users WHERE is_admin=1 AND blocked_at='' AND name<>?", (name,)).fetchone():
        raise HTTPException(409, "The last administrator has to stay. Make somebody else an administrator first.")


def listing() -> list[dict]:
    con = db.connect()
    try:
        out = []
        for r in con.execute("SELECT * FROM users ORDER BY name COLLATE NOCASE").fetchall():
            name = r["name"]
            projects, shared = con.execute(
                "SELECT COUNT(*), COALESCE(SUM(EXISTS(SELECT 1 FROM project_members m WHERE m.project_id=p.id) "
                "OR EXISTS(SELECT 1 FROM docs d JOIN shares s ON s.doc_id=d.id WHERE d.project_id=p.id)),0) "
                "FROM projects p WHERE p.owner=?", (name,)).fetchone()
            out.append({
                "name": name, "admin": bool(r["is_admin"]), "blocked": r["blocked_at"], "created": r["created_at"], "seen": r["last_seen"],
                "password": auth.has_password(r["hash"]), "sso": bool(r["oidc_sub"]), "two_factor": auth.two_factor_on(con, name), "avatar": bool(r["avatar"]),
                "passkeys": con.execute("SELECT COUNT(*) FROM passkeys WHERE username=?", (name,)).fetchone()[0],
                "storage": quota.user_bytes(name, con), "limit": quota.user_cap(name, con), "own_limit": r["storage_limit"], "projects": projects, "shared": shared,
                "sessions": con.execute("SELECT COUNT(*) FROM sessions WHERE username=? AND expires>?", (name, db.now_iso())).fetchone()[0],
                "keys": con.execute("SELECT COUNT(*) FROM api_keys WHERE username=? AND revoked=0 AND (expires_at='' OR expires_at>?)",
                                    (name, db.now_iso())).fetchone()[0],
            })
        return out
    finally:
        con.close()


def _still_admin(con: sqlite3.Connection, actor: str) -> None:
    """The role may have ended since the request was let in. '' = the server itself (scripts/admin.py)."""
    if actor and not con.execute("SELECT 1 FROM users WHERE name=? AND is_admin=1 AND blocked_at=''", (actor,)).fetchone():
        raise HTTPException(403, "Administrators only")


def _void_links(con: sqlite3.Connection, name: str) -> None:
    """Whoever stops being an administrator may still know the links they made."""
    con.execute("DELETE FROM signup_invites WHERE created_by=? AND used_at=''", (name,))
    con.execute("DELETE FROM password_resets WHERE created_by=?", (name,))


def set_admin(actor: str, name: str, on: bool) -> None:
    with db.tx() as con:
        _still_admin(con, actor)
        row = _row(con, name)
        if bool(row["is_admin"]) == on:
            return
        if on and row["blocked_at"]:
            raise HTTPException(409, "Unblock the account first")
        if not on:
            _keep_an_admin(con, name)
            _void_links(con, name)
        con.execute("UPDATE users SET is_admin=? WHERE name=?", (int(on), name))
        note(con, actor, "admin_on" if on else "admin_off", name)


def set_blocked(actor: str, name: str, on: bool) -> None:
    """Blocked: no session, login link or API key works. API keys and login links work again after unblocking."""
    with db.tx() as con:
        _still_admin(con, actor)
        row = _row(con, name)
        if bool(row["blocked_at"]) == on:
            return
        if on:
            if row["is_admin"]:
                _keep_an_admin(con, name)
            _void_links(con, name)
            con.execute("DELETE FROM password_resets WHERE username=?", (name,))
        con.execute("DELETE FROM sessions WHERE username=?", (name,))  # on unblocking: one that a sign-in under way still created
        con.execute("UPDATE users SET blocked_at=? WHERE name=?", (db.now_iso() if on else "", name))
        note(con, actor, "block" if on else "unblock", name)


def set_limit(actor: str, name: str, limit: int | None) -> None:
    with db.tx() as con:
        _still_admin(con, actor)
        _row(con, name)
        con.execute("UPDATE users SET storage_limit=? WHERE name=?", (limit, name))
        note(con, actor, "storage_limit", name, str(limit or ""))
    quota.invalidate_quota_cache(name)


def sign_out(actor: str, name: str, keys: bool = False) -> None:
    with db.tx() as con:
        _still_admin(con, actor)
        _row(con, name)
        con.execute("DELETE FROM sessions WHERE username=?", (name,))
        con.execute("DELETE FROM login_tokens WHERE username=?", (name,))  # permanent login links are sessions in waiting
        con.execute("DELETE FROM password_resets WHERE username=?", (name,))
        if keys:
            con.execute("UPDATE api_keys SET revoked=1 WHERE username=?", (name,))
        note(con, actor, "sign_out", name, "keys" if keys else "")


def create(actor: str, name: str, password_hash: str) -> None:
    """An account made by an administrator, who passes the password on."""
    with db.tx() as con:
        _still_admin(con, actor)
        if con.execute("SELECT 1 FROM users WHERE name=? COLLATE NOCASE", (name,)).fetchone():
            raise HTTPException(409, "This name is taken")
        auth.provision_user(con, name, password_hash)
        note(con, actor, "create", name)


def reset_link(actor: str, name: str) -> dict:
    token, until = secrets.token_urlsafe(32), _in(hours=RESET_HOURS)
    with db.tx() as con:
        _still_admin(con, actor)
        if _row(con, name)["blocked_at"]:
            raise HTTPException(409, "Unblock the account first")
        con.execute("INSERT OR REPLACE INTO password_resets (username, token_hash, created_by, expires_at) VALUES (?,?,?,?)", (name, auth.sha(token), actor, until))
        note(con, actor, "reset_link", name)
    return {"token": token, "expires": until}


def use_reset(token: str, password_hash: str) -> str:
    with db.tx() as con:
        row = con.execute("SELECT r.username FROM password_resets r JOIN users u ON u.name=r.username "
                          "WHERE r.token_hash=? AND r.expires_at>? AND u.blocked_at=''", (auth.sha(token), db.now_iso())).fetchone()
        if not row:
            raise HTTPException(404, "This link is invalid, used or expired")
        name = row["username"]
        con.execute("UPDATE users SET hash=? WHERE name=?", (password_hash, name))
        for table in ("password_resets", "sessions", "login_tokens", "passkeys"):  # passkeys too: somebody else may have added one
            con.execute(f"DELETE FROM {table} WHERE username=?", (name,))
        note(con, name, "reset_used", name)
    return name


def drop_two_factor(con: sqlite3.Connection, name: str) -> None:
    con.execute("DELETE FROM two_factor WHERE username=?", (name,))
    con.execute("DELETE FROM backup_codes WHERE username=?", (name,))


def reset_two_factor(actor: str, name: str) -> bool:
    """For somebody who lost the app and the backup codes: the password alone signs in again. False = it was off."""
    with db.tx() as con:
        _still_admin(con, actor)
        _row(con, name)
        if not auth.two_factor_on(con, name):
            return False
        drop_two_factor(con, name)
        note(con, actor, "two_factor_off", name)
    ratelimit.forget(f"two-factor:{name}")  # wrong codes of before must not lock a new setup
    return True


def reset_passkeys(actor: str, name: str) -> None:
    """For somebody who lost a device: none of their passkeys signs in any more, the password still does."""
    with db.tx() as con:
        _still_admin(con, actor)
        _row(con, name)
        if n := con.execute("DELETE FROM passkeys WHERE username=?", (name,)).rowcount:
            note(con, actor, "passkeys_off", name, str(n))


def invites() -> list[dict]:
    con = db.connect()
    try:
        return [dict(r) for r in con.execute("SELECT id, note, created_by, created_at, expires_at, used_by, used_at, max_uses, uses FROM signup_invites "
                                             "ORDER BY used_at='' AND expires_at>? DESC, created_at DESC LIMIT ?", (db.now_iso(), LOG_ROWS))]
    finally:
        con.close()


def invite(actor: str, text: str, days: int, people: int = 1) -> dict:
    token, iid, until = secrets.token_urlsafe(24), db.new_id("si_"), _in(days=days)
    with db.tx() as con:
        _still_admin(con, actor)
        con.execute("INSERT INTO signup_invites (id, token_hash, note, created_by, created_at, expires_at, max_uses) VALUES (?,?,?,?,?,?,?)",
                    (iid, auth.sha(token), text, actor, db.now_iso(), until, people))
        note(con, actor, "invite", text)
    return {"id": iid, "token": token, "expires": until}


def drop_invite(actor: str, iid: str) -> None:
    with db.tx() as con:
        _still_admin(con, actor)
        row = con.execute("SELECT note, used_at FROM signup_invites WHERE id=?", (iid,)).fetchone()
        if not row:
            raise HTTPException(404, "Invitation not found")
        con.execute("DELETE FROM signup_invites WHERE id=?", (iid,))
        if not row["used_at"]:
            note(con, actor, "invite_off", row["note"])


def take_invite(con: sqlite3.Connection, code: str, name: str) -> bool:
    """Take a place of an invitation inside the caller's transaction."""
    row = code and con.execute("UPDATE signup_invites SET uses=uses+1, used_by=CASE WHEN max_uses=1 THEN ? ELSE '' END, "
                               "used_at=CASE WHEN uses+1>=max_uses THEN ? ELSE '' END WHERE token_hash=? AND used_at='' AND expires_at>? "
                               "RETURNING note", (name, db.now_iso(), auth.sha(code), db.now_iso())).fetchone()
    if not row:
        return False
    note(con, name, "joined", row["note"])
    return True


def invite_places(code: str) -> int:
    """For how many people a valid invitation was made, 0 for any other code."""
    con = db.connect()
    try:
        row = code and con.execute("SELECT max_uses FROM signup_invites WHERE token_hash=? AND used_at='' AND expires_at>?",
                                   (auth.sha(code), db.now_iso())).fetchone()
        return row["max_uses"] if row else 0
    finally:
        con.close()


def _setup_file() -> Path:
    return db.get_db_path().parent / ".invite_token"


def setup_code(create: bool = False) -> str:
    """The code that makes the first account, and with it the administrator, of a server: the configured one, else a generated one.

    It stays the same until that account exists, however often the server restarts.
    """
    con = db.connect()
    try:
        if con.execute("SELECT 1 FROM users").fetchone():
            if create:
                setup_done()  # one left behind must not work again, should all accounts be deleted some day
            return ""
    finally:
        con.close()
    cfg = config.load()
    if cfg.REGISTRATION != "invite-only" or cfg.DISABLE_PASSWORD_LOGIN:
        return ""
    if cfg.REGISTRATION_INVITE_TOKEN:
        return cfg.REGISTRATION_INVITE_TOKEN
    path = _setup_file()
    try:
        code = path.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):  # missing, unreadable or damaged: written anew
        code = ""
    if create and len(code) < 16:
        code = secrets.token_urlsafe(24)
        path.unlink(missing_ok=True)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            f.write(code)
    return code if len(code) >= 16 else ""


def setup_done() -> None:
    try:
        _setup_file().unlink(missing_ok=True)
    except OSError as e:
        log.warning("could not delete the used setup code: %s", e)


def entries() -> list[dict]:
    con = db.connect()
    try:
        return [dict(r) for r in con.execute("SELECT at, actor, action, target, detail FROM admin_log ORDER BY id DESC LIMIT ?", (LOG_ROWS,))]
    finally:
        con.close()


def _hand_over(con: sqlite3.Connection, user: str) -> list[tuple[str, str]]:
    """Give every shared project to an editor of it who has room for it. Returns (project, new owner).

    Only editors of the whole project qualify, so nobody gains sight of anything. Sharing a single document
    is not enough: old versions and proposals of the project may hold more than that document.
    """
    out = []
    for pid, title in con.execute("SELECT id, title FROM projects WHERE owner=? AND archived=0 ORDER BY created_at", (user,)).fetchall():
        for (new,) in con.execute("SELECT m.username FROM project_members m JOIN users u ON u.name=m.username "
                                  "WHERE m.project_id=? AND m.role='editor' AND u.blocked_at=''", (pid,)).fetchall():
            con.execute("SAVEPOINT hand_over")
            name, n = title, 2
            while con.execute("SELECT 1 FROM projects WHERE owner=? AND title=? COLLATE NOCASE", (new, name)).fetchone():
                name, n = f"{title} ({n})", n + 1
            con.execute("UPDATE projects SET owner=?, title=? WHERE id=?", (new, name, pid))
            con.execute("UPDATE docs SET owner=? WHERE project_id=?", (new, pid))
            con.execute("UPDATE trash_entries SET owner=? WHERE project_id=? AND owner=?", (new, pid, user))
            con.execute("DELETE FROM project_members WHERE project_id=? AND username=?", (pid, new))
            con.execute("DELETE FROM shares WHERE username=? AND doc_id IN (SELECT id FROM docs WHERE project_id=?)", (new, pid))
            # What the old owner handed out or stored: links they may still have, and their Git token.
            con.execute("DELETE FROM project_invites WHERE project_id=?", (pid,))
            con.execute("DELETE FROM invites WHERE doc_id IN (SELECT id FROM docs WHERE project_id=?)", (pid,))
            con.execute("DELETE FROM read_tokens WHERE doc_id IN (SELECT id FROM docs WHERE project_id=?)", (pid,))
            con.execute("UPDATE project_versioning SET token='', push=0 WHERE project_id=?", (pid,))
            fits = quota.user_bytes(new, con) <= quota.user_cap(new, con)
            if not fits:
                con.execute("ROLLBACK TO hand_over")
            con.execute("RELEASE hand_over")
            if fits:
                out.append((pid, new))
                break
    return out


def deletion_preview(user: str) -> dict:
    """What delete() would do: how many projects go to whom, how many are lost and for how many other people."""
    con = db.connect()
    try:
        con.execute("BEGIN IMMEDIATE")  # tried for real, then rolled back: the preview cannot differ from the deletion
        _row(con, user)
        to: dict[str, int] = {}
        for _pid, new in _hand_over(con, user):
            to[new] = to.get(new, 0) + 1
        lost = con.execute("SELECT COUNT(*) FROM projects WHERE owner=?", (user,)).fetchone()[0]
        others = con.execute(
            "SELECT COUNT(*) FROM (SELECT m.username FROM project_members m JOIN projects p ON p.id=m.project_id WHERE p.owner=? "
            "UNION SELECT s.username FROM shares s JOIN docs d ON d.id=s.doc_id WHERE d.owner=?)", (user, user)).fetchone()[0]
        return {"to": to, "lost": lost, "others": others}
    finally:
        con.rollback()
        con.close()


async def _give_away(user: str, actor: str) -> None:
    from backend import sync
    from backend.services import notifications, projects

    with db.tx() as con:
        _still_admin(con, actor)
        moved = _hand_over(con, user)
        for new in dict.fromkeys(new for _pid, new in moved):
            note(con, actor, "handover", new, user)
    for pid, new in moved:
        sync.drop_role_cache(new)
        quota.invalidate_quota_cache(new)
        notifications.notify_share(new, user, project_id=pid, role="owner")
        projects.notify(pid)
    quota.invalidate_quota_cache(user)


async def delete(user: str, actor: str = "") -> None:
    """Delete an account with its projects and files. actor = the administrator, '' = the user.

    An administrator cannot ask the people who share a project first, so those projects get a new owner.
    """
    from backend import deps, sync  # both import this package
    from backend.services import zotero as zotero_svc

    con = db.connect()
    try:
        row = _row(con, user)
        if row["is_admin"] and con.execute("SELECT 1 FROM users WHERE name<>?", (user,)).fetchone():
            _keep_an_admin(con, user)
    finally:
        con.close()
    if actor:
        await _give_away(user, actor)
    con = db.connect()
    try:
        owned = [r["id"] for r in con.execute("SELECT id FROM docs WHERE owner=?", (user,)).fetchall()]
        trees = [r["id"] for r in con.execute("SELECT id FROM projects WHERE owner=?", (user,)).fetchall()]
    finally:
        con.close()
    # Files first: trash-rename aside so a crash between FS and DB never loses
    # data (DB still points at the doc, files restorable from .trash-<id>).
    trashed_dirs: list[tuple[Path, Path]] = []
    for did in owned + trees:
        src = deps.get_files_dir() / did
        if src.is_dir():
            dst = deps.get_files_dir() / f".trash-{did}"
            try:
                if dst.exists():
                    shutil.rmtree(dst, ignore_errors=True)
                src.rename(dst)
                trashed_dirs.append((src, dst))
            except OSError as e:
                log.warning("delete account %s: trash-rename failed: %s", did, e)
    try:
        with zotero_svc._cred_lock(user):
            with db.tx() as con:
                _still_admin(con, actor)
                if con.execute("SELECT 1 FROM users WHERE name=? AND is_admin=1", (user,)).fetchone() and \
                        con.execute("SELECT 1 FROM users WHERE name<>?", (user,)).fetchone():
                    _keep_an_admin(con, user)  # again: another administrator may have left since
                con.execute("DELETE FROM comments WHERE username=? AND parent_id IS NOT NULL", (user,))
                con.execute("UPDATE comments SET username='[deleted]', author='' WHERE username=?", (user,))
                con.execute("UPDATE sources SET added_by='[deleted]' WHERE added_by=?", (user,))
                con.execute("UPDATE source_marks SET username='[deleted]' WHERE username=?", (user,))
                con.execute("DELETE FROM source_reading WHERE username=?", (user,))
                _void_links(con, user)
                con.execute("DELETE FROM users WHERE name=?", (user,))
                if actor:
                    note(con, actor, "delete", user)
            zotero_svc.abort_writes(user=user)
    except (sqlite3.OperationalError, HTTPException) as e:
        # DB delete failed: move files back, account still intact.
        for src, dst in trashed_dirs:
            try:
                dst.rename(src)
            except OSError as re:
                log.warning("delete account %s: restore-rename failed: %s", dst.name, re)
        if isinstance(e, HTTPException):
            raise
        raise deps.busy_503("delete account", e) from e
    for did in owned:
        await sync.drop(did)
    for _src, dst in trashed_dirs:
        try:
            shutil.rmtree(dst, ignore_errors=True)
        except OSError:
            log.warning("delete account %s: rmtree failed", dst.name)
    await sync.kick_all(user)
    _drop_user_locks(user)
