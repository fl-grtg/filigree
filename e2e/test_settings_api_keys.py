"""API key role is editable in place; the secret survives the switch."""
from helpers import open_settings, register
from playwright.sync_api import expect


def _open_api_settings(page, name="e2e_key_role"):
    register(page, name)
    pop = open_settings(page)
    pop.locator('.setNavItem[data-category="api"]').click()
    expect(pop.locator(".keyCreateRow")).to_be_visible()
    expect(pop.locator(".sessRow").first).to_be_attached()
    expect(pop.get_by_text("No keys yet", exact=True)).to_be_visible()
    return pop


def test_api_key_icon_picker(page):
    pop = _open_api_settings(page, "e2e_key_icon")
    page.set_viewport_size({"width": 390, "height": 844})
    pop.locator(".keyCreateRow input").fill("Claude helper")
    pop.locator(".keyCreateRow .keyCreateBtn").click()
    page.locator("#keySecret .keySecretClose").click()
    button = pop.locator(".keyAgentBtn")
    expect(button).to_have_attribute("title", "Agent icon for Claude helper: Claude")
    button.click()
    picker = page.locator("#keyIconPop")
    expect(picker.get_by_role("button", name="Claude", exact=True)).to_be_focused()
    page.keyboard.press("Escape")  # closes only the picker, not the settings
    expect(picker).to_have_count(0)
    expect(button).to_be_focused()
    button.click()
    with page.expect_response(lambda r: r.request.method == "PATCH" and "/api/keys/" in r.url) as resp:
        picker.get_by_role("button", name="Book", exact=True).click()
    assert resp.value.ok
    expect(picker).to_have_count(0)
    expect(button).to_have_attribute("title", "Agent icon for Claude helper: Book")
    assert page.request.get("/api/keys").json()["keys"][0]["icon"] == "book"
