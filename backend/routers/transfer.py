"""Short-lived upload and download links for agents: big files stay out of the model's context.

A link is a random token held in memory; it carries the identity and rights of the key that asked
and ends with that key.
Downloads hold the already rendered bytes, uploads are one-shot writes to a path.
"""
from __future__ import annotations

import asyncio
import io
import secrets
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response

from backend import db, deps
from backend.constants import MAX_REQUEST_BYTES, UPLOAD_MAX
from backend.mcp_fs import Ctx
from backend.services import apikeys

router = APIRouter()

TTL = 300.0
MAX_LINKS = 50
MAX_BYTES = 150 * 1024 * 1024


@dataclass
class Link:
    ctx: Ctx
    expires: float
    path: str = ""  # upload target
    package: str = ""
    name: str = ""  # download file name
    mime: str = ""
    data: bytes = b""
    source: dict[str, Any] | None = None  # upload of a source's PDF: what mcp_sources.receive needs
    convert: str = ""  # upload of a Word, OpenDocument, Markdown, LaTeX or ZIP file that becomes the project `name`
    main: str = ""


_links: dict[str, Link] = {}


def _sweep() -> None:
    now = time.monotonic()
    for t in [t for t, lk in _links.items() if lk.expires < now]:
        _links.pop(t)


def drop(user: str) -> None:
    """Forget the links of a user whose keys stopped working."""
    for t in [t for t, lk in _links.items() if lk.ctx.user == user]:
        _links.pop(t, None)


def _add(link: Link) -> str:
    _sweep()
    if len(_links) >= MAX_LINKS or sum(len(lk.data) for lk in _links.values()) + len(link.data) > MAX_BYTES:
        raise HTTPException(429, {"code": "busy", "message": "Too many open transfer links; use them or wait a few minutes"})
    token = secrets.token_urlsafe(24)
    _links[token] = link
    return token


def offer_download(ctx: Ctx, name: str, mime: str, data: bytes) -> str:
    return _add(Link(ctx, time.monotonic() + TTL, name=name, mime=mime, data=data))


def offer_upload(ctx: Ctx, path: str, package: str = "") -> str:
    return _add(Link(ctx, time.monotonic() + TTL, path=path, package=package))


def offer_source(ctx: Ctx, source: dict[str, Any]) -> str:
    return _add(Link(ctx, time.monotonic() + TTL, source=source))


def offer_import(ctx: Ctx, title: str, kind: str, main: str) -> str:
    return _add(Link(ctx, time.monotonic() + TTL, path="/" + title, convert=kind, main=main))


def _need_key(link: Link) -> None:
    """Asked on use, not only when a key is revoked: keys also expire, and scripts revoke them from another process."""
    if not apikeys.still_valid(link.ctx.key_id, link.ctx.user):
        raise HTTPException(404, "Link expired or unknown")


async def _body(link: Link, req: Request, cap: int) -> bytes:
    body = await deps.read_capped_body(req, cap)
    _need_key(link)  # again: a slow upload may outlive the key
    return body


async def _stream(link: Link, req: Request) -> AsyncIterator[bytes]:
    async for chunk in req.stream():
        yield chunk
    _need_key(link)


@router.get("/api/transfer/{token}")
def download(token: str, req: Request) -> Response:
    deps.limited(req, "file_read")
    _sweep()
    link = _links.get(token)
    if not link or not link.name:
        raise HTTPException(404, "Link expired or unknown")
    _need_key(link)
    return Response(link.data, media_type=link.mime or "application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(link.name)}", "X-Content-Type-Options": "nosniff",
                             "Cache-Control": "no-store"})


@router.put("/api/transfer/{token}")
async def upload(token: str, req: Request) -> dict:
    from backend import mcp_fs, mcp_sources

    deps.limited(req, "files")
    _sweep()
    link = _links.pop(token, None)  # taken before the body arrives: a second PUT with the same token finds nothing
    if not link or (link.source is None and not link.path):
        raise HTTPException(404, "Link expired or unknown")
    _need_key(link)
    if link.source is not None:
        return await mcp_sources.receive(link.ctx, link.source, _stream(link, req))
    if link.convert:
        return await _import(link, req)
    body = await _body(link, req, UPLOAD_MAX)
    import base64

    return await mcp_fs.write(link.ctx, link.path, content_base64=base64.b64encode(body).decode(), force=True, package=link.package)


async def _import(link: Link, req: Request) -> dict[str, Any]:
    from backend.services import doc_import

    title = link.path.strip("/")
    with doc_import.coded():
        deps.limited(req, "import", key=link.ctx.user)
        body = await _body(link, req, MAX_REQUEST_BYTES)
        done = await asyncio.to_thread(doc_import.import_file, link.ctx.user, f"{title}.{link.convert}", io.BytesIO(body), title, link.main)
    with db.tx() as con:
        d = con.execute("SELECT folder,title FROM docs WHERE id=?", (done["id"],)).fetchone()
    return {"project": link.path, "document": "/".join(x for x in (link.path, d["folder"], d["title"]) if x), "files": done["files"], "issues": done["issues"]}
