"""PDFs of a project's sources: upload, free download, reading, and the highlights in them."""
from __future__ import annotations

import asyncio
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend import deps
from backend.services import source_fetch, source_text, sources

router = APIRouter(prefix="/api/projects/{project_id}/source-pdfs")


class Entry(BaseModel):
    key: str = Field("", max_length=200)
    doi: str = Field("", max_length=300)
    title: str = Field("", max_length=500)


class FetchReq(Entry):
    q: str = Field(min_length=1, max_length=500)  # DOI, arXiv ID or OpenAlex ID, never a URL to download
    source_id: str = Field("", max_length=64)  # the PDF to replace


class Name(BaseModel):
    path: str = Field(min_length=1, max_length=500)  # the .bib file
    key: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=500)


class Change(BaseModel):  # one field of an entry (names: its possible names), or its type
    path: str = Field(min_length=1, max_length=500)
    key: str = Field(min_length=1, max_length=200)
    names: list[Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")]] = Field([], max_length=5)
    value: str = Field("", max_length=100_000)
    type: str = Field("", pattern=r"^[A-Za-z]{0,40}$")
    was: str | None = Field(None, max_length=100_000)  # change it only if the field still says this ("" = empty)


class NewKey(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    key: str = Field(min_length=1, max_length=200)
    new: str = Field(min_length=1, max_length=200)


class Reading(BaseModel):
    key: str = Field(min_length=1, max_length=200)
    state: Literal["", "todo", "reading", "done", "skip"]


class Move(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    key: str = Field(min_length=1, max_length=200)
    to: str = Field("", max_length=500)  # another .bib file
    to_project: str = Field("", max_length=64)  # another project, into the file `to` or the one it uses most


class Copy(BaseModel):  # to: another .bib file; to_project: another project; neither: a second one in its own file
    path: str = Field(min_length=1, max_length=500)
    key: str = Field(min_length=1, max_length=200)
    to: str = Field("", max_length=500)
    to_project: str = Field("", max_length=64)


class Removal(BaseModel):  # an entry (path and key), its PDF (source_id), or both
    path: str = Field("", max_length=500)
    key: str = Field("", max_length=200)
    source_id: str = Field("", max_length=64)
    name: str = Field(min_length=1, max_length=500)


class Spot(BaseModel):
    page: int = Field(ge=1, le=100_000)
    start: int = Field(ge=0, le=10_000_000)
    end: int = Field(ge=0, le=10_000_000)
    text: str = Field(min_length=1, max_length=10_000)


class NewMark(BaseModel):
    quote: str = Field(min_length=1, max_length=10_000)
    spots: list[Spot] = Field(min_length=1, max_length=100)
    label: str = Field(min_length=1, max_length=20)
    note: str = Field("", max_length=5000)
    quoted: bool = False
    package_id: str = Field("", max_length=80)  # as a part of this open proposal


class MarkChange(BaseModel):
    note: str | None = Field(None, max_length=5000)
    quoted: bool | None = None


@router.get("")
def list_sources(project_id: str, req: Request, package_id: str = Query("", max_length=80), user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "files_list")
    return sources.list_all(project_id, user, package_id)


@router.get("/search")
def search(project_id: str, req: Request, tasks: BackgroundTasks, q: str = Query(min_length=3, max_length=200), user: str = Depends(deps.me)) -> dict:
    """In the text of all PDFs. `pending` of them are still to be read: ask again in a moment."""
    deps.limited(req, "files_list")
    found = source_text.search(project_id, user, q)
    if found["pending"]:
        tasks.add_task(source_text.read_all, project_id)
    return found


@router.put("/reading")
def reading(project_id: str, b: Reading, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "comments")
    sources.set_reading(project_id, user, b.key, b.state)
    return {"ok": True}


@router.put("")
async def upload(project_id: str, req: Request, key: str = Query("", max_length=200), doi: str = Query("", max_length=300),
                 title: str = Query("", max_length=500), source_id: str = Query("", max_length=64), user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "files")
    await asyncio.to_thread(sources.require_edit, project_id, user)
    tmp = await sources.store_stream(project_id, req.stream())
    try:
        return await asyncio.to_thread(sources.adopt, project_id, user, tmp, key, doi, title, source_id)
    finally:
        tmp.unlink(missing_ok=True)


@router.post("/fetch")
async def fetch(project_id: str, b: FetchReq, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "cite", user)
    await asyncio.to_thread(sources.require_edit, project_id, user)
    tmp = await asyncio.to_thread(sources.new_tmp, project_id)
    try:
        await source_fetch.download(b.q, tmp, sources.max_bytes())
        return await asyncio.to_thread(sources.adopt, project_id, user, tmp, b.key, b.doi, b.title, b.source_id)
    finally:
        tmp.unlink(missing_ok=True)


@router.put("/names")
async def rename(project_id: str, b: Name, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "files")
    if not b.name.strip():
        raise HTTPException(400, "A title is needed")
    await sources.rename(project_id, user, b.path, b.key, b.name.strip())
    return {"ok": True}


@router.put("/fields")
async def change(project_id: str, b: Change, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "files")
    if bool(b.names) == bool(b.type):
        raise HTTPException(422, "names or type is needed")
    await sources.change(project_id, user, b.path, b.key, b.names, b.value, b.type, b.was)
    return {"ok": True}


@router.put("/keys")
async def rekey(project_id: str, b: NewKey, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "files")
    return await sources.rekey(project_id, user, b.path, b.key, b.new.strip())


@router.post("/moves")
async def move(project_id: str, b: Move, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "files")
    if b.to_project and b.to_project != project_id:
        return await sources.move_away(project_id, user, b.path, b.key, b.to_project, b.to)
    if not b.to:
        raise HTTPException(422, "to is needed")
    return await sources.move(project_id, user, b.path, b.key, b.to)


@router.post("/copies")
async def copy(project_id: str, b: Copy, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "files")
    return await sources.copy(project_id, user, b.path, b.key, b.to_project, b.to)


@router.post("/remove")
async def remove(project_id: str, b: Removal, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "files")
    if not (b.key and b.path or b.source_id):
        raise HTTPException(422, "Nothing to remove")
    return {"trash_id": await sources.remove(project_id, user, b.path, b.key, b.source_id, b.name)}


@router.patch("/{source_id}")
def assign(project_id: str, source_id: str, b: Entry, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "files")
    return sources.assign(project_id, user, source_id, b.key, b.doi, b.title)


@router.get("/{source_id}/pdf")
def pdf(project_id: str, source_id: str, req: Request, user: str = Depends(deps.me)) -> FileResponse:
    deps.limited(req, "file_read")
    path, name = sources.pdf_path(project_id, user, source_id)
    return FileResponse(path, media_type="application/pdf", headers={  # an attachment even when opened directly: never a page of this site
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


@router.post("/{source_id}/marks")
def add_mark(project_id: str, source_id: str, b: NewMark, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "comments")
    return sources.add_mark(project_id, user, source_id, b.quote, [s.model_dump() for s in b.spots], b.label, b.note, b.quoted, b.package_id)


@router.patch("/{source_id}/marks/{mark_id}")
def update_mark(project_id: str, source_id: str, mark_id: str, b: MarkChange, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "comments")
    return sources.update_mark(project_id, user, source_id, mark_id, None if b.note is None else b.note.strip(), b.quoted)


@router.delete("/{source_id}/marks/{mark_id}")
def delete_mark(project_id: str, source_id: str, mark_id: str, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "comments")
    return sources.delete_mark(project_id, user, source_id, mark_id)


@router.post("/{source_id}/marks/{mark_id}/accept")
def accept_mark(project_id: str, source_id: str, mark_id: str, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "comments")
    return sources.accept_mark(project_id, user, source_id, mark_id)
