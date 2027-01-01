"""2C export options: pdf_standard / pages / ppi via server CLI.

CLI is faked (no typst binary needed): _fake records the argv so tests can
assert --pdf-standard/--pages/--ppi, then writes canned page files.
"""
from conftest import login, make_doc, project_of, register_user

from backend import render as t

SEEN: list = []


class _FakeProc:
    def __init__(self, rc=0, err=b""):
        self.returncode = rc
        self.stderr = err
        self.stdout = b""


def _fake(cmd, **kw):
    from pathlib import Path

    SEEN.append(list(cmd))
    cwd = Path(kw.get("cwd", "."))
    fmt = cmd[cmd.index("--format") + 1]
    if fmt == "pdf":
        (cwd / "out.pdf").write_bytes(b"%PDF-1.7-fake")
    elif fmt in ("svg", "png"):  # the output template of the command, as the real CLI writes it
        target = cwd / cmd[-1].replace("{p}", "1")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"<svg>fake</svg>" if fmt == "svg" else b"\x89PNG-fake")
    return _FakeProc(0, b"")


def _patch(monkeypatch):
    import subprocess as _sp

    del SEEN[:]
    monkeypatch.setattr(_sp, "run", _fake)
    monkeypatch.setattr(t.shutil, "which", lambda *a, **k: "/usr/bin/typst")


def test_pdf_standard_passed_to_cli(c, monkeypatch):
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    _patch(monkeypatch)
    r = c.post(f"/api/docs/{did}/export", params={"format": "pdf", "pdf_standard": "a-2b"})
    assert r.status_code == 200, r.text
    assert "--pdf-standard" in SEEN[-1] and "a-2b" in SEEN[-1]


def test_pdf_standard_default_absent(c, monkeypatch):
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    _patch(monkeypatch)
    assert c.post(f"/api/docs/{did}/export", params={"format": "pdf"}).status_code == 200
    assert "--pdf-standard" not in SEEN[-1]


def test_pdf_standard_bad_400(c):
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    assert c.post(f"/api/docs/{did}/export", params={"format": "pdf", "pdf_standard": "a-9z"}).status_code == 400
    assert c.post(f"/api/docs/{did}/export", params={"format": "svg", "pdf_standard": "a-2b"}).status_code == 400


def test_pages_passed_to_cli(c, monkeypatch):
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    _patch(monkeypatch)
    r = c.post(f"/api/docs/{did}/export", params={"format": "pdf", "pages": "1-2"})
    assert r.status_code == 200, r.text
    assert "--pages" in SEEN[-1] and "1-2" in SEEN[-1]


def test_pages_bad_400(c):
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    assert c.post(f"/api/docs/{did}/export", params={"format": "pdf", "pages": "abc"}).status_code == 400
    assert c.post(f"/api/docs/{did}/export", params={"format": "pdf", "pages": "1--2"}).status_code == 400


def test_png_ppi_passed_to_cli(c, monkeypatch):
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    _patch(monkeypatch)
    r = c.post(f"/api/docs/{did}/export", params={"format": "png", "ppi": 300})
    assert r.status_code == 200, r.text
    assert "--ppi" in SEEN[-1] and "300" in SEEN[-1]


def test_png_ppi_bad_400(c):
    del SEEN[:]
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    assert c.post(f"/api/docs/{did}/export", params={"format": "png", "ppi": 9999}).status_code == 400
    assert c.post(f"/api/docs/{did}/export", params={"format": "png", "ppi": 71}).status_code == 400
    assert c.post(f"/api/docs/{did}/export", params={"format": "png", "ppi": "abc"}).status_code == 400
    assert not SEEN, "400 must happen before any compile"


def test_png_ppi_bounds_ok(c, monkeypatch):
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    _patch(monkeypatch)
    assert c.post(f"/api/docs/{did}/export", params={"format": "png", "ppi": 72}).status_code == 200
    assert "--ppi" in SEEN[-1] and "72" in SEEN[-1]
    assert c.post(f"/api/docs/{did}/export", params={"format": "png", "ppi": 300}).status_code == 200


def test_option_format_mismatch_400(c):
    del SEEN[:]
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    assert c.post(f"/api/docs/{did}/export", params={"format": "zip", "pdf_standard": "a-2b"}).status_code == 400
    assert c.post(f"/api/docs/{did}/export", params={"format": "zip", "pages": "1-2"}).status_code == 400
    assert c.post(f"/api/docs/{did}/export", params={"format": "pdf", "ppi": 300}).status_code == 400
    assert not SEEN, "400 must happen before any compile"


def test_pages_spaces_ok(c, monkeypatch):
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    _patch(monkeypatch)
    r = c.post(f"/api/docs/{did}/export", params={"format": "pdf", "pages": "1-2, 5"})
    assert r.status_code == 200, r.text
    assert "1-2,5" in SEEN[-1]


def test_pdf_standard_case_insensitive(c, monkeypatch):
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    _patch(monkeypatch)
    r = c.post(f"/api/docs/{did}/export", params={"format": "pdf", "pdf_standard": "A-2B"})
    assert r.status_code == 200, r.text
    assert "a-2b" in SEEN[-1]


def test_settings_are_saved_by_authors_and_read_by_every_member(c, monkeypatch):
    register_user(c, "alice")
    did = make_doc(c, "Rpt", content="= Hi")
    pid = project_of(c, did)
    read = lambda d=did: c.get(f"/api/docs/{d}").json()["export_settings"]  # noqa: E731
    save = lambda fmt, **values: c.put(f"/api/docs/{did}/export-settings/{fmt}", json=values).status_code  # noqa: E731
    assert read() == {}
    assert save("pdf", pdf_standard="A-2B", pages="1-2, 5") == save("png", ppi=300) == 200
    want = {"pdf": {"pdf_standard": "a-2b", "pages": "1-2,5", "ppi": 0}, "png": {"pdf_standard": "", "pages": "", "ppi": 300}}
    assert read() == want
    assert save("pdf", pages="abc") == save("pdf", pdf_standard="a-9z") == save("png", ppi=9999) == save("zip") == 400
    _patch(monkeypatch)
    assert c.post(f"/api/docs/{did}/export", params={"format": "pdf"}).status_code == 200
    assert "--pages" not in SEEN[-1]  # saved pages never shorten an export that names none

    copy = c.post(f"/api/docs/{did}/duplicate").json()["id"]
    other = c.post(f"/api/projects/{pid}/transfer", json={"kind": "document", "doc_id": did, "target_project_id": pid, "duplicate": True}).json()["doc_id"]
    assert read(copy) == read(other) == want

    register_user(c, "bob")
    assert save("pdf") == 404
    login(c, "alice")
    assert c.post(f"/api/projects/{pid}/members", json={"username": "bob", "role": "reviewer"}).status_code == 200
    login(c, "bob")
    assert save("pdf") == 403 and read() == want
