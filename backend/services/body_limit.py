"""Caps request bodies while they arrive, declared length or not, before any route or schema buffers them."""
from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from backend import auth, config, deps
from backend.constants import MAX_REQUEST_BYTES, PROJECT_ZIP_MAX

log = logging.getLogger("typst.main")

ANONYMOUS_MAX = 1024 * 1024  # login, registration and the like; anything larger needs a session


def _limit(method: str, path: str) -> int:
    if method == "POST" and (path in ("/api/zip-preview", "/api/docs/import-zip")
                             or re.fullmatch(r"/api/projects/[^/]+/import-zip", path)):
        return PROJECT_ZIP_MAX + 1024 * 1024  # multipart headers and document selection
    if method == "PUT" and re.fullmatch(r"/api/projects/[^/]+/source-pdfs", path):
        return config.load().MAX_SOURCE_PDF_BYTES
    if method == "PUT" and re.fullmatch(r"/api/transfer/[^/]+", path):
        return max(MAX_REQUEST_BYTES, config.load().MAX_SOURCE_PDF_BYTES)
    return MAX_REQUEST_BYTES


class BodyLimit:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path = scope.get("path", "")
        mcp = path == "/mcp" or path.startswith("/mcp/")
        if scope["type"] != "http" or not (mcp or path.startswith("/api/")):
            await self.app(scope, receive, send)
            return
        req = Request(scope)
        limit = _limit(req.method, path)
        # No session here: transfer links check their one-time token before the body, the MCP library caps its own bodies at a few MB.
        signed_in = mcp or path.startswith("/api/transfer/")
        seen, started, refused = 0, False, False

        async def check(size: int) -> None:
            nonlocal signed_in
            if size > ANONYMOUS_MAX and not signed_in:
                signed_in = bool(await run_in_threadpool(auth.verify_session, deps.session_token(req)))
                if not signed_in:
                    raise HTTPException(401, "Not signed in")
            if size > limit:
                log.warning("request-size 413 %s", path)
                raise HTTPException(413, "Request body too large")

        async def refuse(e: HTTPException) -> None:
            await JSONResponse({"detail": e.detail}, e.status_code)(scope, receive, send)

        async def counted() -> Any:
            nonlocal seen, refused
            if refused:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] != "http.request":
                return message
            seen += len(message.get("body", b""))
            try:
                await check(seen)
            except HTTPException as e:
                if started:  # already answered without reading the body
                    return {"type": "http.disconnect"}
                refused = True
                await refuse(e)  # from here: the framework would turn any error while reading into a 400
                raise
            return message

        async def tracked(message: Any) -> None:
            nonlocal started
            started = True
            if not refused:
                await send(message)

        try:
            declared = int(req.headers.get("content-length") or 0)
        except ValueError:
            declared = 0
        try:
            await check(declared)
        except HTTPException as e:
            await refuse(e)
            return
        try:
            await self.app(scope, counted, tracked)
        except Exception:
            if not refused:
                raise
