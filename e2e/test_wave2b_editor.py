"""Keyboard shortcuts: recording, conflicts, clearing and resetting them, and that a changed one works."""

from helpers import create_doc, open_settings, register, type_source
from playwright.sync_api import expect

UNFORMATTED = "#let   x=1\n#let y   =   2\n\n=   Title\n\nText."


def test_12_shortcut_safety_and_behavior(page):
    register(page, "e2e_shortcuts_safe")
    create_doc(page, "Shortcut safety")
    type_source(page, UNFORMATTED)

    # A repeated key is still handled (and its browser default is suppressed).
    assert page.evaluate("() => !document.dispatchEvent(new KeyboardEvent('keydown', {key: 's', ctrlKey: true, repeat: true, bubbles: true, cancelable: true}))")

    # Non-Latin layouts fall back to the physical key: Cyrillic key + code KeyF formats.
    page.evaluate("() => document.dispatchEvent(new KeyboardEvent('keydown', {key: 'а', code: 'KeyF', altKey: true, shiftKey: true, bubbles: true, cancelable: true}))")
    for bit in ("#let x = 1", "#let y = 2", "= Title"):
        expect(page.locator("#cm .cm-content")).to_contain_text(bit)

    pop = open_settings(page)
    pop.locator('.setNavItem[data-category="shortcuts"]').click()
    fmt = pop.locator('[data-shortcut-row="format"]')
    search = pop.locator("[data-shortcut-search]")

    # Clicking another field cancels recording before it can swallow typed text.
    fmt.locator('[data-shortcut-change="format"]').click()
    expect(fmt.locator(".shortcutKbd.recording")).to_be_visible()
    search.click()
    page.keyboard.type("zoom")
    expect(search).to_have_value("zoom")
    expect(fmt.locator(".shortcutHint")).to_have_count(0)
    expect(fmt.locator(".shortcutKbd")).to_have_text("Alt+Shift+F")
    search.fill("")

    # Esc is recordable even though its fixed row stays read-only; reset restores the format default.
    fmt.locator('[data-shortcut-change="format"]').click()
    expect(fmt.locator(".shortcutHint")).to_contain_text("Press the shortcut you want.")
    page.keyboard.press("Escape")
    expect(fmt.locator(".shortcutNotice")).to_have_count(0)
    expect(fmt.locator(".shortcutKbd")).to_have_text("Esc")
    fmt.locator('[data-shortcut-reset="format"]').click()
    expect(fmt.locator(".shortcutKbd.recording")).to_have_count(0)
    expect(fmt.locator(".shortcutKbd")).to_have_text("Alt+Shift+F")

    # Clearing a binding offers undo in the toast. Hovering pauses its 8 s timer while we act.
    fmt.locator('[data-shortcut-clear="format"]').click()
    toast = page.locator("#toast")
    toast.locator(".toastAction").hover()
    expect(fmt.locator(".shortcutUnset")).to_have_text("Not set")
    expect(toast.locator(".toastAction")).to_have_text("Undo")
    toast.locator(".toastAction").click()
    assert page.evaluate("() => !('format' in JSON.parse(localStorage.getItem('typst_shortcuts') || '{}'))")
    expect(pop).to_be_visible()  # undo keeps Settings open
    fmt = pop.locator('[data-shortcut-row="format"]')
    expect(fmt.locator(".shortcutKbd")).to_have_text("Alt+Shift+F")

    # '=' and '+' are the same zoom key: rebinding zoomReset to Ctrl+= conflicts with zoomIn.
    zoom = pop.locator('[data-shortcut-row="zoomReset"]')
    zoom.locator('[data-shortcut-change="zoomReset"]').click()
    page.evaluate("() => document.dispatchEvent(new KeyboardEvent('keydown', {key: '=', ctrlKey: true, bubbles: true, cancelable: true}))")
    expect(zoom.locator(".shortcutNotice")).to_contain_text("Zoom preview in")
    page.keyboard.press("Escape")
    expect(zoom.locator(".shortcutNotice")).to_have_count(0)
    expect(zoom.locator(".shortcutKbd")).to_have_text("Ctrl+0")

    find = pop.locator('[data-shortcut-row="find"]')
    find.locator('[data-shortcut-change="find"]').click()
    page.keyboard.press("Control+Alt+F")
    expect(find.locator(".shortcutKbd")).to_have_text("Ctrl+Alt+F")

    # Reset all asks first; cancelling keeps the custom binding.
    reset_all = pop.locator("[data-shortcut-reset-all]")
    reset_all.click()
    expect(page.locator("#modal")).to_be_visible()
    expect(page.locator("#mHead")).to_contain_text("Reset all shortcuts to their defaults?")
    page.locator("#mNo").click()
    expect(find.locator(".shortcutKbd")).to_have_text("Ctrl+Alt+F")
    reset_all.click()
    page.locator("#mYes").click()
    expect(find.locator(".shortcutKbd")).to_have_text("Ctrl+F")

    # A rebound shortcut really fires outside Settings.
    find.locator('[data-shortcut-change="find"]').click()
    page.keyboard.press("Control+Alt+F")
    expect(find.locator(".shortcutKbd")).to_have_text("Ctrl+Alt+F")
    pop.get_by_role("button", name="Close", exact=True).click()
    expect(pop).not_to_be_visible()
    page.click("#cm .cm-content")
    page.keyboard.press("Control+Alt+F")
    expect(page.locator("#find")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#find")).not_to_be_visible()

    # Switching the language clears a stale localized shortcut filter.
    open_settings(page)
    pop.locator('.setNavItem[data-category="shortcuts"]').click()
    search = pop.locator("[data-shortcut-search]")
    search.fill("ctrl+s")
    expect(pop.locator('[data-shortcut-row="save"]')).to_be_visible()
    pop.locator('.setNavItem[data-category="appearance"]').click()
    page.click("#langSel")
    page.get_by_role("menuitem", name="Deutsch").click()
    pop.locator('.setNavItem[data-category="shortcuts"]').click()
    expect(search).to_have_value("")
    expect(pop.locator('[data-shortcut-row="save"]')).to_be_visible()
    expect(pop.locator('[data-shortcut-row="save"] .shortcutKbd')).to_have_text("Strg+S")
