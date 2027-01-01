"""Sidebar search: filter menu, scoped tree matches, content hits and find handoff."""
from playwright.sync_api import expect

from e2e.helpers import register


def _open_filters(page):
    page.click("#qFilter")
    menu = page.locator("#searchFilters")
    expect(menu).to_be_visible()
    return menu


def _has_filter_dot(page):
    return page.locator("#qFilter").evaluate("n => n.classList.contains('has-filters')")


def test_filter_menu_tools_and_content_checkbox(page):
    register(page, "search_tools")
    page.fill("#q", "anything")
    menu = _open_filters(page)
    expect(menu.locator('[data-sf="content"] .sfSw')).to_have_count(0)  # same check mark as every area
    expect(menu.locator('[data-sf="content"] .ck')).to_have_text("✓")  # content search is on by default
    menu.locator('[data-sf="content"]').click()
    expect(menu.locator('[data-sf="content"] .ck')).to_have_text("")
    expect(menu.locator('[data-act="clear"]')).to_have_attribute("title", "Clear selection")
    expect(menu.locator('[data-act="reset"]')).to_have_attribute("title", "Reset filters")
    assert _has_filter_dot(page)
    # The filled funnel uses the text color while the menu is open (not muted gray).
    expect(page.locator("#qFilter")).to_have_css("color", page.eval_on_selector("body", "e => getComputedStyle(e).color"))

    menu.locator('[data-act="reset"]').click()
    expect(menu.locator('[data-sf="content"]')).to_have_attribute("aria-checked", "true")
    expect(menu.locator('[data-sf="content"] .ck')).to_have_text("✓")
    expect(menu.locator('[data-sf="projects"]')).to_have_attribute("aria-checked", "true")
    assert not _has_filter_dot(page)

    menu.locator('[data-act="clear"]').click()
    expect(menu).to_be_visible()  # stays open so the cleared selection is visible
    for key in ("projects", "shared", "content"):
        expect(menu.locator(f'[data-sf="{key}"]')).to_have_attribute("aria-checked", "false")
        expect(menu.locator(f'[data-sf="{key}"] .ck')).to_have_text("")
    expect(page.locator("#q")).to_have_value("anything")  # clear drops the areas, not the query
    expect(page.locator("#searchNone")).to_be_visible()
    expect(page.locator("#searchNone")).to_have_text("No options selected")
    assert _has_filter_dot(page)

    # Re-checking an area brings the results back.
    menu.locator('[data-sf="projects"]').click()
    expect(page.locator("#searchNone")).to_be_hidden()

    # The filled funnel follows the empty one on hover: text color, not muted gray.
    page.keyboard.press("Escape")
    page.hover("#qFilter")
    expect(page.locator("#qFilter")).to_have_css("color", page.eval_on_selector("body", "e => getComputedStyle(e).color"))
