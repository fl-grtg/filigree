"""Browser regression fixtures using a temporary database and self-hosted assets.

Playwright and Chromium must be installed; missing browser dependencies fail
instead of silently skipping CI coverage. No production or dev-project data is used.
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import Browser, BrowserContext, Page, expect, sync_playwright  # noqa: E402

from scripts.shard_tests import pytest_addoption, pytest_collection_modifyitems  # noqa: E402, F401

TIMEOUT = 30_000  # only a failing test ever waits this long, so be generous to a loaded runner
expect.set_options(timeout=TIMEOUT)

# E2E_STRESS=1 makes races fail on the first run instead of on every fiftieth: the page gets a quarter of the CPU
# and every API answer arrives after a random delay. See CONTRIBUTING.md, "Tests must not be flaky".
STRESS = os.environ.get("E2E_STRESS") == "1"
# E2E_TRACE=1 records a Playwright trace. Off by default: serializing the 2 MB page on every action
# took over 40 % of the suite's time.
TRACE = os.environ.get("E2E_TRACE") == "1"

_new_context, _close_context = Browser.new_context, BrowserContext.close
_kept: dict[BrowserContext, str] = {}  # contexts that can serve another test, with their options
_idle: dict[str, list[BrowserContext]] = {}  # those that wait for one, by their options


def _calm_context(self, **kwargs):
    """A browser context for a user of a test: an emptied one of an earlier test, or a new one.

    An emptied context still has the vendor files and compiled scripts in its cache. Loading the page takes a third of the time then.
    """
    # No CSS animations and no gliding scrolls: less work per frame, and no test measures something that still moves.
    # A test about an animation turns it on with page.emulate_media(reduced_motion="no-preference").
    # English whatever the language of the computer is.
    kwargs = {"reduced_motion": "reduce", "locale": "en-US", **kwargs}
    key = repr(sorted(kwargs.items()))
    if _idle.get(key):
        context = _idle[key].pop()
    else:
        context = _new_context(self, **kwargs)
        # The app warms up a second compiler when idle, a quarter of a test's CPU time. It also collects changes for 1 to 2.5 s before it saves or refreshes a list.
        context.add_init_script("window.__noWarm = window.__quick = true")
        if "base_url" in kwargs and "storage_state" not in kwargs:
            _kept[context] = key
    context.set_default_timeout(TIMEOUT)
    context.set_default_navigation_timeout(60_000)  # the first load of a cold browser can stall on a busy runner
    return context


def _empty_context(self, **kwargs):
    """Instead of closing it: nothing of this test may reach the next one, except cached files."""
    if self not in _kept:
        return _close_context(self, **kwargs)
    for page in self.pages:
        page.close()
    self.set_offline(False)
    self.unroute_all()
    self.clear_permissions()
    page = self.new_page()
    origin = re.search(r"'base_url', '([^']+)'", _kept[self])
    assert origin
    self.new_cdp_session(page).send("Storage.clearDataForOrigin", {"origin": origin[1], "storageTypes": "all"})
    page.close()
    self.clear_cookies()
    _idle.setdefault(_kept[self], []).append(self)


Browser.new_context, BrowserContext.close = _calm_context, _empty_context  # type: ignore[method-assign]
_goto, _reload, _set_viewport_size = Page.goto, Page.reload, Page.set_viewport_size


def _wait_ready(page):
    # Right after the load event the app still restores the session, paints the sidebar and reopens the last document.
    page.wait_for_function("() => !document.getElementById('app') || window.__ready === true", timeout=60_000)


def _goto_ready(self, url, **kwargs):
    response = _goto(self, url, **kwargs)
    if kwargs.get("wait_until") != "commit":  # for a test in which the app never gets ready
        _wait_ready(self)
    return response


def _reload_ready(self, **kwargs):
    response = _reload(self, **kwargs)
    _wait_ready(self)
    return response


def _resize_ready(self, viewport_size):
    _set_viewport_size(self, viewport_size)
    # resize and media query listeners run with the next frame, after the call has returned
    self.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done())))")


# Patched for the whole suite, so no test can forget to wait.
Page.goto, Page.reload, Page.set_viewport_size = _goto_ready, _reload_ready, _resize_ready  # type: ignore[method-assign]

if STRESS:
    _new_page = BrowserContext.new_page

    def _slow_page(self):
        page = _new_page(self)
        self.new_cdp_session(page).send("Emulation.setCPUThrottlingRate", {"rate": 4})
        return page

    BrowserContext.new_page = _slow_page  # type: ignore[assignment, method-assign]


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    setattr(item, 'rep_' + report.when, report)
    if report.when == "call" and report.failed:
        report.sections.append(("server log tail", _server_tail(100)))

ROOT = Path(__file__).resolve().parents[1]

_SERVER_LOG_PATH: Path | None = None


def _server_tail(n: int = 100) -> str:
    try:
        if _SERVER_LOG_PATH is None or not _SERVER_LOG_PATH.exists():
            return "<no server log>"
        lines = _SERVER_LOG_PATH.read_text(errors="replace").splitlines()
        return "\n".join(lines[-n:])
    except OSError as e:
        return f"<server log unreadable: {e}>"


_servers: subprocess.Popen | None = None


def pytest_configure(config):
    """One server per worker, each with its own data. They start here, before the workers do, and boot while those collect the tests."""
    global _servers
    if hasattr(config, "workerinput") or config.option.collectonly:
        return
    from backend.config import _RATE_KEYS

    folder = Path(tempfile.mkdtemp(prefix="filigree-e2e-"))
    os.environ["E2E_SERVERS"] = str(folder)  # the workers inherit it
    data = [folder / f"gw{n}" for n in range(getattr(config.option, "numprocesses", None) or 1)]
    for path in data:
        packages = path / "package-cache" / "preview"  # the app serves these from its cache, no registry needed
        packages.mkdir(parents=True)
        for package in (ROOT / "tests" / "js" / "fixtures" / "packages").iterdir():
            with tarfile.open(packages / f"{package.name}.tar.gz", "w:gz") as archive:
                archive.add(package, ".")
    env = {**os.environ, "DATA_DIR": str(folder / "import"), "REGISTRATION": "open", "PYTHONUNBUFFERED": "1",
           # All smoke tests share one egress IP, hence one per-IP rate-limit bucket
           # (production clients have distinct IPs). Raise every rate bucket
           # so the suite can't 429 itself; app limits stay untouched.
           "RATE_REGISTER_PER_HOUR": "1000",
           **{f"RATE_{k}_PER_MIN": "1000" for k in _RATE_KEYS}}
    # Never stdout=PIPE here without a reader: once the pipe buffer is full, a server hangs on its next
    # access-log write. A file never blocks and keeps the log for a failed test.
    with open(folder / "import.log", "wb") as log:
        _servers = subprocess.Popen([sys.executable, str(ROOT / "e2e" / "server.py"), *["--stress"] * STRESS, *map(str, data)],
                                    cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)


def pytest_unconfigure(config):
    if _servers is None:
        return
    os.killpg(_servers.pid, signal.SIGKILL)  # nobody needs their data any more, so no orderly shutdown
    _servers.wait()
    shutil.rmtree(os.environ.pop("E2E_SERVERS"), ignore_errors=True)


@pytest.fixture(scope="session")
def base_url():
    global _SERVER_LOG_PATH
    data = Path(os.environ["E2E_SERVERS"]) / os.environ.get("PYTEST_XDIST_WORKER", "gw0")
    _SERVER_LOG_PATH = data / "server.log"
    assert data.exists(), "no server for this worker: it replaces one that crashed, look for that crash"
    deadline = time.monotonic() + 120  # imports are slow while every worker starts at once
    while not (data / "port").exists():
        assert time.monotonic() < deadline and not (data.parent / "failed").exists(), f"server did not start:\n{(data.parent / 'import.log').read_text()}\n{_server_tail()}"
        time.sleep(0.02)
    return f"http://127.0.0.1:{(data / 'port').read_text()}"


@pytest.fixture(scope="session")
def data_dir(base_url):
    """The server's DATA_DIR, for state that no page can create."""
    assert _SERVER_LOG_PATH
    return _SERVER_LOG_PATH.parent


def _wait_for_chromium():
    """CI installs the browser while the workers start. The file E2E_BROWSER_READY then gets the exit code."""
    if not (ready := os.environ.get("E2E_BROWSER_READY")):
        return
    deadline = time.monotonic() + 300
    while not (Path(ready).exists() and (code := Path(ready).read_text().strip())):
        assert time.monotonic() < deadline, "Chromium was not installed in time"
        time.sleep(0.02)
    assert code == "0", f"installing Chromium failed with exit code {code}"


_BROWSER_RECYCLE = 50
# Every test compiles the 29 MB Typst compiler again. The baseline tier is enough for test documents.
# V8 stops at the first flag it does not know and ignores the rest without a word: check a new one with --expose-gc behind it.
WASM_FLAGS = "--js-flags=--liftoff-only"


@pytest.fixture(scope="session")
def _playwright_browser():
    # Recycle Chromium every _BROWSER_RECYCLE tests instead of per-test cold starts:
    # avoids WASM/canvas memory creep across a full session while cutting ~90% of
    # browser launch overhead.
    _wait_for_chromium()
    state = {"browser": None, "uses": 0}
    with sync_playwright() as p:
        def get():
            if state["browser"] is None or state["uses"] >= _BROWSER_RECYCLE or not state["browser"].is_connected():
                if state["browser"] is not None:
                    state["browser"].close()
                _kept.clear()
                _idle.clear()
                try:
                    state["browser"] = p.chromium.launch(args=[WASM_FLAGS])
                except Exception as e:  # browser binary missing
                    pytest.fail(f"no Playwright browser available: {e}")
                state["uses"] = 0
            state["uses"] += 1
            return state["browser"]
        yield get
        if state["browser"] is not None:
            state["browser"].close()


@pytest.fixture()
def browser(_playwright_browser):
    return _playwright_browser()


@pytest.fixture()
def ctx(browser, base_url, request):
    c = browser.new_context(base_url=base_url)
    console: list[str] = []
    listeners = {"console": lambda m: console.append(f"{m.type}: {m.text}"), "weberror": lambda e: console.append(f"uncaught: {e.error}")}
    for event, listener in listeners.items():
        c.on(event, listener)
    if TRACE:
        c.tracing.start(screenshots=False, snapshots=True, sources=False)
    yield c
    if getattr(request.node, 'rep_call', None) and request.node.rep_call.failed:
        dest = ROOT / 'test-results' / re.sub(r'[^A-Za-z0-9_-]', '_', request.node.nodeid)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / 'console.txt').write_text("\n".join(console), encoding="utf-8")
        for i, page in enumerate(c.pages):
            try:
                page.screenshot(path=str(dest / f'page-{i}.png'))
                (dest / f'page-{i}.html').write_text(page.evaluate("document.body.outerHTML"), encoding="utf-8")
            except Exception:
                pass
        if TRACE:
            c.tracing.stop(path=str(dest / 'trace.zip'))
        _kept.pop(c, None)  # whatever broke here ends with this test
    elif TRACE:
        c.tracing.stop()
    for event, listener in listeners.items():
        c.remove_listener(event, listener)
    c.close()


@pytest.fixture()
def page(ctx):
    return ctx.new_page()
