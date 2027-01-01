#!/usr/bin/env python3
"""Choose who administers the accounts of this server, and let in somebody who lost their second factor.

Run this with the same DATA_DIR as the app. It is for servers whose administrator is missing or locked out:
whoever can run it controls the server anyway.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import db  # noqa: E402
from backend.services import accounts  # noqa: E402


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Choose who administers the accounts of this server.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="Show the administrators.")
    for cmd, text in (("add", "Make a user an administrator."), ("remove", "Take the role away again.")):
        sub.add_parser(cmd, help=text).add_argument("username")
    sub.add_parser("reset-2fa", help="Turn off two-factor sign-in for a user who lost the app and the backup codes.").add_argument("username")
    a = ap.parse_args(argv)
    db.init_db()
    con = db.connect()
    try:
        if a.cmd == "list":
            for row in con.execute("SELECT name FROM users WHERE is_admin=1 ORDER BY name"):
                print(row["name"])
            return
        row = con.execute("SELECT name FROM users WHERE name=? COLLATE NOCASE", (a.username,)).fetchone()
    finally:
        con.close()
    if not row:
        raise SystemExit("unknown user: %s" % a.username)
    if a.cmd == "reset-2fa":
        if not accounts.reset_two_factor("", row["name"]):
            raise SystemExit("two-factor sign-in is not on for: %s" % row["name"])
        print("two-factor sign-in turned off: %s" % row["name"])
        return
    try:
        accounts.set_admin("", row["name"], a.cmd == "add")
    except HTTPException as e:
        raise SystemExit(str(e.detail)) from None
    print("%s: %s" % ("administrator" if a.cmd == "add" else "no longer administrator", row["name"]))


if __name__ == "__main__":
    main()
