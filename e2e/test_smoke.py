"""Core browser paths (Wave 0C safety net for the frontend split)."""
from helpers import create_doc, login, register, type_source
from playwright.sync_api import expect


def test_1_register_and_login(page):
    register(page, "e2e_alice", via_ui=True)
    page.context.clear_cookies()  # drop the session, then sign in again
    login(page, "e2e_alice")


def test_4_two_browsers_see_same_edit(browser, base_url, ctx, page):
    register(page, "e2e_dave")
    create_doc(page, "Collab doc")
    type_source(page, "shared text from A")
    ctx2 = browser.new_context(base_url=base_url, locale="en-US")
    ctx2.set_default_timeout(30_000)
    try:
        p2 = ctx2.new_page()
        login(p2, "e2e_dave")
        p2.locator("#nav .fhd.project b", has_text="Collab doc").first.click()
        expect(p2.locator("#cm .cm-content")).to_contain_text("shared text from A")
        type_source(p2, "edited in B")
        expect(page.locator("#cm .cm-content")).to_contain_text("edited in B")
    finally:
        ctx2.close()


def test_6_export_typ_downloads(page):
    register(page, "e2e_frank")
    create_doc(page, "Export doc")
    type_source(page, "= Export me")
    page.click("#exportBtn")
    with page.expect_download() as dl:
        page.locator("#menu").get_by_text("Export as .typ").click()
    assert dl.value.suggested_filename.endswith(".typ")


def test_7_mobile_viewport_login_and_open_doc(browser, base_url):
    mctx = browser.new_context(base_url=base_url, locale="en-US", viewport={"width": 390, "height": 844})
    mctx.set_default_timeout(30_000)
    try:
        mp = mctx.new_page()
        register(mp, "e2e_grace")
        mp.click("#navToggle")  # <=720px the sidebar is a closed drawer; open it first
        mp.click('.sbRail [data-rail="modules"]')  # the rail is the drawer's tab bar: one panel at a time
        expect(mp.locator("#modSide")).to_be_visible()
        expect(mp.locator("#nav")).to_be_hidden()
        expect(mp.locator("#userBox")).to_be_in_viewport()
        mp.click('.sbRail [data-rail="docs"]')
        expect(mp.locator("#modSide")).to_be_hidden()
        create_doc(mp, "Mobile doc")
        expect(mp.locator("#title")).to_have_text("Mobile doc")
        expect(mp.locator("#cm .cm-content")).to_be_visible()
        mp.click("#navToggle")  # creating a document closes the mobile drawer
        mp.click("#who")
        settings = mp.locator("#setPop")
        expect(settings).to_be_visible()
        bounds = settings.bounding_box()
        assert bounds is not None and bounds["y"] + bounds["height"] <= 844
        expect(settings.locator(".setContent")).to_have_css("overflow-y", "auto")  # modal scrolls in the content area now
        rail_item = settings.locator(".setNavItem").first
        expect(rail_item).to_be_visible()
        mp.wait_for_function("document.querySelector('#setPop .setNavItem')?.getBoundingClientRect().width > 40")  # nav rail must not be collapsed by app-shell aside rules
    finally:
        mctx.close()


def test_8_wrong_password_shows_error(page):
    register(page, "e2e_heidi")
    page.context.clear_cookies()  # drop the session, then sign in with a bad password
    page.goto("/")
    page.fill("#u", "e2e_heidi")
    page.fill("#p", "wrongpassword1")  # >=8 chars: passes minlength so the form submits
    page.click("#go")
    expect(page.locator("#err")).to_contain_text("Invalid login")
    expect(page.locator("#app")).not_to_be_visible()


def test_9_password_visibility_toggle(page):
    page.goto("/")
    page.fill("#p", "pass1234pass")
    toggle = page.locator("#showPw")
    expect(page.locator("#p")).to_have_attribute("type", "password")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    toggle.click()
    expect(page.locator("#p")).to_have_attribute("type", "text")
    expect(toggle).to_have_attribute("aria-pressed", "true")
    toggle.click()
    expect(page.locator("#p")).to_have_attribute("type", "password")
    expect(toggle).to_have_attribute("aria-pressed", "false")
