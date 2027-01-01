"""Completion lists must follow edits while the popup stays open."""
import re

from helpers import create_doc, register, type_source
from playwright.sync_api import expect


def test_compiler_warnings_are_shown_and_fixed(page):
    register(page, "warnings")
    create_doc(page, "Warnings")
    type_source(page, '#set text(font: "Libertinus Seriff")\nHello')
    badge = page.locator("#eBadge")
    expect(badge).to_have_text("1 warning")
    expect(page.locator("#tabs .te")).to_have_count(0)  # the PDF is fine: the tab counts errors only
    type_source(page, '#set text(font: "Libertinus Seriff")\n#nothing')
    expect(badge).to_have_text("1 error")
    badge.click()
    expect(page.locator("#pop .er")).to_have_text([re.compile("nothing"), re.compile("unknown font family")])
    page.click("#pop .eh .ib")
    type_source(page, '#set text(font: "Libertinus Seriff")\nHello')
    expect(badge).to_have_text("1 warning")
    page.locator("#cm .cm-warnLine").hover()
    page.locator(".typ-hover.err .errFixes button").click()
    expect(page.locator("#cm .cm-line").first).to_have_text('#set text(font: "Libertinus Serif")')
    expect(badge).to_be_hidden()
