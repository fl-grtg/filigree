"""Add a looked-up reference to a project .bib, unless the project already has the work."""
from __future__ import annotations

import asyncio
import re
from itertools import count
from string import ascii_lowercase
from typing import Any

from fastapi import HTTPException

from backend import db
from backend.services import (
    bib_append,
    bib_check,
    cite_entry,
    cite_lookup,
    project_files,
    projects,
    sources,
    zotero,
    zotero_bib,
)

_BOOK = re.compile(r"(?:mv)?(?:book|collection|proceedings|reference|manual)")


def _arxiv(fields: dict[str, str]) -> str:
    """arXiv ID without version and subject class, from the DOI arXiv registers for every paper or the eprint field."""
    kind = fields.get("eprinttype") or fields.get("archiveprefix") or ""
    m = re.fullmatch(r"10\.48550/arxiv\.(.+)", zotero._norm_doi(fields.get("doi", "")))
    ident = m.group(1) if m else fields.get("eprint", "") if not kind or "arxiv" in kind.lower() else ""
    ident = re.sub(r"^arxiv:|v\d+$", "", ident.strip().lower())
    return re.sub(r"\.[a-z]{2}(?=/)", "", ident)


def _isbns(value: str) -> set[str]:
    """Without the check digit, so ISBN-10 and ISBN-13 of one book match."""
    found = (x.replace("-", "").upper() for x in re.split(r"[,;\s]+", value))
    return {x[:12] if len(x) == 13 else "978" + x[:9] for x in found if re.fullmatch(r"97[89][0-9]{10}|[0-9]{9}[0-9X]", x)}


def same_work(entry: dict[str, Any], found: dict[str, Any]) -> bool:
    """As citeSameEntry in web/js/features/cite-lookup.js, which decides what the user sees before adding."""
    if zotero.same_entry(entry, found):
        return True
    mine, theirs = zotero_bib.plain(entry), zotero_bib.plain(found)
    if (paper := _arxiv(mine)) and paper == _arxiv(theirs):
        return True
    if found["type"] not in ("book", "collection", "proceedings") or not _BOOK.fullmatch(entry["type"]):
        return False  # a chapter carries the ISBN of its book
    return bool(_isbns(mine.get("isbn", "")) & _isbns(theirs.get("isbn", "")))


def _title(entry: dict[str, Any]) -> str:
    return re.sub(r"[\W_]+", "", zotero_bib.plain(entry).get("title", "")).lower()


def _yaml_names(text: str) -> set[str]:
    """Every name before a colon. More than the citation keys, but an unused key is free to skip and no parser is needed."""
    return {m[1].lower() for m in re.finditer(r"""(?:^|[{,])[ \t]*['"]?([^\s:#'"{},]+)['"]?[ \t]*:""", text, re.MULTILINE)}


def free_key(base: str, taken: set[str]) -> str:
    """lecun2015, then lecun2015a, lecun2015b, ... as citeFreeKey in the browser."""
    names = [base, *(base + c for c in ascii_lowercase)]
    return next((k for k in names if k.lower() not in taken), "") or next(k for n in count(2) if (k := f"{base}-{n}").lower() not in taken)


async def _find(q: str, title: str) -> tuple[dict[str, Any], bool]:
    """The work, and whether a catalogue knows it. With a title there is always one."""
    if not q:
        return cite_entry.from_title(title), False
    try:
        return await cite_lookup.lookup(q), True
    except HTTPException as e:
        if not title:
            raise
        lost = isinstance(e.detail, dict) and e.detail.get("code") in ("invalid", "not_found")  # misread from the PDF
        return cite_entry.from_title(title, "" if lost else q), False


async def cite(project_id: str, user: str, q: str, path: str, title: str = "", key: str = "") -> dict[str, Any]:
    target = bib_append.bib_path(path)
    return await bib_append.add_entry(project_id, user, target, await plan(project_id, q, target, title, key))


async def plan(project_id: str, q: str, target: str, title: str = "", wanted: str = "") -> bib_append.Pick:
    """wanted: the key of an entry made from the title; refused when it is taken, as the user chose it."""
    found, known = await _find(q, title)
    used = set() if known else await asyncio.to_thread(sources.keys, project_id)
    return _picker(found, known, target, used, wanted)


async def add(project_id: str, user: str, found: dict[str, Any], path: str) -> dict[str, Any]:
    """An entry from the reference manager of a member."""
    target = bib_append.bib_path(path)
    return await bib_append.add_entry(project_id, user, target, _picker(found, True, target))


def _picker(found: dict[str, Any], known: bool, target: str, used: set[str] | frozenset[str] = frozenset(), wanted: str = "") -> bib_append.Pick:
    parsed = zotero_bib.parse(found["biblatex"])[0]

    def pick(files: dict[str, bytes]) -> tuple[str, str, str | None]:
        taken = set(used)
        for name, raw in sorted(files.items(), key=lambda f: f[0] != target):  # an entry in the chosen file wins
            text = raw.decode("utf-8", errors="replace")
            if not name.lower().endswith(".bib"):
                taken |= _yaml_names(text)
                continue
            for entry in zotero_bib.parse(text):
                if entry["key"]:
                    if known and same_work(entry, parsed):  # one title says too little
                        return entry["key"], name, None
                    taken.add(entry["key"].lower())
        if wanted and not known and wanted.lower() in taken:
            raise HTTPException(409, {"code": "key_used", "message": f"{wanted} is already used in this project"})
        key = wanted if wanted and not known else free_key(found["key"], taken)
        return key, target, found["biblatex"].replace("{" + found["key"] + ",", "{" + key + ",", 1)

    return pick


async def paste(project_id: str, user: str, text: str, path: str) -> dict[str, Any]:
    """Every entry of a BibTeX text the project does not have yet, under free keys. `keys`: of all of them, in order."""
    target = bib_append.bib_path(path)
    text = text.removeprefix("\ufeff")
    if re.search(r"^\s*@string\s*[{(]", text, re.IGNORECASE | re.MULTILINE):
        raise HTTPException(400, {"code": "bib_macros", "message": "This BibTeX uses @string shortcuts: add it as its own .bib file"})
    if wrong := await asyncio.to_thread(bib_check.problem, text.encode("utf-8")):
        raise HTTPException(400, {"code": "bib_invalid", "message": wrong})
    pasted = [(e, cut[1].strip()) for e in zotero_bib.parse(text) if e["key"] and (cut := zotero_bib.cut_entry(text, e["key"]))]
    if not pasted:
        raise HTTPException(400, {"code": "bib_invalid", "message": "There is no entry in it"})
    keys: list[str] = []

    def pick(files: dict[str, bytes]) -> tuple[str, str, str | None]:
        keys.clear()
        have: list[tuple[dict[str, Any], str]] = []
        taken, fresh, first = set[str](), list[str](), ""
        for name, raw in sorted(files.items(), key=lambda f: f[0] != target):
            old = raw.decode("utf-8", errors="replace")
            if name.lower().endswith(".bib"):
                have += [(e, name) for e in zotero_bib.parse(old) if e["key"]]
            else:
                taken |= _yaml_names(old)
        taken |= {e["key"].lower() for e, _ in have}
        for entry, raw_text in pasted:
            twin = next(((e, name) for e, name in have if same_work(e, entry)), None)
            if twin:
                keys.append(twin[0]["key"])
                first = first or twin[1]
                continue
            key = free_key(entry["key"], taken)
            taken.add(key.lower())
            keys.append(key)
            fresh.append(zotero_bib.set_key(raw_text, entry["key"], key))
            have.append(({**entry, "key": key}, target))
        return keys[0], target if fresh else first, "\n\n".join(fresh) or None

    return {**await bib_append.add_entry(project_id, user, target, pick), "keys": keys}


async def copy(project_id: str, user: str, source: str, key: str, path: str, to_project: str = "", *, again: bool = False) -> dict[str, Any]:
    """The entry `key` of the .bib file `source` in `path` too: one document cannot read two files that share a key.
    to_project: into another project, unless that has the work. again: a second one under a free key."""
    target, away = bib_append.bib_path(path), bool(to_project) and to_project != project_id
    into = to_project or project_id

    def read() -> str:
        con = db.connect()
        try:
            projects.require(con, project_id, user)
            return project_files.texts(con, project_id, (".bib",)).get(source, "")
        finally:
            con.close()

    text = await asyncio.to_thread(read)
    held = await asyncio.to_thread(sources.keys, into) if away or again else set[str]()

    def pick(files: dict[str, bytes]) -> tuple[str, str, str | None]:
        own = text if away else files.get(source, b"").decode("utf-8", errors="replace")
        cut, macros = zotero_bib.cut_entry(own, key), set[str]()
        found = next((e for e in zotero_bib.parse(own, macro_keys=macros) if e["key"] == key), None)
        if cut is None or found is None:
            raise HTTPException(404, "Entry not found")
        if key in macros:
            raise HTTPException(409, f"@{key} uses an @string of {source}: copy it by hand")
        taken = set(held)
        for name, raw in sorted(files.items(), key=lambda f: f[0] != target):
            if name != target and not (away or again):
                continue
            old = raw.decode("utf-8", errors="replace")
            if not name.lower().endswith(".bib"):
                taken |= _yaml_names(old)
                continue
            for entry in zotero_bib.parse(old):
                if entry["key"] and not again and (same_work(entry, found) or entry["key"] == key and _title(entry) == _title(found)):
                    return entry["key"], name, None
                taken.add(entry["key"].lower())
        new = free_key(key, taken)
        return new, target, zotero_bib.set_key(cut[1].strip(), key, new)

    return await bib_append.add_entry(into, user, target, pick)
