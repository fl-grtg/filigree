"""Inbox bell: mention -> jump to the comment; level "all" -> change screen; watch level via project menu."""
from playwright.sync_api import expect

from e2e.helpers import open_settings, put_file, register, register_api, wait_until


def test_browser_push_is_opt_in_and_can_be_disabled(page):
    register(page, "push_settings")
    # Keep the service worker and application server real; don't contact a push provider.
    page.evaluate("""() => {
      let sub = null
      Object.defineProperty(Notification, 'permission', {value: 'granted'})
      Notification.requestPermission = async () => 'granted'
      PushManager.prototype.getSubscription = async () => sub
      PushManager.prototype.subscribe = async ({ applicationServerKey, userVisibleOnly }) => {
        if (!userVisibleOnly || applicationServerKey.length !== 65) throw Error('invalid push options')
        sub = { endpoint: 'https://fcm.googleapis.com/fcm/send/test', unsubscribe: async () => { sub = null } }
        return sub
      }
    }""")
    pop = open_settings(page)
    pop.locator('button[data-category="notifications"]').click()
    switch = pop.locator('#pushSet')
    expect(pop.locator('#pushHelpCard')).to_contain_text('Get notified')
    expect(pop.locator('#pushHint')).to_be_hidden()
    expect(switch).to_be_enabled()
    expect(switch).not_to_be_checked()
    switch.click()
    expect(switch).to_be_enabled()
    expect(switch).to_be_checked()
    assert page.request.get('/api/notifications/push').json()['endpoint'].endswith('/test')
    switch.click()
    expect(switch).to_be_enabled()
    expect(switch).not_to_be_checked()
    assert not page.request.get('/api/notifications/push').json()['endpoint']
    page.goto('/?lang=en#inbox')
    expect(page.locator('#inboxPop')).to_be_visible()


def test_push_requirements_are_in_help_when_unsupported(page):
    register(page, "push_unsupported")
    page.evaluate("() => { window.PushManager = undefined }")
    pop = open_settings(page)
    pop.locator('button[data-category="notifications"]').click()
    expect(pop.locator("#pushSet")).to_be_disabled()
    help_card = pop.locator("#pushHelpCard")
    expect(help_card).to_be_hidden()
    pop.get_by_role("button", name="About browser notifications").focus()
    expect(help_card).to_be_visible()
    expect(help_card).to_contain_text("Push requires HTTPS")
    pop.locator("#setSearch").focus()
    expect(help_card).to_be_hidden()


def test_push_blocked_in_browser(page):
    register(page, "push_blocked")
    page.evaluate("() => { Object.defineProperty(Notification, 'permission', {value: 'denied'}) }")
    pop = open_settings(page)
    pop.locator('button[data-category="notifications"]').click()
    expect(pop.locator('#pushHint')).to_contain_text("blocked")
    expect(pop.locator('#pushSet')).to_be_disabled()


def test_mention_and_change_notice_in_the_inbox(browser, base_url):
    ctxs = [browser.new_context(base_url=base_url, locale="en-US") for _ in range(2)]
    try:
        alice, bob = (c.new_page() for c in ctxs)
        register(alice, "inbox_alice")
        register(bob, "inbox_bob")
        alice.request.post("/api/docs/create", data={"title": "Shared", "content": "first\nsecond\nthird"})
        doc = alice.request.get("/api/docs").json()["own"][0]
        did, pid = doc["id"], doc["project_id"]
        assert alice.request.post(f"/api/projects/{pid}/members", data={"username": "inbox_bob", "role": "editor"}).ok
        # bob gets a share notice; clear it so the mention assertions below stay focused
        assert bob.request.delete("/api/notifications").ok
        # bob follows everything in this project
        assert bob.request.put(f"/api/projects/{pid}/watch", data={"level": "all"}).ok
        bob.reload()
        expect(bob.locator("#inboxBtn")).to_be_visible()
        expect(bob.locator("#inboxN")).to_be_hidden()
        # alice mentions bob in a comment on line 2
        assert alice.request.post(f"/api/docs/{did}/comments", data={"anchor": 2, "text": "please check @inbox_bob"}).ok
        expect(bob.locator("#inboxN")).to_have_text("1")  # live via SSE
        bob.click("#inboxBtn")
        item = bob.locator("#inboxPop .inItem.unread")
        expect(item).to_have_count(1)
        expect(item).to_have_accessible_name("inbox_alice mentioned you in Shared")
        expect(item.locator(".ln")).to_have_text("please check @inbox_bob")  # the words lead, who and where stay below
        expect(item.locator(".sub")).to_contain_text("inbox_alice · Shared")
        item.click()
        expect(bob.locator("#title")).to_have_text("Shared")
        expect(bob.locator("#pop")).to_be_visible()  # the comment card on that line is open
        expect(bob.locator("#pop")).to_contain_text("please check @inbox_bob")
        expect(bob.locator("#inboxN")).to_be_hidden()
        # A real save must reach the bell without a reload or another checkpoint.
        assert put_file(alice.request, pid, "lib.typ", "#let a = 1\nsecond line").ok
        expect(bob.locator("#inboxN")).to_have_text("1")
        bob.locator("#inboxPop .inItem.unread").click()  # the inbox stayed open and lists it at once
        expect(bob.locator("#title")).to_have_text("Shared")  # the project is opened behind the dialog
        card = bob.locator(".chgCard")
        expect(card).to_be_visible()
        expect(card.locator(".chgFile", has_text="lib.typ")).to_have_count(1)  # path without project name
        expect(card.locator(".chgLine.add", has_text="second line")).to_have_count(1)
        bob.keyboard.press("Escape")  # closing marks everything as seen
        expect(bob.locator("#inboxN")).to_be_hidden()
        wait_until(bob, lambda: bob.request.get(f"/api/projects/{pid}/watch").json()["base"] != "", "the seen mark")
    finally:
        for c in ctxs:
            c.close()


def test_watch_level_from_the_bell_on_the_project_row(page):
    register_api(page, "watch_menu_user")
    page.request.post("/api/docs/create", data={"title": "Doc", "content": "x"})
    pid = page.request.get("/api/docs").json()["own"][0]["project_id"]
    page.goto("/")
    head = page.locator("aside .fhd.project", has_text="Doc")
    head.hover()
    head.get_by_role("button", name="Notifications: Comments & suggestions").click()
    box = page.locator("#watchBox")
    expect(box.locator(".wItem[aria-checked=true]")).to_contain_text("Comments & suggestions")

    box.locator(".wItem", has_text="Mentions only").click()  # the menu stays open for further changes
    expect(box).to_be_visible()
    expect(box.locator(".wItem[aria-checked=true]")).to_contain_text("Mentions only")
    assert page.request.get(f"/api/projects/{pid}/watch").json()["level"] == "mentions"

    box.locator(".wItem", has_text="Comments & suggestions").click()  # the middle option stays selectable
    expect(box).to_be_visible()
    expect(box.locator(".wItem[aria-checked=true]")).to_contain_text("Comments & suggestions")
    assert page.request.get(f"/api/projects/{pid}/watch").json()["level"] == "proposals"

    box.locator(".wItem", has_text="Everything").click()
    expect(box).to_be_visible()
    expect(box.locator(".wItem[aria-checked=true]")).to_contain_text("Everything")
    assert page.request.get(f"/api/projects/{pid}/watch").json()["level"] == "all"

    page.locator("main > header .hl").click(position={"x": 4, "y": 4})  # clicking outside still closes it
    expect(box).to_have_count(0)

    page.reload()
    head = page.locator("aside .fhd.project", has_text="Doc")
    bell = head.get_by_role("button", name="Notifications: Everything")
    expect(bell).to_be_hidden()  # hover-only, even with a non-default level
    head.hover()
    expect(bell).to_be_visible()


def test_inbox_bell_is_visible_without_the_event_stream(page):
    register_api(page, "bell_no_sse")
    page.route("**/api/events", lambda route: route.abort())
    page.goto("/")
    expect(page.locator("#inboxBtn")).to_be_visible()


def test_the_lists_stay_open_while_working_through_them(browser, base_url):
    ctxs = [browser.new_context(base_url=base_url, locale="en-US") for _ in range(2)]
    try:
        alice, bob = (c.new_page() for c in ctxs)
        register(alice, "triage_alice")
        register(bob, "triage_bob")
        alice.request.post("/api/docs/create", data={"title": "Triage", "content": "first\nsecond\nthird\nfourth"})
        doc = alice.request.get("/api/docs").json()["own"][0]
        assert alice.request.post(f"/api/projects/{doc['project_id']}/members", data={"username": "triage_bob", "role": "editor"}).ok
        for line, text in ((1, "note one"), (2, "note two"), (3, "note three")):
            assert bob.request.post(f"/api/docs/{doc['id']}/comments", data={"anchor": line, "text": text}).ok
        alice.reload()
        for opener, box, row in (("#inboxBtn", "#inboxPop", ".inItem"), ("#cBadge", "#commentsPop", ".cRow")):
            alice.click(opener)
            box, card = alice.locator(box), alice.locator("#pop")
            entry = box.locator(row, has_text="note one")
            entry.click()
            expect(card).to_contain_text("note one")
            expect(box).to_be_visible()
            expect(box.locator(".selected")).to_contain_text("note one")
            alice.locator("#popReply, #pop [data-comment-input]").first.fill("ok")
            alice.keyboard.press("Enter")
            expect(card.locator(".rp").last).to_contain_text("ok")
            expect(box).to_be_visible()
            box.locator(row, has_text="note two").click()  # straight on to the next one
            expect(card).to_contain_text("note two")
            alice.keyboard.press("Escape")  # first the card, then the list
            expect(card).to_be_hidden()
            expect(box).to_be_visible()
            alice.keyboard.press("Escape")
            expect(box).to_be_hidden()
        alice.click("#cBadge")
        rows = alice.locator("#commentsPop .cRow")
        rows.filter(has_text="note two").click()
        alice.locator("#pop").get_by_role("button", name="Done").first.click()
        expect(rows).to_have_count(2)  # the list shows what is still open
        rows.filter(has_text="note three").click()
        expect(alice.locator("#pop")).to_contain_text("note three")
        alice.locator("#commentsPop").get_by_role("button", name="Close").click()
        expect(alice.locator("#commentsPop")).to_be_hidden()
    finally:
        for c in ctxs:
            c.close()
