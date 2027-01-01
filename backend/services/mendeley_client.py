"""Async HTTP client for the Mendeley API: OAuth tokens, libraries, folders and documents. Read only.

https://dev.mendeley.com/methods/ and https://api.mendeley.com/apidocs/openapi describe the endpoints."""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from fastapi import HTTPException

from backend import config

log = logging.getLogger("typst.mendeley")

API_BASE = "https://api.mendeley.com"
PAGE_LIMIT = 500  # the largest page the API gives
MAX_EXPORT_ITEMS = 2000
MAX_LIST = 2000  # groups or folders
DEFAULT_BACKOFF = 60  # seconds after a 429 that names none
_ID = re.compile(r"[0-9a-fA-F-]{8,64}")
_backoff_until: float = 0.0

# token(rejected): a valid access token; rejected: the one Mendeley just refused, so that it is renewed
Token = Callable[[str], Awaitable[str]]


class AccountRejected(HTTPException):
    """Mendeley refused the account's authorization: withdrawn or expired."""

    def __init__(self) -> None:
        super().__init__(401, "Mendeley refused the access - whoever connected the account has to connect it again in Settings")


def backoff_until() -> float:
    return _backoff_until


def _http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=API_BASE, headers={"User-Agent": "typst-editor"}, timeout=20.0, follow_redirects=False)


def clean_id(value: str, what: str) -> str:
    if not _ID.fullmatch(value):
        raise HTTPException(400, f"Invalid Mendeley {what} ID")
    return value


async def _send(client: httpx.AsyncClient, method: str, path: str, context: str, **kw: Any) -> httpx.Response:
    """One request. Messages and logs name neither the answer nor the request: both may hold tokens."""
    global _backoff_until
    wait = _backoff_until - time.monotonic()
    if wait > 0:
        raise HTTPException(429, "Mendeley rate limit reached - try again shortly", headers={"Retry-After": str(max(1, int(wait)))})
    try:
        resp = await client.request(method, path, **kw)
    except httpx.TimeoutException as exc:
        raise HTTPException(504, "Mendeley timed out - try again") from exc
    except httpx.HTTPError as exc:
        log.warning("mendeley request failed (%s): %s", context, type(exc).__name__)
        raise HTTPException(502, "Could not reach Mendeley") from exc
    if resp.status_code == 429:
        raw = resp.headers.get("Retry-After", "").strip()
        _backoff_until = time.monotonic() + (min(int(raw), 3600) if raw.isdigit() else DEFAULT_BACKOFF)
        raise HTTPException(429, "Mendeley rate limit reached - try again shortly")
    if resp.status_code >= 500:
        raise HTTPException(502, "Mendeley is temporarily unavailable")
    return resp


def _json(resp: httpx.Response, context: str) -> Any:
    try:
        return resp.json()
    except ValueError as exc:
        raise HTTPException(502, f"Invalid {context} response from Mendeley") from exc


def authorize_url(redirect_uri: str, state: str) -> str:
    return f"{API_BASE}/oauth/authorize?" + urlencode({
        "client_id": config.load().MENDELEY_CLIENT_ID, "redirect_uri": redirect_uri, "response_type": "code", "scope": "all", "state": state})


async def request_token(redirect_uri: str, **grant: str) -> dict[str, Any]:
    """Exchange a code, or renew with a refresh token. Mendeley may hand out a new refresh token each time."""
    cfg = config.load()
    async with _http_client() as client:
        resp = await _send(client, "POST", "/oauth/token", "token", data={**grant, "redirect_uri": redirect_uri},
                           auth=(cfg.MENDELEY_CLIENT_ID, cfg.MENDELEY_CLIENT_SECRET))
    if resp.status_code == 401:  # the app's credentials, not the member's
        log.error("Mendeley refused MENDELEY_CLIENT_ID or MENDELEY_CLIENT_SECRET")
        raise HTTPException(502, "Mendeley refused the app of this server - ask its administrator")
    if resp.status_code >= 400:
        if '"invalid_grant"' in resp.text:
            raise AccountRejected
        log.warning("mendeley token request failed with status %s", resp.status_code)
        raise HTTPException(502, "Mendeley did not grant access")
    data = _json(resp, "token")
    access = data.get("access_token") if isinstance(data, dict) else None
    refresh = (data.get("refresh_token") or grant.get("refresh_token")) if isinstance(data, dict) else None
    if not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh:
        raise HTTPException(502, "Invalid token response from Mendeley")
    life = data.get("expires_in")
    return {"access": access, "refresh": refresh, "redirect_uri": redirect_uri,
            "expires": int(time.time()) + (int(life) if isinstance(life, int | float) else 3600)}


async def _get(client: httpx.AsyncClient, token: Token, path: str, accept: str, context: str, params: dict[str, Any] | None = None) -> httpx.Response:
    bearer = await token("")
    for again in (True, False):
        resp = await _send(client, "GET", path, context, params=params, headers={"Authorization": f"Bearer {bearer}", "Accept": f"application/vnd.mendeley-{accept}"})
        if resp.status_code != 401:
            break
        if not again:
            raise AccountRejected
        bearer = await token(bearer)
    if resp.status_code == 403:
        raise HTTPException(403, f"The connected Mendeley account has no access to this {context}")
    if resp.status_code == 404:
        raise HTTPException(404, f"Mendeley {context} not found")
    if resp.status_code != 200:
        raise HTTPException(502, f"Mendeley API error ({resp.status_code})")
    return resp


async def _all(token: Token, path: str, accept: str, context: str, params: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    """Every page. More than `limit` rows are refused: a partial list would look complete."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    query = {**params, "limit": PAGE_LIMIT}
    async with _http_client() as client:
        while True:
            resp = await _get(client, token, path, accept, context, query)
            rows = _json(resp, context)
            if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("id"), str) and r["id"] for r in rows):
                raise HTTPException(502, f"Invalid {context} response from Mendeley")
            for row in rows:
                if row["id"] in seen:
                    raise HTTPException(409, "Mendeley changed during the export - sync again")
                seen.add(row["id"])
            out += rows
            if len(out) > limit:
                raise HTTPException(413, f"This Mendeley {context} has more than {limit} entries - link a folder instead")
            following = resp.links.get("next", {}).get("url", "")
            if not following:
                return out
            if not rows:
                raise HTTPException(502, f"Incomplete {context} response from Mendeley")
            # Only the query of the next link counts: the token never goes to another address.
            query = {k: v[-1] for k, v in parse_qs(urlsplit(following).query).items()}


async def profile(token: Token) -> dict[str, str]:
    async with _http_client() as client:
        data = _json(await _get(client, token, "/profiles/v2/me", "profiles.2+json", "profile"), "profile")
    if not isinstance(data, dict) or not isinstance(data.get("id"), str) or not data["id"]:
        raise HTTPException(502, "Invalid profile response from Mendeley")
    name = data.get("display_name") or " ".join(str(data[k]) for k in ("first_name", "last_name") if data.get(k))
    return {"id": data["id"], "name": str(name or "")[:200]}


async def groups(token: Token) -> list[dict[str, str]]:
    rows = await _all(token, "/groups/v2", "group-list+json", "group list", {}, MAX_LIST)
    return [{"id": r["id"], "name": str(r.get("name") or r["id"])[:120]} for r in rows if r.get("role") != "follower"]


def _library(library_type: str, library_id: str) -> dict[str, str]:
    return {"group_id": clean_id(library_id, "group")} if library_type == "group" else {}


async def folders(token: Token, library_type: str, library_id: str) -> list[dict[str, str]]:
    rows = await _all(token, "/folders", "folder.1+json", "folder list", _library(library_type, library_id), MAX_LIST)
    return [{"key": r["id"], "name": str(r.get("name") or r["id"])[:120], "parent_key": str(r.get("parent_id") or "")} for r in rows]


async def documents(token: Token, library_type: str, library_id: str, folder: str = "") -> list[dict[str, Any]]:
    """The documents of a library or folder, oldest first, so that new ones land at the end of the file."""
    params = {"view": "bib", "sort": "created", "order": "asc", **_library(library_type, library_id)}
    if folder:
        async with _http_client() as client:  # a deleted folder must not look like an empty one
            await _get(client, token, f"/folders/{clean_id(folder, 'folder')}", "folder.1+json", "folder")
        params["folder_id"] = folder
    return await _all(token, "/documents", "document.1+json", "folder" if folder else "library", params, MAX_EXPORT_ITEMS)


async def document(token: Token, document_id: str) -> dict[str, Any]:
    async with _http_client() as client:
        data = _json(await _get(client, token, f"/documents/{clean_id(document_id, 'document')}", "document.1+json", "document", {"view": "bib"}), "document")
    if not isinstance(data, dict):
        raise HTTPException(502, "Invalid document response from Mendeley")
    return data


async def search(token: Token, query: str, limit: int) -> list[dict[str, Any]]:
    """Search the member's own library. The API has no search inside a group."""
    async with _http_client() as client:
        try:
            resp = await _get(client, token, "/search/documents", "document.1+json", "search", {"query": query, "limit": limit, "view": "bib"})
        except HTTPException as exc:
            if exc.status_code == 404:  # how it says that nothing was found
                return []
            raise
    rows = _json(resp, "search")
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)] if isinstance(rows, list) else []
