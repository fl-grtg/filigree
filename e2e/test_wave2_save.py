"""Wave 2E: REST autosave only when the WebSocket is down; calm offline/reconnect status.

test_9 (idle): typing while the socket is live must not send any
    POST /api/docs/<id>/save (Yjs already syncs); idling afterwards sends
    nothing either — the network log is the proof.
test_10 (offline cycle): browser-offline flips the status away from Live
    without toast spam; typing offline is kept, and reconnect flips back to
    Live with the text intact (exactly once — no duplication).
test_11 (offline queue): typing (and even explicit Ctrl+S) while offline must
    not send any POST /api/docs/<id>/save for main.typ — Yjs carries the
    edits on reconnect, a REST copy on top would fork the text and duplicate
    it. No toast while offline, only the calm status line.
test_12 (template offline): template autosave failures stay quiet offline
    (status line only, no toast); the typed text survives.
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

from helpers import create_doc, open_private_copy, put_file, register, type_source, wait_until
from playwright.sync_api import expect


def _save_posts(page):
    seen = []
    page.on("request", lambda r: seen.append(r.url)
            if r.method == "POST" and "/api/docs/" in r.url and r.url.endswith("/save") else None)
    return seen


def _type_offline(page, text):
    # Slow-runner-proof offline typing: fast keyboard.type can drop a single
    # keypress under CI load (seen: "plusoffline" missing one space), and the
    # old save-only assert could not tell dropped typing from a reconnect
    # wipe. Small per-key delay + full-text assert while still offline.
    page.click("#cm .cm-content")
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type(text, delay=30)
    expect(page.locator("#cm .cm-content")).to_contain_text(text.strip())


def test_9_idle_sends_no_save_requests(page):
    register(page, "e2e_2e_idle")
    create_doc(page, "2E idle doc")
    saves = _save_posts(page)
    type_source(page, "= Idle\n\nNo periodic saves")
    expect(page.locator("#wsTxt")).to_have_text("Live")
    page.wait_for_timeout(1_500)  # three times SAVE_MS here: any periodic saver would have fired
    assert saves == [], f"idle sent {len(saves)} save requests: {saves[:3]}"
    expect(page.locator("#cm .cm-content")).to_contain_text("No periodic saves")


def test_10_offline_and_back_keeps_text(page, ctx):
    register(page, "e2e_2e_conn")
    create_doc(page, "2E conn doc")
    type_source(page, "baseline")
    expect(page.locator("#wsTxt")).to_have_text("Live")
    cloud = page.locator("#wsDot")
    normal = cloud.evaluate("el => getComputedStyle(el).color")
    danger = page.locator("#eBadge").evaluate("el => getComputedStyle(el).color")
    assert normal != danger
    ctx.set_offline(True)
    try:
        expect(page.locator("#wsTxt")).not_to_have_text("Live")
        expect(cloud).to_have_css("color", danger)
        _type_offline(page, " plus offline")
        expect(page.locator("#save")).to_contain_text("Offline")
        expect(cloud).to_have_css("color", danger)
    finally:
        ctx.set_offline(False)
    expect(page.locator("#wsTxt")).to_have_text("Live")
    expect(cloud).to_have_css("color", normal)
    expect(page.locator("#cm .cm-content")).to_contain_text("plus offline")
    txt = page.locator("#cm .cm-content").inner_text()
    assert txt.count("plus offline") == 1, f"offline edit duplicated on reconnect: {txt[-120:]!r}"
    assert txt.count("baseline") == 1, f"baseline duplicated on reconnect: {txt[-120:]!r}"


def test_11_offline_sends_no_save_and_stays_quiet(page, ctx):
    register(page, "e2e_2e_nosave")
    create_doc(page, "2E offline doc")
    type_source(page, "baseline")
    expect(page.locator("#wsTxt")).to_have_text("Live")
    expect(page.locator("#toast")).to_be_hidden()  # drain online phase: clean slate
    saves = _save_posts(page)  # isolate the offline window below
    ctx.set_offline(True)
    try:
        expect(page.locator("#wsTxt")).not_to_have_text("Live")
        _type_offline(page, " plus offline")
        page.keyboard.press("ControlOrMeta+s")  # explicit save stays local too while offline
        seen = []
        for _ in range(3):  # three times SAVE_MS here: any offline saver would have fired/toasted mid-window
            page.wait_for_timeout(500)
            if page.locator("#toast").is_visible():
                seen.append(page.locator("#toast").inner_text())
        assert saves == [], f"offline sent {len(saves)} save requests: {saves[:3]}"
        expect(page.locator("#save")).to_contain_text("Offline")
        assert seen == [], f"offline showed {len(seen)} toast(s): {seen[0][:100]!r}"
    finally:
        ctx.set_offline(False)
    expect(page.locator("#wsTxt")).to_have_text("Live")
    doc = page.evaluate("JSON.parse(sessionStorage.getItem('typst_last_doc') || '{}').id")
    page.wait_for_function("async id => (await (await fetch('/api/docs/' + id)).json()).content.includes('plus offline')", arg=doc, polling=300)
    txt = page.locator("#cm .cm-content").inner_text()
    assert txt.count("plus offline") == 1, f"offline edit duplicated on reconnect: {txt[-120:]!r}"


def test_12_template_offline_stays_quiet(page, ctx):
    register(page, "e2e_2e_tploff")
    create_doc(page, "2E tpl doc")
    type_source(page, "template body")
    expect(page.locator("#wsTxt")).to_have_text("Live")
    open_private_copy(page, 'off.typ')
    expect(page.locator("#title")).to_have_text("off.typ")
    expect(page.locator("#toast")).to_be_hidden()  # drain online phase: clean slate
    seen = []
    ctx.set_offline(True)
    try:
        _type_offline(page, " plus offline tpl")
        for _ in range(3):  # three times SAVE_MS here: autosave failure would toast mid-window (end-state asserts miss transient toasts)
            page.wait_for_timeout(500)
            if page.locator("#toast").is_visible():
                seen.append(page.locator("#toast").inner_text())
        expect(page.locator("#save")).to_contain_text("Offline")
        assert seen == [], f"offline showed {len(seen)} toast(s): {seen[0][:100]!r}"
    finally:
        ctx.set_offline(False)
    txt = page.locator("#cm .cm-content").inner_text()
    assert txt.count("plus offline tpl") == 1, f"template offline edit lost/duplicated: {txt[-120:]!r}"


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
