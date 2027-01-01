"""Mendeley API endpoints: OAuth connection, library browsing, project .bib sync and cite import. Paths and fields as for Zotero."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from backend import deps
from backend.routers.auth import _cookie_secure
from backend.routers.zotero import ZoteroLinkCreate, ZoteroSyncReq
from backend.services import mendeley as svc

router = APIRouter()
COOKIE_PATH = "/api/mendeley"


class MendeleyLinkCreate(ZoteroLinkCreate):
    library_id: str = Field(min_length=1, max_length=64)
    collection_key: str = Field(default="", max_length=64)


class MendeleyLinkSettings(BaseModel):
    path: str = Field(min_length=1, max_length=240)
    auto_sync: bool


class MendeleyCiteReq(BaseModel):
    item_key: str = Field(min_length=1, max_length=64)
    bib_path: str = Field(min_length=1, max_length=240)


@router.get("/api/mendeley/status")
def mendeley_status(req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "auth", user)
    return svc.get_status(user)


@router.post("/api/mendeley/connect")
def mendeley_connect(req: Request, res: Response, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "mendeley", user)
    url, state = svc.start(req, user)
    res.set_cookie(svc.STATE_COOKIE, state, max_age=svc.STATE_TTL, path=COOKIE_PATH, httponly=True, samesite="lax", secure=_cookie_secure(req))
    return {"url": url}


@router.get("/api/mendeley/callback")
async def mendeley_callback(req: Request, state: str = "", code: str = "", error: str = "") -> RedirectResponse:
    """Mendeley sends the browser here. The page gets one word, never the code or what Mendeley wrote."""
    try:
        deps.limited(req, "mendeley")
        svc.require_enabled()
        said = await svc.finish(deps.me(req), state, req.cookies.get(svc.STATE_COOKIE, ""), code, error)
    except HTTPException:
        said = "failed"
    res = RedirectResponse(f"/?mendeley={said}", status_code=302)
    res.delete_cookie(svc.STATE_COOKIE, path=COOKIE_PATH, samesite="lax", secure=_cookie_secure(req), httponly=True)
    return res


@router.delete("/api/mendeley/disconnect")
def mendeley_disconnect(req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "mendeley", user)
    return svc.disconnect(user)


@router.get("/api/mendeley/libraries")
async def mendeley_libraries(req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "mendeley", user)
    return await svc.list_libraries(user)


@router.get("/api/mendeley/libraries/{library_type}/{library_id}/collections")
async def mendeley_folders(library_type: Literal["user", "group"], library_id: str, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "mendeley", user)
    return await svc.list_folders(user, library_type, library_id)


@router.get("/api/mendeley/search")
async def mendeley_search(req: Request, q: str = Query(default="", max_length=200), limit: int = Query(default=25, ge=1, le=50),
                          user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "mendeley", user)
    return await svc.search(user, q, limit)


@router.get("/api/mendeley/items/{item_key}")
async def mendeley_item(item_key: str, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "mendeley", user)
    return await svc.item_biblatex(user, item_key)


@router.post("/api/projects/{project_id}/mendeley/link")
async def project_mendeley_link(project_id: str, b: MendeleyLinkCreate, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "mendeley", user)
    return await svc.link_and_sync(project_id, user, **b.model_dump())


@router.post("/api/projects/{project_id}/mendeley/sync")
async def project_mendeley_sync(project_id: str, b: ZoteroSyncReq, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "mendeley", user)
    return await svc.sync_link(project_id, user, path=b.path, force=b.force, version=b.version)


@router.patch("/api/projects/{project_id}/mendeley/link")
def project_mendeley_link_settings(project_id: str, b: MendeleyLinkSettings, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "mendeley", user)
    return svc.update_link(project_id, user, path=b.path, auto_sync=b.auto_sync)


@router.delete("/api/projects/{project_id}/mendeley/link")
def project_mendeley_unlink(project_id: str, req: Request, path: str = Query(min_length=1, max_length=240), user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "mendeley", user)
    return svc.unlink(project_id, user, path=path)


@router.post("/api/projects/{project_id}/mendeley/cite")
async def project_mendeley_cite(project_id: str, b: MendeleyCiteReq, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "mendeley", user)
    return await svc.cite(project_id, user, b.item_key, b.bib_path)
