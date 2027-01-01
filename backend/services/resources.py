"""Text resources and quoted references.

Personal templates (.typ, .bib, .csv, data) live in the `templates` table,
per account, never public. Project files are reached through quoted paths
(`resolve`, `reachable`): a document in folder F compiles as F/__doc__.typ.
"""
from __future__ import annotations

import difflib
import json
import posixpath
import re
import sqlite3
import unicodedata
from pathlib import Path

from fastapi import HTTPException

from backend.constants import ENTRY

RESOURCE_EXTS = {".typ": "template", ".bib": "library", ".csv": "table", ".tsv": "table", **dict.fromkeys((".json", ".yaml", ".yml", ".toml", ".xml", ".txt", ".csl"), "data")}
REF_RE = re.compile(r'"([^"\r\n]{1,240})"')  # no lone CR either: the editor makes a line break of it
BETWEEN_QUOTES_RE = re.compile(r'(?="([^"\r\n]{1,240})")')  # every stretch between two neighbouring quotes, however they pair up
# Explicit bound (not silent truncation) on the include closure. Typical docs reach a
# handful of files; the cap only stops cycles and pathological inputs. A capped-away
# file surfaces as a normal Typst "file not found" compile error, never as silent success.
REACHABLE_MAX = 500
# What a path segment cannot hold: file system and quoted-reference delimiters, control, line-separator and bidi-override
# characters, lone surrogates. Every other character, any script and emoji included, is a valid name.
NAME_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]')
NAME_MAX_BYTES = 200  # a file system caps a name at 255 bytes, the atomic-write tmp suffix needs the rest


def clean_segment(raw: str) -> str:
    n = NAME_BAD.sub("_", unicodedata.normalize("NFC", raw.strip().lstrip(".")))
    suffix = Path(n).suffix
    if suffix and len(suffix) < 100 and len(suffix.encode()) <= NAME_MAX_BYTES - 4:
        stem = n[:-len(suffix)][:100 - len(suffix)]
        while stem and len((stem + suffix).encode()) > NAME_MAX_BYTES:
            stem = stem[:-1]
        if stem:
            return stem + suffix
    n = n[:100]
    while len(n.encode()) > NAME_MAX_BYTES:
        n = n[:-1]
    return n


def kind_of(name: str) -> str:
    return RESOURCE_EXTS.get(Path(name or "").suffix.lower(), "")


def res_name(raw: str) -> str:
    n = clean_segment(Path(raw or "").name)
    if not n or kind_of(n) == "":
        raise HTTPException(400, "Unsupported text resource extension")
    return n


def is_reserved(name: str) -> bool:
    return (name or "").strip().lower() == ENTRY


def insert_line(name: str) -> str:
    low = (name or "").lower()
    if low.endswith(".bib"):
        return f'#bibliography("{name}")'
    if low.endswith(".typ"):
        return f'#include "{name}"'
    if low.endswith(".csv"):
        return f'#csv("{name}")'
    suffix = Path(low).suffix
    loader = {".tsv": "csv", ".json": "json", ".yaml": "yaml", ".yml": "yaml", ".toml": "toml", ".xml": "xml", ".txt": "read", ".csl": "read"}.get(suffix)
    if loader:
        delimiter = ', delimiter: "\\t"' if suffix == ".tsv" else ""
        return f'#let data = {loader}("{name}"{delimiter})'
    return ""


def resolve(base: str, ref: str) -> str | None:
    """Project path a quoted reference from a text in folder `base` points at: relative to
    that folder, "/x" from the project root, None when it would leave the root (Typst refuses)."""
    raw = (ref or "").strip().replace("\\", "/")
    if not raw:
        return None
    p = posixpath.normpath(raw.lstrip("/") if raw.startswith("/") else posixpath.join(base or "", raw))
    if p in ("", ".", "..") or p.startswith("../"):
        return None
    return p


# The quoted references of a document that open project files to its guests (people who have single documents, not the
# project). None: no guest has edited it, every reference in the text counts. Stored as JSON in docs.guest_refs.
Refs = frozenset[str] | None


def refs_in(text: str) -> frozenset[str]:
    return frozenset(REF_RE.findall(text or ""))


def load_refs(raw: str | None) -> Refs:
    return None if raw is None else frozenset(json.loads(raw))


def dump_refs(known: Refs) -> str | None:
    return None if known is None else json.dumps(sorted(known), ensure_ascii=False)


def refs_after(known: Refs, old: str, new: str, guest: bool) -> Refs:
    """`known` after an edit old -> new. A guest's edit never adds to it: otherwise naming a file would be enough to read it.
    What a guest removes stays known, so that cut and paste works."""
    if guest:
        return refs_in(old) if known is None else known
    if known is None:
        return None
    # A quote typed or removed earlier on a line pairs the others up anew. That writes and removes no reference.
    before, after = frozenset(BETWEEN_QUOTES_RE.findall(old)), frozenset(BETWEEN_QUOTES_RE.findall(new))
    return (known | (refs_in(new) - before)) - (before - after)


def refs_after_proposal(known: Refs, old: str, new: str) -> Refs:
    """refs_after for an accepted proposal. It may move files and rewrite every reference to them, a guest's too:
    what stands in the place of a guest's reference stays a guest's."""
    result = refs_after(known, old, new, False)
    if known is None or result is None or result <= known:
        return result
    a, b = old.split("\n"), new.split("\n")
    if len(a) == len(b):  # moves keep the lines
        places = list(zip(a, b, strict=True))
    else:
        places = [("\n".join(a[i1:i2]), "\n".join(b[j1:j2])) for tag, i1, i2, j1, j2
                  in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if tag == "replace"]
    guests: set[str] = set()
    for was, now in places:
        if was != now:
            x, y = REF_RE.findall(was), REF_RE.findall(now)
            if len(x) == len(y):
                guests |= {n for w, n in zip(x, y, strict=True) if w != n and w not in known}
            elif any(w not in known for w in x):
                guests |= set(y)
    return result - (guests - known)


def reachable(paths: set[str], typ: dict[str, str], folder: str, text: str, known: Refs = None) -> set[str]:
    """Project files a document in `folder` reaches, transitively over the .typ files it includes.
    With `known`, the document itself reaches only the files those references name."""
    if known is not None:
        named = {resolve(folder, ref) for ref in known}
        text = "\n".join(f'"{ref}"' for ref in refs_in(text) if resolve(folder, ref) in named)
    got: set[str] = set()
    queue = [(folder, text or "")]
    while queue and len(got) < REACHABLE_MAX:
        base, body = queue.pop()
        for m in REF_RE.finditer(body):
            p = resolve(base, m.group(1))
            if p in paths and p not in got:
                got.add(p)
                if p in typ:
                    queue.append((posixpath.dirname(p), typ[p]))
    return got


def list_resources(con: sqlite3.Connection, owner: str) -> list[dict]:
    rows = con.execute("SELECT name, content, line, folder, updated_at FROM templates "
                       "WHERE owner=? ORDER BY name", (owner,)).fetchall()
    return [{"name": r["name"], "content": r["content"] or "", "line": r["line"] or "",
             "folder": r["folder"] or "", "kind": kind_of(r["name"]),
             "updated_at": r["updated_at"] or ""} for r in rows]


def copy_tag(lang: str, number: int = 1) -> str:
    label = {"de": "Kopie", "es": "copia", "fr": "copie", "it": "copia", "nl": "kopie", "pl": "kopia"}.get(lang, "copy")
    return f" ({label})" if number == 1 else f" ({label} {number})"


def copy_name(name: str, number: int = 1, lang: str = "en") -> str:
    suffix = Path(name).suffix
    stem = name[:-len(suffix)] if suffix else name
    tag = copy_tag(lang, number)
    return stem[:100 - len(tag) - len(suffix)] + tag + suffix
