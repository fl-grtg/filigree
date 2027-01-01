"""Citations that Zotero and Mendeley keep in the name of a reference mark, as JSON with the data of each source."""
from __future__ import annotations

import json
import re
from typing import Any

LABELS = {"page": "p.", "chapter": "chap.", "section": "sec.", "volume": "vol.", "paragraph": "para.", "line": "l.", "figure": "fig.", "verse": "v."}


def items(name: str) -> list[dict[str, Any]]:
    """[{id, data, prefix, suffix, suppress}] of one citation, nothing if a source has no data."""
    start = name.find("CSL_CITATION {")
    if start < 0:
        return []
    try:
        found = json.JSONDecoder().raw_decode(name, name.index("{", start))[0]["citationItems"]
        out = []
        for x in found:
            uris = x.get("uris") or x.get("uri") or [x["itemData"]["id"]]
            key = str(uris[0] if isinstance(uris, list) else uris)
            place = f"{LABELS.get(x.get('label') or 'page', x.get('label'))} {x['locator']}" if x.get("locator") else ""
            out.append({"id": key, "data": {**{k: v for k, v in x["itemData"].items() if v is not None}, "id": key}, "prefix": str(x.get("prefix") or ""), "suffix": f"{place} {x.get('suffix') or ''}", "suppress": bool(x.get("suppress-author"))})
        return out
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
        return []


def unreadable(name: str) -> bool:
    """A citation of which only the text is left."""
    return bool(re.match(r"(ZOTERO_|JR_cite|JABREF_|CSL_CITATION|Mendeley)", name)) and not re.match(r"ZOTERO_BIBL", name) and not items(name)
