"""Account administration in a real browser: /admin, the links it hands out and the way in from the editor."""
import sqlite3
from contextlib import closing

import pytest
from helpers import login, register, register_api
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
