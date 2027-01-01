"""Suggestions on a single document, for people who are no members of its project. Members use proposals (change_packages).

A pending suggestion never edits the document. Where it belongs in the text of now is decided in passages.py; here are the
rights, the rows and the live room. The stored range keeps its place through every edit.
"""
from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable

from fastapi import HTTPException
from pycrdt import Doc, Text

from backend import db, deps, sync, textdiff
from backend.constants import MAX_TXT
from backend.schemas import SuggestionNew
from backend.services import notifications, passages, quota, ranges, resources
from backend.services.sidebar import emit_doc

log = logging.getLogger("typst.main")

# Reviewer batches charge the DOC OWNER's quota, so bound what one reviewer
# can park on a single document: at most MAX_PENDING_PER_DOC pending
# suggestions or MAX_PENDING_BYTES_PER_DOC bytes of payload (quota counts
# suggestion_old + replacement per doc) - else the owner pays up to ~ dozens
# of MB per reviewer. create returns a clean 413 once the cap is hit.
MAX_PENDING_PER_DOC = 200
MAX_PENDING_BYTES_PER_DOC = 512 * 1024

CONFLICT = {"code": "conflict", "message": "The text was changed at this place meanwhile"}
DECIDED = {"code": "decided", "message": "Somebody decided this suggestion already"}


class _Live:
    """The text of a room as shared type and as string, and the places in it."""

    def __init__(self, doc: Doc) -> None:
        self.shared = doc.get("typst", type=Text)
        self.places = ranges.Places(self.shared)
        self.text = self.places.text

    def stand(self, row: sqlite3.Row | dict) -> passages.Landing:
        return passages.stand(self.text, row["id"], row["suggestion_old"] or "", row["replacement"] or "", self.places.read(row["anchor_range"]))


def view(doc_id: str, rows: list[dict]) -> None:
    """Fills in how pending suggestions stand in the text of now, so that no client has to search for a passage.

    suggestion_state is open, done or conflict. suggestion_old is the passage at anchor_range as it reads now and replacement
    what it becomes; for a conflict they are the texts of the suggestion, and suggestion_now what stands there instead."""
    pending = [r for r in rows if r["suggestion_status"] == "pending"]
    if not pending:
        return
    room = sync.room(doc_id, pin=True)
    try:
        with room.doc_lock:
            live = _Live(room.doc)
            for row in pending:
                at = live.stand(row)
                known = at.start != passages.NOWHERE
                row.update(suggestion_state=at.state, suggestion_old=at.old, replacement=at.new,
                           suggestion_now=live.text[at.start:at.end] if known else None, anchor_range=live.places.write(at.start, at.end) if known else None)
                if known:
                    row["anchor"] = live.text.count("\n", 0, at.start) + 1
    finally:
        sync._unpin(room)


def create(user: str, doc_id: str, changes: list[SuggestionNew], base: str | None = None, author: str = "") -> list[dict]:
    """base: the text the changes were made on, when it may not be the text of now. Nothing its author wrote is refused then."""
    deps.need_access(user, doc_id)
    if any(c.old_string == c.new_string for c in changes):
        raise HTTPException(400, "Suggestion must change the text")
    room = sync.room(doc_id)
    results = []
    with room.doc_lock:
        live = _Live(room.doc)
        parts = [{"id": db.new_id("c_"), "old_string": c.old_string, "new_string": c.new_string} for c in changes]
        landings = passages.follow(live.text if base is None else base, live.text, parts)
        todo = [(c, at) for c, at in zip(changes, landings, strict=True) if at.state != "done"]
        if not todo:
            raise HTTPException(409, {"code": "done", "message": "The text already says this"})
        with db.tx() as con:
            if not db.role_on(con, user, doc_id):
                raise HTTPException(404, "Document not found")
            row = con.execute("SELECT owner,trashed FROM docs WHERE id=?", (doc_id,)).fetchone()
            if row["trashed"]:
                raise HTTPException(410, "In trash - restore first")
            extra = sum(len(at.old.encode()) + len(at.new.encode()) for _, at in todo)
            pending = con.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(LENGTH(CAST(suggestion_old AS BLOB)) "
                "+ LENGTH(CAST(replacement AS BLOB))),0) AS b FROM comments "
                "WHERE doc_id=? AND suggestion_status='pending'", (doc_id,)).fetchone()
            if pending["n"] + len(todo) > MAX_PENDING_PER_DOC or pending["b"] + extra > MAX_PENDING_BYTES_PER_DOC:
                raise HTTPException(413, "Too many pending suggestions on this document")
            quota.check_quota(row["owner"], extra, con)
            for change, at in todo:
                known = at.start != passages.NOWHERE
                anchor = live.text.count("\n", 0, at.start) + 1 if known else 1
                con.execute("INSERT INTO comments (id,doc_id,username,author,anchor,quote,text,created_at,"
                            "suggestion_old,replacement,suggestion_status,anchor_range) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (at.id, doc_id, user, author[:40], anchor, at.old[:500], change.text.strip(),
                             db.now_iso(), at.old, at.new, "pending", live.places.write(at.start, at.end, wide=True) if known else None))
                results.append({"id": at.id, "status": "pending", "anchor": anchor})
    quota.invalidate_quota_cache(row["owner"])
    first, at = todo[0]
    notifications.notify_comment(doc_id, user, first.text.strip() or _short(at.old, at.new), at.id, agent=author)
    emit_doc(doc_id, "comment", exclude=user)
    return results


def _short(old: str, new: str) -> str:
    """What a change is about, in one line: the words it changes."""
    spans = sync.word_spans(old, new, textdiff.Work(0))
    gone, come = "".join(old[s:e] for s, e, _ in spans[:1]).strip(), "".join(n for _, _, n in spans[:1]).strip()
    return " ".join(" → ".join(x for x in (gone[:60], come[:60]) if x).split())


def accept(user: str, doc_id: str, cid: str, now: str | None = None) -> tuple[sync.Room, bytes]:
    """now: for a conflict, the passage the reviewer saw and wants replaced all the same."""
    def change(live: _Live, row: sqlite3.Row) -> passages.Landing:
        at = live.stand(row)
        if at.state != "conflict":
            return at
        if at.start == passages.NOWHERE or now is None or now != live.text[at.start:at.end]:
            raise HTTPException(409, CONFLICT)
        return at._replace(state="open", old=now)
    return _write(user, doc_id, cid, ("pending",), "accepted", change)


def reopen(user: str, doc_id: str, cid: str) -> tuple[sync.Room, bytes]:
    """Take a decision back: the suggestion is pending again, and what accepting it put into the text goes."""
    def change(live: _Live, row: sqlite3.Row) -> passages.Landing | None:
        if row["suggestion_status"] == "rejected":
            return None
        at = passages.stand(live.text, cid, row["replacement"] or "", row["suggestion_old"] or "", live.places.read(row["anchor_range"]))
        if at.state == "conflict":
            raise HTTPException(409, CONFLICT)
        return at
    return _write(user, doc_id, cid, ("accepted", "rejected"), "pending", change)


def _write(user: str, doc_id: str, cid: str, before: tuple[str, ...], after: str,
           change: Callable[[_Live, sqlite3.Row], passages.Landing | None]) -> tuple[sync.Room, bytes]:
    """Set the status of a suggestion and write `change` into the document, both or neither."""
    deps.need_access(user, doc_id)
    room = sync.room(doc_id, pin=True)  # pinned: the commit lands on the room the editors use
    # Clone first: a failed quota/permission/anchor check cannot change live Yjs state.
    # save_lock: a flush snapshot taken before this commit must not land after it.
    try:
        with room.save_lock, room.doc_lock:
            trial: Doc = Doc()
            trial.apply_update(room.doc.get_update())
            live = _Live(trial)
            current = content = live.text
            update = b""
            refs = room.refs
            with db.tx() as con:
                _decides(con, user, doc_id, "decide suggestions")
                row = con.execute("SELECT owner,content,yjs FROM docs WHERE id=?", (doc_id,)).fetchone()
                sug = con.execute("SELECT * FROM comments WHERE id=? AND doc_id=? AND suggestion_status<>''", (cid, doc_id)).fetchone()
                if not sug or sug["suggestion_status"] not in before:
                    raise HTTPException(409, DECIDED)
                at = change(live, sug)
                values = {"suggestion_status": after, "resolved": int(after != "pending")}
                if at:
                    was, end = current[at.start:at.end], at.start + len(at.new)
                    if was != at.new:
                        spans = [(at.start + s, at.start + e, new) for s, e, new in sync.word_spans(was, at.new, textdiff.Work())]
                        content = passages.replace(current, spans)
                        if len(content.encode()) > MAX_TXT:
                            raise HTTPException(400, "Document too large")
                        with trial.transaction():
                            sync.apply_spans(live.shared, current, spans)  # only the words that change: comments on the others keep their place
                        update = trial.get_update()
                        quota.check_quota(row["owner"], len(content.encode()) + len(update) - len(row["content"].encode()) - len(row["yjs"] or b""), con)
                        # A guest's suggestion stays a guest's text when a member accepts it.
                        guest = not (db.member_on(con, user, doc_id) and db.member_on(con, sug["username"], doc_id))
                        if guest or after != "pending":  # taking a decision back restores text of anybody: it opens nothing
                            refs = resources.refs_after(room.refs, current, content, guest)
                        con.execute("UPDATE docs SET content=?,yjs=?,guest_refs=?,updated_at=? WHERE id=?",
                                    (content, update, resources.dump_refs(refs), db.now_iso(), doc_id))
                    # What really happened, so that it can be taken back; the quote follows the text that is there now.
                    old, new = (was, at.new) if after != "pending" else (at.new, was)
                    values |= {"quote": at.new[:500], "suggestion_old": old, "replacement": new, "anchor_range": ranges.Places(live.shared).write(at.start, end, wide=True)}
                con.execute(f"UPDATE comments SET {','.join(k + '=?' for k in values)} WHERE id=?", (*values.values(), cid))
            if update:
                room.doc.apply_update(update)
                room.refs = refs
                room.text_len = len(content.encode())
                room.dirty = False
                sync._mark_quota_blocked(room, False)
                room.dirty_since = 0.0
                room.saved = time.monotonic()
    finally:
        sync._unpin(room)
    # Snapshot of the state before: after the commit so a failed decision leaves
    # no stray snapshot; failures only warn. Outside the room lock: the project
    # checkpoint takes the files lock, which package acceptance holds while it
    # waits for this room.
    if update:
        try:
            from backend.services import snapshots as snapsvc
            snapsvc.auto_snap(doc_id, current, label="suggestion-accept")
        except (HTTPException, sqlite3.Error, OSError) as e:
            log.warning("suggestion snap: %s", e)
    quota.invalidate_quota_cache(row["owner"])
    _tell(user, doc_id, sug, after)
    return room, update


def _decides(con: sqlite3.Connection, user: str, doc_id: str, what: str, author: str = "") -> None:
    role = db.role_on(con, user, doc_id)
    if not role:
        raise HTTPException(404, "Document not found")
    if role not in ("owner", "editor") and user != author:
        raise HTTPException(403, f"Only an editor or owner may {what}")
    if con.execute("SELECT trashed FROM docs WHERE id=?", (doc_id,)).fetchone()["trashed"]:
        raise HTTPException(410, "In trash - restore first")


def _tell(user: str, doc_id: str, sug: sqlite3.Row, verdict: str) -> None:
    if verdict != "pending" and sug["username"] != user:
        what = sug["text"].strip() or _short(sug["suggestion_old"] or "", sug["replacement"] or "")
        notifications.notify_comment(doc_id, user, f"{verdict}: {what}", sug["id"], parent_id=sug["id"])
    emit_doc(doc_id, "comment", exclude=user)


def reject(user: str, doc_id: str, cid: str) -> dict:
    """For whoever decides, and for the author, who withdraws it."""
    deps.need_access(user, doc_id)
    with db.tx() as con:
        sug = con.execute("SELECT * FROM comments WHERE id=? AND doc_id=? AND suggestion_status<>''", (cid, doc_id)).fetchone()
        _decides(con, user, doc_id, "reject suggestions", sug["username"] if sug else "")
        if not sug or sug["suggestion_status"] != "pending":
            raise HTTPException(409, DECIDED)
        con.execute("UPDATE comments SET suggestion_status='rejected',resolved=1 WHERE id=?", (cid,))
    _tell(user, doc_id, sug, "rejected")
    return {"ok": True}
