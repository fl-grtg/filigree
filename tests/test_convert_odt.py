"""OpenDocument imports with Pandoc and Typst. Skipped without Pandoc; CI installs it (REQUIRE_PANDOC).

Each test converts one file that covers many features, because starting the programs takes most of the time."""
import io
import json
import zipfile
from html import escape
from pathlib import Path
from xml.etree.ElementTree import Element

import pytest
from docx_samples import png
from odt_samples import (
    COVERED,
    NS,
    box,
    cell,
    formula,
    h,
    items,
    list_style,
    note,
    odt,
    p,
    picture,
    ref,
    sequence,
    style,
    t,
    table,
)

pytest.importorskip("pypdf")
from test_convert import failure, listener, pdf_words, run  # noqa: F401  # skips without Pandoc 3.15

from backend import convert, pandoc
from backend.odt import project

LIBREOFFICE = Path(__file__).parent / "fixtures" / "odt" / "libreoffice.odt"
E_M = ("<mi>E</mi><mo>=</mo><msup><mi>m</mi><mn>2</mn></msup>", "E = m^2")
BROKEN = ("<mfrac><mi>a</mi></mfrac>", 'a over "')
CHAPTERS = ('<text:outline-style style:name="Outline"><text:outline-level-style text:level="1" style:num-format="1"/>'
            '<text:outline-level-style text:level="2" style:num-format="1" text:display-levels="2"/></text:outline-style>')


def test_a_file_from_libreoffice(tmp_path):
    """Written by LibreOffice itself, with a feature of every kind."""
    text, out = run("odt", LIBREOFFICE.read_bytes(), tmp_path)
    assert text.replace("\r\n", "\n") == """\
#set document(title: [Wärme in Schichten])
#set text(lang: "de", region: "DE")
#set math.equation(numbering: "(1)")

#align(center)[
  #title()

  Ein Bericht
]

#outline()

= Einleitung
<einleitung>
Der *Fluss* in _Schichten_ ist #underline[wichtig] und "klein", H#sub[2]O. Siehe @fig-1, @tbl-1 und #link(<einleitung>)[Einleitung] sowie #link("https://example.org/a_b")[die Seite].#footnote[Nur fest.] Mehr#footnote[Ganz am Ende.]

Die Formel $k = 1 / 2 C v upright(Lambda)$ steht im Satz.

#math.equation(block: true, numbering: none, $ R = frac(upright(Delta) T, q) + sum_(i = 1)^n x_i^2 $)

$ mat(delim: #none, a, b; c, d) = sqrt(x) $

== Listen
+ eins
  + darunter
+ zwei

- Punkt
  - Unterpunkt

= Ergebnis
#figure(
  table(
    columns: 3,
    table.header([Probe], table.cell(colspan: 2)[Wert]),
    [Al], [12], [13],
    table.cell(rowspan: 2)[Cu], [unten], [],
    [14], [15],
  ),
  caption: [Messwerte],
) <tbl-1>

Text beim Bild.

#figure(
  image("images/image1.png", width: 38%, alt: "Ein blaues Rechteck"),
  caption: [Ein Bild],
) <fig-1>

Absatz mit Textfeld.

Ein Textfeld \\ mit zwei Absätzen

Ein Bild #box(image("images/image1.png", width: 38%)) im Satz.

Absatz mit Formen.

In der Form

Mit Kommentar.

Sichtbar versteckt Ende.

Diagramm.

```
x = 1
  y = 2
```

#quote(block: true)[
Ein Zitat.
]

Neu eingefügt.
"""
    assert out["issues"] == {"comment": 1, "drawing": 2, "header_footer": 1, "hidden_text": 1, "tracked_change": 1}
    assert [name for name, _ in out["images"]] == ["images/image1.png"]


def test_references_citations_and_chapter_numbers(tmp_path):
    source = {"id": 7, "type": "book", "title": "Films", "author": [{"family": "Weber", "given": "A."}], "issued": {"date-parts": [["2020"]]}, "abstract": None}
    mark = escape("ZOTERO_ITEM CSL_CITATION " + json.dumps({"citationItems": [{"uris": ["http://zotero.org/users/1/items/AB"], "locator": "5", "itemData": source}]}) + " RND1")
    odd = escape("ZOTERO_ITEM CSL_CITATION " + json.dumps({"citationItems": [{"uris": ["B"], "itemData": {"id": 8, "type": "book", "title": "Odd", "author": "Doe"}}]}))
    body = "".join([
        "<text:illustration-index><text:index-body><text:index-title>" + p("Bilder") + "</text:index-title>" + p("Ein Bild 3") + "</text:index-body></text:illustration-index>",
        h("Einleitung"), p("Siehe ", ref("sequence", "refTabelle1", "Tabelle 1"), ", ", ref("sequence", "refAbbildung1", "1", "value"), ", S. ", ref("sequence", "refAbbildung1", "3", "page"),
                           f'; <text:reference-mark-start text:name="{mark}"/>(Weber 2020, 5)<text:reference-mark-end text:name="{mark}"/>.'),
        h("Teil", 2), h("Ergebnis"), p(sequence("Tabelle", 1, "Tabelle"), ": Werte", style="Table"), table(["a", "b"], ["c", "d"]),
        p(picture("Pictures/a.png"), style="Illustration"), p(sequence("Abbildung", 1, "Abbildung"), ": Ein Bild", style="Illustration"),
        p("Auch <text:a xlink:href='#2.Ergebnis|outline'>dort</text:a>, <text:a xlink:href='#Table1|table'>da</text:a> und <text:a xlink:href='#weg'>weg</text:a>."),
        p(f'<text:reference-mark-start text:name="{odd}"/>(Doe)<text:reference-mark-end text:name="{odd}"/>'),
        h("Literatur"), f'<text:section text:name="ZOTERO_BIBL {{}} CSL_BIBLIOGRAPHY">{p("Weber, A. (2020). Films.")}</text:section>'])
    text, out = run("odt", odt(body, media={"a.png": png()}, styles=CHAPTERS, lang="de-AT"), tmp_path)
    assert '#set text(lang: "de", region: "AT")\n#set heading(numbering: "1.1")' in text
    assert "Bilder\n\n#outline(title: none, target: figure.where(kind: image))\n\n= Einleitung\nSiehe @tbl-1, #ref(<fig-1>, supplement: none), S. 3; @weber2020[p. 5]." in text
    assert "== Teil\n" in text and "= Ergebnis\n<ergebnis>\n" in text and ") <tbl-1>" in text and "caption: [Ein Bild],\n) <fig-1>" in text
    assert "Auch #link(<ergebnis>)[dort], #link(<tbl-1>)[da] und weg." in text
    assert text.endswith('= Literatur\n#bibliography("references.bib", title: none, style: "apa")\n') and out["bibliography"].startswith("@book{weber2020,")
    assert "title = {Odd}" in out["bibliography"]  # data that Pandoc cannot read: the title is left, and the rest of the document
    assert out["issues"] == {"link_target": 1, "page_number": 1, "source_reduced": 1}


def test_lists_tables_and_captions(tmp_path):
    numbered = list_style("WWNum1", "1.")
    body = "".join([
        items(h("Kapitel"), style="WWNum1"), p("x"), items(h("Zweites"), style="WWNum1", more='text:continue-numbering="true"'),
        items("eins", items("innen", style=""), "zwei"), p("dazwischen"), items("drei", "<text:list-header>" + p("ohne Nummer") + "</text:list-header>", more='text:continue-numbering="true"'),
        items("vier", p("fünf", note("N").replace(p("N"), items("in der Note"))), more='text:continue-numbering="true"'), p("dann"), items("sechs", more='text:continue-numbering="true"'),
        items("Punkt", style="Dot"), items(items("Unterpunkt", style=""), style="Dot"), items("fremd", style="gone"),
        table([cell("A", 'table:number-rows-spanned="9" table:number-columns-spanned="2"'), COVERED, "B"], ["nicht verdeckt", "", "C"], ["D"], name="T1"),
        p("Tabelle 1. Unten", style="Table"), table(["E", "F"], ["G", "H"], name="T2"), p(sequence("Tabelle", 2, "Tabelle"), " Auch unten", style="Table"),
        p("Tabelle ohne Zahl", style="Table"), table(["I"], ["J"], name="T3"), p(sequence("Versuch", 1, "Versuch"), " zeigt etwas"), p('<text:a xlink:href="">ohne Ziel</text:a>'), "<table:table/>", p("Anhang, ", sequence("Tabelle", 3, "Tabelle"), ": Lang", style="Table"), p("Ende")])
    text, out = run("odt", odt(body, automatic=numbered), tmp_path)
    assert '#set heading(numbering: "1.1")' in text and "= Kapitel\nx\n\n= Zweites\n" in text
    assert "+ eins\n  + innen\n+ zwei\n\ndazwischen\n\n3. drei\n\n  ohne Nummer" in text and "4. vier\n+ fünf#footnote" in text and "\n6. sechs\n" in text
    assert "- Punkt\n  - Unterpunkt\n" in text and "- fremd" in text
    assert "table.header(table.cell(colspan: 2)[A], [B]),\n    [nicht verdeckt], [], [C],\n    [D], [], []," in text
    assert text.index("[Unten]") < text.index("[E]") < text.index("[Auch unten]") and "caption: [Tabelle ohne Zahl]" in text and "Anhang, Tabelle 3: Lang" in text and "\nVersuch 1 zeigt etwas\n" in text
    assert out["issues"] == {}


def test_everything_else_keeps_its_text_or_is_counted(tmp_path):
    body = "".join([
        p(formula(1), "<text:tab/>(1)"), p("Satz ", formula(1), " und ", formula(2), " und ", formula(9)),
        p(box(p("Kasten"), items("Liste")), "Neben"), p('<draw:g><draw:custom-shape><text:p>Form</text:p><draw:enhanced-geometry/></draw:custom-shape><draw:line/></draw:g><draw:control/>'),
        p(picture("gone.png"), " ", picture("http://127.0.0.1/a.png"), " ", picture("Pictures/b.emf"), " ", picture("Pictures/a.png", width="1e9cm")),
        p("Neben dem Bild", picture("./Pictures/a.png", anchor="paragraph", inside="<svg:title>Logo</svg:title>")),
        p('<draw:a xlink:href="https://e.org/logo">', picture("Pictures/a.png", anchor="paragraph"), "</draw:a>Logo daneben"),
        '<text:section text:name="ZOTERO_BIBL {}">' + p("Weber ohne Daten") + "</text:section>",
        p("<office:annotation><text:p>geheim</text:p></office:annotation>Kommentiert", "<text:ruby><text:ruby-base>漢</text:ruby-base><text:ruby-text>kan</text:ruby-text></text:ruby>"),
        p("Seite <text:page-number>7</text:page-number> von <text:page-count>9</text:page-count> <loext:content-control>Feld</loext:content-control>"), p(t("unsichtbar", "Hid")),
        "<text:section text:name='s' text:display='none'>" + p("auch versteckt") + "</text:section>", "<text:section text:name='t'>" + p("offen") + "</text:section>",
        "<text:alphabetical-index><text:alphabetical-index-source/><text:index-body>" + p("Begriff 3") + "</text:index-body></text:alphabetical-index>",
        p('<text:bibliography-mark text:identifier="AB">[AB]</text:bibliography-mark> <text:bookmark-start text:name="ZOTERO_BREF_x"/>(Alt)<text:bookmark-end text:name="ZOTERO_BREF_x"/> ', ref("bookmark", "x", "")),
        p("def f():", style="Preformatted_20_Text"), p(style="Preformatted_20_Text"), p('<text:s text:c="4"/>pass', style="Preformatted_20_Text"), p("Zitat", style="Quotations"), p("Zweiter", style="Quotations"),
        p("a ", t("code  ", "Source_20_Text"), "b", t(" fett" + t(" schräg ", "I"), "B"), "x", t("2", "Sup"), t("und/oder", "B"), "/", note("<text:a xlink:href='https://e.org'>fest</text:a>")), p("END")])
    text, out = run("odt", odt(body, media={"a.png": png(), "b.emf": b"\x01\0\0\0" + b"\0" * 60}, math=(E_M, BROKEN), master="<style:header>" + p() + "</style:header>"), tmp_path)
    assert '#set math.equation(numbering: "(1)")' in text and "\n$ E = m^2 $\n" in text and 'Satz $E = m^2$ und `a over "` und' in text
    for wanted in ("Neben\n\nKasten\n\n+ Liste", "\n\nForm\n\n", "漢 (kan)", 'Logo daneben\n\n#link("https://e.org/logo")[#box(image("images/image2.png", width: 50%))]', "Weber ohne Daten", "Seite 7 von 9 Feld", "unsichtbar", "auch versteckt", "offen", "Begriff 3", "\\[AB\\]", "(Alt)",
                   "```\ndef f():\n\n    pass\n```", "#quote(block: true)[\nZitat\n\nZweiter\n]", "a `code` b", 'Neben dem Bild\n\n#image("images/image2.png", width: 50%, alt: "Logo")'):
        assert wanted in text, wanted
    words = pdf_words(tmp_path)
    assert "geheim" not in text and "bfettschrägx2und/oder/" in words and "END" in words
    assert out["issues"] == {"citation": 2, "comment": 1, "drawing": 3, "formula": 1, "hidden_text": 2, "image_format": 1, "image_missing": 1, "image_remote": 1, "page_number": 2, "reference": 1}


def test_matrices_without_brackets(tmp_path):
    """Pandoc writes them as rows, which break the line in the middle of a formula."""
    cells = "<mtr><mtd><mi>a</mi></mtd><mtd><mi>b</mi></mtd></mtr><mtr><mtd><mi>c</mi></mtd><mtd><mi>d</mi></mtd></mtr>"
    column = "<mtable><mtr><mtd><mi>a</mi></mtd></mtr><mtr><mtd><mi>b</mi></mtd></mtr></mtable>"
    brace = '<mrow><mo fence="true" form="prefix" stretchy="true">{</mo><mrow>%s</mrow><mo fence="true" form="postfix" stretchy="true"></mo></mrow>'
    formulas = tuple((m, "") for m in (f"<mi>A</mi><mo>=</mo><mtable>{cells}</mtable>", f"<mi>v</mi><mo>=</mo>{column}", column, "<mi>f</mi><mo>=</mo>" + brace % column))
    text, out = run("odt", odt("".join(p(formula(n + 1)) for n in range(4)), math=formulas), tmp_path)
    assert "$ A = mat(delim: #none, a, b; c, d) $" in text and "$ v = vec(delim: #none, a, b) $" in text and "$ a\\\nb $" in text and '$ f = cases(delim: "{", a & , b & ) $' in text


def test_a_picture_is_stored_once_however_its_name_is_written(tmp_path):
    with zipfile.ZipFile(io.BytesIO(odt("", media={"a.png": png()}))) as source:
        package = project.Package(source, tmp_path)
        names = {package.picture(Element("draw:image", {"xlink:href": x}), True) for x in ("Pictures/a.png", "./Pictures/A.png", "Pictures/%61.png", "x/../pictures/a.PNG")}
    assert names == {"image1"} and len(list(tmp_path.iterdir())) == 1  # copies would fill the disk


def test_odt_bombs_stop_early(tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(convert, "EXPORT_MAX", 1_000_000)
        m.setattr(pandoc, "limited", lambda *a: pytest.fail("the archive must be refused before anything reads it"))
        assert failure("odt", odt(p("A" * 1_100_000)), tmp_path) == "too_large_unpacked"
    with monkeypatch.context() as m:
        m.setattr(convert, "ODT_PARTS_MAX", 20)
        assert failure("odt", odt("", extra={f"Pictures/{i}.png": b"x" for i in range(21)}), tmp_path) == "too_large_unpacked"
    sheet = f"<office:document-content {NS}><office:body><office:spreadsheet/></office:body></office:document-content>"
    for bad in (b"no zip", odt("", extra={"../evil.xml": "x"}), odt("", extra={"content.xml": b"\x8f\x1c encrypted"}), odt("", extra={"content.xml": sheet}), odt("", extra={"CONTENT.xml": "x"})):
        assert failure("odt", bad, tmp_path) == "invalid_file"


def test_odt_reads_no_file_and_no_address(tmp_path, listener):  # noqa: F811
    url, asked = listener
    secret = tmp_path / "secret.txt"
    secret.write_text("CANARY")
    pictures = [picture(x) for x in (f"{url}/a.png", secret.as_uri(), secret.as_posix(), "../" * 20 + secret.as_posix(), "image1", "../input.json")]
    linked = f'<draw:frame><draw:object xlink:href="{secret.as_uri()}"/></draw:frame><text:section><text:section-source xlink:href="{url}/s"/></text:section>'
    text, out = run("odt", odt(p(*pictures) + linked + p("#panic(1) `#panic(2)` ", t("#panic(3)", "Source_20_Text"))), tmp_path)
    assert asked == [] and "CANARY" not in text and out["images"] == [] and out["issues"] == {"image_remote": 2, "image_missing": 4, "drawing": 1}
    # A formula goes through Pandoc's HTML reader, which loads frames. This one hides in the name of a namespace.
    frame = escape(f"a:></math></p><iframe src='{url.replace(':', '&#58;')}/f'></iframe><x ")
    run("odt", odt(p(formula(1)), math=((f'<mi>a</mi><x:y xmlns:x="{frame}"/>', "a"),)), tmp_path)
    assert asked == []
    entity = f'<!DOCTYPE d [<!ENTITY x SYSTEM "{secret.as_uri()}"><!ENTITY y SYSTEM "{url}/y">]>'
    data = odt(p("&x;&y;"), head=entity)
    assert failure("odt", data, tmp_path) == "invalid_file" and asked == []


@pytest.mark.parametrize("body,head,codes", [
    (p("&l9;"), "<!DOCTYPE d [<!ENTITY l0 'lol'>" + "".join(f"<!ENTITY l{i} '{f'&l{i - 1};' * 10}'>" for i in range(1, 10)) + "]>", ("invalid_file", "too_complex")),
    ("<text:section>" * 50_000 + "</text:section>" * 50_000, "", ("too_complex",)),
    (table(*[[cell("x", 'table:number-columns-repeated="999999999"')]] * 200), "", ("too_complex",)),
    (p('<text:s text:c="999999999"/>' * 400_000), "", ("too_complex", "conversion_timeout")),
], ids=["entities", "depth", "cells", "spaces"])
def test_memory_and_time_of_an_odt_are_limited(tmp_path, monkeypatch, body, head, codes):
    monkeypatch.setattr(pandoc, "TIMEOUT_S", 8.0)
    monkeypatch.setattr(pandoc, "MEM_BYTES", 300_000_000)
    assert failure("odt", odt(body, head=head), tmp_path) in codes


def test_styles_that_name_each_other(tmp_path):
    loop = style("X", 'fo:font-weight="bold"', parent="Y") + style("Y", 'fo:font-style="italic"', parent="X")
    assert run("odt", odt(p(t("a", "X"), " ", t("b", "nowhere")), automatic=loop), tmp_path)[0].strip() == "*_a_* b"
