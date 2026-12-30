"""Check before submitting: the list of what is still wrong, with a jump to every place."""
import re

from helpers import doc_project, put_file, put_source, register_api, wait_doc_sync
from playwright.sync_api import expect

MAIN = '= Report\nAs @one says, see @lost.\n#include "parts/end.typ"\n#bibliography("refs.bib")'
PART = "== End\nTODO: write the end"
BIB = "@book{one, title={First}}\n@book{two, title={Second}}"


def _project(page, user, main=MAIN):
    register_api(page, user)
    did = page.request.post("/api/docs/create", data={"title": "Report", "content": main}).json()["id"]
    pid = doc_project(page.request, did)
    for path, text in (("parts/end.typ", PART), ("refs.bib", BIB)):
        assert put_file(page.request, pid, path, text).ok
    page.goto("/")
    page.locator(".wDocTile", has_text="Report").click()
    wait_doc_sync(page)


def _caret_in(page, text):
    page.wait_for_function("text => getSelection().anchorNode?.parentElement?.closest('.cm-line')?.textContent.includes(text)", arg=text)


def _rows(page):
    return page.locator("#checkPop .inItem .ln")


def test_list_stays_open_while_the_problems_are_fixed(page):
    _project(page, "e2e_check")
    page.click("#exportBtn")
    page.get_by_role("menuitem", name="Check before submitting").click()
    expect(_rows(page)).to_have_text(["@lost leads nowhere: no label or source has this name", "Leftover note: TODO: write the end", "Never cited: Second"])
    expect(page.locator("#checkPop .inDay")).to_have_text(["Must fix · 1", "Worth a look · 1", "For your information · 1"])

    _rows(page).nth(1).click()  # in another file
    expect(page.locator("#title")).to_have_text(re.compile(r"^parts/end\s*\.typ$"))
    _caret_in(page, "TODO: write the end")
    put_source(page, "== End\nDone.")
    expect(page.locator("#checkPop")).to_be_visible()

    _rows(page).nth(0).click()  # back in the document
    _caret_in(page, "@lost")
    put_source(page, MAIN.replace("@lost", "@two"))
    page.locator("#checkPop").get_by_role("button", name="Check again").click()
    expect(page.locator("#checkPop .histEmpty")).to_contain_text("Nothing found")
    expect(page.locator("#checkPop .checkNote")).to_have_text("The PDF/A export works.")
    page.keyboard.press("Escape")
    expect(page.locator("#checkPop")).to_be_hidden()


def test_phone_reaches_the_check_and_sees_the_place(browser, base_url):
    with browser.new_context(base_url=base_url, locale="en-US", is_mobile=True, has_touch=True, viewport={"width": 360, "height": 740}) as context:
        page = context.new_page()
        _project(page, "e2e_check_phone")
        page.locator("#menuMore").tap()
        page.locator("#menu").get_by_role("menuitem", name="Export").tap()
        page.locator("#menu").get_by_text("Check before submitting").tap()
        expect(_rows(page)).to_have_count(3)
        assert page.evaluate("innerWidth") == 360
        _rows(page).nth(1).tap()
        expect(page.locator("#checkPop")).to_be_hidden()  # the sheet would cover the text
        expect(page.locator("#cm .cm-line", has_text="TODO: write the end")).to_be_in_viewport()
