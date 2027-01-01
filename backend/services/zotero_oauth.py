"""Connect Zotero with OAuth 1.0a: Zotero creates an API key for the user and hands it to the server.

https://www.zotero.org/support/dev/web_api/v3/oauth
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import re
import secrets
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, urlencode

import httpx
from fastapi import HTTPException, Request

from backend import auth, config, db
from backend.services import accounts, integrations, oidc, project_git, zotero, zotero_client

log = logging.getLogger("typst.zotero")

REQUEST_URL = "https://www.zotero.org/oauth/request"
AUTHORIZE_URL = "https://www.zotero.org/oauth/authorize"
ACCESS_URL = "https://www.zotero.org/oauth/access"
CALLBACK_PATH = "/api/zotero/oauth/callback"
FLOW_TTL = 600
KEY_NAME = "Typst Editor"
_MAX_RESPONSE_BYTES = 65_536
_TOKEN_RE = re.compile(r"[\x21-\x7e]{1,200}")


@dataclass(frozen=True)
class _Flow:
    """One started connection. It lives in memory only: a server restart ends it."""

    user: str
    session: str  # hash of the browser session that started it
    secret: str  # secret of the temporary token, never leaves the server
    expires: float


_flows: dict[str, _Flow] = {}  # temporary token -> flow


class OAuthError(Exception):
    """A failed connection; code is what the browser gets to see."""

    def __init__(self, code: str, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.code = code
        self.status = status  # what Zotero answered, 0 = nothing


def in_config(cfg: config.Config) -> bool:
    return bool(cfg.ZOTERO_CLIENT_KEY and cfg.ZOTERO_CLIENT_SECRET)


def app() -> tuple[str, str]:
    """Client key and secret of the registered app: from the server configuration, else from the administration page."""
    cfg = config.load()
    if in_config(cfg):
        return cfg.ZOTERO_CLIENT_KEY, cfg.ZOTERO_CLIENT_SECRET
    key, secret = integrations.setting("zotero_client_key"), project_git.unseal(integrations.setting("zotero_client_secret"))
    return (key, secret) if key and secret else ("", "")


def is_enabled() -> bool:
    return bool(integrations.on("zotero") and app()[0])


def _store(actor: str, key: str, sealed: str, action: str) -> None:
    if in_config(config.load()):
        raise HTTPException(409, "The Zotero app is set in the server configuration")
    with db.tx() as con:
        accounts._still_admin(con, actor)
        integrations.put(con, "zotero_client_key", key)
        integrations.put(con, "zotero_client_secret", sealed)
        accounts.note(con, actor, action)


async def save_app(req: Request, actor: str, key: str, secret: str) -> None:
    """Store the app once Zotero accepts it, so a typo shows here and not to every user."""
    try:
        await _token_request(REQUEST_URL, (key, secret), {"oauth_callback": callback_url(req)})
    except OAuthError as exc:
        log.warning("zotero app not saved: %s", exc)
        if exc.status in (400, 401, 403):
            raise HTTPException(400, "Zotero does not accept this client key and secret") from exc
        raise HTTPException(502, "Zotero could not be asked - try again later") from exc
    await asyncio.to_thread(_store, actor, key, project_git.seal(secret), "zotero_app")


def remove_app(actor: str) -> None:
    _store(actor, "", "", "zotero_app_off")


class _HideCallbackQuery(logging.Filter):
    """Keep the token and verifier Zotero puts into the callback URL out of uvicorn's access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(CALLBACK_PATH if isinstance(a, str) and a.startswith(CALLBACK_PATH + "?") else a for a in record.args)
        return True


_hide_callback_query = _HideCallbackQuery()


def startup_check(cfg: config.Config) -> None:
    logging.getLogger("uvicorn.access").addFilter(_hide_callback_query)  # adding it twice has no effect
    if bool(cfg.ZOTERO_CLIENT_KEY) != bool(cfg.ZOTERO_CLIENT_SECRET):
        log.warning("Zotero OAuth partially configured (need both ZOTERO_CLIENT_KEY and ZOTERO_CLIENT_SECRET); they are ignored")
    if cfg.ZOTERO_REDIRECT_URI and not cfg.ZOTERO_REDIRECT_URI.startswith(("https://", "http://")):
        log.error("refusing to start: ZOTERO_REDIRECT_URI must start with https:// or http://")
        raise SystemExit(1)


def _http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(headers={"User-Agent": "typst-editor"}, timeout=20.0, follow_redirects=False)


def _enc(value: str) -> str:
    return quote(value, safe="-._~")


def _signature(url: str, params: dict[str, str], client_secret: str, token_secret: str) -> str:
    """HMAC-SHA1 of a POST without query and form fields (RFC 5849, section 3.4)."""
    pairs = "&".join(f"{k}={v}" for k, v in sorted((_enc(k), _enc(v)) for k, v in params.items()))
    base = "&".join(("POST", _enc(url), _enc(pairs)))
    key = f"{_enc(client_secret)}&{_enc(token_secret)}"
    return base64.b64encode(hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()).decode()


async def _token_request(url: str, client: tuple[str, str], params: dict[str, str], token_secret: str = "") -> tuple[str, str]:
    """POST a signed OAuth request and return (oauth_token, oauth_token_secret). Nothing secret is logged."""
    signed = {
        "oauth_consumer_key": client[0],
        "oauth_nonce": secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_version": "1.0",
        **params,
    }
    signed["oauth_signature"] = _signature(url, signed, client[1], token_secret)
    header = "OAuth " + ", ".join(f'{_enc(k)}="{_enc(v)}"' for k, v in signed.items())
    try:
        async with _http_client() as http:
            resp = await http.post(url, headers={"Authorization": header})
    except httpx.HTTPError as exc:
        raise OAuthError("failed", f"Zotero not reachable ({type(exc).__name__})") from exc
    data = parse_qs(resp.text) if len(resp.content) <= _MAX_RESPONSE_BYTES else {}
    if resp.status_code != 200:
        problem = data.get("oauth_problem", [""])[0]  # e.g. consumer_key_unknown, signature_invalid
        raise OAuthError("failed", f"Zotero answered {resp.status_code} {problem if re.fullmatch('[a-z_]{1,60}', problem) else ''}".strip(), resp.status_code)
    token, secret = (data.get(k, [""])[0] for k in ("oauth_token", "oauth_token_secret"))
    if not _TOKEN_RE.fullmatch(token) or not _TOKEN_RE.fullmatch(secret):
        raise OAuthError("failed", "Zotero sent no usable token")
    return token, secret


def callback_url(req: Request) -> str:
    cfg = config.load()
    if cfg.ZOTERO_REDIRECT_URI:
        return cfg.ZOTERO_REDIRECT_URI
    try:
        return oidc.origin(req) + CALLBACK_PATH
    except oidc.OidcError as exc:
        raise OAuthError("failed", exc.message) from exc


async def start(req: Request, user: str, session_token: str, *, write: bool) -> str:
    """Get a temporary token, tie it to this user and session and return the page at Zotero that asks for consent."""
    token, secret = await _token_request(REQUEST_URL, app(), {"oauth_callback": callback_url(req)})
    now = time.monotonic()
    for old in [t for t, f in _flows.items() if f.expires < now]:
        del _flows[old]
    _flows[token] = _Flow(user, auth.sha(session_token), secret, now + FLOW_TTL)
    return AUTHORIZE_URL + "?" + urlencode({
        "oauth_token": token,
        "name": KEY_NAME,
        "library_access": "1",
        "notes_access": "0",
        "write_access": "1" if write else "0",
        "all_groups": "write" if write else "read",
    })


async def finish(user: str, session_token: str, token: str, verifier: str) -> None:
    """Trade the confirmed temporary token for the API key and save it like a pasted one."""
    flow = _flows.get(token)
    # No await before the flow is gone: two callbacks at once cannot both use it. Another session's flow stays untouched.
    if not flow or flow.user != user or not hmac.compare_digest(flow.session, auth.sha(session_token)):
        raise OAuthError("expired", "unknown flow or another session")
    del _flows[token]
    if flow.expires < time.monotonic():
        raise OAuthError("expired", "flow expired")
    if not verifier:
        raise OAuthError("denied", "not confirmed at Zotero")
    _, api_key = await _token_request(ACCESS_URL, app(), {"oauth_token": token, "oauth_verifier": verifier}, flow.secret)
    try:
        await zotero.connect(user, api_key)
    except HTTPException as exc:
        no_access = exc.status_code == 403 and not isinstance(exc, zotero_client.KeyRejected)
        raise OAuthError("no_access" if no_access else "failed", f"new key not usable: {exc.detail}") from exc
