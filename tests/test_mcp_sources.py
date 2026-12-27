"""Agents and the sources of a project, over the real MCP protocol: everything the Sources panel offers people."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from conftest import login, put_file, register_user
from fastapi import HTTPException
from test_agent import Agent, doc, make_agent, project
from test_agent_review import members

from backend.services import cite_lookup, paper_search, pdf_text, source_fetch

PDF = (Path(__file__).parent / "fixtures" / "sources" / "paper.pdf").read_bytes()
BIB = b"@article{hill2019,\n  title = {Green {Roofs} at Work},\n  author = {Hill, Ann},\n  year = {2019},\n  doi = {10.1/roofs},\n}\n"


@pytest.fixture
def lab(c):
    register_user(c, "alice")
    pid = project(c)
    doc(c, pid, "Main", '@hill2019\n#bibliography("refs.bib")\n')
    assert put_file(c, pid, "refs.bib", BIB).status_code == 200
    return c, pid, make_agent(c)


def put(c, link: dict[str, Any], data: bytes = PDF):
    return c.put(link["url"].split("testserver", 1)[1], content=data)


def attach(c, a: Agent, source: str = "hill2019") -> str:
    r = put(c, a("source_edit", project="/Report", action="upload_pdf", source=source))
    assert r.status_code == 200, r.text
    return r.json()["pdf"]


def test_list_read_and_download(lab):
    c, pid, a = lab
    pdf = attach(c, a)
    found, = a("sources", project="/Report")["sources"]
    assert found["entries"] == [{"key": "hill2019", "file": "/Report/refs.bib", "cite": "@hill2019", "cited": 1}]
    assert (found["title"], found["author"], found["pdf"]["id"], found["notes"]) == ("Green Roofs at Work", "Hill, Ann", pdf, [])
    assert not a("sources", project="/Report", query="snow")["sources"]
    text = a("sources", project="/Report", action="text", source="@hill2019", pages="2-9")
    assert text["pages"] == 3 and [t["page"] for t in text["text"]] == [2, 3] and "58 percent" in text["text"][0]["text"]
    hit, = a("sources", project="/Report", action="text", source=pdf, query="THE planted roofs held")["hits"]
    assert hit["page"] == 2 and "58 percent" in hit["text"]
    assert a.fail("sources", project="/Report", action="text", source=pdf, pages="7")["code"] == "bad_request"
    link = a("sources", project="/Report", action="download", source="hill2019")
    assert link["filename"] == "hill2019.pdf" and c.get(link["url"].split("testserver", 1)[1]).content == PDF


@pytest.mark.skipif(not shutil.which("typst"), reason="typst CLI missing")
def test_page_images(lab):
    c, pid, a = lab
    attach(c, a)
    shown = a.raw("sources", project="/Report", action="pages", source="hill2019", pages="2-3")
    assert not shown.get("isError"), shown
    assert [p["type"] for p in shown["content"]].count("image") == 2
    assert a.fail("sources", project="/Report", action="pages", source="hill2019", pages="4")["code"] == "bad_request"


def test_notes(lab):
    c, pid, a = lab
    attach(c, a)
    mark = a("source_edit", project="/Report", action="note", source="hill2019", quote="Deeper soil helped, but only", note="Compare")
    assert (mark["page"], mark["quote"], mark["note"]) == (2, "Deeper soil helped, but only", "Compare")
    stored = c.get(f"/api/projects/{pid}/source-pdfs").json()["sources"][0]["marks"][0]
    assert stored["spots"][0]["text"].split() == ["Deeper", "soil", "helped,", "but", "only"]
    assert a.fail("source_edit", project="/Report", action="note", source="hill2019", quote="never said")["code"] == "not_found"
    a("source_edit", project="/Report", action="edit_note", id=mark["id"], note="Done")
    assert a("sources", project="/Report", query="done")["sources"][0]["notes"][0]["note"] == "Done"
    a("source_edit", project="/Report", action="delete_note", id=mark["id"])
    assert not a("sources", project="/Report")["sources"][0]["notes"]


def test_add_get_rename_assign_remove_and_restore(lab, monkeypatch):
    c, pid, a = lab

    async def lookup(q: str) -> dict[str, Any]:
        if q != "10.1/rain":
            raise cite_lookup._error(404, "not_found", "no")
        return {"key": "rain2021", "type": "article", "biblatex": "@article{rain2021,\n  title = {Rain Gardens},\n  doi = {10.1/rain},\n}"}

    async def download(q: str, dest: Path, limit: int) -> None:
        if q != "10.1/rain":
            raise HTTPException(404, {"code": "no_pdf", "message": "No free PDF"})
        dest.write_bytes(PDF)

    monkeypatch.setattr(cite_lookup, "lookup", lookup)
    monkeypatch.setattr(source_fetch, "download", download)
    edit = {"project": "/Report"}
    new = a("source_edit", action="add", query="10.1/rain", **edit)
    assert (new["key"], new["file"], new["added"]) == ("rain2021", "/Report/refs.bib", True) and new["pdf"].startswith("s_")
    assert a("source_edit", action="add", query="10.1/rain", **edit)["added"] is False
    only = a("source_edit", action="add", title="Lecture Notes", **edit)
    assert only["key"] == "lecture" and only["pdf"] == "none"
    assert a.fail("source_edit", action="get_pdf", source="lecture", **edit)["code"] == "no_doi"
    assert a.fail("source_edit", action="get_pdf", source="hill2019", **edit)["code"] == "no_pdf"
    a("source_edit", action="rename", source="lecture", title="Lecture Notes, Part 1", **edit)
    assert a("source_edit", action="rename", source="hill2019", to="hill", **edit) == {"key": "hill", "changed_texts": 1}
    assert "@hill\n" in a("read", path="/Report/Main")["content"]
    assert b"title = {Lecture Notes, Part 1}" in c.get(f"/api/projects/{pid}/files/refs.bib").content
    assert a("source_edit", action="assign_pdf", source="rain2021", to="lecture", **edit)["source"] == "lecture"
    gone = a("source_edit", action="remove_pdf", source="lecture", **edit)
    a("source_edit", action="restore", id=gone["trash_id"], **edit)
    gone = a("source_edit", action="remove", source="lecture", **edit)
    assert b"lecture" not in c.get(f"/api/projects/{pid}/files/refs.bib").content
    a("source_edit", action="restore", id=gone["trash_id"], **edit)
    back, = a("sources", query="lecture", **edit)["sources"]
    assert back["pdf"]["id"] == new["pdf"]


def test_an_upload_without_a_source_becomes_one(lab, monkeypatch):
    c, pid, a = lab
    link = a("source_edit", project="/Report", action="upload_pdf")
    assert put(c, link, b"no pdf").json()["detail"]["code"] == "not_pdf"
    assert put(c, link).status_code == 404  # used up
    r = put(c, a("source_edit", project="/Report", action="upload_pdf"))
    assert r.status_code == 200, r.text
    assert r.json()["key"] == "green" and r.json()["title"].startswith("Green Roofs at Work: Ten Summers")
    assert b"@misc{green," in c.get(f"/api/projects/{pid}/files/refs.bib").content


def test_one_work_in_two_files(lab):
    c, pid, a = lab
    assert put_file(c, pid, "two.bib", BIB.replace(b"hill2019", b"roofs")).status_code == 200
    pdf = attach(c, a)
    work, = a("sources", project="/Report")["sources"]
    assert [e["key"] for e in work["entries"]] == ["hill2019", "roofs"] and work["pdf"]["id"] == pdf
    assert a.fail("source_edit", project="/Report", action="remove", source="roofs")["code"] == "ambiguous"
    a("source_edit", project="/Report", action="remove", source="hill2019", file="/Report/refs.bib")
    work, = a("sources", project="/Report")["sources"]
    assert [e["key"] for e in work["entries"]] == ["roofs"] and work["pdf"]["id"] == pdf  # follows the DOI


def test_rights(lab):
    c, pid, a = lab
    attach(c, a)
    reader, proposer = make_agent(c, role="reader", name="r"), make_agent(c, mode="propose", name="p")
    assert reader("sources", project="/Report")["sources"] and reader.fail("source_edit", project="/Report", action="remove", source="hill2019")["code"] == "forbidden"
    assert proposer.fail("source_edit", project="/Report", action="add", title="X")["code"] == "forbidden"
    assert proposer("source_edit", project="/Report", action="note", source="hill2019", quote="Deeper soil")["page"] == 2  # like a comment
    members(c, pid, "bob")
    login(c, "alice")
    assert a.fail("source_edit", project="/Report", action="remove", source="hill2019")["code"] == "forbidden"  # auto: proposals in a shared project
    register_user(c, "eve")
    assert make_agent(c, name="e").fail("sources", project="/Report@alice")["code"] == "not_found"


def test_find_passes_the_filters(lab, monkeypatch):
    _, _, a = lab
    asked = []

    async def search(q: str, f: paper_search.Filters, page: int) -> dict[str, Any]:
        asked.append((q, f.year_from, f.types, f.free_pdf, page))
        return {"papers": [{"id": "W1"}], "total": 1, "more": False}

    monkeypatch.setattr(paper_search, "search", search)
    assert a("sources", action="find", query="rain", filters={"year_from": 2020, "types": ["review"], "free_pdf": True, "page": 2})["papers"] == [{"id": "W1"}]
    assert asked == [("rain", 2020, ("review",), True, 2)]


def test_a_passage_is_found_across_spaces_and_hyphens():
    assert pdf_text.locate("the plan-\nted roof", "planted  roof") == (4, 18)
    assert pdf_text.locate("the roof", "sky") is None
    assert pdf_text.find_doi("see https://doi.org/10.1234/ab.c(5). x") == "10.1234/ab.c(5)"


def test_an_agent_cannot_break_a_bib_file(lab):
    c, pid, a = lab
    path, broken = "/Report/refs.bib", "@book{x,\n  title = {Open,\n}\n"
    said = a.fail("write", path=path, content=broken, force=True)
    assert said["code"] == "bib_invalid"
    assert a.fail("write", path="/Report/new.bib", content=broken)["code"] == "bib_invalid"
    assert a.fail("edit", path=path, edits=[{"old": "author = {Hill, Ann},", "new": "author = {Hill, Ann}"}])["code"] == "bib_invalid"
    assert a.fail("propose", project="/Report", ops=[{"op": "write", "path": path, "content": broken, "force": True}])["code"] == "bib_invalid"
    link = a("upload", path="/Report/up.bib")
    assert put(c, link, broken.encode()).json()["detail"]["code"] == "bib_invalid"
    assert c.get(f"/api/projects/{pid}/files/refs.bib").content == BIB
    assert put_file(c, pid, "old.bib", broken.encode()).status_code == 200  # came that way, for example with Git
    a("edit", path="/Report/old.bib", edits=[{"old": "{Open", "new": "{Still"}])  # not yet right, but no worse
    a("edit", path="/Report/old.bib", edits=[{"old": "{Still", "new": "{Closed}"}])
