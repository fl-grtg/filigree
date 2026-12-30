"""Check before submitting: the list of what is still wrong, with a jump to every place."""
import re

import pytest
from helpers import cite_server, doc_project, file_text, put_file, put_source, register_api, wait_doc_sync
from playwright.sync_api import expect

MAIN = '= Report\nAs @one says, see @lost.\n#include "parts/end.typ"\n#bibliography("refs.bib")'
PART = "== End\nTODO: write the end"
BIB = "@misc{one, title={First}}\n@misc{two, title={Second}}"


@pytest.fixture(scope="module")
def cite_url(tmp_path_factory):
    with cite_server(tmp_path_factory.mktemp("e2e-check-data")) as url:
        yield url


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

    page.click("#exportBtn")  # its menu opens in the same place
    expect(page.get_by_role("menuitem", name="Check before submitting")).to_be_visible()
    expect(page.locator("#checkPop")).to_be_hidden()
    page.get_by_role("menuitem", name="Check before submitting").click()
    expect(page.locator("#checkPop .checkList")).to_be_visible()

    _rows(page).nth(0).click()  # back in the document
    _caret_in(page, "@lost")
    put_source(page, MAIN.replace("@lost", "@two"))
    page.locator("#checkPop").get_by_role("button", name="Check again").click()
    expect(page.locator("#checkPop .histEmpty")).to_contain_text("Nothing left to do")
    expect(page.locator("#checkPop .checkNote")).to_have_text("The PDF/A export works.")
    page.locator("#cm .cm-content").click()  # nothing left to work through: it closes like any menu
    expect(page.locator("#checkPop")).to_be_hidden()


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


def test_sources_are_completed_and_rows_ignored(browser, cite_url):
    with browser.new_context(base_url=cite_url, locale="en-US") as context:
        page = context.new_page()
        bib = "@article{one, title={Deep learning}, year={2016}, doi={10.1038/nature14539}}"
        _project(page, "e2e_check_sources", '#set text(font: "Libertinus Seriff")\n@one\n#include "parts/end.typ"\n#bibliography("refs.bib")', bib)
        page.click("#exportBtn")
        page.get_by_role("menuitem", name="Check before submitting").click()
        font, note = "The font Libertinus Seriff is not available, so another one is used", "Leftover note: TODO: write the end"
        gaps, year = "Deep learning lacks: Author(s), Journal", "Deep learning: the year is 2016, but Crossref has 2015"
        expect(_rows(page)).to_have_text([font, note, gaps, year])

        row = lambda text: page.locator("#checkPop .inItem", has_text=text)  # noqa: E731
        row("lacks").get_by_role("button", name="Fill in").click()
        expect(_rows(page)).to_have_text([font, note, year])
        row("the year is").get_by_role("button", name="Replace with 2015").click()
        expect(_rows(page)).to_have_text([font, note])
        pid = page.evaluate("() => fetch('/api/docs').then(r => r.json()).then(d => d.own.find(x => x.title === 'Report').project_id)")
        saved = file_text(page.request, pid, "refs.bib")
        assert "LeCun, Yann" in saved and "Nature" in saved and "2016" not in saved

        row("The font").get_by_role("button", name="Replace with Libertinus Serif").click()
        expect(_rows(page)).to_have_text([note])
        expect(page.locator("#cm .cm-line").first).to_have_text('#set text(font: "Libertinus Serif")')

        row("Leftover").hover()
        row("Leftover").get_by_role("button", name="Ignore").click()
        done = page.locator("#checkPop .histEmpty")
        expect(done).to_contain_text("Nothing left to do")
        checks = []
        page.on("request", lambda r: checks.append(r.url) if r.url.endswith("/submit-check") else None)
        page.locator("#checkPop").get_by_role("button", name="Close").click()
        page.click("#exportBtn")
        page.get_by_role("menuitem", name="Check before submitting").click()
        expect(done).to_contain_text("Nothing left to do")
        assert not checks  # nothing changed, so opening it again shows the last result
        held = []
        page.route("**/api/cite/check", lambda route: held.append(route))  # the check goes on while the row comes back
        with page.expect_response(lambda r: r.url.endswith("/submit-check")):
            page.locator("#checkPop").get_by_role("button", name="Check again").click()
        page.locator("#checkPop").get_by_role("button", name="Show 1 ignored").click()
        expect(done).to_contain_text("Nothing left to do")  # stays above the ignored rows
        row("Leftover").hover()
        row("Leftover").get_by_role("button", name="Show again").click()
        expect(page.locator("#checkPop .inDay")).to_have_text(["Worth a look · 1"])
        assert held
        for route in held:
            route.continue_()
        expect(page.locator("#checkPop[aria-busy=false]")).to_be_visible()
        expect(page.locator("#checkPop .inDay")).to_have_text(["Worth a look · 1"])  # not undone by the older answer


def test_an_old_offer_keeps_what_was_written_since_and_reopening_waits(browser, cite_url):
    with browser.new_context(base_url=cite_url, locale="en-US") as context:
        page = context.new_page()
        bib = "@article{one, author={LeCun, Yann}, title={Deep learning}, year={2015}, doi={10.1038/nature14539}}"
        pid = _project(page, "e2e_check_races", '@one\n#bibliography("refs.bib")', bib)

        held = []
        page.route("**/submit-check", lambda route: held.append(route))
        with page.expect_request("**/submit-check"):
            page.evaluate("openSubmitCheck()")
        page.keyboard.press("Escape")
        expect(page.locator("#checkPop")).to_be_hidden()
        page.evaluate("openSubmitCheck()")  # the first check still runs: its result is shown
        expect(page.locator("#checkPop .spin")).to_be_visible()
        held[0].continue_()
        row = page.locator("#checkPop .inItem", has_text="lacks: Journal")
        expect(row).to_be_visible()
        assert len(held) == 1
        page.unroute("**/submit-check")

        # Somebody else fills the gap while the list still offers to do it.
        mine = {"path": "refs.bib", "key": "one", "names": ["journaltitle"], "value": "My own journal"}
        assert page.request.put(f"/api/projects/{pid}/source-pdfs/fields", data=mine).ok
        row.get_by_role("button", name="Fill in").click()
        expect(page.locator("#checkPop .histEmpty")).to_contain_text("Nothing left to do")
        saved = file_text(page.request, pid, "refs.bib")
        assert "My own journal" in saved and "Nature" not in saved


def test_a_comment_resolved_from_the_list_is_gone_when_it_opens_again(page):
    _project(page, "e2e_check_talk", '= Report\n#set bibliography(style: "apa")\n#bibliography("refs.yml")')
    did = page.evaluate("fetch('/api/docs').then(r => r.json()).then(d => d.own.find(x => x.title === 'Report').id)")
    assert page.request.post(f"/api/docs/{did}/comments", data={"anchor": 1, "text": "Too short", "quote": "Report", "anchor_quote": "Report"}).ok
    check = page.locator("#checkPop")
    page.evaluate("openSubmitCheck()")
    check.locator(".inItem", has_text="Open comment: Too short").click()
    page.locator("#pop").get_by_role("button", name="Done").click()
    expect(page.locator("#pop").get_by_role("button", name="Reopen")).to_be_visible()
    check.get_by_role("button", name="Close").click()
    page.evaluate("openSubmitCheck()")
    expect(check.locator(".inItem", has_text="Too short")).to_have_count(0)
    expect(check.locator(".checkNote")).to_contain_text("The sources could not be checked.")
