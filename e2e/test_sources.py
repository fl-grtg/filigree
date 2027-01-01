"""Sources: the project's entries and the paper search in the sidebar, papers as tabs, and quotes."""
import re
from pathlib import Path

from helpers import (
    doc_project,
    file_text,
    put_file,
    register_api,
    wait_doc_sync,
    wait_until,
)
from playwright.sync_api import expect

TEXT = '= City water\n\nRain gardens help.\n\n#bibliography("refs.bib")\n'
BIB = "@article{hill2019,\n  title = {Green {Roofs} at Work},\n  author = {Hill, Ann and Moor, Bo},\n  date = {2019},\n}\n"
PDF = (Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "sources" / "paper.pdf").read_bytes()
LINKED = (Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "sources" / "linked.pdf").read_bytes()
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


def _open_paper(page):
    page.locator('.sbRail [data-rail="sources"]').click()
    page.locator(".srcPdf").click()
    expect(page.locator('.srcPage[data-page="1"][data-ready]')).to_be_visible()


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
