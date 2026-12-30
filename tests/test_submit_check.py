"""Check before submitting (POST /api/docs/{id}/submit-check): what the compiler says about a document."""
import io
import shutil
from pathlib import Path

import pytest
from conftest import login, make_doc, project_of, put_file, register_user
from fastapi import HTTPException
from PIL import Image

from backend import render
from backend.services import picture_dpi, submit_check

needs_typst = pytest.mark.skipif(not shutil.which("typst"), reason="needs the typst CLI")
FONT = '#set text(font: "Libertinus Serif")\n'


def picture(size=(300, 200), seed=80, fmt="PNG") -> bytes:
    out = io.BytesIO()
    Image.effect_noise(size, seed).convert("RGB").save(out, fmt)
    return out.getvalue()


def names(rows) -> list[tuple]:
    return [(d["file"], d["line"], d["col"], d["message"]) for d in rows]


def test_parse_reads_places_of_both_systems(tmp_path):
    base = tmp_path.resolve()
    lines = [f"{base / 'my part' / 'one.typ'}:3:7: error: file not found (searched at {base / 'my part' / 'x.png'})",
             f"\\\\?\\{base / 'one.typ'}:1:2: warning: unknown font family: foo", "refs.bib:1:15: error: failed to parse BibLaTeX (expected comma)",
             "@preview/a:1.0.0/lib.typ:4:5: error: broken", "warning: layout did not converge", "  hint: nothing"]
    rows = submit_check.parse("\n".join(lines), tmp_path)
    assert names(rows) == [("my part/one.typ", 3, 7, "file not found"), ("one.typ", 1, 2, "unknown font family: foo"),
                           ("refs.bib", 1, 15, "failed to parse BibLaTeX (expected comma)"), ("@preview/a:1.0.0/lib.typ", 4, 5, "broken"), ("", 0, 0, "layout did not converge")]


def test_placed_follows_the_matrix_and_skips_text():
    content = b"q 2 0 0 3 10 20 cm/x0 Do\nQ (q 9 0 0 9 0 0 cm /no Do \\) ) Tj q 1 0 0 1 5 5 cm q 4 0 0 4 0 0 cm /x1 Do Q /x2 Do Q"
    assert list(picture_dpi.placed(content)) == [("x0", (2, 0, 0, 3, 10, 20)), ("x1", (4, 0, 0, 4, 5, 5)), ("x2", (1, 0, 0, 1, 5, 5))]


@needs_typst
def test_errors_of_all_files_and_no_pdfa_verdict():
    files = [("chapters/one two.typ", b"@gone"), ("chapters/__doc__.typ", b"")]
    out = submit_check.check('@lost\n#include "one two.typ"\n#set text(font: "No Such Font")\nHi', files)
    assert names(out["errors"]) == [("chapters/__doc__.typ", 1, 0, "label `<lost>` does not exist in the document"),
                                    ("chapters/one two.typ", 1, 0, "label `<gone>` does not exist in the document")]
    assert [d["message"] for d in out["warnings"]] == ["unknown font family: no such font"]
    assert out["pdfa"] is None and out["pictures"] is None


@needs_typst
def test_clean_document_and_pdfa_reasons():
    out = submit_check.check(FONT + "= Title\nText", [])
    assert (out["errors"], out["warnings"], out["pdfa"], out["pictures"]) == ([], [], [], [])
    out = submit_check.check(FONT + '#pdf.attach("a.txt")\nText', [("a.txt", b"x")])
    assert out["errors"] == [] and out["pictures"] == []  # only the standard is in the way
    assert names(out["pdfa"]) == [("__doc__.typ", 2, 1, "document contains an attached file")]


@needs_typst
def test_resolution_counts_at_the_printed_size():
    files = [("a.png", picture()), ("img/b.png", picture()), ("c.jpg", picture(fmt="JPEG")), ("sharp.png", picture((900, 600)))]
    text = """#image("a.png", width: 10cm) #image("a.png", width: 3cm)
#rotate(30deg, image("img/b.png", width: 8cm))
#pagebreak()
#box(width: 4cm, height: 9cm, image("c.jpg", width: 100%, height: 100%, fit: "cover"))
#image("sharp.png", width: 10cm)"""
    rows = submit_check.check(FONT + text, files)["pictures"]
    assert [(r["path"], r["page"], r["dpi"]) for r in rows] == [("a.png", 1, 76), ("img/b.png", 1, 95), ("c.jpg", 2, 56)]


@needs_typst
def test_reviewer_gets_the_check_and_strangers_do_not(c):
    register_user(c, "alice")
    did = make_doc(c, "Thesis", content='#include "part.typ"\n@a')
    pid = project_of(c, did)
    put_file(c, pid, "part.typ", b"Hello")
    put_file(c, pid, "refs.bib", b"@book{a}")
    register_user(c, "bob")
    assert c.post(f"/api/docs/{did}/submit-check").status_code in (403, 404)
    login(c, "alice")
    assert c.post(f"/api/projects/{pid}/members", json={"username": "bob", "role": "reviewer"}).status_code == 200
    login(c, "bob")
    out = c.post(f"/api/docs/{did}/submit-check").json()
    assert out["failed"] == "" and out["text"].startswith("#include") and out["entry"] == "__doc__.typ"
    assert sorted(f["path"] for f in out["texts"]) == ["part.typ", "refs.bib"] == sorted(out["files"])
    assert names(out["errors"]) == [("__doc__.typ", 2, 0, "label `<a>` does not exist in the document")]


def test_without_a_compiler_the_texts_still_arrive(c, monkeypatch):
    register_user(c, "alice")
    did = make_doc(c, "Thesis", content="TODO")

    def missing(*_):
        raise HTTPException(500, "typst CLI missing (Dockerfile installs it)")

    monkeypatch.setattr(submit_check, "run", missing)
    out = c.post(f"/api/docs/{did}/submit-check").json()
    assert out["failed"].startswith("typst CLI missing") and out["text"] == "TODO" and out["pdfa"] is None


def test_unreadable_pdf_is_no_all_clear(tmp_path: Path):
    (tmp_path / "out.pdf").write_bytes(b"%PDF-broken")
    assert picture_dpi.low(tmp_path, tmp_path / "out.pdf") is None


def test_compiler_service_knows_the_check():
    from backend import compiler
    assert compiler.OPERATIONS["submit_check"] is submit_check.check
    assert render._entry([("a/__doc__.typ", b"")]) == "a/__doc__.typ"


def test_ignored_rows_belong_to_the_document_and_its_authors(c, monkeypatch):
    monkeypatch.setattr(submit_check, "run", lambda *_: {"errors": [], "warnings": [], "pdfa": [], "pictures": []})
    register_user(c, "alice")
    did = make_doc(c, "Thesis", content="Hi")
    other = make_doc(c, "Other", content="Hi")
    register_user(c, "bob")
    url = f"/api/docs/{did}/submit-check"
    assert c.put(url + "/ignored", json={"item": "note||TODO", "on": True}).status_code in (403, 404)
    login(c, "alice")
    assert c.post(f"/api/projects/{project_of(c, did)}/members", json={"username": "bob", "role": "reviewer"}).status_code == 200
    for _ in range(2):  # a second click changes nothing
        assert c.put(url + "/ignored", json={"item": "note||TODO", "on": True}).status_code == 200
    login(c, "bob")
    assert c.post(url).json()["ignored"] == ["note||TODO"]
    assert c.put(url + "/ignored", json={"item": "note||TODO", "on": False}).status_code == 403
    login(c, "alice")
    assert c.post(f"/api/docs/{other}/submit-check").json()["ignored"] == []
    assert c.put(url + "/ignored", json={"item": "note||TODO", "on": False}).status_code == 200
    assert c.post(url).json()["ignored"] == []


def test_an_export_and_a_check_do_not_wait_for_each_other(c, monkeypatch):
    from backend.services import locks

    register_user(c, "alice")
    did = make_doc(c, "Report", content="= Hi")
    monkeypatch.setattr(submit_check, "run", lambda *a: {"errors": [], "warnings": [], "pdfa": [], "pictures": []})
    with locks._export_lock("alice"):
        assert c.post(f"/api/docs/{did}/submit-check").status_code == 200
    with locks._named_lock("check:alice"):
        assert c.post(f"/api/docs/{did}/submit-check").status_code == 429
        assert c.post(f"/api/docs/{did}/export", params={"format": "zip"}).status_code == 200
