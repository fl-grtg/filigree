"""Account-less reading via token (read_tokens table, web UI at /?read=<token>)."""
from __future__ import annotations

import logging
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from backend import auth, db, deps
from backend.routers.project_files import file_response
from backend.services import fonts as fonts_svc
from backend.services import project_files, resources

log = logging.getLogger("typst.main")

router = APIRouter()

READ_TOKEN_DAYS_MAX = 365


class ReadTokenNew(BaseModel):
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


def check_read_token(token: str) -> dict:
    """Validate a read token (check + expiry + trash). Raises 404."""
    tok = (token or "").strip()
    if not tok or len(tok) > 200:
        raise HTTPException(404, "Link invalid")
    con = db.connect()
    try:
        row = con.execute("SELECT doc_id, expires_at FROM read_tokens WHERE token_hash=?",
                          (auth.sha(tok),)).fetchone()
        if not row:
            raise HTTPException(404, "Link invalid")
        if row["expires_at"]:
            try:
                exp = datetime.fromisoformat(row["expires_at"])
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=UTC)
            except (ValueError, TypeError):
                exp = None
            if exp is None or exp < datetime.now(UTC):
                con.execute("DELETE FROM read_tokens WHERE token_hash=?", (auth.sha(tok),))
                con.commit()
                raise HTTPException(404, "Link invalid")
        d = con.execute("SELECT id, title, content, owner, updated_at, trashed FROM docs WHERE id=?",
                        (row["doc_id"],)).fetchone()
        if not d:
            raise HTTPException(404, "Doc gone")
        if d["trashed"]:
            # 404 like a dead link: no validity oracle for the unauthenticated.
            raise HTTPException(404, "Link invalid")
        return {"id": d["id"], "title": d["title"], "content": d["content"],
                "owner": d["owner"], "updated_at": d["updated_at"]}
    finally:
        con.close()


def _compiles(con: sqlite3.Connection, doc_id: str) -> tuple[sqlite3.Row, str, set[str]]:
    """A document, its text and the project files it compiles with. Readers get what a guest of the document gets:
    a reference written by a guest opens no file."""
    d = con.execute("SELECT project_id, folder, content, guest_refs FROM docs WHERE id=?", (doc_id,)).fetchone()
    if not d:
        raise HTTPException(404, "Link invalid")
    text, known = project_files.doc_refs(doc_id, d["content"], d["guest_refs"])
    paths = {f["path"] for f in project_files.listing(con, d["project_id"])}
    reached = resources.reachable(paths, project_files.texts(con, d["project_id"]), d["folder"], text, known)
    return d, text, reached | {p for p in paths if fonts_svc.is_font_path(p)}


@router.post("/api/docs/{doc_id}/read-token")
def make_read_token(doc_id: str, b: ReadTokenNew, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.check_doc_id(doc_id)
    deps.limited(req, "invite")  # like other link tokens: tight bucket, exists in config
    if deps.need_access(user, doc_id) != "owner":
        raise HTTPException(403, "Only owner can share read links")
    tok = secrets.token_urlsafe(32)
    hint = secrets.token_hex(4)
    now = db.now_iso()
    exp = ""
    if b.expires_in_days:
        exp = (datetime.now(UTC) + timedelta(days=min(b.expires_in_days, READ_TOKEN_DAYS_MAX))).isoformat()
    with db.tx() as con:
        if deps._tx_role(con, user, doc_id) != "owner":  # the document may have moved to another owner since
            raise HTTPException(403, "Only owner can share read links")
        con.execute("INSERT INTO read_tokens (token_hash, doc_id, hint, created_at, expires_at) "
                    "VALUES (?,?,?,?,?)", (auth.sha(tok), doc_id, hint, now, exp))
    return {"token": tok, "hint": hint, "expires_at": exp}


@router.get("/api/docs/{doc_id}/read-tokens")
def list_read_tokens(doc_id: str, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "files_list")
    deps.check_doc_id(doc_id)
    if deps.need_access(user, doc_id) != "owner":
        raise HTTPException(403, "Only owner")
    con = db.connect()
    try:
        rows = con.execute("SELECT hint, created_at, expires_at FROM read_tokens WHERE doc_id=? "
                           "ORDER BY created_at", (doc_id,)).fetchall()
        return {"tokens": [dict(r) for r in rows]}
    finally:
        con.close()


@router.delete("/api/docs/{doc_id}/read-tokens/{hint}")
def drop_read_token(doc_id: str, hint: str, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.check_doc_id(doc_id)
    deps.limited(req, "invite")
    if deps.need_access(user, doc_id) != "owner":
        raise HTTPException(403, "Only owner")
    con = db.connect()
    try:
        n = con.execute("SELECT COUNT(*) AS n FROM read_tokens WHERE doc_id=? AND hint=?",
                        (doc_id, hint)).fetchone()["n"]
        if n != 1:
            raise HTTPException(409, "Ambiguous hint - recreate tokens one by one")
        con.execute("DELETE FROM read_tokens WHERE doc_id=? AND hint=?", (doc_id, hint))
        con.commit()
        return {"ok": True}
    finally:
        con.close()


@router.get("/api/r/{token}")
def read_public(token: str, req: Request) -> dict:
    # No account: one charge on the IP bucket plus one on the per-token
    # bucket, so a hot link cannot starve other readers (RATE_READ_PER_MIN,
    # default 30/min, via deps.limited scope "read").
    deps.limited(req, "read", key=(token or "")[:16])
    doc = check_read_token(token)
    con = db.connect()
    try:
        d, text, reached = _compiles(con, doc["id"])
        files = [{k: f[k] for k in ("path", "version")} for f in project_files.listing(con, d["project_id"]) if f["path"] in reached]
    finally:
        con.close()
    return {**doc, "content": text, "entry": project_files.entry(d["folder"]), "files": files}


@router.get("/api/r/{token}/files/{path:path}")
def read_public_file(token: str, path: str, req: Request) -> Response:
    deps.limited(req, "file_read")  # one view loads every file of the document
    doc = check_read_token(token)
    path = project_files.clean(path, new=False)
    con = db.connect()
    try:
        d, _, reached = _compiles(con, doc["id"])
    finally:
        con.close()
    if path not in reached:
        raise HTTPException(404, "File not found")
    return file_response(d["project_id"], path)
