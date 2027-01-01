"""Touch workflows on phones, including rotation and a shortened visual viewport."""

import pytest
from helpers import doc_project, put_file, register_api, wait_doc_sync
from playwright.sync_api import expect


@pytest.fixture
def phone(browser, base_url):
    with browser.new_context(base_url=base_url, locale="en-US", is_mobile=True, has_touch=True,
                             viewport={"width": 390, "height": 844}) as context:
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        yield page
        assert not errors


def _open(page, user):
    register_api(page, user)
    doc = page.request.post("/api/docs/create", data={"title": "Field notes", "content": "= Walk\n\nLake"})
    pid = doc_project(page.request, doc.json()["id"])
    assert put_file(page.request, pid, "parts/list.typ", "Packing list").ok
    page.goto("/")
    page.locator(".wDocTile", has_text="Field notes").tap()
    wait_doc_sync(page)
    expect(page.locator("#vEdit")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#rightCol")).to_be_hidden()
    expect(page.locator("#cm .cm-content")).to_contain_text("Lake")


def _viewport(page, height=None):
    page.evaluate("""height => {
      if (height) Object.defineProperty(visualViewport, 'height', {value: height, configurable: true})
      else delete visualViewport.height
      visualViewport.dispatchEvent(new Event('resize'))
    }""", height)


def test_narrow_toolbar_keeps_overflow_actions_reachable(phone):
    phone.set_viewport_size({"width": 320, "height": 568})
    _open(phone, "phone_tools")
    phone.locator(".cm-line", has_text="Lake").tap()
    phone.keyboard.press("End")
    _viewport(phone, 310)
    expect(phone.locator("#moreTools")).to_be_in_viewport()
    assert phone.locator("#tools").evaluate("e => e.scrollWidth === e.clientWidth")
    expect(phone.locator('#tools [data-fmt="code"]')).to_be_hidden()
    phone.tap("#moreTools")
    _viewport(phone)
    phone.evaluate("window.dispatchEvent(new Event('resize'))")
    phone.get_by_role("menuitem", name="Code", exact=True).tap()
    expect(phone.locator(".cm-content")).to_contain_text("Lake``")
    expect(phone.locator(".cm-content")).to_be_focused()
    _viewport(phone, 310)
    phone.tap("#moreTools")
    phone.get_by_role("menuitem", name="Undo", exact=True).tap()
    expect(phone.locator(".cm-content")).not_to_contain_text("Lake``")


def test_small_screen_drawer_and_nested_actions(phone):
    phone.set_viewport_size({"width": 320, "height": 568})
    _open(phone, "phone_drawer")
    phone.tap("#vRead")
    phone.tap("#navToggle")
    expect(phone.locator("#drawerClose")).to_be_in_viewport()
    expect(phone.locator("#wsFiles .folder b", has_text="parts")).to_have_attribute("aria-expanded", "true")
    phone.locator("#wsFiles .doc .t", has_text="list.typ").tap()
    expect(phone.locator("#side")).to_be_hidden()
    expect(phone.locator("#navToggle")).to_have_attribute("aria-expanded", "false")
    expect(phone.locator(".cm-content")).to_contain_text("Packing list")
    phone.locator("#tabs .tab", has_text="Field").tap()
    expect(phone.locator(".cm-content")).to_contain_text("Lake")
    phone.tap("#menuMore")
    phone.locator("#menu [aria-haspopup=menu]", has_text="View").tap()
    phone.locator("#menu [aria-haspopup=menu]", has_text="Appearance").tap()
    for _ in range(2):
        phone.locator("#menu [aria-label=Back]").tap()
    phone.locator("#menu [role=menuitem]", has_text="Find").tap()
    phone.fill("#fQ", "Lake")
    expect(phone.locator("#fX")).to_be_in_viewport()
    phone.tap("#fX")
    phone.tap("#navToggle")
    phone.tap(".sbRail [data-rail=docs]")
    expect(phone.locator("#nav")).to_be_visible()
    expect(phone.locator("#reviewRail")).to_be_enabled()
    phone.tap("#reviewRail")
    expect(phone.locator("#reviewSide")).to_be_visible()
    phone.tap(".sbRail [data-rail=ws]")
    expect(phone.locator("#wsFiles")).to_be_visible()
    phone.tap(".sbRail [data-rail=home]")
    expect(phone.locator("#side")).to_be_hidden()
    expect(phone.locator("#welcome")).to_be_visible()
    phone.tap("#navToggle")
    for selector in (".sbRail [data-rail=ws]", "#reviewRail"):
        button = phone.locator(selector)
        expect(button).to_be_in_viewport()
        expect(button).to_be_disabled()
        expect(button).to_have_attribute("aria-pressed", "false")
    expect(phone.locator("#nav")).to_be_visible()
    assert phone.evaluate("document.documentElement.scrollWidth === innerWidth")


def test_mobile_settings_help_and_keyboard(phone):
    phone.set_viewport_size({"width": 320, "height": 568})
    register_api(phone, "phone_help")
    key = {"id": "test", "name": "Notes", "agent_name": "Notes", "role": "reader", "mode": "propose"}
    phone.route("**/api/keys", lambda route: route.fulfill(json={"keys": [key]}))
    phone.goto("/?lang=de")
    phone.tap("#navToggle")
    phone.tap("#userMain")
    settings = phone.locator("#setPop")
    api = settings.locator('.setNavItem[data-category="api"]')
    api.tap()
    expect(settings.locator(".keyHookBtn")).to_be_visible()
    help_button = settings.locator('[aria-controls="keyHelpCard"]')
    help_button.tap()
    expect(settings.locator("#keyHelpCard a")).to_be_visible()
    expect(help_button).to_have_attribute("aria-expanded", "true")
    content = settings.locator(".setContent")
    assert content.evaluate("el => el.scrollWidth <= el.clientWidth")
    help_button.tap()
    expect(settings.locator("#keyHelpCard")).to_be_hidden()
    name = settings.get_by_label("Öffentlicher Agentenname")
    name.fill("Test")
    name.press("Enter")
    settings.locator('[data-setting-field="keyRole"]').tap()
    phone.locator("#menu button", has_text="nur prüfen").tap()
    expect(name).to_have_value("Test")
    settings.locator(".keyHookBtn").tap()
    url = settings.locator('#keyHookPop input')
    url.fill("https://example.org/")
    _viewport(phone, 280)
    expect(url).to_be_focused()
    assert url.bounding_box()["y"] + url.bounding_box()["height"] <= 280
    content.evaluate("el => el.scrollTo(0, 0)")
    expect(url).to_have_value("https://example.org/")
    phone.keyboard.press("Escape")
    expect(url).to_have_count(0)
    _viewport(phone)
    settings.locator(".setBack").tap()
    expect(api).to_be_in_viewport()
    expect(api).to_be_focused()
