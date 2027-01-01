"""File import in the compiler worker: a Word, OpenDocument or Markdown file in, plain Typst and its images out.

Everything here handles hostile input next to the Typst compiles, not in the app. Pandoc parses the file
(backend/pandoc.py limits it), our filter in pandoc_filter/ writes the Typst.
"""
from __future__ import annotations

import io
import json
import logging
import posixpath
import re
import secrets
import sys
import tempfile
import time
import zipfile
from collections import Counter
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import IO, Any

from backend import config, pandoc, render
from backend.constants import EXPORT_MAX, MAX_TXT, UPLOAD_MAX
from backend.pandoc import problem

log = logging.getLogger("typst.import")

FILTER = Path(__file__).with_name("pandoc_filter") / "main.lua"
# A new format needs its reader here, a branch in convert() if the file must be checked first, and a file name
# ending in services/doc_import.py.
READERS = {
    "docx": "docx+citations+styles",
    # Pandoc's Markdown, relaxed to what people write for GitHub and editors: no blank line needed before a list.
    "markdown": "markdown+lists_without_preceding_blankline-blank_before_header-blank_before_blockquote+autolink_bare_uris"
                "+emoji+alerts+mark+tex_math_single_backslash"
                "-raw_attribute",  # `code`{=typst} would run as soon as the import is checked
    "odt": "commonmark",  # an empty text: backend/odt reads the file, pandoc_filter/odt.lua takes the result
}
# Parts of a Word or OpenDocument file that are never read and may be large.
SKIPPED_PARTS = ("word/embeddings/", "word/fonts/", "Thumbnails/", "Configurations2/", "Basic/", "Fonts/")
XML_MAX = 20 * 1024 * 1024  # one XML part. The text of a document is far smaller.
ODT_PARTS_MAX = 10_000  # every formula is a part, or three with its settings and preview
ODT_READER = Path(__file__).with_name("odt") / "project.py"
TOO_COMPLEX, INVALID = 3, 4  # exit codes of the reader
LANG_RE = re.compile(rb'<w:lang\b[^<>]{0,200}?\bw:val="([A-Za-z]{2,3}(?:-[A-Za-z]{2,8})?)"')


def convert(kind: str, data: bytes, info: dict[str, Any]) -> dict[str, Any]:
    """`info` goes to the filter: `folder` and `files` (path -> usable as image) of an uploaded ZIP, known
    citation `keys`, the `bibliography` argument and `bib_name`, the file name for a bibliography we write."""
    issues: Counter[str] = Counter()
    info = {**info, "kind": kind, "mark": f"x{secrets.token_hex(12)}x", "image_max": UPLOAD_MAX, "images_max": config.load().MAX_FILES_PER_DOC - 1}
    pandoc.command()  # a clear error before any work
    with render._compile_slot(), tempfile.TemporaryDirectory(prefix="import-") as tmp:
        root, end = Path(tmp), time.monotonic() + pandoc.TIMEOUT_S
        if kind == "docx":
            lang = _check_docx(data, root / "input", issues)
            if lang:
                info["lang"] = lang
        elif kind == "odt":
            info["key"] = info["mark"]
            _read_odt(data, root)
        else:
            (root / "input").write_bytes(_plain_fences(data))
        (root / "images").mkdir()
        (root / "input.json").write_text(json.dumps(info), encoding="utf-8")
        pandoc.run(["-f", READERS[kind], "-t", "typst+smart", "--wrap=none", "--quiet", "--lua-filter", str(FILTER),
                    "-o", "main.typ", "input"], root, max(end - time.monotonic(), 1))
        result = root / "main.typ"
        if result.stat().st_size > MAX_TXT:
            raise problem(413, "document_too_long", "The converted document is longer than a document can be")
        out = json.loads((root / "output.json").read_text(encoding="utf-8"))
        issues.update(out["issues"] or {})
        images = [(name, (root / name).read_bytes()) for name in out["images"]]
        return {"text": result.read_text(encoding="utf-8"), "images": images, "bibliography": out["bibliography"], "issues": dict(issues)}


def _check_docx(data: bytes, target: Path, issues: Counter[str]) -> str:
    """Counts what Pandoc leaves out of a Word file without a word; returns the document's language."""
    lang, seen = "", set()
    pictures: list[str] = []
    for name, part in _unpacked(data, target, config.load().MAX_FILES_PER_DOC + 1):
        seen.add(name.casefold())
        if part and name.startswith("word/"):
            if name == "word/styles.xml":  # the default language stands at the start
                found = LANG_RE.search(part[:65536])
                lang = found[1].decode() if found else ""
            issues.update(_left_out(name, part))
            if name == "word/_rels/document.xml.rels":
                pictures = [m[1].decode("utf-8", "replace") for r in _pictures(part)
                            if b'TargetMode="External"' not in r and (m := re.search(rb'\sTarget="([^"]*)"', r))]
    if "word/document.xml" not in seen:
        raise problem(400, "invalid_file", "Not a Word file (.docx)")
    if missing := sum(posixpath.normpath(posixpath.join("/word", path)).lstrip("/").casefold() not in seen for path in pictures):
        issues["image_missing"] += missing
    return lang


def _read_odt(data: bytes, root: Path) -> None:
    """Leaves the document and its pictures in `root` for pandoc_filter/odt.lua."""
    names = [name for name, _ in _unpacked(data, root / "package.zip", ODT_PARTS_MAX)]
    if "content.xml" not in names:
        raise problem(400, "invalid_file", "Not an OpenDocument text (.odt)")
    code = pandoc.limited([sys.executable, "-I", str(ODT_READER)], root, pandoc.TIMEOUT_S)
    if code == INVALID:
        raise problem(400, "invalid_file", "Not an OpenDocument text (.odt), or it is damaged or has a password")
    if code == TOO_COMPLEX or code < 0:  # below zero: stopped by a signal, here one of the limits
        raise problem(422, "too_complex", "The file needs too much memory or time to convert")
    if code:
        log.warning("odt reader exit %d: %s", code, (root / "stderr.txt").read_bytes()[-2000:].decode("utf-8", "replace"))
        raise problem(422, "conversion_failed", "The file could not be read")
    (root / "input").write_bytes(b"")


def _unpacked(data: bytes, target: Path, most: int) -> Iterator[tuple[str, bytes]]:
    """Copy the parts of a file into a new, uncompressed archive, so that its reader sees exactly the bytes that were
    counted here. Yields each name, with the content of XML parts."""
    total, seen = 0, set()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as out:
            entries = [e for e in source.infolist() if not e.is_dir() and not e.filename.startswith(SKIPPED_PARTS)]
            if len(entries) > most:
                raise problem(413, "too_large_unpacked", "The file has too many parts")
            for e in entries:
                name = e.filename
                if name.startswith("/") or "\\" in name or ".." in PurePosixPath(name).parts or name.casefold() in seen:
                    raise problem(400, "invalid_file", "The file is damaged")
                seen.add(name.casefold())
                xml = name.casefold().endswith((".xml", ".rels"))
                limit = min(XML_MAX if xml else EXPORT_MAX, EXPORT_MAX - total)
                with source.open(e) as stream, out.open(name, "w") as copy:
                    part = stream.read(limit + 1) if xml else b""
                    copy.write(part)
                    total += len(part) or _copy(stream, copy, limit)
                if total > EXPORT_MAX or len(part) > XML_MAX:
                    raise problem(413, "too_large_unpacked", "The file is too large when unpacked (max 100 MB)")
                yield name, part
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError) as e:
        raise problem(400, "invalid_file", "Not a Word or OpenDocument file, or it is damaged or has a password") from e


def _copy(source: IO[bytes], target: IO[bytes], limit: int) -> int:
    size = 0
    while size <= limit and (chunk := source.read(1024 * 1024)):
        target.write(chunk)
        size += len(chunk)
    return size


def _pictures(rels: bytes) -> Iterator[bytes]:
    return (m[0] for m in re.finditer(rb"<Relationship\s[^<>]*", rels) if b'/image"' in m[0])


FENCE_RE = re.compile(r"((?:[ \t>]|[-*+][ \t]|\d+[.)][ \t])*)(`{3,}|~{3,})[ \t]*(.*)")
LANGUAGE_RE = re.compile(r"\{?=?([A-Za-z][\w+#.-]*)?")


ITEM_RE = re.compile(r"[ \t>]*(?:[-*+]|\d+[.)])[ \t]")


def _plain_fences(data: bytes) -> bytes:
    """Keep only the language of ```js title="a.js": with more words Pandoc reads no code block and joins the lines."""
    if b"```" not in data and b"~~~" not in data:
        return data
    lines = data.decode().split("\n")
    open_: dict[tuple[str, bool], tuple[int, int]] = {}  # fences without an end: length, and how far that was searched
    i, listed = -1, False
    while (i := i + 1) < len(lines):
        line = lines[i].rstrip("\r")
        if ITEM_RE.match(line):
            listed = True
        elif line[:1] not in ("", " ", "\t", ">"):
            listed = False
        if not (m := FENCE_RE.fullmatch(line)):
            continue
        start, marks, rest = m[1], m[2], m[3].strip()
        quote, _, space = start.rpartition(">")
        if not listed and len(space.expandtabs(4)) >= (5 if quote or ">" in start else 4) or "`" in rest and marks[0] == "`":
            continue  # indented code, or `code` in a paragraph
        kind = (marks[0], ">" in start)
        length, searched = open_.get(kind, (0, -1))
        if searched > i and len(marks) >= length > 0:
            continue
        end = _fence_end(lines, i, marks, kind[1])
        if end < 0:  # not a code block for Pandoc
            open_[kind] = (len(marks), -end)
            continue
        if not re.fullmatch(r"[\w+#.-]*|\{\s*[.#][^{}]*\}", rest):
            found = LANGUAGE_RE.match(rest)
            lines[i] = start + marks + (found[1] or "" if found else "")
        i = end
    return "\n".join(lines).encode()


def _fence_end(lines: list[str], i: int, marks: str, quoted: bool) -> int:
    """The line that closes the fence in line i, or minus the line where its quote or the file ends."""
    for k in range(i + 1, len(lines)):
        if quoted and not lines[k].lstrip().startswith(">"):
            return -k
        m = FENCE_RE.fullmatch(lines[k].rstrip("\r"))
        if m and not m[3].strip() and m[2][0] == marks[0] and len(m[2]) >= len(marks):
            return k
    return -len(lines)


# Word writes modern shapes twice, the second time (Fallback) for old programs.
TAG_RE = re.compile(rb'<(/?mc:Fallback|/?w:pPr|w:ins |w:del |w:moveFrom |c:chart |dgm:relIds |wps:wsp>|w:txbxContent>|w:object|v:imagedata|'
                    rb'w:vanish(?! w:val="(?:0|false|off)"))')
TAG_ISSUES = {b"w:ins ": "tracked_change", b"w:del ": "tracked_change", b"w:moveFrom ": "tracked_change", b"c:chart ": "drawing", b"dgm:relIds ": "drawing"}
SHAPES = {b"wps:wsp>": b"w:txbxContent>", b"w:object": b"v:imagedata"}  # left out unless it has this inside


def _count_tags(xml: bytes) -> Counter[str]:
    found: Counter[str] = Counter()
    skip, paragraph, empty = False, False, set()
    for m in TAG_RE.finditer(xml):
        tag = m[1]
        if tag.endswith(b"mc:Fallback"):
            skip = tag[0] != 47
        elif skip:
            pass
        elif tag.endswith(b"w:pPr"):
            paragraph = tag[0] != 47
        elif tag in TAG_ISSUES:
            found[TAG_ISSUES[tag]] += 1
        elif tag == b"w:vanish":
            found["hidden_text"] += not paragraph  # there it hides only the paragraph mark
        elif tag in SHAPES:
            found["drawing"] += tag in empty
            empty.add(tag)
        else:
            empty -= {shape for shape, inside in SHAPES.items() if inside == tag}
    found["drawing"] += len(empty)
    return found


def _left_out(name: str, xml: bytes) -> Counter[str]:
    """What Pandoc drops silently, by counting tags. Good enough for a hint, so no XML parser for hostile input."""
    found: Counter[str] = Counter()
    if name == "word/comments.xml":
        found["comment"] = xml.count(b"<w:comment ")
    elif name == "word/_rels/document.xml.rels":  # pictures that Word only links to
        found["image_remote"] = sum(b'TargetMode="External"' in r for r in _pictures(xml))
    elif re.fullmatch(r"word/(header|footer)\d*\.xml", name):
        found["header_footer"] = int(b"<w:t>" in xml or b"<w:t " in xml)
    elif name == "word/document.xml":
        found = _count_tags(xml)
    return +found
