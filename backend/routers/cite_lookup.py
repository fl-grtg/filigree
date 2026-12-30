"""Paper search, citation lookup by DOI, arXiv ID or ISBN, and adding the result to a project .bib that is not the open tab."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, model_validator

from backend import deps
from backend.services import cite_check, cite_lookup, cite_project, paper_search
from backend.services import zotero as zotero_svc

router = APIRouter()


class CiteReq(BaseModel):
    q: str = Field("", max_length=500)
    bib_path: str = Field(min_length=1, max_length=240)
    title: str = Field("", max_length=500)  # adds an entry with only this title when there is no q, or no catalogue knows it
    key: str = Field("", max_length=200, pattern=r"^[A-Za-z0-9_:.\-]*$")  # of the entry made from the title; without one it follows from the title

    copy_from: str = Field("", max_length=240)  # instead of q: copy the entry copy_key of this .bib
    copy_key: str = Field("", max_length=200)

    bibtex: str = Field("", max_length=1_000_000)  # instead of q: every entry of this text

    @model_validator(mode="after")
    def _something(self) -> CiteReq:
        if not self.q.strip() and not self.title.strip() and not self.bibtex.strip() and not (self.copy_from and self.copy_key):
            raise ValueError("q, title, bibtex or an entry to copy is needed")
        return self


@router.get("/api/cite/lookup")
async def lookup(req: Request, q: str = Query(min_length=1, max_length=500), user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "cite", user)
    return await cite_lookup.lookup(q)


class Dois(BaseModel):
    dois: list[str] = Field(max_length=cite_check.MAX_DOIS)


@router.post("/api/cite/check")
async def check(b: Dois, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "cite", user)
    return await cite_check.check(b.dois)


@router.get("/api/papers/search")
async def search(req: Request, q: str = Query("", max_length=300), year_from: int = Query(0, ge=0, le=2200), year_to: int = Query(0, ge=0, le=2200),
                 type: str = Query("", max_length=100), author: str = Query("", max_length=100), cited: int = Query(0, ge=0, le=10**7),
                 language: str = Query("", pattern="^([a-z]{2})?$"), title: bool = False, free: bool = False, sort: str = Query("", pattern="^(cited|new)?$"),
                 page: int = Query(1, ge=1, le=paper_search.MAX_PAGE), user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "papers", user)  # it searches while one types
    kinds = tuple(t for t in type.split(",") if t in paper_search.TYPES)
    return await paper_search.search(q, paper_search.Filters(year_from, year_to, kinds, author, cited, language, title, free, sort), page)


class Reference(BaseModel):
    text: str = Field(min_length=3, max_length=3000)  # as printed in a list of references, or a DOI or arXiv number


@router.post("/api/papers/reference")
async def reference(b: Reference, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "papers", user)
    return await paper_search.reference(b.text)


@router.post("/api/projects/{project_id}/cite")
async def cite(project_id: str, b: CiteReq, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "cite", user)
    await asyncio.to_thread(zotero_svc._require_project_edit, project_id, user)
    if b.copy_from:
        return await cite_project.copy(project_id, user, b.copy_from, b.copy_key, b.bib_path)
    if b.bibtex.strip():
        return await cite_project.paste(project_id, user, b.bibtex, b.bib_path)
    return await cite_project.cite(project_id, user, b.q.strip(), b.bib_path, b.title.strip(), b.key)
