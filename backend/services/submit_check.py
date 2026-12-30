"""What the compiler says about a document that is about to be handed in: "Check before submitting".

The browser reads the text itself (web/js/features/submit-check.js). Here is what needs the finished pages:
errors, fonts, the resolution of pictures and whether the PDF/A export works.
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from backend import render
from backend.services import picture_dpi

STANDARD = "a-2b"  # what universities and archives ask for most
MAX_ROWS = 200
_LINE = re.compile(r"^(?:(?P<file>.+?):(?P<line>\d+):(?P<col>\d+): )?(?P<level>error|warning): (?P<message>.*)$")
_PDF = re.compile(r"^PDF/\S+ error: ")


def parse(stderr: str, root: Path) -> list[dict[str, Any]]:
    """`typst --diagnostic-format short` -> [{level, file, line, col, message}], file as project path ('' = no place in the project)."""
    base = root.resolve().as_posix().rstrip("/") + "/"
    out: list[dict[str, Any]] = []
    for raw in stderr.splitlines():
        if not (m := _LINE.match(raw)):
            continue
        file = (m["file"] or "").replace("\\", "/").removeprefix("//?/").removeprefix(base)
        # The searched folder of a missing file is one of the server.
        message = re.sub(r" \(searched at .*\)$", "", m["message"])
        out.append({"level": m["level"], "file": file, "line": int(m["line"] or 0), "col": int(m["col"] or 0), "message": message})
    return out[:MAX_ROWS]


def _compile(root: Path, entry: str, *args: str) -> tuple[bool, list[dict[str, Any]]]:
    code, stderr = render._typst_run(["compile", "--root", ".", *render._font_args(), "--diagnostic-format", "short",
                                      "--format", "pdf", *args, entry, "out.pdf"], str(root))
    return code == 0, parse(stderr, root)


def check(main_text: str, files: list[tuple[str, bytes]]) -> dict[str, Any]:
    """{errors, warnings, pdfa, pictures}. pdfa: the reasons against PDF/A, [] when it works; pictures: see picture_dpi.
    Both are None when the document does not compile (or could not be measured)."""
    with tempfile.TemporaryDirectory(prefix="submit-") as tmp:
        root = Path(tmp)
        try:
            entry = render._write_root(root, main_text, files)
        except OSError as e:
            raise HTTPException(500, f"compile failed: {e}") from e
        ok, found = _compile(root, entry, "--pdf-standard", STANDARD)
        errors = [d for d in found if d["level"] == "error"]
        pdfa: list[dict[str, Any]] | None = [{**d, "message": _PDF.sub("", d["message"])} for d in errors if _PDF.match(d["message"])]
        if pdfa and len(pdfa) == len(errors):  # only the standard is in the way
            ok, found = _compile(root, entry)
            errors = [d for d in found if d["level"] == "error"]
        if not ok:
            pdfa = None
            errors = errors or [{"level": "error", "file": "", "line": 0, "col": 0, "message": "compile error"}]
        return {"errors": errors, "warnings": [d for d in found if d["level"] == "warning"], "pdfa": pdfa,
                "pictures": picture_dpi.low(root, root / "out.pdf") if ok else None}


def run(main_text: str, files: list[tuple[str, bytes]]) -> dict[str, Any]:
    return render._remote_compile("submit_check", main_text, files) if render.TYPST_SOCKET else check(main_text, files)
