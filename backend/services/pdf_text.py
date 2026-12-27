"""The text of a source's PDF, read in a process of its own: a stranger's file may be built to take forever."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from fastapi import HTTPException

TIMEOUT = 40
MAX_CHARS = 2_000_000  # of one answer
_slots = threading.BoundedSemaphore(2)
_ARXIV = re.compile(r"arXiv:\s?(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})", re.IGNORECASE)
_DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>{}|\\^`]+")
_LETTER = re.compile(r"[^\s\u00ad\u2010\u2011-]")


def read(path: Path, first: int = 1, last: int = 0) -> dict[str, Any]:
    """{pages, labels, title, meta, text: {page: text}} for the pages first..last (0: to the end)."""
    with _slots:
        try:
            done = subprocess.run([sys.executable, "-m", "backend.services.pdf_text", str(path.resolve()), str(first), str(last)],
                                  cwd=Path(__file__).resolve().parents[2], capture_output=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(422, {"code": "pdf_failed", "message": "Reading this PDF takes too long"}) from exc
    if done.returncode:
        raise HTTPException(422, {"code": "pdf_failed", "message": "This PDF cannot be read: damaged or with a password"})
    result = json.loads(done.stdout)
    result["text"] = {int(n): text for n, text in result["text"].items()}
    return result


def find_doi(text: str) -> str:
    """The first DOI or arXiv number, as srcIdOfText in web/js/features/source-files.js."""
    flat = " ".join(text.split())
    if m := _ARXIV.search(flat):
        return "10.48550/arXiv." + m[1]
    if m := _DOI.search(flat):
        return re.sub(r"[.,;:'\])]+$", lambda end: ")" if end[0][0] == ")" and "(" in m[0] else "", m[0])
    return ""


def locate(text: str, quote: str) -> tuple[int, int] | None:
    """Where the quote stands, whatever the spaces, line ends and hyphens: as srcLocate in source-marks.js."""
    at = [i for i, ch in enumerate(text) if _LETTER.match(ch)]
    bare, wanted = "".join(text[i] for i in at), "".join(ch for ch in quote if _LETTER.match(ch))
    start = bare.find(wanted) if len(wanted) > 3 else -1
    return None if start < 0 else (at[start], at[start + len(wanted) - 1] + 1)


def _main(path: str, first: int, last: int) -> None:
    import logging

    from pypdf import PdfReader

    logging.disable(logging.CRITICAL)
    reader = PdfReader(path)
    if reader.is_encrypted:
        reader.decrypt("")
    count, size, text = len(reader.pages), 0, {}
    for n in range(first, min(last or count, count) + 1):
        try:
            words = reader.pages[n - 1].extract_text() or ""
        except Exception:  # one broken page must not hide the others
            words = ""
        words = re.sub("[\ufb00-\ufb06]", lambda m: ("ff", "fi", "fl", "ffi", "ffl", "st", "st")[ord(m[0]) - 0xFB00], words)
        size += len(words)
        if size > MAX_CHARS:
            break
        text[n] = words
    meta = {str(k): str(v) for k, v in (reader.metadata or {}).items()}
    json.dump({"pages": count, "labels": list(reader.page_labels), "title": meta.get("/Title", "").strip(), "meta": "\n".join(meta.values()), "text": text}, sys.stdout)


if __name__ == "__main__":
    if sys.platform != "win32":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
        resource.setrlimit(resource.RLIMIT_CPU, (TIMEOUT, TIMEOUT))
    _main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
