"""Passkeys: signing in with one, and the own ones (Settings > Account). Browser sessions only, never API keys."""
from __future__ import annotations

from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from backend import auth, config, db, deps
from backend.routers.auth import set_cookie
from backend.routers.two_factor import with_password
from backend.schemas import PasskeyAnswer, PasskeyName, PasskeyNew, TwoFactor
from backend.services import passkeys, two_factor

router = APIRouter()


def _confirmed(b: TwoFactor, user: str = Depends(with_password)) -> str:
    """Everything a sign-in with the password takes: a passkey skips the code later, so it must not be made without one."""
    with closing(db.connect()) as con:
        code_needed = auth.two_factor_on(con, user)
    if code_needed:
        if not b.code.strip():
            raise HTTPException(401, {"code": "two_factor", "message": "Enter the code from your authenticator app"})
        two_factor.require(user, b.code)
    return user


def _sign_in_allowed() -> None:
    if config.load().DISABLE_PASSWORD_LOGIN:  # single sign-on only: the provider decides who gets in
        raise HTTPException(403, "Passkey login disabled")


@router.post("/api/login/passkey/options")
def login_options(req: Request) -> dict:
    deps.limited(req, "login")
    _sign_in_allowed()
    return passkeys.begin_login(req)


@router.post("/api/login/passkey")
def login(b: PasskeyAnswer, res: Response, req: Request) -> dict:
    deps.limited(req, "login")
    _sign_in_allowed()
    try:
        user, token = passkeys.login(req, b)
    except auth.Blocked:
        raise HTTPException(403, "This account is blocked. Ask your administrator.") from None
    set_cookie(res, req, token)
    return {"user": user}


@router.get("/api/me/passkeys")
def listing(req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "auth")
    return {"passkeys": passkeys.listing(user)}


@router.post("/api/me/passkeys/options")
def new_options(req: Request, user: str = Depends(_confirmed)) -> dict:
    return passkeys.begin_new(req, user, auth.sha(deps.session_token(req)))


@router.post("/api/me/passkeys")
def new(b: PasskeyNew, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "pw")
    passkeys.finish_new(req, user, auth.sha(deps.session_token(req)), b)
    return {"passkeys": passkeys.listing(user)}


@router.patch("/api/me/passkeys/{pid}")
def rename(pid: str, b: PasskeyName, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "auth")
    passkeys.rename(user, pid, b.name)
    return {"passkeys": passkeys.listing(user)}


@router.post("/api/me/passkeys/{pid}/remove")
def remove(pid: str, user: str = Depends(_confirmed)) -> dict:
    passkeys.remove(user, pid)
    return {"passkeys": passkeys.listing(user)}
