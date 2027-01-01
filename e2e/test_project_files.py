"""One file tree per project: nested files in the sidebar, folder-relative compile in the preview, ZIP import dialog."""
import io
import struct
import zipfile
import zlib

import pytest
from playwright.sync_api import expect

from e2e.helpers import doc_project, expand_project, file_paths, put_file, put_source, register, wait_until


def _png() -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b"")


def _project(page):
    api = page.request
    pid = api.post("/api/projects", data={"title": "Tree"}).json()["id"]
    did = api.post(f"/api/projects/{pid}/docs", data={"title": "Intro", "folder": "Chapters",
                   "content": '#image("../img/dot.png", width: 2cm)\n#include "part.typ"\nIntro text'}).json()["id"]
    assert put_file(api, pid, "img/dot.png", _png()).ok
    assert put_file(api, pid, "Chapters/part.typ", "Part text").ok
    assert put_file(api, pid, "refs.bib", "@book{k, title={T}}").ok
    page.reload()
    expand_project(page, "Tree")
    return pid, did


def _unfold(page, name):
    label = page.locator("aside .fhd.folder", has_text=name).first.locator("b")
    if label.get_attribute("aria-expanded") == "false":
        label.click()


def test_tree_lists_documents_and_nested_files_and_opens_them_as_tabs(page):
    register(page, "tree_files")
    pid, did = _project(page)
    group = page.locator("aside .project-group").filter(has_text="Tree").first
    for name in ("Chapters", "img"):
        _unfold(page, name)
    expect(group.locator('[data-package-key="file::refs.bib"]')).to_have_count(1)
    expect(group.locator('[data-package-key="file::Chapters/part.typ"]')).to_have_count(1)
    expect(group.locator('[data-package-key="file::img/dot.png"]')).to_have_count(1)
    expect(group.locator(f'[data-package-key="document:{did}:"]')).to_have_count(1)
    expect(group.locator(".package-files, .doc-files")).to_have_count(0)  # no attachment sub-lists under the document
    group.locator(f'[data-package-key="document:{did}:"]').click()
    expect(page.locator("#title")).to_have_text("Intro")
    page.locator('#wsFiles [data-package-key="file::Chapters/part.typ"]').click()
    expect(page.locator("#tabs button.tab[aria-selected=true]")).to_have_attribute("title", "/Chapters/part.typ")
    expect(page.locator("#cm .cm-content")).to_have_text("Part text")
    page.click("#cm .cm-content")
    page.keyboard.press("End")
    page.keyboard.type(" edited")
    expect(page.locator("#save")).to_contain_text("Saved")
    assert page.request.get(f"/api/projects/{pid}/files/Chapters/part.typ").text() == "Part text edited"
    page.locator('#wsFiles [data-package-key="file::img/dot.png"]').click()
    expect(page.locator("#imageFile img")).to_be_visible()
    expect(page.locator("#tabs button.tab")).to_have_count(3)


def test_a_document_in_a_folder_reaches_files_with_relative_paths(page):
    register(page, "tree_relative")
    pid, did = _project(page)
    _unfold(page, "Chapters")
    page.locator(f'[data-package-key="document:{did}:"]').click()
    expect(page.locator("#title")).to_have_text("Intro")
    expect(page.locator("#preview .pvPage[data-done]").first).to_be_visible(timeout=30_000)
    expect(page.locator("#eBadge")).to_be_hidden()
    # the same path without ../ starts in Chapters/ and misses the image: the compiler says so
    put_source(page, '#image("img/dot.png", width: 2cm)\nIntro text')
    expect(page.locator("#eBadge")).to_be_visible(timeout=30_000)
    put_source(page, '#image("/img/dot.png", width: 2cm)\n#include "/Chapters/part.typ"')  # project-root absolute works too
    expect(page.locator("#eBadge")).to_be_hidden(timeout=30_000)
    expect(page.locator("#preview .pvPage[data-done]").first).to_be_visible()


def _zip(entries) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buffer.getvalue()


def _import(page, name, data):
    head = page.locator("#mHead")
    for _ in range(10):  # a pick while the previous import still refreshes the sidebar is ignored (upBusy): pick again
        page.set_input_files("#docPick", files=[{"name": name, "mimeType": "application/zip", "buffer": data}])
        try:
            expect(head).to_have_text(f"New project “{name.removesuffix('.zip')}”")
            break
        except AssertionError:
            pass
    expect(head).to_have_text(f"New project “{name.removesuffix('.zip')}”")
    expect(page.locator("#mInp")).to_be_hidden()  # no title prompt: the project is named after the file


def _project_named(page, title):
    return next(p for p in page.request.get("/api/projects").json()["projects"] if p["title"] == title)


def test_new_project_previews_dropped_zip_in_place(page):
    register(page, "gallery_zip")
    page.click("#new")
    source = _zip({"main.typ": '#include "part.typ"\nHello', "part.typ": "A"})
    page.locator(".galCover").evaluate("""(cover, bytes) => {
        const dataTransfer = new DataTransfer()
        dataTransfer.items.add(new File([new Uint8Array(bytes)], 'Book.zip'))
        cover.dispatchEvent(new DragEvent('drop', {dataTransfer, bubbles: true, cancelable: true}))
    }""", list(source))
    expect(page.locator("#mInp")).to_have_value("Book")
    expect(page.locator('.zipList input[value="main.typ"]')).to_be_checked()
    expect(page.locator('.zipList input[value="part.typ"]')).not_to_be_checked()
    expect(page.locator("#galGrid")).to_be_visible()
    expect(page.locator(".galDrop")).to_contain_text("2 files")
    desktop = page.viewport_size
    page.set_viewport_size({"width": 360, "height": 400})
    page.locator('.zipList input[value="part.typ"]').check()  # short screens scroll to the whole list
    page.locator('.zipList input[value="part.typ"]').uncheck()
    page.set_viewport_size(desktop)
    page.fill("#mInp", "My book")
    page.click("#mYes")
    expect(page.locator("#wsHead .fhd.project")).to_contain_text("My book")
    assert "part.typ" in file_paths(page.request, _project_named(page, "My book")["id"])


def test_selecting_template_discards_zip_and_its_suggested_name(page):
    register(page, "gallery_switch")
    page.click("#new")
    page.locator('#mCard input[type="file"]').set_input_files(
        {"name": "Book.zip", "mimeType": "application/zip", "buffer": _zip({"main.typ": "My book"})})
    expect(page.locator(".zipList")).to_be_visible()
    page.locator("#galGrid").get_by_role("button", name="Paper").click()
    expect(page.locator(".zipList")).to_have_count(0)
    expect(page.locator("#mInp")).to_have_value("New project")
    page.click("#mYes")
    expect(page.locator("#cm .cm-content")).to_contain_text("A Short Paper")


def test_zip_import_ticks_suggested_documents_and_allows_any_choice(page):
    register(page, "zip_dialog")
    source = _zip({"main.typ": '#include "chap/a.typ"\nHello', "chap/a.typ": "A", "notes.typ": "N", "img.png": _png()})
    _import(page, "Thesis.zip", source)
    checks = page.locator("#mCard .mCheck input")
    expect(checks).to_have_count(3)  # every .typ entry, nothing else
    ticked = {checks.nth(i).get_attribute("value"): checks.nth(i).is_checked() for i in range(3)}
    assert ticked == {"main.typ": True, "chap/a.typ": False, "notes.typ": True}  # suggested = roots nobody includes
    expect(page.locator("#mCard .mCheck", has_text="chap/a.typ")).to_contain_text("included by main.typ")
    expect(page.locator("#mCard .mNote")).to_have_text("1 other file is kept as a project file: img.png")
    page.locator("#mCard .mCheck", has_text="chap/a.typ").locator("input").check()
    page.click("#mYes")
    expect(page.locator("#title")).not_to_have_text("Welcome")
    project = _project_named(page, "Thesis")
    assert sorted((d["folder"], d["title"]) for d in project["documents"]) == [("", "main"), ("", "notes"), ("chap", "a")]
    assert sorted(f["path"] for f in project["files"]) == ["img.png"]

    _import(page, "Assets.zip", source)
    for i in range(3):
        checks.nth(i).uncheck()
    page.click("#mYes")
    expect(page.locator("aside .project-group").filter(has_text="Assets")).to_have_count(1)
    project = _project_named(page, "Assets")
    assert project["documents"] == []
    assert sorted(file_paths(page.request, project["id"])) == ["chap/a.typ", "img.png", "main.typ", "notes.typ"]


def test_a_zip_with_one_typ_file_still_asks_and_keeps_the_file_name(page):
    register(page, "zip_single")
    _import(page, "Letter.zip", _zip({"letter.typ": "Dear reader", "logo.png": _png()}))
    checks = page.locator("#mCard .mCheck input")
    expect(checks).to_have_count(1)
    expect(checks.first).to_be_checked()
    page.click("#mYes")
    expect(page.locator("#title")).to_have_text("letter")
    project = _project_named(page, "Letter")
    assert [d["title"] for d in project["documents"]] == ["letter"]


def test_a_file_put_into_a_project_is_converted_or_has_a_view_of_its_own(page):
    register(page, "import_into")
    pid, _ = _project(page)
    group = page.locator("aside .project-group").filter(has_text="Tree").first
    drop = """(row, name) => {
        const dataTransfer = new DataTransfer()
        dataTransfer.items.add(new File(['PK'], name))
        const {left: clientX, top: clientY} = row.getBoundingClientRect()
        row.dispatchEvent(new DragEvent('drop', {dataTransfer, clientX, clientY, bubbles: true, cancelable: true}))
    }"""
    folder, menu = page.locator("aside .fhd.folder", has_text="Chapters").first, page.locator("#pickPop")
    folder.evaluate(drop, "Report.odt")
    expect(menu).to_be_visible()
    at, row = menu.bounding_box(), folder.bounding_box()
    assert abs(at["x"] - row["x"]) < 3 and abs(at["y"] - row["y"]) < 3  # opens where the file was dropped
    menu.get_by_role("menuitem", name="Keep unchanged").click()
    _unfold(page, "Chapters")
    row = group.locator('[data-package-key="file::Chapters/Report.odt"]')
    row.click()
    card = page.locator("#imageFile")
    expect(card).to_contain_text("The editor cannot show this file")
    expect(page.locator("#cmWrap")).to_be_hidden()  # nothing that looks like editable text
    with page.expect_download() as download:
        card.get_by_role("button", name="Download").click()
    assert download.value.suggested_filename == "Report.odt"
    card.get_by_role("button", name="Convert to Typst").click()
    expect(page.locator("#title")).to_have_text("Report")
    expect(page.locator("#cm .cm-content")).to_contain_text("Imported text")
    folder.evaluate(drop, "Report.docx")
    menu.get_by_role("menuitem", name="Convert to Typst").click()
    expect(page.locator("#title")).to_have_text("Report-2")
    project = _project_named(page, "Tree")
    assert project["id"] == pid and sorted(d["title"] for d in project["documents"]) == ["Intro", "Report", "Report-2"]
    assert all(d["folder"] == "Chapters" for d in project["documents"])
    assert [p for p in file_paths(page.request, pid) if "eport" in p] == ["Chapters/Report.odt"]


def test_word_file_is_converted_in_the_dialog(page):
    """A failed conversion keeps the file, a message leads to the summary, which stays in the menu, closing the dialog loses nothing."""
    register(page, "import_word")
    held = []
    page.evaluate("""() => {  // a damaged list of summaries, and no space for a new one
        localStorage.setItem('typst_imports', '{"a": 1}')
        const set = Storage.prototype.setItem
        Storage.prototype.setItem = function (key, value) { if (key === 'typst_imports') throw new DOMException('full', 'QuotaExceededError'); set.call(this, key, value) }
    }""")
    page.route("**/api/docs/import-file", lambda route: route.fulfill(status=422, json={"detail": {"code": "conversion_failed", "message": "x"}}))
    status = page.locator(".galUpload [role=status]")
    page.set_input_files("#docPick", {"name": "Draft.odt", "mimeType": "application/octet-stream", "buffer": b"PK"})
    expect(status).to_contain_text("Your OpenDocument file is converted")
    expect(page.locator("#mInp")).to_have_value("Draft")
    page.set_input_files("#docPick", {"name": "Thesis.docx", "mimeType": "application/octet-stream", "buffer": b"PK"})
    expect(status).to_contain_text("Your Word file is converted")
    expect(page.locator("#mInp")).to_have_value("Thesis")
    page.fill("#mInp", "My thesis")
    page.press("#mInp", "Enter")
    expect(status).to_contain_text("could not be converted")
    expect(page.locator(".galDrop")).to_contain_text("Thesis.docx")

    page.unroute("**/api/docs/import-file")
    page.route("**/api/docs/import-file", lambda route: held.append(route))
    page.click("#mYes")
    expect(status).to_contain_text("Converting your file")
    expect(page.locator("#mYes")).to_be_disabled()
    expect(page.locator("#mNo")).to_be_focused()  # Tab and Escape still work after a click with the mouse
    page.press("#mInp", "Enter")  # no second start
    wait_until(page, lambda: held, "the upload")
    held.pop().continue_()
    summary, notice = page.get_by_role("dialog", name="Import summary"), page.locator(".toast", has_text="“My thesis” was imported")
    expect(notice).to_contain_text("6 places need a check")
    expect(summary).to_be_hidden()  # the new document can be read at once
    notice.get_by_role("button", name="Show").click()
    expect(summary.get_by_role("list", name="Left out").get_by_role("listitem")).to_have_text(["Comments 2", "Text in headers and footers"])
    expect(page.locator(".toast", has_text="draft")).to_have_count(0)
    expect(summary.get_by_role("list", name="Please check")).to_have_text("Equations kept as plain text 3")
    page.keyboard.press("Enter")
    expect(summary).to_be_hidden()
    expect(page.locator("#wsHead .fhd.project")).to_contain_text("My thesis")
    expect(page.locator("#cm .cm-content")).to_contain_text("Imported text")
    page.click('#menubar [data-menu="file"]')
    page.get_by_role("menuitem", name="Import summary").click()
    expect(summary).to_be_visible()
    page.keyboard.press("Escape")

    page.set_input_files("#docPick", {"name": "Notes.md", "mimeType": "text/markdown", "buffer": b"# Hi"})
    page.click("#mYes")
    wait_until(page, lambda: held, "the upload")
    page.keyboard.press("Escape")
    expect(page.locator("#modal")).to_be_hidden()
    held.pop().continue_()
    page.locator(".toast", has_text="“Notes” was imported").get_by_role("button", name="Open").click()
    expect(page.locator("#wsHead .fhd.project")).to_contain_text("Notes")
    expect(page.locator(".toast", has_text="need")).to_have_count(0)  # nothing was lost
    assert not held

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("notes.md", "# Hi")
        z.writestr(".git/HEAD", "ref: refs/heads/main\n")
    page.set_input_files("#docPick", {"name": "Repo.zip", "mimeType": "application/zip", "buffer": archive.getvalue()})
    expect(page.locator("#modal")).to_contain_text("Git history")  # a conversion would drop it
    expect(page.locator(".galUpload")).to_have_count(0)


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


def test_work_with_others_shares_an_imported_file_and_a_universe_template(page):
    """Both make the project inside the dialog. The share popover has to follow there as well, not only after a built-in template."""
    register(page, "starts_share")
    team = page.get_by_role("button", name="Work with others")
    invite = page.locator("#sharePop").get_by_role("textbox", name="Username")
    home = page.locator('.sbRail [data-rail="home"]')

    def project(route):
        did = page.request.post("/api/docs/create", data={"title": "Job", "content": "= From the template"}).json()["id"]
        route.fulfill(json={"id": did, "project_id": doc_project(page.request, did), "documents": [did], "files": 0})

    template = {"version": "1.2.0", "license": "MIT", "authors": ["Ann B."], "categories": ["cv"], "keywords": []}
    page.route("**/api/packages/thumbnails/*", lambda route: route.fulfill(status=404))
    page.route("**/api/packages/project", project)
    page.route("**/api/packages", lambda route: route.fulfill(json=[{"name": "nice-cv", "description": "CV", "versions": ["1.2.0"], "template": template}]))
    team.click()
    page.get_by_role("button", name="More templates").click()
    page.locator(".uniCard", has_text="nice-cv").click()
    page.click("#mYes")
    expect(invite).to_be_visible()
    expect(page.locator("#cm .cm-content")).to_contain_text("From the template")

    assert page.request.delete(f"/api/projects/{_project_named(page, 'Job')['id']}").ok  # no project of their own again
    page.keyboard.press("Escape")
    home.click()
    page.reload()
    expect(page.locator("#welcome .wPrimary")).to_be_visible()
    expect(team).to_have_count(0)  # the list does not come back
    page.evaluate("localStorage.removeItem('typst_starts_hidden:starts_share')")
    page.reload()
    team.click()
    page.locator('#mCard input[type="file"]').set_input_files({"name": "Thesis.docx", "mimeType": "application/octet-stream", "buffer": b"PK"})
    page.click("#mYes")
    expect(invite).to_be_visible()
    expect(page.locator("#wsHead .fhd.project")).to_contain_text("Thesis")
    expect(page.locator("#cm .cm-content")).to_contain_text("Imported text")


def _recreate(page, pid, path, text):
    url = f"/api/projects/{pid}/files/{path}"
    version = page.request.get(url).headers["x-file-version"]
    assert page.request.delete(f"{url}?version={version}").ok
    assert put_file(page.request, pid, path, text).ok


def _open_part(page, did):
    page.locator(f'aside [data-package-key="document:{did}:"]').first.click()
    page.locator('#wsFiles [data-package-key="file::Chapters/part.typ"]').click()
    expect(page.locator("#cm .cm-content")).to_have_text("Part text")


# window.gate: a promise every message from the server waits for
SOCKETS = """window.sockets = []; window.WebSocket = class extends WebSocket {
  constructor(...a) { super(...a); sockets.push(this) }
  set onmessage(fn) { super.onmessage = async e => { await window.gate; fn(e) } }
}"""
CLOSE_SOCKETS = "Promise.all(sockets.filter(s => s.readyState < 2).map(s => new Promise(r => { s.addEventListener('close', r); s.close() })))"


def test_open_tab_of_a_recreated_file_shows_the_new_one(page):
    page.add_init_script(SOCKETS)
    register(page, "recreated_file")
    pid, did = _project(page)
    path, url = "Chapters/part.typ", f"/api/projects/{pid}/files/Chapters/part.typ"
    editor = page.locator("#cm .cm-content")
    _open_part(page, did)
    page.context.set_offline(True)  # the page misses the deletion
    page.evaluate(CLOSE_SOCKETS)
    page.click("#cm .cm-content")
    page.keyboard.press("End")
    page.keyboard.type(" unsaved")
    expect(page.locator("#save")).to_contain_text("Offline")
    _recreate(page, pid, path, "New text")
    page.context.set_offline(False)
    expect(editor).to_have_text("New text")
    expect(page.locator("#tabs button.tab[aria-selected=true]")).to_have_attribute("title", f"/{path}")
    assert page.request.get(url).text() == "New text"
    page.click("#cm .cm-content")
    page.keyboard.press("End")
    page.keyboard.type(" goes on")
    wait_until(page, lambda: page.request.get(url).text() == "New text goes on")


@pytest.mark.parametrize("leave", [False, True])
def test_typing_while_a_recreated_file_opens_reaches_no_other_text(page, leave):
    page.add_init_script(SOCKETS)
    register(page, f"recreated_typing{int(leave)}")
    pid, did = _project(page)
    path = "Chapters/part.typ"
    main = page.request.get(f"/api/docs/{did}").json()["content"]
    editor, selected = page.locator("#cm .cm-content"), page.locator("#tabs button.tab[aria-selected=true]")
    _open_part(page, did)
    page.click("#cm .cm-content")
    page.keyboard.press("End")
    page.context.set_offline(True)
    page.evaluate(CLOSE_SOCKETS)
    _recreate(page, pid, path, "New text")
    born = next(f["born"] for f in page.request.get(f"/api/projects/{pid}/files").json()["files"] if f["path"] == path)
    page.evaluate("window.gate = new Promise(r => { window.openGate = r }); 0")  # the new file takes its time to open
    page.context.set_offline(False)
    page.wait_for_function("born => sockets.some(s => s.url.includes(born))", arg=born)
    page.keyboard.type(" KEPT")
    expect(editor).to_have_text("Part text KEPT")
    if leave:
        page.locator('#wsFiles [data-package-key="file::img/dot.png"]').click()
    page.evaluate("openGate()")
    if leave:
        expect(selected).not_to_have_attribute("title", f"/{path}")
    else:
        expect(editor).to_have_text("New text")
        expect(selected).to_have_attribute("title", f"/{path}")
    page.wait_for_function("Object.entries(localStorage).some(([k, v]) => k.startsWith('typst-filestash-') && JSON.parse(v).c === 'Part text KEPT')")
    assert page.request.get(f"/api/docs/{did}").json()["content"] == main
    assert page.request.get(f"/api/projects/{pid}/files/{path}").text() == "New text"
