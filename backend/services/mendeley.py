"""Mendeley accounts (OAuth), libraries and folders, and .bib files filled from them. Only from Mendeley to the file."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
import time
from functools import partial
from typing import Any

from fastapi import HTTPException, Request

from backend import config, db
from backend.constants import MAX_BIB_TXT
from backend.services import (
    cite_entry,
    cite_project,
    mendeley_client,
    oidc,
    project_files,
    project_git,
    projects,
    zotero,
)

log = logging.getLogger("typst.mendeley")

STATE_COOKIE = "typst_mendeley_state"
STATE_TTL = 600
_LINK = ("linked_by", "library_type", "library_id", "collection_key", "last_synced_at")  # a link made anew differs in one of them
_pending: dict[str, tuple[str, str, float]] = {}  # state -> user, redirect URI, end. One process, like the sessions of OIDC
_busy: set[tuple[str, str]] = set()
_renewing: dict[str, asyncio.Lock] = {}


def require_enabled() -> None:
    if not config.mendeley_enabled():
        raise HTTPException(404, "Mendeley is not set up on this server")


def startup_check(cfg: config.Config) -> None:
    if bool(cfg.MENDELEY_CLIENT_ID) != bool(cfg.MENDELEY_CLIENT_SECRET):
        log.warning("Mendeley partially configured (need both MENDELEY_CLIENT_ID and MENDELEY_CLIENT_SECRET); Mendeley disabled")
    elif config.mendeley_enabled(cfg) and not cfg.MENDELEY_REDIRECT_URI:
        log.warning("MENDELEY_REDIRECT_URI is not set: callback URL will be derived from the request Host header; it has to match the app registered at Mendeley")


# --- The account ---

def start(req: Request, user: str) -> tuple[str, str]:
    """Address of Mendeley's consent page, and the state that has to come back with the answer."""
    require_enabled()
    redirect_uri = config.load().MENDELEY_REDIRECT_URI
    if not redirect_uri:
        try:
            redirect_uri = oidc.origin(req) + "/api/mendeley/callback"
        except oidc.OidcError as exc:
            raise HTTPException(400, exc.message) from exc
    now = time.monotonic()
    for old in [s for s, (_, _, end) in _pending.items() if end < now]:
        del _pending[old]
    state = secrets.token_urlsafe(32)
    _pending[state] = (user, redirect_uri, now + STATE_TTL)
    return mendeley_client.authorize_url(redirect_uri, state), state


async def finish(user: str, state: str, cookie: str, code: str, error: str) -> str:
    """Connect the account after the consent page. Returns what the page tells the user: connected, denied, expired or failed."""
    row = _pending.get(state)
    # The same browser and the same account as at the start, or somebody could slip their own library to another member.
    if not row or not secrets.compare_digest(state.encode(), cookie.encode()) or row[0] != user or row[2] < time.monotonic():
        return "expired"
    del _pending[state]
    if error or not code:
        return "denied" if error == "access_denied" else "failed"
    try:
        token = await mendeley_client.request_token(row[1], grant_type="authorization_code", code=code)

        async def fresh(_rejected: str) -> str:
            return str(token["access"])

        who = await mendeley_client.profile(fresh)
    except HTTPException as exc:
        log.warning("mendeley connect failed: %s", exc.detail)
        return "failed"

    def save() -> None:
        with db.tx() as con:
            con.execute("INSERT INTO mendeley_accounts(username,profile_id,name,token_enc,connected_at) VALUES (?,?,?,?,?) "
                        "ON CONFLICT(username) DO UPDATE SET profile_id=excluded.profile_id, name=excluded.name, token_enc=excluded.token_enc, "
                        "connected_at=excluded.connected_at, account_error=''",
                        (user, who["id"], who["name"], project_git.seal(json.dumps(token)), db.now_iso()))

    await asyncio.to_thread(save)
    return "connected"


def _account(user: str) -> dict[str, Any] | None:
    con = db.connect()
    try:
        row = con.execute("SELECT * FROM mendeley_accounts WHERE username=?", (user,)).fetchone()
        return dict(row) if row else None
    finally:
        con.close()


def _require_account(user: str) -> dict[str, Any]:
    require_enabled()
    if not (acc := _account(user)):
        raise HTTPException(400, "Connect your Mendeley account in Settings first")
    return acc


def get_status(user: str) -> dict[str, Any]:
    acc = _account(user) if (on := config.mendeley_enabled()) else None
    return {"enabled": on, "connected": bool(acc), "name": acc["name"] if acc else "", "connected_at": acc["connected_at"] if acc else "",
            "account_error": acc["account_error"] if acc else ""}


def disconnect(user: str) -> dict[str, bool]:
    with db.tx() as con:
        con.execute("DELETE FROM mendeley_accounts WHERE username=?", (user,))
    return {"ok": True}


async def _token(user: str, rejected: str) -> str:
    """The access token of a member, renewed when it ended or Mendeley refused it. One at a time: a renewal can void the old refresh token."""
    async with _renewing.setdefault(user, asyncio.Lock()):
        acc = await asyncio.to_thread(_require_account, user)
        try:
            token = json.loads(project_git.unseal(acc["token_enc"]))
        except ValueError as exc:  # another .secret_key
            raise mendeley_client.AccountRejected from exc
        if token["access"] != rejected and token["expires"] > time.time() + 60:
            return str(token["access"])
        new = await mendeley_client.request_token(token["redirect_uri"], grant_type="refresh_token", refresh_token=token["refresh"])

        def save() -> bool:  # by the old token: the member may have disconnected, connected anew or changed the name meanwhile
            with db.tx() as con:
                return con.execute("UPDATE mendeley_accounts SET token_enc=? WHERE token_enc=?",
                                   (project_git.seal(json.dumps(new)), acc["token_enc"])).rowcount == 1

        if not await asyncio.to_thread(save):
            raise HTTPException(409, "Your Mendeley account was disconnected or changed meanwhile - try again")
        return str(new["access"])


async def _noted[T](user: str, work: Any) -> T:
    """Run a request of the member; the settings show when Mendeley refused the account."""
    started = db.now_iso()
    try:
        done: T = await work
    except mendeley_client.AccountRejected as exc:
        await asyncio.to_thread(_set_account_error, user, str(exc.detail), started)
        raise
    await asyncio.to_thread(_set_account_error, user, "", started)
    return done


def _set_account_error(user: str, error: str, started: str) -> None:
    with db.tx() as con:  # an account connected after the request started is not the one that was refused
        con.execute("UPDATE mendeley_accounts SET account_error=? WHERE username=? AND connected_at<=?", (error, user, started))


# --- Browsing and single entries ---

def _own(acc: dict[str, Any], library_type: str, library_id: str) -> None:
    if library_type == "user" and library_id != acc["profile_id"]:
        raise HTTPException(403, "Cannot access another member's personal Mendeley library")


async def list_libraries(user: str) -> dict[str, Any]:
    acc = await asyncio.to_thread(_require_account, user)
    groups: list[dict[str, str]] = await _noted(user, mendeley_client.groups(partial(_token, user)))
    return {"libraries": [{"type": "user", "id": acc["profile_id"], "name": acc["name"]}, *({"type": "group", **g} for g in groups)]}


async def list_folders(user: str, library_type: str, library_id: str) -> dict[str, Any]:
    _own(await asyncio.to_thread(_require_account, user), library_type, library_id)
    return {"collections": await _noted(user, mendeley_client.folders(partial(_token, user), library_type, library_id))}


def _own_key(doc: dict[str, Any]) -> str:
    """The citation key Mendeley shows, unless it would break the file or a citation."""
    key = str(doc.get("citation_key") or "").strip()
    return key if len(key) <= 200 and all(c.isalnum() or c in "_-:.+/" for c in key) else ""


def _entry(doc: dict[str, Any], key: str = "") -> dict[str, Any]:
    try:
        entry = cite_entry.from_mendeley(doc)
    except ValueError as exc:
        raise HTTPException(502, "Mendeley sent an entry that cannot be written as BibLaTeX") from exc
    key = key or _own_key(doc) or entry["key"]
    return {**entry, "key": key, "biblatex": entry["biblatex"].replace("{" + entry["key"] + ",", "{" + key + ",", 1)}


async def search(user: str, query: str, limit: int) -> dict[str, Any]:
    if not (q := query.strip()):
        return {"items": []}
    acc = await asyncio.to_thread(_require_account, user)
    rows: list[dict[str, Any]] = await _noted(user, mendeley_client.search(partial(_token, user), q, limit))
    items = []
    for doc in rows[:limit]:
        entry = _entry(doc)
        names = [c["last"] for c in entry["creators"]]
        items.append({"item_key": doc["id"], "citekey": entry["key"], "title": entry["title"] or entry["key"],
                      "authors": f"{names[0]} et al." if len(names) > 3 else ", ".join(names), "creators": entry["creators"], "doi": entry["doi"], "year": entry["year"],
                      "library_type": "user", "library_id": acc["profile_id"], "library_name": acc["name"]})
    return {"items": items}


async def _fetched(user: str, document_id: str) -> dict[str, Any]:
    await asyncio.to_thread(_require_account, user)
    return _entry(await _noted(user, mendeley_client.document(partial(_token, user), document_id)))


async def item_biblatex(user: str, document_id: str) -> dict[str, str]:
    """One document as BibLaTeX for an editor that saves its own text (global .bib modules)."""
    entry = await _fetched(user, document_id)
    return {"key": entry["key"], "biblatex": entry["biblatex"]}


async def cite(project_id: str, user: str, document_id: str, path: str) -> dict[str, Any]:
    await asyncio.to_thread(zotero._require_project_edit, project_id, user)
    return await cite_project.add(project_id, user, await _fetched(user, document_id), path)


# --- Linked files ---

def _render(docs: list[dict[str, Any]], before: dict[str, list[str]]) -> tuple[str, dict[str, list[str]]]:
    """The entries and their keys. Two documents may share a citation key in Mendeley; each keeps the one it got here first, so citations stay right."""
    keys: dict[str, str] = {}
    taken: set[str] = set()
    for doc in docs:
        old = before.get(doc["id"])
        if old and old[1] == _own_key(doc) and old[0].lower() not in taken:
            keys[doc["id"]] = old[0]
            taken.add(old[0].lower())
    out = []
    for doc in docs:
        entry = _entry(doc, keys.get(doc["id"], ""))
        if doc["id"] not in keys:
            key = keys[doc["id"]] = cite_project.free_key(entry["key"], taken)
            taken.add(key.lower())
            entry = _entry(doc, key)
        out.append(entry["biblatex"])
    return "\n\n".join(out) + ("\n" if out else ""), {doc["id"]: [keys[doc["id"]], _own_key(doc)] for doc in docs}


async def _export(user: str, library_type: str, library_id: str, folder: str, label: str, before: str = "") -> dict[str, Any]:
    docs: list[dict[str, Any]] = await _noted(user, mendeley_client.documents(partial(_token, user), library_type, library_id, folder))
    text, items = await asyncio.to_thread(_render, docs, json.loads(before or "{}"))
    now = db.now_iso()
    payload = f"% Synced from Mendeley ({' '.join(label.split())}) on {now[:19]}Z\n\n{text}".encode()
    if len(payload) > MAX_BIB_TXT:
        raise HTTPException(413, "The Mendeley entries exceed the 2 MB .bib file limit - link a smaller folder instead")
    return {"payload": payload, "hash": hashlib.sha256(text.encode()).hexdigest(), "items": json.dumps(items), "count": len(docs), "now": now}


def _link(con: Any, project_id: str, path: str) -> dict[str, Any] | None:
    row = con.execute("SELECT * FROM mendeley_links WHERE project_id=? AND path=?", (project_id, path)).fetchone()
    return dict(row) if row else None


def _same(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    return a is b is None or a is not None and b is not None and all(a[k] == b[k] for k in _LINK)


def _read(project_id: str, path: str, user: str) -> tuple[str, dict[str, Any] | None]:
    """Version and link of the file, from one moment."""
    with project_files.lock(project_id):
        con = db.connect()
        try:
            con.execute("BEGIN")
            projects.require(con, project_id, user, edit=True, note=False)
            row = con.execute("SELECT version FROM project_files WHERE project_id=? AND path=?", (project_id, path)).fetchone()
            return row["version"] if row else "", _link(con, project_id, path)
        finally:
            con.close()


def _check_account(con: Any, owner: str, acc: dict[str, Any]) -> None:
    now = con.execute("SELECT profile_id, connected_at FROM mendeley_accounts WHERE username=?", (owner,)).fetchone()
    if not now or tuple(now) != (acc["profile_id"], acc["connected_at"]):
        raise HTTPException(409, f"{owner} disconnected or changed the Mendeley account meanwhile - try again")


async def link_and_sync(project_id: str, user: str, *, path: str, library_type: str, library_id: str, library_name: str = "",
                        collection_key: str = "", collection_name: str = "", version: str = "") -> dict[str, Any]:
    path = zotero._require_bib_path(path)
    if (project_id, path) in _busy:
        raise HTTPException(409, "A Mendeley sync of this file is already running")
    _busy.add((project_id, path))
    try:
        existing, old = await asyncio.to_thread(_read, project_id, path, user)
        if existing and existing != version:  # replacing needs the version the user saw: a save since then asks again
            raise HTTPException(409, {"code": "file_exists", "version": existing, "message": f"{path} already exists"})
        acc = await asyncio.to_thread(_require_account, user)
        _own(acc, library_type, library_id)
        library, folder = library_name.strip() or acc["name"], collection_name.strip()
        got = await _export(user, library_type, library_id, collection_key, f"{library} / {folder}" if folder else library)

        def check(con: Any) -> None:
            _check_account(con, user, acc)
            if not _same(_link(con, project_id, path), old):
                raise HTTPException(409, "The Mendeley link of this file changed meanwhile - try again")

        def save(con: Any, written: str) -> None:
            con.execute("DELETE FROM zotero_links WHERE project_id=? AND path=?", (project_id, path))  # one source per file
            con.execute("INSERT OR REPLACE INTO mendeley_links(project_id,path,linked_by,library_type,library_id,library_name,collection_key,"
                        "collection_name,last_hash,last_synced_at,last_file_version,items) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (project_id, path, user, library_type, library_id, library, collection_key, folder, got["hash"], got["now"], written, got["items"]))

        written = await asyncio.to_thread(zotero._commit_bib, project_id, path, got["payload"], user, existing, check_fn=check, save_fn=save)
        return {"path": path, "version": written, "item_count": got["count"], "last_synced_at": got["now"]}
    finally:
        _busy.discard((project_id, path))


async def _sync_once(project_id: str, path: str, user: str, link: dict[str, Any], current: str, *, force: bool, background: bool, seen: str) -> dict[str, Any]:
    owner = link["linked_by"]  # a link always syncs with the account of the member who made it, whoever starts the sync
    acc = await asyncio.to_thread(_account, owner)
    require_enabled()
    if not acc:
        raise HTTPException(400, f"{owner} has to connect a Mendeley account in Settings first")
    if link["library_type"] == "user" and link["library_id"] != acc["profile_id"]:
        raise HTTPException(403, f"The Mendeley account of {owner} changed - link the file again")

    def check(con: Any) -> None:
        now = _link(con, project_id, path)
        if not now or not _same(now, link) or (background and not now["auto_sync"]):
            raise HTTPException(409, "The Mendeley link of this file changed meanwhile - sync again")
        _check_account(con, owner, acc)
        try:
            projects.require(con, project_id, owner, edit=True, note=False)
        except HTTPException as exc:
            raise HTTPException(403, f"{owner} can no longer edit this project - link the file again") from exc

    def check_now() -> None:
        con = db.connect()
        try:
            check(con)
        finally:
            con.close()

    await asyncio.to_thread(check_now)
    if force and current and seen != current:  # a forced replace needs the version the user confirmed
        raise HTTPException(409, {"code": "version_mismatch", "version": current, "message": "The file changed meanwhile - check it before replacing it with Mendeley"})
    if current != link["last_file_version"] and not force:
        raise HTTPException(409, {"code": zotero.LOCAL_CHANGES, "version": current,
                                  "message": "This file was edited here since the last Mendeley sync. Overwrite it with Mendeley?"})
    label = f"{link['library_name']} / {link['collection_name']}" if link["collection_name"] else link["library_name"]
    got = await _export(owner, link["library_type"], link["library_id"], link["collection_key"], label, link["items"])
    done = {"path": path, "item_count": got["count"], "last_synced_at": got["now"]}

    def save(con: Any, written: str) -> None:
        con.execute("UPDATE mendeley_links SET last_hash=?, last_synced_at=?, last_file_version=?, items=?, last_error='' WHERE project_id=? AND path=?",
                    (got["hash"], got["now"], written, got["items"], project_id, path))

    if got["hash"] == link["last_hash"] and current == link["last_file_version"]:
        def touch() -> None:
            with db.tx() as con:
                check(con)
                save(con, current)

        await asyncio.to_thread(touch)
        if not background or link["last_error"]:
            await asyncio.to_thread(projects.notify, project_id)
        return {**done, "unchanged": True, "version": current}

    written = await asyncio.to_thread(zotero._commit_bib, project_id, path, got["payload"], user, current, check_fn=check, save_fn=save)
    return {**done, "unchanged": False, "version": written}


def _set_error(project_id: str, path: str, error: str, link: dict[str, Any], background: bool) -> bool:
    """Record a failed sync on the link it ran for; True when members should repaint."""
    with db.tx() as con:
        now = _link(con, project_id, path)
        if not now or not _same(now, link) or now["last_error"] == error or background and not now["auto_sync"]:
            return False
        con.execute("UPDATE mendeley_links SET last_error=? WHERE project_id=? AND path=?", (error, project_id, path))
    return True


async def sync_link(project_id: str, user: str, *, path: str, force: bool = False, version: str = "", background: bool = False) -> dict[str, Any]:
    path = zotero._require_bib_path(path)
    if (project_id, path) in _busy:
        if background:
            return {"skipped": True}
        raise HTTPException(409, "A Mendeley sync of this file is already running")
    _busy.add((project_id, path))
    try:
        current, link = await asyncio.to_thread(_read, project_id, path, user)
        if not link:
            raise HTTPException(404, "This file is not linked to Mendeley")
        if background and not link["auto_sync"]:
            return {"skipped": True}
        try:
            return await _sync_once(project_id, path, user, link, current, force=force, background=background, seen=version)
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
            if detail.get("code") != "version_mismatch":  # that one is about the question, not the file
                error = zotero.LOCAL_CHANGES if detail.get("code") == zotero.LOCAL_CHANGES else str(detail["message"])
                if await asyncio.to_thread(_set_error, project_id, path, error, link, background):
                    await asyncio.to_thread(projects.notify, project_id)
            raise
    finally:
        _busy.discard((project_id, path))


def _auto_links() -> list[tuple[str, str, str]]:
    con = db.connect()
    try:
        return [(r[0], r[1], r[2]) for r in con.execute(
            "SELECT project_id, path, linked_by FROM mendeley_links WHERE auto_sync=1 ORDER BY last_synced_at, project_id, path")]
    finally:
        con.close()


async def sync_all(after: tuple[str, str] | None = None) -> tuple[str, str] | None:
    """One round over every file with automatic sync. Returns where a rate limit ended it: the next round starts behind that file."""
    links = await asyncio.to_thread(_auto_links) if config.mendeley_enabled() else []
    at = next((i + 1 for i, (project_id, path, _) in enumerate(links) if (project_id, path) == after), 0)
    for project_id, path, user in links[at:] + links[:at]:
        if time.monotonic() < mendeley_client.backoff_until():
            return after
        after = project_id, path
        try:
            await sync_link(project_id, user, path=path, background=True)
        except HTTPException as exc:
            if exc.status_code == 429:
                return after
        except Exception:
            log.exception("mendeley auto sync of one file failed")
    return None


async def auto_sync_loop() -> None:
    after = None
    while True:
        await asyncio.sleep(zotero.AUTO_SYNC_SECONDS)
        try:
            after = await sync_all(after)
        except Exception:
            log.exception("mendeley auto sync round failed")


def update_link(project_id: str, user: str, *, path: str, auto_sync: bool) -> dict[str, bool]:
    path = zotero._require_bib_path(path)
    with project_files.lock(project_id), db.tx() as con:
        projects.require(con, project_id, user, edit=True)
        if not (link := _link(con, project_id, path)):
            raise HTTPException(404, "This file is not linked to Mendeley")
        if link["linked_by"] != user:  # the background sync uses the account of whoever linked the file
            raise HTTPException(403, f"Only {link['linked_by']} can change how this file syncs")
        con.execute("UPDATE mendeley_links SET auto_sync=? WHERE project_id=? AND path=?", (int(auto_sync), project_id, path))
    projects.notify(project_id)
    return {"ok": True}


def unlink(project_id: str, user: str, *, path: str) -> dict[str, bool]:
    path = zotero._require_bib_path(path)
    with project_files.lock(project_id), db.tx() as con:
        projects.require(con, project_id, user, edit=True)
        if not con.execute("DELETE FROM mendeley_links WHERE project_id=? AND path=?", (project_id, path)).rowcount:
            raise HTTPException(404, "This file is not linked to Mendeley")
    projects.notify(project_id)
    return {"ok": True}
