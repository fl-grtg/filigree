"""Account administration in a real browser: /admin, the links it hands out and the way in from the editor."""
import re
import sqlite3
from contextlib import closing

import pytest
from helpers import login, open_settings, register, register_api
from playwright.sync_api import expect


@pytest.fixture()
def boss(page, data_dir):
    """A page signed in as an administrator, on a server that also has a user called ad_bea."""
    with closing(sqlite3.connect(data_dir / "app.db", timeout=10)) as con:
        known = {name for (name,) in con.execute("SELECT name FROM users")}
    if "ad_boss" in known:
        login(page, "ad_boss")
    else:
        register_api(page, "ad_bea")
        register(page, "ad_boss")
        with closing(sqlite3.connect(data_dir / "app.db", timeout=10)) as con, con:
            con.execute("UPDATE users SET is_admin=1 WHERE name='ad_boss'")
        page.reload()
    return page


@pytest.fixture()
def other(browser, base_url):
    context = browser.new_context(base_url=base_url, locale="en-US")
    yield context.new_page()
    context.close()


def _open(page, name):
    page.goto("/admin")
    page.fill("#search", name)
    page.locator(f"[data-user={name}]").click()
    expect(page.get_by_role("complementary", name=name)).to_be_visible()


def test_the_avatar_menu_leads_to_the_administration(boss):
    boss.locator("#railAv").click()
    boss.get_by_role("menuitem", name="Administration").click()
    expect(boss).to_have_url("/admin")
    expect(boss.locator("[data-user=ad_boss]")).to_be_visible()


def test_a_password_link_works_once(boss, other):
    _open(boss, "ad_bea")
    boss.locator("#act-reset").click()
    link = boss.locator("#ask input").input_value()
    other.goto(link)
    for field in other.locator("input[type=password]").all():
        field.fill("another-pass-1")
    other.get_by_role("button", name="Save password").click()
    expect(other.locator(".solo")).to_contain_text("ad_bea")
    assert "#" not in other.url
    login(other, "ad_bea", "another-pass-1")

    other.goto("/")
    other.goto(link)
    for field in other.locator("input[type=password]").all():
        field.fill("another-pass-2")
    other.get_by_role("button", name="Save password").click()
    expect(other.get_by_role("alert")).not_to_be_empty()


def test_invite_block_and_delete_somebody(boss, other):
    boss.goto("/admin")
    boss.locator("#invite").click()
    boss.locator("#ask input[type=text]").fill("Team Cleo")
    boss.locator("#ask input[type=number]").fill("2")
    boss.locator("#ask .primary").click()
    link = boss.locator("#ask input[readonly]").input_value()
    other.goto(link)
    expect(other.locator("#go")).to_have_text("Sign up")
    expect(other.locator("#inv")).to_be_hidden()  # the link brought the code along
    other.fill("#u", "ad_cleo")
    other.fill("#p", "pass1234pass")
    other.click("#go")
    expect(other.locator("#app")).to_be_visible()
    boss.goto("/admin")
    boss.locator("#nav-invites").click()
    expect(boss.get_by_role("listitem").filter(has_text="Team Cleo")).to_contain_text("(1 of 2)")

    _open(boss, "ad_cleo")
    boss.locator("#act-block").click()
    boss.locator("#ask .danger").click()
    expect(boss.locator("#act-unblock")).to_be_visible()
    boss.locator("#act-reset").click()  # a blocked account keeps its actions
    expect(boss.locator("#note")).to_have_text("Unblock the account first.")
    other.goto("/")
    other.fill("#u", "ad_cleo")
    other.fill("#p", "pass1234pass")
    other.click("#go")
    expect(other.locator("#err")).to_contain_text("blocked")

    boss.locator("#act-del").click()
    delete = boss.locator("#ask .danger")
    expect(delete).to_be_disabled()
    boss.locator("#ask input").fill("ad_cleo")
    delete.click()
    expect(boss.locator("[data-user=ad_cleo]")).to_have_count(0)


def test_create_an_account_and_pass_it_on(boss, other):
    boss.goto("/admin")
    boss.locator("#create").click()
    name = boss.locator("#ask input").first
    name.fill("AD_BEA")
    boss.locator("#ask .primary").click()
    expect(boss.get_by_role("alert")).to_have_text("This name is taken.")
    name.fill("ad_mate")
    boss.locator("#ask .primary").click()
    given = boss.locator("#ask textarea").input_value()
    login(other, "ad_mate", given.rsplit(": ", 1)[1])


def test_other_people_are_turned_away(other):
    register_api(other, "ad_dan")
    other.goto("/admin")
    expect(other.locator(".solo")).to_be_visible()
    expect(other.locator(".mgSide")).to_have_count(0)


def test_the_way_back_to_the_editor_does_not_flash_the_sign_in_form(boss):
    boss.goto("/admin")
    expect(boss.locator("[data-user=ad_boss]")).to_be_visible()
    seen = []
    boss.route("**/api/me", lambda route: (seen.append(boss.locator("#login").is_visible()), route.continue_()))
    boss.get_by_role("link", name="Back to the editor").click()
    expect(boss.locator("#app")).to_be_visible()
    assert seen and not any(seen)


def test_a_session_that_ended_brings_the_sign_in_form(boss):
    boss.context.clear_cookies()
    boss.goto("/")
    expect(boss.locator("#login")).to_be_visible()


def test_the_sign_in_form_comes_back_when_the_app_does_not_load(boss):
    boss.goto("/admin")
    boss.route("**/vendor-cm.js*", lambda route: route.abort())
    boss.goto("/", wait_until="commit")
    expect(boss.locator("#login")).to_be_visible(timeout=15_000)


def test_sorting_moves_no_column(boss):
    boss.goto("/admin")
    columns = "() => [...document.querySelectorAll('.mgTable th')].map(th => th.getBoundingClientRect().x)"
    expect(boss.locator("[data-user=ad_boss]")).to_be_visible()
    before = boss.evaluate(columns)
    for by in ("seen", "storage", "storage"):
        boss.locator(f"#sort-{by}").click()
        expect(boss.locator("th[aria-sort] button")).to_have_id(f"sort-{by}")
        assert boss.evaluate(columns) == before


def test_the_search_can_be_cleared(boss):
    boss.goto("/admin")
    clear = boss.get_by_role("button", name="Clear search")
    expect(clear).to_be_hidden()
    boss.locator("#search").focus()
    expect(clear).to_be_visible()
    boss.fill("#search", "ad_bea")
    expect(boss.locator("tbody tr")).to_have_count(1)
    clear.click()
    expect(boss.locator("[data-user=ad_boss]")).to_be_visible()
    expect(boss.locator("#search")).to_be_focused()
    clear.click()  # nothing left to clear: leave the field
    expect(clear).to_be_hidden()


def test_the_lists_end_where_the_search_does(boss):
    boss.goto("/admin")
    boss.locator("#filter-admins").click()
    right = "e => Math.round(e.getBoundingClientRect().right)"
    edge = boss.locator("#search").evaluate(right)
    assert boss.locator("#invite").evaluate(right) == edge
    assert boss.locator(".mgTable").evaluate(right) == boss.locator("#sort-storage").evaluate(right) == edge
    cells = "row => [...row.cells].map(cell => Math.round(cell.getBoundingClientRect().right))"
    assert boss.locator("thead tr").evaluate(cells) == boss.locator("tbody tr").first.evaluate(cells)


def test_the_buttons_of_the_invitations_are_equally_wide_in_every_language(boss):
    for days in (1, 7):
        assert boss.request.post("/api/admin/invites", data={"note": "Dora", "days": days}).ok
    for lang in ("en", "de", "es", "fr", "it", "nl", "pl"):
        boss.goto(f"/admin?lang={lang}")
        boss.locator("#nav-invites").click()
        boxes = boss.locator("#invite, .mgRows .btn").evaluate_all(
            "list => list.map(b => [Math.round(b.getBoundingClientRect().width), Math.round(b.getBoundingClientRect().right), b.scrollWidth <= b.clientWidth])")
        assert len(boxes) >= 3 and len({tuple(b) for b in boxes}) == 1 and boxes[0][2], (lang, boxes)


def test_integrations_are_switched_for_everybody(boss, other):
    boss.goto("/admin")
    boss.locator("#nav-integrations").click()
    assert round(boss.get_by_role("switch", name="Git").bounding_box()["width"]) == 36
    boss.route("**/api/admin/integrations/zotero/app", lambda route: route.fulfill(status=400, json={"detail": "no"}))
    boss.get_by_role("button", name="Set up").click()
    expect(boss.get_by_label("Callback URL")).to_have_value(re.compile(r"/api/zotero/oauth/callback$"))
    save = boss.locator("#ask .primary")
    expect(save).to_be_disabled()
    boss.get_by_label("Client Key").fill("key")
    boss.get_by_label("Client Secret").fill("typo")
    save.click()
    expect(boss.get_by_role("alert")).to_contain_text("does not accept")
    boss.get_by_role("button", name="Cancel").click()
    try:
        for name, left in (("Git", "Zotero"), ("Zotero", "")):
            boss.get_by_role("switch", name=name).click()
            expect(boss.locator("#note")).to_have_text(f"{name} is off.")
            if left:
                register_api(other, "ad_eva")
            other.goto("/")
            pop = open_settings(other)
            entry = pop.locator('.setNavItem[data-category="integrations"]')
            if left:
                entry.click()
                heading = pop.locator('[data-category="integrations"] h4')
                expect(heading).to_have_count(1)
                expect(heading).to_contain_text(left)
            else:
                expect(entry).to_have_count(0)
    finally:
        for name in ("git", "zotero"):
            assert boss.request.post(f"/api/admin/integrations/{name}", data={"on": True}).ok


def test_nothing_moves_between_the_accounts(boss):
    user = {"admin": False, "blocked": "", "created": "", "seen": "", "projects": 0, "shared": 0, "storage": 0, "limit": 1000, "own_limit": None, "two_factor": False, "password": True, "sso": False, "sessions": 0, "keys": 0, "avatar": False}
    special = {0: {"admin": True}, 1: {"admin": True}, 2: {"blocked": "2026-01-01T00:00:00+00:00"}, 3: {"password": False, "sso": True}, 4: {"two_factor": True}}
    users = [{**user, "name": f"u{i:02}", **special.get(i, {})} for i in range(14)]
    boss.route("**/api/admin", lambda route: route.fulfill(json={"me": "u00", "users": users, "invites": [], "log": [], "limit": 1000, "password_login": True, "can_invite": True}))
    place = "e => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round) }"
    boss.goto("/admin")
    before = boss.locator(".mgTable").evaluate(place)
    seen = set()
    for name in ("u00", "u01", "u02", "u03", "u04"):
        boss.locator(f"[data-user={name}]").focus()
        boss.keyboard.press("Enter")
        expect(boss.get_by_role("complementary", name=name)).to_be_visible()
        assert boss.locator(".mgTable").evaluate(place) == before
        seen.add(str([boss.locator(".mgInfo dl").evaluate(place), boss.locator(".mgInfo .act").evaluate_all(f"list => list.map({place})")]))
    assert len(seen) == 1, seen
    boss.keyboard.press("Escape")
    boss.locator("[data-user=u13]").click()
    assert boss.locator(".mgScroll").evaluate("e => e.scrollTop") > 0  # more than ten rows scroll, and stay where they were
    boss.locator("#filter-blocked").click()
    expect(boss.locator("tbody tr")).to_have_count(1)
    boss.locator("#nav-log").click()
    expect(boss.get_by_role("heading", name="Log")).to_be_visible()


def test_the_address_names_the_list_and_the_account(boss):
    boss.goto("/admin/log")
    expect(boss.locator("#nav-log")).to_have_attribute("aria-current", "page")
    boss.locator("#nav-all").click()
    expect(boss).to_have_url("/admin")
    boss.locator("[data-user=ad_bea]").click()
    expect(boss).to_have_url("/admin/all/ad_bea")
    boss.reload()
    expect(boss.get_by_role("complementary", name="ad_bea")).to_be_visible()
    boss.go_back()
    expect(boss.get_by_role("complementary", name="ad_bea")).to_be_hidden()
    expect(boss).to_have_url("/admin")


def test_a_storage_limit_below_the_use_is_announced(boss, other):
    register(other, "ad_lim")
    _open(boss, "ad_lim")
    info = boss.get_by_role("complementary", name="ad_lim")

    def choose(kind):
        boss.locator("#act-limit").click()
        boss.locator("#ask .choice").click()
        box = boss.locator("#ask").bounding_box()
        boss.get_by_role("menuitem", name=kind).click()
        assert boss.locator("#ask").bounding_box() == box  # nothing moves

    choose("Unlimited")
    expect(boss.locator("#ask input")).to_be_hidden()
    boss.locator("#ask .primary").click()
    expect(info).to_contain_text("of ∞")
    open_settings(other)
    other.locator('.setNavItem[data-category="storage"]').click()
    expect(other.locator(".storageUsage")).to_contain_text("of ∞")

    def much_in_use(route):
        body = route.fetch().json()
        route.fulfill(json={**body, "users": [{**u, "storage": 3 * 1024**3} for u in body["users"]]})

    boss.route("**/api/admin", much_in_use)
    choose("Own limit")
    boss.locator("#ask input").fill("5")
    expect(boss.locator("#ask [role=status]")).to_be_hidden()
    boss.locator("#ask input").fill("2.5")
    expect(boss.locator("#ask [role=status]")).to_be_visible()
    expect(boss.locator("#ask [role=status]")).to_contain_text("nothing new is saved")
    boss.locator("#ask .primary").click()
    expect(info).to_contain_text("3 GB of 2.5 GB")
    boss.locator("#nav-log").click()
    expect(boss.get_by_role("listitem").filter(has_text="ad_boss set the storage limit of ad_lim to 2.5 GB")).to_be_visible()
