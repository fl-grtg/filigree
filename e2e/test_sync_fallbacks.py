"""Klick-Sync für Text ohne eigene Buchstaben im Quelltext und für Link-Ziele.

Erzeugter Text (#lorem, Funktionen, Schleifen), Literaturverzeichnis-Felder,
getrennte Wörter, Überschriften mit Markup sowie Links auf Abbildung,
Gleichung, Zitat und Fußnote. Die Brüche sind gegen das Typst-0.15.1-Layout
vermessen; ein Toolchain-Wechsel soll hier laut scheitern.
"""
import re
import struct
import zlib

from helpers import create_doc, preview_click, put_file, put_source, register
from playwright.sync_api import expect

PREVIEW_TIMEOUT = 60_000

MAIN = """#set text(lang: "de")
#set par(justify: true)
#set heading(numbering: "1.1")
#set math.equation(numbering: "(1)")
#let greet(name) = [Hallo #name Freund]
#outline()
= Ergebnisse *Fett* Teil
Die Rechtsschutzversicherungsgesellschaften verhandeln Arbeitsunfähigkeitsbescheinigungen täglich und schreiben lange Briefe an alle Versicherten im ganzen Land.

#greet("Wanda")

#for p in ("Ada", "Grace") [Person #p gelistet. ]

#lorem(20)

Ein Satz mit Fußnote#footnote[Der Fußnotentext steht unten.] im Absatz.
$ E = m c^2 $ <einstein>
Siehe @einstein und @fig sowie @knuth hier.
#figure(image("dot.png", width: 60pt), caption: [Punktbild klein]) <fig>
#bibliography("refs.bib")
"""
LINES = MAIN.split("\n")

BIB = b"""@book{knuth,
  title={The TeXbook},
  author={Knuth, Donald},
  year={1984},
  publisher={Addison-Wesley}
}
"""

def _png(w=32, h=12):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    raw = b''.join(b'\x00' + b'\x1e\x1e\x1e' * w for _ in range(h))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def _pos(page):
    pos = page.locator("#pos")
    m = re.match(r"Line (\d+), column (\d+)", pos.text_content())
    assert m, "status line has no line:column"
    return int(m.group(1)), int(m.group(2)) - 1  # 0-based column


def _project(page, title):
    return next(d for d in page.request.get('/api/docs').json()['own'] if d['title'] == title)


def _setup(page, slug, title, source, files=()):
    register(page, slug)
    create_doc(page, title)
    if files:
        doc = _project(page, title)
        for name, _mime, data in files:
            assert put_file(page.request, doc['project_id'], name, data).ok
        page.reload()
        page.locator('aside .doc.sub', has_text=title).first.click()
    put_source(page, source)
    expect(page.locator('#preview .pvPage[data-done] canvas').first).to_be_visible(timeout=PREVIEW_TIMEOUT)


_click = preview_click


def _fixture(page, slug):
    _setup(page, slug, 'Fallback sync doc', MAIN, files=(
        ('dot.png', 'image/png', _png()),
        ('refs.bib', 'text/plain', BIB),
    ))


def test_reference_links_and_bibliography_entries_jump_to_their_target(page):
    _fixture(page, 'e2e_sync_links')

    _click(page, 1, 0.3400, 0.3609)  # "Abbildung 1" -> the figure, not the paragraph above it
    line, col = _pos(page)
    assert line == 19, f"figure link: Ln {line}:{col}"

    _click(page, 1, 0.2100, 0.3609)  # "Gleichung 1" -> the formula, not the paragraph after it
    line, col = _pos(page)
    assert line == 17, f"equation link: Ln {line}:{col}"

    _click(page, 1, 0.1371, 0.9103)  # footnote back-link: beside its #footnote call
    line, col = _pos(page)
    assert line == 16 and abs(col - LINES[15].index('#footnote')) <= 1, f"footnote back-link: Ln {line}:{col}"

    _click(page, 1, 0.4496, 0.3609)  # "[1]" -> the entry in refs.bib
    expect(page.locator('.bibKey .bibPiece')).to_have_text('knuth')

    _click(page, 1, 0.3627, 0.4741)  # "Addison" of ". Addison-Wesley, 1984." in the list
    expect(page.locator('.bibKey .bibPiece')).to_have_text('knuth')
