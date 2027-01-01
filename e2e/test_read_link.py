"""Account-less read links: the page compiles the document with the project files it uses."""
import base64

from playwright.sync_api import Browser, Page, expect

from e2e.helpers import register_api

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
CONTENT = '#include "parts/intro.typ"\n@knuth\n#pagebreak()\n#bibliography("refs.bib")'


def _share(page: Page, user: str) -> tuple[str, str]:
    """A document in a folder using a bibliography, an image and modules. Returns its project and the read link."""
    register_api(page, user)
    did = page.request.post("/api/docs/create", data={"title": "Thesis", "content": CONTENT}).json()["id"]
    project = page.request.get(f"/api/docs/{did}/resources").json()["project_id"]
    for path, data in {
        "refs.bib": b"@book{knuth, title={The Art}, author={Donald Knuth}, year={1968}}",
        "img/dot ä.png": PNG,
        "parts/intro.typ": '#import "../lib.typ": mark\n#mark #image("/img/dot ä.png", width: 1cm)'.encode(),
        "lib.typ": b"#let mark = [Module]",
    }.items():
        r = page.request.put(f"/api/projects/{project}/files/{path}", data=data)
        assert r.ok, r.text()
    assert page.request.post(f"/api/projects/{project}/docs/{did}/folder", data={"folder": "Sub"}).ok  # relative paths start in the document's folder
    token = page.request.post(f"/api/docs/{did}/read-token", data={}).json()["token"]
    return project, f"/?read={token}"


def test_read_link_shows_document_with_project_files(page: Page, browser: Browser, base_url: str):
    _, link = _share(page, "readlink")
    context = browser.new_context(base_url=base_url)
    try:
        reader = context.new_page()
        reader.goto(link, wait_until="commit")
        expect(reader.locator(".readPage, .readFallback").first).to_be_visible()
        expect(reader.locator(".readFallback")).to_have_count(0)
        expect(reader.locator(".readPage")).to_have_count(2)
    finally:
        context.close()
