"""Agent tools over the real Streamable-HTTP protocol: paths, writes, edits, moves, trash, search."""
import asyncio
import base64
import json
import shutil

import pytest
from conftest import login, register_user

from backend import convert, db, deps, mcp_fs, pandoc, render, sync
from backend.services import cite_entry, cite_lookup, file_rooms, project_files


def _sse(text):
    for line in text.splitlines():
        if line.startswith("data: "):
            return json.loads(line[6:])
    raise AssertionError(f"no SSE payload in: {text[:500]!r}")


class Agent:
    def __init__(self, c, key):
        self.c, self.key, self.n = c, key, 0

    def raw(self, name, **args):
        self.n += 1
        r = self.c.post("/mcp", json={"jsonrpc": "2.0", "id": self.n, "method": "tools/call", "params": {"name": name, "arguments": args}},
                        headers={"Authorization": f"Bearer {self.key}", "Accept": "application/json, text/event-stream"})
        assert r.status_code == 200, r.text
        return _sse(r.text)["result"]

    def __call__(self, name, **args):
        res = self.raw(name, **args)
        assert not res.get("isError"), res
        if res.get("structuredContent"):
            return res["structuredContent"]
        return json.loads(res["content"][0]["text"])

    def fail(self, name, **args):
        res = self.raw(name, **args)
        assert res.get("isError"), res
        return json.loads(res["content"][0]["text"])


def make_agent(c, role="editor", mode="auto", name="claude"):
    r = c.post("/api/keys", json={"name": name, "role": role, "mode": mode})
    assert r.status_code == 200, r.text
    return Agent(c, r.json()["key"])


def project(c, title="Report"):
    r = c.post("/api/projects", json={"title": title})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def doc(c, pid, title, content="", folder=""):
    r = c.post(f"/api/projects/{pid}/docs", json={"title": title, "content": content, "folder": folder})
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.fixture()
def solo(c):
    register_user(c, "alice")
    pid = project(c)
    return c, pid, make_agent(c)


def test_ls_paths_and_depth(solo):
    c, pid, a = solo
    doc(c, pid, "Intro", "= Intro")
    doc(c, pid, "Q1", "= Q1", folder="Berichte")
    root = a("ls")
    assert {"path": "/Report", "kind": "project", "role": "editor"} in root["entries"]
    top = {e["path"]: e["kind"] for e in a("ls", path="/Report")["entries"]}
    assert top["/Report/Intro"] == "doc" and top["/Report/Berichte"] == "folder" and top["/Report/.proposals"] == "proposals"
    deep = {e["path"] for e in a("ls", path="/Report", depth=0)["entries"]}
    assert "/Report/Berichte/Q1" in deep
    assert {e["path"] for e in a("ls", path="/Report/Berichte")["entries"]} == {"/Report/Berichte/Q1"}


def test_document_is_its_title_and_typ_suffix_is_accepted(solo):
    c, pid, a = solo
    doc(c, pid, "Intro", "line1\nline2\n")
    r = a("read", path="/Report/Intro.typ")
    assert r["path"] == "/Report/Intro" and r["content"] == "line1\nline2\n" and r["total_lines"] == 2
    assert a("read", path="/Report/intro", limit=1)["content"] == "line1"
    assert a.fail("read", path="/Report/Nope")["code"] == "not_found"


def test_write_creates_everything_and_needs_base_version_to_overwrite(solo):
    c, pid, a = solo
    assert a("write", path="/Brand New")["created"]
    assert a("write", path="/Brand New/Notes", content="hello")["created"]
    assert a("write", path="/Brand New/Berichte/", content="")["created"]
    assert a("write", path="/Report/Berichte/Q2", content="= Q2")["path"] == "/Report/Berichte/Q2"
    pic = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 64).decode()
    assert a("write", path="/Report/Berichte/img/logo.png", content_base64=pic)["created"]
    assert a("write", path="/Report/style.typ", content="#let c = red")["created"]
    assert a("write", path="/.templates/memo.typ", content="= Memo")["created"]
    listing = {e["path"]: e["kind"] for e in a("ls", path="/Report", depth=0)["entries"]}
    assert listing["/Report/Berichte/img/logo.png"] == "file" and listing["/Report/style.typ"] == "file"
    assert listing["/Report/Berichte/Q2"] == "doc"
    assert a("read", path="/.templates/memo.typ")["content"] == "= Memo"
    img = a.raw("read", path="/Report/Berichte/img/logo.png")
    assert any(x["type"] == "image" for x in img["content"])
    got = a("read", path="/Report/Berichte/Q2")
    stale = a.fail("write", path="/Report/Berichte/Q2", content="= Q2b")
    assert stale["code"] == "stale_version" and stale["version"] == got["version"]
    assert a("write", path="/Report/Berichte/Q2", content="= Q2b", base_version=got["version"])["version"]
    assert a("read", path="/Report/Berichte/Q2")["content"] == "= Q2b"
    assert a("write", path="/Report/Berichte/Q2", content="= forced", force=True)["version"]
    style = a("read", path="/Report/style.typ")
    assert a.fail("write", path="/Report/style.typ", content="x")["code"] == "stale_version"
    assert a("write", path="/Report/style.typ", content="#let c = blue", base_version=style["version"])["version"] != style["version"]
    assert a("edit", path="/Report/style.typ", edits=[{"old": "blue", "new": "green"}])["replaced"] == 1
    assert a("read", path="/Report/style.typ")["content"] == "#let c = green"


def test_a_file_next_to_a_document_wins_its_typ_name(solo):
    c, pid, a = solo
    doc(c, pid, "Intro", "= Doc\n")
    assert a("read", path="/Report/Intro.typ")["kind"] == "doc"
    assert c.put(f"/api/projects/{pid}/files/Intro.typ", content=b"= File\n").status_code == 200
    assert a("read", path="/Report/Intro.typ")["kind"] == "file" and a("read", path="/Report/Intro")["content"] == "= Doc\n"


def test_edit_atomic_errors_and_changed_since(solo):
    c, pid, a = solo
    doc(c, pid, "Plan", "alpha\nbeta\nalpha\ngamma\n")
    v = a("read", path="/Report/Plan")["version"]
    amb = a.fail("edit", path="/Report/Plan", edits=[{"old": "alpha", "new": "A"}])
    assert amb["code"] == "anchor_ambiguous" and [x["line"] for x in amb["candidates"]] == [1, 3]
    gone = a.fail("edit", path="/Report/Plan", edits=[{"old": "betta", "new": "B"}])
    assert gone["code"] == "anchor_gone" and gone["closest"]["line"] == 2
    ok = a("edit", path="/Report/Plan", base_version=v, edits=[{"old": "alpha", "new": "A", "all": True}, {"old": "gamma", "new": "G"}])
    assert ok["replaced"] == 3
    assert a("read", path="/Report/Plan")["content"] == "A\nbeta\nA\nG\n"
    again = a("edit", path="/Report/Plan", base_version=v, edits=[{"old": "beta", "new": "b"}])
    assert again["changed_since"] is True


def test_edit_keeps_concurrent_typing_in_the_live_room(solo):
    c, pid, a = solo
    did = doc(c, pid, "Live", "one\ntwo\nthree\n")
    room = sync.room(did)
    from pycrdt import Text
    text = room.doc.get("typst", type=Text)
    with room.doc.transaction():  # a person types at the end while the agent edits line 1
        text.insert(len(b"one\ntwo\nthree\n"), "typed by human\n")
    a("edit", path="/Report/Live", edits=[{"old": "one", "new": "ONE"}])
    assert str(room.doc.get("typst", type=Text)) == "ONE\ntwo\nthree\ntyped by human\n"
    assert a("read", path="/Report/Live")["live"] is True
    sync.persist(did)
    con = __import__("backend.db", fromlist=["db"]).connect()
    try:
        assert con.execute("SELECT content FROM docs WHERE id=?", (did,)).fetchone()[0].startswith("ONE\n")
    finally:
        con.close()


def test_move_rename_references_and_trash_restore(solo):
    c, pid, a = solo
    doc(c, pid, "Main", '#include "part.typ"\n#image("pic.png")\n')
    a("write", path="/Report/part.typ", content="part")
    a("write", path="/Report/lib.typ", content="lib")
    moved = a("move", path="/Report/part.typ", to="/Report/sections/part2.typ")
    assert moved["updated_references"] == 1
    assert a("read", path="/Report/Main")["content"] == '#include "sections/part2.typ"\n#image("pic.png")\n'
    assert a("move", path="/Report/sections/part2.typ", to="/Report/other/")["path"] == "/Report/other/part2.typ"  # a folder keeps the name
    assert a("read", path="/Report/Main")["content"].startswith('#include "other/part2.typ"')
    a("move", path="/Report/Main", to="/Report/Archiv/Final")
    assert a("read", path="/Report/Archiv/Final")["path"] == "/Report/Archiv/Final"
    a("move", path="/Report/Archiv/", to="/Report/Old/")
    assert a("read", path="/Report/Old/Final")["path"] == "/Report/Old/Final"
    assert a.fail("move", path="/Report/Old/Final", to="/Elsewhere/X")["code"] == "not_found"
    a("delete", path="/Report/Old/Final")
    assert a.fail("read", path="/Report/Old/Final")["code"] == "not_found"
    trash = [e for e in a("ls", path="/.trash")["entries"] if e["name"] == "Final"]
    assert trash
    a("move", path=trash[0]["path"], to="/")
    assert a("read", path="/Report/Old/Final")["content"].startswith("#include")
    a("delete", path="/Report/lib.typ")
    gone = [e for e in a("ls", path="/.trash")["entries"] if e["name"] == "lib.typ"]
    assert gone and gone[0]["kind"] == "file"
    a("move", path=gone[0]["path"], to="/")
    assert a("read", path="/Report/lib.typ")["content"] == "lib"
    assert a("move", path="/Report", to="/Renamed")["path"] == "/Renamed"


def test_copy_from_and_search(solo):
    c, pid, a = solo
    doc(c, pid, "Src", "needle in a haystack\nsecond\n")
    a("write", path="/Report/data/needles.csv", content="a,b\n1,needle\n")
    a("write", path="/Report/Copy", copy_from="/Report/Src")
    assert a("read", path="/Report/Copy")["content"].startswith("needle")
    hits = a("search", query="needle")["hits"]
    paths = {h["path"]: h for h in hits}
    assert paths["/Report/Src"]["line"] == 1 and "needle" in paths["/Report/Src"]["snippet"]
    assert paths["/Report/data/needles.csv"]["kind"] == "file" and paths["/Report/data/needles.csv"]["line"] == 2
    assert {h["path"] for h in a("search", query="needle", path="/Report/data")["hits"]} == {"/Report/data/needles.csv"}
    assert a.fail("search", query="n")["code"] == "bad_request"


@pytest.mark.skipif(not shutil.which("typst"), reason="typst CLI missing")
def test_render_check_and_pages(solo):
    c, pid, a = solo
    doc(c, pid, "Good", "= Hi\n#lorem(30)\n")
    doc(c, pid, "Bad", "#let x = \n= oops #undefined\n", folder="Kapitel")
    ok = a("render", path="/Report/Good")
    assert ok["ok"] and ok["pages"] == 1
    bad = a.fail("render", path="/Report/Kapitel/Bad")
    assert bad["code"] == "compile_error" and bad["diagnostics"][0]["file"] == "/Report/Kapitel/Bad" and bad["diagnostics"][0]["line"]
    shots = a.raw("render", path="/Report/Good", pages="1")
    assert any(x["type"] == "image" for x in shots["content"])


@pytest.mark.skipif(not shutil.which("typst"), reason="typst CLI missing")
def test_render_resolves_paths_from_the_document_folder(solo):
    c, pid, a = solo
    doc(c, pid, "Main", '#include "part.typ"\n#include "../shared/style.typ"\n', folder="Chapters")
    a("write", path="/Report/Chapters/part.typ", content="= Part\n")
    a("write", path="/Report/shared/style.typ", content="#undefined_thing\n")
    out = a("read", path="/Report/Chapters/Main", outline=True)["outline"]["imports"]
    assert [i["resolves_to"] for i in out] == ["/Report/Chapters/part.typ", "/Report/shared/style.typ"]
    bad = a.fail("render", path="/Report/Chapters/Main")
    assert bad["diagnostics"][0]["file"] == "/Report/shared/style.typ"
    a("write", path="/Report/shared/style.typ", content="#let x = 1\n", force=True)
    assert a("render", path="/Report/Chapters/Main")["ok"]


def test_export_and_upload_links(solo):
    c, pid, a = solo
    doc(c, pid, "Notes", "text\n")
    a("write", path="/Report/data.bin", content_base64=base64.b64encode(b"\x00\x01\x02").decode())
    assert "content_base64" not in a("export", path="/Report/data.bin")
    exp = a("export", path="/Report/data.bin", inline=True)
    assert base64.b64decode(exp["content_base64"]) == b"\x00\x01\x02"
    got = c.get(exp["url"].replace("http://testserver", ""))
    assert got.status_code == 200 and got.content == b"\x00\x01\x02"
    up = a("upload", path="/Report/big.bin")
    r = c.put(up["url"].replace("http://testserver", ""), content=b"x" * 1000)
    assert r.status_code == 200, r.text
    assert c.put(up["url"].replace("http://testserver", ""), content=b"y").status_code == 404  # one use
    assert {e["path"]: e for e in a("ls", path="/Report")["entries"]}["/Report/big.bin"]["size"] == 1000
    assert c.get("/api/transfer/nonsense").status_code == 404


def test_reviewer_key_cannot_write_directly_and_bearer_is_required(c):
    register_user(c, "alice")
    project(c)
    rev = make_agent(c, role="reviewer", name="rev")
    assert rev("write", path="/Report/Doc", content="x")["proposal"].startswith("sp_")  # a reviewer key proposes, never writes
    assert not [e for e in rev("ls", path="/Report")["entries"] if e["path"] == "/Report/Doc"]
    c.post("/api/logout")
    bad = Agent(c, "tpe_deadbeef_deadbeefdeadbeefdeadbeef")
    assert bad.fail("ls")["code"] == "unauthorized"
    login(c, "alice")


def test_text_file_and_document_convert_into_each_other(solo):
    c, pid, a = solo
    doc(c, pid, "Main", '#include "chapter.typ"\n')
    a("write", path="/Report/chapter.typ", content='= Chapter\n#image("img/a.png")\n')
    a("write", path="/Report/img/a.png", content_base64=base64.b64encode(b"x").decode())
    made = a("move", path="/Report/chapter.typ", to="/Report/Kapitel/Chapter")
    assert made["converted"] == "file to document" and made["broken_references"] == ["/Report/Main"]
    assert a("read", path="/Report/Kapitel/Chapter")["content"] == '= Chapter\n#image("../img/a.png")\n'  # still reaches /img/a.png
    assert a.fail("read", path="/Report/chapter.typ")["code"] == "not_found"
    back = a("move", path="/Report/Kapitel/Chapter", to="/Report/chapter.typ")
    assert back["converted"] == "document to file"
    assert a("read", path="/Report/chapter.typ")["content"] == '= Chapter\n#image("img/a.png")\n'
    assert a.fail("read", path="/Report/Kapitel/Chapter")["code"] == "not_found"
    doc(c, pid, "Layout", "#let x = 1\n")
    assert a("move", path="/Report/Layout", to="/Report/Layout.typ")["converted"] == "document to file"  # in place
    assert a("read", path="/Report/Layout.typ")["kind"] == "file"
    doc(c, pid, "Summary.typ", "= Summary\n")
    assert a("move", path="/Report/Summary.typ", to="/Report/Summary.typ")["path"] == "/Report/Summary.typ"
    assert a("read", path="/Report/Summary.typ")["kind"] == "file"


def test_only_typ_files_and_documents_convert(solo):
    c, pid, a = solo
    doc(c, pid, "Main", "= M\n")
    a("write", path="/Report/data.csv", content="a,b\n")
    assert a.fail("move", path="/Report/data.csv", to="/Report/Data")["code"] == "bad_path"
    assert a.fail("move", path="/Report/data.csv", to="/Report/data.typ")["code"] == "bad_path"
    assert a.fail("write", path="/Report/data.typ", copy_from="/Report/data.csv")["code"] == "bad_path"
    assert a.fail("move", path="/Report/Main", to="/Report/Main.csv")["code"] == "bad_path"
    assert c.post(f"/api/projects/{pid}/convert", json={"path": "data.csv"}).status_code == 400
    assert c.put(f"/api/projects/{pid}/files/README", content=b"hi").status_code == 200
    assert a("move", path="/Report/README", to="/Report/LICENSE")["path"] == "/Report/LICENSE"
    assert a("move", path="/Report/LICENSE", to="/Report/docs/")["path"] == "/Report/docs/LICENSE"


def test_conversions_keep_the_folder(solo):
    c, pid, a = solo
    did = doc(c, pid, "Layout", "#let x = 1\n", folder="Archiv")
    r = c.post(f"/api/projects/{pid}/convert", json={"doc_id": did})
    assert r.status_code == 200 and r.json()["path"] == "Archiv/Layout.typ"
    entries = {e["path"]: e["kind"] for e in a("ls", path="/Report", depth=0)["entries"]}
    assert entries["/Report/Archiv/Layout.typ"] == "file"
    assert a("ls", path="/Report/Archiv")["path"] == "/Report/Archiv"
    r = c.post(f"/api/projects/{pid}/convert", json={"path": "Archiv/Layout.typ"})
    assert r.status_code == 200
    assert a("read", path="/Report/Archiv/Layout")["content"] == "#let x = 1\n"


def test_paths_are_returned_as_stored_and_junk_is_refused(solo):
    c, pid, a = solo
    made = a("write", path="/Report/Über uns/Größe", content="x")
    assert a("read", path=made["path"])["content"] == "x"  # the echoed path is the one that works
    a("write", path="/Report/Doc", content="d")
    pic = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()
    assert a("write", path="/Report/ü bild.png", content_base64=pic)["path"] == "/Report/ü bild.png"
    assert a.fail("write", path="/Report/x/__doc__.typ", content="x")["code"] == "bad_request"
    assert a.fail("delete", path="/Report/Nowhere/")["code"] == "not_found"
    assert a.fail("read", path="/Report/Doc", limit=-1)["code"] == "bad_request"
    assert a.fail("read", path="/Report/../Doc")["code"] == "bad_path"
    assert a.fail("write", path="/Report/Doc", content="y")["message"].startswith("base_version is missing")


def test_comment_validates_anchors_and_search_finds_file_names(solo):
    c, pid, a = solo
    doc(c, pid, "Notes", "alpha\nbeta\n")
    assert a.fail("comment", path="/Report/Notes", text="x", quote="nope")["code"] == "bad_request"
    assert a.fail("comment", path="/Report/Notes", text="x", line=99)["code"] == "bad_request"
    cid = a("comment", path="/Report/Notes", text="ok", line=2)["id"]
    assert a.fail("comment", path="/Report/Notes", text="edit?", id=cid, line=1)["code"] == "bad_request"
    a("comment", path="/Report/Notes", text="edited", id=cid)
    assert [t["text"] for t in a("read", path="/Report/Notes")["comments"]] == ["edited"]
    a("write", path="/Report/lib/helper.typ", content="#let h = 1")
    assert {"path": "/Report/lib/helper.typ", "kind": "file", "count": 0, "line": 0, "snippet": ""} in a("search", query="helper")["hits"]
    assert a.fail("search", query="helper", kind="bogus")["code"] == "bad_request"
    assert a.fail("search", query="helper", path="/Nope")["code"] == "not_found"


def test_deleting_a_folder_trashes_documents_and_files_below(solo):
    c, pid, a = solo
    doc(c, pid, "Part", "p", folder="Old")
    a("write", path="/Report/Old/img/a.png", content_base64=base64.b64encode(b"x").decode())
    a("delete", path="/Report/Old/")
    assert a.fail("read", path="/Report/Old/Part")["code"] == "not_found"
    assert a.fail("read", path="/Report/Old/img/a.png")["code"] == "not_found"
    assert {e["name"] for e in a("ls", path="/.trash")["entries"]} >= {"Part", "Old/img/a.png"}


def test_a_file_edit_leaves_the_event_loop_free_and_survives_a_save_in_between(c, monkeypatch):
    register_user(c, "alice")
    a = make_agent(c)
    pid = project(c)
    a("write", path="/Report/a.typ", content="eins\nzwei\ndrei\n")
    key = file_rooms.key(pid, "a.typ")
    r = sync.room(key, pin=True)
    real, loops, saves = mcp_fs.apply_edits, [], []

    def slow(old, edits):
        try:
            loops.append(asyncio.get_running_loop())
        except RuntimeError:
            pass
        if len(saves) < 2:  # somebody types while the edit is computed, and the editor saves
            saves.append(old)
            sync.edit_text(key, lambda t: t.replace("eins", "eins x", 1))
            sync.persist(key)
        return real(old, edits)

    try:
        sync.edit_text(key, lambda t: "neu " + t)  # typed, not saved yet
        monkeypatch.setattr(mcp_fs, "apply_edits", slow)
        a("edit", path="/Report/a.typ", edits=[{"old": "drei", "new": "3"}])
        assert not loops and len(saves) == 2
        assert project_files.read(pid, "a.typ").decode() == "neu eins x x\nzwei\n3\n"
        a.fail("edit", path="/Report/a.typ", edits=[{"old": "gibt es nicht", "new": "3"}])
        a.fail("write", path="/Report/a.typ", content="x", base_version="alt")
        a("write", path="/Report/a.typ", content="ganz neu\n", force=True)
        assert project_files.read(pid, "a.typ") == b"ganz neu\n"
    finally:
        sync._unpin(r)


def test_outline_alone_for_documents_and_typ_files(solo):
    c, pid, a = solo
    text = "= Start <start>\n#let x = 1\nLong text\n== Part\n"
    doc(c, pid, "Main", text)
    a("write", path="/Report/Chapters/one.typ", content=text + '#image("a.png")\n')
    for path in ("/Report/Main", "/Report/Chapters/one.typ"):
        got = a("read", path=path, outline="only")
        assert "content" not in got and got["version"] and got["total_lines"] >= 4
        assert [(h["line"], h["level"], h["text"]) for h in got["outline"]["headings"]] == [(1, 1, "Start"), (4, 2, "Part")]
        assert got["outline"]["labels"] == [{"line": 1, "label": "start"}]
        assert a("read", path=path, outline=True, offset=3, limit=1)["content"] == "Long text"


def test_search_lists_every_matching_line(solo):
    c, pid, a = solo
    doc(c, pid, "Main", "one needle\n\nother\nTwo Needles needle\n" + "x" * 500 + " needle end\n")
    a("write", path="/Report/many.typ", content="needle\n" * 300)
    hits = {h["path"]: h for h in a("search", query="needle")["hits"]}
    main = hits["/Report/Main"]
    assert (main["line"], main["snippet"]) == (1, "one needle")
    assert [m["line"] for m in main["more"]] == [4, 5]
    assert "needle end" in main["more"][1]["snippet"] and len(main["more"][1]["snippet"]) < 170  # the part of a long line that matches
    assert len(hits["/Report/many.typ"]["more"]) == mcp_fs.LINES_PER_FILE
    assert len(a("search", query="needle", path="/Report/many.typ")["hits"][0]["more"]) == mcp_fs.LINES_MAX


def test_failed_edits_name_the_line_in_a_short_answer(solo):
    c, pid, a = solo
    long = "The first sentence of a paragraph is here. " * 40 + "The harvest was poor in that year, as the letters show. " + "More text follows after it. " * 40
    doc(c, pid, "Main", f"= Title\n\n{long}\n\nEnd\n{long}\n")
    typo = a.fail("edit", path="/Report/Main", edits=[{"old": "The harvest was por in that year, as the leters show.", "new": "x"}])
    assert typo["closest"]["line"] == 3 and "The harvest was poor in that year, as the letters show." in typo["closest"]["text"]
    second = a.fail("edit", path="/Report/Main", edits=[{"old": "= Title\n\nEnde", "new": "x"}])
    assert second["closest"] == {"line": 5, "text": "End"}  # the quoted line that is wrong, not the first one
    twice = a.fail("edit", path="/Report/Main", edits=[{"old": "The harvest was poor", "new": "x"}])
    assert [m["line"] for m in twice["candidates"]] == [3, 6] and all("The harvest was poor" in m["context"] for m in twice["candidates"])
    assert len(json.dumps(twice)) < 2000


@pytest.mark.skipif(not shutil.which("typst"), reason="needs the Typst CLI")
def test_edit_can_compile_a_document_afterwards(solo):
    c, pid, a = solo
    doc(c, pid, "Main", '#include "part.typ"\n')
    a("write", path="/Report/part.typ", content="Hello\n")
    ok = a("edit", path="/Report/part.typ", edits=[{"old": "Hello", "new": "Hi"}], check="/Report/Main")
    assert ok["replaced"] == 1 and ok["check"]["ok"] and ok["check"]["pages"] == 1
    bad = a("edit", path="/Report/part.typ", edits=[{"old": "Hi", "new": "#nope"}], check="/Report/Main")
    assert bad["replaced"] == 1 and not bad["check"]["ok"] and bad["check"]["diagnostics"][0]["file"] == "/Report/part.typ"
    assert a("edit", path="/Report/part.typ", edits=[{"old": "#nope", "new": "Hi"}], check="/Report/Gone")["check"]["code"] == "not_found"
    rev = make_agent(c, role="reviewer", name="rev")
    proposed = rev("edit", path="/Report/part.typ", edits=[{"old": "Hi", "new": "#nope"}], check="/Report/Main")
    assert proposed["proposal"] and not proposed["check"]["ok"]  # compiled as the proposal has it
    assert a("render", path="/Report/Main")["ok"]


def test_import_makes_a_project_from_a_local_file(solo, monkeypatch):
    c, pid, a = solo
    asked = []

    def convert_file(kind, data, info):
        asked.append((kind, data))
        return {"text": "= Thesis", "images": [], "bibliography": "", "issues": {"comment": 2}}
    monkeypatch.setattr(pandoc, "command", lambda: ["pandoc"])
    monkeypatch.setattr(convert, "convert", convert_file)
    monkeypatch.setattr(render, "TYPST_SOCKET", None)
    monkeypatch.setattr(render, "check_source", lambda text, files: {"pages": 1})
    url = a("upload", path="/Thesis", convert="docx")["url"].replace("http://testserver", "")
    done = c.put(url, content=b"PK word").json()
    assert asked == [("docx", b"PK word")] and done["project"] == "/Thesis" and done["issues"] == [{"code": "comment", "count": 2}]
    assert a("read", path=done["document"])["content"] == "= Thesis"
    assert c.put(url, content=b"PK word").status_code == 404
    url = a("upload", path="/Report 2", convert="odt")["url"].replace("http://testserver", "")
    assert c.put(url, content=b"PK odt").json()["project"] == "/Report 2" and asked[1] == ("odt", b"PK odt")
    assert a.fail("upload", path="/Report", convert="docx")["code"] == "bad_path"
    assert make_agent(c, role="reviewer", name="rev").fail("upload", path="/New", convert="docx")["code"] == "forbidden"


@pytest.mark.parametrize("end", ["revoked", "expired"])
def test_transfer_links_end_with_their_key(solo, end):
    c, pid, a = solo
    a("write", path="/Report/data.txt", content="secret\n")
    b = make_agent(c, name="other")
    kept = b("upload", path="/Report/kept.bin")["url"].replace("http://testserver", "")
    links = {"get": a("export", path="/Report/data.txt")["url"], "put": a("upload", path="/Report/late.bin")["url"],
             "pdf": a("source_edit", project="/Report", action="upload_pdf", title="Late")["url"]}
    links = {k: u.replace("http://testserver", "") for k, u in links.items()}
    kid = next(k["id"] for k in c.get("/api/keys").json()["keys"] if k["name"] == "claude")
    if end == "revoked":
        assert c.delete(f"/api/keys/{kid}").status_code == 200
    else:
        with db.tx() as con:
            con.execute("UPDATE api_keys SET expires_at='2000-01-01T00:00:00' WHERE id=?", (kid,))
    got = {"get": c.get(links["get"]), "put": c.put(links["put"], content=b"x"), "pdf": c.put(links["pdf"], content=b"%PDF-1.4\n")}
    assert {k: r.status_code for k, r in got.items()} == {"get": 404, "put": 404, "pdf": 404}
    assert "/Report/late.bin" not in {e["path"] for e in b("ls", path="/Report")["entries"]}
    assert c.put(kept, content=b"x").status_code == 200  # the other key's link still works


def test_a_link_does_not_pass_to_the_next_user_of_a_name(solo):
    c, pid, a = solo
    a("write", path="/Report/data.txt", content="secret\n")
    link = a("export", path="/Report/data.txt")["url"].replace("http://testserver", "")
    assert c.post("/api/me/name", json={"name": "carol", "password": "pass1234"}).status_code == 200
    c.post("/api/logout")
    register_user(c, "alice")
    assert c.get(link).status_code == 404


def _stored():
    with db.tx() as con:
        return [con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("projects", "docs", "sources", "project_files")], [p for p in deps.FILES_DIR.rglob("*") if p.is_file()]


REVOKE, BLOCK = "UPDATE api_keys SET revoked=1", "UPDATE users SET blocked_at='2027-01-01T00:00:00'"


def _end(how):
    with db.tx() as con:
        con.execute(how)


@pytest.mark.parametrize(("kind", "how"), [("file", REVOKE), ("pdf", REVOKE), ("import", REVOKE), ("file", BLOCK)],
                         ids=["file", "pdf", "import", "blocked"])
def test_upload_is_refused_when_the_key_ends_while_the_body_arrives(solo, monkeypatch, kind, how):
    c, pid, a = solo
    monkeypatch.setattr(pandoc, "command", lambda: ["pandoc"])
    url = {"file": lambda: a("upload", path="/Report/late.bin"), "import": lambda: a("upload", path="/Late", convert="md"),
           "pdf": lambda: a("source_edit", project="/Report", action="upload_pdf", title="Late")}[kind]()["url"]
    before = _stored()

    def body():
        yield b"%PDF-1.4\n"
        _end(how)
        yield b"rest"

    assert c.put(url.replace("http://testserver", ""), content=body()).status_code == 404
    assert _stored() == before


@pytest.mark.parametrize("kind", ["pdf", "import"])
def test_upload_is_refused_when_the_key_ends_while_it_is_processed(solo, monkeypatch, kind):
    c, pid, a = solo

    def convert_file(kind, data, info):
        _end(REVOKE)
        return {"text": "= Late", "images": [], "bibliography": "", "issues": {}}

    async def lookup(q):
        _end(REVOKE)
        return cite_entry.from_title("Late")
    monkeypatch.setattr(pandoc, "command", lambda: ["pandoc"])
    monkeypatch.setattr(convert, "convert", convert_file)
    monkeypatch.setattr(render, "TYPST_SOCKET", None)
    monkeypatch.setattr(render, "check_source", lambda text, files: {"pages": 1})
    monkeypatch.setattr(cite_lookup, "lookup", lookup)
    url = {"import": lambda: a("upload", path="/Late", convert="md"),
           "pdf": lambda: a("source_edit", project="/Report", action="upload_pdf", query="10.1/late")}[kind]()["url"]
    before = _stored()
    assert c.put(url.replace("http://testserver", ""), content=b"%PDF-1.4\n").status_code == 404
    with db.tx() as con:
        assert con.execute("SELECT COUNT(*) FROM api_keys WHERE revoked=0").fetchone()[0] == 0  # it did get that far
    assert _stored() == before  # also no .bib entry without its PDF
