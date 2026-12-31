"""Export routes (ZIP and single-document export)."""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
import zipfile
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend import config, db, deps
from backend.constants import EXPORT_MAX, UPLOAD_MAX
from backend.services.locks import _export_lock, _named_lock

log = logging.getLogger("typst.main")

router = APIRouter()

MAX_IGNORED = 1000  # rows of the check before submitting, per document


def zip_name(s: str) -> str:
    n = re.sub(r"[^A-Za-z0-9_.-]+", "_", s.strip())[:80].strip("._") or "document"
    return n


def prune_old_exports(max_age_s: int = 86400) -> None:
    try:
        data_dir = config.load().DATA_DIR
    except Exception:
        data_dir = deps.ROOT / "data"
    exp = data_dir / "exports"
    try:
        cut = datetime.now(UTC).timestamp() - max_age_s
        for p in exp.glob("job_*.zip"):
            try:
                if p.is_file() and p.stat().st_mtime < cut:
                    p.unlink()
            except OSError:
                logging.getLogger(__name__).warning("prune export failed: %s", p)
        for p in data_dir.glob("tmp*.zip"):
            try:
                if p.is_file() and p.stat().st_mtime < cut:
                    p.unlink()
            except OSError:
                logging.getLogger(__name__).warning("prune export-tmp failed: %s", p)
    except OSError as e:
        logging.getLogger(__name__).warning("prune exports failed: %s", e)


@router.get("/api/export.zip")
def export_zip(req: Request, background: BackgroundTasks, user: str = Depends(deps.me)) -> Response:
    deps.limited(req, "export")
    o = req.headers.get("origin", "") or req.headers.get("referer", "")
    if o:
        host = (req.headers.get("host", "") or "").split(",")[-1].strip().lower()
        if urlparse(o).netloc.lower() != host:
            log.warning("csrf-block %s", req.url.path)
            raise HTTPException(403, "Forbidden")
    # Defense in depth for this cookie-authed download: a cross-site top-level
    # navigation cannot carry the session usefully, so reject it when the
    # browser tells us where the request comes from. Only enforced when the
    # header is present (curl/TestClient send none).
    sfs = (req.headers.get("sec-fetch-site", "") or "").strip().lower()
    if sfs and sfs not in ("same-origin", "same-site", "none"):
        log.warning("csrf-block %s (sec-fetch-site=%s)", req.url.path, sfs)
        raise HTTPException(403, "Forbidden")
    lock = _export_lock(user)
    if not lock.acquire(blocking=False):
        raise HTTPException(429, "Export already running")
    try:
        return _export_zip(req, background, user)
    finally:
        lock.release()


def _export_zip(req: Request, background: BackgroundTasks, user: str) -> Response:
    """Full backup: every own project as projects/<id>/ (documents as <folder>/<Title>.typ next to the
    project files at their paths, so each folder compiles unpacked, and its .git when it has Git history) plus templates/."""
    from backend.services import project_files

    prune_old_exports()
    con = db.connect()
    try:
        docs = [dict(r) for r in con.execute("SELECT d.id, d.title, d.content, d.folder, d.project_id FROM docs d JOIN projects p ON p.id=d.project_id "
                                             "WHERE p.owner=? AND d.trashed=0 ORDER BY d.project_id, d.folder, d.title", (user,)).fetchall()]
        files = [dict(r) for r in con.execute("SELECT f.project_id, f.path, f.size FROM project_files f JOIN projects p ON p.id=f.project_id "
                                              "WHERE p.owner=? AND p.archived=0 ORDER BY f.project_id, f.path", (user,)).fetchall()]
        tpls = [dict(r) for r in con.execute("SELECT name, content FROM templates WHERE owner=? ORDER BY name",
                                             (user,)).fetchall()]
    finally:
        con.close()
    pre_bytes = sum(len((t["content"] or "").encode("utf-8")) for t in tpls) + sum(len(d["content"].encode("utf-8")) for d in docs)
    pre_bytes += sum(f["size"] for f in files if f["size"] <= UPLOAD_MAX)
    if pre_bytes > EXPORT_MAX:
        raise HTTPException(413, "Export too large (max 100 MB)")
    deps.get_files_dir().parent.mkdir(parents=True, exist_ok=True)
    try:
        tmp = tempfile.NamedTemporaryFile(delete=False, dir=deps.get_files_dir().parent, suffix=".zip")
        tmp.close()
    except OSError as e:
        log.warning("export tmp failed: %s", e)
        raise HTTPException(503, "Export busy, try again") from e
    try:
        used = set()
        total = 0
        skipped: list[str] = []

        def add(z: zipfile.ZipFile, name: str, data: bytes) -> None:
            nonlocal total
            if name.lower() in used:
                skipped.append(name)
                return
            used.add(name.lower())
            total += len(data)
            if total > EXPORT_MAX:
                raise HTTPException(413, "Export too large (max 100 MB)")
            z.writestr(name, data)

        with zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_DEFLATED) as z:
            for d in docs:
                prefix = "projects/" + d["project_id"] + "/" + ((d["folder"] + "/") if d["folder"] else "")
                add(z, prefix + zip_name(d["title"]) + ".typ", project_files.doc_text(d["id"], d["content"]).encode("utf-8"))
            for f in files:
                name = "projects/" + f["project_id"] + "/" + f["path"]
                if f["size"] > UPLOAD_MAX:
                    skipped.append(name)
                    continue
                try:
                    add(z, name, project_files.store.get(f["project_id"], f["path"]))
                except OSError as e:
                    log.warning("export write gone %s: %s", name, e)
            from backend.services import project_git
            for pid in sorted({d["project_id"] for d in docs} | {f["project_id"] for f in files}):
                for name, content in project_git.export_files(pid).items():
                    add(z, "projects/" + pid + "/" + name, content)
            for t in tpls:
                raw = (t["name"] or "").strip()
                stem, dot, ext = raw.rpartition(".")
                base = zip_name(stem if dot and ext.lower() in ("typ", "bib", "csv") else raw)
                suffix = "." + ext.lower() if dot and ext.lower() in ("typ", "bib", "csv") else ".typ"
                name, i = base, 2
                while ("templates/" + name + suffix).lower() in used:
                    name, i = f"{base} {i}", i + 1
                add(z, "templates/" + name + suffix, (t["content"] or "").encode("utf-8"))
            if skipped:
                z.writestr("SKIPPED.txt", "Files left out (oversized or same name as another file):\n" + "\n".join(skipped) + "\n")
        background.add_task(os.unlink, tmp.name)
        return FileResponse(tmp.name, media_type="application/zip",
                            filename="typst-backup.zip", background=background)
    except Exception as e:
        if not isinstance(e, HTTPException):
            log.warning("export failed")
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise


def _project_of(doc_id: str) -> str:
    con = db.connect()
    try:
        row = con.execute("SELECT project_id FROM docs WHERE id=?", (doc_id,)).fetchone()
    finally:
        con.close()
    return row["project_id"] if row else ""


@router.post("/api/docs/{doc_id}/submit-check")
def submit_check_doc(doc_id: str, req: Request, user: str = Depends(deps.me)) -> dict:
    """"Check before submitting": what the compiler says (services/submit_check.py), and the texts it read, so that the
    browser looks at the same state. Read-only, for every role; shares the rate limit of the export, one check per user at a time."""
    from backend import render
    from backend.services import project_files, submit_check

    deps.limited(req, "export_doc", user)
    deps.check_doc_id(doc_id)
    deps.need_access(user, doc_id)
    lock = _named_lock(f"check:{user}")
    if not lock.acquire(blocking=False):
        raise HTTPException(429, "Check already running")
    try:
        main_text, files, _ = render._collect_export_source(doc_id, user)
        entry = render._entry(files)
        project_id = _project_of(doc_id)
        # A fix made in a .typ file a second ago counts, also before its live room has saved it.
        files = [(name, project_files.read(project_id, name) if name != entry and name.lower().endswith((".typ", ".bib")) else data) for name, data in files]
        result: dict[str, Any]
        try:
            result = {**submit_check.run(main_text, files), "failed": ""}
        except HTTPException as e:  # no compiler, busy or out of time: the texts can still be read
            log.warning("submit check without compiler: %s", e.detail)
            result = {"errors": [], "warnings": [], "pdfa": None, "pictures": None, "failed": str(e.detail)}
    finally:
        lock.release()
    con = db.connect()
    try:
        ignored = [r["item"] for r in con.execute("SELECT item FROM check_ignored WHERE doc_id=?", (doc_id,))]
    finally:
        con.close()
    texts = [{"path": name, "text": data.decode("utf-8", "replace")} for name, data in files
             if name != entry and name.lower().endswith((".typ", ".bib"))]
    return {**result, "entry": entry, "text": main_text, "texts": texts, "files": [name for name, _ in files if name != entry], "ignored": ignored}


class Ignored(BaseModel):
    item: str = Field(min_length=1, max_length=600)
    on: bool


@router.put("/api/docs/{doc_id}/submit-check/ignored")
def ignore_check_row(doc_id: str, b: Ignored, req: Request, user: str = Depends(deps.me)) -> dict:
    """Leave a row out of the check, or show it again. For everybody who opens the document, so only its authors decide."""
    deps.limited(req, "comments")
    deps.check_doc_id(doc_id)
    deps.need_edit(user, doc_id)
    with db.tx() as con:
        if deps._tx_role(con, user, doc_id) not in ("owner", "editor"):
            raise HTTPException(403, "Reviewer can only comment")
        if not b.on:
            con.execute("DELETE FROM check_ignored WHERE doc_id=? AND item=?", (doc_id, b.item))
        elif con.execute("SELECT COUNT(*) FROM check_ignored WHERE doc_id=?", (doc_id,)).fetchone()[0] >= MAX_IGNORED:
            raise HTTPException(409, "Too many ignored rows")
        else:
            con.execute("INSERT OR IGNORE INTO check_ignored(doc_id, item) VALUES(?,?)", (doc_id, b.item))
    return {"ok": True}


class ExportSettings(BaseModel):
    pdf_standard: str = ""
    pages: str = ""
    ppi: int = 0


@router.put("/api/docs/{doc_id}/export-settings/{fmt}")
def save_export_settings(doc_id: str, fmt: Literal["pdf", "png", "svg"], b: ExportSettings, req: Request, user: str = Depends(deps.me)) -> dict:
    """What the export dialog starts with, for everybody who opens the document, so only its authors decide.
    The export below never reads it: without `pages` the file is complete."""
    from backend import render

    deps.limited(req, "comments")
    deps.check_doc_id(doc_id)
    value = {"pdf_standard": render._check_pdf_standard(b.pdf_standard), "pages": render._check_export_pages(b.pages),
             "ppi": render._check_export_ppi(b.ppi) if b.ppi else 0}
    with db.tx() as con:
        if deps._tx_role(con, user, doc_id) not in ("owner", "editor"):
            raise HTTPException(403, "Reviewer can only comment")
        con.execute("UPDATE docs SET export_settings=json_set(export_settings, ?, json(?)) WHERE id=?", ("$." + fmt, json.dumps(value), doc_id))
    return {"ok": True}


@router.post("/api/docs/{doc_id}/export")
def export_doc(doc_id: str, req: Request, format: str = "pdf", pdf_standard: str = "none",
               pages: str = "", ppi: str = "", user: str = Depends(deps.me)) -> Response:
    """Per-doc export via typst CLI (W2-A, MCP `export` parity).

    ?format=pdf|svg|png|zip|docx|tex. pdf = full multi-page PDF; svg/png = the single
    page directly, or a ZIP of all pages for multi-page docs; zip = source
    bundle (Title.typ + sources at root paths, directly renderable);
    docx/tex = converted (services/doc_export.py), with what the reader
    has to check as JSON in X-Export-Issues: [{code, count}].
    Read-only: any role with access may export (reviewer included). Own
    `export_doc` rate scope (isolated from the full `export.zip` backup);
    per-user `_export_lock` (429 while one runs). Sync endpoint: runs in a
    worker thread, the blocking CLI call never touches the event loop (B13).
    Compile errors -> 422 with diagnostics, missing typst -> 500, oversize
    -> 413. No migration. (MCP `export` shares the pipeline via op_export
    under the `mcp` scope, like `view`.) The compile root (document at
    <folder>/__doc__.typ, every project file at its path) is collected once in
    `_collect_export_source`, so REST/MCP/view all compile the same set.

    Options (CLI-only, the WASM bundle cannot do them): pdf_standard =
    none|1.7|2.0|a-1b|a-2b|a-3b|a-2u|a-3u|ua-1 (pdf only, typst 0.15.1
    --pdf-standard), pages like 1-3,5 (pdf/svg/png, --pages), ppi 72-300
    (png only, --ppi). Bad values -> 400 before any compile.
    """
    from backend import render as _mt
    from backend.services import doc_export

    deps.limited(req, "export_doc", user)
    deps.check_doc_id(doc_id)
    deps.need_access(user, doc_id)
    fmt = _mt._check_export_format(format)  # single source (same 400 as MCP)
    std = _mt._check_pdf_standard(pdf_standard)
    pg = _mt._check_export_pages(pages)
    res = _mt._parse_export_ppi(ppi)  # str param: non-numeric -> 400, not 422
    headers = {}
    con = db.connect()
    try:
        row = con.execute("SELECT title FROM docs WHERE id=?", (doc_id,)).fetchone()
    finally:
        con.close()
    if not row:
        raise HTTPException(404, "Doc gone")
    lock = _export_lock(user)
    if not lock.acquire(blocking=False):
        raise HTTPException(429, "Export already running")
    t_collect = time.perf_counter()
    try:
        main_text, files, skipped = _mt._collect_export_source(doc_id, user)
        collect_ms = (time.perf_counter() - t_collect) * 1000
        _mt._LAST_PERF.entry = None
        if fmt in doc_export.MIMES:
            payload, mime, filename, issues = doc_export.convert_doc(user, row["title"], main_text, files, fmt, bool(std or pg or res))
            headers["X-Export-Issues"] = json.dumps(issues)
        else:
            payload, mime, filename = _mt.build_export_payload(
                row["title"], main_text, files, fmt, skipped, std, pg, res)
        timing = _mt.format_server_timing(collect_ms, getattr(_mt._LAST_PERF, "entry", None))
    finally:
        lock.release()
    return Response(content=payload, media_type=mime,
                    headers={**headers, "Content-Disposition": f'attachment; filename="{filename}"',
                             "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
                             "Server-Timing": timing})
