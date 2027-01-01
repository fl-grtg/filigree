"""Check before submitting: the list of what is still wrong, with a jump to every place."""

from helpers import doc_project, put_file, register_api, wait_doc_sync
from playwright.sync_api import expect

MAIN = '= Report\nAs @one says, see @lost.\n#include "parts/end.typ"\n#bibliography("refs.bib")'
PART = "== End\nTODO: write the end"
BIB = "@misc{one, title={First}}\n@misc{two, title={Second}}"


def _project(page, user, main=MAIN, bib=BIB):
    register_api(page, user)
    did = page.request.post("/api/docs/create", data={"title": "Report", "content": main}).json()["id"]
    pid = doc_project(page.request, did)
    for path, text in (("parts/end.typ", PART), ("refs.bib", bib)):
        assert put_file(page.request, pid, path, text).ok
    page.goto("/")
    page.locator(".wDocTile", has_text="Report").click()
    wait_doc_sync(page)
    return pid


def _caret_in(page, text):
    page.wait_for_function("text => getSelection().anchorNode?.parentElement?.closest('.cm-line')?.textContent.includes(text)", arg=text)


def _rows(page):
    return page.locator("#checkPop .inItem .ln")


def test_a_click_elsewhere_closes_the_list_but_working_in_the_text_does_not(page):
    _project(page, "e2e_check_close")
    check, line = page.locator("#checkPop"), page.locator("#cm .cm-line").first
    page.keyboard.press("Control+K")
    page.keyboard.type(">Check before")
    page.locator(".quickOpen .navRow", has_text="Check before submitting").click()
    expect(_rows(page)).to_have_count(3)  # the click on the command does not count as one elsewhere
    line.click()  # only looked at
    expect(check).to_be_hidden()
    page.evaluate("openSubmitCheck()")
    _rows(page).nth(0).click()
    _caret_in(page, "@lost")
    line.click()
    page.keyboard.type("x")
    expect(line).to_contain_text("x")
    expect(check).to_be_visible()
    page.locator("#title").click()
    expect(check).to_be_hidden()
