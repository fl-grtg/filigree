"""Presenting with two windows, the overview, the pen, a blank screen and the phone as remote."""
import re

from helpers import create_doc, put_source, register
from playwright.sync_api import expect

# slide 1 has two steps, marked the way Touying and Polylux do it
DECK = """#set page(width: 320pt, height: 180pt, margin: 20pt)
#let step(n, s) = [
  #metadata((t: "NewSlide")) <pdfpc>
  #metadata((t: "Overlay", v: s)) <pdfpc>
  #metadata((t: "LogicalSlide", v: n)) <pdfpc>
]
#step(1, 0) = Alpha
#metadata[Greet *everyone*] <note>
#pagebreak()
#step(1, 1) = Alpha more
#pagebreak()
#step(2, 0) = Beta
#metadata((t: "Note", v: "Second note")) <pdfpc>
#pagebreak()
#step(3, 0) = Gamma"""
SHOWN = "n => { const p = [...document.querySelectorAll('#preview .pvPage')].filter(p => !p.hidden); return p.length === 1 && p[0].dataset.page === String(n) && !!p[0].dataset.done }"
DARK = "() => getComputedStyle(document.getElementById('presentCover')).backgroundColor === 'rgb(0, 0, 0)' && document.getElementById('presentCover').offsetHeight > 0"

def _deck(page, user, source=DECK, pages=4):
    register(page, user)
    create_doc(page, "Demo talk")
    put_source(page, source)
    expect(page.locator("#preview .pvPage")).to_have_count(pages, timeout=60_000)
    page.wait_for_function("window.__pvIdle()")
    page.click("#presentBtn")
    expect(page.locator("#presentBar")).to_be_attached()
    page.keyboard.press("Home")


def test_phone_remote(page, browser, base_url):
    _deck(page, "e2e_talk5")
    page.keyboard.press("p")
    page.keyboard.press("p")
    page.locator("#presentRemote").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#presentLink code")).to_contain_text("/?remote")
    expect(page.locator("#presentLink .rmCode svg")).to_be_visible()

    with browser.new_context(base_url=base_url, viewport={"width": 390, "height": 780}, has_touch=True, is_mobile=True) as ctx:
        phone = ctx.new_page()
        phone.goto("/?remote")  # signed out: the usual sign-in comes first
        phone.fill("#u", "e2e_talk5")
        phone.fill("#p", "pass1234pass")
        phone.click("#go")
        expect(phone.locator("#remote .rpPlace")).to_have_text("1 / 3 · Step 1 of 2")
        expect(phone.locator("#remote .rpNotes")).to_have_text("Greet everyone")
        expect(phone.locator("#remote .rpPic")).to_have_attribute("src", re.compile("^data:image/jpeg"))
        expect(page.locator("#presentLink")).to_have_count(0)  # connected: the code leaves the screen
        phone.tap("#remoteNext")
        page.wait_for_function(SHOWN, arg=2)
        phone.tap("#remoteNext")
        expect(phone.locator("#remote .rpPlace")).to_have_text("2 / 3")
        expect(phone.locator("#remote .rpNotes")).to_have_text("Second note")
        phone.tap("#remoteBack")
        page.wait_for_function(SHOWN, arg=2)
        phone.tap("#remoteBlack")
        page.wait_for_function(DARK)
        expect(phone.locator("#remoteBlack")).to_have_attribute("aria-pressed", "true")

    page.keyboard.press("Escape")
    page.wait_for_function("async () => (await fetch('/api/talk')).status === 404")
