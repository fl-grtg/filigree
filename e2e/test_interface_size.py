"""Interface size (Settings > Appearance): the app scales, everything still lands where it belongs."""

from helpers import register_api, trash_panel, wait_doc_sync
from playwright.sync_api import expect

WALK = "\n\n".join(f"Line {n} of the walk." for n in range(80))
SOURCE = f"= Start\n\n{WALK}\n\n= Harbour\n\n{WALK}"

# Header buttons and the title that cover each other or leave the window.
CLASHES = """() => {
  const all = [...document.querySelectorAll('header button, #title')].filter(e => e.offsetWidth && !e.closest('#docInfo') && getComputedStyle(e).visibility !== 'hidden')
  const box = e => e.getBoundingClientRect(), out = []
  for (const a of all) {
    const p = box(a)
    if (p.left < 0 || p.right > innerWidth) out.push(a.id + ' off screen')
    for (const b of all) if (a !== b && !a.contains(b) && !b.contains(a)) {
      const q = box(b)
      if (Math.min(p.right, q.right) - Math.max(p.left, q.left) > 1 && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 1) out.push(a.id + ' over ' + b.id)
    }
  }
  return out
}"""


def _open(page, user, size=150, title="Field notes"):
    register_api(page, user)
    created = page.request.post("/api/docs/create", data={"title": title, "content": SOURCE})
    assert created.ok
    page.add_init_script(f"localStorage.typst_ui ||= '{size}'")
    page.goto("/")
    page.locator(".wDocTile", has_text=title).click()
    wait_doc_sync(page)
    expect(page.locator("#cm .cm-content")).to_contain_text("Start")
    return created.json()["id"]


def test_title_and_trash_link_keep_their_room_beside_long_menu_names(page):
    page.add_init_script("localStorage.typst_lang = 'de'")
    page.set_viewport_size({"width": 1440, "height": 720})
    title = "Quarterly field notes on the harbour restoration"
    doc = _open(page, "e2e_size_german", 100, title)
    expect(page.locator("#title")).to_have_text(title)
    expect(page.locator("#histBtn")).to_be_visible()
    for width, room in ((1101, 80), (1281, 200), (1440, 200), (1441, 200)):  # both sides of every step in the layout
        page.set_viewport_size({"width": width, "height": 720})
        page.wait_for_function("([width, room]) => innerWidth === width && document.querySelector('#title').getBoundingClientRect().width > room", arg=[width, room])
        page.wait_for_function("check => !eval(check)().length", arg=CLASHES)

    # In the trash the link that restores the document stands before the title.
    assert page.request.delete(f"/api/docs/{doc}").ok
    page.goto("/")
    trash_panel(page)
    page.locator("#trash .doc", has_text=title).click()
    expect(page.locator("#crumb")).to_have_text("Papierkorb")
    expect(page.locator("#title")).to_have_text(title)
    page.set_viewport_size({"width": 1101, "height": 720})
    page.wait_for_function("() => { const c = document.querySelector('#crumb'); return innerWidth === 1101 && c.clientWidth > 0 && c.scrollWidth <= c.clientWidth }")
