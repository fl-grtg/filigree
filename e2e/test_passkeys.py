"""Passkeys in the browser, with Chromium's virtual authenticator, next to the sign-in with password and code."""
import time

import pytest
from helpers import _wait_app, open_settings, register
from playwright.sync_api import expect

from backend.services.two_factor import _code

PW = "pass1234pass"


@pytest.fixture(scope="session")
def base_url(base_url):
    return base_url.replace("127.0.0.1", "localhost")  # browsers have no passkeys for a bare IP address


@pytest.fixture()
def device(page):
    """The page's authenticator: answers every prompt, with the owner checked. Returns a switch for that check."""
    cdp = page.context.new_cdp_session(page)
    cdp.send("WebAuthn.enable")
    made = cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True, "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
    return lambda on: cdp.send("WebAuthn.setUserVerified", {"authenticatorId": made["authenticatorId"], "isUserVerified": on})


def add(page, name: str, code: str = "") -> None:
    pop = open_settings(page)
    pop.locator("#pkRow button").click()
    box = page.locator(".tfBox")
    box.locator("input[type=text]").first.fill(name)
    box.locator("input[type=password]").fill(PW)
    if code:
        box.locator("input[name=one-time-code]").fill(code)
    box.locator("button[type=submit]").click()
    expect(box).to_have_count(0)
    expect(pop.locator("#pkRow .signInText span")).to_have_text(name)


def test_add_sign_in_without_password_or_code_and_remove(page, device):
    register(page, "passkeyone")
    secret = page.request.post("/api/me/two-factor/setup", data={"password": PW}).json()["secret"]
    codes = page.request.post("/api/me/two-factor/enable", data={"code": _code(secret, int(time.time()) // 30)}).json()["backup_codes"]
    add(page, "Laptop", codes[0])
    pop = page.locator("#setPop")
    pop.locator("#pkRow button").click()
    box = page.locator(".tfBox")
    box.locator(".passkeyList button").first.click()
    field = box.locator("input")
    expect(field).to_have_value("Laptop")
    field.fill("Work laptop")
    field.press("Enter")
    expect(box.locator(".passkeyList b")).to_have_text(["Work laptop"])
    page.keyboard.press("Escape")
    expect(box).to_have_count(0)
    expect(pop.locator("#pkRow .signInText span")).to_have_text("Work laptop")

    page.request.post("/api/logout")
    page.goto("/")
    device(False)
    page.click("#passkeyGo")
    expect(page.locator("#err")).to_have_text("Cancelled or timed out.")
    expect(page.locator("#go")).to_have_text("Sign in")
    device(True)
    page.click("#passkeyGo")
    _wait_app(page)
    assert page.request.get("/api/me").json()["user"] == "passkeyone"

    pop = open_settings(page)
    pop.locator("#pkRow button").click()
    box = page.locator(".tfBox")
    expect(box.locator(".passkeyList li")).to_contain_text("last used")
    box.locator(".passkeyList button").last.click()
    box.locator("input[type=password]").fill(PW)
    box.locator("input[name=one-time-code]").fill(codes[1])
    box.locator("button[type=submit]").click()
    expect(box).to_have_count(0)
    expect(pop.locator("#pkRow button")).to_have_text("Add")
    page.request.post("/api/logout")
    page.goto("/")
    page.click("#passkeyGo")  # the device still has it, the server does not
    expect(page.locator("#err")).to_contain_text("not accepted")

    page.fill("#u", "passkeyone")
    page.fill("#p", PW)
    page.click("#go")
    field = page.locator("#login input[name=one-time-code]")
    expect(field).to_be_focused()
    for tried, told in (("123", "complete"), ("aaaa-aaaa-aaaa-aaaa", "wrong")):
        field.fill(tried)
        field.press("Enter")
        expect(page.locator("#err")).to_contain_text(told)
    field.fill(codes[2])
    field.press("Enter")
    _wait_app(page)
    assert page.request.get("/api/me").json()["user"] == "passkeyone"
