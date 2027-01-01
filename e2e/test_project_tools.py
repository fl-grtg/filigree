"""Project navigation, cross-file editing and rendered checkpoints."""
import shutil

import pytest
from helpers import doc_project, put_file, register_api, wait_doc_sync
from playwright.sync_api import expect


def _open(page, name, files=(), prefix=""):
    register_api(page, name)
    source = prefix + '#import "lib.typ": badge\n#badge(1)\nPlain badge'
    did = page.request.post("/api/docs/create", data={"title": "Guide", "content": source}).json()["id"]
    pid = doc_project(page.request, did)
    assert put_file(page.request, pid, "lib.typ", "#let badge(n) = [Item #n]").ok
    for path in files:
        assert put_file(page.request, pid, path, "Example").ok
    page.goto("/")
    page.locator("#nav .fhd.project b", has_text="Guide").first.click()
    expect(page.locator("#title")).to_have_text("Guide")
    wait_doc_sync(page)
    return pid


def _project_search(page, query):
    page.locator("#cm .cm-content").click()
    page.keyboard.press("Control+Shift+f")
    page.get_by_placeholder("Find text").fill(query)
    return page.locator(".projectSearch")


def test_project_search_options_file_filter_and_groups(page):
    pid = _open(page, "nav_options", ("vendor/a.typ",))
    assert put_file(page.request, pid, "notes.typ", "Badge badges $x$ badge-12").ok
    dialog = _project_search(page, "badge")
    hits = dialog.locator(".navHit")
    expect(hits).to_have_count(7)
    dialog.get_by_role("button", name="Match case").click()
    expect(hits).to_have_count(6)
    dialog.get_by_role("button", name="Whole word").click()
    expect(hits).to_have_count(5)
    dialog.get_by_role("button", name="Filter files").click()
    files = dialog.get_by_role("textbox", name="Filter files")
    expect(files).to_be_focused()
    files.fill("**/*.typ,!lib.typ")
    expect(hits).to_have_count(4)
    files.fill("*.bib")
    expect(dialog.locator(".empty")).to_be_visible()
    files.fill("notes.*,vendor/**")
    expect(hits).to_have_count(1)

    dialog.get_by_role("button", name="Regular expression").click()
    query = page.get_by_placeholder("Find text")
    query.fill("(")
    expect(dialog.locator(".empty")).to_contain_text("not valid")
    expect(query).to_have_attribute("aria-invalid", "true")
    query.fill(r"(\w+)-(\d+)")
    expect(hits.locator("mark")).to_have_text("badge-12")
    expect(query).to_have_attribute("aria-invalid", "false")
    dialog.get_by_role("button", name="Replace", exact=True).click()
    dialog.get_by_placeholder("Replace with").fill("$2$$$1")
    expect(hits.locator("ins")).to_have_text("12$badge")
    dialog.locator(".primary").click()
    expect(dialog).to_have_count(0)
    assert page.request.get(f"/api/projects/{pid}/files/notes.typ").text() == "Badge badges $x$ 12$badge"


def test_tablet_touch_opens_commands_and_resizes_split(browser, base_url):
    with browser.new_context(base_url=base_url, locale="en-US", has_touch=True, viewport={"width": 1024, "height": 768}) as ctx:
        page = ctx.new_page()
        pid = _open(page, "nav_tablet")
        page.locator("#railAv").tap()
        expect(page.locator("#menu")).to_be_visible()
        page.locator("#railAv").tap()
        expect(page.locator("#menu")).to_be_hidden()
        assert page.request.post(f"/api/projects/{pid}/snapshots", data={"label": "Tablet"}).ok
        page.locator("#histBtn").tap()
        page.get_by_role("button", name="Version details: Tablet").tap()
        expect(page.locator(".verCard")).to_contain_text("Tablet")
        page.keyboard.press("Escape")
        page.locator("#menuMore").tap()
        page.locator("#menu button", has_text="Quick search").tap()
        expect(page.locator(".navigator")).to_be_visible()
        page.evaluate("""() => {
          Object.defineProperty(visualViewport, 'height', {value: 320, configurable: true})
          visualViewport.dispatchEvent(new Event('resize'))
        }""")
        box = page.locator(".navigator").bounding_box()
        assert box["y"] + box["height"] <= 320
        assert page.locator("#app").bounding_box()["height"] <= 320
        page.evaluate("delete visualViewport.height; visualViewport.dispatchEvent(new Event('resize'))")
        page.keyboard.press("Escape")
        split = page.locator("#split").bounding_box()
        assert split["width"] >= 16
        session = ctx.new_cdp_session(page)
        x = split["x"] + split["width"] / 2
        for kind, delta in [("touchStart", 0), ("touchMove", 35), ("touchEnd", 35)]:
            points = [] if kind == "touchEnd" else [{"x": x + delta, "y": split["y"] + 120}]
            session.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})
        assert page.locator("#split").bounding_box()["x"] > split["x"] + 15
        page.evaluate("window.previewZoom.set(100)")
        for _ in range(35):  # a trackpad pinch to twice the size: many small deltas
            page.locator("#preview").dispatch_event("wheel", {"ctrlKey": True, "deltaY": -2})
        assert 195 <= page.evaluate("window.previewZoom.get()") <= 207
        page.evaluate("window.previewZoom.set(100)")
        page.locator("#preview").dispatch_event("wheel", {"ctrlKey": True, "deltaY": -100})
        assert page.evaluate("window.previewZoom.get()") == 115  # one notch of a mouse wheel is one step


@pytest.mark.skipif(not shutil.which("typst"), reason="Typst CLI missing")
def test_pdf_checkpoint_comparison(page):
    pid = _open(page, "nav_pdf", prefix='#set page(width: 24cm, height: 10cm, margin: 1cm)\n')
    url = f"/api/projects/{pid}/snapshots"
    draft = page.request.post(url, data={"label": "Draft"}).json()["id"]
    version = page.request.get(f"/api/projects/{pid}/files/lib.typ").headers["x-file-version"]
    assert put_file(page.request, pid, "lib.typ", "#let badge(n) = [First #pagebreak() Second #pagebreak() Third]", version).ok
    longer = page.request.post(url, data={"label": "Extended"}).json()["id"]
    page.click("#histBtn")
    page.locator("#histPop .srow", has_text="Draft").locator(".histMore").click()
    page.get_by_role("menuitem", name="Compare").click()
    page.locator(".chgModes button", has_text="Preview").click()
    expect(page.locator(".chgAgainst")).to_have_text("Current version")
    pairs = page.locator(".pdfPanes .pdfPair")
    expect(pairs).to_have_count(3)
    expect(pairs.first.locator("canvas[data-rendered]")).to_have_count(2)
    page.locator(".pdfPanes").evaluate("el => el.scrollTop = el.scrollHeight")
    expect(pairs.last.locator("section").first).to_have_text("Page not present")
    expect(pairs.last.locator("canvas[data-rendered]")).to_be_in_viewport()
    expect(page.locator(".pdfPager")).to_contain_text("Page 3 of 3")
    page.locator(".chgSince").click()
    page.locator("#menu button", has_text="Extended").click()
    expect(page.locator(".chgSince")).to_have_attribute("value", longer)
    page.locator(".chgAgainst").click()
    page.locator("#menu button", has_text="Draft").click()
    expect(page.locator(".chgAgainst")).to_have_attribute("value", draft)
    expect(pairs.last.locator("section").last).to_have_text("Page not present")
    next_page = page.locator(".pdfPager").get_by_role("button", name="Next page")
    expect(pairs.nth(1).locator("canvas[data-rendered]")).to_be_visible()
    next_page.click()
    expect(page.locator(".pdfPager")).to_contain_text("Page 2 of 3")
    expect(next_page).to_be_enabled()
    next_page.click()
    expect(pairs.last.locator("section").first.locator("canvas[data-rendered]")).to_be_in_viewport()
    expect(page.locator(".pdfPager button").last).to_be_disabled()
    page.locator(".chgModes button", has_text="Code").click()
    expect(page.locator(".chgView")).to_be_visible()
    expect(page.locator(".pdfCompare")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(page.locator(".pdfCompare")).to_have_count(0)
