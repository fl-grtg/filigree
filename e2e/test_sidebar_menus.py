"""Sidebar row actions open as anchored dropdowns and rename inline."""

from helpers import (
    create_doc,
    hover_click,
    open_project,
    put_file,
    register,
)
from playwright.sync_api import expect


def test_project_switcher_icons_scroll_and_search(page):
    api = page.request
    assert api.post("/api/register", data={"username": "switch_owner", "password": "pass1234pass"}).ok
    assert api.post("/api/register", data={"username": "switch_peer", "password": "pass1234pass"}).ok
    shared = api.post("/api/projects", data={"title": "Atlas"}).json()["id"]
    assert api.post(f"/api/projects/{shared}/members", data={"username": "switch_owner", "role": "editor"}).ok
    assert api.post("/api/login", data={"username": "switch_owner", "password": "pass1234pass"}).ok
    for i in range(10):
        assert api.post("/api/projects", data={"title": f"Folder {i}"}).ok
    pid = api.post("/api/projects", data={"title": "Team"}).json()["id"]
    assert api.post(f"/api/projects/{pid}/members", data={"username": "switch_peer", "role": "editor"}).ok
    page.goto("/")
    folder = page.locator("#nav .fhd.project", has_text="Folder 9")
    hover_click(folder, folder.locator(".pinBtn"))
    expect(folder.locator(".pinBtn")).to_have_attribute("aria-pressed", "true")  # saved on the server first
    open_project(page, "Folder 0")
    page.locator("#wsHead .wsName").click()
    pop = page.locator("#projPop")
    search = pop.get_by_role("combobox")
    expect(search).to_be_focused()
    expect(pop.locator(".ppRow.cur > :first-child svg")).to_be_visible()
    expect(pop.locator(".ppRow.cur svg circle")).to_have_count(0)
    expect(pop.locator(".ppRow", has_text="Team").locator(":scope > :first-child svg circle")).to_have_count(0)
    expect(pop.locator(".ppRow", has_text="Atlas").locator(":scope > :first-child svg circle")).to_have_count(2)
    expect(pop.locator("hr")).to_have_count(0)
    expect(pop.get_by_role("option").first).to_have_text("Folder 9")
    expect(pop.get_by_role("option").first.get_by_role("img", name="Pinned")).to_be_visible()
    expect(pop.get_by_role("option").nth(1)).to_have_text("Atlas")
    expect(pop.locator(".moreBelow")).to_be_visible()
    search.press("ArrowUp")
    expect(pop.locator(".ppRow.act")).to_have_text("Tutorial")
    expect(pop.locator(".ppRow.act")).to_be_in_viewport(ratio=1)
    expect(pop.locator(".moreAbove")).to_be_visible()
    expect(pop.locator(".moreBelow")).to_have_count(0)
    search.fill("Folder")
    expect(pop.get_by_role("option").first).to_have_text("Folder 9")
    expect(pop.locator(".moreAbove")).to_have_count(0)
    expect(pop.locator(".moreBelow")).to_be_visible()
    search.fill("a")
    expect(pop.get_by_role("option")).to_have_text(["Atlas", "Team", "Tutorial"])
    search.fill("Team")
    expect(pop.get_by_role("option")).to_have_text("Team")
    expect(pop.locator(".moreAbove, .moreBelow")).to_have_count(0)
    search.press("Enter")
    expect(pop).to_be_hidden()
    expect(page.locator("#wsHead .wsName")).to_have_text("Team")


def test_folder_copy_to_another_project_is_rolled_back_when_an_entry_conflicts(page):
    register(page, "e2e_folder_rollback")
    create_doc(page, "Source doc")
    pid = next(d["project_id"] for d in page.request.get("/api/docs").json()["own"] if d["title"] == "Source doc")
    target = page.request.post("/api/projects", data={"title": "Rollback target"}).json()["id"]
    assert put_file(page.request, pid, "util.typ", "source").ok
    assert put_file(page.request, target, "util.typ", "other").ok
    assert page.request.post(f"/api/projects/{pid}/docs", data={"title": "A ok", "folder": "src", "content": "fine"}).ok
    assert page.request.post(f"/api/projects/{pid}/docs", data={"title": "B needs util", "folder": "src", "content": '#include "/util.typ"'}).ok
    page.reload()

    row = page.locator(":is(#own, #wsFiles) .fhd.folder").filter(has=page.locator("b", has_text="src")).first
    row.hover()
    row.locator("button[data-side-menu]").click()
    page.locator("#menu button").filter(has_text="Copy to").first.hover()
    page.locator("#submenu button").filter(has_text="To another project").click()
    page.locator("#pickPop button.pkRow").filter(has_text="Rollback target").first.click()
    expect(page.locator("#pickPop .pkHead b")).to_contain_text("Target folder")
    page.locator("#pickPop button.pkRow").first.click()  # project root
    expect(page.locator("#toast")).to_contain_text("was not transferred")
    payload = page.request.get(f"/api/projects/{target}").json()
    assert [d["title"] for d in payload["documents"]] == []  # the finished first copy was undone
    assert "src" not in payload["folders"]
    assert [f["path"] for f in payload["files"]] == ["util.typ"]
