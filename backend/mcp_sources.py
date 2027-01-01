"""Agent tools for the sources of a project: everything the Sources panel offers people."""
from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from backend import db, mcp_view, render
from backend import mcp_fs as fs
from backend.routers import projects as projects_router
from backend.routers import sources as router
from backend.services import (
    bib_append,
    cite_project,
    paper_search,
    pdf_text,
    source_list,
    source_text,
    sources,
    zotero_bib,
)

TEXT_MAX = 60_000  # characters of one answer
ABSTRACT_MAX = 300
READ_TIME = 20  # seconds that one search may spend on PDFs nobody has searched yet
Work = dict[str, Any]


class PaperFilter(BaseModel):
    author: str = ""
    year_from: int = 0
    year_to: int = 0
    types: list[Literal["article", "review", "preprint", "book", "book-chapter", "dissertation", "report"]] = []
    cited: int = Field(default=0, description="Cited at least this often")
    language: str = Field(default="", description="Two letters", pattern="^([a-z]{2})?$")
    title_only: bool = False
    free_pdf: bool = False
    full_abstracts: bool = False
    sort: Literal["", "cited", "new"] = ""
    page: int = Field(default=1, ge=1, le=paper_search.MAX_PAGE)


def _node(c: fs.Ctx, path: str) -> dict[str, Any]:
    node = fs.resolve(c, path)
    if node["kind"] != "project":
        raise fs.err(400, "bad_path", "Use a project path")
    if c.scope_folder or node["role"] == "guest":
        raise fs.err(403, "forbidden", "Sources belong to the whole project; this key or account sees only a part of it")
    return node


def _need_direct(c: fs.Ctx, node: dict[str, Any]) -> None:
    fs.need_write(node)
    if fs._proposing(c, {**node, "kind": "doc"}):
        raise fs.err(403, "forbidden", "This key hands changes in as proposals, and PDFs, moves and copies change live",
                     hint="add, rename, remove, note and edits of the .bib file work as proposals; the rest needs a key with direct editing")


def _view(c: fs.Ctx, node: dict[str, Any], package: str) -> dict[str, dict[str, Any]]:
    """The project's files and documents as they are, or as a proposal makes them."""
    return mcp_view.View(c, node["path"], package).nodes


def _bibs(c: fs.Ctx, nodes: dict[str, dict[str, Any]]) -> dict[str, str]:
    return {n["name"]: fs.text_of(c, n) for n in nodes.values() if n["kind"] == "file" and n["name"].lower().endswith(".bib")}


async def _works(c: fs.Ctx, node: dict[str, Any], package: str = "") -> list[Work]:
    def read() -> list[Work]:
        bibs = _bibs(c, _view(c, node, package)) if package else None
        return source_list.works(node["project_id"], c.user, package, bibs)
    return await asyncio.to_thread(read)


def _pick(works: list[Work], node: dict[str, Any], source: str, file: str = "") -> Work:
    """By citation key or by the id of its PDF; `file` tells works apart that share a key."""
    name, path = source.strip().removeprefix("@"), _file(node, file)
    hits = [w for w in works if w["pdf"] and w["pdf"]["id"] == name or any(e["key"] == name and path in ("", e["path"]) for e in w["entries"])]
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise fs.err(409, "ambiguous", f"Different works use the key {name!r}", hint="pass file", candidates=[_agent_path(node, e["path"]) for w in hits for e in w["entries"] if e["key"] == name])
    raise fs.err(404, "not_found", f"No source {source!r}", hint="sources(action='list') shows keys and PDF ids")


def _agent_path(node: dict[str, Any], path: str) -> str:
    return f"/{node['pname']}/{path}"


def _file(node: dict[str, Any], file: str) -> str:
    return file.removeprefix(f"/{node['pname']}/").strip("/")


def _pdf(work: Work) -> dict[str, Any]:
    if not work["pdf"]:
        raise fs.err(404, "no_pdf", f"{work['name']!r} has no PDF", hint="source_edit(action='get_pdf') fetches a free one, action='upload_pdf' takes yours")
    return dict(work["pdf"])


def _cite(key: str) -> str:
    return "@" + key if re.fullmatch(r"[\w:-]+(?:\.[\w:-]+)*", key) else f'#cite(label("{key}"))'


def _show(work: Work, node: dict[str, Any], usage: dict[str, int]) -> dict[str, Any]:
    first, pdf = work["entries"][0] if work["entries"] else {}, work["pdf"]
    out = {"title": work["name"], **{k: first[k] for k in ("author", "year", "type", "doi", "arxiv") if first.get(k)},
           "entries": [{"key": e["key"], "file": _agent_path(node, e["path"]), "cite": _cite(e["key"]), "cited": usage.get(e["key"], 0)} for e in work["entries"]]}
    if tags := list(dict.fromkeys(tag for e in work["entries"] for tag in e["tags"])):
        out["tags"] = tags
    if work["reading"]:
        out["status"] = work["reading"]
    if pdf:
        out["pdf"] = {"id": pdf["id"], "size_bytes": pdf["size"], "added_by": pdf["added_by"]}
        out["notes"] = [{"id": m["id"], "page": m["spots"][0]["page"], "label": m["label"], "quote": m["quote"], "note": m["note"], "by": m["username"], **({"quoted": True} if m["quoted"] else {}),
                         **({"package": m["package_id"]} if m.get("package_id") else {})} for m in pdf["marks"]]
    return out


def _matches(work: Work, words: list[str]) -> bool:
    pdf = work["pdf"]
    text = " ".join([work["name"], *(" ".join([e["key"], e["title"], e["author"], e["year"], e["doi"], e["path"], *e["tags"]]) for e in work["entries"]),
                     *(m["quote"] + " " + m["note"] for m in (pdf["marks"] if pdf else []))]).lower()
    return all(w in text for w in words)


def _range(pages: str, count: int) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d*)\s*)?", pages or "1-")
    first = int(m[1]) if m else 0
    last = count if m and m[2] == "" else int(m[2]) if m and m[2] else first
    if not 1 <= first <= last or first > count:
        raise fs.err(400, "bad_request", f"The PDF has {count} page(s); use pages like 3, 2-5 or 4-")
    return first, min(last, count)


async def _text(node: dict[str, Any], work: Work, path: Path, pages: str, query: str) -> dict[str, Any]:
    info = await asyncio.to_thread(pdf_text.read, path)
    first, last = _range(pages, info["pages"])
    head = {"title": work["name"], "pages": info["pages"]}
    texts = {n: t for n, t in info["text"].items() if first <= n <= last}
    if query:
        hits = []
        for n, text in texts.items():
            if at := pdf_text.locate(text.lower(), query.lower()):
                hits.append({"page": n, "label": info["labels"][n - 1], "text": " ".join(text[max(0, at[0] - 200):at[1] + 200].split())})
        return {**head, "hits": hits}
    out: list[dict[str, Any]] = []
    size = 0
    for n, text in texts.items():
        size += len(text)
        if out and size > TEXT_MAX:
            return {**head, "text": out, "next_pages": f"{n}-{last}"}
        out.append({"page": n, "label": info["labels"][n - 1], "text": text})
    if not any(t["text"].strip() for t in out):
        return {**head, "text": out, "hint": "no text on these pages, probably a scan: look at them with action='pages'"}
    return {**head, "text": out}


async def _search(c: fs.Ctx, node: dict[str, Any], works: list[Work], query: str) -> dict[str, Any]:
    """In all PDFs at once."""
    if len(query.strip()) < 3:
        raise fs.err(400, "bad_request", "source, or query (at least 3 letters) to search all PDFs, is needed")
    await asyncio.to_thread(source_text.read_all, node["project_id"], READ_TIME)
    found = await asyncio.to_thread(source_text.search, node["project_id"], c.user, query)
    out: dict[str, Any] = {"sources": [{"title": w["name"], "source": w["entries"][0]["key"] if w["entries"] else w["pdf"]["id"], "pages_with_hits": hit["count"],
                                        "hits": [{"page": p["page"], "label": p["label"], "text": p["before"] + p["match"] + p["after"]} for p in hit["pages"]]}
                                       for w in works if w["pdf"] and (hit := found["hits"].get(w["pdf"]["id"]))]}
    if found["pending"]:
        out["hint"] = f"{found['pending']} PDFs are not read yet: ask again"
    return out


async def _pages(path: Path, pages: str, scale: float) -> Any:
    count = (await asyncio.to_thread(pdf_text.read, path, 1, 1))["pages"]
    wanted = render._expand_pages(pages or "1")
    if wanted[-1] > count:
        raise fs.err(400, "bad_request", f"The PDF has {count} page(s)")
    data = await asyncio.to_thread(path.read_bytes)
    if len(data) > render.VIEW_SRC_MAX:
        raise fs.err(413, "too_large", "This PDF is too large for page images", hint="read its text, or download it")
    main = "#set page(margin: 0pt, width: auto, height: auto)\n" + "#pagebreak()\n".join(f'#image("source.pdf", page: {n})\n' for n in wanted)
    shots = await asyncio.to_thread(render._compile_pngs, main, [("source.pdf", data)], f"1-{len(wanted)}", render._check_scale(scale))
    return render._view_result(shots, False, fs.version(data), count, ",".join(map(str, wanted)), float(scale))


async def look(c: fs.Ctx, base: str, project: str, action: str, source: str, query: str, file: str, pages: str, scale: float, filters: PaperFilter | None, package: str = "") -> Any:
    from backend.mcp_render import _link
    from backend.routers import transfer

    if action == "find":
        f = filters or PaperFilter()
        found = await paper_search.search(query, paper_search.Filters(f.year_from, f.year_to, tuple(f.types), f.author, f.cited, f.language, f.title_only, f.free_pdf, f.sort), f.page)
        if not f.full_abstracts:
            found = {**found, "papers": [{**p, "abstract": fs.clip(p.get("abstract", ""), 0, ABSTRACT_MAX)} for p in found["papers"]]}
        return {**found, "hint": "source_edit(action='add', query=<id or doi>) puts one into the project"}
    node = _node(c, project)
    pid = node["project_id"]
    works = await _works(c, node, package)
    if action == "list":
        usage = (await asyncio.to_thread(projects_router.bib_usage, pid, c.user))["usage"]
        words, only = query.lower().split(), _file(node, file)
        return {"sources": [_show(w, node, usage) for w in works if _matches(w, words) and (not only or any(e["path"] == only for e in w["entries"]))],
                "files": [_agent_path(node, p) for p in await asyncio.to_thread(source_list.bib_files, pid)]}
    if action == "text" and not source:
        return await _search(c, node, works, query)
    work = _pick(works, node, source, file)
    path, name = await asyncio.to_thread(sources.pdf_path, pid, c.user, _pdf(work)["id"])
    if action == "text":
        return await _text(node, work, path, pages, query)
    if action == "pages":
        return await _pages(path, pages, scale)
    data = await asyncio.to_thread(path.read_bytes)
    return {"title": work["name"], "filename": name, "size_bytes": len(data), "url": _link(base, transfer.offer_download(c, name, "application/pdf", data)),
            "expires_in": int(transfer.TTL), "hint": f"curl -sS -o '{name}' '<url>'"}


async def _add(c: fs.Ctx, node: dict[str, Any], query: str, title: str, file: str, check: Callable[[], None] | None = None) -> dict[str, Any]:
    """An entry in the .bib file, or the one the project has already. `check` runs before anything is written."""
    if not query and not title:
        raise fs.err(400, "bad_request", "query (DOI, arXiv ID, ISBN or an id from sources find) or title is needed")
    target = _file(node, file) or next(iter(await asyncio.to_thread(source_list.bib_files, node["project_id"])), "references.bib")
    return await cite_project.cite(node["project_id"], c.user, query, target, title, check=check)


async def _find_work(c: fs.Ctx, node: dict[str, Any], key: str, path: str, package: str = "") -> Work:
    return _pick(await _works(c, node, package), node, key, path)


async def _fetch(c: fs.Ctx, node: dict[str, Any], work: Work, query: str = "") -> dict[str, Any]:
    if not work["entries"]:
        raise fs.err(400, "bad_request", "This PDF has no entry yet", hint="source_edit(action='assign_pdf', to='new')")
    facts = source_list.facts(work["entries"][0])
    if not (query or facts["doi"]):
        raise fs.err(400, "no_doi", "The entry has no DOI or arXiv number to look for a free PDF", hint="action='upload_pdf' takes yours")
    return await router.fetch(node["project_id"], router.FetchReq(q=query or facts["doi"], source_id=work["pdf"]["id"] if work["pdf"] else "", **facts), fs.fake_request(c.user), c.user)


async def _remove(c: fs.Ctx, node: dict[str, Any], work: Work, file: str) -> dict[str, Any]:
    path, entries = _file(node, file), work["entries"]
    if len(entries) > 1 and not path:
        raise fs.err(409, "ambiguous", "Several .bib files have this source", hint="pass file; its PDF stays until the last entry goes", candidates=[_agent_path(node, e["path"]) for e in entries])
    entry = next((e for e in entries if path in ("", e["path"])), None)
    if path and entry is None:
        raise fs.err(404, "not_found", f"{file} does not have this source", candidates=[_agent_path(node, e["path"]) for e in entries])
    pdf = work["pdf"]["id"] if work["pdf"] and len(entries) < 2 else ""
    trash = await sources.remove(node["project_id"], c.user, entry["path"] if entry else "", entry["key"] if entry else "", pdf, work["name"][:500])
    return {"removed": work["name"], "trash_id": trash, "hint": "source_edit(action='restore', id=<trash_id>) brings it back"}


async def _rename(c: fs.Ctx, node: dict[str, Any], work: Work, title: str, key: str) -> dict[str, Any]:
    if not title and not key:
        raise fs.err(400, "bad_request", "title, or to (a new citation key), is needed")
    pid, pdf, out = node["project_id"], work["pdf"], dict[str, Any]()
    if not work["entries"]:
        await asyncio.to_thread(sources.assign, pid, c.user, pdf["id"], pdf["key"], pdf["doi"], title)
        return {"title": title}
    if title:
        free = await asyncio.to_thread(source_list.bib_files, pid)
        for e in [e for e in work["entries"] if e["path"] in free] or work["entries"]:
            await sources.rename(pid, c.user, e["path"], e["key"], title)
        out["title"] = title
    if key := key.removeprefix("@"):
        out |= {"key": key, "changed_texts": (await sources.rekey(pid, c.user, work["entries"][0]["path"], work["entries"][0]["key"], key))["texts"]}
    return out


def _goal(c: fs.Ctx, node: dict[str, Any], to: str) -> tuple[dict[str, Any], str]:
    """The project and the .bib file ("" = its usual one) that `to` names."""
    goal, target = node, to
    if to.startswith("/") and not to.startswith(f"/{node['pname']}/"):
        name, _, target = to.strip("/").partition("/")
        goal = _node(c, "/" + name)
    _need_direct(c, goal)
    return goal, _file(goal, target)


async def _move(c: fs.Ctx, node: dict[str, Any], work: Work, file: str, to: str) -> dict[str, Any]:
    path, entries = _file(node, file), work["entries"]
    goal, target = _goal(c, node, to)
    if len(entries) > 1 and not path:
        raise fs.err(409, "ambiguous", "Several .bib files have this source", hint="pass file", candidates=[_agent_path(node, e["path"]) for e in entries])
    entry = next((e for e in entries if path in ("", e["path"])), None)
    away = goal["project_id"] != node["project_id"]
    if entry is None or not target and not away:
        raise fs.err(400, "bad_request", "A source with an entry, and to (another .bib file or project), are needed")
    if away:
        there = await sources.move_away(node["project_id"], c.user, entry["path"], entry["key"], goal["project_id"], target)
        return {"key": there["key"], "file": _agent_path(goal, there["path"]), "added": there["added"], "trash_id": there["trash_id"]}
    done = await sources.move(node["project_id"], c.user, entry["path"], entry["key"], target)
    return {"key": done["key"], "file": _agent_path(node, done["path"])}


async def _copy(c: fs.Ctx, node: dict[str, Any], work: Work, file: str, to: str) -> dict[str, Any]:
    """to: a .bib file of this project, another project or a .bib file in it, or "" for a second one beside it."""
    if not work["entries"]:
        raise fs.err(400, "bad_request", "This PDF has no entry yet", hint="source_edit(action='assign_pdf', to='new')")
    path = _file(node, file)
    goal, target = _goal(c, node, to)
    entry = next((e for e in work["entries"] if path in ("", e["path"])), work["entries"][0])
    other = goal["project_id"] if goal["project_id"] != node["project_id"] else ""
    done = await sources.copy(node["project_id"], c.user, entry["path"], entry["key"], other, target)
    return {"key": done["key"], "file": _agent_path(goal, done["path"]), "added": done["added"]}


async def _note(c: fs.Ctx, node: dict[str, Any], work: Work, quote: str, note: str, page: int, label: str, quoted: bool, package: str) -> dict[str, Any]:
    pid, pdf = node["project_id"], _pdf(work)
    path, _ = await asyncio.to_thread(sources.pdf_path, pid, c.user, pdf["id"])
    info = await asyncio.to_thread(pdf_text.read, path, page or 1, page)
    for n, text in info["text"].items():
        if at := pdf_text.locate(text, quote):
            mark = router.NewMark(quote=" ".join(quote.split()), note=note, label=label or info["labels"][n - 1][:20] or str(n), spots=[router.Spot(page=n, start=at[0], end=at[1], text=text[at[0]:at[1]])],
                                  quoted=quoted, package_id=package)
            done = await asyncio.to_thread(router.add_mark, pid, pdf["id"], mark, fs.fake_request(c.user), c.user)
            return {"id": done["id"], "page": n, "label": done["label"], "quote": done["quote"], "note": done["note"], **({"proposal": package, "revision": done["package"]["revision"]} if package else {})}
    raise fs.err(404, "not_found", "The PDF does not have this passage", hint="quote words of one page as sources(action='text') shows them")


async def _restore(c: fs.Ctx, node: dict[str, Any], trash_id: str) -> dict[str, Any]:
    con = db.connect()
    try:
        mine = con.execute("SELECT 1 FROM trash_entries WHERE id=? AND project_id=? AND kind='source'", (trash_id, node["project_id"])).fetchone()
    finally:
        con.close()
    done = await sources.restore(c.user, trash_id) if mine else None
    if done is None:
        raise fs.err(404, "not_found", "The trash holds no such source of this project")
    return {"restored": done["name"]}


async def _suggest(c: fs.Ctx, node: dict[str, Any], action: str, source: str, query: str, title: str, file: str, to: str, package: str) -> dict[str, Any]:
    """add, rename and remove as a proposal: they change nothing but texts."""
    from backend import mcp_review

    pid, nodes = node["project_id"], await asyncio.to_thread(_view, c, node, package)
    bibs = await asyncio.to_thread(_bibs, c, nodes)
    out: dict[str, Any] = {}
    new: dict[str, str] = {}  # canonical path -> text
    if action == "add":
        if not query and not title:
            raise fs.err(400, "bad_request", "query (DOI, arXiv ID, ISBN or an id from sources find) or title is needed")
        target = bib_append.bib_path(_file(node, file) or next(iter(await asyncio.to_thread(source_list.bib_files, pid)), "") or next(iter(bibs), "references.bib"))
        key, path, entry = (await cite_project.plan(pid, query, target, title))({p: t.encode() for p, t in bibs.items()})
        out = {"key": key, "cite": _cite(key), "file": _agent_path(node, path), "added": entry is not None}
        if entry is None:
            return out
        old = bibs.get(target, "")
        new[_agent_path(node, target)] = old + bib_append.tail(old, entry)
    else:
        work = await _find_work(c, node, source, file, package)
        entries = [e for e in work["entries"] if _file(node, file) in ("", e["path"])]
        if not entries:
            raise fs.err(400, "bad_request", "This PDF has no entry yet", hint="removing or renaming it needs a key with direct editing")
        if action == "remove":
            if len(entries) > 1:
                raise fs.err(409, "ambiguous", "Several .bib files have this source", hint="pass file", candidates=[_agent_path(node, e["path"]) for e in entries])
            cut = zotero_bib.cut_entry(bibs[entries[0]["path"]], entries[0]["key"])
            if cut is None:
                raise fs.err(404, "not_found", "Entry not found")
            new[_agent_path(node, entries[0]["path"])] = cut[0]
            out = {"removed": work["name"]}
        else:
            if not title and not to:
                raise fs.err(400, "bad_request", "title, or to (a new citation key), is needed")
            if title:
                for e in entries:
                    bibs[e["path"]] = zotero_bib.set_field(bibs[e["path"]], e["key"], "title", title) or bibs[e["path"]]
                    new[_agent_path(node, e["path"])] = bibs[e["path"]]
                out["title"] = title
            if key := to.removeprefix("@"):
                if work["pdf"] and not source_list.facts(entries[0])["doi"]:
                    raise fs.err(409, "conflict", "Without a DOI its PDF would not follow a proposed new key", hint="a key with direct editing can change it")
                texts = bibs | {n["name"]: fs.text_of(c, n) for n in nodes.values() if n["kind"] == "file" and n["name"].lower().endswith(".typ")}
                docs = {p: fs.text_of(c, n) for p, n in nodes.items() if n["kind"] == "doc"}
                files, named, _ = sources.rekeyed(texts, docs, set(), entries[0]["path"], entries[0]["key"], key)
                new |= {_agent_path(node, p): t for p, t in (files | named).items()}
                out["key"] = key
    ops = [{"op": "write", "path": p, "data": t.encode(), "text": True} for p, t in new.items()]
    return {**out, **await mcp_review.propose(c, pid, ops, "" if package else f"{action.capitalize()} {out.get('key') or work['name']}"[:100], package)}


async def change(c: fs.Ctx, base: str, project: str, action: str, source: str, query: str, title: str, file: str, to: str,
                 quote: str, note: str, page: int, label: str, id: str, quoted: bool = False, package: str = "") -> dict[str, Any]:
    from backend.mcp_render import _link
    from backend.routers import transfer

    node = _node(c, project)
    pid, req = node["project_id"], fs.fake_request(c.user)
    if action in ("edit_note", "delete_note", "accept_note"):  # like comments: whoever may read the project may write notes
        home = await asyncio.to_thread(sources.mark_home, pid, c.user, id)
        if home is None:
            raise fs.err(404, "not_found", "No such note")
        owner = home[0]
        if action == "accept_note":
            fs.need_write(node)
            if c.mode != "direct":
                raise fs.err(403, "forbidden", "Requires direct editing rights")
            done = await asyncio.to_thread(router.accept_mark, pid, owner, id, req, c.user)
            return {"id": id, "package": home[1], "revision": done["package"]["revision"], "open": done["package"]["open"]}
        if action == "delete_note":
            return await asyncio.to_thread(router.delete_mark, pid, owner, id, req, c.user)
        done = await asyncio.to_thread(router.update_mark, pid, owner, id, router.MarkChange(note=note), req, c.user)
        return {"id": id, "note": done["note"]}
    if action == "status":  # one's own, so it needs no right to write
        work = await _find_work(c, node, source, file, package)
        if to not in ("", *sources.READING) or not work["entries"]:
            raise fs.err(400, "bad_request", "A source with an entry, and to = todo, reading, done, skip or empty, are needed")
        for key in {e["key"] for e in work["entries"]}:
            await asyncio.to_thread(sources.set_reading, pid, c.user, key, to)
        return {"source": work["entries"][0]["key"], "status": to}
    if action == "note":
        return await _note(c, node, await _find_work(c, node, source, file, package), quote, note, page, label, quoted, package)
    if action in ("add", "rename", "remove") and (package or fs._proposing(c, {**node, "kind": "doc"})):
        return await _suggest(c, node, action, source, query, title, file, to, package)
    if package:
        raise fs.err(400, "bad_request", "In a proposal: add, rename, remove, note", hint="PDFs, moves and copies change live; leave out package")
    if action == "copy":  # only its goal must be writable
        return await _copy(c, node, await _find_work(c, node, source, file), file, to)
    _need_direct(c, node)
    if action == "restore":
        return await _restore(c, node, id)
    if action == "add":
        done = await _add(c, node, query, title, file)
        out = {"key": done["key"], "cite": _cite(done["key"]), "file": _agent_path(node, done["bib_path"]), "added": done["added"], "pdf": "none"}
        work = await _find_work(c, node, done["key"], done["bib_path"])
        if work["pdf"]:
            out["pdf"] = work["pdf"]["id"]
        elif query and source_list.facts(work["entries"][0])["doi"]:
            try:
                out["pdf"] = (await _fetch(c, node, work, query))["id"]
            except HTTPException as e:  # the entry is there; most papers have no free copy
                out["pdf"] = "none: " + str(e.detail.get("message") if isinstance(e.detail, dict) else e.detail)
        return out
    if action == "upload_pdf":
        want: dict[str, Any] = {"project_id": pid, "project": node["path"], "source_id": "", "facts": None, "query": query, "title": title, "file": file}
        if source:
            work = await _find_work(c, node, source, file)
            want["source_id"] = work["pdf"]["id"] if work["pdf"] else ""
            want["facts"] = source_list.facts(work["entries"][0]) if work["entries"] else {k: work["pdf"][k] for k in ("key", "doi", "title")}
        url = _link(base, transfer.offer_source(c, want))
        return {"url": url, "expires_in": int(transfer.TTL), "max_bytes": sources.max_bytes(), "replaces": bool(want["source_id"]),
                "hint": f"curl -sS -T <local-file> '{url}'  (one use)" + ("" if source else "; writes a new entry, with the DOI printed in the PDF when query and title are empty")}
    work = await _find_work(c, node, source, file)
    if action == "get_pdf":
        return {"pdf": (await _fetch(c, node, work, query))["id"], "replaced": bool(work["pdf"])}
    if action == "rename":
        return await _rename(c, node, work, title, to)
    if action == "move":
        return await _move(c, node, work, file, to)
    if action == "remove":
        return await _remove(c, node, work, file)
    pdf = _pdf(work)
    if action == "remove_pdf":
        trash = await sources.remove(pid, c.user, "", "", pdf["id"], work["name"][:500])
        return {"removed": work["name"] + " (PDF)", "trash_id": trash, "hint": "source_edit(action='restore', id=<trash_id>) brings it back"}
    # assign_pdf
    if to == "new":
        done = await _add(c, node, query or pdf["doi"], title or pdf["title"] or "PDF", file)
        to, file = done["key"], done["bib_path"]
    target = await _find_work(c, node, to, file)
    if not target["entries"]:
        raise fs.err(400, "bad_request", "to must be a source with an entry, or 'new'")
    await asyncio.to_thread(sources.assign, pid, c.user, pdf["id"], *source_list.facts(target["entries"][0]).values())
    return {"pdf": pdf["id"], "source": target["entries"][0]["key"]}


async def receive(c: fs.Ctx, want: dict[str, Any], chunks: AsyncIterator[bytes], check: Callable[[], None]) -> dict[str, Any]:
    """The PDF behind an upload_pdf link. `check` refuses a key that ended while the PDF arrived or its work was looked up."""
    pid = want["project_id"]
    node = _node(c, want["project"])
    _need_direct(c, node)
    tmp = await sources.store_stream(pid, chunks)
    try:
        check()
        facts, source_id = want["facts"], want["source_id"]
        if facts is None:
            query, title = want["query"], want["title"]
            if not query:
                try:
                    info = await asyncio.to_thread(pdf_text.read, tmp, 1, 2)
                except HTTPException:
                    info = {"meta": "", "text": {}, "title": ""}
                query = "" if title else pdf_text.find_doi(info["meta"]) or pdf_text.find_doi("\n".join(info["text"].values()))
                title = title or info["title"]
            done = await _add(c, node, query, title or "PDF", want["file"], check)
            work = await _find_work(c, node, done["key"], done["bib_path"])
            if work["pdf"]:
                raise fs.err(409, "exists", f"@{done['key']} is this work and has a PDF", hint="upload_pdf with source=<key> replaces it, or pass title for a new source")
            facts = source_list.facts(work["entries"][0])
        saved = await asyncio.to_thread(sources.adopt, pid, c.user, tmp, facts["key"], facts["doi"], facts["title"], source_id)
        return {"pdf": saved["id"], "key": saved["key"], "title": saved["title"], "size_bytes": saved["size"]}
    finally:
        tmp.unlink(missing_ok=True)
