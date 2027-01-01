"""The app servers of the e2e workers: python e2e/server.py [--stress] DATA_DIR... Started by conftest.py.

The app is imported once, a second of CPU time. Then every server is a fork with its own DATA_DIR, which gets the files port and server.log.

Catalogue requests get recorded answers: no test may reach the real ones."""
import asyncio
import json
import os
import random
import re
import signal
import socket
import sqlite3
import sys
import threading
from pathlib import Path

import httpx
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))



def _failed(*error):
    sys.__excepthook__(*error)
    (Path(sys.argv[-1]).parent / "failed").touch()  # the tests stop waiting for a server


sys.excepthook = _failed

_sqlite_connect = sqlite3.connect


def _connect_without_fsync(*args, **kwargs):
    con = _sqlite_connect(*args, **kwargs)
    con.execute("PRAGMA synchronous=OFF")  # throwaway data: do not wait for the runner's disk
    return con


sqlite3.connect = _connect_without_fsync  # type: ignore[assignment]

from backend import auth, convert, convert_export, convert_tex, db, main, pandoc, sync  # noqa: E402
from backend.services import cite_lookup, source_fetch  # noqa: E402

sync.WRITE_BEHIND_FLUSH_SECONDS = 0.2  # instead of 2: live text is saved on this beat, and tests wait for what the server has
auth.CURRENT_ROUNDS = 10_000  # 600k PBKDF2 rounds cost ~0.3s per register/login; the browser suite tests no hashing
# CI's browser jobs have no Pandoc. The real conversion has its own tests (tests/test_convert*.py).
pandoc.command = lambda: ["pandoc"]
convert.convert = lambda kind, data, info: {"text": "= Imported text", "images": [], "bibliography": "",
                                            "issues": {"comment": 2, "header_footer": 1, "formula": 3} if kind == "docx" else {}}
convert_tex.convert = lambda main, texts, pictures, files, lang, bib_name: {
    "text": f'#let todo(body) = highlight(body)\n= From {main}\n#todo[Drawing not converted]', "bibliography": "@book{a, title={T}}",
    "issues": {"drawing": 1, "formula": 1}, "marks": 2, "sources": []}
convert_export.convert = lambda kind, main_text, files: {"data": main_text.encode(), "suffix": kind,
                                                           "issues": {"image": 1, "picture": 2, "script": 1} if "broken" in main_text else {"picture": 2}}

ARTICLE = json.loads((Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "cite" / "crossref-article.json").read_text(encoding="utf-8"))
PAPER = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "sources" / "paper.pdf"


def _paper(ident: str, doi: str, title: str, authors: list[str], year: int, cited: int, journal: str, abstract: str, pdf: str = "") -> dict:
    return {"id": f"https://openalex.org/{ident}", "doi": f"https://doi.org/{doi}" if doi else None, "display_name": title, "title": title, "type": "article",
            "publication_year": year, "publication_date": f"{year}-03-01", "cited_by_count": cited, "authorships": [{"author": {"display_name": a}} for a in authors],
            "primary_location": {"source": {"display_name": journal, "type": "journal"}}, "biblio": {}, "best_oa_location": {"is_oa": True, "pdf_url": pdf} if pdf else None,
            "locations": [{"is_oa": True, "pdf_url": pdf}] if pdf else [], "abstract_inverted_index": {word: [i] for i, word in enumerate(dict.fromkeys(abstract.split()))}}


PAPERS = [
    _paper("W100", "", "Rain gardens in dense cities", ["Ada Example", "Bo Sample"], 2021, 1280, "Journal of Urban Water",
           "We measured how small planted basins hold back heavy rain over three summers.", "https://papers.example/rain.pdf"),
    _paper("W200", "10.1038/nature14539", "Deep learning", ["Yann LeCun", "Yoshua Bengio", "Geoffrey Hinton"], 2015, 71204, "Nature", "Representation learning with many layers."),
    _paper("W300", "", "Street trees and summer heat", ["Cy Placeholder"], 2018, 342, "City Climate", "Shade lowers the surface temperature of paved streets."),
]


async def fetch(url: str, accept: str) -> tuple[int, httpx.Headers, bytes]:
    if "api.openalex.org/works?" in url:
        years = re.search(r"publication_year%3A(\d*)-(\d*)", url)
        first, last = (int(years[1] or 0), int(years[2] or 9999)) if years else (0, 9999)
        found = [p for p in PAPERS if first <= p["publication_year"] <= last and ("has_pdf_url" not in url or p["best_oa_location"])]
        return 200, httpx.Headers(), json.dumps({"meta": {"count": len(found)}, "results": found}).encode()
    if "api.openalex.org/works/" in url:
        paper = next((p for p in PAPERS if p["id"].rsplit("/", 1)[1] + "?" in url or p["doi"] and "10.1038%2Fnature14539" in url), None)
        return (200 if paper else 404), httpx.Headers(), json.dumps(paper).encode()
    known = "10.1038%2Fnature14539" in url
    return (200 if known else 404), httpx.Headers(), json.dumps(ARTICLE).encode() if known else b""


async def get_pdf(url: str, dest: Path, limit: int) -> str:
    if url != "https://papers.example/rain.pdf":
        raise source_fetch.Unusable("HTTP 404")
    dest.write_bytes(PAPER.read_bytes())
    return ""


cite_lookup._fetch = fetch
source_fetch._get = get_pdf

STRESS = "--stress" in sys.argv
_vendor: dict[str, list[dict]] = {}


async def app(scope, receive, send):
    if STRESS and scope["type"] in ("http", "websocket") and scope["path"].startswith(("/api/", "/ws/")):
        # A random delay for every API call: nothing can rely on the order or speed of the answers.
        await asyncio.sleep(random.uniform(0, 0.4))
    if scope["type"] == "http" and scope["path"].startswith("/vendor/"):
        await _send_vendor(scope, receive, send)
    else:
        await main.app(scope, receive, send)


async def _send_vendor(scope, receive, send):
    """Every test has an empty browser cache and loads the compiler and all fonts again. The app answers the first
    request for a file, later ones get the same answer from memory, uncompressed: packing helps nobody on localhost."""
    if scope["path"] not in _vendor:
        messages: list[dict] = []

        async def record(message):
            messages.append(message)

        async def stay():
            # A page that closes during its first load must not cut the file short for everyone after it.
            await asyncio.Event().wait()

        headers = [(k, v) for k, v in scope["headers"] if k not in (b"accept-encoding", b"range")]
        await main.app({**scope, "headers": headers}, stay, record)
        body = b"".join(m.get("body", b"") for m in messages[1:])
        answer = [messages[0], {"type": "http.response.body", "body": body}]
        if messages[0]["status"] != 200:
            for message in answer:
                await send(message)
            return
        assert len(body) == int(dict(messages[0]["headers"])[b"content-length"])
        _vendor[scope["path"]] = answer
    for message in _vendor[scope["path"]]:
        await send(message)


async def serve(data: Path) -> None:
    # Playwright reuses idle connections: after the default 5 s the server could hang up just as the next request arrives.
    server = uvicorn.Server(uvicorn.Config(app, timeout_keep_alive=3600))
    # The system picks a free port and it is ours from then on: a port looked up beforehand can go to another worker's server.
    with socket.create_server(("127.0.0.1", 0)) as sock:
        running = asyncio.create_task(server.serve([sock]))
        while not server.started and not running.done():
            await asyncio.sleep(0.02)
        if server.started:
            port_file = data / "port"
            port_file.with_suffix(".tmp").write_text(str(sock.getsockname()[1]))
            port_file.with_suffix(".tmp").replace(port_file)  # never seen half written
        await running


def start(data: Path) -> None:
    if os.fork():
        return
    log = os.open(data / "server.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    os.dup2(log, 1)
    os.dup2(log, 2)
    os.environ["DATA_DIR"] = str(data)  # every path of the app follows it
    db.init_db()
    asyncio.run(serve(data))
    os._exit(0)


def _end_with_pytest() -> None:
    os.read(0, 1)
    os.killpg(0, signal.SIGKILL)


if __name__ == "__main__":
    for folder in sys.argv[1:]:
        if folder != "--stress":
            start(Path(folder))
    # pytest holds the other end of stdin: when it is gone, however it ended, the servers go too.
    threading.Thread(target=_end_with_pytest, daemon=True).start()
    os.wait()
    raise RuntimeError("a server ended, see its server.log")
