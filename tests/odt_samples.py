"""Small OpenDocument texts built from XML, so that the tests need neither LibreOffice nor binary samples."""
import io
import zipfile
from collections.abc import Mapping

NS = " ".join(f'xmlns:{prefix}="urn:oasis:names:tc:opendocument:xmlns:{uri}:1.0"' for prefix, uri in
              {"office": "office", "text": "text", "table": "table", "draw": "drawing", "style": "style", "fo": "xsl-fo-compatible", "svg": "svg-compatible"}.items())
NS += ' xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:loext="urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0"'
MATH = '<math xmlns="http://www.w3.org/1998/Math/MathML"><semantics><mrow>{}</mrow><annotation encoding="StarMath 5.0">{}</annotation></semantics></math>'


def style(name: str, look: str = "", family: str = "text", parent: str = "", more: str = "", inner: str = "") -> str:
    based = f' style:parent-style-name="{parent}"' if parent else ""
    return f'<style:style style:name="{name}" style:family="{family}"{based} {more}><style:text-properties {look}/>{inner}</style:style>'


def list_style(name: str, *formats: str) -> str:
    """One level for each format such as "1." or "•"."""
    return f'<text:list-style style:name="{name}">' + "".join(
        f'<text:list-level-style-bullet text:level="{k}" text:bullet-char="•"/>' if f == "•" else
        f'<text:list-level-style-number text:level="{k}" style:num-format="{f[0]}" style:num-suffix="{f[1:]}"/>' for k, f in enumerate(formats, 1)) + "</text:list-style>"


STYLES = "".join([
    style("Standard", family="paragraph"), *(style(n, 'fo:font-weight="bold"', "paragraph", "Standard") for n in ("Title", "Subtitle", "Heading_20_1", "Heading_20_2", "Table_20_Heading")),
    *(style(n, family="paragraph", parent="Standard") for n in ("Quotations", "Preformatted_20_Text", "Caption")),
    style("Illustration", 'fo:font-style="italic"', "paragraph", "Caption"), style("Table", family="paragraph", parent="Caption"), style("Source_20_Text")])
AUTOMATIC = "".join([
    style("B", 'fo:font-weight="bold"'), style("I", 'fo:font-style="italic"'), style("U", 'style:text-underline-style="solid"'), style("Sub", 'style:text-position="sub 58%"'),
    style("Sup", 'style:text-position="33% 58%"'), style("Hid", 'text:display="none"'), style("PB", 'fo:font-weight="bold"', "paragraph", "Standard"),
    list_style("L", "1.", "a."), list_style("Dot", "•", "•")])


def p(*runs: str, style: str = "Standard") -> str:
    return f'<text:p text:style-name="{style}">{"".join(runs)}</text:p>'


def h(text: str, level: int = 1, more: str = "") -> str:
    return f'<text:h text:style-name="Heading_20_{level}" text:outline-level="{level}" {more}>{text}</text:h>'


def t(text: str, look: str) -> str:
    return f'<text:span text:style-name="{look}">{text}</text:span>'


def items(*contents: str, style: str = "L", more: str = "") -> str:
    return f'<text:list{f" text:style-name={chr(34)}{style}{chr(34)}" if style else ""} {more}>' + "".join(
        c if c.startswith("<text:list-") else f"<text:list-item>{c if c.startswith('<text:') else p(c)}</text:list-item>" for c in contents) + "</text:list>"


def note(text: str) -> str:
    return f'<text:note text:note-class="footnote"><text:note-citation>1</text:note-citation><text:note-body>{p(text)}</text:note-body></text:note>'


def sequence(word: str, n: int, name: str) -> str:
    return f'{word} <text:sequence text:ref-name="ref{name}{n}" text:name="{name}">{n}</text:sequence>'


def ref(kind: str, name: str, text: str, shown: str = "category-and-value") -> str:
    return f'<text:{kind}-ref text:reference-format="{shown}" text:ref-name="{name}">{text}</text:{kind}-ref>'


def picture(href: str, *, anchor: str = "as-char", width: str = "8cm", inside: str = "") -> str:
    return f'<draw:frame text:anchor-type="{anchor}" svg:width="{width}" svg:height="4cm"><draw:image xlink:href="{href}"/>{inside}</draw:frame>'


def formula(number: int) -> str:
    return f'<draw:frame text:anchor-type="as-char"><draw:object xlink:href="./Object {number}"/><draw:image xlink:href="./ObjectReplacements/Object {number}"/></draw:frame>'


def box(*blocks: str) -> str:
    return f'<draw:frame text:anchor-type="paragraph"><draw:text-box>{"".join(blocks)}</draw:text-box></draw:frame>'


def cell(text: str = "", more: str = "") -> str:
    return f"<table:table-cell {more}>{text if text.startswith('<') else p(text) if text else ''}</table:table-cell>"


COVERED = "<table:covered-table-cell/>"


def table(*rows: list[str], head: int = 1, name: str = "Table1") -> str:
    lines = ["<table:table-row>" + "".join(c if c.startswith("<table:") else cell(c) for c in row) + "</table:table-row>" for row in rows]
    top = f"<table:table-header-rows>{''.join(lines[:head])}</table:table-header-rows>" if head else ""
    return f'<table:table table:name="{name}"><table:table-column table:number-columns-repeated="{len(rows[0])}"/>{top}{"".join(lines[head:])}</table:table>'


def odt(body: str, *, media: Mapping[str, bytes] | None = None, math: tuple[tuple[str, str], ...] = (), automatic: str = "", styles: str = "", master: str = "", lang: str = "",
        extra: Mapping[str, str | bytes] | None = None, head: str = "") -> bytes:
    """`math`: (MathML, source) of Object 1, 2, ... `extra`: more parts, or others in their place."""
    speaks = f'<style:default-style style:family="paragraph"><style:text-properties fo:language="{lang[:2]}" fo:country="{lang[3:]}"/></style:default-style>' if lang else ""
    parts: dict[str, str | bytes] = {
        "mimetype": "application/vnd.oasis.opendocument.text",
        "content.xml": f"{head}<office:document-content {NS}><office:automatic-styles>{AUTOMATIC}{automatic}</office:automatic-styles><office:body><office:text>{body}</office:text></office:body></office:document-content>",
        "styles.xml": f"<office:document-styles {NS}><office:styles>{speaks}{STYLES}{styles}</office:styles><office:master-styles><style:master-page>{master}</style:master-page></office:master-styles></office:document-styles>",
        **{f"Pictures/{name}": data for name, data in (media or {}).items()},
        **{f"Object {n}/content.xml": MATH.format(*m) for n, m in enumerate(math, 1)}, **(extra or {})}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, part in parts.items():
            z.writestr(name, part)
    return out.getvalue()
