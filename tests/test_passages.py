"""Where proposed changes land once the text has moved on: the engine itself, and suggestions and proposals on top of it."""
import random

import pytest
from conftest import login, make_doc, register_user
from pycrdt import Doc, Text

from backend import db, sync
from backend.services import passages, ranges


def follow(base, text, *changes):
    return passages.follow(base, text, [{"id": str(i), "old_string": o, "new_string": n} for i, (o, n) in enumerate(changes)])


def result(base, text, *changes):
    """(state per change, the text with all that fits)."""
    landings = follow(base, text, *changes)
    changes_now, _ = passages.store(text, landings)
    return [x.state for x in landings], passages.apply(text, changes_now)


LINE = "The old mill stands by the river and grinds the corn.\n"


@pytest.mark.parametrize(("text", "change", "state", "expected"), [
    # an edit elsewhere in the same line, before, behind and on both sides
    ("The old mill stands by the wide river and grinds the corn.\n", ("old", "ancient"), "open", "The ancient mill stands by the wide river and grinds the corn.\n"),
    ("An old mill stands by the river and grinds the corn.\n", ("corn", "wheat"), "open", "An old mill stands by the river and grinds the wheat.\n"),
    # the same words
    ("The new mill stands by the river and grinds the corn.\n", ("old", "ancient"), "conflict", None),
    ("", ("old", "ancient"), "conflict", None),
    # somebody did it by hand
    ("The ancient mill stands by the river and grinds the corn.\n", ("old", "ancient"), "done", None),
    ("The mill stands by the river and grinds the corn.\n", ("old ", ""), "done", None),
    # it moved
    ("First.\n\nThe old mill stands by the river and grinds the corn.\n", ("old", "ancient"), "open", "First.\n\nThe ancient mill stands by the river and grinds the corn.\n"),
])
def test_a_change_of_a_line_follows_the_text(text, change, state, expected):
    whole = (LINE, LINE.replace(*change))  # the editor sends whole lines, agents send words: both mean the same
    for one in (whole, change if LINE.count(change[0]) == 1 else whole):
        states, applied = result(LINE, text, one)
        assert states == [state], one
        assert applied == (text if expected is None else expected)


def test_changes_of_one_line_do_not_block_each_other():
    text = LINE
    for change in (("old", "ancient"), ("river", "lake"), ("corn", "wheat")):
        states, text = result(LINE, text, (LINE, LINE.replace(*change)))
        assert states == ["open"]
    assert text == "The ancient mill stands by the lake and grinds the wheat.\n"


def test_two_texts_at_one_place_both_stay():
    states, text = result("One.\n", "One.\nTwo by hand.\n", ("One.\n", "One.\nTwo proposed.\n"))
    assert states == ["open"]
    assert "Two by hand.\n" in text and "Two proposed.\n" in text


def test_line_breaks_of_a_file_stay_as_they_are():
    base, text = "a,b\nc,d\n", "a,b\r\nc,d\r\ne,f\r\n"
    assert result(base, text, ("c,d\n", "c,x\n")) == (["open"], "a,b\r\nc,x\r\ne,f\r\n")
    assert result(text, base + "e,f\n", ("c,d\r\n", "c,x\r\n")) == (["open"], "a,b\nc,x\ne,f\n")


def test_repeated_passages_are_stored_so_that_they_are_found_again():
    text = "x\n" * 40 + "same\n" + "x\n" * 40 + "same\n"
    landings = [passages.Landing("a", "open", 4, 5, "x", "A"), passages.Landing("b", "open", 80, 84, "same", "B"), passages.Landing("c", "open", 100, 101, "x", "C")]
    changes, _ = passages.store(text, landings)
    assert passages.apply(text, changes) == passages.replace(text, [x[2:4] + (x.new,) for x in landings])
    assert all(text.count(c["old_string"]) == 1 for c in changes)


def test_edits_of_other_words_never_get_lost_or_block():
    """Whoever is first: with different words changed, both changes end up in the text, once each."""
    r = random.Random(11)
    for _ in range(400):
        words = [f"{r.choice('abcdef')}{i}" for i in range(r.randint(6, 40))]
        glue = [r.choice([" ", " ", " ", ", ", ".\n", "\n\n"]) for _ in words]
        base = "".join(w + g for w, g in zip(words, glue, strict=True))
        places = r.sample(range(len(words)), 6)
        by_hand, proposed = places[:3], [p for p in places[3:] if not {p - 1, p + 1} & set(places[:3])]

        def write(changed, words=words, glue=glue):
            return "".join(changed.get(i, w) + g for i, (w, g) in enumerate(zip(words, glue, strict=True)))

        hand, wish = {i: f"hand{i}" for i in by_hand}, {i: r.choice([f"wish{i}", "", f"{words[i]} and more{i}"]) for i in proposed}
        states, text = result(base, write(hand), *[(words[i], new) for i, new in wish.items() if base.count(words[i]) == 1])
        meant = {i: new for i, new in wish.items() if base.count(words[i]) == 1}
        assert states == ["open"] * len(meant)
        assert text == write(hand | meant)
        # Applying them one after the other gives the same text.
        landings = follow(base, write(hand), *[(words[i], new) for i, new in meant.items()])
        now, order = write(hand), [x.id for x in landings]
        r.shuffle(order)
        for id in order:
            changes, _ = passages.store(now, landings)
            now, landings = passages.apply(now, [c for c in changes if c["id"] == id]), passages.after(landings, {id})
        assert now == text


def test_ranges_follow_a_text_with_any_characters():
    """Against a plain model: every character has an identity, a range holds on to the ones at its ends."""
    r = random.Random(5)
    for wide in (False, True) * 60:
        doc = Doc()
        shared = doc.get("typst", type=Text)
        model: list[tuple[str, int]] = []
        for step in range(30):
            at, size = r.randint(0, len(model)), r.choice([0, 0, 0, 1, 4])
            put = "".join(r.choice(["a", "b", "ä", "ß", "😀", "漢", "\n"]) for _ in range(r.randint(0, 6)))
            text = "".join(ch for ch, _ in model)
            sync.apply_spans(shared, text, [(at, min(len(model), at + size), put)])
            model[at:at + size] = [(ch, step * 100 + i) for i, ch in enumerate(put)]
        text = "".join(ch for ch, _ in model)
        assert str(shared) == text
        if not text:
            continue
        start = r.randrange(len(model))
        end = r.randint(start + 1, len(model))
        encoded = ranges.Places(shared).write(start, end, wide)
        assert ranges.Places(shared).read(encoded) == (start, end)
        first, last = model[start], model[end - 1]
        for _ in range(10):  # typed anywhere, nothing at the ends deleted
            at = r.randint(0, len(model))
            put = r.choice(["x", "äö", "😀"])
            sync.apply_spans(shared, "".join(ch for ch, _ in model), [(at, at, put)])
            model[at:at] = [(ch, -1) for ch in put]
        found = ranges.Places(shared).read(encoded)
        assert found and found[0] == model.index(first)
        assert found[1] == model.index(last) + 1 or wide and found[1] > model.index(last)
        assert not ranges.Places(Doc().get("typst", type=Text)).read(encoded) or not first


# --- suggestions on a document ----------------------------------------------------------------

def suggest(c, did, old, new, **extra):
    r = c.post(f"/api/docs/{did}/suggestions/batch", json={"changes": [{"old_string": old, "new_string": new}], **extra})
    assert r.status_code == 200, r.text
    return r.json()["suggestions"][0]["id"]


def listed(c, did, cid):
    return next(x for x in c.get(f"/api/docs/{did}/comments").json()["comments"] if x["id"] == cid)


def decide(c, did, cid, action="accept", **body):
    return c.post(f"/api/docs/{did}/suggestions/{cid}/{action}", json=body)


def text(c, did):
    live, saved = sync.room_text(did), c.get(f"/api/docs/{did}").json()["content"]
    return saved if live is None else live


def test_accepting_touches_only_the_changed_words(c):
    """Suggestions of one line, and the place of a comment in it, survive each other."""
    register_user(c, "alice")
    did = make_doc(c, "Mill", LINE)
    first, second = suggest(c, did, LINE, LINE.replace("old", "ancient")), suggest(c, did, LINE, LINE.replace("corn", "wheat"))
    shared = sync.room(did).doc.get("typst", type=Text)
    at = LINE.index("river")
    comment = ranges.Places(shared).write(at, at + 5)
    assert decide(c, did, first).status_code == decide(c, did, second).status_code == 200
    assert text(c, did) == "The ancient mill stands by the river and grinds the wheat.\n"
    start, end = ranges.Places(shared).read(comment)
    assert text(c, did)[start:end] == "river"


def test_a_suggestion_keeps_its_place_when_its_text_appears_again(c):
    register_user(c, "alice")
    did = make_doc(c, "Twice", "ä one\ntwo\n")
    cid = suggest(c, did, "two", "2")
    sync.edit_text(did, lambda t: "two\n" + t + "not two\n")
    seen = listed(c, did, cid)
    assert (seen["suggestion_state"], seen["suggestion_old"], seen["replacement"], seen["anchor"]) == ("open", "two", "2", 3)
    assert decide(c, did, cid).status_code == 200
    assert text(c, did) == "two\nä one\n2\nnot two\n"


def test_a_conflict_shows_both_texts_and_can_be_settled(c):
    register_user(c, "alice")
    did = make_doc(c, "Clash", LINE)
    cid = suggest(c, did, "old mill", "ancient mill")
    sync.edit_text(did, lambda t: t.replace("old", "new"))
    seen = listed(c, did, cid)
    assert (seen["suggestion_state"], seen["suggestion_old"], seen["replacement"], seen["suggestion_now"]) == ("conflict", "old mill", "ancient mill", "new mill")
    for body in ({}, {"now": "something else"}):
        r = decide(c, did, cid, **body)
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "conflict")
    assert decide(c, did, cid, now="new mill").status_code == 200
    assert text(c, did) == LINE.replace("old", "ancient")
    assert decide(c, did, cid, "reopen").status_code == 200  # back to what stood there, not to what the author had seen
    assert text(c, did) == LINE.replace("old", "new")


def test_a_suggestion_made_by_hand_meanwhile_is_done(c):
    register_user(c, "alice")
    did = make_doc(c, "Done", "One.\n")
    cid = suggest(c, did, "One.\n", "One.\nTwo.\n")
    sync.edit_text(did, lambda t: t + "Two.\n")
    assert listed(c, did, cid)["suggestion_state"] == "done"
    assert decide(c, did, cid).status_code == 200
    assert text(c, did) == "One.\nTwo.\n"


def test_decisions_can_be_taken_back(c):
    register_user(c, "alice")
    did = make_doc(c, "Back", LINE)
    cid = suggest(c, did, "old", "ancient")
    assert decide(c, did, cid).status_code == 200
    sync.edit_text(did, lambda t: t.replace("corn", "wheat"))
    assert decide(c, did, cid, "reopen").status_code == 200
    assert text(c, did) == LINE.replace("corn", "wheat")
    assert (listed(c, did, cid)["suggestion_state"], listed(c, did, cid)["resolved"]) == ("open", 0)
    assert decide(c, did, cid, "reject").status_code == decide(c, did, cid, "reopen").status_code == 200
    assert decide(c, did, cid, "reopen").json()["detail"]["code"] == "decided"
    assert decide(c, did, cid).status_code == 200
    assert text(c, did) == LINE.replace("corn", "wheat").replace("old", "ancient")


def test_a_draft_made_on_an_older_text_can_always_be_sent(c):
    register_user(c, "alice")
    did = make_doc(c, "Draft", LINE + "Second line.\n")
    base = text(c, did)
    sync.edit_text(did, lambda t: t.replace("old", "new").replace("Second line", "Second long line"))
    r = c.post(f"/api/docs/{did}/suggestions/batch", json={"base": base, "changes": [
        {"old_string": LINE, "new_string": LINE.replace("old", "ancient")}, {"old_string": "Second line.\n", "new_string": "Second line!\n"}]})
    assert r.status_code == 200, r.text
    clash, fits = (listed(c, did, s["id"]) for s in r.json()["suggestions"])
    assert (clash["suggestion_state"], fits["suggestion_state"]) == ("conflict", "open")
    assert fits["replacement"] == "Second long line!\n"


def test_documents_with_windows_line_breaks_take_suggestions(c):
    register_user(c, "alice")
    did = make_doc(c, "Windows", "one\r\ntwo\r\nthree\r\n")
    cid = suggest(c, did, "one\ntwo\n", "one\nzwei\n", base="one\ntwo\nthree\n")
    assert decide(c, did, cid).status_code == 200
    assert text(c, did) == "one\nzwei\nthree\n"
    assert c.post(f"/api/docs/{did}/save", json={"content": "a\r\nb\r\n", "force": True}).status_code == 200
    assert sync.room_text(did) == "a\nb\n"


def test_suggestions_and_decisions_reach_the_others(c, monkeypatch):
    from backend.services import suggestions
    register_user(c, "bob")
    register_user(c, "alice")
    did = make_doc(c, "News", LINE)
    assert c.post(f"/api/docs/{did}/share", json={"username": "bob", "role": "reviewer"}).status_code == 200
    told = []
    monkeypatch.setattr(suggestions, "emit_doc", lambda doc, kind, exclude="", **kw: told.append((doc, kind, exclude)))
    login(c, "bob")
    cid = suggest(c, did, LINE, LINE.replace("old", "ancient"))
    login(c, "alice")
    assert decide(c, did, cid).status_code == 200
    assert told == [(did, "comment", "bob"), (did, "comment", "alice")]
    con = db.connect()
    try:
        rows = con.execute("SELECT recipient, text FROM notifications WHERE type='comment' AND doc_id=? ORDER BY recipient", (did,)).fetchall()
    finally:
        con.close()
    assert [tuple(r) for r in rows] == [("alice", "old → ancient"), ("bob", "accepted: old → ancient")]
