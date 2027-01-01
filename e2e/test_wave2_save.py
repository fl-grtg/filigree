"""What was typed survives: offline drafts, refused text and a full storage.

test_13 (offline draft): text typed offline before the tab closed is offered
    on the next visit and merges with what the server got meanwhile.
test_14 (refused text): text over the limit never reaches the server. The
    status says so and leaving is blocked when the browser cannot keep it.
test_15 (full storage): who types live learns that new text is not saved;
    deleting it is saved and clears the warning.
"""
import re
import sqlite3
from contextlib import closing

from helpers import create_doc, put_file, register, type_source, wait_until
from playwright.sync_api import expect


def _type_offline(page, text):
    # Slow-runner-proof offline typing: fast keyboard.type can drop a single
    # keypress under CI load (seen: "plusoffline" missing one space), and the
    # old save-only assert could not tell dropped typing from a reconnect
    # wipe. Small per-key delay + full-text assert while still offline.
    page.click("#cm .cm-content")
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type(text, delay=30)
    expect(page.locator("#cm .cm-content")).to_contain_text(text.strip())


def test_13_offline_draft_merges_after_reopening(page, ctx):
    page.add_init_script("""window.sockets = []
        window.WebSocket = class extends WebSocket { constructor(...a) { super(...a); window.sockets.push(this) } }""")
    register(page, "e2e_2e_draft")
    create_doc(page, "2E draft doc")
    type_source(page, "baseline")
    expect(page.locator("#wsTxt")).to_have_text("Live")
    doc = page.evaluate("JSON.parse(sessionStorage.getItem('typst_last_doc') || '{}').id")
    page.wait_for_function("async id => (await (await fetch('/api/docs/' + id)).json()).content === 'baseline'", arg=doc, polling=300)
    ctx.set_offline(True)
    try:
        page.evaluate("window.sockets.forEach(s => s.close())")  # set_offline only blocks new connections
        expect(page.locator("#wsTxt")).not_to_have_text("Live")
        _type_offline(page, " mine")
        assert ctx.request.post(f"/api/docs/{doc}/save", data={"content": "theirs baseline", "force": True}).ok
        page.goto("about:blank")  # the room dies here, before it could sync
    finally:
        ctx.set_offline(False)
    page.goto("/")
    expect(page.locator("#cm .cm-content")).to_have_text("theirs baseline")
    page.locator("#toast").get_by_role("button", name="Restore").click()
    expect(page.locator("#cm .cm-content")).to_have_text("theirs baseline mine")
    page.wait_for_function("async id => (await (await fetch('/api/docs/' + id)).json()).content === 'theirs baseline mine'", arg=doc, polling=300)


def test_14_refused_text_blocks_leaving_when_it_cannot_be_kept(page):
    register(page, "e2e_2e_refused")
    create_doc(page, "2E refused doc")
    type_source(page, "baseline")
    expect(page.locator("#wsTxt")).to_have_text("Live")
    page.evaluate("""() => {
        const set = Storage.prototype.setItem
        Storage.prototype.setItem = function (key, value) {
            if (window.storageFull && key.startsWith('typst-pending-')) throw new DOMException('Full', 'QuotaExceededError')
            return set.call(this, key, value)
        }
        window.storageFull = true
    }""")
    page.click("#cm .cm-content")
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.insert_text("x" * 1_000_001)
    expect(page.locator("#save")).to_contain_text("1 MB")
    page.evaluate("window.goHome()")
    expect(page.locator("#toast")).to_contain_text("storage is full")
    expect(page.locator("#welcome")).to_be_hidden()
    page.evaluate("window.storageFull = false; window.goHome()")
    expect(page.locator("#welcome")).to_be_visible()
    drafts = page.evaluate("Object.keys(localStorage).filter(k => k.startsWith('typst-pending-'))")
    assert len(drafts) == 1


def test_15_full_storage_is_said_while_typing_and_deleting_is_saved(page, data_dir):
    register(page, "e2e_2e_full")
    create_doc(page, "2E full doc")
    type_source(page, "baseline")
    doc = page.evaluate("JSON.parse(sessionStorage.getItem('typst_last_doc') || '{}').id")
    stored = lambda: page.request.get(f"/api/docs/{doc}").json()["content"]  # noqa: E731
    wait_until(page, lambda: stored() == "baseline", "the first save")
    with closing(sqlite3.connect(data_dir / "app.db", timeout=30)) as con, con:  # the admin page allows no limit this small
        con.execute("UPDATE users SET storage_limit=1 WHERE name='e2e_2e_full'")
    page.click("#cm .cm-content")
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.insert_text(" more")
    expect(page.locator("#toast")).to_contain_text("Storage full")
    expect(page.locator("#save")).to_contain_text("Storage full")
    expect(page.locator("#wsDot")).to_have_class(re.compile("is-warn"))
    project = page.request.get(f"/api/docs/{doc}").json()["project_id"]
    with closing(sqlite3.connect(data_dir / "app.db", timeout=30)) as con:
        limit = lambda n: (con.execute("UPDATE users SET storage_limit=? WHERE name='e2e_2e_full'", (n,)), con.commit())  # noqa: E731
        limit(None)
        assert put_file(page.request, project, "part.typ", "part").ok
        wait_until(page, lambda: stored() == "baseline more", "the text, now that there is room")
        expect(page.locator("#save")).to_have_text("Saved")
        limit(1)
    page.keyboard.insert_text("!")
    expect(page.locator("#save")).to_contain_text("Storage full")
    page.locator('#wsFiles [data-package-key="file::part.typ"]').click()
    expect(page.locator("#cm .cm-content")).to_have_text("part")
    expect(page.locator("#save")).to_have_text("Saved")  # this file has nothing unsaved
    page.locator(f'#wsFiles [data-package-key="document:{doc}:"]').click()
    expect(page.locator("#cm .cm-content")).to_have_text("baseline more!")
    expect(page.locator("#save")).to_contain_text("Storage full")
    page.click("#cm .cm-content")
    page.keyboard.press("ControlOrMeta+End")
    for _ in range(10):
        page.keyboard.press("Backspace")
    expect(page.locator("#save")).to_have_text("Saved")
    wait_until(page, lambda: stored() == "base", "the shorter text")
