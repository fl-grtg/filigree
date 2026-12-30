"""Adding a looked-up reference to a project .bib on the server: duplicates, keys, refusals and a co-author typing in the file."""
from __future__ import annotations

import asyncio
import copy
import threading
import time
from typing import Any

import pytest
from conftest import login, put_file, register_user, wait_for
from pycrdt import Doc, Text
from test_cite_lookup import recorded
from ws_helpers import _parse, _step1

from backend import db, sync
from backend.services import bib_append, cite_entry, cite_lookup, file_rooms, project_files

DOI = "10.1038/nature14539"


@pytest.fixture
def pid(c, monkeypatch):
    async def found(q: str) -> dict[str, Any]:  # every DOI is another paper with the same proposed key
        work = copy.deepcopy(recorded("crossref-article")["message"])
        work["DOI"] = q
        return {"kind": "doi", "id": q, **cite_entry.from_crossref(work)}

    monkeypatch.setattr(cite_lookup, "lookup", found)
    monkeypatch.setenv("RATE_CITE_PER_MIN", "1000")
    register_user(c, "bob")
    register_user(c, "alice")
    return c.post("/api/projects", json={"title": "Thesis"}).json()["id"]


def cite(c, pid, path="refs.bib", q=DOI):
    return c.post(f"/api/projects/{pid}/cite", json={"q": q, "bib_path": path})


def disk(pid, path="refs.bib") -> bytes:
    return project_files.store.get(pid, path)


def test_appends_once_with_a_free_key(c, pid):
    first = cite(c, pid)
    assert first.status_code == 200, first.text
    assert (first.json()["key"], first.json()["bib_path"], first.json()["added"]) == ("lecun2015", "refs.bib", True)
    text = disk(pid)
    assert text.startswith(b"@article{lecun2015,\n") and text.endswith(b"\n}\n")
    again = cite(c, pid, "other.bib").json()
    assert (again["key"], again["bib_path"], again["added"]) == ("lecun2015", "refs.bib", False)
    assert disk(pid) == text and again["version"] == first.json()["version"]
    assert put_file(c, pid, "more.yaml", b"LeCun2015a:\n  type: article\n  title: X\n").status_code == 200
    assert cite(c, pid, q="10.1/b").json()["key"] == "lecun2015b"
    assert disk(pid).startswith(text + b"\n@article{lecun2015b,")


def test_a_title_makes_an_entry_when_no_catalogue_knows_the_work(c, pid, monkeypatch):
    def add(**body):
        r = c.post(f"/api/projects/{pid}/cite", json={"bib_path": "refs.bib", **body})
        assert r.status_code == 200, r.text
        return r.json()["key"]

    assert add(title="Rain & Snow") == "rain"
    assert disk(pid) == b"@misc{rain,\n  title = {Rain \\& Snow},\n}\n"
    assert add(title="Rain & Snow") == "raina"  # another work: the title alone says too little
    code = "not_found"

    async def fails(q: str) -> dict[str, Any]:
        raise cite_lookup._error(404 if code == "not_found" else 502, code, "no")

    monkeypatch.setattr(cite_lookup, "lookup", fails)
    assert add(q="10.1/misread", title="Fog") == "fog"
    assert b"misread" not in disk(pid)
    code = "unavailable"
    assert add(q="10.1/right", title="Dew") == "dew"
    assert b"doi = {10.1/right}" in disk(pid)
    assert cite(c, pid).status_code == 502  # without a title nothing is made up
    assert c.post(f"/api/projects/{pid}/cite", json={"bib_path": "refs.bib", "title": " "}).status_code == 400
    assert c.put(f"/api/projects/{pid}/source-pdfs?key=Ice", content=b"%PDF-1.7\n").status_code == 200
    assert add(title="Ice") == "icea"  # a PDF without an entry has that key
    assert add(title="Wind", key="My:wind-1") == "My:wind-1"
    taken = c.post(f"/api/projects/{pid}/cite", json={"bib_path": "refs.bib", "title": "Wind", "key": "my:wind-1"})
    assert (taken.status_code, taken.json()["detail"]["code"]) == (409, "key_used")
    assert c.post(f"/api/projects/{pid}/cite", json={"bib_path": "refs.bib", "title": "Wind", "key": "a}b"}).status_code in (400, 422)


@pytest.mark.parametrize("bib, same", [
    (b"@article{x, title={Deep {Learning}}, author={LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey}, year=2015}", True),
    (b"@article{x, doi={https://doi.org/10.1038/NATURE14539}}", True),
    (b"@article{x, title={Deep learning}, year=2015, doi={10.1/other}}", False),
])
def test_duplicates_like_the_browser(c, pid, bib, same):
    assert put_file(c, pid, "refs.bib", bib).status_code == 200
    assert cite(c, pid).json()["added"] is not same


def test_arxiv_and_isbn_duplicates():
    from backend.services import cite_project, zotero_bib

    def same(a, b):
        return cite_project.same_work(zotero_bib.parse(a)[0], zotero_bib.parse(b)[0])

    paper = "@misc{p, title={A}, eprint={1706.03762v2}, eprinttype={arxiv}, doi={10.48550/arXiv.1706.03762}}"
    assert same("@online{x, eprint={arXiv:1706.03762v5}, archivePrefix={arXiv}}", paper)
    assert not same("@misc{x, eprint={1706.03762}, eprinttype={pubmed}}", paper)
    assert same("@misc{x, eprint={math.GT/0309136}}", "@misc{p, eprint={math/0309136}, eprinttype={arxiv}}")
    book = "@book{b, title={B}, isbn={9780262035613}}"
    assert same("@book{x, isbn={0-262-03561-8}}", book) and same("@book{x, isbn={9780201896831, 978-0-262-03561-3}}", book)
    assert not same("@incollection{x, isbn={978-0-262-03561-3}}", book)


@pytest.mark.parametrize("bad, says", [(b"@article{cafe, title = {Caf\xe9}}\n", "UTF-8"), (b"@article{broken, title = {Unclosed\n", "syntax")])
def test_a_file_it_cannot_read_stays_as_it_is(c, pid, bad, says):
    assert put_file(c, pid, "refs.bib", bad).status_code == 200
    r = cite(c, pid)
    assert r.status_code == 409 and says in r.json()["detail"]
    assert disk(pid) == bad


def test_roles_paths_and_linked_files(c, pid):
    assert cite(c, pid, "notes.txt").status_code == 400
    assert cite(c, pid, "../x.bib").status_code == 400
    assert put_file(c, pid, "refs.bib", b"").status_code == 200
    with db.tx() as con:
        con.execute("INSERT INTO zotero_links(project_id,path,linked_by,library_type,library_id) VALUES (?,?,?,?,?)", (pid, "refs.bib", "alice", "user", "1"))
    assert cite(c, pid).status_code == 409 and disk(pid) == b""
    assert c.post(f"/api/projects/{pid}/members", json={"username": "bob", "role": "reviewer"}).is_success
    login(c, "bob")
    assert cite(c, pid, "mine.bib").status_code == 403
    login(c, "alice")
    assert c.delete(f"/api/projects/{pid}/members/bob").is_success
    login(c, "bob")
    assert cite(c, pid, "mine.bib").status_code == 404


def test_a_co_author_types_in_the_file_meanwhile(c, pid):
    """Neither a keystroke nor an entry is lost, no attempt is refused, and the co-author sees the entries at once."""
    start, end = "@book{own, title={", "}}\n"
    assert put_file(c, pid, "refs.bib", (start + end).encode()).status_code == 200
    assert c.post(f"/api/projects/{pid}/members", json={"username": "bob", "role": "editor"}).is_success
    login(c, "bob")
    key = file_rooms.key(pid, "refs.bib")
    typed: list[str] = []
    with c.websocket_connect(f"/ws/file/{pid}/refs.bib") as ws:
        ws.receive_bytes()
        ws.send_bytes(_step1())
        doc = Doc()
        doc.apply_update(_parse(ws.receive_bytes())[2])
        assert c.post("/api/login", json={"username": "alice", "password": "pass1234"}).is_success  # bob stays signed in
        going, enough = threading.Event(), threading.Event()

        def write():
            text = doc.get("typst", type=Text)
            while not enough.is_set():  # however long the entries take
                before = doc.get_state()
                text.insert(len(start) + len(typed), "abcdefg "[len(typed) % 8])
                typed.append("abcdefg "[len(typed) % 8])
                upd = doc.get_update(before)
                ws.send_bytes(sync.blob(sync.write_var(sync.MSG_SYNC), sync.write_var(sync.UPDATE), sync.write_var(len(upd)), upd))
                if len(typed) == 5:
                    going.set()
                time.sleep(0.01)

        thread = threading.Thread(target=write)
        thread.start()
        assert going.wait(30)
        try:
            answers = [cite(c, pid, q=f"10.1/{n}") for n in range(5)]
        finally:
            enough.set()
            thread.join()
        assert [r.status_code for r in answers] == [200] * 5, [r.text for r in answers]
        keys = [r.json()["key"] for r in answers]
        assert keys == ["lecun2015", *(f"lecun2015{x}" for x in "abcd")]
        seen = Doc()
        seen.apply_update(doc.get_update())
        while "lecun2015d" not in str(seen.get("typst", type=Text)):
            kind, step, payload = _parse(ws.receive_bytes())
            if (kind, step) == (sync.MSG_SYNC, sync.UPDATE):
                seen.apply_update(payload)

        wait_for(lambda: (sync.room_text(key) or "").startswith(start + "".join(typed) + end))
        assert all(sync.room_text(key).count(f"{{{k},") == 1 for k in keys)
    wait_for(lambda: disk(pid).decode() == sync.room_text(key) or sync.room_text(key) is None)
    assert all(f"{{{k},".encode() in disk(pid) for k in keys)


def test_a_file_changed_elsewhere_under_an_open_room(c, pid):
    """The room has not seen the newer file yet: both texts and the entry survive."""
    assert put_file(c, pid, "refs.bib", b"@book{one, title={One}}\n").status_code == 200
    key = file_rooms.key(pid, "refs.bib")
    sync.edit_text(key, lambda s: "% live\n" + s)
    assert put_file(c, pid, "refs.bib", b"@book{one, title={One}}\n@book{two, title={Two}}\n", force=True).status_code == 200
    assert cite(c, pid).json()["added"] is True
    text = disk(pid).decode()
    assert text.startswith("% live\n@book{one, title={One}}\n@book{two, title={Two}}\n\n@article{lecun2015,") and text == sync.room_text(key)


def test_typing_at_the_end_right_after_the_entry(c, pid):
    """The file on disk lags behind the room: what is typed next must not clash with the entry when the two meet."""
    assert put_file(c, pid, "refs.bib", b"@book{one, title={One}}\n").status_code == 200
    key = file_rooms.key(pid, "refs.bib")
    sync.edit_text(key, lambda s: s + "% unsaved")
    assert cite(c, pid).json()["added"] is True
    sync.edit_text(key, lambda s: s.replace("% unsaved", "% unsaved words"))
    asyncio.run(sync.sync_file_rooms())
    sync.persist(key)
    text = disk(pid).decode()
    assert text.startswith("@book{one, title={One}}\n% unsaved words\n\n@article{lecun2015,") and text.count("@") == 2


def test_a_byte_order_mark_stays(c, pid):
    before = b"\xef\xbb\xbf@book{one,\r\n title={One}}\r\n"
    assert put_file(c, pid, "refs.bib", before).status_code == 200
    assert cite(c, pid).json()["added"] is True
    assert disk(pid).startswith(before + b"\n@article{lecun2015,")


def during_the_check(monkeypatch, act, times=1):
    """Run act() while the target .bib is being read: after pick(), before the write transaction."""
    check, left = bib_append.valid_text, [times]

    def checked(path, raw):
        if left[0]:
            left[0] -= 1
            act()
        return check(path, raw)

    monkeypatch.setattr(bib_append, "valid_text", checked)


def test_reading_a_big_file_blocks_no_other_writer(c, pid, monkeypatch):
    assert put_file(c, pid, "refs.bib", b"@book{one, title={One}}\n").status_code == 200
    done = []

    def write():
        with db.tx() as con:  # would wait for 5 s and fail inside another write transaction
            con.execute("UPDATE projects SET title='Renamed' WHERE id=?", (pid,))
        done.append(True)

    during_the_check(monkeypatch, write)
    assert cite(c, pid).json()["added"] is True and done == [True]


def test_what_moved_during_the_check_is_looked_at_again(c, pid, monkeypatch):
    assert put_file(c, pid, "refs.bib", b"@book{one, title={One}}\n").status_code == 200
    assert put_file(c, pid, "other.bib", b"").status_code == 200
    key, other = file_rooms.key(pid, "refs.bib"), file_rooms.key(pid, "other.bib")
    # A co-author opens the file just before the lock is taken: the entry has to go into the room.
    attempt = bib_append._try

    def opened(*args):
        sync.room(key)
        return attempt(*args)

    monkeypatch.setattr(bib_append, "_try", opened)
    assert cite(c, pid, q="10.1/a").json()["key"] == "lecun2015" and "10.1/a" in sync.room_text(key)
    # The key is taken in the meantime, in this file, then the work itself appears in another one.
    during_the_check(monkeypatch, lambda: sync.edit_text(key, lambda s: s + "@book{lecun2015a, title={Two}}\n"))
    assert cite(c, pid, q="10.1/b").json()["key"] == "lecun2015b"
    sync.room(other)
    during_the_check(monkeypatch, lambda: sync.edit_text(other, lambda s: "@article{mine, doi={10.1/c}}\n"))
    assert cite(c, pid, q="10.1/c").json() | {"version": ""} == {"key": "mine", "bib_path": "other.bib", "added": False, "version": ""}


def test_access_and_links_are_checked_again(c, pid, monkeypatch):
    before = b"@book{one, title={One}}\n"
    assert put_file(c, pid, "refs.bib", before).status_code == 200

    def execute(sql, *args):
        with db.tx() as con:
            con.execute(sql, args)

    during_the_check(monkeypatch, lambda: execute("INSERT INTO zotero_links(project_id,path,linked_by,library_type,library_id) VALUES (?,?,?,?,?)", pid, "refs.bib", "alice", "user", "1"))
    assert cite(c, pid).status_code == 409
    execute("DELETE FROM zotero_links")
    during_the_check(monkeypatch, lambda: execute("UPDATE projects SET archived=1 WHERE id=?", pid))
    assert cite(c, pid).status_code == 404
    assert disk(pid) == before


def test_steady_typing_in_a_slow_file_does_not_refuse_the_entry(c, pid, monkeypatch):
    assert put_file(c, pid, "refs.bib", b"@book{one, title={One}}\n").status_code == 200
    key = file_rooms.key(pid, "refs.bib")
    sync.room(key)
    during_the_check(monkeypatch, lambda: sync.edit_text(key, lambda s: s.replace("One", "One more")), times=99)
    assert cite(c, pid).json()["added"] is True
    assert sync.room_text(key).startswith("@book{one, title={One more more") and "@article{lecun2015," in sync.room_text(key)


def test_stray_text_between_entries_is_skipped():
    from backend.services import zotero_bib

    found = zotero_bib.parse("@ " * 200_000 + "note @book{a, title={A}} rest\n@book{b, title={B}}\r\nx@y @book{c, title={C}}")
    assert [e["key"] for e in found] == ["a", "b", "c"]


def test_an_entry_is_copied_into_the_file_of_the_document(c, pid):
    def copy_to(key: str, target: str = "refs.bib"):
        return c.post(f"/api/projects/{pid}/cite", json={"bib_path": target, "copy_from": "two.bib", "copy_key": key})

    assert put_file(c, pid, "refs.bib", b"@book{a, title={Fog}}\n").status_code == 200
    assert put_file(c, pid, "two.bib", b"@string{p = {X}}\n@book{a, title={Dew},\n  note={keep}}\n\n@book{b, title={Ice}}\n@book{m, publisher=p}\n").status_code == 200
    assert copy_to("b").json()["key"] == "b"
    assert copy_to("a").json()["key"] == "aa"  # another work has the key
    assert disk(pid) == b"@book{a, title={Fog}}\n\n@book{b, title={Ice}}\n\n@book{aa, title={Dew},\n  note={keep}}\n"
    assert copy_to("m").status_code == 409  # its @string stays behind
    assert copy_to("none").status_code == 404


def test_pasted_bibtex_adds_what_is_new(c, pid):
    def paste(text, path="refs.bib"):
        return c.post(f"/api/projects/{pid}/cite", json={"bibtex": text, "bib_path": path})
    one = "@article{hill2019,\n  title = {Green Roofs},\n  author = {Hill, Ann},\n  year = {2019},\n  doi = {10.1/x},\n}"
    first = paste(one + "\n\n@book{b, title={Two}, author={Lee, Cy}, year=2001}\n").json()
    assert (first["keys"], first["added"]) == (["hill2019", "b"], True)
    assert disk(pid).decode() == one + "\n\n@book{b, title={Two}, author={Lee, Cy}, year=2001}\n"
    again = paste("@misc{other, title={Green Roofs}, doi={10.1/X}}", "more.bib").json()
    assert (again["keys"], again["added"], again["bib_path"]) == (["hill2019"], False, "refs.bib")
    assert paste("@book{b, title={Three}, author={Kim, Bo}, year=2005}").json()["keys"] == ["ba"]
    before = disk(pid)
    assert [paste(x).json()["detail"]["code"] for x in ("@book{k, title={Lost}", "@string{a = {B}}\n@book{k, title=a}", "only words")] == ["bib_invalid", "bib_macros", "bib_invalid"]
    assert disk(pid) == before
