"""Two-factor sign-in in the browser: turning it on, the second step of both sign-in forms, turning it off."""
import re
import time
from pathlib import Path

from helpers import _wait_app, create_doc, open_settings, put_source, register, wait_until
from playwright.sync_api import expect

from backend.services.two_factor import _code

PW = "pass1234pass"


def app_code(secret: str, ahead: int = 0) -> str:
    """What the app shows; ahead=1: the next code, which the server takes too (every code works once)."""
    return _code(secret, int(time.time()) // 30 + ahead)


def turn_on(page) -> tuple[str, list[str]]:
    pop = open_settings(page)
    pop.locator("#tfRow button").click()
    box = page.locator(".tfBox")
    box.locator("input[type=password]").fill(PW)
    box.locator("button[type=submit]").click()
    expect(box.locator(".tfQr svg")).to_be_visible()
    secret = box.locator(".tfCopy code").inner_text().replace(" ", "")
    box.locator("input[name=one-time-code]").fill(app_code(secret))
    box.locator("button[type=submit]").click()
    expect(box.locator(".tfCodes li")).to_have_count(10)
    codes = box.locator(".tfCodes li").all_inner_texts()
    with page.expect_download() as file:
        box.locator(".tfCopy button").last.click()
    assert Path(file.value.path()).read_text().split() == codes
    page.keyboard.press("Escape")  # must not lose the codes
    expect(box.locator(".tfCodes")).to_be_visible()
    box.locator("button[type=submit]").click()
    expect(box).to_have_count(0)
    expect(pop).to_be_visible()
    expect(pop.locator("#tfRow button")).to_have_text("Manage")
    return secret, codes


def test_turn_on_sign_in_and_turn_off(page):
    register(page, "twofactor")
    secret, codes = turn_on(page)
    page.request.post("/api/logout")
    page.goto("/")
    page.fill("#u", "twofactor")
    page.fill("#p", PW)
    page.click("#go")
    field = page.locator("#login input[name=one-time-code]")
    expect(field).to_be_focused()
    for tried, told in (("", "complete"), ("123", "complete"), ("aaaa-aaaa-aaaa-aaaa", "wrong")):
        field.fill(tried)
        field.press("Enter")
        expect(page.locator("#err")).to_contain_text(told)
    field.fill(app_code(secret, ahead=1))
    field.press("Enter")
    _wait_app(page)

    pop = open_settings(page)
    pop.locator("#tfRow button").click()
    box = page.locator(".tfBox")
    box.locator(".tfPick.bad").click()
    box.locator("input[type=password]").fill(PW)
    box.locator(".pwToggle").click()
    expect(box.locator(".pwField input")).to_have_attribute("type", "text")
    box.locator("input[name=one-time-code]").fill(codes[0])
    box.locator("button[type=submit]").click()
    expect(box).to_have_count(0)
    expect(pop.locator("#tfRow button")).to_have_text("Turn on")
    assert page.request.get("/api/me").json()["two_factor"] is False


def test_signed_out_while_working_asks_for_the_code_too(page):
    register(page, "twoended")
    create_doc(page, "Kept")
    put_source(page, "before")
    secret, codes = turn_on(page)
    page.keyboard.press("Escape")
    session = next(s["id"] for s in page.request.get("/api/sessions").json()["sessions"] if s["current"])
    assert page.request.delete(f"/api/sessions/{session}").ok
    box = page.locator(".sessionBox")
    box.locator("input[type=password]").fill(PW)
    box.locator("button[type=submit]").click()
    field = box.locator("input[name=one-time-code]")
    expect(field).to_be_focused()
    assert page.request.get("/api/me").status == 401
    field.fill(codes[1])
    field.press("Enter")
    expect(box).to_have_count(0)
    page.click("#cm .cm-content")
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type(" and after")
    doc = next(d["id"] for d in page.request.get("/api/docs").json()["own"] if d["title"] == "Kept")
    wait_until(page, lambda: page.request.get(f"/api/docs/{doc}").json()["content"] == "before and after", "the text on the server")
    assert re.fullmatch(r"[A-Z2-7]{32}", secret)
