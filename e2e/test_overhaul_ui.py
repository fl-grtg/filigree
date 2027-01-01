"""A file tab that cannot be saved.

test_ui_save_failure_blocks_switch_and_keeps_dirty: a failing file-tab save
    must block the tab switch (flushTab -> False), keep the dirty text, and
    show the error instead of discarding it. After the backend recovers the
    switch succeeds and the dirty text survived.
"""

from helpers import create_doc, put_file, register, type_source
from playwright.sync_api import expect


def _new_file_tab(page, name, content=""):
    pid = next(d['project_id'] for d in page.request.get('/api/docs').json()['own'] if d['title'].startswith('UI '))
    response = put_file(page.request, pid, name + '.typ', content)
    assert response.ok, response.text()
    page.locator('aside .doc.sub .t').filter(has_text=name + '.typ').click()  # tabs only list what was opened
    tab = page.locator('#tabs button.tab').filter(has_text=name + '.typ')
    expect(tab).to_be_visible()
    expect(tab).to_have_attribute('aria-selected', 'true')


def _wait_saved(page):
    expect(page.locator("#save")).to_contain_text("Saved")


def test_ui_save_failure_blocks_switch_and_keeps_dirty(page):
    page.route_web_socket("**/ws/file/**", lambda ws: ws.close(code=4403))  # no live room: the tabs save through the REST fallback
    register(page, "e2e_ui_tabsave")
    create_doc(page, "UI tabsave doc")
    _new_file_tab(page, "afile")
    type_source(page, "AAA one")
    _wait_saved(page)
    _new_file_tab(page, "bfile")
    type_source(page, "BBB two")
    _wait_saved(page)

    def _fail(route):
        if route.request.method == "PUT":
            route.fulfill(status=500, content_type="application/json", body='{"detail":"boom"}')
        else:
            route.continue_()

    page.route("**/api/projects/**/files/**", _fail)
    try:
        type_source(page, "BBB two plus dirty")
        page.locator("#tabs button.tab", has_text="afile.typ").click()
        # blocked: still on bfile, dirty text intact, error shown, nothing lost
        expect(page.locator("#tabs button.tab", has_text="bfile.typ")).to_have_attribute("aria-selected", "true")
        expect(page.locator("#cm .cm-content")).to_contain_text("plus dirty")
        expect(page.locator("#save")).to_contain_text("Error")
        expect(page.locator("#toast")).to_be_visible()
        expect(page.locator("#toast")).to_contain_text("bfile.typ")
    finally:
        page.unroute("**/api/projects/**/files/**", _fail)
    # recovered: switch works and the dirty text survived the blocked attempt
    page.locator("#tabs button.tab", has_text="afile.typ").click()
    expect(page.locator("#cm .cm-content")).to_contain_text("AAA one")
    page.locator("#tabs button.tab", has_text="bfile.typ").click()
    expect(page.locator("#cm .cm-content")).to_contain_text("plus dirty")
