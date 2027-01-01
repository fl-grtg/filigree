"""Text on the preview pages: select, copy, comment, and selections shown live on the other side."""

from playwright.sync_api import Page, expect

from e2e.helpers import open_project, put_file, register

MAIN = """#set page(width: 12cm, height: 9cm, header: [Annual sheet])
#let product = "Lumen"
= Report
The lamp #product saves energy in the harbour office.

#for city in ("Berlin", "Paris") [The team in #city measured twice. ]

- Replace all lamps

#include "chapter.typ"
"""
CHAPTER = 'The staff noticed the difference at once.\n\n#align(right, "Filed in May")'

# Screen box of a printed text, scrolled into view once: {x0, y0, x1, y1}.
_BOX = """([text, nth]) => {
  const P = window.__paper?.now()
  if (!P) return null
  const chars = [...text]; let i = -1
  for (let k = 0; k <= nth; k++) i = P.units.findIndex((_, j) => j > i && chars.every((c, n) => P.units[j + n]?.s === c))
  if (i < 0) return null
  const boxes = __paper.boxes(i, i + chars.length), pv = document.querySelector('#preview'), r = pv.getBoundingClientRect()
  let a = __paper.spot(boxes, false)
  if (a.top < r.top + 70 || a.bottom > r.bottom - 90) { pv.scrollTop += a.top - r.top - r.height / 2; a = __paper.spot(boxes, false) }
  const b = __paper.spot(boxes, true)
  return { x0: a.left, y0: (a.top + a.bottom) / 2, x1: b.right, y1: (b.top + b.bottom) / 2 }
}"""


def _box(page: Page, text: str, nth: int = 0) -> dict:
    page.wait_for_function("window.__pvIdle()")
    return page.wait_for_function(_BOX, arg=[text, nth]).json_value()


def _drag(page: Page, text: str, nth: int = 0, *, release: bool = True) -> str:
    box = _box(page, text, nth)
    page.mouse.move(box["x0"] + 0.5, box["y0"])
    page.mouse.down()
    page.mouse.move(box["x0"] + 8, box["y0"])
    page.mouse.move(box["x1"] - 0.3, box["y1"], steps=4)
    if release:
        page.mouse.up()
    return page.evaluate("window.__paper.text()")


def _marks(page: Page) -> list[str]:
    return page.evaluate("""() => __paper.marks.flatMap(m => m.places.map(o =>
        __paper.now().units.slice(o.from, o.to).map(u => u.s).join('')))""")


def _comment(page: Page, text: str) -> dict:
    page.click("#pvComment")
    expect(page.locator("#pvNew")).to_be_focused()
    page.keyboard.type(text)
    with page.expect_response(lambda r: r.url.endswith("/comments") and r.request.method == "POST") as sent:
        page.keyboard.press("Enter")
    assert sent.value.ok, sent.value.text()
    expect(page.locator("#pvCard")).to_be_hidden()
    data = sent.value.request.post_data_json
    assert data
    return data


def _project(page: Page) -> str:
    pid = page.request.post("/api/projects", data={"title": "Paper"}).json()["id"]
    assert page.request.post(f"/api/projects/{pid}/docs", data={"title": "Main", "content": MAIN}).ok
    assert put_file(page.request, pid, "chapter.typ", CHAPTER).ok
    return pid


def _open(page: Page) -> None:
    page.reload()
    open_project(page, "Paper")
    page.wait_for_function("window.__paper.now()", timeout=60_000)


def test_select_copy_and_comment_on_the_page(ctx):
    ctx.grant_permissions(["clipboard-read", "clipboard-write"])
    page = ctx.new_page()
    register(page, "paper_solo")
    _project(page)
    _open(page)

    assert _drag(page, "lamp Lumen saves") == "lamp Lumen saves"
    page.keyboard.press("ControlOrMeta+c")
    page.wait_for_function("navigator.clipboard.readText().then(t => t === 'lamp Lumen saves')")
    expect(page.locator("#cm .cmPaperSel").first).to_be_visible()  # the same passage in the source
    sent = _comment(page, "Which one?")
    assert (sent["quote"], sent["anchor_quote"]) == ("lamp Lumen saves", "lamp #product saves")

    _drag(page, "team in Paris")  # the second copy a loop printed
    assert _comment(page, "Only here")["occurrence"] == 2
    _drag(page, "noticed the difference")  # text of another file
    assert _comment(page, "Really?")["path"] == "chapter.typ"
    expect(page.locator("#title")).to_have_text("chapter.typ")
    expect(page.locator("#tabs button.tab[aria-selected=true]")).to_have_attribute("title", "/chapter.typ")  # the editor followed

    wanted = ["lamp Lumen saves", "noticed the difference", "team in Paris"]
    page.wait_for_function("window.__paper.marks.length === 3")
    assert sorted(_marks(page)) == wanted
    page.reload()  # the app opens the same document again by itself
    page.wait_for_function("window.__paper?.now()", timeout=60_000)
    page.wait_for_function("window.__paper.marks.length === 3")
    assert sorted(_marks(page)) == wanted

    box = _box(page, "Paris")
    page.mouse.click(box["x0"] + 4, box["y0"])
    expect(page.locator("#pvCard")).to_contain_text("Only here")
    page.locator("#pvCard .acts button").first.click()  # done
    expect(page.locator("#pvCard")).to_be_hidden()
    page.wait_for_function("window.__paper.marks.length === 2")

    box = _box(page, "harbour")  # a double-click selects the word
    page.mouse.dblclick(box["x0"] + 4, box["y0"])
    assert page.evaluate("window.__paper.text()") == "harbour"
    expect(page.locator("#cm .cmPaperSel")).to_have_text("harbour")
    expect(page.locator("#preview")).to_be_focused()  # Ctrl+C copies the word
