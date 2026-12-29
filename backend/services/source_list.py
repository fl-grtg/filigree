"""The sources of a project as one list: the entries of all .bib files, their PDFs and notes.

The same work in several .bib files is one source. Mirrors srcGroups and matchSourcePdfs in web/js/features/source-files.js.
"""
from __future__ import annotations

import re
from typing import Any

from backend import db
from backend.services import cite_project, project_files, projects, sources, zotero, zotero_bib


def _norm(title: str) -> str:
    return re.sub(r"[\W_]+", "", title).lower()


def _entries(texts: dict[str, str]) -> list[dict[str, Any]]:
    out = []
    for path in sorted(texts):
        for raw in zotero_bib.parse(texts[path]):
            if not raw["key"]:
                continue
            f = zotero_bib.plain(raw)
            arxiv = cite_project._arxiv(f)
            year = re.search(r"\d{4}", f.get("year") or f.get("date") or "")
            out.append({"key": raw["key"], "path": path, "type": raw["type"], "title": f.get("title", ""), "author": f.get("author") or f.get("editor") or "",
                        "year": year[0] if year else "", "doi": zotero._norm_doi(f.get("doi", "")), "arxiv": arxiv,
                        "tags": [tag for part in re.split(r"[,;]", f.get("keywords", "")) if (tag := " ".join(part.split()))]})
    return out


def facts(entry: dict[str, Any]) -> dict[str, str]:
    """What a PDF remembers of its entry."""
    return {"key": entry["key"], "doi": entry["doi"] or (f"10.48550/arXiv.{entry['arxiv']}" if entry["arxiv"] else ""), "title": entry["title"][:500]}


def _groups(entries: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    groups: list[list[dict[str, Any]]] = []
    known: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        title = _norm(e["title"])
        names = [n for n in (e["doi"] and "doi:" + e["doi"], e["arxiv"] and "arxiv:" + e["arxiv"], title and f"key:{e['key']}|{title}") if n]

        def fits(group: list[dict[str, Any]], e: dict[str, Any] = e) -> bool:
            return not any(x["path"] == e["path"] or e["doi"] and x["doi"] and x["doi"] != e["doi"] and not (e["arxiv"] and e["arxiv"] == x["arxiv"]) for x in group)

        group = next((known[n] for n in names if n in known and fits(known[n])), None)
        if group is None:
            groups.append(group := [])
        group.append(e)
        for n in names:
            known.setdefault(n, group)
    return groups


def _match(entries: list[dict[str, Any]], groups: list[list[dict[str, Any]]], pdfs: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """(path, key) -> PDF: by citation key, then by DOI; the other files of a work share it."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    used, keys = set(), {e["key"] for e in entries}

    def take(e: dict[str, Any] | None, p: dict[str, Any]) -> None:
        if e:
            out[e["path"], e["key"]] = p
            used.add(p["id"])

    for p in pdfs:
        doi = zotero._norm_doi(p["doi"])
        same = [e for e in entries if p["key"] and e["key"] == p["key"]]
        take(next((e for e in same if doi and facts(e)["doi"].lower() == doi), None) or next((e for e in same if p["title"] and _norm(e["title"]) == _norm(p["title"])), None)
             or (same[0] if same else None), p)
    for p in pdfs:
        doi = zotero._norm_doi(p["doi"])
        if p["id"] not in used and p["key"] not in keys and doi:
            take(next((e for e in entries if (e["path"], e["key"]) not in out and facts(e)["doi"].lower() == doi), None), p)
    for group in groups:
        shared = next((out[e["path"], e["key"]] for e in group if (e["path"], e["key"]) in out), None)
        if shared:
            for e in group:
                out.setdefault((e["path"], e["key"]), shared)
    return out


def bib_files(project_id: str) -> list[str]:
    """Where a new entry may go, the file most documents read first. A mirror of a Zotero library takes none."""
    con = db.connect()
    try:
        linked = {r[0] for r in con.execute("SELECT path FROM zotero_links WHERE project_id=?", (project_id,))}
        paths = [r[0] for r in con.execute("SELECT path FROM project_files WHERE project_id=? ORDER BY path", (project_id,)) if r[0].lower().endswith(".bib") and r[0] not in linked]
        texts = [project_files.doc_text(d["id"], d["content"] or "") for d in con.execute("SELECT id,content FROM docs WHERE project_id=? AND trashed=0", (project_id,))]
    finally:
        con.close()
    return sorted(paths, key=lambda p: -sum(p.rsplit("/", 1)[-1] in t for t in texts))


def works(project_id: str, user: str, package: str = "", bibs: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """package: with its highlights; bibs: the .bib files as they are there. [{entries, pdf, name, reading}]: pdf with its marks or None; entries is empty for a PDF that belongs to none."""
    con = db.connect()
    try:
        projects.require(con, project_id, user)
        texts = project_files.texts(con, project_id, (".bib",)) if bibs is None else bibs
    finally:
        con.close()
    held = sources.list_all(project_id, user, package)
    for s in held["sources"]:
        s["marks"] = [m for m in s["marks"] if sources.shown(m)]
    entries = _entries(texts)
    groups = _groups(entries)
    pdfs = _match(entries, groups, held["sources"])
    out: list[dict[str, Any]] = []
    for group in groups:  # two entries of one work may each have a PDF of their own: both stay visible
        parts: dict[str, dict[str, Any]] = {}
        for e in group:
            pdf = pdfs.get((e["path"], e["key"]))
            parts.setdefault(pdf["id"] if pdf else "", {"entries": [], "pdf": pdf, "name": e["title"] or "@" + e["key"]})["entries"].append(e)
        out += parts.values()
    for w in out:
        w["reading"] = next((held["reading"][e["key"]] for e in w["entries"] if e["key"] in held["reading"]), "")
    used = {p["id"] for p in pdfs.values()}
    out += [{"entries": [], "pdf": p, "name": p["title"] or "PDF", "reading": ""} for p in held["sources"] if p["id"] not in used]
    return sorted(out, key=lambda w: w["name"].lower())
