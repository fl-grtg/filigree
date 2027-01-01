"""Static frontend delivery."""
from __future__ import annotations

import gzip
import mimetypes
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from backend import deps

router = APIRouter()


FRONT_FILES = deps.IMMUTABLE_SHELL  # one asset set: served files = immutable-cache files


_GZ: dict[Path, tuple[int, bytes]] = {}  # path -> (mtime_ns, gzip body): one version per file, a rebuilt index.html replaces its entry
_GZ_LOCK = threading.Lock()  # one compression at a time: parallel cold requests never compress the same 30 MB compiler twice


def _gz(p: Path) -> bytes:
    """Once per file and version (vendor/ is ~44 MB, ~18 MB compressed), not per client."""
    m = p.stat().st_mtime_ns
    with _GZ_LOCK:
        hit = _GZ.get(p)
        if not hit or hit[0] != m:
            hit = _GZ[p] = (m, gzip.compress(p.read_bytes(), 6, mtime=0))
        return hit[1]


def _serve(p: Path, req: Request) -> Response:
    """Only static files are compressed: API answers can carry secrets next to reflected input (BREACH)."""
    if "gzip" in req.headers.get("accept-encoding", "") and "range" not in req.headers and p.suffix not in (".png", ".woff", ".woff2"):
        return Response(_gz(p), media_type=mimetypes.guess_type(p.name)[0],
                        headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
    return FileResponse(str(p), headers={"Vary": "Accept-Encoding"})


@router.get("/")
@router.get("/settings")
@router.get("/settings/{rest:path}")
@router.get("/d/{rest:path}")
@router.get("/p/{rest:path}")
@router.get("/m/{rest:path}")
@router.get("/t/{rest:path}")
def frontend_root(req: Request) -> Response:
    """One page for every place in the editor: the browser reads the address, this server never looks at it."""
    try:
        return _serve(deps.ROOT / "index.html", req)
    except (FileNotFoundError, RuntimeError, OSError):
        raise HTTPException(404, "Not found") from None


@router.get("/admin")
@router.get("/admin/{rest:path}")
@router.get("/set-password")
def frontend_admin(req: Request) -> Response:
    """One small page for both. It holds no data: /api/admin checks who asks."""
    try:
        return _serve(deps.ROOT / "admin.html", req)
    except (FileNotFoundError, RuntimeError, OSError):
        raise HTTPException(404, "Not found") from None


@router.get("/vendor/{name}")
def frontend_vendor(name: str, req: Request) -> Response:
    if name in deps.VENDOR_FILES:
        p = deps.ROOT / "vendor" / name
        if p.is_file():
            try:
                return _serve(p, req)
            except (FileNotFoundError, RuntimeError, OSError):
                pass
    raise HTTPException(404, "Not found")


@router.get("/push-sw.js")
def push_worker() -> Response:
    return FileResponse(deps.ROOT / "web" / "push-sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


@router.get("/{name}")
def frontend_file(name: str, req: Request) -> Response:
    if name in FRONT_FILES:
        p = deps.ROOT / "web" / "static" / name
        if p.is_file():
            try:
                return _serve(p, req)
            except (FileNotFoundError, RuntimeError, OSError):
                pass
    raise HTTPException(404, "Not found")
