"""The child process of the OpenDocument import. Reads package.zip in the current folder, writes what Pandoc needs:

document.json  the text in Pandoc's document model, each formula as the number of its MathML
about.json     {"math": [[MathML, source]], "references": [CSL], "issues": {code: count}, "lang"}
media/imageN   the pictures the text uses

backend/convert.py starts it with limits for time and memory. Pandoc has a reader for .odt too, but that one leaves out
text boxes, indexes, references, comments and more without a word, which the summary of the import has to name."""
from __future__ import annotations

import base64
import binascii
import json
import posixpath
import re
import sys
import zipfile
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree
from xml.etree.ElementTree import Element

if __name__ == "__main__":  # started with -I: the search path has neither this folder nor the current one
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.odt.base import Damaged, TooComplex, child, parse
from backend.odt.reader import Reader
from backend.odt.styles import Styles

TOO_COMPLEX, INVALID = 3, 4  # exit codes
SHOWN = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF8", b"RIFF", b"%PDF-")  # the start of pictures that Typst reads


class Package:
    def __init__(self, source: zipfile.ZipFile, media: Path) -> None:
        self.source, self.media = source, media
        self.names = {n.casefold(): n for n in source.namelist()}
        self.stored: dict[str, str] = {}
        self.unknown: set[str] = set()  # pictures that Typst cannot show

    def _entry(self, href: str) -> str:
        return self.names.get(posixpath.normpath(unquote(href)).casefold()) or self.names.get(posixpath.normpath(href).casefold()) or ""

    def _read(self, href: str) -> bytes | None:
        name = self._entry(href)
        return self.source.read(name) if name else None

    def xml(self, name: str) -> Element | None:
        data = self._read(name)
        return parse(data) if data is not None else None

    def _store(self, key: str, data: bytes) -> str:
        if key not in self.stored:
            self.stored[key] = f"image{len(self.stored) + 1}"
            (self.media / self.stored[key]).write_bytes(data)
        return self.stored[key]

    def picture(self, el: Element, shown: bool = False) -> str:
        """The name of the stored picture of a draw:image, or its address if it is not in the file. shown: only one that Typst can show."""
        href = el.get("xlink:href", "")
        entry = self._entry(href) if href else ""
        if href:  # one key for all ways to write it: each copy on the disk costs space
            href = entry or (href if ":" in href else posixpath.normpath(href))
        if shown and href in self.unknown:
            return ""
        if href in self.stored:
            return self.stored[href]
        data = self.source.read(entry) if entry else None
        if (inline := child(el, "office:binary-data")) is not None and not href:
            try:
                data = base64.b64decode(inline.text or "")
            except binascii.Error:
                data = b""
            href = f"#{len(self.stored)}"
        if shown and not (data and (data.startswith(SHOWN) or b"<svg" in data[:1000])):
            self.unknown.add(href)
            return ""
        return self._store(href, data) if data is not None else href if ":" in href else "missing/" + posixpath.basename(href)

    def formula(self, el: Element) -> Element | None:
        """The MathML of a draw:object, None if it is something else."""
        if (inline := next(el.iter("math:math"), None)) is not None:
            return inline
        try:
            root = self.xml(posixpath.join(el.get("xlink:href", ""), "content.xml"))
        except Damaged:
            return None
        return root if root is not None and root.tag in ("math:math", "math") else None


MATHML = re.compile(r"m(ath|[inos]|text|space|s|row|frac|sqrt|root|style|error|padded|phantom|fenced|enclose|sub|sup|subsup|under|over|underover|multiscripts|prescripts|table|labeledtr|tr|td|action)|none|semantics")


def mathml(root: Element) -> tuple[str, str]:
    """(the formula without namespaces, its source in the language of LibreOffice)"""
    source = ""
    for parent in root.iter():
        for x in list(parent):
            if x.tag.endswith(("annotation", "annotation-xml")):
                source = source or (x.text or "").strip()
                parent.remove(x)
        tag = parent.tag.rpartition(":")[2]
        parent.tag = tag if MATHML.fullmatch(tag) else "mrow"  # no other HTML, and ElementTree writes names as they are
        parent.attrib = {k.rpartition(":")[2]: v for k, v in parent.attrib.items() if re.fullmatch(r"(math:)?[a-z]+", k)}
    root.tail = None
    return ElementTree.tostring(root, encoding="unicode"), source


def main() -> None:
    sys.setrecursionlimit(4000)
    Path("media").mkdir()
    try:
        with zipfile.ZipFile("package.zip") as source:
            package = Package(source, Path("media"))
            content = package.xml("content.xml")
            text = child(content, "office:body", "office:text")
            if content is None or text is None:
                raise Damaged("no text")
            styles = Styles(package.xml("styles.xml"), content)
            reader = Reader(styles, package.picture, package.formula)
            document = reader.document(text)
        about = {"math": [mathml(m) for m in reader.math], "references": list(reader.references.values()), "issues": +reader.issues, "lang": styles.language()}
        Path("document.json").write_text(json.dumps(document), encoding="utf-8")
        Path("about.json").write_text(json.dumps(about), encoding="utf-8")
    except Damaged as e:
        print(e, file=sys.stderr)
        sys.exit(INVALID)
    except (TooComplex, RecursionError, MemoryError):
        sys.exit(TOO_COMPLEX)


if __name__ == "__main__":
    main()
