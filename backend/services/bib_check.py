"""Would Typst read this .bib? One mistake in it stops every document that uses the file."""
from __future__ import annotations

import re

from fastapi import HTTPException

from backend import render
from backend.services import zotero_bib


def problem(data: bytes) -> str:
    """"" when it is fine, else what is wrong and where."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "not UTF-8 text"
    if not text.strip():
        return ""
    try:
        render._compile_pngs('#bibliography("check.bib", title: none)\n', [("check.bib", data)], "1", 10)
        return ""
    except HTTPException as e:
        if e.status_code == 422 and isinstance(e.detail, dict):
            said = str(e.detail["diagnostics"][0]["message"])
            line = re.search(r":(\d+):\d+\s*$", said)
            return said.split(" ┌")[0].strip() + (f" in line {line[1]}" if line else "")
    try:  # no compiler, or it is busy
        zotero_bib.parse(text, strict=True, allow_macros=True)
    except ValueError as e:
        return f"syntax error near: {e}"
    return ""


def refused(name: str, new: bytes, old: bytes | None = None) -> str:
    """Why a change of the file `name` must not happen; "" for other files, valid ones, and repairs of a broken one."""
    if not name.lower().endswith(".bib") or new == old or not (wrong := problem(new)):
        return ""
    return "" if old is not None and problem(old) else wrong
