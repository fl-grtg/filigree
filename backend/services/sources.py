"""PDFs that belong to the sources of a project, with the highlights and notes its members make in them.

The .bib files stay the only list of sources: a PDF only remembers the citation key and DOI of its entry.
The files live in <files>/<project>/.sources/, a hidden folder no project path can name, so versions, ZIPs, Git and
exports (which read the project_files table) never see them, while whatever removes the project tree removes them too.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
import sqlite3
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from backend import config, db, deps, sync
from backend.services import cite_lookup, project_files, projects, quota, source_fetch, trash, zotero_bib
from backend.services.docfiles import store
from backend.services.sidebar import notify_sidebar

FOLDER = ".sources"
MAX_SOURCES = 2000  # per project
MAX_MARKS = 3000  # per project: they all travel with the list
MAX_MARK_TEXT = 20_000  # characters of one highlight: its quote and the same text by page
KEEP_UNKNOWN = 30 * 86400  # seconds: with an older database restored, the PDFs it does not know may still be wanted
ORPHAN = ".orphan"
READING = ("todo", "reading", "done", "skip")


def max_bytes() -> int:
    return config.load().MAX_SOURCE_PDF_BYTES


def _name(source_id: str, version: str) -> str:
    return f"{FOLDER}/{source_id}.{version}.pdf"


def _wake(con: sqlite3.Connection, project_id: str) -> None:
    rows = con.execute("SELECT owner FROM projects WHERE id=? UNION SELECT username FROM project_members WHERE project_id=?", (project_id, project_id))
    for row in rows.fetchall():
        notify_sidebar(row[0])


def _get(con: sqlite3.Connection, project_id: str, source_id: str) -> sqlite3.Row:
    row = con.execute("SELECT * FROM sources WHERE id=? AND project_id=? AND removed_at=''", (source_id, project_id)).fetchone()
    if not row:
        raise HTTPException(404, "PDF not found")
    return row


def _owner(con: sqlite3.Connection, project_id: str) -> str:
    return str(con.execute("SELECT owner FROM projects WHERE id=?", (project_id,)).fetchone()[0])


def _payload(row: sqlite3.Row) -> dict[str, Any]:
    return {k: row[k] for k in ("id", "key", "doi", "title", "size", "version", "added_by", "created_at")}


def list_all(project_id: str, user: str, package: str = "") -> dict[str, Any]:
    """package: with the highlights that this proposal adds."""
    con = db.connect()
    try:
        projects.require(con, project_id, user)
        rows = con.execute("SELECT * FROM sources WHERE project_id=? AND removed_at='' ORDER BY key, created_at", (project_id,)).fetchall()
        marks: dict[str, list[dict[str, Any]]] = {}
        found = con.execute("SELECT m.* FROM source_marks m JOIN sources s ON s.id=m.source_id WHERE s.project_id=? AND s.removed_at='' AND m.package_id IN ('',?) ORDER BY m.page, m.created_at", (project_id, package)).fetchall()
        texts = _quoting(con, project_id) if any(r["quoted"] for r in found) else {}
        for r in found:
            marks.setdefault(r["source_id"], []).append(_mark(r, [place for place, text in texts.items() if r["quoted"] and _holds(text, r["quote"])]))
        return {"sources": [{**_payload(r), "marks": marks.get(r["id"], [])} for r in rows], "max_bytes": max_bytes(),
                "reading": dict(con.execute("SELECT key, state FROM source_reading WHERE project_id=? AND username=?", (project_id, user)).fetchall())}
    finally:
        con.close()


def set_reading(project_id: str, user: str, key: str, state: str) -> None:
    """How far `user` is with the source `key`; "" forgets it."""
    with db.tx() as con:
        projects.require(con, project_id, user)
        if state:
            con.execute("INSERT INTO source_reading (project_id,username,key,state) VALUES (?,?,?,?) ON CONFLICT(project_id,username,key) DO UPDATE SET state=excluded.state",
                        (project_id, user, key, state))
        else:
            con.execute("DELETE FROM source_reading WHERE project_id=? AND username=? AND key=?", (project_id, user, key))
    notify_sidebar(user)


def keys(project_id: str) -> set[str]:
    """In lower case, of every PDF: a new entry must not take over one whose own entry is gone."""
    con = db.connect()
    try:
        return {r[0].lower() for r in con.execute("SELECT key FROM sources WHERE project_id=? AND key<>''", (project_id,))}
    finally:
        con.close()


def require_edit(project_id: str, user: str) -> None:
    con = db.connect()
    try:
        projects.require(con, project_id, user, edit=True, note=False)
    finally:
        con.close()


def new_tmp(project_id: str) -> Path:
    tmp = store.tmp_path(project_id, f"{FOLDER}/new.pdf")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    return tmp


async def store_stream(project_id: str, chunks: AsyncIterator[bytes]) -> Path:
    """An upload in a temporary file, checked for size and kind. The caller deletes it."""
    limit, size, head = max_bytes(), 0, b""
    tmp = await asyncio.to_thread(new_tmp, project_id)
    try:
        with open(tmp, "wb") as out:  # to disk piece by piece: 50 MB per upload would not fit a small server's memory
            async for chunk in chunks:
                size += len(chunk)
                if size > limit:
                    raise cite_lookup._error(413, "too_large", "The PDF is too large")
                head += chunk[:source_fetch.PDF_MAGIC_IN] if len(head) < source_fetch.PDF_MAGIC_IN else b""
                await asyncio.to_thread(out.write, chunk)
        if not source_fetch.is_pdf(head):
            raise cite_lookup._error(400, "not_pdf", "This file is not a PDF")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def adopt(project_id: str, user: str, tmp: Path, key: str, doi: str, title: str, source_id: str = "") -> dict[str, Any]:
    """Turn a complete, checked PDF in tmp into the PDF of the entry `key`, replacing source_id or else the one the key had.
    The highlights stay: they find their text again."""
    size, version, old = tmp.stat().st_size, secrets.token_hex(6), None
    with db.tx() as con:
        projects.require(con, project_id, user, edit=True, note=False)
        owner = _owner(con, project_id)
        same = con.execute("SELECT * FROM sources WHERE project_id=? AND key=? AND removed_at=''", (project_id, key)).fetchone() if key else None
        old = _get(con, project_id, source_id) if source_id else same
        if old and same and same["id"] != old["id"]:
            raise HTTPException(409, "This entry already has a PDF")
        if same and not source_id and same["doi"].lower() != doi.lower():  # two .bib files may use one key for different works
            raise HTTPException(409, {"code": "key_taken", "key": key, "message": "Another entry with this key has a PDF"})
        if not old and con.execute("SELECT COUNT(*) FROM sources WHERE project_id=?", (project_id,)).fetchone()[0] >= MAX_SOURCES:
            raise HTTPException(409, "Too many PDFs in this project")
        quota.check_quota(owner, size - (old["size"] if old else 0), con)
        source_id = old["id"] if old else db.new_id("s_")
        con.execute("INSERT INTO sources (id,project_id,key,doi,title,size,version,added_by,created_at) VALUES (?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(id) DO UPDATE SET key=excluded.key, doi=excluded.doi, title=excluded.title, size=excluded.size, version=excluded.version, "
                    "added_by=excluded.added_by, created_at=excluded.created_at",
                    (source_id, project_id, key, doi, title, size, version, user, db.now_iso()))
        store.publish(tmp, project_id, _name(source_id, version))
        result = _payload(_get(con, project_id, source_id))
        _wake(con, project_id)
    if old:
        store.delete(project_id, _name(old["id"], old["version"]))
    quota.invalidate_quota_cache(owner)
    return result


def assign(project_id: str, user: str, source_id: str, key: str, doi: str, title: str) -> dict[str, Any]:
    """Hand a PDF to another entry, for example after its key was renamed."""
    with db.tx() as con:
        projects.require(con, project_id, user, edit=True, note=False)
        _get(con, project_id, source_id)
        if key and con.execute("SELECT 1 FROM sources WHERE project_id=? AND key=? AND id<>? AND removed_at=''", (project_id, key, source_id)).fetchone():
            raise HTTPException(409, "This entry already has a PDF")
        con.execute("UPDATE sources SET key=?, doi=?, title=? WHERE id=?", (key, doi, title, source_id))
        _wake(con, project_id)
        return _payload(_get(con, project_id, source_id))


async def rename(project_id: str, user: str, path: str, key: str, name: str) -> None:
    """Give the entry `key` of the .bib file `path` another title."""
    def check() -> None:
        con = db.connect()
        try:
            projects.require(con, project_id, user, edit=True)
            _require_bib(con, project_id, path, mirror=True)
        finally:
            con.close()

    await asyncio.to_thread(check)

    def named(text: str) -> str:
        new = zotero_bib.set_field(text, key, "title", name)
        if new is None:
            raise HTTPException(404, "Entry not found")
        return new

    await sync.edit_doc(f"{sync.FILE_ROOM}{project_id}/{path}", named)
    await asyncio.to_thread(_titled, project_id, key, name)
    projects.notify(project_id)


async def change(project_id: str, user: str, path: str, key: str, names: list[str], value: str, kind: str, was: str | None = None) -> None:
    """Set a field of the entry `key` of the .bib file `path`, or its type (kind). names: what the field may be called; the entry's own word for it stays.
    was: what the field says as far as the caller knows; 409 if somebody has changed it since."""
    if names and (len(value) != len(value.strip()) or "\n" in value or zotero_bib.unbalanced(value)):
        raise HTTPException(400, "This is not a BibTeX value")

    def check() -> None:
        con = db.connect()
        try:
            projects.require(con, project_id, user, edit=True)
            _require_bib(con, project_id, path, mirror=True)
        finally:
            con.close()

    def changed(text: str) -> str:
        entry = next((e for e in zotero_bib.parse(text, allow_macros=True) if e["key"] == key), None)
        name = next((n for n in names if entry and n.lower() in entry["fields"]), names[0] if names else "")
        if entry and names and was is not None:
            same = {n.lower() for n in names}
            same |= {"year", "date"} if same & {"year", "date"} else set()
            plain = [re.sub(r"[{}\s]", "", str(entry["fields"].get(n, ""))) for n in sorted(same, reverse=True)]  # year before date, as the check reads them
            if next((v for v in plain if v), "") != re.sub(r"[{}\s]", "", was):
                raise HTTPException(409, {"code": "field_changed", "message": "This field has changed"})
        new = zotero_bib.set_type(text, key, kind) if kind else zotero_bib.set_field(text, key, name, value, raw=True)
        if entry is None or new is None:
            raise HTTPException(404, "Entry not found")
        return new

    await asyncio.to_thread(check)
    await sync.edit_doc(f"{sync.FILE_ROOM}{project_id}/{path}", changed)
    projects.notify(project_id)


def _cites(text: str, key: str, new: str) -> str:
    """The Typst text with every citation of `key` naming `new`."""
    k = re.escape(key)
    text = re.sub(rf"(?<![\w:.@-])@{k}(?!(?:[\w-]|[:.]+[\w-]))", lambda m: "@" + new, text)
    text = re.sub(rf"((?:\b(?:cite\w*|ref)\((?:[^()]|\([^()]*\))*?|key:\s*)<){k}>", lambda m: m[1] + new + ">", text)
    return re.sub(rf"(\blabel\(\s*){re.escape(json.dumps(key, ensure_ascii=False))}", lambda m: m[1] + json.dumps(new, ensure_ascii=False), text)


def rekeyed(texts: dict[str, str], docs: dict[str, str], linked: set[str], path: str, key: str, new: str) -> tuple[dict[str, str], dict[str, str], set[str]]:
    """The .bib files and .typ files (by path) and the documents (by id) whose text changes when the work `key` of `path` is called `new`; and its .bib files."""
    from backend.services import cite_project  # imports this module

    if not re.fullmatch(r"\w(?:[\w:.-]*[\w-])?", new):
        raise HTTPException(400, {"code": "bad_key", "message": "A key has only letters, digits and _ : . -"})
    entries = [(p, e) for p, text in texts.items() if p.lower().endswith(".bib") for e in zotero_bib.parse(text) if e["key"]]
    own = next((e for p, e in entries if p == path and e["key"] == key), None)
    if own is None:
        raise HTTPException(404, "Entry not found")
    if any(e["key"].lower() == new.lower() != key.lower() for _, e in entries) or any(f"<{new}>" in t for t in [*docs.values(), *texts.values()]):
        raise HTTPException(409, {"code": "key_used", "message": f"{new} is already used in this project"})
    twins = [p for p, e in entries if e["key"] == key]
    if len(twins) > len(set(twins)) or any(e["key"] == key and p != path and not cite_project.same_work(e, own) and e["fields"] != own["fields"] for p, e in entries):
        raise HTTPException(409, {"code": "key_twice", "message": f"Two works use the key {key}"})
    if linked & set(twins):
        raise HTTPException(409, "This file follows a Zotero library. Change the key there.")
    files = {p: _cites(t, key, new) if not p.lower().endswith(".bib") else zotero_bib.set_key(t, key, new) if p in twins else t for p, t in texts.items()}
    named = {i: _cites(t, key, new) for i, t in docs.items()}
    return {p: t for p, t in files.items() if t != texts[p]}, {i: t for i, t in named.items() if t != docs[i]}, set(twins)


async def rekey(project_id: str, user: str, path: str, key: str, new: str) -> dict[str, int]:
    """Give a work another citation key, in every .bib that has it and in every text that cites it, or not at all."""
    from backend.routers.change_packages import _broadcast
    from backend.services import change_packages  # imports this module

    def change() -> tuple[list[Any], dict[str, int]]:
        con = db.connect()
        try:
            projects.require(con, project_id, user, edit=True, note=False)
            _require_bib(con, project_id, path)
            texts = project_files.texts(con, project_id, (".typ", ".bib"))
            docs = {d["id"]: project_files.doc_text(d["id"], d["content"] or "") for d in con.execute("SELECT id,content FROM docs WHERE project_id=? AND trashed=0", (project_id,))}
            linked = {r[0] for r in con.execute("SELECT path FROM zotero_links WHERE project_id=?", (project_id,))}
        finally:
            con.close()
        changed, named, twins = rekeyed(texts, docs, linked, path, key, new)
        edits = [{"doc_id": i, "path": "", "kind": "document", "base": docs[i], "content": t} for i, t in named.items()]
        edits += [{"doc_id": "", "path": p, "kind": "file", "base": texts[p], "content": t} for p, t in changed.items()]
        files = [{**e, "id": str(n), "action": "modify"} for n, e in enumerate(edits)]
        _, updates, _ = change_packages.accept(user, project_id, "", 0, edits=files)
        with db.tx() as con:
            if not con.execute("SELECT 1 FROM sources WHERE project_id=? AND key=? AND removed_at=''", (project_id, new)).fetchone():
                con.execute("UPDATE sources SET key=? WHERE project_id=? AND key=? AND removed_at=''", (new, project_id, key))
            con.execute("UPDATE OR REPLACE source_reading SET key=? WHERE project_id=? AND key=?", (new, project_id, key))
            _wake(con, project_id)
        return updates, {"texts": len(files) - len(twins)}

    updates, done = await asyncio.to_thread(change)
    await _broadcast(updates)
    projects.notify(project_id)
    return done


async def move(project_id: str, user: str, path: str, key: str, to: str) -> dict[str, str]:
    """Put the entry `key` of the .bib file `path` into the file `to`; its PDF and notes belong to the key and stay with it."""
    from backend.routers.change_packages import _broadcast
    from backend.services import change_packages, project_files  # these import this module

    def change() -> list[Any]:
        con = db.connect()
        try:
            projects.require(con, project_id, user, edit=True, note=False)
            for p in (path, to):
                _require_bib(con, project_id, p)
            texts = project_files.texts(con, project_id, (".bib",))
        finally:
            con.close()
        if path == to:
            raise HTTPException(400, "The entry is already in this file")
        macros: set[str] = set()
        entries = zotero_bib.parse(texts[path], allow_macros=True, macro_keys=macros)
        found, own = zotero_bib.cut_entry(texts[path], key), next((e for e in entries if e["key"] == key), None)
        if found is None or own is None:
            raise HTTPException(404, "Entry not found")
        if key in macros:
            raise HTTPException(409, {"code": "bib_macros", "message": "This entry uses @string shortcuts of its file"})
        rest, entry, _ = found
        there = next((e for e in zotero_bib.parse(texts[to]) if e["key"].lower() == key.lower()), None)
        if there and (there["type"], there["fields"]) != (own["type"], own["fields"]):  # also of the same work: nothing it says may get lost
            raise HTTPException(409, {"code": "key_used", "message": f"{to} has another source with the key {key}"})
        after = texts[to] if there else (texts[to].rstrip() + "\n\n" if texts[to].strip() else "") + entry.strip() + "\n"
        files = [{"doc_id": "", "path": p, "base": texts[p], "content": new, "kind": "file", "id": str(n), "action": "modify"}
                 for n, (p, new) in enumerate(((path, rest), (to, after))) if new != texts[p]]
        _, updates, _ = change_packages.accept(user, project_id, "", 0, edits=files)
        return updates

    await _broadcast(await asyncio.to_thread(change))
    projects.notify(project_id)
    return {"key": key, "path": to}


async def move_away(project_id: str, user: str, path: str, key: str, to_project: str, to: str = "") -> dict[str, Any]:
    """A copy in another project, and the source itself into the trash; there it keeps the notes of the others."""
    from backend.services import source_list  # imports this module

    work = next((w for w in await asyncio.to_thread(source_list.works, project_id, user) if any((e["path"], e["key"]) == (path, key) for e in w["entries"])), None)
    if not work:
        raise HTTPException(404, "Entry not found")
    await asyncio.to_thread(require_edit, project_id, user)
    done = await copy(project_id, user, path, key, to_project, to)
    pdf = work["pdf"]["id"] if work["pdf"] and len(work["entries"]) < 2 else ""
    trash_id = await remove(project_id, user, path, key, pdf, work["name"][:500])
    there = {"project_id": to_project, "path": done["path"], "key": done["key"], "source_id": done["pdf"], "name": work["name"][:500]} if done["added"] else None
    return {**done, "trash_id": trash_id, "undo_id": there}


async def copy(project_id: str, user: str, path: str, key: str, to_project: str = "", to: str = "") -> dict[str, Any]:
    """The source in another .bib file or project too, or without either a second time in its own file. A copy that is a source
    of its own gets its own PDF, with the highlights of whoever copies; those of others stay where they are."""
    from backend.services import cite_project, source_list  # these import this module

    into, again = to_project or project_id, not to_project and not to
    works = await asyncio.to_thread(source_list.works, project_id, user)
    pdf = next((w["pdf"] for w in works if any((e["path"], e["key"]) == (path, key) for e in w["entries"])), None)
    if not to:
        to = path if again else next(iter(await asyncio.to_thread(source_list.bib_files, into)), "references.bib")

    def room() -> None:  # before anything is written
        con = db.connect()
        try:
            projects.require(con, into, user, edit=True, note=False)
            if pdf:
                quota.check_quota(_owner(con, into), pdf["size"], con)
        finally:
            con.close()

    def bring(new: str, file: str) -> str:
        work = next((w for w in source_list.works(into, user) if any((e["path"], e["key"]) == (file, new) for e in w["entries"])), None)
        if not pdf or not work or work["pdf"]:
            return ""
        entry, tmp = next(e for e in work["entries"] if e["path"] == file), new_tmp(into)
        try:
            shutil.copyfile(pdf_path(project_id, user, pdf["id"])[0], tmp)
            made = adopt(into, user, tmp, *source_list.facts(entry).values())["id"]
        finally:
            tmp.unlink(missing_ok=True)
        with db.tx() as con:
            rows = con.execute("SELECT * FROM source_marks WHERE source_id=? AND username=? AND package_id=''", (pdf["id"], user)).fetchall()
            left = MAX_MARKS - con.execute("SELECT COUNT(*) FROM source_marks m JOIN sources s ON s.id=m.source_id WHERE s.project_id=?", (into,)).fetchone()[0]
            con.executemany("INSERT INTO source_marks (id,source_id,username,page,label,quote,spots,note,quoted,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            [(db.new_id("m_"), made, user, *(r[k] for k in ("page", "label", "quote", "spots", "note", "quoted", "created_at"))) for r in rows[:max(0, left)]])
            _wake(con, into)
        return str(made)

    await asyncio.to_thread(room)
    done = await cite_project.copy(project_id, user, path, key, to, into, again=again)
    made = await asyncio.to_thread(bring, done["key"], done["bib_path"])
    return {"pdf": made, "key": done["key"], "path": done["bib_path"], "added": done["added"], "project_id": into}


def _titled(project_id: str, key: str, title: str) -> None:  # the PDF shows it before the .bib files are read
    with db.tx() as con:
        con.execute("UPDATE sources SET title=? WHERE project_id=? AND key=? AND removed_at=''", (title, project_id, key))


def _require_bib(con: sqlite3.Connection, project_id: str, path: str, *, mirror: bool = False) -> None:
    """mirror: also one that writes its changes back to Zotero."""
    if not path.lower().endswith(".bib") or not con.execute("SELECT 1 FROM project_files WHERE project_id=? AND path=?", (project_id, path)).fetchone():
        raise HTTPException(404, f"{path} is not in the project")
    link = con.execute("SELECT direction FROM zotero_links WHERE project_id=? AND path=?", (project_id, path)).fetchone()
    if link and not (mirror and link["direction"] == "both"):
        raise HTTPException(409, "This file follows a Zotero library. Change the entry there.")


def _trash_changed(project_id: str, user: str) -> None:
    con = db.connect()
    try:
        owner = _owner(con, project_id)
    finally:
        con.close()
    quota.invalidate_quota_cache(owner)
    for name in {owner, user}:
        notify_sidebar(name)


async def remove(project_id: str, user: str, path: str, key: str, source_id: str, name: str) -> str:
    """Put a source into the trash of the project's owner, from where whoever removed it may bring it back too: its entry in the .bib file `path`, its PDF with all highlights, or both."""
    def check() -> None:
        con = db.connect()
        try:
            projects.require(con, project_id, user, edit=True, note=False)
            if key:
                _require_bib(con, project_id, path)
            if source_id:
                _get(con, project_id, source_id)
        finally:
            con.close()

    def file_away(entry: str, following: str) -> str:
        with db.tx() as con:
            projects.require(con, project_id, user, edit=True)
            if source_id:
                _get(con, project_id, source_id)
                con.execute("UPDATE sources SET removed_at=? WHERE id=?", (db.now_iso(), source_id))
            _wake(con, project_id)
            place = json.dumps({"path": path, "following": following, "by": user})
            return trash.archive(con, _owner(con, project_id), "source", name if key else name + ".pdf", entry.encode(), project_id, source_id, place)

    await asyncio.to_thread(check)
    entry = following = ""

    def cut(text: str) -> str:
        nonlocal entry, following
        found = zotero_bib.cut_entry(text, key, name)
        if found is None:
            raise HTTPException(404, "Entry not found")
        rest, entry, following = found
        return rest

    if key:
        await sync.edit_doc(f"{sync.FILE_ROOM}{project_id}/{path}", cut)
    try:
        trash_id = await asyncio.to_thread(file_away, entry, following)
    except Exception:
        if entry:
            await sync.edit_doc(f"{sync.FILE_ROOM}{project_id}/{path}", lambda text: zotero_bib.put_entry(text, entry, following))
        raise
    await asyncio.to_thread(_trash_changed, project_id, user)
    projects.notify(project_id)
    return trash_id


async def restore(user: str, trash_id: str) -> dict[str, str] | None:
    """Bring a source back from the trash; None: the trash holds no such source. Under a free key when another entry took its own."""
    from backend.services import cite_project, project_files, source_list  # these import this module

    def look() -> tuple[str, str, str, dict[str, str]] | None:
        con = db.connect()
        try:
            row = con.execute("SELECT * FROM trash_entries WHERE id=? AND kind='source'", (trash_id,)).fetchone()
            place = json.loads(row["line"]) if row else {}
            if not row or user not in (row["owner"], place.get("by")):
                return None
            projects.require(con, row["project_id"], user, edit=True)
            entry = bytes(row["content"]).decode()
            if entry:
                _require_bib(con, row["project_id"], place["path"])
            return row["project_id"], row["name"], entry, place
        finally:
            con.close()

    def finish(project_id: str) -> None:
        with db.tx() as con:
            row = con.execute("DELETE FROM trash_entries WHERE id=? RETURNING doc_id", (trash_id,)).fetchone()
            if row and other:
                con.execute("UPDATE sources SET key=? WHERE id=?", (other, row[0]))
            come_back(con, project_id, [row[0]] if row else [])

    def elsewhere(project_id: str, path: str, entry: str) -> tuple[set[str], bool]:
        """The keys no entry may get, and whether another .bib file uses its own one for another work."""
        con = db.connect()
        try:
            texts = project_files.texts(con, project_id, (".bib",))
        finally:
            con.close()
        names = {k.lower() for p, text in texts.items() if p != path for k in zotero_bib.entry_keys(text)}
        listed = source_list._entries({**texts, path: entry})
        mine = next((g for g in source_list._groups(listed) if any(e["path"] == path for e in g)), [])
        own = {e["key"].lower() for e in mine if e["path"] == path}
        return names | keys(project_id), any(e["key"].lower() in own and e not in mine for e in listed)

    other = ""

    def put(text: str) -> str:
        nonlocal other
        own, taken = zotero_bib.entry_keys(entry)[0], {k.lower() for k in zotero_bib.entry_keys(text)}
        if own.lower() not in taken and not foreign:
            return zotero_bib.put_entry(text, entry, place["following"])
        other = cite_project.free_key(own, taken | used)
        return zotero_bib.put_entry(text, zotero_bib.set_key(entry, own, other), place["following"])

    found = await asyncio.to_thread(look)
    if found is None:
        return None
    project_id, name, entry, place = found
    if entry:
        used, foreign = await asyncio.to_thread(elsewhere, project_id, place["path"], entry)
        await sync.edit_doc(f"{sync.FILE_ROOM}{project_id}/{place['path']}", put)
    await asyncio.to_thread(finish, project_id)
    await asyncio.to_thread(_trash_changed, project_id, user)
    projects.notify(project_id)
    return {"kind": "source", "name": name, "project_id": project_id, "doc_id": ""}


def leave(con: sqlite3.Connection, project_id: str, path: str, text: str) -> str:
    """The .bib file `path` goes to the trash: the PDFs that only its entries have go along. What its trash entry must remember, for come_back()."""
    from backend.services import source_list  # imports this module

    pdfs = [_payload(r) for r in con.execute("SELECT * FROM sources WHERE project_id=? AND removed_at='' ORDER BY key, created_at", (project_id,))]
    if not pdfs:
        return ""
    others = {p: t for p, t in project_files.texts(con, project_id, (".bib",)).items() if p != path}

    def held(texts: dict[str, str]) -> set[str]:
        entries = source_list._entries(texts)
        return {p["id"] for p in source_list._match(entries, source_list._groups(entries), pdfs).values()}
    gone = sorted(held({**others, path: text}) - held(others))
    con.executemany("UPDATE sources SET removed_at=? WHERE id=?", ((db.now_iso(), i) for i in gone))
    if gone:
        _wake(con, project_id)
    return json.dumps({"pdfs": gone}) if gone else ""


def come_back(con: sqlite3.Connection, project_id: str, ids: list[str]) -> None:
    for i in ids:
        pdf = con.execute("SELECT * FROM sources WHERE id=? AND project_id=?", (i, project_id)).fetchone()
        if pdf:
            taken = pdf["key"] and con.execute("SELECT 1 FROM sources WHERE project_id=? AND key=? AND id<>? AND removed_at=''", (project_id, pdf["key"], i)).fetchone()
            con.execute("UPDATE sources SET removed_at='', key=? WHERE id=?", ("" if taken else pdf["key"], i))
    _wake(con, project_id)


def purge_removed() -> int:
    """Delete the PDFs whose trash entry is gone."""
    with db.tx() as con:
        rows = con.execute("DELETE FROM sources WHERE removed_at<>'' AND NOT EXISTS (SELECT 1 FROM trash_entries t WHERE t.kind='source' AND t.doc_id=sources.id OR t.kind='file' AND t.project_id=sources.project_id AND instr(t.line, sources.id)) "
                           "RETURNING id, project_id, version").fetchall()  # the marks go too
        owners = {_owner(con, r["project_id"]) for r in rows}
    for r in rows:
        store.delete(r["project_id"], _name(r["id"], r["version"]))
    for owner in owners:
        quota.invalidate_quota_cache(owner)
    return len(rows)


def pdf_path(project_id: str, user: str, source_id: str) -> tuple[Path, str]:
    con = db.connect()
    try:
        projects.require(con, project_id, user)
        row = _get(con, project_id, source_id)
    finally:
        con.close()
    path = store.doc_path(project_id, _name(row["id"], row["version"]))
    if not path.is_file():
        raise HTTPException(404, "PDF not found")
    return path, (re.sub(r"[^\w.-]+", "-", row["key"]).strip(".-") or "source") + ".pdf"


def reap_files() -> int:
    """At startup: files that no row names. Interrupted uploads go at once, whole PDFs a while after they were first found here."""
    con = db.connect()
    try:
        known = {(r["project_id"], Path(_name(r["id"], r["version"])).name) for r in con.execute("SELECT id,project_id,version FROM sources")}
    finally:
        con.close()
    count = 0
    for path in deps.get_files_dir().glob(f"p_*/{FOLDER}/*"):
        name = path.name.removesuffix(ORPHAN)
        if (path.parent.parent.name, name) in known:
            if name != path.name:
                path.replace(path.with_name(name))  # the newer database is back
        elif ".tmp." in name or name != path.name and time.time() - path.stat().st_mtime > KEEP_UNKNOWN:
            path.unlink(missing_ok=True)
            count += 1
        elif name == path.name:
            os.utime(path.replace(path.with_name(name + ORPHAN)))  # its time is now the start of the wait
    return count


# --- Highlights and notes: whoever may open the project sees them and may add some ---

Letters = tuple[str, set[str]]  # of a text: all of them in a row, and those between two quotation marks
PIECE = 24  # letters of a quote that must still stand in the text


def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.lower())


def _quoting(con: sqlite3.Connection, project_id: str) -> dict[str, Letters]:
    """The Typst texts of the project by document id or path, for _holds."""
    texts = {d["id"]: project_files.doc_text(d["id"], d["content"] or "") for d in con.execute("SELECT id,content FROM docs WHERE project_id=? AND trashed=0", (project_id,))}
    return {place: (_letters(text), {_letters(part) for part in re.split('["“”„‟«»]', text)}) for place, text in {**texts, **project_files.texts(con, project_id)}.items()}


def _holds(text: Letters, quote: str) -> bool:
    """Is the quote still in the text, perhaps shortened? As srcHolds in source-marks.js."""
    wanted = _letters(quote)
    if len(wanted) <= PIECE:
        return bool(wanted) and wanted in text[1]
    return any(wanted[i:i + PIECE] in text[0] for i in [*range(0, len(wanted) - PIECE, 8), len(wanted) - PIECE])


def _mark(row: sqlite3.Row, places: list[str] | None = None) -> dict[str, Any]:
    """places: the texts that hold its words. taken: 0 never quoted, 1 a highlight quoted later, 2 made by quoting, so it goes with the quote."""
    return {**{k: row[k] for k in ("id", "username", "label", "quote", "note", "created_at")},
            "taken": row["quoted"], "places": places or [], "quoted": bool(places), "spots": json.loads(row["spots"]),
            **({"package_id": row["package_id"]} if row["package_id"] else {})}


def shown(mark: dict[str, Any]) -> bool:
    return bool(mark["quoted"] or mark["note"] or mark["taken"] != 2 or mark.get("package_id"))


def insert_mark(con: sqlite3.Connection, project_id: str, user: str, source_id: str, quote: str, spots: list[dict[str, Any]], label: str, note: str,
                quoted: bool, package: str = "") -> str:
    if any(s["end"] <= s["start"] for s in spots):
        raise HTTPException(422, "Empty highlight")
    if len(quote) + sum(len(s["text"]) for s in spots) > MAX_MARK_TEXT:
        raise HTTPException(413, "This highlight is too long")
    _get(con, project_id, source_id)
    stored = json.dumps(spots, ensure_ascii=False)
    quota.check_quota(_owner(con, project_id), len((quote + stored + note).encode()), con)
    if con.execute("SELECT COUNT(*) FROM source_marks m JOIN sources s ON s.id=m.source_id WHERE s.project_id=?", (project_id,)).fetchone()[0] >= MAX_MARKS:
        raise HTTPException(409, "Too many highlights in this project")
    mark_id = db.new_id("m_")
    con.execute("INSERT INTO source_marks (id,source_id,username,page,label,quote,spots,note,quoted,created_at,package_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (mark_id, source_id, user, spots[0]["page"], label, quote, stored, note.strip(), 2 if quoted else 0, db.now_iso(), package))
    return mark_id


def _touch(con: sqlite3.Connection, project_id: str, package: str) -> dict[str, Any]:
    """After a change of an open proposal's highlights: its new state, for whoever has it open."""
    from backend.services import change_packages  # imports this module

    _wake(con, project_id)
    return {"package": change_packages.meta(con, package)} if package else {}


def mark_home(project_id: str, user: str, mark_id: str) -> tuple[str, str] | None:
    """The PDF a highlight is in, and the proposal it is a part of or ""."""
    con = db.connect()
    try:
        projects.require(con, project_id, user)
        row = con.execute("SELECT m.source_id, m.package_id FROM source_marks m JOIN sources s ON s.id=m.source_id WHERE m.id=? AND s.project_id=? AND s.removed_at=''", (mark_id, project_id)).fetchone()
        return (row[0], row[1]) if row else None
    finally:
        con.close()


def _open_package(con: sqlite3.Connection, project_id: str, package: str) -> None:
    from backend.services import change_packages  # imports this module

    if package and not change_packages.get(con, project_id, package)["open"]:
        raise HTTPException(409, "This proposal is completed")


def add_mark(project_id: str, user: str, source_id: str, quote: str, spots: list[dict[str, Any]], label: str, note: str, quoted: bool, package: str = "") -> dict[str, Any]:
    """package: as a part of this proposal."""
    with db.tx() as con:
        projects.require(con, project_id, user)
        _open_package(con, project_id, package)
        mark_id = insert_mark(con, project_id, user, source_id, quote, spots, label, note, quoted, package)
        return {**_mark(_mark_row(con, project_id, source_id, mark_id)), **_touch(con, project_id, package)}


def _mark_row(con: sqlite3.Connection, project_id: str, source_id: str, mark_id: str) -> sqlite3.Row:
    _get(con, project_id, source_id)
    row: sqlite3.Row | None = con.execute("SELECT * FROM source_marks WHERE id=? AND source_id=?", (mark_id, source_id)).fetchone()
    if not row:
        raise HTTPException(404, "Highlight not found")
    return row


def update_mark(project_id: str, user: str, source_id: str, mark_id: str, note: str | None, quoted: bool | None) -> dict[str, Any]:
    with db.tx() as con:
        projects.require(con, project_id, user)
        row = _mark_row(con, project_id, source_id, mark_id)
        _open_package(con, project_id, row["package_id"])
        if note is not None and row["username"] != user:
            raise HTTPException(403, "Only its author can change a note")
        note = row["note"] if note is None else note
        quota.check_quota(_owner(con, project_id), len(note.encode()) - len(row["note"].encode()), con)
        con.execute("UPDATE source_marks SET note=?, quoted=? WHERE id=?", (note, row["quoted"] if quoted is None else max(1, row["quoted"]) if quoted else 0, mark_id))
        return {**_mark(_mark_row(con, project_id, source_id, mark_id)), **_touch(con, project_id, row["package_id"])}


def delete_mark(project_id: str, user: str, source_id: str, mark_id: str) -> dict[str, Any]:
    """One of a proposal: whoever may accept it may turn it down too."""
    with db.tx() as con:
        role = projects.require(con, project_id, user)
        row = _mark_row(con, project_id, source_id, mark_id)
        _open_package(con, project_id, row["package_id"])
        if row["username"] != user and role != "owner" and not (row["package_id"] and role == "editor"):
            raise HTTPException(403, "Only its author or the project owner can delete a highlight")
        con.execute("DELETE FROM source_marks WHERE id=?", (mark_id,))
        return {"ok": True, **_touch(con, project_id, row["package_id"])}


def accept_mark(project_id: str, user: str, source_id: str, mark_id: str) -> dict[str, Any]:
    """Take one highlight of a proposal into the project."""
    from backend.services import notifications

    with db.tx() as con:
        projects.require(con, project_id, user, edit=True, note=False)
        package = _mark_row(con, project_id, source_id, mark_id)["package_id"]
        if not package:
            raise HTTPException(409, "This highlight is no longer proposed")
        _open_package(con, project_id, package)
        con.execute("UPDATE source_marks SET package_id='' WHERE id=?", (mark_id,))
        con.execute("UPDATE suggestion_packages SET accepted=accepted+1 WHERE id=?", (package,))
        now = _touch(con, project_id, package)
        of = con.execute("SELECT author, title, author_name, created_at FROM suggestion_packages WHERE id=?", (package,)).fetchone()
        out = {**_mark(_mark_row(con, project_id, source_id, mark_id)), **now}
    projects.notify(project_id)
    notifications.notify_reviewed(project_id, user, of["author"], package, of["title"], "partly accepted" if now["package"]["open"] else "accepted", of["author_name"], of["created_at"])
    return out


def publish_marks(con: sqlite3.Connection, project_id: str, package: str) -> None:
    if con.execute("UPDATE source_marks SET package_id='' WHERE package_id=?", (package,)).rowcount:
        _wake(con, project_id)
