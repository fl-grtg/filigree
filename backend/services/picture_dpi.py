"""Pictures of a compiled PDF whose pixels are too few for their printed size.

Read in a process of its own, as pdf_text does: a document may be built to take forever.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
from collections.abc import Iterator
from math import hypot
from pathlib import Path
from typing import Any

log = logging.getLogger("typst.render")
TIMEOUT = 20
MIN_DPI = 150  # below it, print looks visibly soft; 300 is the ideal, but good screenshots rarely reach it
MAX_PICTURES = 200
SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
# Strings are skipped as a whole: their bytes may look like operators.
_TOKEN = re.compile(rb"\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>|[^\s()<>\[\]/]+|/[^\s()<>\[\]/]*", re.DOTALL)
Matrix = tuple[float, float, float, float, float, float]


def low(root: Path, pdf: Path) -> list[dict[str, Any]] | None:
    """[{path, page, dpi}] of the pictures below MIN_DPI, path '' when it is not clear which file it is. None: could not be read."""
    try:
        done = subprocess.run([sys.executable, "-m", "backend.services.picture_dpi", str(root.resolve()), str(pdf.resolve())],
                              cwd=Path(__file__).resolve().parents[2], capture_output=True, timeout=TIMEOUT)
        return json.loads(done.stdout) if done.returncode == 0 else None
    except (subprocess.TimeoutExpired, OSError, ValueError) as e:
        log.warning("picture sizes failed: %s", e)
        return None


def _times(m: Matrix, n: Matrix) -> Matrix:
    return (m[0] * n[0] + m[1] * n[2], m[0] * n[1] + m[1] * n[3], m[2] * n[0] + m[3] * n[2], m[2] * n[1] + m[3] * n[3],
            m[4] * n[0] + m[5] * n[2] + n[4], m[4] * n[1] + m[5] * n[3] + n[5])


def placed(content: bytes, ctm: Matrix = (1, 0, 0, 1, 0, 0)) -> Iterator[tuple[str, Matrix]]:
    """The XObjects that a content stream draws, each with its matrix."""
    stack: list[Matrix] = []
    last: list[bytes] = []
    for token in _TOKEN.findall(content):
        if token == b"q":
            stack.append(ctm)
        elif token == b"Q":
            ctm = stack.pop() if stack else ctm
        elif token == b"cm" and len(last) >= 6:
            a, b, c, d, e, f = (float(x) for x in last[-6:])
            ctm = _times((a, b, c, d, e, f), ctm)
        elif token == b"Do" and last:
            yield last[-1][1:].decode("latin-1"), ctm
        else:
            last = [*last[-5:], token]
            continue
        last = []


def _pictures(holder: Any, content: bytes, ctm: Matrix, depth: int = 0) -> Iterator[tuple[Any, Matrix]]:
    objects = (holder.get("/Resources") or {}).get("/XObject")
    if not objects:
        return
    objects = objects.get_object()
    for name, matrix in placed(content, ctm):
        found = objects.get("/" + name)
        item: Any = found.get_object() if found is not None else {}
        if item.get("/Subtype") == "/Image":
            yield item, matrix
        elif item.get("/Subtype") == "/Form" and depth < 8:
            own = item.get("/Matrix")
            inner = _times(tuple(float(x) for x in own), matrix) if own else matrix  # type: ignore[arg-type]
            yield from _pictures(item, item.get_data(), inner, depth + 1)


def _file_of(item: Any, size: tuple[int, int], files: dict[tuple[int, int], list[str]], root: Path) -> str:
    """The project file with these pixels. Only files of the same size are compared, and only when there are several."""
    from PIL import Image

    names = files.get(size, [])
    if len(names) < 2:
        return names[0] if names else ""
    for name in names:
        if item.get("/Filter") == "/DCTDecode":
            if (root / name).read_bytes() == item._data:
                return name
            continue
        data = item.get_data()
        with Image.open(root / name) as im:
            mode = "RGB" if len(data) == size[0] * size[1] * 3 else "L"
            if im.convert(mode).tobytes() == data:
                return name
    return ""


def _main(root: Path, pdf: Path) -> None:
    from PIL import Image
    from pypdf import PdfReader

    files: dict[tuple[int, int], list[str]] = {}
    for path in sorted(root.rglob("*")):
        if path.suffix.lower() in SUFFIXES and path.is_file():
            try:
                with Image.open(path) as im:
                    files.setdefault(im.size, []).append(path.relative_to(root).as_posix())
            except Exception:  # not a picture after all: Typst has said so already
                continue
    worst: dict[Any, dict[str, Any]] = {}
    for number, page in enumerate(PdfReader(pdf).pages, 1):
        contents = page.get_contents()
        for item, m in _pictures(page, contents.get_data() if contents is not None else b"", (1, 0, 0, 1, 0, 0)):
            size = (int(item["/Width"]), int(item["/Height"]))
            printed = (hypot(m[0], m[1]), hypot(m[2], m[3]))  # in pt
            if min(size) < 8 or not all(printed):
                continue  # a colour or a line, not a picture
            dpi = round(min(px * 72 / pt for px, pt in zip(size, printed, strict=True)))
            key = item.indirect_reference.idnum if item.indirect_reference else id(item)
            if dpi < MIN_DPI and (key not in worst or dpi < worst[key]["dpi"]) and (key in worst or len(worst) < MAX_PICTURES):
                worst[key] = {"page": number, "dpi": dpi, "path": worst[key]["path"] if key in worst else _file_of(item, size, files, root)}
    json.dump(list(worst.values()), sys.stdout)


if __name__ == "__main__":
    if sys.platform != "win32":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
        resource.setrlimit(resource.RLIMIT_CPU, (TIMEOUT, TIMEOUT))
    logging.disable(logging.CRITICAL)
    _main(Path(sys.argv[1]), Path(sys.argv[2]))
