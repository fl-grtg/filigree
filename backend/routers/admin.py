"""Account administration (/admin). Browser sessions of administrators only, never API keys."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request

from backend import auth, config, deps, sync
from backend.constants import MAX_PW, MIN_PW, NAME_RE
from backend.routers import transfer
from backend.schemas import (
    AccountCreate,
    AdminDelete,
    AdminSignOut,
    AdminSwitch,
    InviteCreate,
    Limit,
    PasswordReset,
    ZoteroApp,
)
from backend.services import accounts, integrations, project_git, quota, zotero_oauth

router = APIRouter()


def _other(admin: str, name: str) -> None:
    if name == admin:
        raise HTTPException(409, "Use the settings for your own account")


def _integrations(req: Request) -> dict:
    try:
        callback = zotero_oauth.callback_url(req)
    except zotero_oauth.OAuthError:
        callback = ""
    return {"git": {"on": integrations.on("git"), "installed": project_git.installed()},
            "zotero": {"on": integrations.on("zotero"), "client_key": zotero_oauth.app()[0],  # the secret stays here
                       "in_config": zotero_oauth.in_config(config.load()), "callback": callback}}


@router.get("/api/admin")
def overview(req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "auth")
    cfg = config.load()
    return {"me": admin, "users": accounts.listing(), "invites": accounts.invites(), "log": accounts.entries(), "limit": quota.quota_cap(),
            "integrations": _integrations(req),
            "password_login": not cfg.DISABLE_PASSWORD_LOGIN,
            "can_invite": not cfg.DISABLE_PASSWORD_LOGIN and cfg.REGISTRATION != "closed"}


@router.post("/api/admin/users")
def create(b: AccountCreate, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "create")
    name = b.username.strip()
    if config.load().DISABLE_PASSWORD_LOGIN:
        raise HTTPException(403, "Password login disabled")
    if not re.fullmatch(NAME_RE, name):
        raise HTTPException(400, "Name: 2-20 chars, letters/numbers/_-")
    if not MIN_PW <= len(b.password) <= MAX_PW:
        raise HTTPException(400, "Password: 8-200 chars")
    accounts.create(admin, name, auth.hash_password(b.password))
    return {"user": name}


@router.post("/api/admin/users/{name}/admin")
def set_admin(name: str, b: AdminSwitch, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "auth")
    accounts.set_admin(admin, name, b.on)
    return {"ok": True}


@router.post("/api/admin/users/{name}/block")
async def set_blocked(name: str, b: AdminSwitch, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "auth")
    _other(admin, name)
    accounts.set_blocked(admin, name, b.on)
    transfer.drop(name)
    await sync.kick_all(name)
    return {"ok": True}


@router.post("/api/admin/users/{name}/storage-limit")
def set_limit(name: str, b: Limit, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "auth")
    accounts.set_limit(admin, name, b.limit)
    return {"ok": True}


@router.post("/api/admin/users/{name}/sign-out")
async def sign_out(name: str, req: Request, b: AdminSignOut | None = None, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "auth")
    _other(admin, name)
    keys = bool(b and b.keys)
    accounts.sign_out(admin, name, keys)
    if keys:
        transfer.drop(name)
    await sync.kick_all(name)
    return {"ok": True}


@router.post("/api/admin/users/{name}/reset-link")
def reset_link(name: str, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "invite")
    _other(admin, name)
    if config.load().DISABLE_PASSWORD_LOGIN:
        raise HTTPException(403, "Password login disabled")
    return accounts.reset_link(admin, name)


@router.post("/api/admin/users/{name}/reset-two-factor")
def reset_two_factor(name: str, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "auth")
    _other(admin, name)  # the own one needs password and code, see the settings
    accounts.reset_two_factor(admin, name)
    return {"ok": True}


@router.post("/api/admin/users/{name}/reset-passkeys")
def reset_passkeys(name: str, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "auth")
    _other(admin, name)  # the own ones need the password, see the settings
    accounts.reset_passkeys(admin, name)
    return {"ok": True}


@router.get("/api/admin/users/{name}/delete")
def deletion_preview(name: str, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "auth")
    return accounts.deletion_preview(name)


@router.post("/api/admin/users/{name}/delete")
async def delete(name: str, b: AdminDelete, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "pw")
    _other(admin, name)
    if b.confirm != name:
        raise HTTPException(400, "Confirmation required")
    await accounts.delete(name, admin)
    return {"ok": True}


@router.post("/api/admin/invites")
def invite(b: InviteCreate, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "invite")
    return accounts.invite(admin, b.note.strip(), b.days, b.people)


@router.delete("/api/admin/invites/{iid}")
def drop_invite(iid: str, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "invite")
    accounts.drop_invite(admin, iid)
    return {"ok": True}


@router.post("/api/admin/integrations/{name}")
def switch_integration(name: integrations.Name, b: AdminSwitch, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "auth")
    integrations.switch(admin, name, b.on)
    return {"ok": True}


@router.put("/api/admin/integrations/zotero/app")
async def save_zotero_app(b: ZoteroApp, req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "auth")
    await zotero_oauth.save_app(req, admin, b.client_key, b.client_secret)
    return {"ok": True}


@router.delete("/api/admin/integrations/zotero/app")
def remove_zotero_app(req: Request, admin: str = Depends(deps.admin)) -> dict:
    deps.limited(req, "auth")
    zotero_oauth.remove_app(admin)
    return {"ok": True}


@router.post("/api/password-reset")
async def password_reset(b: PasswordReset, req: Request) -> dict:
    """Public: the link an administrator handed out is the proof."""
    deps.limited(req, "pw")
    if config.load().DISABLE_PASSWORD_LOGIN:
        raise HTTPException(403, "Password login disabled")
    if not MIN_PW <= len(b.password) <= MAX_PW:
        raise HTTPException(400, "Password: 8-200 chars")
    name = accounts.use_reset(b.token, auth.hash_password(b.password))
    await sync.kick_all(name)
    return {"user": name}
