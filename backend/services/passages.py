"""Where a proposed change of a text belongs once that text has moved on.

The one place that decides this, for suggestions, proposals and agents alike. A change is made on a passage: the text it
found there (old) and the text it puts there (new). Since then the passage may have been edited:

- open: the change still fits. Edits next to it stay, only the words it changes are touched.
- done: the text already says it, there is nothing left to do.
- conflict: the same words were changed. Nobody but a person can choose, so all three texts are kept.

Everything here is a pure function of texts. Storage, rights and rooms are the callers' business, and no caller searches
a text for a passage on its own.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from functools import lru_cache
from itertools import accumulate
from typing import Literal, NamedTuple

from fastapi import HTTPException

from backend import db, sync, textdiff

NOWHERE = -1  # start of a conflict whose place in the text is gone
State = Literal["open", "done", "conflict"]
Span = tuple[int, int, str]

SEARCH = 1_000_000_000  # characters looked through to name repeated passages, about a second; then they are joined instead


class Landing(NamedTuple):
    """A change on the text of now: text[start:end] is the passage today."""

    id: str
    state: State
    start: int
    end: int
    old: str  # what the change was made on; the passage itself unless it is a conflict
    new: str  # what the passage becomes


def occurrences(text: str, passages: list[str]) -> list[tuple[int, int]]:
    """(how often, where first) for each passage, like text.count and text.find; 2 stands for any more. Many passages share one
    walk over the text: where the first characters of some occur, each length among those is looked up once, however many there are."""
    if len(passages) < 30:
        return [(min(text.count(p), 2), text.find(p)) for p in passages]
    seen = {p: (0, -1) if p else (min(len(text) + 1, 2), 0) for p in passages}
    heads: dict[int, dict[str, dict[int, set[str]]]] = {}  # by size of the head, head, length: the passages still looked for
    for p in filter(None, seen):
        size = next(n for n in (32, 8, 4, 2, 1) if len(p) >= n)
        heads.setdefault(size, {}).setdefault(p[:size], {}).setdefault(len(p), set()).add(p)
    for size, found in heads.items():
        for at in range(len(text) - size + 1):
            group = found.get(text[at:at + size])
            if not group:
                continue
            for length in list(group):
                p = text[at:at + length]
                if p not in group[length]:
                    continue
                count, first = seen[p]
                if not count:
                    seen[p] = 1, at
                elif at >= first + length:  # count does not let them overlap
                    seen[p] = 2, first
                    group[length].remove(p)
                    if not group[length]:
                        del group[length]
    return [seen[p] for p in passages]


def find(text: str, changes: list[dict]) -> list[Span]:
    """Where stored changes stand in the text they were made on, in their order. There each passage occurs exactly once."""
    spans = []
    for change, (count, at) in zip(changes, occurrences(text, [c["old_string"] for c in changes]), strict=True):
        old, new = change["old_string"], change["new_string"]
        if old == new or count != 1:
            raise HTTPException(409, f"Original passage changed or is ambiguous ({text.count(old)} occurrences found)")
        spans.append((at, at + len(old), new))
    order = sorted(spans)
    if any(b[0] < a[1] or b[0] == a[0] for a, b in zip(order, order[1:], strict=False)):
        raise HTTPException(400, "Overlapping proposal changes")
    return spans


def replace(text: str, spans: list[Span]) -> str:
    out, at = [], 0
    for start, end, new in sorted(spans):
        out += [text[at:start], new]
        at = end
    return "".join([*out, text[at:]])


def apply(text: str, changes: list[dict]) -> str:
    return replace(text, find(text, changes))


def land(text: str, id: str, start: int, end: int, old: str, new: str) -> Landing:
    """A change of `old` into `new`, now that the passage reads text[start:end]."""
    now = text[start:end]
    merged = sync.combine(old, now, new)
    if merged is None and old and now.startswith(old) and not sync.joins(old, now[len(old):]):  # only something new behind it
        return Landing(id, "open", start, start + len(old), old, new)
    if merged is None:
        return Landing(id, "conflict", start, end, old, new)
    return Landing(id, "done" if merged == now else "open", start, end, now, merged)


def stand(text: str, id: str, old: str, new: str, place: tuple[int, int] | None) -> Landing:
    """A single change kept without the text it was made on. place: where its passage stands, if that is known."""
    if place:
        found = land(text, id, *place, old, new)
        if found.state != "conflict" or place[0] < place[1] or not old:
            return found
    (count, at), = occurrences(text, [old])
    if count == 1:  # moved elsewhere, or never had a place
        return land(text, id, at, at + len(old), old, new)
    return Landing(id, "conflict", *(place or (NOWHERE, NOWHERE)), old, new)


class _Edits:
    """The edits made to a text since, to follow a passage through them."""

    def __init__(self, base: str, text: str) -> None:
        self.base, self.text = base, text
        spans = sync.word_spans(base, text, textdiff.Work())
        self.starts, self.ends = [s for s, _, _ in spans], [e for _, e, _ in spans]
        self.moved = [0, *accumulate(len(n) - (e - s) for s, e, n in spans)]

    def land(self, id: str, start: int, end: int, new: str) -> Landing:
        first, last = bisect_right(self.ends, start), bisect_left(self.starts, end) - 1
        low = min(start, self.starts[first]) if first < len(self.starts) else start  # an edit across an end of the passage belongs to it
        high = max(end, self.ends[last]) if last >= 0 else end
        old, new = self.base[low:high], self.base[low:start] + new + self.base[end:high]
        before = bisect_right(self.ends, low)
        if low == high and before and self.starts[before - 1] == low:  # typed where the change wants to insert: part of the passage
            before -= 1
        return land(self.text, id, low + self.moved[before], high + self.moved[bisect_right(self.ends, high)], old, new)


@lru_cache(maxsize=16)
def _landings(base: str, text: str, changes: tuple[tuple[str, str, str], ...]) -> tuple[Landing, ...]:
    olds, news = [old for _, old, _ in changes], [new for _, _, new in changes]
    before, now = occurrences(base, olds), occurrences(text, olds)
    put_before, put_now = occurrences(base, news), occurrences(text, news)
    edits = None
    out = []
    for (id, old, new), (_, at), (count, here), was, is_ in zip(changes, before, now, put_before, put_now, strict=True):
        if count == 1 and old:  # untouched, wherever it stands now
            done = old in new and is_[0] > was[0]  # an insertion somebody made by hand
            out.append(Landing(id, "done", here, here + len(old), old, old) if done else Landing(id, "open", here, here + len(old), old, new))
        else:
            edits = edits or _Edits(base, text)
            out.append(edits.land(id, at, at + len(old), new))
    end = -1
    for i in sorted(range(len(out)), key=lambda i: out[i][2:4]):
        if out[i].state == "open":
            if out[i].start < end or out[i].start == out[i].end == end:  # two changes of one passage: the first stays
                _, old, new = changes[i]
                out[i] = Landing(out[i].id, "conflict", out[i].start, out[i].end, old, new)
            else:
                end = out[i].end
    return tuple(out)


def same_lines(base: str, text: str, strings: list[str]) -> list[str]:
    """The strings with the line breaks of `text`: the editor hands every text back with plain ones."""
    if ("\r\n" in base) == ("\r\n" in text):
        return strings
    plain = [sync.unix_lines(s) for s in strings]
    return [s.replace("\n", "\r\n") for s in plain] if "\r\n" in text else plain


def follow(base: str, text: str, changes: list[dict], conflicts: list[dict] | None = None) -> list[Landing]:
    """Changes made on `base`, and the conflicts found earlier, on the text of now."""
    find(base, changes)
    ids = [c.get("id") or db.new_id("pc_") for c in changes]
    base, *strings = same_lines(base, text, [base, *(s for c in changes for s in (c["old_string"], c["new_string"]))])
    if base == text:
        places = occurrences(text, strings[::2])
        out = [Landing(id, "open", at, at + len(old), old, new) for id, old, new, (_, at) in zip(ids, strings[::2], strings[1::2], places, strict=True)]
    else:
        out = list(_landings(base, text, tuple(zip(ids, strings[::2], strings[1::2], strict=True))))
    for c in conflicts or []:
        old, new, now = same_lines(c["old_string"] + c["new_string"], text, [c["old_string"], c["new_string"], c["now"]])
        (back, at), (still, here), (there, put) = occurrences(text, [old, now, new])
        if back == 1 and old:  # the passage is there again
            out.append(Landing(c["id"], "open", at, at + len(old), old, new))
        elif still == 1:
            top, low = _shared([old, new, now])
            out.append(Landing(c["id"], "conflict", here + top, here + len(now) - low, old[top:len(old) - low], new[top:len(new) - low]))
        elif there and new:  # written by hand
            out.append(Landing(c["id"], "done", put, put + len(new), new, new))
        else:
            out.append(Landing(c["id"], "conflict", NOWHERE, NOWHERE, old, new))
    return out


def _shared(texts: list[str]) -> tuple[int, int]:
    """How much the texts have in common at both ends, in whole words."""
    short, long = min(texts), max(texts)
    top = next((i for i, (a, b) in enumerate(zip(short, long, strict=False)) if a != b), min(map(len, texts)))
    while top and any(sync.joins(t[top - 1:top], t[top:top + 1]) for t in texts):
        top -= 1
    ends = [t[top:][::-1] for t in texts]
    short, long = min(ends), max(ends)
    low = next((i for i, (a, b) in enumerate(zip(short, long, strict=False)) if a != b), min(map(len, ends)))
    while low and any(sync.joins(t[low:low + 1], t[low - 1:low]) for t in ends):  # reversed
        low -= 1
    return top, low


class _Names:
    """Widens passages line by line until they occur once in the text, so that they can be stored as text."""

    def __init__(self, text: str) -> None:
        self.text, self.left = text, SEARCH

    def once(self, start: int, end: int) -> bool:
        if start == end:
            return not self.text
        self.left -= len(self.text)
        return self.text.count(self.text[start:end]) == 1

    def widen(self, start: int, end: int, low: int, high: int) -> tuple[int, int] | None:
        lines = 1
        while not self.once(start, end):
            if (start, end) == (low, high) or self.left < 0:
                return None
            for _ in range(lines):
                start = max(low, self.text.rfind("\n", 0, max(0, start - 1)) + 1)
                stop = self.text.find("\n", end) + 1
                end = min(high, stop) if stop else high
            lines *= 2
        return start, end


def store(text: str, landings: list[Landing]) -> tuple[list[dict], list[dict]]:
    """(changes, conflicts) as they are stored and shown: every passage is named by text that occurs once. Done ones are gone."""
    names = _Names(text)
    changes: list[Landing] = []
    todo = sorted((x for x in landings if x.state == "open"), key=lambda x: (x.start, x.end))
    i = 0
    while i < len(todo):
        one = todo[i]
        low, high = changes[-1].end if changes else 0, todo[i + 1].start if i + 1 < len(todo) else len(text)
        wide = names.widen(one.start, one.end, low, high)
        if wide:
            changes.append(one._replace(start=wide[0], end=wide[1], new=text[wide[0]:one.start] + one.new + text[one.end:wide[1]]))
            i += 1
        elif i + 1 < len(todo):  # nothing between it and the next change tells it apart: they become one
            after = todo[i + 1]
            todo[i + 1] = one._replace(end=after.end, new=one.new + text[one.end:after.start] + after.new)
            i += 1
        elif changes:
            before = changes.pop()
            todo[i] = before._replace(end=one.end, new=before.new + text[before.end:one.start] + one.new)
        else:  # the whole text always occurs once
            changes.append(one._replace(start=0, end=len(text), new=text[:one.start] + one.new + text[one.end:]))
            i += 1
    conflicts = []
    for c in landings:
        if c.state != "conflict":
            continue
        if c.start == NOWHERE:
            conflicts.append({"id": c.id, "old_string": c.old, "new_string": c.new, "now": ""})
            continue
        s, e = names.widen(c.start, c.end, 0, len(text)) or (0, len(text))
        left, right = text[s:c.start], text[c.end:e]
        conflicts.append({"id": c.id, "old_string": left + c.old + right, "new_string": left + c.new + right, "now": text[s:e]})
    return [{"id": c.id, "old_string": text[c.start:c.end], "new_string": c.new} for c in changes], conflicts


def after(landings: list[Landing], taken: set[str]) -> list[Landing]:
    """The landings left once the open ones in `taken` were applied, on the text that gives."""
    applied = sorted((x.end, len(x.new) - (x.end - x.start)) for x in landings if x.id in taken and x.state == "open")
    ends, moved = [e for e, _ in applied], [0, *accumulate(d for _, d in applied)]
    out = []
    for x in landings:
        if x.id not in taken and x.start == NOWHERE:
            out.append(x)
        elif x.id not in taken:
            by = moved[bisect_right(ends, x.start)]
            out.append(x._replace(start=x.start + by, end=x.end + moved[bisect_right(ends, x.end)]))
    return out
