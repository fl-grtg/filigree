"""Citation lookup in the browser with a mocked answer: keyboard flow in the .bib view, then the cite picker."""

import pytest
from helpers import cite_server, doc_project, file_text, modules_panel, put_file, register, wait_doc_sync
from playwright.sync_api import expect

FOUND = {"kind": "doi", "id": "10.1/x", "key": "doe2020", "type": "article", "title": "On Things", "year": "2020", "container": "Journal", "doi": "10.1/x",
         "eprint": "", "isbn": "", "published_doi": "", "creators": [{"role": "author", "literal": False, "last": "Doe", "first": "Jane", "suffix": "", "name": "Jane Doe"}],
         "biblatex": "@article{doe2020,\n  title = {On Things},\n  author = {Doe, Jane},\n  date = {2020},\n  doi = {10.1/x},\n}"}


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    with cite_server(tmp_path_factory.mktemp("cite-data")) as url:
        yield url


def test_a_global_bib_module_takes_entries_by_doi(page):
    register(page, "cite_lookup")
    page.route("**/api/cite/lookup?*", lambda route: route.fulfill(json=FOUND))
    assert page.request.post("/api/templates", data={"name": "mine.bib", "content": "@book{doe2020, title={Taken key}}\n"}).ok
    page.reload()
    modules_panel(page)
    page.locator("#tpls .doc", has_text="mine.bib").locator(".t").click()
    page.get_by_role("button", name="Add by DOI, arXiv ID or ISBN").click()
    expect(page.get_by_role("textbox", name="DOI, arXiv ID or ISBN")).to_be_focused()
    page.keyboard.type("10.1/x")
    page.keyboard.press("Enter")
    expect(page.locator(".citeFound")).to_contain_text("@doe2020a")
    page.get_by_role("button", name="Add to mine.bib").press("Enter")
    expect(page.locator(".bibEntry.on")).to_contain_text("doe2020a")


def test_add_and_cite_reaches_open_bib_tabs(page):
    """The picker adds on the server: the .bib opened before, here and in a second browser tab, shows the entry."""
    register(page, "cite_adds")
    doc = page.request.post("/api/docs/create", data={"title": "Paper", "content": '= Paper\n\n#bibliography("refs.bib")\n'}).json()["id"]
    project = doc_project(page.request, doc)
    assert put_file(page.request, project, "refs.bib", "@book{own, title={Own}}\n").ok
    page.reload()
    page.locator(".wDocTile", has_text="Paper").click()
    wait_doc_sync(page)
    row = ":is(#own, #wsFiles) .doc .t"
    page.locator(row).filter(has_text="refs.bib").click()
    expect(page.locator(".srcRow")).to_have_count(1)
    second = page.context.new_page()
    second.goto("/")
    second.locator(".wDocTile", has_text="Paper").click()
    second.locator(row).filter(has_text="refs.bib").click()
    expect(second.locator(".srcRow")).to_have_count(1)

    page.locator("#tabs").get_by_text("Paper", exact=True).click()
    expect(page.locator("#cm .cm-content")).to_contain_text("= Paper")
    page.evaluate("window.openCitePicker()")
    page.keyboard.type("10.1038/nature14539")
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Add and cite").click()
    expect(page.locator("#cm .cm-content")).to_contain_text("@lecun2015")
    expect(second.locator(".srcRow")).to_have_count(2)
    expect(second.locator('.srcRow[data-key="lecun2015"]')).to_have_count(1)
    expect(page.locator('.srcRow[data-key="lecun2015"]')).to_have_count(1)
    expect(page.locator(".srcRow")).to_have_count(2)
    text = file_text(page.request, project, "refs.bib")
    assert text.startswith("@book{own, title={Own}}\n\n@article{lecun2015,") and text.count("@article") == 1
