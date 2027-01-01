"""Core browser paths (Wave 0C safety net for the frontend split)."""
from helpers import create_doc, login, register, type_source
from playwright.sync_api import expect


def test_4_two_browsers_see_same_edit(browser, base_url, ctx, page):
    register(page, "e2e_dave")
    create_doc(page, "Collab doc")
    type_source(page, "shared text from A")
    ctx2 = browser.new_context(base_url=base_url, locale="en-US")
    ctx2.set_default_timeout(30_000)
    try:
        p2 = ctx2.new_page()
        login(p2, "e2e_dave")
        p2.locator("#nav .fhd.project b", has_text="Collab doc").first.click()
        expect(p2.locator("#cm .cm-content")).to_contain_text("shared text from A")
        type_source(p2, "edited in B")
        expect(page.locator("#cm .cm-content")).to_contain_text("edited in B")
    finally:
        ctx2.close()


def test_6_export_typ_downloads(page):
    register(page, "e2e_frank")
    create_doc(page, "Export doc")
    type_source(page, "= Export me")
    page.click("#exportBtn")
    with page.expect_download() as dl:
        page.locator("#menu").get_by_text("Export as .typ").click()
    assert dl.value.suggested_filename.endswith(".typ")
