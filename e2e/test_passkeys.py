"""Passkeys in the browser, with Chromium's virtual authenticator: adding, signing in, signing in again, removing."""
import time

import pytest
from helpers import _wait_app, create_doc, open_settings, put_source, register, wait_until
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


def test_signed_out_while_working_the_passkey_keeps_the_text(page, device):
    register(page, "passkeytwo")
    create_doc(page, "Kept")
    put_source(page, "before")
    add(page, "Laptop")
    page.keyboard.press("Escape")
    session = next(s["id"] for s in page.request.get("/api/sessions").json()["sessions"] if s["current"])
    assert page.request.delete(f"/api/sessions/{session}").ok
    box = page.locator(".sessionBox")
    box.locator(".passkeyBtn").click()
    expect(box).to_have_count(0)
    page.click("#cm .cm-content")
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type(" and after")
    doc = next(d["id"] for d in page.request.get("/api/docs").json()["own"] if d["title"] == "Kept")
    wait_until(page, lambda: page.request.get(f"/api/docs/{doc}").json()["content"] == "before and after", "the text on the server")
