"""Turns the text of an OpenDocument file into Pandoc's document model and counts what has no place there."""
from __future__ import annotations

import re
from collections import Counter as Count
from collections import defaultdict
from collections.abc import Callable
from typing import Any
from urllib.parse import unquote
from xml.etree.ElementTree import Element

from backend.odt import citations
from backend.odt.base import (
    BREAK,
    Line,
    Look,
    Node,
    TooComplex,
    attr,
    child,
    children,
    number,
    plain,
    text_nodes,
    trimmed,
    words,
)
from backend.odt.styles import Counter, Styles

CELLS_MAX = 100_000
QUOTES = {"quotations", "quote", "intense quote", "block text", "block quotation"}
CAPTIONS = {"caption", "illustration", "table", "figure", "drawing"}
FRONT = {"title": "title", "subtitle": "subtitle", "author": "author", "date": "date"}
NUMBERS = {"1": "Decimal", "a": "LowerAlpha", "A": "UpperAlpha", "i": "LowerRoman", "I": "UpperRoman"}
DELIMITERS = {("", "."): "Period", ("", ")"): "OneParen", ("(", ")"): "TwoParens"}
INDEXES = {"text:table-of-content": "#outline()", "text:illustration-index": "#outline(title: none, target: figure.where(kind: image))",
           "text:table-index": "#outline(title: none, target: figure.where(kind: table))"}
# Nothing in these is part of the text.
SKIPPED = {"text:sequence-decls", "text:variable-decls", "text:user-field-decls", "text:dde-connection-decls", "text:alphabetical-index-auto-mark-file",
           "office:forms", "text:script", "office:event-listeners", "svg:title", "svg:desc", "text:note-citation", "office:annotation-end", "table:shapes"}


class Reader:
    def __init__(self, styles: Styles, picture: Callable[..., str], formula: Callable[[Element], Element | None]) -> None:
        self.styles, self.picture, self.formula = styles, picture, formula
        self.issues: Count[str] = Count()
        self.math: list[Element] = []
        self.references: dict[str, dict[str, Any]] = {}  # from Zotero and others: CSL data by id
        self.meta: dict[str, list[list[Node]]] = {}
        self.front = True  # only title, subtitle and author so far
        self.cells = 0
        self.boxed = 0  # inside a list or a table a formula stays small
        self.list: tuple[str, int] = ("", 0)  # style and level
        self.counters: defaultdict[str, Counter] = defaultdict(Counter)
        self.chapters = Counter()
        self.targets: dict[str, Node] = {}  # name of a place -> the heading, table or figure it belongs to
        self.titles: dict[int, str] = {}  # of headings, without the number
        self.links: list[tuple[Node, str]] = []  # link and name of its place
        self.images: dict[int, tuple[Node, list[str]]] = {}  # names of a picture, for its figure

    def document(self, body: Element) -> dict[str, Any]:
        self.zotero = any(citations.items(el.get("text:name", "")) for el in body.iter("text:reference-mark-start"))
        if self.styles.header_footer:
            self.issues["header_footer"] = 1
        blocks = self.blocks(body)
        self._resolve()
        meta = {k: {"t": "MetaList", "c": [{"t": "MetaInlines", "c": x} for x in v]} for k, v in self.meta.items()}
        return {"meta": meta, "blocks": blocks}

    # Blocks -------------------------------------------------------------------------------------

    def blocks(self, parent: Element) -> list[Node]:
        out: list[Node] = []
        for el in parent:
            tag = el.tag
            if tag == "text:p":
                out += self.paragraph(el)
            elif tag == "text:h":
                out += self.heading(el)
            elif tag == "text:list":
                out += self.a_list(el)
            elif tag == "table:table":
                out.append(self.table(el))
            elif tag.startswith("draw:") or tag in ("office:annotation", "math:math", "text:a", "text:span"):
                line = Line({})
                self.inline(el, line, {})
                out += self._ended(line, line.nodes())
            elif tag in INDEXES:
                out += self._index(el)
            elif tag == "text:tracked-changes":
                self.issues["tracked_change"] += sum(x.tag == "text:changed-region" for x in el)
            elif tag.endswith(("-index", "-source")) or tag == "text:bibliography":
                self.issues["page_number"] += tag == "text:alphabetical-index"
                out += self.blocks(el) if not tag.endswith("-source") else []
            elif tag == "text:section" and self.zotero and re.match(r"(ZOTERO_BIBL|CSL_BIBLIOGRAPHY)", el.get("text:name", "")):
                continue  # made anew from the sources
            elif tag not in SKIPPED:
                self.issues["hidden_text"] += el.get("text:display") == "none" and bool(words(el).strip())
                if (el.text or "").strip():
                    out.append({"t": "Para", "c": trimmed(text_nodes(el.text or ""))})
                out += self.blocks(el)
            if out:
                self.front = False
        return _joined(out, self)

    def _inner(self, el: Element) -> list[Node]:
        """What stands in a cell, a footnote or a box: lists start anew."""
        before, self.list, self.front = self.list, ("", 0), False
        out = self.blocks(el)
        self.list = before
        return out

    def _index(self, el: Element) -> list[Node]:
        out: list[Node] = []
        if el.tag != "text:table-of-content" and (title := child(el, "text:index-body", "text:index-title")) is not None:
            out = self._inner(title)  # the outline of headings brings its own
        return [*out, {"t": "RawBlock", "c": ["typst", INDEXES[el.tag] + "\n\n"]}]

    def _line(self, el: Element) -> Line:
        style = el.get("text:style-name", "")
        line = Line(self.styles.look("paragraph", style, True))
        self.inside(el, line, self._shown(self.styles.look("paragraph", style), el))
        return line

    def _shown(self, look: Look, el: Element) -> Look:
        if look.get("Hidden") and words(el).strip():
            self.issues["hidden_text"] += 1
        return {**look, "Hidden": False}

    def _ended(self, line: Line, nodes: list[Node]) -> list[Node]:
        """A paragraph and the blocks that are anchored in it."""
        return [*([{"t": "Para", "c": nodes}] if nodes else []), *line.lifted]

    def paragraph(self, el: Element) -> list[Node]:
        front = self.front
        line = self._line(el)
        nodes, names = line.nodes(), self.styles.names("paragraph", el.get("text:style-name", ""))
        if "preformatted text" in names and (code := line.code()) is not None:
            return [{"t": "CodeBlock", "c": [attr(), code]}, *line.lifted]
        if front and nodes and (key := next((FRONT[n] for n in names if n in FRONT), "")):
            self.meta.setdefault(key, []).append(nodes)
            return line.lifted
        if not nodes:
            return line.lifted
        if caption := self._caption(line, nodes, not CAPTIONS.isdisjoint(names)):
            return [caption, *line.lifted]
        if not self.boxed and len(maths := [n for n in nodes if n["t"] == "Math"]) == 1 and re.fullmatch(r"\s*(\([0-9A-Z][0-9.\-]*[a-z]?\))?\s*", plain(nodes)) and len([n for n in nodes if "c" in n]) <= 2:
            maths[0]["c"][0] = {"t": "DisplayMath"}
        if not QUOTES.isdisjoint(names):
            return [{"t": "BlockQuote", "c": [{"t": "Para", "c": nodes}]}, *line.lifted]
        return self._ended(line, nodes)

    def _caption(self, line: Line, nodes: list[Node], styled: bool) -> Node | None:
        """A paragraph such as "Abbildung 1: Ein Bild", to be joined with its table or picture. The word before the number
        depends on the language and gets one that main.lua knows."""
        word = "".join(x if isinstance(x, str) else "" if _is_picture(x) else "?" for _, x in line.runs[:max(line.sequence, 0)]).strip()
        counted = bool(re.fullmatch(r"[^\W\d_]+\.?", word))
        pictures = [n for n in nodes if _is_picture(n)]
        rest = "".join(x for _, x in line.runs[max(line.sequence, 0):] if isinstance(x, str))
        if not styled and not (counted and (pictures or re.match(r"\s*[\w.]+?\s*([:.\-–—|)]|$)", rest))):  # "Table 1 shows that ..." is text
            return None
        if counted:
            short = [n for n in line.nodes(line.sequence) if not _is_picture(n)]
        else:
            short = trimmed([n for n in nodes if not _is_picture(n)])
            typed = len(short) > 2 and short[0]["t"] == short[2]["t"] == "Str" and re.fullmatch(r"[^\W\d_]+\.?", short[0]["c"]) and short[2]["c"][:1].isdigit()
            word, short = (short[0]["c"], short[2:]) if typed else ("", short)
        if not short:  # a picture with the style of captions
            return None
        return {"t": "Caption", "c": nodes, "pictures": pictures, "word": word, "short": short, "names": line.names}

    def heading(self, el: Element) -> list[Node]:
        level = max(1, min(number(el.get("text:outline-level")), 10))
        line = self._line(el)
        nodes = line.nodes()
        label, style, depth = "", *self.list
        if depth and self.styles.levels(style).get(depth):
            label = self.counters[style].label(self.styles.levels(style), depth)
        elif nodes and el.get("text:is-list-header") != "true" and self.styles.numbered(el.get("text:style-name", "")):
            n = number(el.get("text:start-value"), 0) if el.get("text:restart-numbering") == "true" else 0
            self.chapters.set(level, n or self.chapters.next(self.styles.outline, level))
            label = self.chapters.label(self.styles.outline, level)
        text = plain(nodes)
        block: Node = {"t": "Header", "c": [level, attr(), [*text_nodes(f"{label.strip()} " if label.strip() else ""), *nodes]]}
        self.titles[id(block)] = text
        self._place(block, [*line.names, _outline_name(text)])
        return [*([block] if nodes else []), *line.lifted]

    def _place(self, block: Node, names: list[str]) -> None:
        for name in names:
            self.targets.setdefault(name, block)

    # Lists --------------------------------------------------------------------------------------

    def a_list(self, el: Element) -> list[Node]:
        before = self.list
        style, level = el.get("text:style-name") or before[0], before[1] + 1
        levels, counter = self.styles.levels(style), self.counters[style]
        kind = levels.get(level)
        goes_on = el.get("text:continue-numbering") == "true" or bool(el.get("text:continue-list"))
        if not goes_on:
            counter.set(level, (kind.start if kind else 1) - 1)
        n = counter.next(levels, level) - 1
        self.list = (style, level)
        self.boxed += 1
        out: list[Node] = []
        items: list[list[Node]] | None = None
        for item in el:
            if item.tag not in ("text:list-item", "text:list-header"):
                continue
            first = next((x.tag for x in item if x.tag != "text:soft-page-break"), "")
            unnumbered = item.tag == "text:list-header" or first == "text:list"  # the second: only its inner list shows
            given = number(item.get("text:start-value"), 0)
            if not unnumbered:
                n = given or n + 1
                counter.set(level, n)
            body = self.blocks(item)
            if not unnumbered:
                counter.set(level, n)  # a footnote can have a list with the same style
            if any(b["t"] == "Header" for b in body):  # the numbering of chapters as a list
                out += body
                items = None
            elif unnumbered and items:
                items[-1].extend(body)
            elif unnumbered:
                out += [{**b, "inner": True} if first == "text:list" else b for b in body]
            else:
                if items is None or given:
                    items = []
                    if kind and kind.format:
                        style_ = {"t": NUMBERS.get(kind.format, "Decimal")}
                        delimiter = {"t": DELIMITERS.get((kind.prefix.strip(), kind.suffix.strip()), "DefaultDelim")}
                        out.append({"t": "OrderedList", "c": [[n, style_, delimiter], items]})
                    else:
                        out.append({"t": "BulletList", "c": items})
                items.append(body or [{"t": "Plain", "c": []}])
        self.list = before
        self.boxed -= 1
        return out

    # Tables -------------------------------------------------------------------------------------

    def table(self, el: Element) -> Node:
        head: list[Element] = []
        body: list[Element] = []

        def rows(parent: Element, to: list[Element]) -> None:
            for x in parent:
                if x.tag == "table:table-row":
                    to += [x] * number(x.get("table:number-rows-repeated"), most=1000)
                elif x.tag in ("table:table-header-rows", "table:table-rows", "table:table-row-group"):
                    rows(x, head if x.tag == "table:table-header-rows" else to)
        rows(el, body)
        self.boxed += 1
        lines = [[_Cells(row) for row in part] for part in (head, body)]
        columns = max((len(x.list) for part in lines for x in part), default=0) or 1
        self.cells += columns * (len(head) + len(body))
        if self.cells > CELLS_MAX:
            raise TooComplex
        parts = [[[attr(), cells] for cells in self._grid([x.list for x in part], columns)] for part in lines]
        self.boxed -= 1
        block: Node = {"t": "Table", "c": [attr(), [None, []], [[{"t": "AlignDefault"}, {"t": "ColWidthDefault"}]] * columns, [attr(), parts[0]],
                                           [[attr(), 0, [], parts[1]]], [attr(), []]]}
        self._place(block, [el.get("table:name", "") + "|table"])
        return block

    def _grid(self, rows: list[list[Element | None]], columns: int) -> list[list[Any]]:
        """Every place of the table is filled once. Typst moves all cells behind a gap."""
        taken: set[tuple[int, int]] = set()
        out = []
        for r, row in enumerate(rows):
            cells: list[Any] = []
            for c in range(columns):
                if (r, c) in taken:
                    continue
                el = row[c] if c < len(row) else None
                wide = high = 1
                if el is not None:
                    most, high = number(el.get("table:number-columns-spanned")), max(1, min(number(el.get("table:number-rows-spanned")), len(rows) - r))
                    while wide < most and c + wide < columns and (r, c + wide) not in taken:
                        wide += 1
                    taken |= {(r + y, c + x) for y in range(high) for x in range(wide)}
                cells.append([attr(), {"t": "AlignDefault"}, high, wide, self._inner(el) if el is not None else []])
            out.append(cells)
        return out

    # Inside a paragraph -------------------------------------------------------------------------

    def inside(self, el: Element, line: Line, look: Look) -> None:
        if el.text:
            line.add(el.text, look)
        for x in el:
            self.inline(x, line, look)
            if x.tail:
                line.add(x.tail, look)

    def inline(self, el: Element, line: Line, look: Look) -> None:
        tag, name = el.tag, el.get("text:name", "")
        if tag == "text:span":
            self.inside(el, line, self._shown({**look, **self.styles.look("text", el.get("text:style-name", ""))}, el))
        elif tag == "text:s":
            line.exact(" " * number(el.get("text:c"), most=1000), look)
        elif tag == "text:tab":
            line.exact("\t", look)
        elif tag == "text:line-break":
            line.node(BREAK, look)
        elif tag in ("text:a", "draw:a"):
            self._link(el, line, look)
        elif tag == "text:note":
            body = child(el, "text:note-body")
            line.node({"t": "Note", "c": self._inner(body) if body is not None else []})
        elif tag in ("text:bookmark", "text:bookmark-start", "text:reference-mark", "text:reference-mark-start"):
            line.names.append(name)
            if tag.endswith("-start"):
                line.marks[name] = len(line.runs)
            self.issues["citation"] += citations.unreadable(name)
        elif tag == "text:reference-mark-end":
            self._citation(name, line)
        elif tag == "text:sequence":
            if line.sequence < 0:
                line.sequence = len(line.runs)
            line.names.append(el.get("text:ref-name", ""))
            self.inside(el, line, look)
        elif tag in ("text:bookmark-ref", "text:reference-ref", "text:sequence-ref"):
            self._reference(el, line, look)
        elif tag == "text:bibliography-mark":
            line.node(_cite([{"id": el.get("text:identifier", "")}], text_nodes(words(el))), look)
        elif tag == "office:annotation":
            self.issues["comment"] += 1
        elif tag == "text:ruby":
            for part in el:
                gloss = part.tag == "text:ruby-text" and words(part).strip()
                if gloss:
                    line.exact(f" ({gloss})", look)
                elif part.tag != "text:ruby-text":
                    self.inside(part, line, look)
        elif tag in ("text:hidden-text", "text:hidden-paragraph"):
            self.issues["hidden_text"] += el.get("text:is-hidden") == "true" or bool(el.get("text:string-value")) and not words(el)
            line.add(words(el) or el.get("text:string-value", ""), look)
        elif tag == "math:math":
            self._formula(el, line)
        elif tag.startswith("draw:"):
            self._drawing(el, line, look)
        elif tag in ("text:p", "text:h"):
            line.exact(" ", look)
            self.inside(el, line, look)
        elif tag not in SKIPPED:  # fields, metadata, content controls and whatever a program adds: the text counts
            self.issues["page_number"] += tag in ("text:page-number", "text:page-variable-get")
            self.inside(el, line, look)

    def _link(self, el: Element, line: Line, look: Look) -> None:
        href = el.get("xlink:href", "")
        inner = Line({**line.base, "Underline": True})
        inner.names, inner.lifted, inner.gap = line.names, line.lifted, line.gap
        before = len(line.lifted)
        self.inside(el, inner, look)
        for b in line.lifted[before:] if el.tag == "draw:a" and href else ():  # a picture beside the text
            if b["t"] == "Para":
                b["c"] = [{"t": "Link", "c": [attr(), b["c"], [href.removeprefix("../"), ""]]}]
        if not (nodes := inner.nodes()):
            return
        target = href.removeprefix("../")
        link: Node = {"t": "Link", "c": [attr(), nodes, [target, ""]]} if target else {"t": "Span", "c": [attr(), nodes]}
        line.exact(" " * str(inner.runs[0][1]).startswith(" "), look)
        line.node(link)
        line.exact(" " * str(inner.runs[-1][1]).endswith(" "), look)
        line.gap = inner.gap
        if href.startswith("#"):
            name = unquote(href[1:])
            self.links.append((link, _outline_name(name[:-8]) if name.endswith("|outline") else name))

    def _reference(self, el: Element, line: Line, look: Look) -> None:
        shown, text = el.get("text:reference-format", ""), words(el)
        if shown in ("page", "direction"):
            self.issues["page_number"] += shown == "page"
            return line.add(text, look)
        link: Node = {"t": "Link", "c": [attr(), trimmed(text_nodes(text)), ["", ""]]}
        line.node(link, look)
        self.links.append((link, el.get("text:ref-name", "")))

    def _citation(self, name: str, line: Line) -> None:
        start = line.marks.pop(name, None)
        if start is None or not (items := citations.items(name)):
            return
        nodes = line.nodes(start)
        for item in items:
            self.references.setdefault(item["id"], item["data"])
        del line.runs[start:]
        line.node(_cite(items, nodes))

    def _formula(self, root: Element, line: Line) -> None:
        if any((x.text or "").strip() for x in root.iter() if not x.tag.endswith("annotation")):
            self.math.append(root)
            line.node({"t": "Math", "c": [{"t": "InlineMath"}, str(len(self.math))]})

    def _drawing(self, el: Element, line: Line, look: Look) -> None:
        """A picture in the line stays there. Others, and the text of boxes and shapes, follow behind the paragraph."""
        if el.tag in ("draw:enhanced-geometry", "draw:glue-point"):  # parts of a shape, which counts itself
            return None
        if el.tag == "draw:frame":
            for x in children(el, "draw:object"):
                if (root := self.formula(x)) is not None:
                    return self._formula(root, line)
            if image := self._image(el):
                if el.get("text:anchor-type", "as-char") == "as-char":
                    line.node(image)
                else:
                    line.lifted.append({"t": "Para", "c": [image]})
                self.images[id(image)] = image, [f"{el.get('draw:name', '')}|{kind}" for kind in ("graphic", "ole", "frame")]
                return
        if el.tag == "draw:g":
            for x in el:
                if x.tag.startswith("draw:"):
                    self._drawing(x, line, look)
            return
        boxed, self.boxed = self.boxed, 0
        box = [b for x in (children(el, "draw:text-box") if el.tag == "draw:frame" else [el]) for b in self._inner(x)]
        box += [self.table(x) for x in children(el, "table:table")] if el.tag == "draw:frame" else []
        self.boxed = boxed
        line.lifted += box
        if not box and child(el, "draw:text-box") is None:
            self.issues["drawing"] += 1

    def _image(self, frame: Element) -> Node | None:
        pictures = children(frame, "draw:image")
        if not pictures:
            return None
        replaced = any(x.tag in ("draw:object", "draw:object-ole", "draw:plugin", "draw:applet", "draw:floating-frame") for x in frame)
        source = next((s for p in pictures if (s := self.picture(p, True))), "") or (not replaced and self.picture(pictures[0]))
        if not source:
            return None
        alt = next((words(x).strip() for k in ("svg:desc", "svg:title") for x in children(frame, k) if words(x).strip()), "")
        size = frame.get("svg:width") or frame.get("style:rel-width", "")
        return {"t": "Image", "c": [attr(**({"width": size} if re.fullmatch(r"[0-9.]+(in|cm|mm|pt|px|%)", size) else {})), trimmed(text_nodes(alt)), [source, ""]]}

    # References ---------------------------------------------------------------------------------

    def _resolve(self) -> None:
        """Give every place that a link names an id, and the link its address."""
        used: set[str] = set()
        ids: dict[int, str] = {}
        for link, name in self.links:
            block, content = self.targets.get(name), link["c"][1]
            kind = block["t"] if block else ""
            if block:
                own = block["c"][1] if kind == "Header" else block["c"][0]
                if id(block) not in ids:
                    base = re.sub(r"[^\w.]+", "-", self.titles[id(block)].lower()).strip("-_.") or "section" if kind == "Header" else f"{kind.lower()}:{len(ids)}"
                    own[0] = next(x for n in range(len(used) + 1) if (x := f"{base}-{n}" if n else base) not in used)
                    used.add(own[0])
                    ids[id(block)] = own[0]
                link["c"][2][0] = "#" + own[0]
                text = plain(content)
                if kind == "Header" and not content:
                    link["c"][1] = trimmed(text_nodes(self.titles[id(block)]))
                elif kind != "Header" and (m := re.fullmatch(r"([^\W\d_]+\.?\s+)?([0-9][0-9.]*)", text)):  # main.lua makes it a reference
                    link["c"][1] = text_nodes((f"{kind} " if m[1] else "") + m[2])
            else:
                link["c"][2][0] = "#?"
            if not link["c"][1]:
                self.issues["reference"] += 1
                link["t"], link["c"] = "Span", [attr(), []]


def _outline_name(text: str) -> str:
    """Links to a heading name its text, with or without its number."""
    return re.sub(r"^[\d.\s]+", "", text).strip() + "|outline"


def _is_picture(node: Node) -> bool:
    return node["t"] == "Image" or node["t"] == "Link" and any(map(_is_picture, node["c"][1]))


def _cite(items: list[dict[str, Any]], nodes: list[Node]) -> Node:
    return {"t": "Cite", "c": [[{"citationId": x["id"], "citationPrefix": trimmed(text_nodes(x.get("prefix", ""))), "citationSuffix": trimmed(text_nodes(x.get("suffix", ""))),
                                 "citationMode": {"t": "SuppressAuthor" if x.get("suppress") else "NormalCitation"}, "citationNoteNum": 0, "citationHash": 0} for x in items], nodes]}


class _Cells:
    """The places of a row: a cell, or None where a cell beside or above covers it."""

    def __init__(self, row: Element) -> None:
        self.list: list[Element | None] = []
        for x in row:
            if x.tag in ("table:table-cell", "table:covered-table-cell"):
                self.list += [x if x.tag == "table:table-cell" or len(x) else None] * number(x.get("table:number-columns-repeated"), most=1000)


def _joined(blocks: list[Node], reader: Reader) -> list[Node]:
    """Captions go to their table or picture, lines of code and of a quote become one block."""
    out: list[Node] = []
    k = 0
    while k < len(blocks):
        b, after = blocks[k], blocks[k + 1] if k + 1 < len(blocks) else None
        last = out[-1] if out else None
        k += 1
        if b.pop("inner", False) and last and last["t"] in ("OrderedList", "BulletList"):  # LibreOffice may begin a new list for an inner one
            (last["c"][1] if last["t"] == "OrderedList" else last["c"])[-1].append(b)
        elif b["t"] in ("CodeBlock", "BlockQuote") and last and last["t"] == b["t"]:
            if b["t"] == "CodeBlock":
                last["c"][1] += "\n" + b["c"][1]
            else:
                last["c"] += b["c"]
        elif b["t"] != "Caption":
            out.append(b)
        elif b["pictures"]:
            out.append(_figure(b, b["pictures"], reader))
        else:
            # Above or below? Above, unless that leaves the table or picture before it without a caption of its own.
            following = blocks[k + 1]["t"] if k + 1 < len(blocks) else ""
            before = last if last and _bare(last) else None
            other = after if after and _bare(after) and not (before and following == "Caption") and not (before and before["t"] != after["t"]) else before
            if other is None:
                out.append({"t": "Para", "c": b["c"]})
                continue
            if other is after:
                k += 1
            else:
                out.pop()
            if other["t"] == "Table":
                other["c"][1] = [None, [{"t": "Plain", "c": _caption_text(b, "Table")}]]
                reader._place(other, b["names"])
                out.append(other)
            else:
                out.append(_figure(b, other["c"], reader))
    for b in out:
        if b["t"] == "CodeBlock":
            b["c"][1] = b["c"][1].strip("\n")
    return [b for b in out if b["t"] != "CodeBlock" or b["c"][1].strip()]


def _bare(b: Node) -> bool:
    """A table without a caption, or a paragraph with nothing but pictures."""
    return b["t"] == "Table" and not b["c"][1][1] or b["t"] == "Para" and all(n["t"] in ("Space", "LineBreak") or _is_picture(n) for n in b["c"])


def _caption_text(caption: Node, kind: str) -> list[Node]:
    return [*(text_nodes(kind + " ") if caption["word"] else []), *caption["short"]]


def _figure(caption: Node, pictures: list[Node], reader: Reader) -> Node:
    block: Node = {"t": "Figure", "c": [attr(), [None, [{"t": "Plain", "c": _caption_text(caption, "Figure")}]], [{"t": "Plain", "c": pictures}]]}
    reader._place(block, caption["names"])
    for p in pictures:
        reader._place(block, reader.images.get(id(p), (p, []))[1])
    return block
