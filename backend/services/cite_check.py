"""What Crossref says about sources that are already in a .bib file: retractions, years, titles and fields to fill in.

A whole bibliography is one or two questions. Crossref receives nothing but the DOIs.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections import OrderedDict
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException

from backend.services import cite_entry, cite_lookup

BATCH = 100  # a search takes Crossref some 5 s, however many DOIs it names
SINGLE = 12  # up to here, one quick request per DOI is faster than a search
PAUSE = 0.2  # Crossref allows anonymous clients 5 of them per second
MAX_DOIS = 300
CACHE_SECONDS, CACHE_MAX = 3600, 2000
_SELECT = ("DOI,title,subtitle,issued,posted,published-print,published-online,updated-by,relation,type,container-title,author,editor,publisher,"
           "publisher-location,volume,issue,page,article-number,ISBN,degree,event")
_WITHDRAWN = {"retraction", "withdrawal", "removal"}
_cache: OrderedDict[str, tuple[float, dict[str, Any] | None]] = OrderedDict()  # None: Crossref does not know it


def _year(value: Any) -> str:
    try:
        return str(int(value["date-parts"][0][0]))
    except (KeyError, IndexError, TypeError, ValueError):
        return ""


def _facts(work: dict[str, Any]) -> dict[str, Any] | None:
    try:
        entry = cite_entry.from_crossref(work)
    except ValueError:  # its data does not make an entry
        return None
    updates = work.get("updated-by")
    return {
        "title": entry["title"], "biblatex": entry["biblatex"], "published_doi": entry["published_doi"],
        "years": sorted({y for k in ("issued", "posted", "published-print", "published-online") if (y := _year(work.get(k)))}),
        "retracted": any(isinstance(u, dict) and u.get("type") in _WITHDRAWN for u in updates) if isinstance(updates, list) else False,
    }


async def check(dois: list[str]) -> dict[str, Any]:
    """{works: {doi in small letters: facts}, complete}. complete is False when Crossref did not answer for all of them."""
    # A comma separates filters there, and DOIs of arXiv are held by another registry.
    wanted = list(dict.fromkeys(d for raw in dois if re.fullmatch(r"10\.\d{4,9}/[^\s,]{1,280}", d := raw.strip().lower()) and not d.startswith("10.48550/")))
    now = time.monotonic()
    open_ = [d for d in wanted if d not in _cache or _cache[d][0] <= now]
    complete = True
    try:
        async with asyncio.timeout(cite_lookup.DEADLINE):
            for i in range(0, len(open_), 1 if len(open_) <= SINGLE else BATCH):
                if len(open_) <= SINGLE:
                    if i:
                        await asyncio.sleep(PAUSE)
                    work = await cite_lookup._crossref("/" + quote(open_[i], safe=""))
                    _cache[open_[i]] = (time.monotonic() + CACHE_SECONDS, await asyncio.to_thread(_facts, work) if work else None)
                    continue
                part = open_[i:i + BATCH]
                query = quote(",".join("doi:" + d for d in part), safe=":,")
                found = await cite_lookup._crossref(f"?filter={query}&rows={BATCH}&select={_SELECT}")
                items = found.get("items") if found else None
                works = {str(w.get("DOI")).lower(): w for w in items if isinstance(w, dict)} if isinstance(items, list) else {}
                for d in part:
                    _cache[d] = (time.monotonic() + CACHE_SECONDS, await asyncio.to_thread(_facts, works[d]) if d in works else None)
    except (HTTPException, TimeoutError):
        complete = False
    known = {d: facts for d in wanted if (facts := _cache.get(d, (0, None))[1])}
    while len(_cache) > CACHE_MAX:
        _cache.popitem(last=False)
    return {"works": known, "complete": complete}
