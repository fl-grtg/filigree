"""Comparing sources with Crossref (POST /api/cite/check), against made-up answers."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from conftest import register_user

from backend.services import cite_check, cite_lookup

ARTICLE = json.loads((Path(__file__).parent / "fixtures" / "cite" / "crossref-article.json").read_text(encoding="utf-8"))["message"]


@pytest.fixture
def crossref(monkeypatch):
    asked: list[str] = []
    answer: dict[str, Any] = {"status": 200, "items": []}

    async def fetch(url: str, accept: str) -> tuple[int, httpx.Headers, bytes]:
        asked.append(url)
        return answer["status"], httpx.Headers(), json.dumps({"message": {"items": answer["items"]}}).encode()

    monkeypatch.setattr(cite_lookup, "_fetch", fetch)
    monkeypatch.setattr(cite_lookup, "BUSY_WAIT", 0)
    monkeypatch.setattr(cite_lookup, "_crossref_turn", asyncio.Semaphore(1))
    cite_check._cache.clear()
    yield asked, answer
    cite_check._cache.clear()


def check(*dois: str) -> dict[str, Any]:
    return asyncio.run(cite_check.check(list(dois)))


def test_facts_of_a_work(crossref):
    _, answer = crossref
    online = {"date-parts": [[2014, 12, 1]]}
    answer["items"] = [{**ARTICLE, "published-online": online, "updated-by": [{"type": "correction"}]},
                       {"DOI": "10.1234/Gone", "title": ["Gone"], "type": "journal-article", "issued": {"date-parts": [[None]]}, "updated-by": [{"type": "retraction"}]}]
    out = check("10.1038/NATURE14539", "10.1234/gone", "10.1234/unknown")
    assert out["complete"]
    assert set(out["works"]) == {"10.1038/nature14539", "10.1234/gone"}
    article = out["works"]["10.1038/nature14539"]
    assert (article["title"], article["years"], article["retracted"]) == ("Deep learning", ["2014", "2015"], False)
    assert "journaltitle = {Nature}" in article["biblatex"]
    assert out["works"]["10.1234/gone"]["retracted"] and out["works"]["10.1234/gone"]["years"] == []


def test_many_sources_are_few_questions_and_answers_are_kept(crossref):
    asked, _ = crossref
    dois = [f"10.1234/{i}" for i in range(cite_check.BATCH + 1)]
    assert check(*dois, *dois) == {"works": {}, "complete": True}
    assert len(asked) == 2
    check(*dois)
    assert len(asked) == 2


def test_only_plain_dois_reach_crossref(crossref):
    asked, _ = crossref
    check("no doi", "10.1234/a,type:book", "10.48550/arXiv.1706.03762", "10.1234/a b", "10.1234/x&rows=9#y")
    assert len(asked) == 1 and "filter=doi:10.1234%2Fx%26rows%3D9%23y&rows=25&" in asked[0]


def test_an_outage_is_said_and_not_kept(crossref):
    _, answer = crossref
    answer["status"] = 503
    assert check("10.1038/nature14539") == {"works": {}, "complete": False}
    answer.update(status=200, items=[ARTICLE])
    assert check("10.1038/nature14539")["works"]


def test_route_needs_an_account(c, crossref):
    assert c.post("/api/cite/check", json={"dois": []}).status_code == 401
    register_user(c, "alice")
    assert c.post("/api/cite/check", json={"dois": ["10.1234/a"]}).json() == {"works": {}, "complete": True}
