"""Project .bib files that mirror a reference manager. One row per file in the table of its provider, never in both."""
from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import HTTPException

TABLES = {"Zotero": "zotero_links", "Mendeley": "mendeley_links"}


def find(con: sqlite3.Connection, project_id: str, path: str) -> tuple[str, str] | None:
    """Provider and sync direction of a linked file."""
    if r := con.execute("SELECT direction FROM zotero_links WHERE project_id=? AND path=?", (project_id, path)).fetchone():
        return "Zotero", r["direction"]
    if con.execute("SELECT 1 FROM mendeley_links WHERE project_id=? AND path=?", (project_id, path)).fetchone():
        return "Mendeley", "pull"
    return None


def refuse(con: sqlite3.Connection, project_id: str, path: str, what: str, *, mirror: bool = False) -> None:
    """409 for a linked file. mirror: one that writes its changes back is fine."""
    link = find(con, project_id, path)
    if link and not (mirror and link[1] == "both"):
        raise HTTPException(409, f"This file follows a {link[0]} library. {what}")


def paths(con: sqlite3.Connection, project_id: str) -> set[str]:
    return {r[0] for table in TABLES.values() for r in con.execute(f"SELECT path FROM {table} WHERE project_id=?", (project_id,))}


def remove(con: sqlite3.Connection, project_id: str, path: str) -> None:
    for table in TABLES.values():
        con.execute(f"DELETE FROM {table} WHERE project_id=? AND path=?", (project_id, path))


def rename(con: sqlite3.Connection, project_id: str, old: str, new: str) -> None:
    for table in TABLES.values():
        con.execute(f"UPDATE {table} SET path=? WHERE project_id=? AND path=?", (new, project_id, old))


def saved(con: sqlite3.Connection, project_id: str) -> dict[str, tuple[str, dict[str, Any]]]:
    """Every link by its path, for restore() after a move."""
    return {r["path"]: (table, dict(r)) for table in TABLES.values() for r in con.execute(f"SELECT * FROM {table} WHERE project_id=?", (project_id,))}


def restore(con: sqlite3.Connection, link: tuple[str, dict[str, Any]], path: str) -> None:
    table, row = link[0], {**link[1], "path": path}
    con.execute(f"INSERT INTO {table}({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
