"""Sources: the project's entries and the paper search in the sidebar, papers as tabs, and quotes."""
import re
import sqlite3
from pathlib import Path

from helpers import (
    doc_project,
    file_text,
    open_project,
    put_file,
    register_api,
    trash_panel,
    wait_doc_sync,
    wait_until,
)
from playwright.sync_api import expect

TEXT = '= City water\n\nRain gardens help.\n\n#bibliography("refs.bib")\n'
TAB = "Green Roofs"  # of the paper of hill2019
BIB = "@article{hill2019,\n  title = {Green {Roofs} at Work},\n  author = {Hill, Ann and Moor, Bo},\n  date = {2019},\n}\n"
PDF = (Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "sources" / "paper.pdf").read_bytes()
LINKED = (Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "sources" / "linked.pdf").read_bytes()
SCAN = (Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "sources" / "scan.pdf").read_bytes()
PDF_ROW = ".srcRow:has(.srcPdf)"
SELECT = """([page, from, to]) => {
  const walk = document.createTreeWalker(document.querySelector(`.srcPage[data-page="${page}"] .textLayer`), NodeFilter.SHOW_TEXT), nodes = []
  let node, text = ''
  while ((node = walk.nextNode())) { nodes.push([text.length, node]); text += node.data }
  const start = text.indexOf(from), end = text.indexOf(to, start) + to.length, range = document.createRange()
  const put = (at, end) => { const [first, n] = nodes.filter(([o]) => end ? o < at : o <= at).at(-1); range[end ? 'setEnd' : 'setStart'](n, at - first) }
  put(start); put(end, true)
  range.startContainer.parentElement.scrollIntoView({ block: 'center' })
  getSelection().removeAllRanges(); getSelection().addRange(range)
}"""


def _open(page, name, content=TEXT):
    register_api(page, name)
    doc = page.request.post("/api/docs/create", data={"title": "Paper", "content": content}).json()["id"]
    project = doc_project(page.request, doc)
    assert put_file(page.request, project, "refs.bib", BIB).ok
    page.goto("/")
    page.locator(".wDocTile", has_text="Paper").click()
    wait_doc_sync(page)
    return doc, project


def test_find_a_paper_add_and_cite_it(page):
    _, project = _open(page, "src_find")
    page.locator('.sbRail [data-rail="sources"]').click()
    row = page.locator(".srcRow")
    expect(row).to_have_count(1)
    expect(row).to_have_attribute("title", re.compile("Green Roofs at Work"))
    expect(row).to_contain_text("Green Roofs at Work")
    search = page.locator("#srcQ")  # a dialog over the panel hides it from roles
    page.locator("#cm .cm-line", has_text="Rain gardens help.").click()
    page.keyboard.press("End")
    page.keyboard.press("ArrowLeft")
    search.fill("rain city")
    page.get_by_role("button", name="Search catalogues").click()
    papers = page.locator(".paperFind .paperCard")
    expect(papers).to_have_count(3)
    found, held = papers.filter(has_text="Rain gardens"), []
    page.route("**/cite", lambda route: held.append(route))
    found.locator(".paperTitle").click()
    dialog = page.get_by_role("dialog", name="Add a source")
    dialog.get_by_role("button", name="Add a source", exact=True).click()
    expect(row.first).to_have_attribute("aria-busy", "true")  # on top of the list before the server has it
    expect(search).to_have_value("")
    held.pop().continue_()
    expect(found.locator(".paperHas")).to_be_visible()
    expect(dialog.get_by_role("button", name="In project", exact=True)).to_be_disabled()
    expect(row.first).to_have_attribute("data-key", "example2021")
    page.keyboard.press("Escape")
    added = page.locator('.srcRow[data-key][title*="Rain gardens"]')
    expect(added.locator(".srcPdf")).to_be_visible()  # the free one came with it
    added.hover()
    added.get_by_role("button", name="Cite", exact=True).click()
    expect(page.locator("#cm .cm-content")).to_contain_text("Rain gardens help @example2021.")
    text = file_text(page.request, project, "refs.bib")
    assert text.startswith(BIB) and "@article{example2021," in text
    page.locator("#srcAdd").click()
    expect(page.locator(".paperHead input")).to_be_focused()
    page.keyboard.type("https://doi.org/10.1038/nature14539")
    page.keyboard.press("Enter")
    expect(papers).to_have_count(1)
    expect(papers.locator(".paperTitle")).to_have_text("Deep learning")
    page.keyboard.press("Escape")

    expect(row).to_have_count(2)
    page.locator("#srcFilterBtn").click()
    page.get_by_role("dialog", name="Filter sources").get_by_role("button", name="Not cited yet").click()
    page.keyboard.press("Escape")
    expect(row).to_have_count(1)
    expect(row).to_have_attribute("title", re.compile("Green Roofs"))
    search.fill("rain")
    expect(row).to_have_count(0)


def _attach(page, project, key="hill2019", data=PDF):
    response = page.request.put(f"/api/projects/{project}/source-pdfs?key={key}", data=data)
    assert response.ok, response.text()
    return response.json()["id"]


def _select(page, number, start, end):
    ready = page.locator(f'.srcPage[data-page="{number}"][data-ready]')
    page.locator(f'.srcPage[data-page="{number}"]').scroll_into_view_if_needed()  # it is drawn once it is near
    expect(ready.locator(".textLayer")).to_contain_text(start)
    page.evaluate(SELECT, [number, start, end])
    expect(page.locator(".srcQuoteBar")).to_be_visible()


def test_quote_from_the_paper(page):
    _, project = _open(page, "src_paper")
    _attach(page, project)
    line = page.locator("#cm .cm-line", has_text="Rain gardens help.")
    line.click()
    page.keyboard.press("End")
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator(PDF_ROW).click()
    expect(page.locator("#tabs .tabw.on")).to_contain_text(TAB)
    expect(page.locator("#preview")).to_be_visible()

    expect(page.locator(".srcRow.on")).to_have_count(1)
    expect(page.locator("#tools")).to_be_hidden()
    page.locator('.srcPage[data-page="2"]').scroll_into_view_if_needed()
    _select(page, 2, "On average", "summer rain")
    page.get_by_role("button", name="Quote", exact=True).click()
    expect(line).to_have_text('Rain gardens help. "On average, the planted roofs held back 58 percent of the summer rain" @hill2019[p. 2]')

    page.locator("#tabs .tab", has_text=TAB).click()
    _select(page, 2, "On average", "summer rain")
    page.get_by_role("button", name="Highlight", exact=True).click()
    marks = page.locator(".srcMarkRow")
    expect(marks).to_have_count(2)  # the quote left one too
    quoted = page.locator(".srcMarkRow.is-quoted")
    expect(quoted).to_have_count(1)
    page.locator(".srcMarkRow.is-mark").get_by_role("button", name="Highlight actions").click()
    page.get_by_role("menuitem", name="Cite page").click()  # in the writer's own words
    expect(line).to_contain_text("summer rain\" @hill2019[p. 2] @hill2019[p. 2]")
    row = page.locator(".srcRow", has_text="Green Roofs at Work")
    row.hover()
    row.get_by_role("button", name="Cite", exact=True).click()
    expect(line).to_contain_text("@hill2019[p. 2] @hill2019[p. 2] @hill2019")


def _open_paper(page):
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator(".srcPdf").click()
    expect(page.locator('.srcPage[data-page="1"][data-ready]')).to_be_visible()


def _write(page, project, path, text):  # over the file that is there, like a co-author
    response = page.request.put(f"/api/projects/{project}/files/{path}?force=true", data=text)
    assert response.ok, response.text()


def _version(page, project, path):
    return page.request.get(f"/api/projects/{project}/files/{path}").headers["x-file-version"]


def _bib(key, name="rain"):
    return f"@article{{{key},\n  title = {{Green Roofs at Work}},\n  doi = {{10.1/{name}}},\n}}\n"


def test_quote_follows_the_cursor_in_a_chapter_and_can_be_undone(page):
    _, project = _open(page, "src_chapter")
    _attach(page, project)
    chapter = "Rain falls on the city.\n\nThe end.\n"
    assert put_file(page.request, project, "ch.typ", chapter).ok
    page.locator("aside .doc .t", has_text="ch.typ").first.click()
    text = page.locator("#cm .cm-content")
    text.locator(".cm-line", has_text="Rain falls").click()
    page.keyboard.press("End")
    _open_paper(page)
    _write(page, project, "ch.typ", "A line from a co-author.\n" + chapter)
    _select(page, 1, "Each roof", "outlet")
    page.get_by_role("button", name="Quote", exact=True).click()
    line = text.locator(".cm-line", has_text="Rain falls")
    expect(line).to_have_text('Rain falls on the city. "Each roof carries a gauge at the outlet" @hill2019[p. 1]')
    page.keyboard.press("Control+z")  # the quote is an edit like any other
    expect(line).to_have_text("Rain falls on the city.")
    expect(text).to_contain_text("A line from a co-author.")

    page.locator("#tabs .tab", has_text=TAB).click()
    delete = f"/api/projects/{project}/files/ch.typ?version="  # the undo may still be on its way into the file
    wait_until(page, lambda: page.request.delete(delete + _version(page, project, "ch.typ")).ok, "chapter deleted")
    _select(page, 1, "Each roof", "outlet")
    page.get_by_role("button", name="Quote", exact=True).click()  # the chapter is gone: the document takes it
    expect(page.locator("#tabs .tabw.on")).to_contain_text("Paper")
    expect(text).to_contain_text("carries a gauge")


def test_quote_uses_the_key_and_file_of_now(page):
    _, project = _open(page, "src_renamed")
    _write(page, project, "refs.bib", _bib("old1"))
    response = page.request.put(f"/api/projects/{project}/source-pdfs?key=old1&doi=10.1/rain", data=PDF)
    assert response.ok
    _open_paper(page)
    page.locator('.sbRail [data-rail="ws"]').click()  # the panel is closed: nothing repaints the list
    expect(page.locator("#srcSide")).to_be_hidden()
    _write(page, project, "refs.bib", _bib("new1"))
    moved = page.request.post(f"/api/projects/{project}/files-move", data={
        "path": "refs.bib", "target": "lit.bib", "version": _version(page, project, "refs.bib"), "fix_refs": True})
    assert moved.ok, moved.text()
    _select(page, 1, "Each roof", "outlet")
    page.get_by_role("button", name="Quote", exact=True).click()
    text = page.locator("#cm .cm-content")
    expect(text).to_contain_text('at the outlet" @new1[p. 1]')
    expect(text).to_contain_text('#bibliography("lit.bib")')


def test_replace_follows_a_renamed_entry(page):
    _, project = _open(page, "src_replace")
    _write(page, project, "refs.bib", _bib("new1"))
    source = page.request.put(f"/api/projects/{project}/source-pdfs?key=old1&doi=10.1/rain", data=PDF).json()["id"]
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator(PDF_ROW).get_by_role("button", name="Source actions").click()
    page.locator("#menu").get_by_text("PDF", exact=True).click()
    with page.expect_file_chooser() as chooser:
        page.locator("#submenu").get_by_text("Replace PDF").click()
    with page.expect_response(lambda r: r.request.method == "PUT" and "source-pdfs" in r.url) as stored:
        chooser.value.set_files({"name": "new.pdf", "mimeType": "application/pdf", "buffer": PDF})
    assert (stored.value.json()["id"], stored.value.json()["key"]) == (source, "new1")
    expect(page.locator(PDF_ROW)).to_have_count(1)
    expect(page.locator("#tabs .tabw.on")).to_contain_text(TAB)


def test_a_reviewer_reads_but_does_not_quote(page, browser, base_url):
    _, project = _open(page, "src_owner")
    _attach(page, project)
    with browser.new_context(base_url=base_url, locale="en-US") as context:
        guest = context.new_page()
        register_api(guest, "src_reviewer")
        assert page.request.post(f"/api/projects/{project}/members", data={"username": "src_reviewer", "role": "reviewer"}).ok
        guest.goto("/")
        open_project(guest, "Paper")
        wait_doc_sync(guest)
        _open_paper(guest)
        guest.evaluate(SELECT, [1, "We compared", "outflow"])
        guest.locator(".srcBar").get_by_role("button", name="Source actions").click()
        expect(guest.get_by_role("menuitem", name="Cite", exact=True)).to_be_disabled()
        guest.keyboard.press("Escape")
        guest.evaluate(SELECT, [1, "We compared", "outflow"])
        expect(guest.get_by_role("button", name="Note", exact=True)).to_be_visible()
        expect(guest.get_by_role("button", name="Quote", exact=True)).to_be_hidden()
        guest.get_by_role("button", name="Note", exact=True).click()
        guest.keyboard.type("Which roof?")
        guest.keyboard.press("Enter")
        expect(guest.locator("#srcCard")).to_be_hidden()

        page.locator('.sbRail [data-rail="sources"]').click()  # everyone in the project sees it, with the name
        page.locator(PDF_ROW).click()
        note = page.locator(".srcMarkRow", has_text="Which roof?")
        expect(note).to_have_attribute("title", re.compile("src_reviewer"))
        note.click()
        card = page.get_by_role("dialog", name="Note")
        expect(card).to_contain_text("We compared the outflow")
        expect(card.get_by_role("button", name="Edit note")).to_have_count(0)
        card.get_by_role("button", name="Close").click()
        guest.locator(".srcMarkRow").get_by_role("button", name="Highlight actions").click()
        guest.get_by_role("menuitem", name="Delete").click()
        expect(guest.locator(".srcMarkRow")).to_have_count(0)
        expect(note).to_have_count(0)
        guest.keyboard.press("Control+z")
        expect(guest.locator(".srcMarkRow", has_text="Which roof?")).to_have_count(1)
        expect(guest.get_by_role("button", name="Undo", exact=True)).to_have_count(0)  # its message goes too
        expect(note).to_have_count(1)


def test_notes_are_found_filtered_and_edited(page, browser, base_url):
    _, project = _open(page, "src_notes")
    source = _attach(page, project)
    with browser.new_context(base_url=base_url, locale="en-US") as context:
        other = context.new_page()
        register_api(other, "src_mate")
        assert page.request.post(f"/api/projects/{project}/members", data={"username": "src_mate", "role": "editor"}).ok
        spot = {"page": 2, "start": 0, "end": 7, "text": "Results"}
        assert other.request.post(f"/api/projects/{project}/source-pdfs/{source}/marks", data={"quote": "Results", "spots": [spot], "label": "2", "note": "Too short"}).ok
    _open_paper(page)
    _select(page, 1, "A planted roof", "water down")
    page.get_by_role("button", name="Note", exact=True).click()
    page.keyboard.type("Chapter two")
    page.keyboard.press("Enter")
    rows = page.locator(".srcMarkRow")
    expect(rows).to_have_count(2)
    rows.first.click()
    page.get_by_role("button", name="Edit note").click()
    page.keyboard.press("End")
    page.keyboard.type(" or three")
    page.get_by_role("dialog", name="Note").get_by_role("button", name="Save").click()
    expect(rows.first).to_contain_text("Chapter two or three")
    page.locator(".srcMark.is-note i").first.hover(force=True)  # it shows its note like a comment in the text
    expect(page.locator("#sourceFile .pvTip")).to_contain_text("Chapter two or three")
    rows.first.hover()
    expect(page.locator("#sourceFile .pvTip")).to_be_hidden()
    spot = {"page": 1, "start": 0, "end": 5, "text": "Green"}
    first = page.request.post(f"/api/projects/{project}/source-pdfs/{source}/marks", data={"quote": "Green", "spots": [spot], "label": "1", "note": "Title"})
    assert first.ok
    expect(rows).to_contain_text(["Title", "Chapter two or three", "Too short"])  # in reading order, not by age
    assert page.request.delete(f"/api/projects/{project}/source-pdfs/{source}/marks/{first.json()['id']}").ok
    expect(rows).to_have_count(2)

    page.locator("#srcFilterBtn").click()
    menu = page.get_by_role("dialog", name="Filter sources")
    menu.get_by_role("searchbox").fill("mate")
    expect(menu.locator(".reviewOption")).to_have_count(1)
    menu.get_by_role("button", name="src_mate").click()
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Too short")
    page.locator(PDF_ROW).click()  # folds under a filter too
    expect(rows).to_have_count(0)
    page.locator(PDF_ROW).click()
    expect(rows).to_have_count(1)
    page.locator("#srcFilterBtn").click()
    menu.get_by_role("button", name="Clear filters").click()
    page.keyboard.press("Escape")
    page.get_by_role("searchbox", name="Search sources").fill("three")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Chapter two")


def test_ctrl_click_on_a_citation_opens_the_quoted_page(page):
    _, project = _open(page, "src_click", TEXT.replace("help.", "help @hill2019[p. 3]."))
    _attach(page, project)
    page.locator("#cm .cm-line span", has_text="hill2019").first.click(modifiers=["Control"])
    expect(page.locator("#tabs .tabw.on")).to_contain_text(TAB)
    expect(page.get_by_label("Page", exact=True)).to_have_value("3")


def test_find_in_the_cite_dialog_and_get_the_free_pdf(page):
    _, project = _open(page, "src_dialog")
    page.locator("#cm .cm-line", has_text="Rain gardens help.").click()
    page.keyboard.press("End")
    page.keyboard.type(" ")
    page.evaluate("window.openCitePicker()")
    dialog = page.get_by_role("dialog", name="Insert citation")
    expect(dialog.locator(".paperCard.own")).to_have_count(1)  # the project's own sources are there at once
    page.keyboard.type("rain city")
    page.keyboard.press("Enter")
    page.locator(".paperCard", has_text="Rain gardens").locator(".paperTitle").click()
    page.get_by_role("button", name="Add and cite").click()
    expect(page.locator("#cm .cm-content")).to_contain_text("Rain gardens help. @example2021")
    assert "@article{example2021," in file_text(page.request, project, "refs.bib")
    page.evaluate("window.openCitePicker()")
    page.keyboard.type("hill green")
    page.keyboard.press("Enter")  # the first of one's own
    expect(page.locator("#cm .cm-content")).to_contain_text("@example2021@hill2019")
    page.locator('.sbRail [data-rail="sources"]').click()
    row = page.locator('.srcRow[title*="Rain gardens"]')
    expect(row.locator(".srcPdf")).to_be_visible()  # it came along
    row.click()
    expect(page.locator("#tabs .tabw.on")).to_contain_text("Rain gardens in dense cities")
    expect(page.locator('.srcPage[data-page="1"][data-ready]')).to_be_visible()


DROP = """(target, [name, type, bytes]) => {
  const data = new DataTransfer()
  data.items.add(new File([new Uint8Array(bytes)], name, { type }))
  for (const type of ['dragenter', 'dragover', 'drop']) target.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: data }))
}"""


def test_enter_in_the_cite_dialog_waits_for_the_own_sources(page):
    held, searches = [], []
    page.on("request", lambda request: searches.append(request.url) if "/api/papers/search" in request.url else None)
    page.route("**/files/refs.bib", lambda route: held.append(route))  # as on a slow connection
    _open(page, "src_enter")
    page.locator("#cm .cm-line", has_text="Rain gardens help.").click()
    page.keyboard.press("End")
    page.keyboard.type(" ")
    page.evaluate("window.openCitePicker()")
    dialog = page.get_by_role("dialog", name="Insert citation")
    page.keyboard.type("hill")
    page.keyboard.press("Enter")
    page.keyboard.type(" green")
    page.keyboard.press("Enter")  # the last one counts
    expect(dialog.locator(".paperList")).to_have_attribute("aria-busy", "true")
    page.route("**/files/refs.bib", lambda route: route.continue_())
    for route in held:
        route.continue_()
    expect(page.locator("#cm .cm-content")).to_contain_text("Rain gardens help. @hill2019")
    expect(dialog).to_have_count(0)
    assert not searches  # Enter took the own source


def test_a_dropped_pdf_finds_its_entry(page):
    _, project = _open(page, "src_drop")
    assert put_file(page.request, project, "more.bib", "@article{roofs, title = {Green Roofs at Work: Ten Summers of Runoff Data}}\n").ok
    page.locator('.sbRail [data-rail="sources"]').click()
    expect(page.locator(".srcRow")).to_have_count(2)
    scan = ["scan.pdf", "application/pdf", list(PDF)]
    page.locator("#srcList").evaluate(DROP, scan)
    expect(page.locator("#tabs .tabw.on")).to_contain_text("Green Roofs at Work: Ten Summers")  # its title stands on the first page
    expect(page.get_by_role("button", name="Assign to another source")).to_be_visible()
    page.locator('.srcRow[data-key="hill2019"]').evaluate(DROP, scan)
    expect(page.locator("#tabs .tabw.on")).to_contain_text(TAB)
    expect(page.locator(PDF_ROW)).to_have_count(2)
    page.locator("#srcList").evaluate(DROP, scan)  # that source has one by now
    expect(page.locator("#pickPop")).to_contain_text("Replace PDF")
    page.keyboard.press("Escape")  # adds nothing
    expect(page.locator("#pickPop")).to_have_count(0)
    expect(page.locator(".srcRow")).to_have_count(2)
    page.locator("#srcList").evaluate(DROP, scan)
    page.locator("#pickPop").get_by_text("New source").click()
    fresh = page.locator('.srcRow[data-key="green"]')  # on top of the list, with its PDF
    expect(page.locator(".srcRow").first).to_have_attribute("data-key", "green")
    expect(fresh.locator(".srcPdf")).to_be_visible()
    expect(page.locator(".srcRow")).to_have_count(3)
    wait_until(page, lambda: "@misc{green,\n  title = {Green Roofs at Work" in file_text(page.request, project, "refs.bib"), "the source in the file")


def test_sources_without_a_catalogue_come_from_bibtex_or_by_hand(page):
    _, project = _open(page, "src_bibtex")
    page.locator('.sbRail [data-rail="sources"]').click()
    rows = page.locator(".srcRow")
    page.locator("#srcAdd").click()
    paste = "(input, text) => { const data = new DataTransfer(); data.setData('text/plain', text); input.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true })) }"
    field, dialog = page.locator(".paperHead input"), page.get_by_role("dialog", name="Add a source")
    field.evaluate(paste, "@book{lost, title={No end}")
    expect(dialog.get_by_role("alert")).to_contain_text("This BibTeX has a mistake")
    field.evaluate(paste, "@book{lake2016, title={Sponge City}, year={2016}}\n@misc{again, title={Green Roofs at Work}, author={Hill, Ann and Moor, Bo}, year={2019}}")
    expect(dialog).to_have_count(0)
    expect(rows).to_have_count(2)  # one was there already
    page.locator("#srcList").evaluate(DROP, ["old.bib", "", list(b"@string{p = {Press}}\n@book{press1, title={Old Print}, publisher=p}\n")])
    expect(rows).to_have_count(3)  # its shortcuts only work in a file of their own
    assert "@string" in file_text(page.request, project, "old.bib")
    page.locator("#srcAdd").click()
    page.keyboard.type("City archive, box 12")
    page.keyboard.press("Enter")
    dialog.get_by_role("button", name="Enter it yourself: “City archive, box 12”").click()
    expect(page.locator('.bibPiece[data-field="title"]')).to_have_text("City archive, box 12")
    expect(page.locator(".srcRow.on")).to_contain_text("City archive, box 12")
    expect(page.locator(".bibList")).to_have_count(0)  # the panel is the only list

    page.locator("#srcAdd").click()  # without a search, and with a field of one's own
    dialog.get_by_role("button", name="Enter it yourself").click()
    page.keyboard.type("The city walk")
    key = dialog.get_by_label("Citation key")
    expect(key).to_have_value("citya")  # the first one has the plain key
    key.fill("lake2016")
    expect(dialog.get_by_role("alert").filter(has_text="already uses")).to_be_visible()
    key.fill("walk1")
    page.keyboard.press("Enter")
    expect(page.locator(".bibKey .bibPiece")).to_have_text("walk1")
    expect(page.locator('.bibPiece[data-field="author"]')).to_be_focused()
    page.locator(".bibMore").click()
    page.locator("#menu").get_by_text("Custom field").click()
    expect(page.locator(".bibOwnName")).to_be_focused()
    page.keyboard.type("Archive box")
    page.keyboard.press("Enter")
    expect(page.locator('.bibPiece[data-field="Archive-box"]')).to_be_focused()
    page.keyboard.type("12b")
    page.keyboard.press("Enter")
    wait_until(page, lambda: "Archive-box = {12b}" in file_text(page.request, project, "refs.bib"), "the own field in the file")


def _edit(page, piece, text):  # one part of the entry, where it stands
    expect(piece).to_have_attribute("contenteditable", "plaintext-only")  # a tab shows its source a moment before one may edit it
    piece.click()
    expect(piece).to_be_focused()
    page.keyboard.press("Control+a")
    page.keyboard.type(text)
    page.keyboard.press("Enter")


def _type_bibtex(page, text):
    page.locator(".bibCm .cm-content").click()
    page.keyboard.press("Control+a")
    page.keyboard.insert_text(text)


def _wait_draft(page):
    wait_doc_sync(page)
    page.locator('.sbRail [data-rail="sources"]').click() if page.locator("#srcSide").is_hidden() else None
    page.locator('.srcRow[data-key="lake2016"]').click()
    expect(page.locator(".bibCm .cm-content")).to_contain_text("Sponge City}")


def test_a_broken_entry_stays_in_the_list_and_can_be_repaired(page):
    _, project = _open(page, "src_broken", "= City water\n\nRain @hill2019 and @lake2016.\n")
    assert put_file(page.request, project, "more.bib", "@book{lake2016,\n  title = {Sponge City,\n  year = {2016},\n}\n@book{sea, title={Sea Level}}\n").ok
    page.locator(":is(#own, #wsFiles) .doc .t").filter(has_text="more.bib").click()
    rows = page.locator(".srcRow")
    expect(rows).to_have_count(2)  # the panel opens with the sources of this file, also those behind the mistake
    rows.filter(has_text="Sponge City").get_by_role("button", name=re.compile("bracket is missing in or after line 2")).click()
    _type_bibtex(page, "@book{lake2016,\n  title = {Sponge City},\n  year = {2016},\n")
    expect(page.locator(".bibState")).to_contain_text("Discard")  # not saved, but kept
    page.reload()
    _wait_draft(page)
    _type_bibtex(page, "@book{lake2016,\n  title = {Sponge City},\n  year = {2016},\n}")
    expect(page.locator(".srcWarn")).to_have_count(0)
    page.get_by_role("button", name="BibTeX").click()
    key, wrong = page.locator(".bibKey .bibPiece"), page.locator(".bibSheet .bibWrong")
    _edit(page, key, "sea")
    expect(wrong).to_contain_text("Name already exists")
    _edit(page, key, "hill2019")
    expect(wrong).to_contain_text("The project already uses this key.")
    _edit(page, key, "lake")  # a new key reaches the text
    expect(page.locator('.srcRow[data-key="lake"]')).to_have_count(1)
    page.locator("#tabs").get_by_text("Paper", exact=True).click()
    expect(page.locator("#cm .cm-content")).to_contain_text("Rain @hill2019 and @lake.")
    assert "@book{lake,\n  title = {Sponge City},\n  year = {2016},\n}\n@book{sea, title={Sea Level}}\n" in file_text(page.request, project, "more.bib")


def test_one_work_in_two_files_is_one_source(page):
    _, project = _open(page, "src_shared")
    assert put_file(page.request, project, "more.bib", BIB + "@book{lake2016, title = {Sponge City}}\n").ok
    _attach(page, project)
    page.locator('.sbRail [data-rail="sources"]').click()
    row = page.locator('.srcRow[data-key="hill2019"]')
    expect(page.locator(".srcRow")).to_have_count(2)
    expect(row).to_have_attribute("data-path", "refs.bib")  # the file this document reads
    page.locator("#srcFilterBtn").click()
    page.get_by_role("dialog", name="Filter sources").get_by_role("button", name="refs.bib").click()
    page.keyboard.press("Escape")
    expect(page.locator(".srcRow")).to_have_count(1)
    row.click(button="right")
    expect(page.locator("#menu").get_by_text("Edit details in more.bib")).to_be_visible()
    page.locator("#menu").get_by_text("Remove from refs.bib").click()
    page.locator('.srcRow[data-key="hill2019"][data-path="more.bib"] .srcPdf').wait_for()  # the other file keeps it, with the PDF
    wait_until(page, lambda: "hill2019" not in file_text(page.request, project, "refs.bib"), "the removal")
    page.keyboard.press("Control+z")
    expect(row).to_have_attribute("data-path", "refs.bib")
    expect(page.locator(".srcRow")).to_have_count(2)


def test_a_source_stands_in_the_files_one_chooses(page):
    _, project = _open(page, "src_files")
    for name in ("more.bib", "third.bib"):
        assert put_file(page.request, project, name, "@book{lake2016, title = {Sponge City}}\n").ok
    _attach(page, project)
    page.locator('.sbRail [data-rail="sources"]').click()
    row = page.locator('.srcRow[data-key="hill2019"]')
    row.click(button="right")
    page.locator("#menu").get_by_text("Edit details").click()
    file, menu = page.locator(".bibFile"), page.get_by_role("dialog", name="Choose files")

    def texts():
        return [file_text(page.request, project, p) for p in ("refs.bib", "more.bib", "third.bib")]

    file.click()
    expect(menu.get_by_role("button", name="refs.bib")).to_be_disabled()  # one file keeps it
    menu.get_by_role("button", name="more.bib").click()
    menu.get_by_role("button", name="third.bib").click()
    page.keyboard.press("Escape")  # it takes effect now
    expect(file).to_have_text("more.bib, refs.bib, third.bib")
    assert all("Hill, Ann and Moor, Bo" in text for text in texts())
    expect(row).to_have_count(1)
    _edit(page, page.locator('.bibPiece[data-field="author"]'), "Winter, Paul")  # one source, whatever file one looks at
    _edit(page, page.locator('.bibPiece[data-field="year"]'), "2020")
    wait_until(page, lambda: all("{Winter, Paul}" in text and "date = {2020}" in text for text in texts()), "the change in every file")
    page.locator(".bibKind").click()
    page.locator("#menu").get_by_text("Report", exact=True).click()
    wait_until(page, lambda: all("@report{hill2019" in text for text in texts()), "the type in every file")
    file.click()
    menu.get_by_role("button", name="refs.bib").click()
    menu.get_by_role("button", name="third.bib").click()
    page.keyboard.press("Escape")
    expect(file).to_have_text("more.bib")
    wait_until(page, lambda: ["hill2019" in text for text in texts()] == [False, True, False], "the entry in one file")
    expect(page.locator(".bibTitle")).to_have_text("Green Roofs at Work")
    expect(page.locator('.srcRow[data-key="hill2019"] .srcPdf')).to_be_visible()  # with its PDF
    page.locator(".bibRow", has_text="File").click()  # the whole row opens it
    menu.get_by_role("button", name="refs.bib").click()
    menu.get_by_role("button", name="more.bib").click()
    page.keyboard.press("Escape")
    expect(file).to_have_text("refs.bib")
    wait_until(page, lambda: ["hill2019" in text for text in texts()] == [True, False, False], "the move")


def test_a_cited_source_says_when_it_leaves_the_file_of_the_document(page):
    _, project = _open(page, "src_unread", TEXT.replace("help.", "help @hill2019."))
    assert put_file(page.request, project, "more.bib", BIB).ok
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator('.srcRow[data-key="hill2019"]').click()
    file = page.locator(".bibFile")
    expect(file).to_have_text("more.bib, refs.bib")
    file.click()
    page.get_by_role("dialog", name="Choose files").get_by_role("button", name="refs.bib").click()
    page.keyboard.press("Escape")
    expect(page.locator("#toast")).to_contain_text("does not read more.bib")
    page.locator("#toast").get_by_role("button", name="Undo").first.click()
    expect(file).to_have_text("more.bib, refs.bib")
    wait_until(page, lambda: "hill2019" in file_text(page.request, project, "refs.bib"), "the entry back")


def test_citing_from_another_file_never_doubles_a_key(page):
    _, project = _open(page, "src_twokeys")
    assert put_file(page.request, project, "more.bib", "@book{hill2019, title = {Sponge City}}\n@book{lake2016, title = {Lakes}}\n").ok
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator("#cm .cm-line", has_text="Rain gardens help.").click()
    page.keyboard.press("End")
    row = page.locator('.srcRow[data-key="hill2019"][data-path="more.bib"]')
    row.hover()
    row.get_by_role("button", name="Cite", exact=True).click()
    text = page.locator("#cm .cm-content")
    expect(text).to_contain_text("Rain gardens help. @hill2019a")  # Typst refuses two files with one key: copied instead
    expect(text).to_contain_text('#bibliography("refs.bib")')
    assert "@book{hill2019a, title = {Sponge City}}" in file_text(page.request, project, "refs.bib")
    row = page.locator('.srcRow[data-key="lake2016"]')
    row.hover()
    row.get_by_role("button", name="Cite", exact=True).click()
    expect(text).to_contain_text("@hill2019a @lake2016")  # reading more.bib would bring the key twice, too
    assert "@book{lake2016, title = {Lakes}}" in file_text(page.request, project, "refs.bib")
    expect(text).to_contain_text('#bibliography("refs.bib")')


def test_phone_quotes_and_returns_to_the_text(page, browser, base_url):
    with browser.new_context(base_url=base_url, locale="en-US", is_mobile=True, has_touch=True, viewport={"width": 390, "height": 844}) as context:
        phone = context.new_page()
        _, project = _open(phone, "src_phone")
        _attach(phone, project)
        phone.tap("#menuMore")
        phone.get_by_role("menuitem", name="Sources").tap()
        phone.locator(PDF_ROW).tap()
        expect(phone.locator("#sourceFile")).to_be_visible()
        box = phone.locator("#sourceFile").bounding_box()
        assert box["width"] == 390
        expect(phone.locator("#srcSide")).to_be_hidden()
        _select(phone, 1, "Each roof", "outlet")
        phone.get_by_role("button", name="Quote", exact=True).tap()
        expect(phone.locator("#sourceFile")).to_be_hidden()
        expect(phone.locator("#cm .cm-content")).to_contain_text('Rain gardens help. "Each roof carries a gauge at the outlet" @hill2019[p. 1]')


def _plain(browser, *words):  # one page without a number per word
    with browser.new_context() as context:
        maker = context.new_page()
        maker.set_content("".join(f'<p style="break-after: page; margin-top: 300px">Rain on day {word} of the walk</p>' for word in words))
        return maker.pdf()


def test_a_paper_without_page_numbers_and_a_selection_over_many_pages(page, browser):
    _, project = _open(page, "src_plain")
    plain = _plain(browser, "one", "two", "three", "four", "five", "six", "seven", "eight")
    assert page.request.put(f"/api/projects/{project}/source-pdfs?key=hill2019", data=plain).ok
    _open_paper(page)
    _select(page, 1, "Rain on day one", "walk")
    page.locator('.srcPage[data-page="8"]').scroll_into_view_if_needed()
    expect(page.locator('.srcPage[data-page="8"][data-ready]')).to_be_visible()
    expect(page.locator('.srcPage[data-page="3"][data-ready]')).to_have_count(0)  # far away and dropped
    expect(page.locator('.srcPage[data-page="1"][data-ready]')).to_have_count(1)  # holds the start of the selection
    page.evaluate("""() => {
      const text = document.querySelector('.srcPage[data-page="8"] .textLayer span').firstChild
      getSelection().extend(text, 4)
    }""")
    expect(page.locator(".srcQuoteBar")).to_be_visible()
    page.get_by_role("button", name="Quote", exact=True).click()
    text = page.locator("#cm .cm-content")
    expect(text).to_contain_text("Rain on day one of the walk Rain on day two of the walk")
    expect(text).to_contain_text("Rain on day seven of the walk Rain")
    page.keyboard.type("41–48")  # the paper does not say its numbers: they wait selected
    expect(text).to_contain_text("@hill2019[pp. 41–48]")

    page.locator("#tabs .tab", has_text=TAB).click()  # the cursor stays in the page number
    _select(page, 2, "Rain", "two")
    page.get_by_role("button", name="Quote", exact=True).click()
    expect(text).to_contain_text('seven of the walk Rain] "Rain on day two" @hill2019[p. 2]')  # behind the block quote, not in it


def test_a_scanned_paper_shows_its_images(page):
    """JPEG 2000, JBIG2 and fax images need decoders of their own; without them the page stays white."""
    _, project = _open(page, "src_scan")
    _attach(page, project, data=SCAN)
    _open_paper(page)
    colors = page.locator(".srcPage canvas").evaluate("""c => [1, 3, 5].map(row => [1, 3].map(col =>
      [...c.getContext('2d').getImageData(c.width * col / 4, c.height * row / 6, 1, 1).data.slice(0, 3)].map(n => n > 128 ? 1 : 0).join('')))""")
    assert colors == [["100", "111"], ["000", "111"], ["000", "111"]]


def test_a_quote_stays_in_its_document(page):
    _, project = _open(page, "src_left")
    _attach(page, project)
    assert page.request.post(f"/api/projects/{project}/docs", data={"title": "Other", "content": "= Other"}).ok
    _open_paper(page)
    page.locator('.sbRail [data-rail="ws"]').click()
    _select(page, 1, "Each roof", "outlet")
    page.get_by_role("button", name="Quote", exact=True).click()
    expect(page.locator("#cm .cm-content")).to_contain_text("carries a gauge")
    page.locator("#wsFiles .doc .t", has_text="Other").first.dispatch_event("click")
    expect(page.locator("#cm .cm-content")).to_have_text("= Other")
    expect(page.locator("#title")).to_have_text("Other")


def test_one_key_in_two_files_keeps_the_pdf_of_its_own_entry(page):
    _, project = _open(page, "src_twins")
    _write(page, project, "refs.bib", _bib("same"))
    assert put_file(page.request, project, "more.bib", _bib("same", "snow").replace("Green Roofs", "Snow Loads")).ok
    assert page.request.put(f"/api/projects/{project}/source-pdfs?key=same&doi=10.1/rain", data=PDF).ok
    page.locator('.sbRail [data-rail="sources"]').click()
    expect(page.locator(PDF_ROW)).to_have_attribute("title", re.compile("Green Roofs"))
    other = page.locator('.srcRow[title*="Snow Loads"]')
    expect(page.locator(PDF_ROW)).to_have_count(1)
    other.get_by_role("button", name="Source actions").click()
    page.locator("#menu").get_by_text("Add a PDF").click()
    expect(page.get_by_role("menuitem", name="Get free PDF")).to_be_disabled()
    expect(page.get_by_role("menuitem", name="Upload PDF")).to_be_disabled()


def test_the_paper_fits_at_a_large_interface_size(page):
    page.add_init_script("localStorage.setItem('typst_ui', '150')")
    _, project = _open(page, "src_large")
    _attach(page, project)
    _open_paper(page)
    _select(page, 1, "Each roof", "outlet")
    pane, bar = page.locator("#sourceFile").bounding_box(), page.locator(".srcQuoteBar").bounding_box()
    assert pane["x"] <= bar["x"] and bar["x"] + bar["width"] <= pane["x"] + pane["width"]
    assert page.locator(".srcPages").evaluate("e => e.scrollWidth <= e.clientWidth")
    # A narrower window: the pages follow at once and the text on top stays there.
    spot = """e => { const p = e.querySelector('[data-page="2"]'); return (e.scrollTop - p.offsetTop) / p.offsetHeight }"""
    pages = page.locator(".srcPages")
    pages.evaluate("""e => { const p = e.querySelector('[data-page="2"]'); e.scrollTop = p.offsetTop + p.offsetHeight / 4 }""")
    wide = pages.evaluate("e => e.clientWidth")
    page.set_viewport_size({"width": 1230, "height": 480})
    page.wait_for_function("w => document.querySelector('.srcPages').clientWidth < w", arg=wide)
    page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    assert pages.evaluate("e => e.scrollWidth <= e.clientWidth")
    assert abs(pages.evaluate(spot) - .25) < .02


def test_a_source_folds_gets_a_name_and_a_pdf(page):
    _, project = _open(page, "src_menu")
    bib = "@article{hill2019, title={Green Roofs}, year={2019}}\n@book{lake2016, title={Sponge City}, year={2016}, doi={10.1234/lake}}\n"
    assert page.request.put(f"/api/projects/{project}/files/refs.bib?force=true", data=bib).ok
    _attach(page, project)
    _open_paper(page)
    bare = page.locator('.srcRow[data-key="lake2016"]')
    bare.hover()
    bare.get_by_role("button", name="Add a PDF").click()
    expect(page.locator("#menu").get_by_text("Upload PDF")).to_be_visible()
    expect(page.locator("#menu").get_by_text("Get free PDF")).to_be_visible()
    page.keyboard.press("Escape")
    bare.click(button="right")
    page.locator("#menu").get_by_text("Rename source").click()
    page.get_by_role("textbox", name="Rename source").fill("Handbook")
    page.keyboard.press("Enter")
    expect(bare.locator("b")).to_have_text("Handbook")
    bare.click(button="right")
    page.locator("#menu").get_by_text("Remove source").click()
    expect(bare).to_have_count(0)
    page.keyboard.press("Control+z")
    expect(bare.locator("b")).to_have_text("Handbook")
    held = []
    page.route("**/source-pdfs/remove", lambda route: held.append(route))
    bare.click(button="right")
    page.locator("#menu").get_by_text("Remove source").click()
    wait_until(page, lambda: held)
    page.keyboard.press("Control+z")  # faster than the server
    with page.expect_response("**/api/trash/*/restore"):
        held.pop().continue_()
    page.unroute("**/source-pdfs/remove")
    expect(bare.locator("b")).to_have_text("Handbook")
    page.locator('.sbRail [data-rail="ws"]').click()  # a tab renames in the list, which opens for it
    page.locator("#tabs").get_by_text(TAB).click(button="right")
    page.locator("#menu").get_by_text("Rename source").click()
    page.locator("#srcList").get_by_role("textbox", name="Rename source").fill("Roofs")
    page.keyboard.press("Enter")
    expect(page.locator("#tabs").get_by_text("Roofs", exact=True)).to_be_visible()
    expect(page.locator(f"{PDF_ROW} b")).to_have_text("Roofs")
    wait_until(page, lambda: "title={Roofs}" in file_text(page.request, project, "refs.bib"), "the saved name")  # the list shows it at once
    _select(page, 1, "A planted roof", "water down")
    page.get_by_role("button", name="Highlight", exact=True).click()
    expect(page.locator(".srcMarkRow")).to_have_count(1)
    page.locator(PDF_ROW).click()  # the whole row folds
    expect(page.locator(".srcMarkRow")).to_have_count(0)
    page.locator(PDF_ROW).click(button="right")
    page.locator("#menu").get_by_text("Remove source").click()  # with its PDF and highlights
    row = page.locator('.srcRow[data-key="hill2019"]')
    expect(row).to_have_count(0)
    expect(page.locator("#sourceFile")).to_be_hidden()
    wait_until(page, lambda: "hill2019" not in page.request.get(f"/api/projects/{project}/files/refs.bib").text(), "the removal")
    page.get_by_role("button", name="Undo", exact=True).last.click()
    expect(row).to_have_attribute("aria-expanded", "false")  # its highlight is back
    wait_until(page, lambda: "hill2019" in page.request.get(f"/api/projects/{project}/files/refs.bib").text(), "the source to come back")
    page.locator(PDF_ROW).click(button="right")
    page.locator("#menu").get_by_text("Edit details").click()
    page.locator(".srcBar").get_by_role("button", name="Source actions").click()
    page.locator("#menu").get_by_text("Remove source").click()  # the same as in the list
    expect(page.locator(PDF_ROW)).to_have_count(0)
    page.reload()  # without Undo it is in the trash
    trash_panel(page)
    gone = page.locator("#trash .doc")
    expect(gone.locator(".srcKind")).to_have_text("Source")
    gone.hover()
    gone.get_by_role("button", name=re.compile("Restore")).click()
    expect(gone).to_have_count(0)
    page.locator('.sbRail [data-rail="sources"]').click()
    expect(page.locator(PDF_ROW)).to_have_attribute("aria-expanded", "false")
    page.locator(PDF_ROW).click(button="right")
    page.locator("#menu").get_by_text("PDF", exact=True).click()
    page.locator("#submenu").get_by_text("Remove PDF").click()
    expect(page.locator(PDF_ROW)).to_have_count(0)
    expect(row).to_have_count(1)
    trash_panel(page)
    expect(gone.locator(".srcKind")).to_have_text("Only PDF")


def test_the_paper_search_narrows_by_filters(page):
    _open(page, "src_filters")
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator("#srcAdd").click()
    dialog, papers = page.get_by_role("dialog", name="Add a source"), page.locator(".paperFind .paperCard")
    expect(page.locator(".paperHead input")).to_be_focused()
    expect(dialog.get_by_role("button", name="Upload PDF")).to_be_visible()  # before a search: this and the field
    expect(dialog.get_by_role("button", name="Search", exact=True)).to_have_count(0)
    page.keyboard.type("city")  # it searches when the typing rests
    expect(papers).to_have_count(3)
    dialog.get_by_role("button", name="Search filters").click()
    dialog.get_by_role("spinbutton", name="Year: From").fill("2016")
    with page.expect_request(lambda r: "year_from=2016" in r.url and "year_to=2020" in r.url):
        dialog.get_by_role("spinbutton", name="Year: To").fill("2020")
        page.keyboard.press("Enter")
    expect(papers).to_have_count(1)
    expect(papers.locator(".paperDetail")).to_contain_text("Shade lowers the surface temperature")
    dialog.get_by_role("button", name="Review article").click()
    with page.expect_request(lambda r: "type=review%2Cdissertation" in r.url):
        dialog.get_by_role("button", name="Thesis").click()
    expect(dialog.get_by_role("button", name="Thesis")).to_have_attribute("aria-pressed", "true")
    dialog.get_by_role("searchbox", name="Find a filter").fill("lang")  # finds options and whole sections
    expect(dialog.get_by_role("button", name="German")).to_be_visible()
    expect(dialog.get_by_role("button", name="Thesis")).to_be_hidden()
    dialog.get_by_role("button", name="Clear filters").click()
    expect(papers).to_have_count(3)
    dialog.get_by_role("searchbox", name="Topic, title, DOI, ISBN or BibTeX").click()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")  # adds the chosen one
    expect(papers.nth(1).locator(".paperHas")).to_be_visible()


def test_the_paper_search_says_what_went_wrong_and_takes_the_newest_words(page):
    _open(page, "src_newest")
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator("#srcAdd").click()
    dialog, papers, held = page.get_by_role("dialog", name="Add a source"), page.locator(".paperFind .paperCard"), []
    field = dialog.get_by_role("searchbox")
    page.route("**/api/papers/search?q=slow*", lambda route: held.append(route))
    field.fill("slow")
    with page.expect_request("**/api/papers/search?q=slow*"):
        field.press("Enter")
    field.fill("city")
    field.press("Enter")  # does not wait for the first answer
    expect(papers).to_have_count(3)
    wait_until(page, lambda: held)
    held.pop().fulfill(json={"papers": [], "more": False, "total": 0})
    page.route("**/cite", lambda route: route.fulfill(status=502, json={"detail": "Registry is down"}))
    papers.first.locator(".paperText").press("Enter")  # opens it
    expect(papers.first.locator(".paperDetail")).to_be_visible()
    papers.first.locator(".paperText").press("Enter")  # and takes it
    expect(dialog.get_by_role("alert")).to_contain_text("Registry is down")
    expect(papers).to_have_count(3)


def test_a_source_is_edited_where_it_stands_and_goes_to_another_project(page):
    _, project = _open(page, "src_places")
    other = page.request.post("/api/projects", data={"title": "Second"}).json()["id"]
    for name in ("one.bib", "two.bib"):
        assert put_file(page.request, other, name, "% x\n").ok
    _attach(page, project)
    page.reload()
    wait_doc_sync(page)
    page.locator('.sbRail [data-rail="sources"]').click()
    row = page.locator('.srcRow[data-key="hill2019"]')

    def menu(name):
        row.hover()
        row.get_by_role("button", name="Source actions").click()
        page.locator("#menu").get_by_text(name, exact=True).click()
    menu("Edit details")
    author = page.locator('.bibPiece[data-field="author"]')
    expect(author).to_have_text("Ann Hill and Bo Moor")
    author.click()
    expect(author).to_have_text("Hill, Ann and Moor, Bo")  # what the file says
    _edit(page, author, "Winter, Paul")
    expect(author).to_have_text("Paul Winter")
    wait_until(page, lambda: "author = {Winter, Paul}" in file_text(page.request, project, "refs.bib"), "the author in the file")
    menu("Copy to")
    page.locator("#submenu").get_by_text("Second").click()
    page.locator("#submenu").get_by_text("two.bib").click()
    expect(page.locator("#toast")).to_contain_text("Copied to Second")
    wait_until(page, lambda: "Winter, Paul" in file_text(page.request, other, "two.bib"), "the copy")
    def held():
        return [s["key"] for s in page.request.get(f"/api/projects/{other}/source-pdfs").json()["sources"]]
    assert held() == ["hill2019"]
    menu("Move to")
    page.locator("#submenu").get_by_text("Second").click()
    page.locator("#submenu").get_by_text("one.bib").click()
    expect(row).to_have_count(0)
    page.get_by_role("button", name="Undo", exact=True).click()
    expect(row).to_have_count(1)
    assert held() == ["hill2019"]  # it was there before


def test_a_pdf_without_an_entry_gets_one_with_its_details(page):
    _, project = _open(page, "src_loose")
    assert page.request.put(f"/api/projects/{project}/source-pdfs?title=Salt", data=PDF).ok
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator(PDF_ROW).click()
    page.locator(".srcBar .srcDetails").click()
    expect(page.locator('.bibPiece[data-field="title"]')).to_have_text("Salt")
    wait_until(page, lambda: "title = {Salt}" in file_text(page.request, project, "refs.bib"), "the entry in the file")


def test_a_pdf_among_the_project_files_opens_in_the_viewer(page):
    _, project = _open(page, "src_letter")
    assert put_file(page.request, project, "letter.pdf", PDF).ok
    page.reload()
    wait_doc_sync(page)
    page.locator("#wsFiles .doc .t", has_text="letter.pdf").click()
    expect(page.locator('.srcPage[data-page="1"][data-ready]')).to_be_visible()
    expect(page.locator("#tools")).to_be_hidden()
    expect(page.locator(".srcBar .srcDetails")).to_have_count(0)  # it is a file, not a source
    page.locator("#tabs .tab", has_text="Paper").click()
    expect(page.locator("#sourceFile")).to_be_hidden()
    expect(page.locator("#cm")).to_be_visible()


def _marks(page, kind):  # the marked words
    return page.evaluate("kind => [...CSS.highlights.get(kind) || []].map(String)", kind)


class _marked:  # a mark is no element: the pointer goes to its place
    def __init__(self, page, kind, words=None):
        self.page = page
        wait_until(page, lambda: words in _marks(page, kind) if words else _marks(page, kind), "the mark")
        self.at = page.evaluate(
            "([kind, words]) => { const r = [...CSS.highlights.get(kind)].find(r => !words || String(r) === words).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2] }",
            [kind, words],
        )

    def click(self):
        self.page.mouse.click(*self.at)

    def hover(self):
        self.page.mouse.move(*self.at)


def test_comments_and_suggestions_stand_at_the_source(page):
    doc, project = _open(page, "src_comment")
    more = BIB + "@book{lake2016,\n  title = {Sponge City},\n  year = {2016},\n}\n"
    assert page.request.put(f"/api/projects/{project}/files/refs.bib?force=true", data=more).ok
    assert page.request.post(f"/api/docs/{doc}/comments", data={"path": "refs.bib", "text": "Which year?", "anchor": 8}).ok
    page.reload()
    wait_doc_sync(page)
    page.locator("#reviewRail").click()
    page.locator("#reviewList .cRow", has_text="Which year?").click()  # opens the source, not the file
    expect(page.locator("#pop")).to_contain_text("Which year?")
    expect(page.locator("#commentPopTitle")).to_contain_text("Year")
    expect(page.locator(".bibKey .bibPiece")).to_have_text("lake2016")
    expect(page.locator("#cmWrap")).to_be_hidden()
    page.keyboard.press("Escape")
    _marked(page, "bib-note").click()
    expect(page.locator("#pop")).to_contain_text("Which year?")
    page.locator('#pop button[title="Done"]').click()
    wait_until(page, lambda: _marks(page, "bib-note") == [], "the mark to go")

    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator('.srcRow[data-key="hill2019"]').click()
    page.locator('.bibPiece[data-field="author"]').click(position={"x": 12, "y": 8})
    page.locator(".srcBar").get_by_role("button", name="Comment", exact=True).click()
    page.keyboard.type("A good one")
    page.keyboard.press("Enter")
    wait_until(page, lambda: _marks(page, "bib-note") == ["Ann Hill"], "the mark on the name one was in")

    def comments():
        return page.request.get(f"/api/docs/{doc}/comments", params={"path": "refs.bib"}).json()["comments"]

    wait_until(page, lambda: ("A good one", 3) in [(c["text"], c["anchor"]) for c in comments()], "the comment")
    page.keyboard.press("Escape")
    left = [page.locator("#bibBar").get_by_role("button", name=name, exact=True).bounding_box()["x"] for name in ("Comment", "Suggest", "BibTeX")]
    assert left == sorted(left)  # as in the text's toolbar
    title = page.locator('.bibPiece[data-field="title"]')
    title.click()
    page.keyboard.press("End")
    page.keyboard.press("Control+Shift+ArrowLeft")  # only one word
    page.locator(".srcBar").get_by_role("button", name="Comment", exact=True).click()
    page.keyboard.type("Rather: in use")
    page.keyboard.press("Enter")
    wait_until(page, lambda: "Work" in _marks(page, "bib-note"), "the mark on the word")
    wait_until(page, lambda: ("Rather: in use", "Work") in [(c["text"], c["quote"]) for c in comments()], "the comment on the word")
    page.keyboard.press("Escape")
    _marked(page, "bib-note", "Work").hover()
    expect(page.locator(".bibTip")).to_contain_text("Rather: in use")
    page.locator('.srcBar [title="BibTeX"]').click()
    page.locator(".bibNoted", has_text="Work").click()
    expect(page.locator("#pop")).to_contain_text("Rather: in use")
    page.keyboard.press("Escape")
    page.locator('.srcBar [title="BibTeX"]').click()

    page.locator(".srcBar").get_by_role("button", name="Suggest", exact=True).click()
    expect(page.locator("#suggestionToggle")).to_have_attribute("aria-pressed", "true")
    title = page.locator(".bibTitle")
    title.locator(".bibPiece").click()
    page.keyboard.press("End")
    page.keyboard.type(" and Home")
    assert _marks(page, "bib-change") == [" and Home"]  # at once, and only what is new
    _edit(page, title.locator(".bibPiece"), "Greener Roofs")  # the same place, and nothing is written yet
    expect(title).to_have_class(re.compile("bib-proposed"))
    assert file_text(page.request, project, "refs.bib") == more
    _edit(page, page.locator('.bibPiece[data-field="author"]'), "Hill, Ann and Moor, Bo and Lee, Kim")
    wait_until(page, lambda: "Kim Lee" in _marks(page, "bib-change"), "the new name")
    assert not any("Moor" in words for words in _marks(page, "bib-change"))  # who was there before is no change
    _marked(page, "bib-change", "Kim Lee").hover()
    expect(page.locator(".bibTip")).to_have_text("Kim Lee")  # nor does the hint repeat the others
    names = page.locator('.bibPiece[data-field="author"]')
    left, right, y = page.evaluate(
        """() => { const node = document.querySelector('.bibPiece[data-field="author"]').firstChild, r = new Range()
        r.setStart(node, 0); r.setEnd(node, 3); const b = r.getBoundingClientRect(); return [b.left, b.right, b.top + b.height / 2] }"""
    )
    page.mouse.move(left + 1, y)  # a word is marked as one reads it, and typed over
    page.mouse.down()
    page.mouse.move(right, y, steps=4)
    page.mouse.up()
    assert page.evaluate("getSelection().toString()") == "Ann"
    page.keyboard.type("Anna")
    page.keyboard.press("Enter")
    expect(names).to_have_text("Anna Hill, Bo Moor, and Kim Lee")
    original = page.locator(".srcBar").get_by_role("button", name="Original")
    original.click()
    expect(title).to_have_text("Green Roofs at Work")
    original.click()
    expect(title).to_contain_text("Greener Roofs")
    _edit(page, page.locator(".bibKey .bibPiece"), "roofs")  # nor in the citations
    assert file_text(page.request, project, "refs.bib") == more
    expect(names).to_have_text("Anna Hill, Bo Moor, and Kim Lee")
    left, right, y = page.evaluate(
        """() => { const node = document.querySelector('.bibPiece[data-field="author"]').firstChild, r = new Range()
        r.setStart(node, 14); r.setEnd(node, 17); const b = r.getBoundingClientRect(); return [b.left, b.right, b.top + b.height / 2] }"""
    )
    page.mouse.move(left + 1, y)
    page.mouse.down()
    page.mouse.move(right, y, steps=4)
    page.mouse.up()  # a part of a name, as one reads it
    page.locator(".srcBar").get_by_role("button", name="Comment", exact=True).click()  # also while one suggests
    page.keyboard.type("Is that all?")
    page.keyboard.press("Enter")
    wait_until(page, lambda: "Moor" in " ".join(_marks(page, "bib-note")), "its mark")
    assert "Is that all?" not in [c["text"] for c in comments()]  # it waits in the draft like every change
    expect(page.locator("#sugCount")).to_contain_text("1 comment")
    page.keyboard.press("Escape")
    _attach(page, project, "roofs")
    page.locator('.srcRow[data-key="roofs"] .srcPdf').click()
    expect(page.locator(".srcPage").first).to_be_visible()
    assert page.locator("#paperBar").bounding_box()["y"] < page.locator("#sugBar").bounding_box()["y"]  # below the tools, as everywhere
    page.locator("#tabs button.tab", has_text="Paper.typ").click()
    page.locator("#tabs button.tab", has_text="Greener Roofs").click()
    if page.locator("#sourceFile").is_visible():
        page.locator(".srcBar").get_by_role("button", name="Details").click()
    expect(title).to_contain_text("Greener Roofs")  # the proposal outlasts every change of the tab
    expect(page.locator("#tabs .tabw", has_text="Greener Roofs")).to_have_count(1)  # one tab for the paper and its details
    page.locator("#sugSend").click()
    page.locator("#mYes").click()
    wait_until(page, lambda: page.request.get(f"/api/projects/{project}/proposals").json()["packages"], "the suggestion")
    sent = page.request.get(f"/api/projects/{project}/proposals").json()["packages"][0]["id"]
    talk = page.request.get(f"/api/docs/{doc}/comments", params={"path": "refs.bib", "package_id": sent}).json()["comments"]
    assert [(c["text"], c["anchor"]) for c in talk] == [("Is that all?", 3)]


def test_highlights_notes_and_comments_go_along_with_a_proposal(page, browser, base_url):
    doc, project = _open(page, "src_along")
    _attach(page, project)

    def live():
        return [m["note"] for m in page.request.get(f"/api/projects/{project}/source-pdfs").json()["sources"][0]["marks"]]

    with browser.new_context(base_url=base_url, locale="en-US") as context:
        other = context.new_page()
        register_api(other, "src_reader")
        assert page.request.post(f"/api/projects/{project}/members", data={"username": "src_reader", "role": "reviewer"}).ok
        other.goto("/")
        other.locator(".wDocTile", has_text="Paper").click()
        wait_doc_sync(other)
        other.locator("#suggestionToggle").click()
        expect(other.locator("#suggestionToggle")).to_have_attribute("aria-pressed", "true")
        _open_paper(other)
        _select(other, 1, "A planted roof", "water down")
        other.get_by_role("button", name="Note", exact=True).click()
        other.keyboard.type("Say how much")
        other.keyboard.press("Enter")
        expect(other.locator(".srcMark.is-proposed")).to_have_count(1)
        _select(other, 1, "Green", "Work")
        other.get_by_role("button", name="Highlight", exact=True).click()
        expect(other.locator(".srcMarkRow.is-proposed")).to_have_count(2)
        expect(other.locator("#sugCount")).to_have_text("2 highlights")
        assert live() == []
        other.wait_for_function("""() => new Promise(done => { const open = indexedDB.open('typst-proposal-drafts', 1); open.onsuccess = () => {
            const all = open.result.transaction('drafts').objectStore('drafts').getAll(); all.onsuccess = () => { open.result.close(); done(all.result[0]?.marks?.length === 2) } } })""")
        other.reload()  # they wait in the draft
        wait_doc_sync(other)
        other.locator("#tabs button.tab").first.click()  # the paper was open again
        other.locator("#suggestionToggle").click()
        other.locator("#mYes").click()
        expect(other.locator("#sugCount")).to_have_text("2 highlights")
        other.locator('.sbRail [data-rail="sources"]').click()
        other.locator(".srcRow").click()
        other.locator(".srcBar").get_by_role("button", name="Details").click()
        other.locator('.bibPiece[data-field="title"]').dblclick()
        other.locator(".srcBar").get_by_role("button", name="Comment", exact=True).click()
        other.keyboard.type("The right paper?")
        other.keyboard.press("Enter")
        expect(other.locator("#sugCount")).to_have_text("1 comment · 2 highlights")
        other.locator("#sugSend").click()
        other.locator("#mYes").click()
        expect(other.locator("#sugBar")).to_be_hidden()
        expect(other.locator(".srcMark.is-proposed")).to_have_count(0)
    assert live() == [] and page.request.get(f"/api/docs/{doc}/comments", params={"path": "refs.bib"}).json()["comments"] == []

    package, = page.request.get(f"/api/projects/{project}/proposals").json()["packages"]
    assert (package["file_count"], package["mark_count"]) == (0, 2)
    page.evaluate("a => window.openTopPackage({ project: a[0], id: a[1] })", [project, package["id"]])
    expect(page.locator("#sugCount")).to_contain_text("2 highlights")
    page.locator('.sbRail [data-rail="ws"]').click()
    rows = page.locator("#wsFiles .package-file")
    expect(rows).to_have_text(["Green Roofs at Work2", "Green Roofs at Work · Details1"])  # the paper and its entry: no changed file leads there
    rows.last.click()
    wait_until(page, lambda: _marks(page, "bib-note") != [], "the mark of the comment")
    _marked(page, "bib-note").click()
    expect(page.locator("#pop")).to_contain_text("The right paper?")
    page.keyboard.press("Escape")
    rows.first.click()
    expect(page.locator(".srcMark.is-proposed")).to_have_count(2)
    page.keyboard.press("Escape")
    page.locator(".srcMark.is-note i").first.click(force=True)
    page.get_by_role("dialog", name="Note").get_by_role("button", name="Accept").click()
    wait_until(page, lambda: live() == ["Say how much"], "the note")
    expect(page.locator(".srcMark.is-proposed")).to_have_count(1)
    page.locator("#sugSend").click()
    expect(page.locator("#sugBar")).to_be_hidden()
    wait_until(page, lambda: sorted(live()) == ["", "Say how much"], "the highlight")
    expect(page.locator(".srcMark")).to_have_count(2)
    assert page.request.get(f"/api/projects/{project}/proposals").json()["packages"] == []


def test_every_tab_has_the_buttons_of_the_suggestion_mode(page):
    _, project = _open(page, "src_bars")
    _attach(page, project)
    _write(page, project, "part.typ", "Hi there\n")
    page.reload()
    wait_doc_sync(page)
    order = """bar => [...document.querySelector(bar).querySelectorAll('button, label')].map(b => [b.title || b.className, b.getBoundingClientRect()])
      .filter(([, r]) => r.width).sort(([, a], [, b]) => a.left - b.left).map(([name, r]) => [name, r.left, r.right])"""
    names = [name for name, *_ in page.evaluate(order, "#reviewGroup")]
    assert [name.startswith(start) for name, start in zip(names, ["Comment", "Suggest"], strict=False)] == [True, True], names
    page.locator("#suggestionToggle").click()
    expect(page.locator("#suggestionToggle")).to_have_attribute("aria-pressed", "true")
    _open_paper(page)
    bar = page.locator("#paperBar")

    def tidy():
        row = page.evaluate(order, "#paperBar")
        return all(a[2] <= b[1] + 0.5 for a, b in zip(row, row[1:], strict=False))

    for width in (1400, 900, 760):  # what one writes with comes first, and nothing lies on anything else
        page.set_viewport_size({"width": width, "height": 800})
        wait_until(page, tidy, f"a tidy bar at {width}")
        assert page.evaluate(order, "#paperBar")[0][0].startswith("Suggest")
        assert bar.evaluate("e => e.scrollWidth <= e.clientWidth")
    expect(bar.get_by_role("button", name="Suggest", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(bar.get_by_role("button", name="Comment")).to_have_count(0)  # a PDF has notes
    bar.get_by_role("button", name="Show original").click()
    expect(bar.get_by_role("button", name="Show original")).to_have_attribute("aria-pressed", "true")
    bar.get_by_role("button", name="Show original").click()
    page.locator('.sbRail [data-rail="ws"]').click()
    page.locator("#wsFiles .doc .t", has_text="part.typ").click()
    expect(page.locator("#cNew")).to_be_visible()  # also after a tab that has no comments
    page.locator("#tabs button.tab", has_text="Green Roofs at Work").click()
    page.set_viewport_size({"width": 390, "height": 800})
    expect(bar.get_by_role("button", name="Suggest", exact=True)).to_be_in_viewport()  # a phone shows the bar as well
    expect(bar.get_by_role("button", name="Actions")).to_be_in_viewport()
    expect(page.locator("#sugBar")).to_be_in_viewport()


def test_no_tab_ever_shows_the_name_of_a_bib_file(page):
    _, project = _open(page, "src_tabs")
    more = BIB + "@book{lake2016,\n  title = {Sponge City},\n  year = {2016},\n}\n"
    _write(page, project, "refs.bib", more)
    page.add_init_script("""window.tabNames = new Set()
      new MutationObserver(() => { for (const n of [...document.querySelectorAll('#tabs .tn'), document.querySelector('#title')]) if (n) tabNames.add(n.textContent) })
        .observe(document, { subtree: true, childList: true, characterData: true })""")
    page.reload()
    wait_doc_sync(page)
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator('.srcRow[data-key="hill2019"]').click()
    tab = page.locator("#tabs .tabw", has_text="Green Roofs at Work")
    expect(tab).to_have_count(1)
    text = page.locator("#tabs button.tab", has_text="Paper.typ")
    text.click()
    page.locator('.srcRow[data-key="lake2016"]').click()
    expect(page.locator("#tabs .tabw", has_text="Sponge City")).to_have_count(1)
    page.reload()
    wait_doc_sync(page)
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator('.srcRow[data-key="lake2016"]').click()
    expect(page.locator("#tabs .tabw", has_text="Sponge City")).to_have_count(1)
    text.click()
    page.locator("#tabs button.tab", has_text="Sponge City").click()
    page.locator("#suggestionToggle").evaluate("b => b.click()")
    expect(page.locator("#suggestionToggle")).to_have_attribute("aria-pressed", "true")
    text.click()
    page.locator("#tabs button.tab", has_text="Sponge City").click()
    _edit(page, page.locator(".bibTitle .bibPiece"), "Sponge Cities")
    expect(page.locator("#tabs .tabw", has_text="Sponge Cities")).to_have_count(1)
    page.locator("#sugDiscard").click()
    page.locator("#mYes").click()
    expect(page.locator("#tabs .tabw", has_text="Sponge City")).to_have_count(1)
    assert [n for n in page.evaluate("[...tabNames]") if ".bib" in n] == []


def test_one_card_leads_through_the_change_and_what_is_said_about_it(page):
    doc, project = _open(page, "src_card")
    base = file_text(page.request, project, "refs.bib")
    new = base.replace("Moor, Bo", "Moore, Bo")
    assert new != base
    line = next(i for i, text in enumerate(base.splitlines(), 1) if "Moor, Bo" in text)
    names = re.search(r"\{(.*Moor, Bo.*)\}", base).group(1)
    said = {"path": "refs.bib", "anchor": line, "text": "All of them?", "quote": names, "anchor_quote": names}
    assert page.request.post(f"/api/docs/{doc}/comments", data=said).ok
    change = {"kind": "file", "path": "refs.bib", "action": "modify", "base": base, "content": new, "changes": [{"old_string": base, "new_string": new}]}
    package = page.request.post(f"/api/projects/{project}/proposals", data={"title": "A name", "files": [change]}).json()["id"]
    page.reload()
    wait_doc_sync(page)
    page.evaluate("entry => window.openTopPackage(entry)", {"project": project, "id": package})
    page.wait_for_function("window.changeSession?.package")
    page.locator("#wsFiles .doc .t", has_text="refs.bib").click()
    wait_until(page, lambda: _marks(page, "bib-note") and _marks(page, "bib-change"), "both marks")
    pop = page.locator("#pop")
    _marked(page, "bib-change").click()  # the comment covers this word too
    expect(pop.locator(".sugAccept")).to_be_visible()
    expect(pop.locator(".popStep")).to_have_text("1 / 2")
    pop.get_by_role("button", name="Next").click()
    expect(pop).to_contain_text("All of them?")
    expect(pop.locator(".sugAccept")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(pop).to_be_hidden()
    x, y = page.evaluate("() => { const b = [...[...CSS.highlights.get('bib-note')][0].getClientRects()][0]; return [b.left + 4, b.top + b.height / 2] }")
    page.locator(".bibKey").hover()
    page.mouse.click(x, y)  # words with only the comment open that first
    expect(pop.locator(".popStep")).to_have_text("2 / 2")
    expect(pop).to_contain_text("All of them?")
    pop.get_by_role("button", name="Previous").click()
    pop.locator(".sugAccept").click()
    wait_until(page, lambda: "Moore, Bo" in file_text(page.request, project, "refs.bib"), "the accepted name")
    left = page.request.get(f"/api/docs/{doc}/comments", params={"path": "refs.bib"}).json()["comments"]
    assert [c["text"] for c in left] == ["All of them?"]


def test_a_proposal_leads_from_one_changed_source_to_the_next(page):
    _, project = _open(page, "src_review")
    base = BIB + "@book{lake2016,\n  title = {Sponge City},\n  eprint = {1},\n}\n@book{sea, title = {Sea}, isbn = {9}}\n"
    new = base.replace("{1}", "{2}").replace(", isbn = {9}", "")
    assert page.request.put(f"/api/projects/{project}/files/refs.bib?force=true", data=base).ok
    change = {"kind": "file", "path": "refs.bib", "action": "modify", "base": base, "content": new, "changes": [{"old_string": base, "new_string": new}]}
    package = page.request.post(f"/api/projects/{project}/proposals", data={"title": "Two fixes", "files": [change]}).json()["id"]
    page.reload()
    wait_doc_sync(page)
    page.evaluate("entry => window.openTopPackage(entry)", {"project": project, "id": package})
    page.wait_for_function("window.changeSession?.package")
    page.locator("#wsFiles .doc .t", has_text="refs.bib").click()
    title, changed = page.locator(".bibTitle"), page.locator(".bibSheet .bib-proposed")
    expect(title).to_have_text("Sponge City")
    expect(changed).to_contain_text("eprint")  # also a field that has no place of its own
    page.locator(".srcBar").get_by_role("button", name="Next item").click()
    expect(title).to_have_text("Sea")
    changed.click()
    expect(page.locator("#pop .sugDel")).to_have_text("9")
    page.locator("#pop .sugAccept").click()
    expect(changed).to_have_count(0)
    wait_until(page, lambda: "isbn" not in file_text(page.request, project, "refs.bib"), "the accepted change")
    assert "eprint = {1}" in file_text(page.request, project, "refs.bib")


WATER = "@article{water2022,\n  title = {City Water: What the Papers Say},\n  author = {Reed, Eve},\n  year = {2022},\n}\n"
SPOT = """([page, words]) => {
  const span = [...document.querySelectorAll(`.srcPage[data-page="${page}"] .textLayer span`)].find(s => s.textContent.includes(words)), range = document.createRange(), at = span.textContent.indexOf(words)
  range.setStart(span.firstChild, at); range.setEnd(span.firstChild, at + words.length)
  const r = range.getBoundingClientRect()
  return [r.left + r.width / 2, r.top + r.height / 2]
}"""


def _press(page, number, words):
    """A click on printed words of the open PDF."""
    box = page.locator(f'.srcPage[data-page="{number}"][data-ready] .textLayer')
    expect(box).to_contain_text(words)
    page.mouse.click(*page.evaluate(SPOT, [number, words]))


def test_a_citation_leads_to_its_paper_and_back(page):
    _, project = _open(page, "src_links")
    assert put_file(page.request, project, "more.bib", WATER).ok
    _attach(page, project)
    _attach(page, project, "water2022", LINKED)
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator(".srcRow", has_text="City Water").click()
    card, back, tab, pages = page.locator("#srcCard"), page.locator(".srcBack"), page.locator("#tabs .tabw.on"), page.locator(".srcPages")
    page.wait_for_function("document.querySelector('.srcPage[data-ready]')")
    expect(back).to_be_hidden()

    _press(page, 1, "[1]")  # not in the project, but the catalogues know it and have its PDF
    expect(card.locator(".barTitle")).to_have_text("Reference [1]")
    expect(card).to_contain_text("small planted basins")
    pages.evaluate("e => { e.scrollTop = 60 }")
    held = []
    page.route("**/cite", lambda route: held.append(route))
    card.get_by_role("button", name="Add and read").click()
    coming = page.locator('.srcRow[aria-busy="true"]', has_text="Rain gardens")  # in the list from the first moment, as from the paper search
    expect(coming.locator(".spin")).to_be_visible()
    held[0].continue_()
    page.unroute("**/cite")
    expect(tab).to_contain_text("Rain gardens")
    expect(card).to_be_hidden()
    expect(page.locator(".srcRow.on")).to_contain_text("Rain gardens")
    back.click()
    expect(tab).to_contain_text("City Water")
    expect(back).to_be_hidden()
    page.wait_for_function("Math.abs(document.querySelector('.srcPages').scrollTop - 60) < 2")

    _press(page, 1, "[2]")  # one of the project's own
    expect(card.locator(".paperHas")).to_have_text("In project")
    card.get_by_role("button", name="Read later").click()
    expect(page.locator(".srcRow", has_text="Green Roofs").locator('[data-state="todo"]')).to_have_count(1)
    card.get_by_role("button", name="Open PDF").click()
    expect(tab).to_contain_text(TAB)
    page.keyboard.press("Alt+ArrowLeft")
    expect(tab).to_contain_text("City Water")
    page.wait_for_function("document.querySelector('.srcPage[data-ready]')")

    _press(page, 1, "Section 2")  # a place in the same PDF
    expect(page.locator(".srcPageNo")).to_have_value("2")
    back.click()
    expect(page.locator(".srcPageNo")).to_have_value("1")
    page.route("**/api/papers/reference", lambda route: route.fulfill(json={"paper": {
        "id": "W200", "doi": "10.1038/nature14539", "title": "Deep learning", "authors": ["Yann LeCun"], "more_authors": False, "year": 2015, "cited": 9,
        "container": "Nature", "abstract": "Many layers learn. " * 60, "type": "article", "free_pdf": False}}))
    _press(page, 1, "[4]")
    card.get_by_role("button", name="Show more").click()
    expect(card.get_by_role("button", name="Read later")).to_be_in_viewport(ratio=1)  # the buttons stay below a long abstract
    expect(card).to_have_class("moreBelow")
    card.evaluate("e => { e.scrollTop = 40 }")
    expect(card).to_have_class("moreBelow moreAbove")
    card.get_by_role("button", name="Show less").click()
    expect(card.get_by_role("button", name="Show more")).to_be_visible()
    card.get_by_role("button", name="Add a source").click()
    expect(page.locator(".srcRow", has_text="Deep learning")).to_have_count(1)
    expect(card.get_by_role("button", name="Upload PDF")).to_be_visible()  # it was just looked for, so nothing offers to get it again
    expect(card.get_by_role("button", name="Get free PDF")).to_have_count(0)
    page.unroute("**/api/papers/reference")
    page.keyboard.press("Escape")
    _press(page, 1, "[3]")
    expect(card).to_contain_text("The catalogues do not know this reference.")
    card.get_by_role("button", name="Show in the list of references").click()
    expect(page.locator(".srcMark.is-found i").first).to_be_visible()
    expect(page.locator(".srcPageNo")).to_have_value("3")


def test_status_tags_and_search_in_the_pdfs(page):
    _, project = _open(page, "src_status")
    assert put_file(page.request, project, "more.bib", WATER).ok
    _attach(page, project)
    page.locator('.sbRail [data-rail="sources"]').click()
    row, menu, sub = page.locator(".srcRow"), page.locator("#menu"), page.locator("#submenu")
    roofs, search = row.filter(has_text="Green Roofs"), page.get_by_role("searchbox", name="Search sources and PDFs")
    expect(row).to_have_count(2)

    def choose(name):
        roofs.click(button="right")
        menu.get_by_role("menuitem", name=name).click()

    choose("Reading status")
    sub.get_by_role("menuitemcheckbox", name="Reading").click()
    expect(roofs.locator('.srcState[data-state="reading"]')).to_have_count(1)
    choose("Tags")
    sub.get_by_role("menuitem", name="New tag").click()
    page.locator("#mInp").fill("roofs, green")
    page.locator("#mYes").click()
    expect(roofs).to_have_attribute("title", re.compile("roofs green"))
    wait_until(page, lambda: "keywords = {roofs green}" in file_text(page.request, project, "refs.bib"))
    page.locator("#srcFilterBtn").click()
    options = page.get_by_role("dialog", name="Filter sources")
    options.get_by_role("button", name="Reading").click()
    expect(row).to_have_count(1)
    options.get_by_role("button", name="roofs green").click()
    expect(row).to_have_count(1)
    page.locator("#srcMenu .reviewClear").click()
    page.keyboard.press("Escape")

    search.fill("58 percent")
    hit = page.locator(".srcHitRow")
    expect(hit).to_contain_text("held back 58 percent of the summer rain")
    expect(row).to_have_count(1)
    hit.click()
    expect(page.locator(".srcPageNo")).to_have_value("2")
    expect(page.locator(".srcMark.is-found i").first).to_be_visible()
    state = page.get_by_role("button", name="Reading status: Reading")
    state.click()
    menu.get_by_role("menuitemcheckbox", name="Read", exact=True).click()
    expect(page.get_by_role("button", name="Reading status: Read", exact=True)).to_be_visible()

    page.get_by_role("button", name="Tags: roofs green").click()  # also from the bar of the PDF
    menu.get_by_role("menuitemcheckbox", name="roofs green").click()
    wait_until(page, lambda: "keywords" not in file_text(page.request, project, "refs.bib") or "keywords = {}" in file_text(page.request, project, "refs.bib"))
    page.get_by_role("button", name="Tags", exact=True).click()
    menu.get_by_role("menuitem", name="New tag").click()
    page.locator("#mInp").fill("roofs green")
    page.locator("#mYes").click()
    wait_until(page, lambda: "keywords = {roofs green}" in file_text(page.request, project, "refs.bib"))

    page.locator("#suggestionToggle").evaluate("b => b.click()")  # a tag is part of the entry, so it waits in the proposal
    expect(page.locator("#suggestionToggle")).to_have_attribute("aria-pressed", "true")
    choose("Tags")
    sub.get_by_role("menuitem", name="New tag").click()
    page.locator("#mInp").fill("summer")
    page.locator("#mYes").click()
    wait_until(page, lambda: any("summer" in words for words in _marks(page, "bib-change")), "the tag in the proposal")
    assert "keywords = {roofs green}" in file_text(page.request, project, "refs.bib")


def test_find_searches_the_pdf_on_screen(page):
    _, project = _open(page, "src_pdf_find")
    _attach(page, project)
    _open_paper(page)
    page.wait_for_function("document.querySelector('.srcPage[data-ready]')")
    page.keyboard.press("Control+f")
    field, count, now, hits = page.locator("#fQ"), page.locator("#fN"), page.locator(".srcMark.now i"), page.locator(".srcMark.is-hit")
    expect(field).to_be_focused()
    expect(page.locator("#fToggle")).to_be_hidden()  # nothing to replace in a PDF
    field.fill("Moor, Bo")  # only in the .bib file behind it
    expect(count).to_have_text("0")
    field.fill("SUMMER RAIN")
    expect(count).to_have_text("1/2")
    expect(now).to_be_in_viewport()
    page.keyboard.press("Enter")
    expect(count).to_have_text("2/2")
    expect(page.locator(".srcPageNo")).to_have_value("2")
    expect(now).to_be_in_viewport()
    page.keyboard.press("Enter")  # and round again
    expect(count).to_have_text("1/2")
    page.keyboard.press("Shift+Enter")
    expect(count).to_have_text("2/2")
    field.fill("slows the water down: the soil")  # over a line end
    expect(count).to_have_text("1/1")
    expect(now).to_have_count(2)
    page.locator("#fOptions").click()
    page.get_by_role("menuitemcheckbox", name="Regular expression").click()
    field.fill("rain|roofs?")
    expect(count).to_have_text(re.compile(r"^\d+/\d\d$"))
    field.fill("rain(")
    expect(count).to_have_class("miss")
    page.locator("#fOptions").click()
    page.get_by_role("menuitemcheckbox", name="Regular expression").click()
    field.fill("planted roof")
    expect(hits.first).to_be_attached()
    page.locator("#tabs button.tab", has_text="Paper.typ").click()  # the bar stays and searches what is on screen
    expect(count).to_have_text("0")
    page.locator("#tabs button.tab", has_text=TAB).click()
    expect(count).not_to_have_text("0")
    field.focus()
    page.keyboard.press("Escape")
    expect(page.locator("#find")).to_be_hidden()
    expect(hits).to_have_count(0)
    expect(page.locator(".srcPages")).to_be_focused()


def test_a_paper_from_a_citation_joins_the_proposal(page):
    _, project = _open(page, "src_links_propose")
    assert put_file(page.request, project, "more.bib", WATER).ok
    _attach(page, project, "water2022", LINKED)
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator(".srcRow", has_text="City Water").click()
    page.locator("#suggestionToggle").evaluate("b => b.click()")
    expect(page.locator("#suggestionToggle")).to_have_attribute("aria-pressed", "true")
    _press(page, 1, "[1]")
    page.locator("#srcCard").get_by_role("button", name="Add a source").click()
    expect(page.locator(".citeFound")).to_contain_text("Rain gardens")
    page.get_by_role("button", name=re.compile(r"^Add to \w+\.bib$")).click()
    expect(page.locator(".bibTitle")).to_contain_text("Rain gardens")
    assert not any("Rain gardens" in file_text(page.request, project, name) for name in ("refs.bib", "more.bib"))


def test_a_linked_source_while_zotero_is_off(page, data_dir):
    _, project = _open(page, "src_zoff")
    with sqlite3.connect(Path(data_dir) / "app.db") as con:
        con.execute("INSERT INTO zotero_links(project_id,path,linked_by,library_type,library_id,auto_sync,last_error) VALUES (?,?,?,?,?,0,?)", (project, "refs.bib", "src_zoff", "user", "1", "Zotero is down"))

    def me(route):
        body = route.fetch().json()
        route.fulfill(json={**body, "integrations": {"git": True, "zotero": False}})

    page.route("**/api/me", me)  # not the switch itself: other tests use the same server
    page.reload()
    page.locator('.sbRail [data-rail="sources"]').click()
    expect(page.locator(".srcZ")).to_be_visible()
    expect(page.locator(".srcZ.bad")).to_have_count(0)
    page.locator(".srcRow b").click()
    expect(page.locator(".bibLocked")).to_contain_text("turned off on this server")
    page.locator(".srcBar").get_by_role("button", name="Actions").click()
    expect(page.get_by_role("menuitem", name="Sync now")).to_have_count(0)
    page.get_by_role("menuitem", name="Unlink Zotero").click()
    page.click("#mYes")
    expect(page.locator(".bibLocked")).to_have_count(0)
