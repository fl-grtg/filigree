"""Search in the text of all PDFs of a project. The first search reads them, one after the other; the text stays in source_texts."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from backend import db
from backend.services import pdf_text, projects, sources
from backend.services.docfiles import store

MAX_PAGES = 5  # shown of one PDF
BEFORE, AFTER = 60, 120  # characters around a hit
_busy: set[str] = set()  # projects whose PDFs are being read
_lock = threading.Lock()


def _clean(page: str) -> str:
    """One line, with the words that a line end split mended."""
    return " ".join(re.sub(r"(?<=\w)[\u00ad\u2010-]\s*\n\s*(?=[^\W\d_A-Z])|\u00ad", "", page).split())


def _missing(con: sqlite3.Connection, project_id: str) -> list[sqlite3.Row]:
    return con.execute("SELECT s.id, s.version FROM sources s LEFT JOIN source_texts t ON t.source_id=s.id AND t.version=s.version "
                       "WHERE s.project_id=? AND s.removed_at='' AND t.source_id IS NULL ORDER BY s.created_at", (project_id,)).fetchall()


def _read(project_id: str, source_id: str, version: str) -> None:
    path: Path = store.doc_path(project_id, sources._name(source_id, version))
    labels, text = [], ""
    try:
        if path.is_file():
            info = pdf_text.read(path)
            labels, text = info["labels"], "\f".join(_clean(info["text"].get(n, "")) for n in range(1, max(info["text"], default=0) + 1))
    except HTTPException:  # damaged, or with a password: there is nothing to find in it
        pass
    with db.tx() as con:
        con.execute("INSERT OR REPLACE INTO source_texts (source_id,version,labels,text) SELECT id,?,?,? FROM sources WHERE id=? AND version=?",
                    (version, json.dumps(labels), text, source_id, version))


def read_all(project_id: str, seconds: float = 3600) -> None:
    """Read the PDFs whose text is not known yet, unless somebody already does."""
    with _lock:
        if project_id in _busy:
            return
        _busy.add(project_id)
    try:
        end = time.monotonic() + seconds
        seen: set[tuple[str, str]] = set()  # one that cannot be stored is not tried for ever
        while time.monotonic() < end:
            con = db.connect()
            try:
                row = next((r for r in _missing(con, project_id) if tuple(r) not in seen), None)
            finally:
                con.close()
            if row is None:
                return
            seen.add((row["id"], row["version"]))
            _read(project_id, row["id"], row["version"])
    finally:
        with _lock:
            _busy.discard(project_id)


def _lower(text: str) -> str:  # as long as the text, so places in it fit
    low = text.lower()
    return low if len(low) == len(text) else "".join(c if len(c.lower()) != 1 else c.lower() for c in text)


def search(project_id: str, user: str, query: str) -> dict[str, Any]:
    """{hits: {source id: {count, pages: [{page, label, before, match, after}]}}, pending}: the pages that have all the words, first those that have them in a row."""
    words = query.lower().split()
    phrase, anchor = " ".join(words), max(words, key=len, default="")
    con = db.connect()
    try:
        projects.require(con, project_id, user)
        hits: dict[str, Any] = {}
        for row in con.execute("SELECT t.* FROM source_texts t JOIN sources s ON s.id=t.source_id AND s.version=t.version WHERE s.project_id=? AND s.removed_at='' AND t.text<>''", (project_id,)):
            low = _lower(row["text"])
            if not words or not all(w in low for w in words):
                continue
            found, labels, start = [], json.loads(row["labels"]), 0
            for n, page in enumerate(low.split("\f"), 1):
                if all(w in page for w in words):
                    whole = page.find(phrase)
                    at = whole if whole >= 0 else page.find(anchor)
                    end = at + len(phrase if whole >= 0 else anchor)
                    text = row["text"][start:start + len(page)]
                    before, after = text[max(0, at - BEFORE):at], text[end:end + AFTER]
                    found.append((whole < 0, {"page": n, "label": str(labels[n - 1]) if n <= len(labels) else str(n), "match": text[at:end],
                                              "before": before.split(" ", 1)[-1] if at > BEFORE else before, "after": after.rsplit(" ", 1)[0] if end + AFTER < len(text) else after}))
                start += len(page) + 1
            if found:
                found.sort(key=lambda f: f[0])
                hits[row["source_id"]] = {"count": len(found), "pages": [page for _, page in found[:MAX_PAGES]]}
        return {"hits": hits, "pending": len(_missing(con, project_id))}
    finally:
        con.close()
