"""Mendeley in the settings: hidden without an app on the server, and the way to its sign-in and back."""

from helpers import open_settings, register_api, settings_loaded
from playwright.sync_api import expect


def test_mendeley_shows_only_when_the_server_has_an_app(page):
    register_api(page, "mendeley_off")
    asked = []
    page.on("request", lambda r: "/api/mendeley" in r.url and asked.append(r.url))
    page.goto("/")
    pop = open_settings(page)
    pop.locator('.setNavItem[data-category="integrations"]').click()
    expect(pop.locator("#zoteroApiKey")).to_be_visible()
    expect(pop.get_by_text("Mendeley")).to_have_count(0)
    assert not asked


def test_connect_leads_to_mendeley_and_back_into_the_settings(page):
    register_api(page, "mendeley_on")
    status = {"enabled": True, "connected": False, "name": "", "connected_at": "", "account_error": ""}

    me = {**page.request.get("/api/me").json(), "mendeley": True}

    def allow(route):  # the consent page sends the browser back
        status.update(connected=True, name="Ada Example", connected_at="2026-01-02T03:04:05+00:00")
        route.fulfill(content_type="text/html", body="<script>location.replace(%r)</script>" % home)

    page.route("**/api/me", lambda route: route.fulfill(json=me))
    page.route("**/api/mendeley/status", lambda route: route.fulfill(json=status))
    page.route("**/api/mendeley/connect", lambda route: route.fulfill(json={"url": "https://api.mendeley.com/oauth/authorize?state=s"}))
    page.route("https://api.mendeley.com/**", allow)
    page.goto("/")
    home = page.evaluate("location.origin") + "/?mendeley=connected"
    page.evaluate("window.openSettingsCategory('integrations')")
    settings_loaded(page)
    page.locator("#mendeleyConnect").click()
    expect(page.get_by_text("Connected as Ada Example")).to_be_visible()
    expect(page.locator(".toastTitle")).to_have_text("Mendeley connected")
    page.wait_for_url(lambda url: "mendeley" not in url)

    page.goto("/?mendeley=denied")
    expect(page.locator(".toastTitle")).to_have_text("You did not allow the access to Mendeley.")
