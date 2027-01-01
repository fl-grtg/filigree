"""Cells pasted from a spreadsheet become a Typst table; everything else, and Ctrl+Shift+V, pastes as text."""


from e2e.helpers import create_doc, put_source, register, wait_until

EXCEL = """<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:x="urn:schemas-microsoft-com:office:excel">
<head><meta name=ProgId content=Excel.Sheet><style><!--td {font-weight:400;} .xl65 {font-weight:700;} --></style></head>
<body><table border=0 cellpadding=0><!--StartFragment--><col width=64 span=3>
<tr><td class=xl65>Item</td><td class=xl65>Price</td><td class=xl65>Note
  #1</td></tr>
<tr><td>= $x$ *b* _i_ `r` @me &lt;l&gt; [c] \\ ~</td><td align=right>-1,234.50</td><td>https://a.b/c_d // /* -- ...</td></tr>
<tr><td>1. one<br>\n    - two</td><td align=right>7</td><td>&nbsp;</td></tr>
<tr><td colspan=2 rowspan=2>both</td><td>&quot;q&quot; 'a'</td></tr><tr><td>/ T: x</td></tr>
<tr><td colspan=2 style='mso-ignore:colspan'>runs over</td><td>end</td></tr>
<![if supportMisalignedColumns]><tr height=0 style='display:none'><td width=64></td><td></td><td></td></tr><![endif]>
<!--EndFragment--></table></body></html>"""
EXCEL_TEXT = "Item\tPrice\tNote #1\r\nplain\t-1,234.50\turl\r\n"
TABLE = """#table(
  columns: 3,
  align: (auto, right, auto),
  table.header([*Item*], [*Price*], [*Note \\#1*]),
  [\\= \\$x\\$ \\*b\\* \\_i\\_ \\`r\\` \\@me \\<l> \\[c\\] \\\\ \\~], [\\-1,234.50], [https:\\//a.b/c\\_d \\// \\/\\* \\-- \\...],
  [1\\. one \\ \\- two], [7], [],
  table.cell(colspan: 2, rowspan: 2)[both], [\\"q\\" \\'a\\'],
  [\\/ T: x],
  [runs over], [], [end],
)"""


def _text(page):
    return "\n".join(page.locator("#cm .cm-line").all_text_contents())


def _shows(page, text):
    wait_until(page, lambda: _text(page) == text, f"{text!r}, got {_text(page)!r}")


def test_excel_cells_paste_as_a_table_that_compiles(page):
    register(page, "paste_excel")
    create_doc(page, "Sheet")
    put_source(page, "Intro")
    page.evaluate("""([html, text]) => { // the clipboard as Excel fills it: navigator.clipboard would clean up the HTML
        const copy = e => { e.clipboardData.setData('text/html', html); e.clipboardData.setData('text/plain', text); e.preventDefault(); e.stopImmediatePropagation() }
        addEventListener('copy', copy, { capture: true, once: true })
        if (!document.execCommand('copy')) throw Error('copy failed')
    }""", [EXCEL, EXCEL_TEXT])
    page.locator("#cm .cm-content").click()
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.press("ControlOrMeta+V")
    _shows(page, "Intro\n" + TABLE)
    for shown in ("= $x$ *b* _i_ `r` @me <l> [c] \\ ~", "-1,234.50", "https://a.b/c_d // /* -- ...", "- two", "\"q\" 'a'", "/ T: x"):  # compiled, letter by letter
        page.wait_for_function("want => window.__pvText().replace(/\\s/g, '').includes(want)", arg=shown.replace(" ", ""))
    page.keyboard.press("ControlOrMeta+Z")  # first the plain text, then nothing
    _shows(page, "Intro" + EXCEL_TEXT.replace("\r\n", "\n"))
    page.keyboard.press("ControlOrMeta+Z")
    _shows(page, "Intro")
    page.keyboard.press("ControlOrMeta+Shift+V")
    _shows(page, "Intro" + EXCEL_TEXT.replace("\r\n", "\n"))
