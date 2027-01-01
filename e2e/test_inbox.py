"""Inbox bell: mention -> jump to the comment; level "all" -> change screen; watch level via project menu."""
from playwright.sync_api import expect

from e2e.helpers import put_file, register, wait_until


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
