"""File drops preview the upload destination or the Typst line they will insert."""

from playwright.sync_api import expect

from e2e.helpers import put_file, register


def _project(page, content="First line\nSecond line"):
    api = page.request
    pid = api.post("/api/projects", data={"title": "Drops"}).json()["id"]
    assert api.post(f"/api/projects/{pid}/docs", data={"title": "Main", "content": content}).ok
    for name, data in (("pic.png", b"\x89PNG\r\n\x1a\n"), ("data.csv", "a,b\n1,2\n"), ("notes.zip", b"PK")):
        assert put_file(api, pid, name, data).ok
    page.reload()
    page.locator("#nav .fhd.project b", has_text="Drops").first.click()
    expect(page.locator("#cm .cm-line").first).to_have_text(content.splitlines()[0])
    return pid


def _files(target, event, *names, shift=False, edge=False):
    target.evaluate("""(node, [event, names, shiftKey, edge]) => {
        const dataTransfer = new DataTransfer()
        for (const name of names) dataTransfer.items.add(new File(['test'], name, { type: 'image/png' }))
        const r = node.getBoundingClientRect()
        node.dispatchEvent(new DragEvent(event, { dataTransfer, shiftKey, clientX: r.left + 1, clientY: edge ? r.bottom - 5 : r.top + 5,
            bubbles: true, cancelable: true }))
        dataTransfer.items.clear() // a native drop stops exposing files when the handler returns
    }""", [event, names, shift, edge])


def test_shift_switches_the_image_preview_and_insertion_to_a_line(page):
    register(page, "drop_new_line")
    _project(page)
    line = page.locator("#cm .cm-line").nth(1)
    _files(line, "dragover", "figure.png")
    expect(page.locator(".editorDrop.inline kbd")).to_have_text("Shift")
    _files(line, "dragover", "figure.png", shift=True)
    expect(page.locator(".editorDrop.shift .edPos")).to_have_text("Line 2")
    expect(page.locator(".editorDrop .edAfter")).to_be_empty()
    _files(line, "drop", "figure.png", shift=True)
    expect(line).to_have_text('#image("figure.png", width: 80%)')
    expect(page.locator("#cm .cm-line").nth(2)).to_have_text("Second line")
    page.keyboard.press("ControlOrMeta+z")
    expect(line).to_have_text("Second line")
