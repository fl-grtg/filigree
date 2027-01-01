"""One file tree per project: nested files in the sidebar, folder-relative compile in the preview, ZIP import dialog."""
import io
import struct
import zipfile
import zlib

from playwright.sync_api import expect

from e2e.helpers import doc_project, file_paths, register


def _png() -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b"")


def _zip(entries) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buffer.getvalue()


def test_overleaf_zip_is_converted_in_the_dialog(page):
    """The main file is clear or asked for, and the summary says that the result is a draft."""
    register(page, "import_latex")
    document = "\\documentclass{article}\\begin{document}x\\end{document}"
    status = page.locator(".galUpload [role=status]")
    choice = page.get_by_role("radiogroup", name="Which file is the main document?")

    page.set_input_files("#docPick", {"name": "Clear.zip", "mimeType": "application/zip", "buffer": _zip({"paper.tex": document, "part.tex": "x", "README.md": "# Hi"})})
    expect(status).to_contain_text("Your LaTeX project is converted")
    expect(choice).to_have_count(0)
    page.set_input_files(".galUpload input[type=file]", {"name": "Two.zip", "mimeType": "application/zip", "buffer": _zip({"text/letter.tex": document, "text/paper.tex": document, "text/a.png": _png()})})
    expect(choice.get_by_role("radio")).to_have_count(2)
    expect(choice.get_by_role("radio", name="letter.tex")).to_be_checked()
    choice.get_by_role("radio", name="paper.tex").check()
    page.click("#mYes")

    notice = page.locator(".toast", has_text="“Two” was imported")
    expect(notice).to_contain_text("2 places need a check")
    notice.get_by_role("button", name="Show").click()
    summary = page.get_by_role("dialog", name="Import summary")
    expect(summary).to_contain_text("It is a draft")
    expect(summary).to_contain_text("2 places could not be converted. They are marked in yellow.")
    expect(summary.get_by_role("list", name="Left out")).to_have_text("Charts and drawings 1")
    page.keyboard.press("Enter")
    expect(page.locator("#wsHead .fhd.project")).to_contain_text("Two")
    expect(page.locator("#cm .cm-content")).to_contain_text("From paper.tex")
    project = page.request.get("/api/projects").json()["projects"]
    assert sorted(file_paths(page.request, next(p["id"] for p in project if p["title"] == "Two"))) == ["a.png", "references.bib"]


def test_universe_template_becomes_a_project(page):
    """Offline first, then keyboard search, a dropped file in between, and a failed creation that can be repeated."""
    register(page, "gallery_universe")
    template = {"version": "1.2.0", "license": "MIT", "authors": ["Ann B."], "categories": ["cv"], "keywords": ["resume"]}
    packages = [{"name": "nice-cv", "description": "A résumé", "versions": ["1.2.0"], "template": template},
                {"name": "big-book", "description": "Chapters", "versions": ["1.2.0"], "template": template | {"categories": ["book"]}},
                {"name": "cetz", "description": "Drawing", "versions": ["0.5.2"]}]
    asked, late = [], []

    def project(route):
        asked.append(route.request.post_data_json)
        if len(asked) == 1:
            return route.fulfill(status=502, json={"detail": "Could not reach the package registry"})
        # Until the answer is there, a dropped file changes nothing.
        page.evaluate("""() => {
          const files = new DataTransfer(); files.items.add(new File(['= Late'], 'Late.typ'))
          document.querySelector('.galUniverse').dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: files }))
        }""")
        late.append((page.input_value("#mInp"), page.is_visible(".galUniverse"), page.is_disabled("#mYes")))
        response = page.request.post("/api/docs/create", data={"title": "Job", "content": "= From the template"})
        did = response.json()["id"]
        return route.fulfill(json={"id": did, "project_id": doc_project(page.request, did), "documents": [did], "files": 0})

    page.route("**/api/packages/thumbnails/*", lambda route: route.fulfill(status=404))
    page.route("**/api/packages/project", project)
    page.route("**/api/packages", lambda route: route.abort())
    page.click("#new")
    page.get_by_role("button", name="More templates").click()
    status = page.locator(".galUniverse .galStatus")
    expect(status).to_have_text("Could not load this from Typst Universe.")
    page.unroute("**/api/packages")
    page.route("**/api/packages", lambda route: route.fulfill(json=packages))
    page.get_by_role("button", name="Try again").click()
    cards = page.locator(".uniCard b")
    expect(cards).to_have_text(["nice-cv", "big-book"])
    expect(page.locator("#mYes")).to_be_disabled()

    search = page.get_by_role("searchbox", name="Search templates")
    search.fill("nothing like this")
    expect(status).to_have_text("No templates found.")
    search.fill("resume book")
    expect(cards).to_have_text(["big-book"])
    search.fill("")
    page.get_by_label("Category").select_option("cv")
    expect(cards).to_have_text(["nice-cv"])
    search.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(page.locator(".uniFacts")).to_contain_text("By Ann B.")
    expect(page.locator(".uniFacts")).to_contain_text("License: MIT")
    expect(page.locator("#mInp")).to_have_value("nice-cv")

    page.locator('#mCard input[type="file"]').set_input_files(
        {"name": "Book.zip", "mimeType": "application/zip", "buffer": _zip({"main.typ": "My book"})})
    expect(page.locator('.zipList input[value="main.typ"]')).to_be_checked()
    expect(page.locator("#mInp")).to_have_value("Book")
    expect(page.locator(".galUniverse")).to_be_hidden()

    page.get_by_role("button", name="More templates").click()
    expect(page.locator(".zipList")).to_have_count(0)
    page.locator(".uniCard", has_text="nice-cv").click()
    page.fill("#mInp", "Job")
    page.press("#mInp", "Enter")
    expect(status).to_have_text("Could not load this from Typst Universe.")
    page.click("#mYes")
    expect(page.locator("#cm .cm-content")).to_contain_text("From the template")
    assert asked == [{"name": "nice-cv", "version": "1.2.0", "title": "Job"}] * 2
    assert late == [("Job", True, True)]
