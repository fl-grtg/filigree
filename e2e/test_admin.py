"""Account administration in a real browser: in the settings, the links it hands out and the way in from the editor."""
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


def _open_users(page):
    if not page.locator("#setPop").is_visible():
        open_settings(page)
    page.locator('.setNavItem[data-category="adminUsers"]').click()
    expect(page.locator("[data-user='ad_boss']")).to_be_visible()
    return page.locator("#setPop")


def _open(page, name):
    _open_users(page)
    page.fill("#adminUserSearch", name)
    page.locator(f"[data-user='{name}']").click()
    expect(page.locator("#adminUserDialog")).to_be_visible()
    expect(page.locator("#setPop")).to_be_visible()  # the dialog sits in the middle over the settings
    expect(page.locator("#adminUserDialog")).to_contain_text(name)


def test_the_avatar_menu_leads_to_the_administration(boss):
    boss.locator("#railAv").click()
    boss.get_by_role("menuitem", name="Administration").click()
    expect(boss.locator("#setPop")).to_be_visible()
    expect(boss.locator('.setNavItem[data-category="adminUsers"]')).to_have_class("setNavItem setGroupStart active")  # separated by a hairline only, no caption
    expect(boss.locator('.setNavItem[data-category="adminUsers"] .setAdminIcon')).to_be_visible()  # the shield at the right end marks it as administration
    expect(boss.locator('.setNavItem[data-category="adminLog"] .setAdminIcon')).to_be_visible()
    expect(boss.locator("[data-user='ad_boss']")).to_be_visible()


def test_a_password_link_works_once(boss, other):
    _open(boss, "ad_bea")
    boss.locator("#act-reset").click()
    link = boss.locator("#adminUserDialog .admLinkInput").input_value()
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
    _open_users(boss)
    boss.locator("#invite").click()
    boss.locator("#mCard .admDialogField input").first.fill("Team Cleo")
    boss.locator("#mCard .admDialogField input").nth(1).fill("2")
    boss.locator("#mYes").click()
    link = boss.locator("#mCard .admLinkInput").input_value()
    boss.locator("#mYes").click()  # copy and close
    other.goto(link)
    expect(other.locator("#go")).to_have_text("Sign up")
    expect(other.locator("#inv")).to_be_hidden()  # the link brought the code along
    other.fill("#u", "ad_cleo")
    other.fill("#p", "pass1234pass")
    other.click("#go")
    expect(other.locator("#app")).to_be_visible()
    boss.reload()  # the open settings keep their snapshot, like the keys and sessions lists
    _open_users(boss)
    expect(boss.locator(".admInviteRow").filter(has_text="Team Cleo")).to_contain_text("(1 of 2)")  # invitations live on the users page, in their own group
    assert boss.locator(".admInviteList").evaluate("e => parseFloat(getComputedStyle(e).maxHeight)") <= 262  # own scroll field, five rows visible at most
    expect(boss.locator(".admInviteRow .admInviteIcon")).to_have_count(0)  # plain rows like the users, no icon

    _open(boss, "ad_cleo")
    boss.locator("#act-block").click()
    boss.locator("#admConfirmBtn").click()
    expect(boss.locator("#act-unblock")).to_be_visible()  # under Account, and the access options stay present while blocked
    for action in ("#act-reset", "#act-out", "#act-make"):
        expect(boss.locator(action)).to_be_visible()
    other.goto("/")
    other.fill("#u", "ad_cleo")
    other.fill("#p", "pass1234pass")
    other.click("#go")
    expect(other.locator("#err")).to_contain_text("blocked")

    boss.locator("#act-del").click()
    delete = boss.locator("#admConfirmBtn")
    expect(delete).to_be_disabled()
    boss.locator("#adminUserDialog input[type=text]").fill("ad_cleo")
    delete.click()
    expect(boss.locator("#adminUserDialog")).to_have_count(0)
    boss.fill("#adminUserSearch", "")
    expect(boss.locator("[data-user='ad_cleo']")).to_have_count(0)


def test_create_an_account_and_pass_it_on(boss, other):
    _open_users(boss)
    boss.locator("#create").click()
    boss.locator("#mCard .admDialogField input").first.fill("AD_BEA")
    boss.locator("#mYes").click()
    expect(boss.locator(".toast")).to_contain_text("This name is taken.")
    boss.locator("#mCard .admDialogField input").first.fill("ad_mate")
    boss.locator("#mYes").click()
    given = boss.locator("#mCard textarea.admLinkInput").input_value()
    login(other, "ad_mate", given.rsplit(": ", 1)[1])


def test_other_people_are_turned_away(boss, other):
    register_api(other, "ad_dan")
    other.context.clear_cookies()  # the API round trip signed this context in: sign in through the form instead
    login(other, "ad_dan")
    pop = open_settings(other)
    expect(pop.locator('.setNavItem[data-category="adminUsers"]')).to_have_count(0)
    expect(pop.locator('.setNavItem[data-category="adminLog"]')).to_have_count(0)
    expect(pop.locator('.setNavItem[data-category="storage"]')).to_be_visible()  # the settings themselves stay
    assert other.request.get("/admin").status == 404  # there is no administration page of its own
    for query in ("Users", "Protocol", "ad_bea"):  # the settings search must not turn up administration for non-admins
        other.fill("#setSearch", query)
        expect(pop.locator('.setNavItem[data-category="adminUsers"]')).to_have_count(0)
        expect(pop.locator(".setEmpty")).to_be_visible()


def test_the_settings_search_finds_the_administration(boss):
    assert boss.request.post("/api/admin/invites", data={"note": "Log708"}).ok  # an entry the protocol must show, created before the page loads its snapshot
    open_settings(boss)
    boss.fill("#setSearch", "ad_bea")  # a user name, not just a heading
    expect(boss.locator('.setNavItem[data-category="adminUsers"]')).to_be_visible()
    boss.locator('.setNavItem[data-category="adminUsers"]').click()
    expect(boss.locator("[data-user='ad_bea']")).to_be_visible()
    expect(boss.locator(".admUserList mark.qhit")).to_contain_text("ad_bea")
    boss.fill("#setSearch", "Protocol")
    expect(boss.locator('.setNavItem[data-category="adminLog"]')).to_be_visible()
    boss.locator('.setNavItem[data-category="adminLog"]').click()
    expect(boss.locator(".admLogRow").filter(has_text="Log708")).to_be_visible()


def test_the_filters_and_the_search(boss):
    for u in boss.request.get("/api/admin").json()["users"]:  # earlier tests share this server: start unblocked
        if u["blocked"]:
            assert boss.request.post(f"/api/admin/users/{u['name']}/block", data={"on": False}).ok
    _open_users(boss)
    box = boss.locator(".admUserList").evaluate("e => ({ client: e.clientHeight, scroll: e.scrollHeight, max: parseFloat(getComputedStyle(e).maxHeight) })")
    assert box["client"] <= box["max"] + 2 and box["max"] <= 262  # the user list is its own scroll area with at most five rows visible
    expect(boss.locator(".admUserList")).to_have_class("scrollFade admUserList")  # faded scroll edges like the other lists
    expect(boss.locator(".admInviteList")).to_have_class("scrollFade admInviteList")
    chips = boss.locator(".admChips .admChip")
    widths = [boss.locator("#adminUserSearch").bounding_box()["width"]]
    chips.nth(1).click()  # administrators
    widths.append(boss.locator("#adminUserSearch").bounding_box()["width"])
    expect(boss.locator("[data-user='ad_boss']")).to_be_visible()
    expect(boss.locator("[data-user='ad_bea']")).to_have_count(0)
    chips.nth(2).click()  # blocked
    widths.append(boss.locator("#adminUserSearch").bounding_box()["width"])
    assert len({round(w) for w in widths}) == 1  # the search bar keeps its length for every filter
    expect(boss.locator(".admUserList .admEmpty")).to_contain_text("No account is blocked.")
    chips.nth(0).click()
    boss.fill("#adminUserSearch", "ad_bea")
    expect(boss.locator(".admUserRow")).to_have_count(1)
    assert boss.locator(".admUserList").evaluate("e => e.clientHeight") <= 54  # with a single user the list is one row high, no empty box
    boss.locator("[data-user='ad_bea']").hover()
    expect(boss.locator("[data-user='ad_bea'] .admUserGear")).to_have_css("opacity", "1")  # settings icon appears at the right on hover
    boss.locator(".admSearch .qClear").click()
    expect(boss.locator("#adminUserSearch")).to_have_value("")
    expect(boss.locator("[data-user='ad_boss']")).to_be_visible()
    expect(boss.locator("[data-user='ad_bea']")).to_be_visible()
    boss.locator('.setNavItem[data-category="adminLog"]').click()
    expect(boss.locator('.setView[data-category="adminLog"] h4')).to_have_text("Protocol")
    boss.locator('.setNavItem[data-category="adminUsers"]').click()
    for i in range(6):  # rapid filter clicks, with a settings repaint in between, must not close the settings
        chips.nth(i % 3).click()
    expect(boss.locator("#setPop")).to_be_visible()
    boss.evaluate("""() => { const chip = document.querySelector('.admChips .admChip'); chip.remove(); chip.click() }""")  # a click on a just-removed element is no outside click
    expect(boss.locator("#setPop")).to_be_visible()


def test_the_user_dialog_sits_in_the_middle_over_the_settings(boss):
    _open(boss, "ad_bea")
    expect(boss.locator(".admDialogCard h4", has_text="Actions")).to_be_visible()  # the access buttons have their own category too
    box = boss.locator(".admDialogCard").bounding_box()
    viewport = boss.evaluate("() => ({ w: innerWidth, h: innerHeight })")
    assert box and abs(box["x"] + box["width"] / 2 - viewport["w"] / 2) <= 2
    assert abs(box["y"] + box["height"] / 2 - viewport["h"] / 2) <= 2
    boss.locator("#act-block").click()  # every view keeps the same head and foot, but the card only grows with its content
    expect(boss.locator(".admDialogCard .admDialogAvatar")).to_be_visible()
    expect(boss.locator("#admConfirmBtn")).to_be_visible()
    assert boss.locator(".admDialogCard").bounding_box()["height"] <= box["height"] + 2
    boss.mouse.click(24, 24)  # beside the dialog: only the dialog closes, the settings stay
    expect(boss.locator("#adminUserDialog")).to_have_count(0)
    expect(boss.locator("#setPop")).to_be_visible()
    expect(boss.locator("[data-user='ad_bea']")).to_be_visible()


def test_a_session_that_ended_brings_the_sign_in_form(boss):
    boss.context.clear_cookies()
    boss.goto("/")
    expect(boss.locator("#login")).to_be_visible()
