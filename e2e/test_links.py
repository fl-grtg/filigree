"""The address bar names what is open: copied links, Back and Forward, sign-in on the way."""
import re
from pathlib import Path

from playwright.sync_api import Page, expect

from e2e.helpers import file_text, login, open_settings, put_file, register, wait_until


def _project(page: Page, title: str = "Thesis"):
    r = page.request.post("/api/projects", data={"title": title})
    assert r.ok, r.text()
    pid = r.json()["id"]
    docs = [page.request.post(f"/api/projects/{pid}/docs", data={"title": t, "content": t}).json()["id"] for t in ("main", "notes")]
    assert page.request.put(f"/api/projects/{pid}/files/img/a b%.csv", data=b"x,y\n1,2\n",
                            headers={"Content-Type": "application/octet-stream"}).ok
    return pid, docs


def _at(page: Page, path: str) -> None:
    expect(page).to_have_url(re.compile(r"^https?://[^/]+" + re.escape(path) + "$"))


def _settle(page: Page) -> None:  # two frames: what the last answer or step started has run
    page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")


def test_links_open_their_place_and_history_walks_them(page: Page):
    register(page, "linkwalk")
    pid, (main, notes) = _project(page)
    page.goto(f"/d/{main}")
    _at(page, f"/d/{main}/Thesis/main")
    file = f"/p/{pid}/Thesis/img/a%20b%25.csv"
    page.goto(file)
    expect(page.locator("#title")).to_contain_text("a b%")
    _at(page, file)
    page.locator(f'[data-doc-id="{notes}"]').locator("visible=true").first.click()
    _at(page, f"/d/{notes}/Thesis/notes")
    page.go_back()
    _at(page, file)
    expect(page.locator("#title")).to_contain_text("a b%")
    page.go_forward()
    _at(page, f"/d/{notes}/Thesis/notes")
    expect(page.locator("#title")).to_have_text("notes")

    # settings lie over the document: closing them leaves no entry behind
    open_settings(page)
    _at(page, "/settings/account")
    page.locator('.setNavItem[data-category="api"]').click()
    _at(page, "/settings/api")
    page.go_back()
    expect(page.locator("#setPop")).to_be_hidden()
    _at(page, f"/d/{notes}/Thesis/notes")
    page.go_forward()
    expect(page.locator('.setView.active[data-category="api"]')).to_be_visible()
    page.keyboard.press("Escape")
    _at(page, f"/d/{notes}/Thesis/notes")
    page.go_back()
    _at(page, file)

    page.reload()
    expect(page.locator("#title")).to_contain_text("a b%")


def test_a_link_survives_sign_in_and_renaming(page: Page):
    register(page, "linkowner")
    pid, (main, _) = _project(page)
    assert page.request.post(f"/api/docs/{main}/rename", data={"title": "final"}).ok
    page.request.post("/api/logout")
    page.goto(f"/d/{main}/Thesis/main")
    page.fill("#u", "linkowner")
    page.fill("#p", "pass1234pass")
    page.click("#go")
    expect(page.locator("#title")).to_have_text("final")
    _at(page, f"/d/{main}/Thesis/final")

    page.goto("/settings/shortcuts")
    expect(page.locator('.setView.active[data-category="shortcuts"]')).to_be_visible()
    page.goto(f"/p/{pid}/Thesis/gone.csv")  # the project is still there
    expect(page.locator("#toast")).to_contain_text("deleted")
    expect(page).to_have_url(re.compile("/d/"))


def test_a_link_to_someone_elses_project_shows_nothing(page: Page):
    register(page, "linkalice")
    pid, (main, _) = _project(page, "Secret")
    page.request.post("/api/logout")
    register(page, "linkbob")
    for place in (f"/d/{main}/x", f"/p/{pid}/x"):
        page.goto(place)
        expect(page.locator("#toast")).to_contain_text("not shared with you")
        _at(page, "/")


def test_steps_faster_than_the_documents_end_at_the_last_one(page: Page):
    register(page, "linkfast")
    _, (main, notes) = _project(page)
    page.goto(f"/d/{main}")
    page.locator(f'[data-doc-id="{notes}"]').locator("visible=true").first.click()
    _at(page, f"/d/{notes}/Thesis/notes")
    held = []
    page.route(f"**/api/docs/{main}", lambda route: held.append(route))
    page.evaluate("history.back()")
    wait_until(page, lambda: held, "the document asked for by Back")
    page.evaluate("history.forward()")
    _at(page, f"/d/{notes}/Thesis/notes")
    page.evaluate("history.back()")
    wait_until(page, lambda: len(held) == 2, "the second Back")
    page.evaluate("goHome()")  # leaves while the document still loads: the address must not freeze
    for route in held:
        route.continue_()
    _at(page, "/")
    expect(page.locator("#title")).to_have_class("is-empty")


def test_forward_overtakes_a_file_that_still_loads(page: Page):
    register(page, "linkfile")
    pid, (main, _) = _project(page)
    assert put_file(page.request, pid, "other.csv", b"x\n1\n").ok
    file = f"/p/{pid}/Thesis/img/a%20b%25.csv"
    page.goto(file)
    page.locator(f'[data-doc-id="{main}"]').locator("visible=true").first.click()
    _at(page, f"/d/{main}/Thesis/main")
    held, hold = [], [True]
    page.route("**/files", lambda route: held.append(route) if hold else route.continue_())
    page.evaluate("history.back()")
    wait_until(page, lambda: held, "the file asked for by Back")
    page.evaluate("history.forward()")
    page.wait_for_url(f"**/d/{main}/**")
    hold.clear()
    for route in held:
        route.continue_()
    expect(page.locator("#title")).to_have_text("main")
    page.go_back()
    _at(page, file)
    expect(page.locator("#title")).to_contain_text("a b%")

    # the same with the file on screen
    page.locator("aside .doc", has_text="other").locator("visible=true").first.click()
    other = f"/p/{pid}/Thesis/other.csv"
    _at(page, other)
    hold.append(True)
    held.clear()
    page.evaluate("history.back()")
    wait_until(page, lambda: held, "the first file asked for by Back")
    page.evaluate("history.forward()")
    page.wait_for_url(f"**{other}")
    hold.clear()
    for route in held:
        route.continue_()
    expect(page.locator("#title")).to_have_text("other.csv")
    page.go_back()
    _at(page, file)


def test_back_leaves_a_suggestion_draft_for_a_file_of_another_project(page: Page):
    register(page, "linkowner3")
    shared = page.request.post("/api/docs/create", data={"title": "Shared", "content": "Text"}).json()["id"]
    page.request.post("/api/logout")
    register(page, "linkguest")
    pid, _ = _project(page)
    page.request.post("/api/logout")
    login(page, "linkowner3")
    assert page.request.post(f"/api/docs/{shared}/share", data={"username": "linkguest", "role": "reviewer"}).ok
    page.request.post("/api/logout")
    login(page, "linkguest")
    file = f"/p/{pid}/Thesis/img/a%20b%25.csv"
    page.goto(file)
    expect(page.locator("#title")).to_contain_text("a b%")
    start = page.evaluate("history.length")
    page.evaluate("goHome()")
    page.locator("#welcome .wDocTile", has_text="Shared").first.click()
    expect(page).to_have_url(re.compile(f"/d/{shared}/"))
    expect(page.locator("#suggestionToggle")).to_be_enabled()
    page.locator("#suggestionToggle").click()
    page.wait_for_function("!!window.suggestionDraft")
    page.evaluate("start => history.go(start - history.length)", start)
    _at(page, file)
    expect(page.locator("#title")).to_contain_text("a b%")


def test_a_link_reopens_the_source_on_screen(page: Page):
    register(page, "linkbib")
    pid, (main, _) = _project(page)
    assert put_file(page.request, pid, "refs.bib", b"@book{hill2019,\n  title = {Hills},\n  author = {Hill, Ada},\n  year = {2019}\n}\n"
                    b"@book{rain2020,\n  title = {Rain},\n  author = {Lee, Bo},\n  year = {2020}\n}\n").ok
    page.goto(f"/d/{main}?panel=sources")
    page.locator('.srcRow[data-key="rain2020"]').click()
    file = f"/p/{pid}/Thesis/refs.bib?panel=sources&source=rain2020"
    _at(page, file)
    page.reload()
    expect(page.locator("#title")).to_contain_text("Rain")
    _at(page, file)

    # one that only a proposal has, and not as its first change
    old = file_text(page.request, pid, "refs.bib")
    new = old + "".join(f"@book{{{key},\n  title = {{{key}}},\n  author = {{Poe, Cy}},\n  year = {{2021}}\n}}\n" for key in ("snow", "wind"))
    sent = page.request.post(f"/api/projects/{pid}/proposals", data={"title": "Two", "files": [
        {"kind": "file", "path": "refs.bib", "action": "modify", "base": old, "content": new, "changes": [{"old_string": old, "new_string": new}]}]})
    assert sent.ok, sent.text()
    page.goto(f"/p/{pid}/Thesis/refs.bib?proposal={sent.json()['id']}&source=wind")
    expect(page.locator("#title")).to_contain_text("wind")
    expect(page).to_have_url(re.compile("source=wind"))


def test_a_source_pdf_left_while_it_loads_is_not_gone(page: Page):
    register(page, "linkpdf")
    pid, (main, _) = _project(page)
    pdf = (Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "sources" / "paper.pdf").read_bytes()
    sent = page.request.put(f"/api/projects/{pid}/source-pdfs?key=hill2019", data=pdf)
    assert sent.ok, sent.text()
    file = f"/p/{pid}/Thesis/@source/{sent.json()['id']}"
    page.goto(file)
    _at(page, file)
    page.locator(f'[data-doc-id="{main}"]').locator("visible=true").first.click()
    _at(page, f"/d/{main}/Thesis/main")
    held, hold = [], [True]
    page.route("**/files", lambda route: held.append(route) if hold else route.continue_())
    page.evaluate("history.back()")
    wait_until(page, lambda: held, "the files asked for by Back")
    page.evaluate("goHome()")
    hold.clear()
    with page.expect_response("**/files"):
        for route in held:
            route.continue_()
    _at(page, "/")
    _settle(page)
    expect(page.locator("#toast")).to_be_hidden()
    _at(page, "/")


def test_forward_to_an_empty_project_overtakes_a_document(page: Page):
    register(page, "linkempty")
    _, (main, _) = _project(page)
    empty = page.request.post("/api/projects", data={"title": "Empty"}).json()["id"]
    page.goto(f"/d/{main}")
    _at(page, f"/d/{main}/Thesis/main")
    page.evaluate("goHome()")
    page.locator("#welcome .wDocTile", has_text="Empty").first.click()
    _at(page, f"/p/{empty}/Empty")
    held = []
    page.route(f"**/api/docs/{main}", lambda route: held.append(route))
    page.evaluate("history.go(-2)")  # past the start page
    wait_until(page, lambda: held, "the document asked for by Back")
    page.evaluate("history.go(2)")
    page.wait_for_url("**/Empty")
    _settle(page)
    with page.expect_response(f"**/api/docs/{main}"):
        held[0].continue_()
    _settle(page)
    _at(page, f"/p/{empty}/Empty")
    expect(page.locator("#title")).to_have_class("is-empty")


def test_a_refused_step_back_keeps_document_and_address(page: Page):
    register(page, "linkrefuse")
    _, (main, notes) = _project(page)
    page.goto(f"/d/{main}")
    page.locator(f'[data-doc-id="{notes}"]').locator("visible=true").first.click()
    _at(page, f"/d/{notes}/Thesis/notes")
    page.route(f"**/api/docs/{main}", lambda route: route.abort())
    page.evaluate("history.back()")
    expect(page.locator("#toast")).to_be_visible()
    _at(page, f"/d/{notes}/Thesis/notes")
    page.unroute(f"**/api/docs/{main}")
    page.go_back()
    _at(page, f"/d/{main}/Thesis/main")
    expect(page.locator("#title")).to_have_text("main")


def test_a_link_also_opens_what_is_next_to_the_document(page: Page):
    register(page, "linkviews")
    pid, (main, _) = _project(page)
    thread = page.request.post(f"/api/docs/{main}/comments", data={"anchor": 1, "text": "Look here"}).json()["id"]
    here = f"/d/{main}/Thesis/main"
    page.goto(f"/d/{main}?panel=sources&show=history")
    expect(page.locator("#srcSide")).to_be_visible()
    expect(page.locator("#histPop")).to_be_visible()
    _at(page, f"{here}?panel=sources&show=history")
    page.keyboard.press("Escape")
    _at(page, f"{here}?panel=sources")
    page.locator("#shareBtn").click()
    _at(page, f"{here}?panel=sources&show=share")

    page.goto(f"/d/{main}?comment={thread}")
    expect(page.locator("#pop")).to_contain_text("Look here")
    _at(page, f"{here}?comment={thread}")
    page.keyboard.press("Escape")
    _at(page, here)

    for show, box in (("comments", "#commentsPop"), ("check", "#checkPop")):
        page.goto(f"/d/{main}?show={show}")
        expect(page.locator(box)).to_be_visible()

    # a file that only the proposal has
    sent = page.request.post(f"/api/projects/{pid}/proposals", data={"title": "More", "files": [
        {"kind": "file", "path": "extra.typ", "action": "add", "content": "Only proposed"}]})
    assert sent.ok, sent.text()
    file = f"/p/{pid}/Thesis/extra.typ?proposal={sent.json()['id']}"
    page.goto(file)
    expect(page.locator("#cm")).to_contain_text("Only proposed")
    _at(page, file)

    # a module is a place of its own
    assert page.request.post("/api/templates", data={"name": "letter.typ", "content": "Dear"}).ok
    page.goto("/m/letter.typ")
    expect(page.locator("#title")).to_have_text("letter.typ")
    _at(page, "/m/letter.typ")
