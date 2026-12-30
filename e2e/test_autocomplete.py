"""Completion lists must follow edits while the popup stays open."""
import re

import pytest
from helpers import create_doc, doc_project, put_file, register, still, type_source, wait_doc_sync
from playwright.sync_api import expect


def _wait_listed(page, path):
    """An uploaded file reaches the open page through a server event; completions and compiles know it from then on."""
    expect(page.locator(f'#wsFiles [data-package-key="file::{path}"]')).to_be_attached()


def test_completion_list_updates_while_typing(page):
    register(page, "autocomplete_typing")
    create_doc(page, "Completions")
    doc_id = page.locator('.doc.cur').get_attribute('data-package-key').split(':')[1]
    for name in ('plot.typ', 'photo.typ'):
        response = put_file(page.request, doc_project(page.request, doc_id), name, 'Included text')
        assert response.ok, response.text()
    for name in ('plot.typ', 'photo.typ'):
        _wait_listed(page, name)
    type_source(page, '= Files ready')
    expect(page.locator('#preview .pvPage[data-done]').first).to_be_visible(timeout=60_000)
    labels = page.locator('.cm-tooltip-autocomplete .cm-completionLabel')
    for initial, suffix, wanted, stale in (
        ("#", "sho", "#show", "#set"),
        ("#set pad(", "x", "x", "y"),
        ('#set page(paper: "', "a4", '"a4"', '"a3"'),
        ('#include "', "plot", "plot.typ", "photo.typ"),
    ):
        type_source(page, initial)
        page.keyboard.press('Control+Space')
        old = labels.filter(has_text=re.compile(r'^' + re.escape(stale) + r'$'))
        target = labels.filter(has_text=re.compile(r'^' + re.escape(wanted) + r'$'))
        expect(old).to_be_visible()
        page.keyboard.type(suffix)
        expect(target).to_be_visible()
        expect(old).to_have_count(0)
        for _ in suffix:
            page.keyboard.press('Backspace')
        expect(old).to_be_visible()
        page.keyboard.press('Escape')
        expect(labels).to_have_count(0)


def test_include_and_import_offer_quoted_paths_before_the_opening_quote(page):
    register(page, "complete_paths")
    create_doc(page, "Files")
    doc_id = page.locator('.doc.cur').get_attribute('data-package-key').split(':')[1]
    response = put_file(page.request, doc_project(page.request, doc_id), "chapters/intro.typ", "Introduction")
    assert response.ok, response.text()
    _wait_listed(page, "chapters/intro.typ")
    type_source(page, "= Ready")
    expect(page.locator("#preview .pvPage[data-done]").first).to_be_visible(timeout=60_000)
    selected = page.locator(".cm-tooltip-autocomplete li[aria-selected] .cm-completionLabel")
    for keyword in ("include", "import"):
        type_source(page, "#" + keyword[:-1])
        expect(selected).to_have_text("#" + keyword)
        page.keyboard.press("Tab")
        expect(selected).to_have_text("chapters/intro.typ")
        page.keyboard.press("Tab")
        expect(page.locator("#cm .cm-content")).to_have_text(f'#{keyword} "chapters/intro.typ"')
        type_source(page, "#" + keyword)
        page.keyboard.press("Space")
        expect(selected).to_have_text("chapters/intro.typ")
        page.keyboard.press("Escape")


@pytest.mark.parametrize("accept_name", [True, False])
def test_ref_supplement_opens_values_without_manual_trigger(page, accept_name):
    register(page, f"ref_value_{accept_name}")
    create_doc(page, "Reference")
    type_source(page, "#ref()" if accept_name else "#ref(supplement)")
    page.keyboard.press("ArrowLeft")
    labels = page.locator(".cm-tooltip-autocomplete .cm-completionLabel")
    if accept_name:
        page.keyboard.insert_text("supp")
        expect(labels.first).to_have_text("supplement")
        page.keyboard.press("Tab")
        expect(page.locator("#cm .cm-content")).to_have_text("#ref(supplement: )")
    else:
        page.keyboard.type(":")
        expect(page.locator("#cm .cm-content")).to_have_text("#ref(supplement:)")
    expect(labels).to_have_text(["auto", "content", "function", "none"])
    expect(page.locator(".typ-hover.err")).to_have_count(0)
    if not accept_name:
        page.keyboard.press("Space")  # Tab during refresh must accept the new result
    page.keyboard.press("Tab")
    expect(page.locator("#cm .cm-content")).to_have_text("#ref(supplement: auto)")


def test_function_completion_continues_into_empty_arguments(page):
    register(page, "argument_gaps")
    create_doc(page, "Function calls")
    labels = page.locator(".cm-tooltip-autocomplete .cm-completionLabel")
    # Ctrl+Space keeps the automatic list visible but unselectable during refresh.
    choices = page.locator(".cm-tooltip-autocomplete:not(.cm-tooltip-autocomplete-disabled) .cm-completionLabel")
    for name, expected in [("ref", "<intro>"), ("align", "center"), ("image", "width")]:
        type_source(page, f"= Intro <intro>\n#{name}")
        page.keyboard.press("Control+Space")
        choices.filter(has_text=re.compile(f"^{name}$")).first.click()
        expect(page.locator("#cm .cm-content")).to_contain_text(f"#{name}()")
        target = labels.filter(has_text=re.compile(f"^{expected}$")).first
        expect(target).to_be_visible()
        page.keyboard.press("Escape")
        expect(labels).to_have_count(0)
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowLeft")
        page.wait_for_timeout(300)  # navigating back must not reopen the completion list
        expect(labels).to_have_count(0)
        page.keyboard.press("Control+Space")
        expect(target).to_be_visible()
        page.keyboard.press("Escape")


def test_positional_separator_waits_for_intent(page):
    register(page, "argument_intent")
    create_doc(page, "Arguments")
    for source, param in (("#table(columns: 2,\n  [A], [B])", "align"), ("#text(12pt)", "fill")):
        _separator_waits(page, source, param)


def _separator_waits(page, source, param):
    type_source(page, source)
    page.keyboard.press("ArrowLeft")
    page.keyboard.type(",")
    editor = page.locator("#cm .cm-content")
    expect(editor).to_have_text(source[:-1] + ",)")
    labels = page.locator(".cm-tooltip-autocomplete .cm-completionLabel")
    for key in (None, "Space", "ArrowLeft"):
        if key:
            page.keyboard.press(key)
        page.wait_for_timeout(300)  # wait past CodeMirror's automatic completion delay
        expect(labels).to_have_count(0)
    page.keyboard.press("Control+Space")
    target = labels.filter(has_text=re.compile(f"^{param}$"))
    expect(target).to_be_visible()
    page.keyboard.press("Escape")
    page.keyboard.type(param[:3])
    expect(target).to_be_visible()
    page.keyboard.press("Escape")
    expect(labels).to_have_count(0)


def test_named_arguments_continue_after_comma(page):
    register(page, "named_arguments")
    create_doc(page, "Options")
    labels = page.locator(".cm-tooltip-autocomplete .cm-completionLabel")
    for source, param in (('#set text(lang: "de", size: 12pt)', "fill"), ("#box(width: 20pt)", "height")):
        type_source(page, source)
        page.keyboard.press("ArrowLeft")
        page.keyboard.type(",")
        expect(labels.filter(has_text=re.compile(f"^{param}$"))).to_be_visible()
        page.keyboard.press("Escape")
        expect(labels).to_have_count(0)


def test_typing_goes_on_behind_a_new_error_mark_and_a_bracket_takes_no_function(page):
    register(page, "typing_order")
    create_doc(page, "Typing")
    type_source(page, "#let f(a) = a\n")
    line = page.locator("#cm .cm-line").last
    mark = line.locator(".cm-lintRange .cm-errMark")
    page.keyboard.type("#")
    expect(mark).to_have_attribute("data-err", re.compile("expected expression"))
    for word in ("t", "te", "tex"):  # each letter gets a new error mark, and Chrome lost the caret with it
        page.keyboard.type(word[-1])
        expect(mark).to_have_attribute("data-err", re.compile(f"unknown variable: {word} "))
    expect(line).to_have_text("#tex")

    type_source(page, "#let f(a) = a\n#grid(columns: ")
    page.keyboard.press("Control+Space")
    expect(page.locator(".cm-tooltip-autocomplete li[aria-selected] .cm-completionLabel")).to_have_text("f")
    page.keyboard.type("(1fr")
    expect(line).to_contain_text("#grid(columns: (1fr")


def test_a_document_that_never_compiled_reports_no_error_per_letter(page):
    register(page, "no_error_toasts")
    page.request.post("/api/docs/create", data={"title": "Broken", "content": "See @missing.\n\n"})
    page.goto("/")
    page.locator(".wDocTile", has_text="Broken").click()
    wait_doc_sync(page)
    preview = page.locator("#preview .empty")
    expect(preview).to_contain_text("<missing>", timeout=60_000)
    page.locator("#cm .cm-content").click()
    page.keyboard.press("Control+End")
    page.keyboard.type("#f")
    expect(preview).to_contain_text("unknown variable: f")
    page.keyboard.type("i")
    expect(preview).to_contain_text("unknown variable: fi")
    expect(page.locator("#eBadge")).to_have_text("1 error")
    expect(page.locator("#toast > *")).to_have_count(0)


def test_error_tip_after_pause_on_unknown_call(page):
    register(page, "unknown_call")
    create_doc(page, "Errors")
    type_source(page, "#unbekannt()")
    page.mouse.move(5, 5)
    expect(page.locator("#cm .cm-errLine")).to_be_visible(timeout=30_000)
    tip = page.locator(".typ-hover.err")
    expect(tip).to_contain_text("unbekannt")
    def stays_visible_while_hovering(target):
        original = tip.element_handle()
        target.hover()
        page.wait_for_timeout(800)  # neither lint hover nor crossing the gap may hide or replace the tip
        assert original.is_visible()

    word = page.locator(".cm-errLine").get_by_text("unbekannt", exact=True)
    stays_visible_while_hovering(word)
    expect(page.locator(".cm-tooltip-lint:empty")).to_have_count(0)
    stays_visible_while_hovering(tip)
    page.mouse.move(5, 5)
    page.keyboard.press("Enter")
    expect(tip).to_have_count(0)
    word.hover()
    expect(tip).to_be_visible()
    stays_visible_while_hovering(tip)
    page.mouse.move(5, 5)
    expect(tip).to_have_count(0)


def test_selection_takes_priority_over_error_lines(page):
    register(page, "select_errors")
    create_doc(page, "Selection")
    type_source(page, "First line\n#ref()\n#badName")
    lines = page.locator("#cm .cm-errLine")
    expect(lines.first).to_be_visible(timeout=30_000)
    page.keyboard.press("Control+a")
    expect(page.locator("#cm .cm-quietError")).to_have_count(lines.count())
    expect(lines.first).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    expect(page.locator(".typ-hover.err")).to_have_count(0)
    page.keyboard.press("ArrowLeft")
    expect(page.locator("#cm .cm-quietError")).to_have_count(0)
    expect(lines.first).to_be_visible()


def test_large_completion_list_supports_page_navigation(page):
    register(page, "autocomplete_pages")
    create_doc(page, "Browse completions")
    type_source(page, "#")  # already opens the list; Ctrl+Space would restart completion
    options = page.locator(".cm-tooltip-autocomplete:not(.cm-tooltip-autocomplete-disabled) ul")
    expect(options.locator("li").nth(15)).to_be_attached()
    selected = options.locator("[aria-selected] .cm-completionLabel")
    expect(selected).to_be_in_viewport()
    first = selected.inner_text()
    page.keyboard.press("PageDown")
    expect(selected).not_to_have_text(first)
    expect(selected).to_be_in_viewport()
    page.keyboard.press("PageUp")
    expect(selected).to_have_text(first)
    expect(page.locator("#cm .cm-content")).to_have_text("#")


def test_completion_takes_priority_over_compiler_feedback(page):
    register(page, "autocomplete_error")
    create_doc(page, "Completion priority")
    type_source(page, "#includ")
    page.keyboard.press("Control+Space")
    choice = page.locator(".cm-tooltip-autocomplete li[aria-selected]")
    expect(choice).to_contain_text("#include")
    expect(page.locator("#cm .cm-errLine")).to_be_visible(timeout=30_000)
    tip = page.locator(".typ-hover.err")
    expect(page.locator("#cm .cm-errLine")).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    page.keyboard.press("Escape")
    page.locator("#cm .cm-errLine").first.hover()
    expect(tip).to_contain_text("includ")
    page.keyboard.press("Control+Space")
    expect(choice).to_be_visible()
    expect(tip).to_have_count(0)
    page.keyboard.press("Tab")
    expect(page.locator("#cm .cm-content")).to_have_text("#include")


# The preview's worker answers late, as on a slow computer: the citation keys must not wait for it.
_LATE_WORKER = """
const Native = Worker
window.Worker = function (...args) {
  const worker = new Native(...args)
  let open = new Promise(done => { window.__openWorker = done })
  Object.defineProperty(worker, 'onmessage', { set(f) { worker.addEventListener('message', async e => { await open; f.call(worker, e) }) } })
  return worker
}
"""


def test_bibliography_keys_complete_refs_and_cites(page):
    page.add_init_script(_LATE_WORKER)
    register(page, 'autocomplete_bib')
    create_doc(page, 'Citations')
    doc_id = page.locator('.doc.cur').get_attribute('data-package-key').split(':')[1]
    response = put_file(page.request, doc_project(page.request, doc_id), 'bibliography.bib', '@book{smith2020, title={Test}, year={2020}}')
    assert response.ok, response.text()
    _wait_listed(page, 'bibliography.bib')
    type_source(page, '#bibliography("bibliography.bib")\n\n')
    still(page)  # the preview has read the files, it cannot compile yet

    item = page.locator('.cm-tooltip-autocomplete:not(.cm-tooltip-autocomplete-disabled) li').filter(
        has=page.locator('.cm-completionLabel', has_text=re.compile(r'^smith2020$')))
    for source, inserted in [('@', '@smith2020'), ('#cite(<', '#cite(<smith2020>')]:
        type_source(page, '#bibliography("bibliography.bib")\n\n' + source)
        page.keyboard.press('Control+Space')
        expect(item).to_have_count(1)
        item.click()
        expect(page.locator('#cm .cm-content')).to_contain_text(inserted)
    page.evaluate('window.__openWorker()')
    page.keyboard.type(')')
    expect(page.locator('#preview .pvPage[data-done]').first).to_be_visible(timeout=60_000)


def test_package_import_offers_names_then_versions(page):
    page.route("**/api/packages", lambda route: route.fulfill(json=[
        {"name": "cetz", "description": "Drawing", "versions": ["0.6.0", "0.5.2", "0.4.0"], "unsupported": ["0.6.0"]},
        {"name": "tidy", "description": "Documentation", "versions": ["0.4.3"]}]))
    register(page, "complete_packages")
    create_doc(page, "Packages")
    type_source(page, '#import "@')
    options = page.locator(".cm-tooltip-autocomplete li")
    expect(options).to_have_text([re.compile("^@preview/")])
    page.keyboard.press("Tab")
    expect(options).to_have_count(2)
    page.keyboard.type("c")
    expect(options).to_have_text([re.compile("^cetz")])
    page.keyboard.press("Tab")
    expect(options).to_have_text(["0.5.2", "0.4.0", re.compile(r"^0\.6\.0")])
    page.keyboard.press("Tab")
    page.keyboard.type(": canvas")
    expect(page.locator("#cm .cm-content")).to_have_text('#import "@preview/cetz:0.5.2": canvas')


def test_enter_accepts_a_started_word_and_ends_a_finished_one(page):
    register(page, "complete_enter")
    create_doc(page, "Enter")
    labels = page.locator(".cm-tooltip-autocomplete:not(.cm-tooltip-autocomplete-disabled) .cm-completionLabel")
    lines = page.locator("#cm .cm-line")
    type_source(page, "#pageb")
    expect(labels).to_have_text(["pagebreak"])
    page.keyboard.press("Enter")
    expect(lines).to_have_text(["#pagebreak()"])
    type_source(page, "#pagebreak")
    expect(labels).to_have_text(["pagebreak"])
    page.keyboard.press("Enter")
    expect(lines).to_have_text(["#pagebreak", ""])


def test_insert_menu_writes_table_figure_footnote_and_reference(page):
    register(page, "insert_items")
    create_doc(page, "Insert")
    content = page.locator("#cm .cm-content")

    def insert(name):
        page.locator("#insertMore").click()
        page.locator("#menu").get_by_role("menuitem", name=name, exact=True).click()

    type_source(page, "Hello")
    insert("Insert cross-reference")
    expect(page.locator("#toast")).to_contain_text("nothing to refer to")
    expect(content).to_have_text("Hello")
    insert("Insert footnote")
    expect(content).to_have_text("Hello#footnote[]")  # a menu command runs right after the click
    page.keyboard.type("Note")
    expect(content).to_have_text("Hello#footnote[Note]")
    insert("Insert table")
    expect(content).to_contain_text("<tab-1>")
    page.keyboard.type("Year")  # the first field is the first cell of the header
    page.keyboard.press("Tab")
    page.keyboard.type("Count")
    expect(content).to_contain_text("table.header[Year][Count]")
    page.keyboard.press("Control+End")
    insert("Insert figure")
    expect(content).to_contain_text("<fig-1>")
    page.keyboard.press("Control+End")
    page.keyboard.press("Enter")
    page.keyboard.type("See")

    page.keyboard.press("Control+K")  # the same commands are in quick search
    page.keyboard.type("cross-ref")
    expect(page.locator(".quickOpen .navRow.selected")).to_contain_text("Insert cross-reference")
    page.keyboard.press("Enter")
    options = page.locator(".cm-tooltip-autocomplete:not(.cm-tooltip-autocomplete-disabled) .cm-completionLabel")
    expect(options).to_have_text(["fig-1", "tab-1"])
    page.keyboard.press("Enter")
    expect(content).to_contain_text("See @fig-1")
    still(page)
    expect(page.locator("#cm .cm-errLine")).to_have_count(0)
    expect(page.locator("#preview .pvPage[data-done]").first).to_be_visible(timeout=60_000)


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
