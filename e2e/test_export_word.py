"""The export menu. The server's conversion is a stub (e2e/server.py)."""
from helpers import create_doc, open_project, register, register_api, type_source, wait_until
from playwright.sync_api import expect


def _item(page, name):
    page.click("#exportBtn")
    return page.locator("#menu").get_by_role("menuitem", name=f"Export as {name}", exact=True)


def test_word_and_latex_download_directly_and_name_only_losses(page):
    register(page, "e2e_word")
    create_doc(page, "My report")
    type_source(page, "a broken picture")
    held = []
    page.route("**/export?format=docx", lambda route: held.append(route))
    button, toast = page.locator("#exportBtn"), page.locator("#toast .toast")
    with page.expect_download() as download:
        _item(page, "Word").click()
        expect(button).to_have_attribute("aria-busy", "true")
        for name in ("Word", "LaTeX"):  # no second export meanwhile
            expect(_item(page, name)).to_be_disabled()
            page.keyboard.press("Escape")
        page.click("#shareBtn")
        expect(page.locator("#sharePop")).to_be_visible()
        assert len(held) == 1
        held[0].continue_()
    assert download.value.suggested_filename == "My_report.docx"
    expect(toast).to_have_count(1)
    expect(toast.locator(".toastBody")).to_have_text("1 picture could not be exported. There is a note in its place in the file. "
                                                     "Some characters, for example emoji, only appear in LaTeX with another font.")
    expect(button).to_have_attribute("aria-busy", "false")
    expect(page.locator("#sharePop")).to_be_visible()  # the download closes no panel
    expect(page.locator("#exportPop")).to_be_hidden()
    toast.locator(".toastClose").click()

    type_source(page, "only drawings")
    with page.expect_download() as download:
        _item(page, "LaTeX").click()
    assert download.value.suggested_filename == "My_report.tex"
    expect(button).to_have_attribute("aria-busy", "false")
    expect(toast).to_have_count(0)  # drawings are pictures now: nothing is lost


def _pdf_dialog(page):
    expect(page.locator("#dlPdf")).to_be_enabled()  # the menu opens with the state of this moment
    _item(page, "PDF").click()
    expect(page.locator("#exportPop")).to_be_visible()
    return page.locator("#exportPop")


def test_export_settings_are_remembered_for_everyone(browser, base_url):
    with browser.new_context(base_url=base_url, locale="en-US") as one, browser.new_context(base_url=base_url, locale="en-US") as two:
        alice, bob = one.new_page(), two.new_page()
        register_api(bob, "e2e_exp_bob")
        register_api(alice, "e2e_exp_alice")
        doc = alice.request.post("/api/docs/create", data={"title": "Report", "content": "= Hi"}).json()["id"]
        read = lambda: alice.request.get(f"/api/docs/{doc}").json()  # noqa: E731
        assert alice.request.post(f"/api/projects/{read()['project_id']}/members", data={"username": "e2e_exp_bob", "role": "reviewer"}).ok
        asked, status = [], [500]
        for page in (alice, bob):
            page.route("**/export?format=pdf*", lambda route: (asked.append(route.request.url), route.fulfill(status=status[0], body="%PDF")))
            page.goto("/")
            open_project(page, "Report")

        pop = _pdf_dialog(alice)
        expect(pop.locator(".expOnly")).to_be_hidden()
        pop.locator("#expStd").select_option("a-2b")
        pop.locator("#expPages").fill("1-2")
        pop.locator(".expAct button").click()
        expect(alice.locator("#toast .toast")).to_have_count(1)
        assert read()["export_settings"] == {}  # the export failed
        status[0] = 200
        with alice.expect_download():
            pop.locator(".expAct button").click()
        want = {"pdf": {"pdf_standard": "a-2b", "pages": "1-2", "ppi": 0}}
        wait_until(alice, lambda: read()["export_settings"] == want, "the saved settings")

        pop = _pdf_dialog(bob)
        expect(pop.locator("#expStd")).to_have_value("a-2b")
        expect(pop.locator(".expOnly")).to_have_text("Only these pages are exported: 1-2")
        pop.locator(".expOnly button").click()
        expect(pop.locator(".expOnly")).to_be_hidden()
        with bob.expect_download():
            pop.locator(".expAct button").click()
        assert "pages=" not in asked[-1]
        expect(_pdf_dialog(bob).locator("#expPages")).to_have_value("1-2")  # a reviewer's choice is not saved
