"""Guests of a single document read the project files it quotes, but a reference a guest wrote opens nothing."""
import asyncio
from functools import partial

import pytest
from conftest import login, register_user, wait_for
from fastapi.testclient import TestClient
from pycrdt import Doc, Text
from ws_helpers import _parse, _update_msg

from backend import main, mcp_fs, mcp_review, render, sync
from backend.services import project_files, resources

SECRET = "private/secret.txt"
PLANT = f'\n// "/{SECRET}"'
START = '#image("a.png")'


@pytest.fixture
def shared(c):
    """alice's project with a document quoting a.png; bob may edit just that document. Returns (project, document)."""
    for name in ("bob", "carol", "alice"):
        register_user(c, name)
    did = c.post("/api/docs/create", json={"title": "Doc", "content": START}).json()["id"]
    pid = c.get(f"/api/docs/{did}").json()["project_id"]
    for path in ("a.png", "b.png", SECRET):
        assert c.put(f"/api/projects/{pid}/files/{path}", content=path.encode()).status_code == 200
    assert c.post(f"/api/docs/{did}/share", json={"username": "bob", "role": "editor"}).status_code == 200
    return pid, did


def _save(c, user, did, text):
    login(c, user)
    r = c.post(f"/api/docs/{did}/save", json={"content": text, "force": True})
    assert r.status_code == 200, r.text


def _type(c, user, did, tail):
    """Append `tail` over the live socket, like the editor."""
    login(c, user)
    with c.websocket_connect(f"/ws/{did}") as ws:
        ws.receive_bytes()
        mine: Doc = Doc()
        mine.apply_update(sync.rooms[did].doc.get_update())
        text = mine.get("typst", type=Text)
        text += tail
        want = str(text)
        ws.send_bytes(_update_msg(mine))
        wait_for(lambda: sync.room_text(did) == want)


def _sees(c, pid, did, user="bob"):
    """The files `user` gets, the same over every way to them."""
    login(c, user)
    got = {f["path"] for f in c.get(f"/api/projects/{pid}/files").json()["files"]}
    assert {p for p in ("a.png", "b.png", SECRET) if c.get(f"/api/projects/{pid}/files/{p}").status_code == 200} == got
    assert {name for name, _ in render._collect_export_source(did, user)[1]} - {"__doc__.typ"} == got
    assert {f["path"] for f in c.get(f"/api/docs/{did}/resources").json()["files"]} <= got
    return got


def _mcp(c, user, did, tail):
    asyncio.run(mcp_fs.set_doc(mcp_fs.Ctx(user=user), did, lambda text: text + tail))


WAYS = {"save": lambda c, user, did, tail: _save(c, user, did, START + tail), "socket": _type, "mcp": _mcp}


@pytest.mark.parametrize("way", WAYS)
def test_a_guest_cannot_open_a_file_by_naming_it(c, shared, way):
    pid, did = shared
    WAYS[way](c, "bob", did, PLANT)
    assert _sees(c, pid, did) == {"a.png"}
    sync.persist(did)
    sync.rooms.pop(did, None)
    assert _sees(c, pid, did) == {"a.png"}  # also from the stored row
    login(c, "alice")
    assert SECRET in {f["path"] for f in c.get(f"/api/docs/{did}/resources").json()["files"]}  # the owner's compile still has it


@pytest.mark.parametrize("way", WAYS)
def test_what_a_member_quotes_later_opens_for_the_guest(c, shared, way):
    pid, did = shared
    WAYS[way](c, "bob", did, PLANT)
    WAYS[way](c, "alice", did, PLANT + '\n#image("b.png")')
    assert _sees(c, pid, did) == {"a.png", "b.png"}  # and the member's edit does not vouch for the guest's line


def test_cut_paste_and_another_spelling_keep_working_for_a_guest(c, shared):
    pid, did = shared
    _save(c, "bob", did, "empty")
    assert _sees(c, pid, did) == set()
    _save(c, "bob", did, '#image("/a.png")')
    assert _sees(c, pid, did) == {"a.png"}


def test_a_reference_a_member_removed_stays_closed(c, shared):
    pid, did = shared
    _save(c, "bob", did, START + " x")
    _save(c, "alice", did, "nothing")
    _save(c, "bob", did, START)
    assert _sees(c, pid, did) == set()


@pytest.mark.parametrize("restorer", ["alice", "bob"])
@pytest.mark.parametrize("live", [True, False])
def test_restoring_a_version_with_a_guests_reference_opens_nothing(c, shared, restorer, live):
    pid, did = shared
    _save(c, "bob", did, START + PLANT)
    sid = c.post(f"/api/docs/{did}/snapshots", json={}).json()["id"]
    _save(c, "bob", did, "wrecked")
    if live:
        sync.room(did, pin=True)
    login(c, restorer)
    assert c.post(f"/api/docs/{did}/snapshots/{sid}/restore", json={"force": True}).status_code == 200
    assert _sees(c, pid, did) == {"a.png"}


@pytest.mark.parametrize("author,seen", [("bob", {"a.png"}), ("alice", {"a.png", SECRET})])
def test_an_accepted_suggestion_opens_only_what_a_member_suggested(c, shared, author, seen):
    pid, did = shared
    _save(c, "bob", did, START + "\nend")
    login(c, author)
    r = c.post(f"/api/docs/{did}/suggestions", json={"old_string": "end", "new_string": f'"/{SECRET}"'})
    assert r.status_code == 200, r.text
    login(c, "alice")
    r = c.post(f"/api/docs/{did}/suggestions/{r.json()['id']}/accept", json={})
    assert r.status_code == 200, r.text
    assert SECRET in sync.room_text(did)
    assert _sees(c, pid, did) == seen


def test_moves_keep_the_guests_files_and_open_no_other(c, shared):
    pid, did = shared
    _save(c, "bob", did, START + PLANT)
    login(c, "alice")
    for path, target in (("a.png", "img/a.png"), (SECRET, "private/other.txt")):
        r = c.post(f"/api/projects/{pid}/files-move", json={"path": path, "target": target, "version": project_files.version(path.encode())})
        assert r.status_code == 200, r.text
    assert c.post(f"/api/projects/{pid}/docs/{did}/folder", json={"folder": "Sub"}).status_code == 200
    assert "private/other.txt" in c.get(f"/api/docs/{did}").json()["content"]
    login(c, "bob")
    assert {f["path"] for f in c.get(f"/api/projects/{pid}/files").json()["files"]} == {"img/a.png"}


def test_trash_and_copies_keep_what_is_closed(c, shared):
    pid, did = shared
    _type(c, "bob", did, PLANT)
    login(c, "alice")
    copy = c.post(f"/api/docs/{did}/duplicate").json()["id"]
    assert c.post(f"/api/docs/{copy}/share", json={"username": "carol", "role": "reviewer"}).status_code == 200
    assert _sees(c, pid, copy, "carol") == {"a.png"}
    login(c, "alice")
    sync.room(did, pin=True)
    sync.edit_text(did, lambda text: text + " unsaved")
    assert c.post(f"/api/docs/{did}/trash").status_code == 200
    sync.rooms.pop(did, None)
    assert c.post(f"/api/docs/{did}/restore").status_code == 200
    assert _sees(c, pid, did) == {"a.png"}


def test_a_read_link_opens_the_files_of_the_document_and_no_other(c, shared):
    pid, did = shared
    login(c, "alice")
    assert c.put(f"/api/projects/{pid}/files/fonts/own.ttf", content=b"font").status_code == 200
    link = "/api/r/" + c.post(f"/api/docs/{did}/read-token", json={}).json()["token"]
    hint = c.get(f"/api/docs/{did}/read-tokens").json()["tokens"][0]["hint"]

    def sees():
        c.post("/api/logout")
        got = {f["path"] for f in c.get(link).json()["files"]} - {"fonts/own.ttf"}
        assert {p for p in ("a.png", "b.png", SECRET) if c.get(f"{link}/files/{p}").status_code == 200} == got
        return got

    assert sees() == {"a.png"}
    assert c.get(f"{link}/files/a.png").content == b"a.png"
    assert c.get(f"{link}/files/fonts/own.ttf").content == b"font"  # no text names the file of a font
    _save(c, "bob", did, START + PLANT)
    assert sees() == {"a.png"}  # a guest's reference opens nothing
    _type(c, "alice", did, '\n#image("b.png")')
    assert sees() == {"a.png", "b.png"}  # also before the live text is saved
    login(c, "alice")
    assert c.post(f"/api/projects/{pid}/docs/{did}/folder", json={"folder": "Sub"}).status_code == 200
    assert c.get(link).json()["entry"] == "Sub/__doc__.typ"
    assert c.delete(f"/api/docs/{did}/read-tokens/{hint}").status_code == 200
    assert c.get(f"{link}/files/a.png").status_code == 404


def test_refs_after():
    after = resources.refs_after
    assert after(None, '"a"', '"a" "b"', False) is None  # only members so far: nothing to keep apart
    assert after(None, '"a"', '"a" "b"', True) == {"a"}
    assert after(frozenset({"a"}), '"a" "b"', '"b" "c"', False) == {"c"}
    assert resources.load_refs(resources.dump_refs(frozenset({"ä"}))) == {"ä"}


def _editor(did):
    """A browser's copy of the live text."""
    mine: Doc = Doc()
    mine.apply_update(sync.rooms[did].doc.get_update())
    return mine, mine.get("typst", type=Text)


def _both_type(c, did, guest_edit, member_edit):
    """bob sends guest_edit(alice's browser state), then alice sends member_edit, both over live sockets."""
    login(c, "alice")
    with c.websocket_connect(f"/ws/{did}") as alice:
        alice.receive_bytes()
        hers, text = _editor(did)
        other = TestClient(main.app)
        other.portal = c.portal  # a second browser on the same server
        login(other, "bob")
        with other.websocket_connect(f"/ws/{did}") as bob:
            bob.receive_bytes()
            bob.send_bytes(_raw_msg(guest_edit(hers)))
            sent = _parse(alice.receive_bytes())[2]
            hers.apply_update(sent)
            state = hers.get_state()
            member_edit(text)
            alice.send_bytes(_raw_msg(hers.get_update(state)))
            want = str(text)
            _parse(bob.receive_bytes())
            return sync.room_text(did), want


def _raw_msg(update):
    return sync.blob(sync.write_var(sync.MSG_SYNC), sync.write_var(sync.UPDATE), sync.write_var(len(update)), update)


@pytest.mark.parametrize("pending", ["insert", "delete"])
def test_a_guests_edit_never_waits_for_a_members_next_key(c, shared, pending):
    """An update that builds on a character alice has not typed yet must not take effect as part of her edit."""
    pid, did = shared

    def forged(hers):
        future: Doc = Doc(client_id=hers.client_id)
        future.apply_update(hers.get_update())
        text = future.get("typst", type=Text)
        text += "?"
        evil: Doc = Doc()
        evil.apply_update(future.get_update())
        state, text = evil.get_state(), evil.get("typst", type=Text)
        if pending == "insert":
            text += PLANT
        else:
            del text[len(str(text)) - 1]
        return evil.get_update(state)

    live, want = _both_type(c, did, forged, lambda text: text.insert(len(str(text)), "k"))
    assert live == want == START + "k"
    assert _sees(c, pid, did) == {"a.png"}


@pytest.mark.parametrize("plant,edit", [
    (f'\n// "x\r"/{SECRET}"', lambda t: t.replace("\r", "\n") + "k"),  # the editor turns a lone CR into a line break
    (f'\n// "{"y" * 240}"/{SECRET}"', lambda t: t.replace("yy", "yyy", 1)),  # a string that becomes too long to be a reference
    (f'\n// " "/{SECRET}" "', lambda t: t.replace('// "', '// "x"')),
])
def test_a_members_edit_elsewhere_does_not_vouch_for_a_guests_text(c, shared, plant, edit):
    pid, did = shared
    sync.room(did, pin=True)
    for guest, fn in ((True, lambda t: t + plant), (False, edit)):
        asyncio.run(sync.edit_doc(did, fn, partial(resources.refs_after, guest=guest)))
    assert SECRET in "".join(resources.refs_in(sync.room_text(did)))
    assert _sees(c, pid, did) == {"a.png"}


def test_accepting_a_proposed_rename_does_not_vouch_for_a_guests_reference(c, shared):
    pid, did = shared
    _save(c, "bob", did, START + PLANT)
    login(c, "alice")
    project = c.get(f"/api/projects/{pid}").json()["title"]
    ctx = mcp_fs.Ctx(user="alice", author="Agent")
    for path, to in ((SECRET, "private/other.txt"), ("a.png", "img/a.png")):
        made = asyncio.run(mcp_review.propose(ctx, pid, [{"op": "move", "path": f"/{project}/{path}", "to": f"/{project}/{to}"}]))
        r = c.post(f"/api/projects/{pid}/proposals/{made['proposal']}/accept", json={"revision": made["revision"]})
        assert r.status_code == 200, r.text
    text = c.get(f"/api/docs/{did}").json()["content"]
    assert "private/other.txt" in text and "img/a.png" in text
    login(c, "bob")
    assert {f["path"] for f in c.get(f"/api/projects/{pid}/files").json()["files"]} == {"img/a.png"}


def test_a_document_with_a_guests_reference_does_not_become_a_file(c, shared):
    """A project file counts as the members' text, whoever wrote it before."""
    pid, did = shared
    _save(c, "bob", did, START + PLANT)
    login(c, "alice")
    r = c.post(f"/api/projects/{pid}/convert", json={"doc_id": did})
    assert r.status_code == 409 and SECRET in r.json()["detail"]
    _save(c, "alice", did, START)
    assert c.post(f"/api/projects/{pid}/convert", json={"doc_id": did}).status_code == 200


def test_a_copy_in_another_project_leaves_a_guests_file_behind(c, shared):
    pid, did = shared
    _save(c, "bob", did, START + PLANT)
    login(c, "alice")
    other = c.get(f"/api/docs/{c.post('/api/docs/create', json={'title': 'Other', 'content': ''}).json()['id']}").json()["project_id"]
    r = c.post(f"/api/projects/{pid}/transfer", json={"target_project_id": other, "kind": "document", "doc_id": did, "target_name": "Copy", "move": False})
    assert r.status_code == 200, r.text
    assert {f["path"] for f in c.get(f"/api/projects/{other}/files").json()["files"]} == {"a.png"}


def test_taking_back_a_removal_does_not_vouch_for_a_guests_reference(c, shared):
    pid, did = shared
    _save(c, "bob", did, START + PLANT)
    login(c, "alice")
    cid = c.post(f"/api/docs/{did}/suggestions", json={"old_string": PLANT.strip(), "new_string": "gone"}).json()["id"]
    for step in ("accept", "reopen"):
        r = c.post(f"/api/docs/{did}/suggestions/{cid}/{step}", json={})
        assert r.status_code == 200, r.text
    assert SECRET in sync.room_text(did)
    assert _sees(c, pid, did) == {"a.png"}


def test_a_moved_files_old_name_opens_no_later_file(c, shared):
    pid, did = shared
    _save(c, "bob", did, "cut")
    login(c, "alice")
    r = c.post(f"/api/projects/{pid}/files-move", json={"path": "a.png", "target": "c.png", "version": project_files.version(b"a.png")})
    assert r.status_code == 200, r.text
    assert c.put(f"/api/projects/{pid}/files/a.png", content=b"another").status_code == 200
    _save(c, "bob", did, '"a.png" "c.png"')
    assert {f["path"] for f in c.get(f"/api/projects/{pid}/files").json()["files"]} == {"c.png"}


def test_typing_a_quote_before_a_reference_does_not_close_it():
    known, steps = frozenset({"a"}), ['f("a")', '" f("a")', '"b" f("a")']
    for old, new in zip(steps, steps[1:], strict=False):
        known = resources.refs_after(known, old, new, False)
    assert known >= {"a", "b"}
