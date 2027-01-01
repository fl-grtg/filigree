"""Run Typst Editor for one visitor, below the path that Jupyter gives it and already signed in. See docs/development/demo.md."""
import asyncio
import gzip
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
import websockets
from starlette.applications import Starlette
from starlette.responses import Response, StreamingResponse
from starlette.routing import Route, WebSocketRoute

APP = "127.0.0.1:18978"
SAMPLE, START = "Welcome", "Start here"  # title of the project, and the document in it that opens first
HOP = {"host", "origin", "referer", "cookie", "connection", "transfer-encoding", "content-length", "keep-alive", "upgrade", "authorization"}
state = {}


async def prepare(client: httpx.AsyncClient) -> None:
    """Sign in the visitor and give them a project."""
    for _ in range(240):
        try:
            if (await client.get("/healthz")).status_code == 200:
                break
        except httpx.TransportError:
            pass
        await asyncio.sleep(0.25)
    for name in ("host", "demo"):  # the first account is the administrator, the visitor is not
        client.cookies.clear()
        r = await client.post("/api/register", json={"username": name, "password": secrets.token_hex(16)})
        r.raise_for_status()
    cookie = {"cookie": "; ".join(f"{k}={v}" for k, v in r.cookies.items())}
    client.cookies.clear()
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name in (f"{START}.typ", "references.bib"):
            z.write(Path(__file__).parent / name, name)
    r = await client.post("/api/docs/import-zip", headers=cookie, files={"f": (f"{SAMPLE}.zip", data.getvalue())},
                          data={"name": f"{SAMPLE}.zip", "documents": json.dumps([f"{START}.typ"])})
    r.raise_for_status()
    docs = (await client.get("/api/docs", headers=cookie)).json()
    state.update(cookie=cookie["cookie"], client=client, doc=next(d["id"] for d in docs["own"] if d["title"] == START))


@asynccontextmanager
async def life(app):
    env = {**os.environ, "DATA_DIR": tempfile.mkdtemp(prefix="typst-demo-"), "REGISTRATION": "open"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", APP.split(":")[1],
                             "--workers", "1", "--no-proxy-headers", "--no-access-log",
                             "--timeout-keep-alive", "60"],  # longer than httpx keeps a connection, else a request meets a closed one
                            cwd="/app", env=env)
    threading.Thread(target=lambda: (proc.wait(), os._exit(1)), daemon=True).start()  # without the editor: Jupyter starts both again
    try:
        async with httpx.AsyncClient(base_url="http://" + APP, timeout=120) as client:
            await prepare(client)
            yield
    finally:
        proc.terminate()


# The editor reads and writes addresses as if it lived at /. These two keep it unaware of the prefix.
SHIM = """<script>{
  const prefix = %s, doc = %s
  globalThis.demoPath = () => location.pathname.startsWith(prefix) ? location.pathname.slice(prefix.length) || '/' : location.pathname
  for (const name of ['pushState', 'replaceState']) {
    const plain = history[name]
    history[name] = function (data, title, url) {
      return plain.call(this, data, title, typeof url === 'string' && url.startsWith('/') && !url.startsWith(prefix + '/') ? prefix + url : url)
    }
  }
  const query = new URLSearchParams(location.search)
  if (query.has('token')) { // Jupyter's, which the editor would take for a sign-in link of its own
    query.delete('token')
    history.replaceState(null, '', location.pathname + (query.size ? '?' + query : '') + location.hash)
  }
  try { // the first visit opens the sample, as if this tab had shown it before
    if (!sessionStorage.getItem('demo-' + doc)) {
      sessionStorage.setItem('demo-' + doc, '1')
      sessionStorage.setItem('typst_last_doc', JSON.stringify({ user: 'demo', id: doc }))
    }
  } catch (e) {}
}</script>"""


def prefixed(html: str, prefix: str) -> str:
    html = html.replace("location.pathname", "demoPath()")
    html = re.sub(r"""(["'`(])/(?=(?:api|vendor)/|(?:vendor-cm|push-sw)\.js|icon[-.]|manifest\.json)""", lambda m: m[1] + prefix + "/", html)
    html = re.sub(r"""(href ?= ?["'])/(?=["'?])""", lambda m: m[1] + prefix + "/", html)
    html = html.replace("${location.host}/ws", "${location.host}" + prefix + "/ws").replace("location.origin + '/?", f"location.origin + '{prefix}/?")
    return html.replace("<head>", "<head>" + SHIM % (json.dumps(prefix), json.dumps(state["doc"])), 1)


async def http(req):
    headers = [(k, v) for k, v in req.headers.items() if k.lower() not in HOP] + [("cookie", state["cookie"])]
    page = req.method == "GET" and "text/html" in req.headers.get("accept", "")  # opened in the address bar, not fetched
    if page:
        headers = [(k, v) for k, v in headers if k != "accept-encoding"] + [("accept-encoding", "identity")]
    up = state["client"].build_request(req.method, req.scope["raw_path"].decode(), params=req.query_params.multi_items(), headers=headers,
                                       content=None if req.method in ("GET", "HEAD") else req.stream())
    res = await state["client"].send(up, stream=True)
    page = page and res.headers.get("content-type", "").startswith("text/html")
    out = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in res.headers.multi_items()
           if k.lower() not in HOP | {"set-cookie"} and not (page and k.lower() in ("etag", "content-encoding"))]
    if page:
        body = prefixed((await res.aread()).decode(), req.headers.get("x-forwarded-context", "").rstrip("/"))
        await res.aclose()
        reply = Response(gzip.compress(body.encode(), 6), res.status_code)
        out += [(b"content-encoding", b"gzip"), (b"content-length", str(len(reply.body)).encode())]
    else:
        async def body():
            try:
                async for chunk in res.aiter_raw():
                    yield chunk
            finally:
                await res.aclose()
        reply = StreamingResponse(body(), res.status_code)
        if "content-length" in res.headers:
            out.append((b"content-length", res.headers["content-length"].encode()))
    reply.raw_headers = out
    return reply


async def ws(sock):
    url = f"ws://{APP}{sock.scope['raw_path'].decode()}" + (f"?{sock.url.query}" if sock.url.query else "")
    async with websockets.connect(url, additional_headers={"Cookie": state["cookie"]}, max_size=None) as up:
        await sock.accept()

        async def down():
            try:
                async for m in up:
                    await (sock.send_text(m) if isinstance(m, str) else sock.send_bytes(m))
            finally:
                try:
                    await sock.close(up.close_code if up.close_code and up.close_code not in (1005, 1006) else 1000)
                except RuntimeError:
                    pass

        task = asyncio.create_task(down())
        try:
            while (m := await sock.receive())["type"] == "websocket.receive":
                await up.send(m["text"] if m.get("text") is not None else m["bytes"])
        except websockets.ConnectionClosed:
            pass
        finally:
            await up.close()
            await asyncio.gather(task, return_exceptions=True)


app = Starlette(lifespan=life, routes=[
    WebSocketRoute("/{path:path}", ws),
    Route("/{path:path}", http, methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])])

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning", ws_max_size=64 * 2**20)
