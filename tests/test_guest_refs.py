"""Guests of a single document read the project files it quotes, but a reference a guest wrote opens nothing."""
import asyncio

import pytest
from conftest import login, register_user, wait_for
from pycrdt import Doc, Text
from ws_helpers import _update_msg

from backend import mcp_fs, render, sync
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


def test_refs_after():
    after = resources.refs_after
    assert after(None, '"a"', '"a" "b"', False) is None  # only members so far: nothing to keep apart
    assert after(None, '"a"', '"a" "b"', True) == {"a"}
    assert after(frozenset({"a"}), '"a" "b"', '"b" "c"', False) == {"c"}
    assert resources.load_refs(resources.dump_refs(frozenset({"ä"}))) == {"ä"}
