"""The styles of an OpenDocument text: what they look like, what they are called, how lists and chapters are numbered."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from xml.etree.ElementTree import Element

from backend.odt.base import Look, child, children, number, words


@dataclass(frozen=True)
class Level:
    """One level of a numbered list or of the chapters. Without a format it has no number."""
    format: str
    prefix: str
    suffix: str
    start: int
    shown: int  # how many levels the number shows: 2.1 has two


class Styles:
    def __init__(self, styles: Element | None, content: Element) -> None:
        self.elements: dict[tuple[str, str], Element] = {}
        self.automatic: set[tuple[str, str]] = set()  # made by the program for text formatted by hand
        self.lists: dict[str, Element] = {}
        self.defaults: dict[str, Element] = {}
        self.outline: dict[int, Level] = {}
        self.header_footer = False
        for root, part in ((styles, "office:styles"), (content, "office:automatic-styles")):
            for el in child(root, part) or ():
                family, name = el.get("style:family", ""), el.get("style:name", "")
                if el.tag == "style:style":
                    self.elements[family, name] = el
                    if part == "office:automatic-styles":
                        self.automatic.add((family, name))
                elif el.tag == "text:list-style":
                    self.lists[name] = el
                elif el.tag == "style:default-style":
                    self.defaults[family] = el
                elif el.tag == "text:outline-style":
                    self.outline = _levels(el)
        if styles is not None:
            self.header_footer = any(el.tag.startswith(("style:header", "style:footer")) and not el.tag.endswith(("-style", "-properties")) and words(el).strip()
                                     for page in styles.iter("style:master-page") for el in page)
        self.look = cache(self._look)
        self.names = cache(self._names)
        self.levels = cache(lambda name: _levels(self.lists[name]) if name in self.lists else {})

    def chain(self, family: str, name: str) -> list[Element]:
        """The style and those it is based on."""
        out: list[Element] = []
        while (el := self.elements.get((family, name))) is not None and el not in out and len(out) < 50:
            out.append(el)
            name = el.get("style:parent-style-name", "")
        return out

    def _look(self, family: str, name: str, named: bool = False) -> Look:
        """named: without what was formatted by hand."""
        out: Look = {}
        for el in reversed(self.chain(family, name)):
            if named and (family, el.get("style:name", "")) in self.automatic:
                continue
            for p in children(el, "style:text-properties"):
                out |= _properties(p)
        if family == "text" and "source text" in self.names(family, name):
            out["Code"] = True
        return out

    def _names(self, family: str, name: str) -> tuple[str, ...]:
        """The names of the style and of those it is based on, in this order and in small letters."""
        names = [el.get("style:display-name") or el.get("style:name", "") for el in self.chain(family, name)] or [name]
        return tuple(re.sub(r"_([0-9a-f]{2,4})_", lambda m: chr(int(m[1], 16)), n).lower() for n in names)

    def numbered(self, name: str) -> bool:
        """Whether a heading with this style takes part in the numbering of the chapters."""
        for el in self.chain("paragraph", name):
            if (given := el.get("style:list-style-name")) is not None:
                return given != ""
        return True

    def language(self) -> str:
        sources = [*self.chain("paragraph", "Standard"), *(self.defaults[f] for f in ("paragraph",) if f in self.defaults)]
        for el in sources:
            for p in children(el, "style:text-properties"):
                lang, country = p.get("fo:language", ""), p.get("fo:country", "")
                if re.fullmatch(r"[A-Za-z]{2,3}", lang) and lang not in ("zxx", "und"):
                    return f"{lang}-{country}" if re.fullmatch(r"[A-Za-z]{2}", country) else lang
        return ""


def _properties(p: Element) -> Look:
    out: Look = {}
    if weight := p.get("fo:font-weight"):
        out["Strong"] = weight == "bold" or number(weight, 0) >= 600
    if slant := p.get("fo:font-style"):
        out["Emph"] = slant != "normal"
    if line := p.get("style:text-underline-style"):
        out["Underline"] = line != "none"
    if line := p.get("style:text-line-through-style") or p.get("style:text-line-through-type"):
        out["Strikeout"] = line != "none"
    if variant := p.get("fo:font-variant"):
        out["SmallCaps"] = variant == "small-caps"
    if position := p.get("style:text-position"):
        out["Subscript"] = position.startswith(("sub", "-"))
        out["Superscript"] = not out["Subscript"] and not position.startswith("0")
    if display := p.get("text:display"):
        out["Hidden"] = display == "none"
    return out


def _levels(el: Element) -> dict[int, Level]:
    return {number(x.get("text:level")): Level(
        x.get("style:num-format", "") if x.tag in ("text:list-level-style-number", "text:outline-level-style") else "",
        x.get("style:num-prefix", ""), x.get("style:num-suffix", ""), number(x.get("text:start-value")), number(x.get("text:display-levels")))
        for x in el if x.get("text:level")}


def _letters(n: int) -> str:
    return chr(96 + (n - 1) % 26 + 1) * min((n - 1) // 26 + 1, 20)  # a ... z, aa, bb


def _roman(n: int) -> str:
    out = ""
    for value, sign in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        out += sign * (n // value)
        n %= value
    return out


def counted(n: int, how: str) -> str:
    """The number n as 1, a, A, i or I."""
    if not 0 < n < 5000 or how not in ("a", "A", "i", "I"):
        return str(n)
    text = _letters(n) if how in "aA" else _roman(n)
    return text.upper() if how.isupper() else text


class Counter:
    """Counts the items or headings of one numbering."""

    def __init__(self) -> None:
        self.counts: dict[int, int] = {}

    def set(self, level: int, n: int) -> None:
        self.counts = {k: v for k, v in self.counts.items() if k < level} | {level: n}

    def next(self, levels: dict[int, Level], level: int) -> int:
        return self.counts[level] + 1 if level in self.counts else levels[level].start if level in levels else 1

    def label(self, levels: dict[int, Level], level: int) -> str:
        own = levels.get(level)
        if not own or not own.format:
            return ""
        shown = [k for k in range(max(1, level - own.shown + 1), level + 1) if k in levels and levels[k].format]
        return own.prefix + ".".join(counted(self.counts.get(k, levels[k].start), levels[k].format) for k in shown) + own.suffix
