"""Two-factor sign-in of the own account (Settings > Account). Browser sessions only, never API keys."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from backend import auth, config, db, deps, sync
from backend.routers.auth import check_pw
from backend.schemas import TwoFactor
from backend.services import accounts, two_factor

router = APIRouter(prefix="/api/me/two-factor")


def _with_password(b: TwoFactor, req: Request, user: str = Depends(deps.me)) -> str:
    """The second step follows a password: accounts that only use single sign-on have none here."""
    deps.limited(req, "pw")
    if config.load().DISABLE_PASSWORD_LOGIN:
        raise HTTPException(403, "Password login disabled")
    check_pw(user, b.password)
    return user


def _with_both(b: TwoFactor, user: str = Depends(_with_password)) -> str:
    two_factor.require(user, b.code)
    return user


@router.post("/setup")
def setup(user: str = Depends(_with_password)) -> dict:
    return two_factor.begin(user)


@router.post("/enable")
async def enable(b: TwoFactor, req: Request, user: str = Depends(deps.me)) -> dict:
    deps.limited(req, "pw")
    codes, ended = two_factor.enable(user, b.code, auth.sha(deps.session_token(req)))
    sync.drop_sess_cache(user)
    for session in ended:
        await sync.kick_token_hash(session)
    return {"backup_codes": codes}


@router.post("/backup-codes")
def backup_codes(user: str = Depends(_with_both)) -> dict:
    with db.tx() as con:
        return {"backup_codes": two_factor.new_backup_codes(con, user)}


@router.post("/disable")
def disable(user: str = Depends(_with_both)) -> dict:
    with db.tx() as con:
        accounts.drop_two_factor(con, user)
    return {"ok": True}
