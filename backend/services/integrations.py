"""Integrations an administrator can turn off for the whole server. All of them are on until somebody does."""
from __future__ import annotations

import sqlite3
from typing import Literal

from fastapi import HTTPException

from backend import db

Name = Literal["git", "zotero"]
TITLES: dict[str, str] = {"git": "Git", "zotero": "Zotero"}


def setting(key: str) -> str:
    con = db.connect()
    try:
        row = con.execute("SELECT value FROM server_settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else ""
    finally:
        con.close()


def put(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute("INSERT INTO server_settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def on(name: Name) -> bool:
    return setting(f"{name}_off") != "1"


def require(name: Name) -> None:
    if not on(name):
        raise HTTPException(403, f"{TITLES[name]} is turned off on this server")


def switch(actor: str, name: Name, to: bool) -> None:
    """Nothing is deleted: tokens, keys and linked files work again once it is back on."""
    from backend.services import accounts

    if on(name) == to:
        return
    with db.tx() as con:
        accounts._still_admin(con, actor)
        put(con, f"{name}_off", "" if to else "1")
        accounts.note(con, actor, "integration_on" if to else "integration_off", TITLES[name])
