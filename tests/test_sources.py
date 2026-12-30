"""PDFs of a project's sources and the highlights in them: storage, rights, clean-up, and the guarded free download."""
from __future__ import annotations

import asyncio
import json
import os
import socket
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import login, make_doc, project_of, register_user
from fastapi import HTTPException

from backend import db, deps
from backend.services import cite_lookup, project_files, quota, source_fetch, source_text, sources, zotero_bib

PDF = b"%PDF-1.4\n" + b"x" * 3000


def setup_project(c, owner: str, *members: tuple[str, str]) -> str:
    for name, _ in members:
        register_user(c, name)
    register_user(c, owner)
    pid = project_of(c, make_doc(c))
    for name, role in members:
        assert c.post(f"/api/projects/{pid}/members", json={"username": name, "role": role}).status_code == 200
    return pid


def put(c, pid: str, key: str = "a2020", data: bytes = PDF, **params: str) -> httpx.Response:
    return c.put(f"/api/projects/{pid}/source-pdfs", params={"key": key, **params}, content=data)


def drop(c, pid: str, source_id: str = "", **entry: str) -> str:
    r = c.post(f"/api/projects/{pid}/source-pdfs/remove", json={"source_id": source_id, "name": "Roofs", **entry})
    assert r.status_code == 200, r.text
    return r.json()["trash_id"]


def files(pid: str) -> list[str]:
    return sorted(p.name for p in (deps.get_files_dir() / pid / sources.FOLDER).glob("*"))


def test_upload_read_replace_and_remove(c):
    pid = setup_project(c, "own1")
    before = quota.user_bytes("own1")
    r = put(c, pid, doi="10.1000/a", title="A <b>paper</b>")
    assert r.status_code == 200, r.text
    source = r.json()
    assert quota.user_bytes("own1") - before == len(PDF)
    got = c.get(f"/api/projects/{pid}/source-pdfs/{source['id']}/pdf")
    assert got.content == PDF
    assert got.headers["content-type"] == "application/pdf" and got.headers["x-content-type-options"] == "nosniff"
    assert got.headers["content-disposition"].startswith("attachment")
    part = c.get(f"/api/projects/{pid}/source-pdfs/{source['id']}/pdf", headers={"Range": "bytes=0-4"})
    assert (part.status_code, part.content) == (206, b"%PDF-")
    # Never a project file: not in the list, the ZIP, or reachable by path.
    assert c.get(f"/api/projects/{pid}/files").json()["files"] == []
    assert c.get(f"/api/projects/{pid}/files/.sources/{files(pid)[0]}").status_code in (400, 404)

    assert put(c, pid, doi="10.1000/other").json()["detail"]["code"] == "key_taken"  # another work under the same key
    again = put(c, pid, doi="10.1000/A", data=PDF + b"more").json()
    assert again["id"] == source["id"] and again["version"] != source["version"]
    listed = c.get(f"/api/projects/{pid}/source-pdfs").json()
    assert [(s["key"], s["size"]) for s in listed["sources"]] == [("a2020", len(PDF) + 4)]
    assert len(files(pid)) == 1
    drop(c, pid, source["id"])
    assert len(files(pid)) == 1 and quota.user_bytes("own1") > before  # in the trash
    assert c.delete("/api/trash").status_code == 200
    assert files(pid) == [] and quota.user_bytes("own1") == before


def test_replace_names_the_pdf_whatever_its_key(c):
    pid = setup_project(c, "own1b")
    url = f"/api/projects/{pid}/source-pdfs"
    old, loose, other = (put(c, pid, key=key).json()["id"] for key in ("old1", "", "other"))
    new = put(c, pid, key="new1", source_id=old, data=PDF + b"2").json()
    assert (new["id"], new["key"], new["size"]) == (old, "new1", len(PDF) + 1)
    assert put(c, pid, key="", source_id=loose).json()["id"] == loose
    assert put(c, pid, key="other", source_id=old).status_code == 409
    assert put(c, pid, key="z", source_id="s_none").status_code == 404
    listed = c.get(url).json()["sources"]
    assert {s["id"] for s in listed} == {old, loose, other} and len(files(pid)) == 3


def test_only_pdfs_up_to_the_limit_and_quota(c, monkeypatch):
    pid = setup_project(c, "own2")
    r = put(c, pid, data=b"<html>%PDF" + b" " * 2000)
    assert (r.status_code, r.json()["detail"]["code"]) == (400, "not_pdf")
    monkeypatch.setattr(sources, "max_bytes", lambda: 2000)
    assert put(c, pid).json()["detail"]["code"] == "too_large"
    monkeypatch.setattr(sources, "max_bytes", lambda: 10_000)
    monkeypatch.setattr(quota, "quota_cap", lambda: 1000)
    assert put(c, pid).status_code == 413
    assert files(pid) == [] and c.get(f"/api/projects/{pid}/source-pdfs").json()["sources"] == []


def test_large_upload_passes_the_request_guard_only_here(c):
    pid = setup_project(c, "own3")
    headers = {"content-length": str(40 * 1024 * 1024)}
    assert c.put(f"/api/projects/{pid}/files/a.png", content=b"x", headers=headers).status_code == 413
    assert c.put(f"/api/projects/{pid}/source-pdfs", params={"key": "k"}, content=PDF, headers=headers).status_code != 413
    assert c.put(f"/api/projects/{pid}/source-pdfs", content=PDF, headers={"content-length": str(60 * 1024 * 1024)}).status_code == 413


def test_rights_follow_the_project(c):
    pid = setup_project(c, "own4", ("ed4", "editor"), ("rev4", "reviewer"), ("out4", "reviewer"))
    assert c.delete(f"/api/projects/{pid}/members/out4").status_code == 200
    sid = put(c, pid).json()["id"]
    url = f"/api/projects/{pid}/source-pdfs"
    login(c, "ed4")
    assert put(c, pid, key="b").status_code == 200
    login(c, "rev4")
    assert c.get(f"{url}/{sid}/pdf").status_code == 200
    assert put(c, pid, key="c").status_code == 403
    assert c.post(f"{url}/remove", json={"source_id": sid, "name": "x"}).status_code == 403
    assert c.patch(f"{url}/{sid}", json={"key": "z"}).status_code == 403
    assert c.post(f"{url}/fetch", json={"q": "10.1000/a", "key": "z"}).status_code == 403
    login(c, "out4")
    for r in (c.get(url), c.get(f"{url}/{sid}/pdf"), put(c, pid)):
        assert r.status_code == 404


def test_a_source_gets_another_title_in_its_bib_file(c):
    pid = setup_project(c, "own4b", ("ed4b", "editor"), ("rev4b", "reviewer"))
    url, bib = f"/api/projects/{pid}/source-pdfs/names", f"/api/projects/{pid}/files/refs.bib"
    text = "@article{a,\n  title = {One},\n}\n@book{b, year={2002}}\n"
    assert c.put(bib, content=text.encode()).status_code == 200
    login(c, "ed4b")
    assert c.put(url, json={"path": "refs.bib", "key": "a", "name": " Rain & {more} "}).status_code == 200
    assert c.get(bib).text == text.replace("{One}", "{Rain \\& more}")
    assert c.put(url, json={"path": "refs.bib", "key": "b", "name": "Handbook"}).status_code == 200
    assert "@book{b, title = {Handbook}, year={2002}}" in c.get(bib).text
    assert c.put(url, json={"path": "refs.bib", "key": "a", "name": ""}).status_code == 400
    assert c.put(url, json={"path": "refs.bib", "key": "none", "name": "x"}).status_code == 404
    assert c.put(url, json={"path": "other.bib", "key": "a", "name": "x"}).status_code == 404
    login(c, "rev4b")
    assert c.put(url, json={"path": "refs.bib", "key": "a", "name": "x"}).status_code == 403


def test_a_field_changes_in_one_bib_file(c):
    pid = setup_project(c, "own4e", ("rev4e", "reviewer"))
    url, bib = f"/api/projects/{pid}/source-pdfs/fields", f"/api/projects/{pid}/files/refs.bib"
    assert c.put(bib, content=b"@misc{a,\n  title = {One},\n  date = {2001},\n}\n").status_code == 200

    def put(**body):
        return c.put(url, json={"path": "refs.bib", "key": "a", **body}).status_code

    assert put(names=["year", "date"], value="2002") == 200  # under the name the entry has for it
    assert put(names=["Box"], value="{B} \\& 7") == 200
    assert put(type="book") == 200
    text = c.get(bib).text
    assert text.startswith("@book{a,") and "date = {2002}" in text and "Box = {{B} \\& 7}" in text and "title = {One}" in text
    assert put(names=["Box"], value="") == 200
    assert "Box" not in c.get(bib).text
    # A fix offered a while ago must not replace what somebody wrote since; year and date are one thing.
    assert put(names=["title"], value="Two", was="") == put(names=["year"], value="1999", was="") == put(names=["date"], value="1999", was="2001") == 409
    assert put(names=["date"], value="2003", was="{2002}") == put(names=["publisher"], value="P", was="") == 200
    text = c.get(bib).text
    assert "title = {One}" in text and "date = {2003}" in text and "publisher = {P}" in text and "1999" not in text
    assert [put(names=["note"], value=v) for v in ("a}", "{a", "a\\")] == [400] * 3
    assert put(names=["no te"], value="a") in (400, 422) and put() == 422 and put(key="b", type="book") == 404
    login(c, "rev4e")
    assert put(type="misc") == 403


def test_a_year_beside_a_date_is_compared_as_the_check_reads_it(c):
    pid = setup_project(c, "own4f")
    url, bib = f"/api/projects/{pid}/source-pdfs/fields", f"/api/projects/{pid}/files/refs.bib"
    assert c.put(bib, content=b"@misc{a,\n  year = {2016},\n  date = {2016-05},\n}\n").status_code == 200
    r = c.put(url, json={"path": "refs.bib", "key": "a", "names": ["year"], "value": "2015", "was": "2016"})
    assert r.status_code == 200, r.text
    assert "year = {2015}" in c.get(bib).text


def test_a_source_of_zotero_changes_only_in_a_file_that_writes_back(c):
    pid = setup_project(c, "own4c")
    url, bib = f"/api/projects/{pid}/source-pdfs", f"/api/projects/{pid}/files/refs.bib"
    assert c.put(bib, content=b"@book{b, title={Two}}\n").status_code == 200
    with db.tx() as con:
        con.execute("INSERT INTO zotero_links(project_id,path,linked_by,library_type,library_id,last_synced_at) VALUES (?,?,?,?,?,?)", (pid, "refs.bib", "own4c", "user", "1", db.now_iso()))
    name = {"path": "refs.bib", "key": "b", "name": "Handbook"}
    assert c.put(f"{url}/names", json=name).status_code == 409
    assert c.put(f"{url}/keys", json={"path": "refs.bib", "key": "b", "new": "c"}).status_code == 409
    with db.tx() as con:
        con.execute("UPDATE zotero_links SET direction='both'")
    assert c.put(f"{url}/names", json=name).status_code == 200
    assert c.get(bib).text == "@book{b, title={Handbook}}\n"


def test_a_new_key_reaches_every_citation(c):
    pid = setup_project(c, "own4d")
    url, base = f"/api/projects/{pid}/source-pdfs", f"/api/projects/{pid}/files"
    did = c.post(f"/api/projects/{pid}/docs", json={"title": "Text", "content": 'See @b, @b[p. 4]. Not @bc or a@b.c or @b-x. #cite(<b>) #cite(label("b")) <sec>\n'}).json()["id"]
    assert c.put(f"{base}/a.bib", content=b"@book{b, title={Two}}\n@book{c, title={Three}}\n").status_code == 200
    assert c.put(f"{base}/b.bib", content=b"@book{ b , title={Two}}\n").status_code == 200
    assert c.put(f"{base}/part.typ", content=b"@b.\n").status_code == 200
    pdf = put(c, pid, key="b").json()["id"]
    assert c.put(f"{url}/reading", json={"key": "b", "state": "done"}).status_code == 200
    def rekey(new: str, key: str = "b"):
        return c.put(f"{url}/keys", json={"path": "a.bib", "key": key, "new": new})
    assert [rekey(x).status_code for x in ("c", "sec", "x y", "x.")] == [409, 409, 400, 400]
    assert rekey("z", "none").status_code == 404
    assert rekey("lake2016").json() == {"texts": 2}
    assert c.get(f"/api/docs/{did}").json()["content"] == 'See @lake2016, @lake2016[p. 4]. Not @bc or a@b.c or @b-x. #cite(<lake2016>) #cite(label("lake2016")) <sec>\n'
    assert c.get(f"{base}/a.bib").text == "@book{lake2016, title={Two}}\n@book{c, title={Three}}\n"
    assert c.get(f"{base}/b.bib").text == "@book{ lake2016 , title={Two}}\n" and c.get(f"{base}/part.typ").text == "@lake2016.\n"
    assert [(s["id"], s["key"]) for s in c.get(url).json()["sources"]] == [(pdf, "lake2016")]
    assert c.get(url).json()["reading"] == {"lake2016": "done"}


def test_a_source_moves_to_another_bib_file(c):
    pid = setup_project(c, "own4e", ("rev4e", "reviewer"))
    url, base = f"/api/projects/{pid}/source-pdfs", f"/api/projects/{pid}/files"
    files = {"a.bib": "@string{x = {X}}\n@book{a, title={One}}\n\n@book{b, title={Two}}\n@book{m, title=x}\n@book{c, title={Three}}\n", "b.bib": "@book{c, title={Other}}\n@book{d, title={Four}}\n"}
    for name, text in files.items():
        assert c.put(f"{base}/{name}", content=text.encode()).status_code == 200
    pdf = put(c, pid, key="a").json()["id"]
    def move(key: str, to: str = "b.bib"):
        return c.post(f"{url}/moves", json={"path": "a.bib", "key": key, "to": to})
    assert [move(k).status_code for k in ("c", "m", "none")] == [409, 409, 404]
    assert move("a", "none.bib").status_code == 404 and move("a", "a.bib").status_code == 400
    assert c.get(f"{base}/a.bib").text == files["a.bib"]
    assert move("a").json() == {"key": "a", "path": "b.bib"}
    assert c.get(f"{base}/a.bib").text == files["a.bib"].replace("@book{a, title={One}}\n\n", "")
    assert c.get(f"{base}/b.bib").text == files["b.bib"] + "\n@book{a, title={One}}\n"
    assert [(s["id"], s["key"]) for s in c.get(url).json()["sources"]] == [(pdf, "a")]
    login(c, "rev4e")
    assert move("b").status_code == 403


def test_a_source_is_copied_and_duplicated(c):
    pid, other = setup_project(c, "own4f", ("rev4f", "reviewer")), ""
    url, base = f"/api/projects/{pid}/source-pdfs", f"/api/projects/{pid}/files"
    login(c, "own4f")
    other = c.post("/api/projects", json={"title": "Second"}).json()["id"]
    for name, text in {"a.bib": "@book{a, title={One}}\n", "b.bib": "@book{d, title={Four}}\n"}.items():
        assert c.put(f"{base}/{name}", content=text.encode()).status_code == 200
    assert c.put(f"/api/projects/{other}/files/refs.bib", content=b"@book{a, title={Other}}\n").status_code == 200
    pdf = put(c, pid, key="a", title="One").json()["id"]
    spot = {"quote": "word", "spots": [{"page": 1, "start": 0, "end": 4, "text": "word"}], "label": "1", "note": "mine"}
    assert c.post(f"{url}/{pdf}/marks", json=spot).status_code == 200
    login(c, "rev4f")
    assert c.post(f"{url}/{pdf}/marks", json={**spot, "note": "theirs"}).status_code == 200
    login(c, "own4f")

    def copy(**to):
        r = c.post(f"{url}/copies", json={"path": "a.bib", "key": "a", **to})
        assert r.status_code == 200, r.text
        return r.json()["key"], r.json()["path"], r.json()["added"]

    def held(project):
        return {s["key"]: [m["note"] for m in s["marks"]] for s in c.get(f"/api/projects/{project}/source-pdfs").json()["sources"]}
    assert copy(to="b.bib") == ("a", "b.bib", True) and copy(to="b.bib") == ("a", "b.bib", False)
    assert list(held(pid)) == ["a"]  # one work in two files keeps one PDF
    assert copy() == ("aa", "a.bib", True) and held(pid)["aa"] == ["mine"]
    assert copy(to_project=other) == ("aa", "refs.bib", True) and held(other) == {"aa": ["mine"]}
    r = c.post(f"{url}/moves", json={"path": "a.bib", "key": "aa", "to_project": other, "to": "more.bib"})
    assert r.status_code == 200, r.text
    assert (r.json()["path"], r.json()["added"], r.json()["undo_id"]) == ("refs.bib", False, None)  # it has this work: only the source goes
    assert list(held(pid)) == ["a"] and "aa" not in c.get(f"{base}/a.bib").text
    assert c.post(f"/api/trash/{r.json()['trash_id']}/restore").status_code == 200 and list(held(pid)) == ["a", "aa"]
    assert "@book{aa, title={One}}" in c.get(f"/api/projects/{other}/files/refs.bib").text
    login(c, "rev4f")
    assert c.post(f"{url}/copies", json={"path": "a.bib", "key": "a"}).status_code == 403
    assert c.post(f"{url}/copies", json={"path": "a.bib", "key": "a", "to_project": other}).status_code in (403, 404)


def test_a_lost_brace_hides_only_its_own_entry():
    text = "@book{a, title={One}}\n@book{b,\n  title = {Two,\n}\n@book{c, title={Three}}\n"
    assert [e["key"] for e in zotero_bib.parse(text)] == ["a", "b", "c"]
    with pytest.raises(ValueError):
        zotero_bib.parse(text, strict=True)
    assert zotero_bib.set_field(text, "c", "title", "New") == text.replace("Three", "New")
    rest, cut, _ = zotero_bib.cut_entry(text, "b")
    assert rest == "@book{a, title={One}}\n@book{c, title={Three}}\n" and cut.startswith("@book{b")


@pytest.mark.parametrize(("before", "after"), [
    ("@misc{k,}", "@misc{k, displayname = {N},}"),
    ("@misc(k, a = \"x, y\", displayname = {Old, {n}ame}, b = 1)", "@misc(k, a = \"x, y\", displayname = {N}, b = 1)"),
    ("@comment{k, x}\n@misc{j, note={@misc{k, a={b}}}}\n@misc{k,\n\ta = 2 # {z}\n}", "@comment{k, x}\n@misc{j, note={@misc{k, a={b}}}}\n@misc{k,\n\tdisplayname = {N},\n\ta = 2 # {z}\n}"),
])
def test_set_field_changes_nothing_else(before, after):
    assert zotero_bib.set_field(before, "k", "displayname", "N") == after
    assert zotero_bib.set_field(after, "k", "displayname", "N") == after


SPOT = {"page": 2, "start": 5, "end": 12, "text": "a quote"}


def mark(**more):
    return {"quote": "a quote", "spots": [SPOT], "label": "ii", **more}


def test_every_member_sees_highlights_and_only_the_author_edits_a_note(c):
    pid = setup_project(c, "own5", ("rev5", "reviewer"))
    sid = put(c, pid).json()["id"]
    url = f"/api/projects/{pid}/source-pdfs/{sid}/marks"
    login(c, "rev5")
    made = c.post(url, json=mark(note=" look ")).json()
    assert (made["note"], made["label"], made["quoted"], made["spots"]) == ("look", "ii", False, [SPOT])
    login(c, "own5")
    [seen] = c.get(f"/api/projects/{pid}/source-pdfs").json()["sources"][0]["marks"]
    assert seen == made and seen["username"] == "rev5"
    assert c.patch(f"{url}/{made['id']}", json={"note": "x"}).status_code == 403
    assert c.patch(f"{url}/{made['id']}", json={"quoted": True}).json()["note"] == "look"  # whoever cites it
    own = c.post(url, json=mark()).json()
    login(c, "rev5")
    assert c.delete(f"{url}/{own['id']}").status_code == 403
    assert c.patch(f"{url}/{made['id']}", json={"note": ""}).status_code == 200
    login(c, "own5")
    assert c.delete(f"{url}/{made['id']}").status_code == 200  # the project owner may tidy up
    assert c.delete(f"{url}/{made['id']}").status_code == 404
    assert c.post(url, json=mark(spots=[{**SPOT, "end": 5}])).status_code == 422
    setup_project(c, "other5")
    assert c.post(url, json=mark()).status_code in (403, 404)


def test_highlights_are_part_of_a_proposal_until_it_is_accepted(c):
    pid = setup_project(c, "own9", ("rev9", "reviewer"), ("ed9", "editor"))
    sid = put(c, pid).json()["id"]
    url, base = f"/api/projects/{pid}/proposals", f"/api/projects/{pid}/source-pdfs"

    def seen(package: str = "") -> list[str]:
        return [m["note"] for m in c.get(base, params={"package_id": package}).json()["sources"][0]["marks"]]

    def suggest(*notes: str) -> str:
        login(c, "rev9")
        r = c.post(url, json={"title": "Notes", "files": [], "marks": [{**mark(note=n), "source_id": sid} for n in notes]})
        assert r.status_code == 200, r.text
        assert r.json()["open"] and [m["note"] for m in r.json()["marks"]] == list(notes)
        return r.json()["id"]

    login(c, "rev9")
    assert c.post(url, json={"title": "None", "files": []}).status_code == 400
    assert c.post(url, json={"title": "Empty", "files": [], "marks": [{**mark(spots=[{**SPOT, "end": 5}]), "source_id": sid}]}).status_code == 422
    first = suggest("one", "two")
    more = c.post(f"{base}/{sid}/marks", json=mark(note="three", package_id=first)).json()
    assert more["package"] == {"revision": 2, "comment_changes": 0, "mark_count": 3, "open": True}
    assert seen() == [] and seen(first) == ["one", "two", "three"]
    one, two, _ = c.get(f"{url}/{first}").json()["marks"]
    assert c.post(f"{base}/{sid}/marks/{one['id']}/accept").status_code == 403
    login(c, "ed9")
    assert c.get(url).json()["packages"][0]["mark_count"] == 3
    assert c.delete(f"{base}/{sid}/marks/{two['id']}").json()["package"]["mark_count"] == 2  # turned down
    assert c.post(f"{base}/{sid}/marks/{one['id']}/accept").json()["package"]["open"] is True
    assert c.post(f"{base}/{sid}/marks/{one['id']}/accept").status_code == 409
    assert seen() == ["one"]
    assert c.post(f"{url}/{first}/accept", json={"revision": 1}).status_code == 409  # the notes changed since
    done = c.post(f"{url}/{first}/accept", json={"revision": c.get(f"{url}/{first}").json()["revision"]})
    assert done.status_code == 200 and not done.json()["open"] and seen() == ["one", "three"]
    assert c.post(f"{base}/{sid}/marks", json=mark(package_id=first)).status_code == 409
    assert c.get(base).json()["sources"][0]["marks"][0]["username"] == "rev9"

    second = suggest("never")
    assert c.delete(f"{url}/{second}").status_code == 200 and seen(second) == ["one", "three"]
    third = suggest("last")
    login(c, "own9")
    assert not c.post(f"{base}/{sid}/marks/{c.get(f'{url}/{third}').json()['marks'][0]['id']}/accept").json()["package"]["open"]
    assert c.get(url).json()["packages"] == []


def test_comments_on_a_source_are_part_of_a_proposal(c):
    pid = setup_project(c, "own10", ("rev10", "reviewer"))
    path, url = "refs.bib", f"/api/projects/{pid}/proposals"
    docs = [c.post(f"/api/projects/{pid}/docs", json={"title": t}).json()["id"] for t in ("One", "Two")]
    assert c.put(f"/api/projects/{pid}/files/{path}", content=b"@misc{a,\n  title = {A},\n}\n").status_code == 200

    def notes(package: str = "", doc: str = docs[1]) -> dict[str, Any]:
        return c.get(f"/api/docs/{doc}/comments", params={"path": path, "package_id": package}).json()

    live = c.post(f"/api/docs/{docs[0]}/comments", json={"text": "Which A?", "anchor": 2, "path": path}).json()["id"]
    login(c, "rev10")
    comments = [{"client_id": "x", "doc_id": docs[1], "anchor": 2, "text": "Sure?", "path": path}, {"doc_id": docs[1], "anchor": 1, "text": "Yes", "path": path, "parent_id": "x"},
                {"doc_id": docs[1], "anchor": 1, "text": "The first", "path": path, "parent_id": live}]
    assert c.post(url, json={"title": "T", "files": [], "comments": [{**comments[0], "path": "no.bib"}]}).status_code == 400
    package = c.post(url, json={"title": "T", "files": [], "comments": comments}).json()
    assert package["open"] and package["file_comments"] == [{"path": path, "line": 2}]
    assert [(t["text"], t["replies"]) for t in notes()["comments"]] == [("Which A?", [])]  # nothing goes live
    there = notes(package["id"])
    assert [(t["text"], [r["text"] for r in t["replies"]]) for t in there["comments"]] == [("Sure?", ["Yes"])] and [r["text"] for r in there["changes"]] == ["The first"]
    assert c.post(f"/api/docs/{docs[0]}/comments", json={"text": "More", "anchor": 2, "path": path, "package_id": package["id"]}).status_code == 200
    assert len(notes(package["id"], docs[0])["comments"]) == 2

    login(c, "own10")
    own = c.post(url, json={"title": "Edit", "files": [], "comments": [{"doc_id": docs[1], "anchor": 1, "text": "Which one?", "path": path, "replaces_id": live}]}).json()
    assert own["comment_changes"] == 1 and notes()["comments"][0]["text"] == "Which A?"
    assert not c.post(f"{url}/{own['id']}/accept", json={"revision": own["revision"]}).json()["open"]
    assert notes()["comments"][0]["text"] == "Which one?"


def test_a_quote_counts_while_its_words_stand_in_the_text(c):
    pid = setup_project(c, "own6")
    sid = put(c, pid).json()["id"]
    url = f"/api/projects/{pid}/source-pdfs/{sid}/marks"
    long = "We noted how long it took for the water to drain."
    for more in ({"quoted": True}, {"quoted": True, "quote": long}, {"quoted": True, "note": "good"}, {}):
        assert c.post(url, json=mark(**more)).status_code == 200
    did = c.post(f"/api/projects/{pid}/docs", json={"title": "T"}).json()["id"]

    def quoted(text: str) -> list[tuple[bool, bool]]:
        with db.tx() as con:
            con.execute("UPDATE docs SET content=? WHERE id=?", (text, did))
        return [(m["quoted"], sources.shown(m)) for m in c.get(f"/api/projects/{pid}/source-pdfs").json()["sources"][0]["marks"]]
    assert quoted('So "a quote" @k[p. 1] and "noted how long it took for the *water* to …" @k.') == [(True, True)] * 3 + [(False, True)]
    assert quoted("Without: a quote.") == [(False, False), (False, False), (False, True), (False, True)]


def test_highlights_are_limited_count_as_storage_and_go_with_the_pdf(c, monkeypatch):
    pid = setup_project(c, "own1c")
    sid = put(c, pid).json()["id"]
    url = f"/api/projects/{pid}/source-pdfs/{sid}/marks"
    before = quota.user_bytes("own1c")
    made = c.post(url, json=mark(note="n" * 100)).json()
    assert quota.user_bytes("own1c") - before > 107
    assert c.post(url, json={**mark(), "quote": "q" * 9000, "spots": [{**SPOT, "text": "q" * 9000}] * 2}).status_code == 413
    monkeypatch.setattr(sources, "MAX_MARKS", 1)
    assert c.post(url, json=mark()).status_code == 409
    monkeypatch.setattr(quota, "quota_cap", lambda: quota.user_bytes("own1c") + 50)
    assert c.patch(f"{url}/{made['id']}", json={"note": "n" * 200}).status_code == 413
    assert c.patch(f"{url}/{made['id']}", json={"note": ""}).status_code == 200
    assert c.delete("/api/trash/" + drop(c, pid, sid)).status_code == 200
    con = db.connect()
    try:
        assert con.execute("SELECT COUNT(*) FROM source_marks WHERE source_id=?", (sid,)).fetchone()[0] == 0
    finally:
        con.close()


def test_a_pdf_moves_to_another_entry(c):
    pid = setup_project(c, "own6")
    sid, other = put(c, pid).json()["id"], put(c, pid, key="b").json()["id"]
    url = f"/api/projects/{pid}/source-pdfs"
    assert c.patch(f"{url}/{sid}", json={"key": "b"}).status_code == 409
    assert c.patch(f"{url}/{sid}", json={"key": "new", "doi": "10.1/n"}).json()["key"] == "new"
    assert put(c, pid, key="").status_code == put(c, pid, key="").status_code == 200  # several without an entry
    assert c.patch(f"{url}/{other}x", json={"key": "b"}).status_code == 404


def test_account_rename_and_deletion(c):
    pid = setup_project(c, "own7", ("ed7", "editor"))
    login(c, "ed7")
    sid = put(c, pid).json()["id"]
    c.post(f"/api/projects/{pid}/source-pdfs/{sid}/marks", json=mark())
    assert c.post("/api/me/name", json={"name": "ed7b", "password": "pass1234"}).status_code == 200
    assert c.get(f"/api/projects/{pid}/source-pdfs").json()["sources"][0]["added_by"] == "ed7b"
    assert c.get(f"/api/projects/{pid}/source-pdfs").json()["sources"][0]["marks"][0]["username"] == "ed7b"
    assert c.post("/api/me/delete", json={"password": "pass1234", "confirm": "ed7b"}).status_code == 200
    login(c, "own7")
    assert c.get(f"/api/projects/{pid}/source-pdfs").json()["sources"][0]["added_by"] == "[deleted]"
    assert c.get(f"/api/projects/{pid}/source-pdfs").json()["sources"][0]["marks"][0]["username"] == "[deleted]"


def test_a_bib_file_takes_the_pdfs_of_its_sources_along(c):
    pid = setup_project(c, "own7")
    base = f"/api/projects/{pid}/files"
    for name, keys in (("a.bib", ("only", "both")), ("b.bib", ("both",))):
        text = "".join(f"@book{{{k}, title={{{k} title}}}}\n" for k in keys)
        assert c.put(f"{base}/{name}", content=text.encode()).status_code == 200
    for key in ("only", "both", ""):
        assert put(c, pid, key).status_code == 200

    def held() -> list[str]:
        return sorted(s["key"] for s in c.get(f"/api/projects/{pid}/source-pdfs").json()["sources"])
    version = next(f["version"] for f in c.get(base).json()["files"] if f["path"] == "a.bib")
    gone = c.delete(f"{base}/a.bib", params={"version": version}).json()["trash_id"]
    assert held() == ["", "both"]
    assert sources.purge_removed() == 0
    assert c.post(f"/api/trash/{gone}/restore", json={}).status_code == 200
    assert held() == ["", "both", "only"]


def test_trash_keeps_pdfs_and_deletion_removes_them(c):
    register_user(c, "own8")
    did = make_doc(c)
    pid = project_of(c, did)
    put(c, pid)
    assert c.delete(f"/api/docs/{did}").status_code == 200
    assert len(files(pid)) == 1
    stray = deps.get_files_dir() / pid / sources.FOLDER / "new.pdf.tmp.1"
    stray.write_bytes(b"x")
    unknown = stray.with_name("s_x.abc.pdf")  # uploaded after the backup this database came from
    unknown.write_bytes(PDF)
    known = next(p for p in unknown.parent.glob("s_*.pdf") if p != unknown)
    old = (time.time() - 90 * 86400,) * 2  # uploaded long ago: the wait starts when the sweep first finds it
    os.utime(unknown, old)
    assert sources.reap_files() == 1 and sources.reap_files() == 0
    assert files(pid) == sorted([known.name, "s_x.abc.pdf.orphan"])
    known.rename(known.with_name(known.name + ".orphan"))  # the newer database is back
    assert sources.reap_files() == 0 and known.exists()
    os.utime(unknown.with_name(unknown.name + ".orphan"), (time.time() - 31 * 86400,) * 2)
    assert sources.reap_files() == 1 and files(pid) == [known.name]
    c.post("/api/me/delete", json={"password": "pass1234", "confirm": "own8"})
    assert not (deps.get_files_dir() / pid).exists()


# --- free download ---

@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "192.168.1.1", "0.0.0.0", "100.64.0.1", "224.0.0.1", "::1", "fd00::1", "fe80::1%eth0", "fec0::1",
                                     "::ffff:127.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::"])
def test_private_addresses_are_refused(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443)), (2, 1, 6, "", (address, 443))])
    with pytest.raises(source_fetch.Unusable):
        source_fetch._resolve("https://papers.example/a.pdf")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://a.example/x", "https://a.example:8443/x", "http://user:pw@a.example/x", "http://a.example:22/"])
def test_only_plain_web_addresses(monkeypatch, url):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))])
    with pytest.raises(source_fetch.Unusable):
        source_fetch._resolve(url)


@pytest.fixture
def net(monkeypatch):
    """Hosts resolve to a public address unless listed as private; answers come from a table, OpenAlex from `work`."""
    state: dict[str, Any] = {"answers": {}, "private": set(), "asked": [], "work": {}}

    def resolve(host: str, *a: Any, **k: Any) -> list[Any]:
        return [(2, 1, 6, "", ("10.0.0.1" if host in state["private"] else "93.184.216.34", 443))]

    def answer(req: httpx.Request) -> httpx.Response:
        url = f"{req.url.scheme}://{req.headers['host']}{req.url.path}"
        assert req.url.host == "93.184.216.34"  # the checked address, not a second DNS answer
        state["asked"].append(url)
        status, headers, body = state["answers"].get(url, (404, {}, b""))
        return httpx.Response(status, headers=headers, stream=httpx.ByteStream(body))

    class Client(httpx.AsyncClient):
        def __init__(self, **_: Any) -> None:
            super().__init__(transport=httpx.MockTransport(answer))

    async def fetch(url: str, accept: str) -> tuple[int, httpx.Headers, bytes]:
        return 200, httpx.Headers(), json.dumps(state["work"]).encode()

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(source_fetch.httpx, "AsyncClient", Client)
    monkeypatch.setattr(cite_lookup, "_fetch", fetch)
    monkeypatch.setattr(source_fetch, "_slots", asyncio.Semaphore(2))
    return state


def works(*urls: str) -> dict[str, Any]:
    return {"best_oa_location": {"is_oa": True, "pdf_url": urls[0]}, "locations": [{"is_oa": True, "pdf_url": u} for u in urls] + [{"is_oa": False, "pdf_url": "https://closed.example/x"}]}


def test_download_tries_the_next_copy_and_checks_each_redirect(net, tmp_path: Path):
    net["work"] = works("https://one.example/a.pdf", "https://two.example/a.pdf", "https://three.example/a.pdf")
    net["private"] = {"inside.example"}
    net["answers"] = {
        "https://one.example/a.pdf": (302, {"location": "http://inside.example/admin"}, b""),
        "https://two.example/a.pdf": (200, {"content-type": "application/pdf"}, b"<html>Please sign in</html>"),
        "https://three.example/a.pdf": (301, {"location": "/b.pdf"}, b""),
        "https://three.example/b.pdf": (200, {}, PDF),
    }
    dest = tmp_path / "x.pdf"
    asyncio.run(source_fetch.download("10.1000/a", dest, 100_000))
    assert dest.read_bytes() == PDF
    assert net["asked"] == ["https://one.example/a.pdf", "https://two.example/a.pdf", "https://three.example/a.pdf", "https://three.example/b.pdf"]


def test_download_limits(net, tmp_path: Path):
    net["work"] = works("https://one.example/a.pdf")
    net["answers"] = {"https://one.example/a.pdf": (200, {}, PDF)}
    with pytest.raises(HTTPException) as exc:
        asyncio.run(source_fetch.download("10.1000/a", tmp_path / "x.pdf", 1000))
    assert exc.value.detail["code"] == "too_large"  # type: ignore[index]
    net["answers"] = {"https://one.example/a.pdf": (302, {"location": "https://one.example/a.pdf"}, b"")}
    net["asked"].clear()
    with pytest.raises(HTTPException) as exc:
        asyncio.run(source_fetch.download("10.1000/a", tmp_path / "x.pdf", 100_000))
    assert exc.value.detail["code"] == "no_pdf" and len(net["asked"]) == source_fetch.MAX_REDIRECTS + 1  # type: ignore[index]


def test_fetch_stores_the_free_pdf_of_an_arxiv_paper(c, net):
    pid = setup_project(c, "own9")
    net["answers"] = {"https://arxiv.org/pdf/1706.03762": (200, {}, PDF)}
    r = c.post(f"/api/projects/{pid}/source-pdfs/fetch", json={"q": "10.48550/arXiv.1706.03762", "key": "v2017", "title": "Attention"})
    assert r.status_code == 200, r.text
    assert (r.json()["key"], r.json()["size"]) == ("v2017", len(PDF))
    net["answers"].clear()
    r = c.post(f"/api/projects/{pid}/source-pdfs/fetch", json={"q": "10.48550/arXiv.1706.03762", "key": "v2017"})
    assert (r.status_code, r.json()["detail"]["code"]) == (404, "no_pdf")
    assert len(files(pid)) == 1  # the one it had stays


def test_a_removed_source_goes_to_the_trash_and_comes_back_whole(c):
    pid = setup_project(c, "own9z", ("ed9z", "editor"), ("rev9z", "reviewer"))
    url, bib = f"/api/projects/{pid}/source-pdfs", f"/api/projects/{pid}/files/refs.bib"
    text = "@book{a, year={2001}}\n\n@book{b, year={2002}}\n\n@book{c, year={2003}}"
    assert c.put(bib, content=text.encode()).status_code == 200
    login(c, "ed9z")
    sid = put(c, pid, key="b").json()["id"]
    gone = drop(c, pid, sid, path="refs.bib", key="b")
    assert c.get(bib).text == text.replace("@book{b, year={2002}}\n\n", "")
    assert c.get(url).json()["sources"] == [] and c.get(f"{url}/{sid}/pdf").status_code == 404
    login(c, "own9z")
    entry = c.get("/api/docs").json()["trash"][0]
    assert (entry["id"], entry["kind"], entry["title"], entry["project_id"], entry["pdf_only"]) == (gone, "source", "Roofs", pid, 0)
    assert c.get(f"/api/trash/{gone}").json()["content"].startswith("@book{b,")
    assert sources.purge_removed() == 0
    login(c, "rev9z")
    assert c.post(f"/api/trash/{gone}/restore").status_code == 404
    login(c, "ed9z")
    assert c.get("/api/docs").json()["trash"] == []  # it is the owner's to empty; whoever removed it can undo it
    assert c.post(f"/api/trash/{gone}/restore").json()["kind"] == "source"
    assert c.post(f"/api/trash/{gone}/restore").status_code == 404
    assert c.get(bib).text == text and c.get("/api/docs").json()["trash"] == []
    assert [s["key"] for s in c.get(url).json()["sources"]] == ["b"] and c.get(f"{url}/{sid}/pdf").content == PDF
    refused = [({"path": "refs.bib", "key": "none"}, 404), ({"path": "other.bib", "key": "b"}, 404), ({}, 422), ({"source_id": "s_none"}, 404)]
    assert all(c.post(url + "/remove", json={"name": "x", **body}).status_code == status for body, status in refused)
    login(c, "rev9z")
    assert c.post(url + "/remove", json={"path": "refs.bib", "key": "b", "name": "x"}).status_code == 403
    login(c, "ed9z")
    gone = drop(c, pid, sid)
    login(c, "own9z")
    assert c.get("/api/docs").json()["trash"][0]["title"] == "Roofs.pdf" and c.get("/api/docs").json()["trash"][0]["pdf_only"] and c.get(f"/api/trash/{gone}").json()["binary"]
    assert put(c, pid, key="b").json()["id"] != sid
    assert c.post("/api/trash/restore", json={"ids": [gone]}).json()["restored"] == [gone]  # its entry has another PDF now
    assert sorted(s["key"] for s in c.get(url).json()["sources"]) == ["", "b"]
    gone = drop(c, pid, path="refs.bib", key="b")
    assert c.delete(bib, params={"version": project_files.version(c.get(bib).content)}).status_code == 200
    assert c.post(f"/api/trash/{gone}/restore").status_code == 404 and c.get("/api/docs").json()["trash"]  # kept until its file is back


def test_a_source_comes_back_under_a_free_key(c):
    pid = setup_project(c, "own9y")
    url, bib = f"/api/projects/{pid}/source-pdfs", f"/api/projects/{pid}/files/refs.bib"
    assert c.put(bib, content=b"@book{b, title={Old}}\n").status_code == 200
    sid = put(c, pid, key="b").json()["id"]
    gone = drop(c, pid, sid, path="refs.bib", key="b")
    assert c.post(f"/api/projects/{pid}/cite", json={"bib_path": "refs.bib", "bibtex": "@book{b, title={New}}"}).json()["key"] == "b"
    assert c.post(f"/api/trash/{gone}/restore").status_code == 200
    assert c.get(bib).text == "@book{b, title={New}}\n@book{ba, title={Old}}\n"
    assert [(s["id"], s["key"]) for s in c.get(url).json()["sources"]] == [(sid, "ba")]
    bib = bib.replace("refs.bib", "two.bib")
    assert c.put(bib, content=b"@book{x, title={One}}\n@book{x, title={Two}}\n").status_code == 200
    r = c.post(url + "/remove", json={"path": "two.bib", "key": "x", "name": "Two"})  # of two with one key the one that was meant
    assert c.get(bib).text == "@book{x, title={One}}\n"
    assert c.post(f"/api/trash/{r.json()['trash_id']}/restore").status_code == 200
    assert "title={One}" in c.get(bib).text and "title={Two}" in c.get(bib).text


def test_a_source_comes_back_beside_the_keys_of_other_files(c):
    pid = setup_project(c, "own9z")
    url, files = f"/api/projects/{pid}/source-pdfs", f"/api/projects/{pid}/files"
    old = "@book{k, title={Old}}\n"
    assert c.put(f"{files}/refs.bib", content=old.encode()).status_code == 200
    sid = put(c, pid, key="k").json()["id"]
    gone = drop(c, pid, sid, path="refs.bib", key="k")
    assert c.put(f"{files}/two.bib", content=b"@book{k, title={New}}\n@book{ka, title={Third}}\n").status_code == 200
    assert put(c, pid, key="k").status_code == 200
    assert c.post(f"/api/trash/{gone}/restore").status_code == 200
    assert c.get(f"{files}/refs.bib").text == "@book{kb, title={Old}}\n"
    assert {s["id"]: s["key"] for s in c.get(url).json()["sources"]}[sid] == "kb"
    gone = drop(c, pid, sid, path="refs.bib", key="kb")
    assert c.put(f"{files}/two.bib?force=true", content=b"@book{kb, title={Old}, year={1999}}\n").status_code == 200
    assert c.post(f"/api/trash/{gone}/restore").status_code == 200
    assert c.get(f"{files}/refs.bib").text == "@book{kb, title={Old}}\n"  # one work in two files shares its key


def test_moving_onto_the_same_work_loses_nothing(c):
    pid = setup_project(c, "own9x")
    base = f"/api/projects/{pid}/files"
    texts = {"a.bib": "@book{k, title={One}, doi={10.1/x}, abstract={Long}}\n", "b.bib": "@book{k, title={Uno}, doi={10.1/x}}\n"}
    for name, text in texts.items():
        assert c.put(f"{base}/{name}", content=text.encode()).status_code == 200
    r = c.post(f"/api/projects/{pid}/source-pdfs/moves", json={"path": "a.bib", "key": "k", "to": "b.bib"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "key_used")
    assert {n: c.get(f"{base}/{n}").text for n in texts} == texts


def test_every_way_to_cite_follows_a_new_key():
    text = '#cite(form: "prose", <k>) #cite(\n  supplement: [p. (3)],\n  <k>) #ref(<k>) @k #cite(<kk>) <k>'
    assert sources._cites(text, "k", "n") == '#cite(form: "prose", <n>) #cite(\n  supplement: [p. (3)],\n  <n>) #ref(<n>) @n #cite(<kk>) <k>'


def test_a_cut_entry_at_the_end_comes_back():
    text = "@book{a, x={1}}\n@book{b, x={2}}"
    rest, entry, following = zotero_bib.cut_entry(text, "b")
    assert (rest, following) == ("@book{a, x={1}}\n", "") and zotero_bib.put_entry(rest, entry, following) == text
    assert zotero_bib.put_entry("@book{a, x={1}}", entry, "gone") == text
    assert zotero_bib.cut_entry(text, "none") is None


def test_reading_status_is_ones_own(c):
    pid = setup_project(c, "read1", ("read2", "reviewer"))
    url = f"/api/projects/{pid}/source-pdfs"
    assert c.put(f"{url}/reading", json={"key": "a2020", "state": "reading"}).status_code == 200
    assert c.put(f"{url}/reading", json={"key": "a2020", "state": "later"}).status_code == 400
    assert c.get(url).json()["reading"] == {"a2020": "reading"}
    login(c, "read2")
    assert c.get(url).json()["reading"] == {}
    assert c.put(f"{url}/reading", json={"key": "a2020", "state": "done"}).status_code == 200  # a reader keeps track too
    login(c, "read1")
    assert c.put(f"{url}/reading", json={"key": "a2020", "state": ""}).status_code == 200
    assert c.get(url).json()["reading"] == {}


def test_search_in_all_pdfs(c, monkeypatch):
    pid = setup_project(c, "find1")
    url = f"/api/projects/{pid}/source-pdfs"
    paper = (Path(__file__).parent / "fixtures" / "sources" / "paper.pdf").read_bytes()
    first, broken = put(c, pid, data=paper).json()["id"], put(c, pid, key="b2020").json()["id"]
    asked = c.get(f"{url}/search", params={"q": "58 PERCENT"}).json()
    assert asked == {"hits": {}, "pending": 2}  # read right after this answer
    found = c.get(f"{url}/search", params={"q": "58 PERCENT"}).json()
    assert found["pending"] == 0 and set(found["hits"]) == {first} and broken
    hit, = found["hits"][first]["pages"]
    assert (hit["page"], hit["label"], hit["match"]) == (2, "2", "58 percent") and hit["after"].startswith(" of the summer rain")
    assert c.get(f"{url}/search", params={"q": "summer fifteen"}).json()["hits"][first]["count"] == 1  # both words, on one page
    assert c.get(f"{url}/search", params={"q": "ab"}).status_code == 400
    reads: list[str] = []
    monkeypatch.setattr(source_text.pdf_text, "read", lambda path: reads.append(path.name) or {"labels": ["7"], "text": {1: "Bare con-\ncrete"}})
    put(c, pid, data=paper + b"2")
    c.get(f"{url}/search", params={"q": "concrete"})
    now = c.get(f"{url}/search", params={"q": "concrete"}).json()["hits"][first]["pages"][0]
    assert (now["label"], now["match"], len(reads)) == ("7", "concrete", 1)  # only the replaced one is read again
    register_user(c, "find2")
    assert c.get(f"{url}/search", params={"q": "concrete"}).status_code == 404
