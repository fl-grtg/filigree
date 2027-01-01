"""Shared by the parts of the OpenDocument import: XML with short names, and the nodes of Pandoc's document model."""
from __future__ import annotations

import re
from itertools import groupby
from typing import Any
from xml.etree import ElementTree
from xml.etree.ElementTree import Element

Node = dict[str, Any]
Look = dict[str, bool]  # what a style switches on or off: Strong, Emph, ... and Hidden, Code

NAMESPACES = {f"urn:oasis:names:tc:opendocument:xmlns:{uri}:1.0": prefix for uri, prefix in {
    "office": "office", "text": "text", "table": "table", "drawing": "draw", "style": "style", "form": "form", "datastyle": "number",
    "xsl-fo-compatible": "fo", "svg-compatible": "svg", "presentation": "presentation", "script": "script", "dr3d": "dr3d"}.items()}
NAMESPACES |= {"http://www.w3.org/1999/xlink": "xlink", "http://www.w3.org/1998/Math/MathML": "math",
               "urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0": "loext"}


class TooComplex(Exception):
    """More than any real document has."""


class Damaged(Exception):
    """Not an OpenDocument text."""


def parse(data: bytes) -> Element:
    """The XML with names like text:p. Expat loads nothing from outside and stops entities that grow without end."""
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, ValueError, LookupError) as e:
        raise Damaged(str(e)) from e
    names: dict[str, str] = {}

    def short(name: str) -> str:
        if name not in names:
            uri, _, local = name[1:].rpartition("}")
            names[name] = f"{NAMESPACES[uri]}:{local}" if uri in NAMESPACES else name
        return names[name]
    for el in root.iter():
        el.tag = short(el.tag)
        if el.attrib:
            el.attrib = {short(k): v for k, v in el.attrib.items()}
    return root


def children(el: Element, tag: str) -> list[Element]:
    """Instead of findall(), which knows no names like text:p."""
    return [x for x in el if x.tag == tag]


def child(el: Element | None, *path: str) -> Element | None:
    for tag in path:
        el = next((x for x in el if x.tag == tag), None) if el is not None else None
    return el


def words(el: Element) -> str:
    return "".join(el.itertext())


def number(text: str | None, default: int = 1, most: int = 1_000_000) -> int:
    return min(int(text), most) if text and re.fullmatch(r"[0-9]{1,9}", text) else default


# Pandoc's document model ------------------------------------------------------------------------

SPACE: Node = {"t": "Space"}
BREAK: Node = {"t": "LineBreak"}
FORMATS = ("Strong", "Emph", "Underline", "Strikeout", "SmallCaps", "Superscript", "Subscript")


def attr(name: str = "", **values: str) -> list[Any]:
    return [name, [], [[k, v] for k, v in values.items()]]


def text_nodes(text: str) -> list[Node]:
    """Only real spaces separate words: a no-break space belongs to the word."""
    return [SPACE if part[0] in " \t\r\n" else {"t": "Str", "c": part} for part in re.split(r"([ \t\r\n]+)", text) if part]


def plain(nodes: list[Node]) -> str:
    """The text of inline nodes, without footnotes, pictures and formulas."""
    out: list[str] = []
    for n in nodes:
        kind: str = n["t"]
        c: Any = n.get("c")
        if kind == "Str":
            out.append(c)
        elif kind in ("Space", "LineBreak"):
            out.append(" ")
        elif kind in FORMATS:
            out.append(plain(c))
        elif kind in ("Link", "Code", "Cite"):
            out.append(c[1] if isinstance(c[1], str) else plain(c[1]))
    return "".join(out)


def trimmed(nodes: list[Node]) -> list[Node]:
    """One space between words and none at the edges."""
    out: list[Node] = []
    for n in nodes:
        if n["t"] == "LineBreak" and out and out[-1]["t"] == "Space":
            out.pop()
        if n["t"] != "Space" or out and out[-1]["t"] not in ("Space", "LineBreak"):
            out.append(n)
    while out and out[-1]["t"] in ("Space", "LineBreak"):
        out.pop()
    while out and out[0]["t"] == "LineBreak":
        out.pop(0)
    return out


class Line:
    """The content of one paragraph while it is read: pieces of text and nodes, each with its look."""

    def __init__(self, base: Look) -> None:
        self.base = base  # what the style of the paragraph gives to all of its text
        self.runs: list[tuple[frozenset[str], str | Node]] = []
        self.gap = True  # further white space does not count
        self.names: list[str] = []  # places in it that a reference can name
        self.lifted: list[Node] = []  # blocks that are anchored here: pictures beside the text, text boxes
        self.sequence = -1  # the piece with the number of a caption
        self.marks: dict[str, int] = {}  # open reference marks of a citation program

    def _formats(self, look: Look) -> frozenset[str]:
        return frozenset(k for k, on in look.items() if on and not self.base.get(k) and k != "Hidden")

    def add(self, text: str, look: Look) -> None:
        """Characters of the XML, where line ends and runs of spaces are one space."""
        text = re.sub(r"[ \t\r\n]+", " ", text)
        if self.gap and text[:1] == " ":
            text = text[1:]
        if text:
            self.gap = text[-1] == " "
            self.runs.append((self._formats(look), text))

    def exact(self, text: str, look: Look) -> None:
        self.runs.append((self._formats(look), text))
        self.gap = True

    def node(self, node: Node, look: Look | None = None) -> None:
        self.runs.append((self._formats(look or {}), node))
        self.gap = node is BREAK

    def nodes(self, start: int = 0) -> list[Node]:
        return trimmed(_nested(self.runs[start:], ("Code", *FORMATS)))

    def code(self) -> str | None:
        """The text as it stands, if there is nothing but text."""
        if any(not isinstance(x, str) and x is not BREAK for _, x in self.runs):
            return None
        return "".join(x if isinstance(x, str) else "\n" for _, x in self.runs)


def _nested(runs: list[tuple[frozenset[str], str | Node]], formats: tuple[str, ...]) -> list[Node]:
    """**one *two*** from a flat list: the formats in a fixed order, and no space at the edge of one."""
    if not formats:
        out: list[Node] = []
        for is_text, group in groupby((x for _, x in runs), key=lambda x: isinstance(x, str)):
            pieces: list[Any] = list(group)
            out += text_nodes("".join(pieces)) if is_text else pieces
        return out
    out = []
    for on, same in groupby(runs, key=lambda r: formats[0] in r[0]):
        group_ = list(same)
        if on and formats[0] == "Code" and all(isinstance(x, str) for _, x in group_):
            text = "".join(str(x) for _, x in group_)
            inner = [{"t": "Code", "c": [attr(), text.strip()]}] if text.strip() else []
            out += [SPACE] * text[:1].isspace() + inner + [SPACE] * text[-1:].isspace()
            continue
        inner = _nested(group_, formats[1:])
        if not on or formats[0] == "Code":
            out += inner
            continue
        first, last = 0, len(inner)
        while first < last and inner[first]["t"] in ("Space", "LineBreak"):
            first += 1
        while last > first and inner[last - 1]["t"] in ("Space", "LineBreak"):
            last -= 1
        out += [*inner[:first], *([{"t": formats[0], "c": inner[first:last]}] if first < last else []), *inner[last:]]
    return out
