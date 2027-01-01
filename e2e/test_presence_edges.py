"""A session that ends while somebody works: signing in again, with the second step, keeps the text."""
import time

from helpers import create_doc, put_source, register, wait_until
from playwright.sync_api import expect

from backend.services.two_factor import _code


def test_session_ended_elsewhere_keeps_the_text(page, browser, base_url):
    register(page, "ended")
    create_doc(page, "Kept")
    put_source(page, "before")
    secret = page.request.post("/api/me/two-factor/setup", data={"password": "pass1234pass"}).json()["secret"]
    codes = page.request.post("/api/me/two-factor/enable", data={"code": _code(secret, int(time.time()) // 30)}).json()["backup_codes"]
    other = browser.new_context(base_url=base_url)
    try:
        assert other.request.post("/api/login", data={"username": "ended", "password": "pass1234pass", "code": codes[0]}).ok
        for session in other.request.get("/api/sessions").json()["sessions"]:
            if not session.get("current"):
                assert other.request.delete(f"/api/sessions/{session['id']}").ok
        # The next request notices it, without one the poll for comments does after 5 s. No mouse: the dialog may be there already.
        page.evaluate("document.getElementById('inboxBtn').click()")
        box = page.locator(".sessionBox")
        password = box.locator("input[type=password]")
        expect(password).to_be_focused()
        password.fill("not the password")
        password.press("Enter")
        expect(box.locator(".sessionErr")).not_to_be_empty()
        page.keyboard.press("Escape")
        expect(box).to_have_count(0)
        page.click("#cm .cm-content")
        page.keyboard.press("ControlOrMeta+End")
        page.keyboard.type(" and after")
        page.keyboard.press("ControlOrMeta+s")  # closed by hand: saving asks again
        password.fill("pass1234pass")
        password.press("Enter")
        code = box.locator("input[name=one-time-code]")
        expect(code).to_be_focused()
        assert page.request.get("/api/me").status == 401
        code.fill(codes[1])
        code.press("Enter")
        expect(box).to_have_count(0)
        doc = page.evaluate("() => fetch('/api/docs').then(r => r.json()).then(d => d.own.find(x => x.title === 'Kept').id)")
        wait_until(page, lambda: other.request.get(f"/api/docs/{doc}").json()["content"] == "before and after", "the text on the server")
    finally:
        other.close()
