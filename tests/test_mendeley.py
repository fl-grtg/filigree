"""Mendeley: OAuth connection, token renewal, folders as linked .bib files, and single entries."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from conftest import login, make_doc, project_of, put_file, register_user

from backend import db
from backend.services import cite_entry, mendeley, mendeley_client, project_git, zotero_bib

ALICE, GROUP, FOLDER = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000001", "cccccccc-0000-4000-8000-000000000001"


def doc(n: int, title: str, key: str = "", **more: Any) -> dict[str, Any]:
    return {"id": f"dddddddd-0000-4000-8000-{n:012d}", "type": "journal", "title": title, "year": 2000 + n, "citation_key": key,
            "authors": [{"last_name": "Doe", "first_name": "Jane"}], **more}


@dataclass
class Fake:
    """The endpoints of api.mendeley.com the app uses, as its documentation describes them."""
    library: list[dict[str, Any]] = field(default_factory=lambda: [doc(1, "Alpha", "Doe2001"), doc(2, "Beta", "Doe2002"), doc(3, "Gamma", "Doe2003")])
    folder: list[int] = field(default_factory=lambda: [0, 1])
    page: int = 2
    valid: str = "access-1"
    refresh: str = "refresh-1"
    grants: list[dict[str, str]] = field(default_factory=list)
    revoked: bool = False
    status: int = 0
    profile: str = ALICE
    hosts: set[str] = field(default_factory=set)
    during: Any = None  # runs while the documents are read

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.hosts.add(req.url.host)
        path, query = req.url.path, dict(req.url.params)
        if path == "/oauth/token":
            form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            assert req.headers["authorization"] == httpx.BasicAuth("app", "app-secret")._auth_header
            assert form["redirect_uri"] == "https://typst.example/api/mendeley/callback"
            self.grants.append(form)
            if self.revoked or form.get("refresh_token", self.refresh) != self.refresh or form.get("code", "good-code") != "good-code":
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "no"})
            n = len(self.grants)
            self.valid, self.refresh = f"access-{n}", f"refresh-{n}"
            return httpx.Response(200, json={"access_token": self.valid, "refresh_token": self.refresh, "expires_in": 3600, "token_type": "bearer"})
        if req.headers.get("authorization") != f"Bearer {self.valid}":
            return httpx.Response(401, json={"message": "Token has expired"})
        if self.status:
            return httpx.Response(self.status, headers={"Retry-After": "30"})
        if path == "/profiles/v2/me":
            return httpx.Response(200, json={"id": self.profile, "display_name": "Alice A."})
        if path == "/groups/v2":
            return httpx.Response(200, json=[{"id": GROUP, "name": "Lab", "role": "normal"}, {"id": ALICE, "name": "Old", "role": "follower"}])
        if path == "/folders":
            return httpx.Response(200, json=[{"id": FOLDER, "name": "Thesis"}] if "group_id" not in query else [])
        if path.startswith("/folders/"):
            return httpx.Response(200 if path.endswith(FOLDER) else 404, json={})
        if path == "/documents":
            if self.during:
                self.during()
            rows = [self.library[i] for i in self.folder] if "folder_id" in query else [] if "group_id" in query else self.library
            at = int(query.get("marker", 0))
            more = {"Link": f'<https://evil.example/documents?view=bib&limit=500&marker={at + self.page}>; rel="next"'} if at + self.page < len(rows) else {}
            return httpx.Response(200, json=rows[at:at + self.page], headers=more)
        if path.startswith("/documents/"):
            return next((httpx.Response(200, json=d) for d in self.library if path.endswith(d["id"])), httpx.Response(404))
        if path == "/search/documents":
            hits = [d for d in self.library if query["query"].lower() in d["title"].lower()]
            return httpx.Response(200, json=hits) if hits else httpx.Response(404)
        raise AssertionError(path)


@pytest.fixture()
def fake(monkeypatch) -> Fake:
    monkeypatch.setenv("MENDELEY_CLIENT_ID", "app")
    monkeypatch.setenv("MENDELEY_CLIENT_SECRET", "app-secret")
    monkeypatch.setenv("MENDELEY_REDIRECT_URI", "https://typst.example/api/mendeley/callback")
    monkeypatch.setattr(mendeley_client, "_backoff_until", 0.0)
    mendeley._pending.clear()
    f = Fake()
    monkeypatch.setattr(mendeley_client, "_http_client", lambda: httpx.AsyncClient(base_url=mendeley_client.API_BASE, transport=httpx.MockTransport(f)))
    return f


def connect(c, **answer: str) -> str:
    url = c.post("/api/mendeley/connect").json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    r = c.get("/api/mendeley/callback", params={"state": state, "code": "good-code", **answer}, follow_redirects=False)
    assert r.status_code == 302
    return r.headers["location"]


def setup(c, name: str = "alice") -> str:
    register_user(c, name)
    assert connect(c) == "/?mendeley=connected"
    return project_of(c, make_doc(c, "Paper"))


def link(c, pid: str, path: str = "refs.bib", **more: str):
    return c.post(f"/api/projects/{pid}/mendeley/link", json={"path": path, "library_type": "user", "library_id": ALICE, **more})


def sync(c, pid: str, path: str = "refs.bib", **more: Any):
    return c.post(f"/api/projects/{pid}/mendeley/sync", json={"path": path, **more})


def text(c, pid: str, path: str = "refs.bib") -> str:
    return c.get(f"/api/projects/{pid}/files/{path}").text


def row(c, pid: str, path: str = "refs.bib") -> dict[str, Any]:
    return next(f for f in c.get(f"/api/projects/{pid}").json()["files"] if f["path"] == path)


def keys(c, pid: str, path: str = "refs.bib") -> list[str]:
    return zotero_bib.entry_keys(text(c, pid, path))


def stored() -> dict[str, Any]:
    con = db.connect()
    try:
        return dict(con.execute("SELECT * FROM mendeley_accounts").fetchone())
    finally:
        con.close()


def test_without_the_app_of_the_server_mendeley_is_off(c, monkeypatch):
    for name in ("MENDELEY_CLIENT_ID", "MENDELEY_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    register_user(c, "alice")
    assert c.get("/api/me").json()["mendeley"] is False
    assert c.get("/api/mendeley/status").json()["enabled"] is False
    assert c.post("/api/mendeley/connect").status_code == 404
    monkeypatch.setenv("MENDELEY_CLIENT_ID", "app")  # half of it is not enough
    assert c.get("/api/me").json()["mendeley"] is False


def test_connecting_stores_sealed_tokens_and_logs_none(c, fake, caplog):
    caplog.set_level(logging.DEBUG)
    register_user(c, "alice")
    r = c.post("/api/mendeley/connect")
    url, cookie = urlsplit(r.json()["url"]), r.headers["set-cookie"]
    asked = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://api.mendeley.com/oauth/authorize"
    assert asked == {"client_id": "app", "redirect_uri": "https://typst.example/api/mendeley/callback", "response_type": "code", "scope": "all", "state": asked["state"]}
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert connect(c) == "/?mendeley=connected"
    status = c.get("/api/mendeley/status").json()
    assert status["connected"] and status["name"] == "Alice A." and "access-1" not in json.dumps(status)
    sealed = stored()["token_enc"]
    assert "access-1" not in sealed and json.loads(project_git.unseal(sealed))["refresh"] == "refresh-1"
    ours = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    assert not any(secret in ours for secret in ("access-1", "refresh-1", "good-code", "app-secret"))
    assert c.delete("/api/mendeley/disconnect").json() == {"ok": True}
    assert not c.get("/api/mendeley/status").json()["connected"]


def test_the_answer_needs_the_state_of_this_browser_and_member(c, fake):
    register_user(c, "alice")
    state = parse_qs(urlsplit(c.post("/api/mendeley/connect").json()["url"]).query)["state"][0]

    def back(**params: str) -> str:
        return c.get("/api/mendeley/callback", params=params, follow_redirects=False).headers["location"]

    assert back(state="other", code="good-code") == "/?mendeley=expired"
    assert back(state=state, code="good-code") == "/?mendeley=expired"  # its cookie went with the first answer
    state = parse_qs(urlsplit(c.post("/api/mendeley/connect").json()["url"]).query)["state"][0]
    cookie = c.cookies.get(mendeley.STATE_COOKIE)
    register_user(c, "bob")
    c.cookies.set(mendeley.STATE_COOKIE, cookie, domain="testserver.local", path="/api/mendeley")
    assert back(state=state, code="good-code") == "/?mendeley=expired"  # another member
    assert not fake.grants
    login(c, "alice")
    assert connect(c, error="access_denied") == "/?mendeley=denied"
    assert connect(c, code="bad-code") == "/?mendeley=failed"
    url = c.post("/api/mendeley/connect").json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    mendeley._pending[state] = (*mendeley._pending[state][:2], time.monotonic() - 1)
    assert back(state=state, code="good-code") == "/?mendeley=expired"
    c.cookies.clear()
    assert back(state=state, code="good-code") == "/?mendeley=failed"  # signed out


def test_an_ended_token_is_renewed_and_a_withdrawn_one_shows_in_the_settings(c, fake):
    setup(c)
    fake.valid = "ended"
    assert [x["name"] for x in c.get("/api/mendeley/libraries").json()["libraries"]] == ["Alice A.", "Lab"]
    assert fake.grants[-1]["grant_type"] == "refresh_token"
    assert json.loads(project_git.unseal(stored()["token_enc"]))["refresh"] == fake.refresh  # the new one, the old is void
    fake.valid, fake.revoked = "ended", True
    assert c.get("/api/mendeley/libraries").status_code == 401
    assert "connect it again" in c.get("/api/mendeley/status").json()["account_error"]
    fake.revoked = False
    fake.valid = json.loads(project_git.unseal(stored()["token_enc"]))["access"]  # a passing refusal
    assert c.get("/api/mendeley/libraries").is_success and c.get("/api/mendeley/status").json()["account_error"] == ""
    assert connect(c) == "/?mendeley=connected"
    assert c.get("/api/mendeley/status").json()["account_error"] == ""


def test_parallel_requests_renew_a_token_once(c, fake):
    setup(c)
    fake.valid = "ended"

    async def both() -> None:
        await asyncio.gather(*(mendeley.list_libraries("alice") for _ in range(4)))

    asyncio.run(both())
    assert [g["grant_type"] for g in fake.grants] == ["authorization_code", "refresh_token"]


def test_a_disconnect_during_the_renewal_stays(c, fake, monkeypatch):
    setup(c)
    fake.valid, renew = "ended", mendeley_client.request_token

    async def slow(*args: Any, **kw: Any) -> dict[str, Any]:
        got = await renew(*args, **kw)
        mendeley.disconnect("alice")
        return got

    monkeypatch.setattr(mendeley_client, "request_token", slow)
    assert c.get("/api/mendeley/libraries").status_code == 409
    assert not c.get("/api/mendeley/status").json()["connected"]


def test_a_library_and_a_folder_fill_a_file(c, fake):
    pid = setup(c)
    assert c.get(f"/api/mendeley/libraries/user/{ALICE}/collections").json()["collections"] == [{"key": FOLDER, "name": "Thesis", "parent_key": ""}]
    assert c.get(f"/api/mendeley/libraries/user/{GROUP}/collections").status_code == 403
    assert link(c, pid).json()["item_count"] == 3  # two pages
    assert keys(c, pid) == ["Doe2001", "Doe2002", "Doe2003"] and text(c, pid).startswith("% Synced from Mendeley (Alice A.)")
    assert fake.hosts == {"api.mendeley.com"}  # a next link elsewhere does not get the token
    assert link(c, pid, "folder.bib", collection_key=FOLDER, collection_name="Thesis").json()["item_count"] == 2
    shown = row(c, pid, "folder.bib")["mendeley"]
    assert (shown["provider"], shown["direction"], shown["collection_name"], shown["linked_by"]) == ("mendeley", "pull", "Thesis", "alice")
    assert link(c, pid, "group.bib", library_type="group", library_id=GROUP).json()["item_count"] == 0
    assert link(c, pid, "gone.bib", collection_key=ALICE).status_code == 404  # not an empty file
    assert link(c, pid, "other.bib", library_id=GROUP).status_code == 403


def test_a_sync_writes_only_changes_and_follows_the_folder(c, fake):
    pid = setup(c)
    link(c, pid, collection_key=FOLDER)
    before = row(c, pid)["version"]
    assert sync(c, pid).json()["unchanged"] and row(c, pid)["version"] == before
    fake.folder = [1, 2]  # moved in Mendeley, no document changed
    assert sync(c, pid).json()["item_count"] == 2 and keys(c, pid) == ["Doe2002", "Doe2003"]


def test_edits_made_here_pause_the_sync(c, fake):
    pid = setup(c)
    link(c, pid)
    put_file(c, pid, "refs.bib", text(c, pid).replace("Alpha", "Mine").encode(), version=row(c, pid)["version"])
    fake.library[1]["title"] = "Beta 2"
    refused = sync(c, pid)
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "local_changes"
    asyncio.run(mendeley.sync_all())
    assert "Mine" in text(c, pid) and "Beta 2" not in text(c, pid) and row(c, pid)["mendeley"]["last_error"] == "local_changes"
    assert sync(c, pid, force=True, version="old").json()["detail"]["code"] == "version_mismatch"
    assert sync(c, pid, force=True, version=row(c, pid)["version"]).json()["unchanged"] is False
    assert "Alpha" in text(c, pid) and "Beta 2" in text(c, pid) and row(c, pid)["mendeley"]["last_error"] == ""


def test_a_save_or_unlink_during_the_export_wins(c, fake):
    pid = setup(c)
    link(c, pid)
    fake.library[0]["title"] = "New"

    def save() -> None:
        fake.during = None
        mendeley.project_files.write(pid, "refs.bib", b"@book{own, title={Own}}\n", "alice", force=True)

    fake.during = save
    assert sync(c, pid).status_code == 409 and keys(c, pid) == ["own"]
    fake.during = lambda: mendeley._link(db.connect(), pid, "refs.bib") and mendeley.unlink(pid, "alice", path="refs.bib")
    assert sync(c, pid, force=True, version=row(c, pid)["version"]).status_code == 409
    assert keys(c, pid) == ["own"] and "mendeley" not in row(c, pid)


def test_the_background_sync_respects_the_switch_and_the_rate_limit(c, fake):
    pid = setup(c)
    link(c, pid, "a.bib")
    link(c, pid, "b.bib")
    assert c.patch(f"/api/projects/{pid}/mendeley/link", json={"path": "a.bib", "auto_sync": False}).is_success
    fake.library[0]["title"] = "Changed"
    asyncio.run(mendeley.sync_all())
    assert "Changed" not in text(c, pid, "a.bib") and "Changed" in text(c, pid, "b.bib")
    switch = {"path": "b.bib", "auto_sync": False}
    fake.during = lambda: c.patch(f"/api/projects/{pid}/mendeley/link", json=switch)
    asyncio.run(mendeley.sync_all())
    assert row(c, pid, "b.bib")["mendeley"]["last_error"] == ""  # switched off while it ran: no warning that nothing would clear
    fake.during = None
    assert c.patch(f"/api/projects/{pid}/mendeley/link", json={**switch, "auto_sync": True}).is_success
    fake.status = 429
    assert asyncio.run(mendeley.sync_all()) == (pid, "b.bib") and mendeley_client.backoff_until() > time.monotonic()
    fake.status = 0
    assert sync(c, pid, "b.bib").status_code == 429  # not asked again until then


def test_shared_keys_stay_apart_and_keep_their_document(c, fake):
    pid = setup(c)
    fake.library = [doc(1, "One", "Doe2020"), doc(2, "Two", "Doe2020"), doc(3, "Three", "bad key}")]
    link(c, pid)
    assert keys(c, pid) == ["Doe2020", "Doe2020a", "doe2003"]
    fake.library = fake.library[1:]  # the first one goes: the second is cited as Doe2020a
    fake.library[1]["year"] = 2010  # a made-up key does not follow a correction
    sync(c, pid)
    assert keys(c, pid) == ["Doe2020a", "doe2003"]
    fake.library[0]["citation_key"] = "Renamed"
    sync(c, pid)
    assert keys(c, pid)[0] == "Renamed"


def test_an_existing_file_is_replaced_only_with_consent_and_has_one_source(c, fake, monkeypatch):
    pid = setup(c)
    put_file(c, pid, "refs.bib", b"@book{own, title={Own}}\n")
    asked = link(c, pid)
    assert asked.status_code == 409 and asked.json()["detail"]["code"] == "file_exists"
    with db.tx() as con:
        con.execute("INSERT INTO zotero_links(project_id,path,linked_by,library_type,library_id) VALUES (?,'refs.bib','alice','user','1')", (pid,))
    version = asked.json()["detail"]["version"]
    with monkeypatch.context() as m:
        m.setattr(mendeley_client, "MAX_EXPORT_ITEMS", 2)
        assert link(c, pid, version=version).status_code == 413 and keys(c, pid) == ["own"]  # too large: refused, not cut
    assert link(c, pid, version=version).is_success
    assert "zotero" not in row(c, pid) and row(c, pid)["mendeley"]


def test_a_linked_file_takes_no_entries_moves_with_its_link_and_survives_a_disconnect(c, fake):
    pid = setup(c)
    link(c, pid)
    cite = c.post(f"/api/projects/{pid}/mendeley/cite", json={"item_key": doc(9, "")["id"], "bib_path": "refs.bib"})
    assert cite.status_code == 404
    fake.library.append(doc(9, "Nine", "Doe2009"))
    into = {"item_key": doc(9, "")["id"], "bib_path": "refs.bib"}
    refused = c.post(f"/api/projects/{pid}/mendeley/cite", json=into)
    assert refused.status_code == 409 and "Mendeley library" in refused.json()["detail"]
    assert c.post(f"/api/projects/{pid}/files-move", json={"path": "refs.bib", "target": "sources.bib", "version": row(c, pid)["version"]}).is_success
    assert row(c, pid, "sources.bib")["mendeley"]["linked_by"] == "alice"
    assert c.post("/api/me/name", json={"name": "alicia", "password": "pass1234"}).is_success
    assert row(c, pid, "sources.bib")["mendeley"]["linked_by"] == "alicia" and sync(c, pid, "sources.bib").is_success
    c.delete("/api/mendeley/disconnect")
    assert sync(c, pid, "sources.bib").status_code == 400 and "Doe2001" in keys(c, pid, "sources.bib")
    assert c.delete(f"/api/projects/{pid}/mendeley/link", params={"path": "sources.bib"}).is_success


def test_members_sync_with_the_account_of_the_linker(c, fake):
    pid = setup(c)
    link(c, pid)
    register_user(c, "bob")
    assert sync(c, pid).status_code == 404  # no member
    login(c, "alice")
    c.post(f"/api/projects/{pid}/members", json={"username": "bob", "role": "editor"})
    login(c, "bob")
    fake.library[0]["title"] = "By Alice"
    assert sync(c, pid).is_success and "By Alice" in text(c, pid)
    assert c.patch(f"/api/projects/{pid}/mendeley/link", json={"path": "refs.bib", "auto_sync": False}).status_code == 403
    assert c.get("/api/mendeley/libraries").status_code == 400  # her library stays hers


def test_a_single_entry_goes_into_a_file_once(c, fake):
    pid = setup(c)
    hit = c.get("/api/mendeley/search", params={"q": "alpha"}).json()["items"][0]
    assert (hit["title"], hit["authors"], hit["year"], hit["citekey"]) == ("Alpha", "Doe", "2001", "Doe2001")
    assert c.get("/api/mendeley/search", params={"q": "nothing"}).json() == {"items": []}
    assert "@article{Doe2001," in c.get(f"/api/mendeley/items/{hit['item_key']}").json()["biblatex"]
    into = {"item_key": hit["item_key"], "bib_path": "own.bib"}
    first, again = (c.post(f"/api/projects/{pid}/mendeley/cite", json=into).json() for _ in range(2))
    assert (first["added"], again["added"], again["key"]) == (True, False, "Doe2001") and keys(c, pid, "own.bib") == ["Doe2001"]
    assert c.get("/api/mendeley/items/..%2fprofiles").status_code in (400, 404)


@pytest.mark.parametrize(("kind", "want", "fields"), [
    ("journal", "article", {"journaltitle": "Nature", "number": "4", "pages": "1--9", "issn": "1"}),
    ("conference_proceedings", "inproceedings", {"booktitle": "Nature", "isbn": "2"}),
    ("book_section", "incollection", {"booktitle": "Nature", "publisher": "P"}),
    ("thesis", "thesis", {"institution": "P", "type": "PhD"}),
    ("web_page", "online", {"url": "https://x.org/a_b?c=%20d", "urldate": "2020-02-03"}),
    ("statute", "misc", {"howpublished": "Nature"}),
])
def test_documents_become_biblatex(kind, want, fields):
    made = cite_entry.from_mendeley({
        "type": kind, "title": "DNA & 50% of {x}", "authors": [{"last_name": "van Dyk", "first_name": "A"}, {"last_name": "World Health Organization"}],
        "editors": [{"last_name": "Ed", "first_name": "E"}], "year": 2020, "month": 2, "source": "Nature", "issue": "4", "pages": "1-9", "publisher": "P",
        "genre": "PhD", "identifiers": {"doi": "https://doi.org/10.1/a_b", "issn": "1", "isbn": "2"}, "websites": ["https://x.org/a_b?c=%20d"], "accessed": "2020-02-03"})
    entry = zotero_bib.parse(made["biblatex"], strict=True)[0]
    assert entry["type"] == want and fields.items() <= entry["fields"].items()
    assert entry["fields"]["date"] == "2020-02" and entry["fields"]["doi"] == "10.1/a_b"
    assert entry["fields"]["author"] == "van Dyk, A and {World Health Organization}" and entry["fields"]["editor"] == "Ed, E"
    assert zotero_bib.plain(entry)["title"] == "DNA & 50% of {x}"


def test_codes_of_a_callback_stay_out_of_the_access_log():
    from backend.main import _CallbackQuery
    record = logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d', ("1.2.3.4", "GET", "/api/mendeley/callback?code=abc&state=d", "1.1", 302), None)
    _CallbackQuery().filter(record)
    assert record.getMessage() == '1.2.3.4 - "GET /api/mendeley/callback HTTP/1.1" 302'
