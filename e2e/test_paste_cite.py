"""The offer at a pasted DOI, and links pasted over text (what counts as an identifier: tests/js/paste-cite.test.cjs)."""
from playwright.sync_api import expect

from e2e.helpers import doc_project, file_text, put_file, register_api, wait_doc_sync

BIB = "@article{old2019,\n  title = {Old Things},\n  doi = {10.1000/old},\n}\n"
ENTRY = "@article{doe2020,\n  title = {On Things},\n  doi = {10.1000/new},\n}\n"


def _open(page, name, text):
    register_api(page, name)
    doc = page.request.post("/api/docs/create", data={"title": "Paper", "content": text}).json()["id"]
    project = doc_project(page.request, doc)
    assert put_file(page.request, project, "refs.bib", BIB).ok
    calls = []

    def cite(route):  # the server's part without the network: append the entry and name its key
        calls.append(route.request.post_data_json)
        if "gone" in calls[-1]["q"]:
            return route.fulfill(status=404, json={"detail": {"code": "not_found", "message": "No entry"}})
        put_file(page.request, project, "refs.bib", BIB + "\n" + ENTRY, version=_version(page, project))
        route.fulfill(json={"key": "doe2020", "bib_path": "refs.bib", "added": True})

    page.route("**/api/projects/*/cite", cite)
    page.route("**/api/cite/lookup?*", lambda route: calls.append("lookup") or route.abort())
    page.goto("/")
    page.locator(".wDocTile", has_text="Paper").click()
    wait_doc_sync(page)
    page.locator("#cm .cm-content").click()
    page.keyboard.press("ControlOrMeta+Home")
    return project, calls


def _version(page, project):
    return next(f["version"] for f in page.request.get(f"/api/projects/{project}/files").json()["files"] if f["path"] == "refs.bib")


def _paste(page, text):
    page.locator("#cm .cm-content").evaluate("""(node, text) => {
        const clipboardData = new DataTransfer()
        clipboardData.setData('text/plain', text)
        node.dispatchEvent(new ClipboardEvent('paste', { clipboardData, bubbles: true, cancelable: true }))
    }""", text)


def _first(page, text):
    expect(page.locator("#cm .cm-line").first).to_have_text(text)


def test_pasted_doi_becomes_a_citation_when_accepted(page):
    project, calls = _open(page, "paste_doi", 'See \n\n#bibliography("refs.bib")\n')
    offer = page.locator(".citeOffer")
    page.keyboard.press("End")
    _paste(page, "https://doi.org/10.1000/new")
    _first(page, "See https://doi.org/10.1000/new")
    expect(offer).to_contain_text("Insert as citation")
    page.keyboard.press("Escape")
    expect(offer).to_have_count(0)
    page.keyboard.press("ControlOrMeta+Z")
    _first(page, "See ")

    _paste(page, "10.1000/new")
    expect(offer).to_be_visible()
    page.keyboard.press("Space")  # typing on: the text stays
    expect(offer).to_have_count(0)
    _first(page, "See 10.1000/new ")
    assert calls == []
    page.keyboard.press("ControlOrMeta+Z")
    _first(page, "See 10.1000/new")
    page.keyboard.press("ControlOrMeta+Z")
    _first(page, "See ")

    _paste(page, "10.1000/new")
    page.keyboard.press("Enter")
    _first(page, "See @doe2020")
    expect(offer).to_have_count(0)
    expect(page.locator("#cm .cm-content")).to_be_focused()
    assert calls == [{"q": "10.1000/new", "bib_path": "refs.bib"}]
    assert file_text(page.request, project, "refs.bib").endswith(ENTRY)
    page.keyboard.type(".")
    _first(page, "See @doe2020.")
    page.keyboard.press("ControlOrMeta+Z")
    page.keyboard.press("ControlOrMeta+Z")  # one step for the citation
    _first(page, "See 10.1000/new")

    page.keyboard.press("ControlOrMeta+A")
    page.keyboard.press("Delete")
    _paste(page, "https://doi.org/10.1000/OLD")  # already in the project: cited without a lookup, and listed again
    offer.click()
    _first(page, "@old2019")
    expect(page.locator("#cm .cm-content")).to_contain_text('#bibliography("refs.bib")')
    assert len(calls) == 1
