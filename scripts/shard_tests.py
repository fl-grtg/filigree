"""`pytest --shard=i/N`: splits the tests by how long they take and runs the slowest first. Both conftest.py files import it.

The browser tests are split one by one, the backend tests by file (only tests/conftest.py imports `pytest_ignore_collect`):
every worker compiles and imports each file it collects, and for all of them that takes seconds on a fresh runner.
"""
import functools
import os
import re
from pathlib import Path

import pytest

SLOW_TESTS = Path(__file__).with_name("slow_tests.txt")  # "seconds test id"; every other test counts as a usual one
USUAL = {"e2e": 2.5, "tests": 0.1}


def pytest_addoption(parser):
    parser.addoption("--shard", default="", help="Run shard i/N (1-based), e.g. --shard=1/3")


def _seconds() -> dict[str, float]:
    lines = [line.split(" ", 1) for line in SLOW_TESTS.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]
    return {test: float(seconds) for seconds, test in lines}


def _share(cost: dict, spec: str) -> list:
    """The part of shard i/N, slowest first. The same `cost` in the same order gives every shard and every worker the same split."""
    idx, total = (int(n) for n in spec.split("/", 1))
    if not 1 <= idx <= total:
        raise pytest.UsageError(f"invalid --shard={spec!r}")
    load = [0.0] * total
    mine = []
    for item in sorted(cost, key=cost.__getitem__, reverse=True):
        lightest = load.index(min(load))
        load[lightest] += cost[item]
        if lightest == idx - 1:
            mine.append(item)
    return mine


@functools.cache
def _files(folder: Path, spec: str) -> frozenset[Path]:
    """The test files of a shard. A file costs its slow tests plus the usual time for each of the others."""
    slow = _seconds()
    cost = {}
    for path in sorted(folder.glob("test_*.py")):
        known = [seconds for test, seconds in slow.items() if test.startswith(f"{folder.name}/{path.name}::")]
        tests = len(re.findall(r"^ *(?:async )?def test_", path.read_text(encoding="utf-8"), re.MULTILINE))
        cost[path] = sum(known) + USUAL[folder.name] * max(0, tests - len(known))
    return frozenset(_share(cost, spec))


def pytest_ignore_collect(collection_path, config):
    spec = config.getoption("--shard")
    if spec and collection_path.match("test_*.py"):
        return collection_path not in _files(collection_path.parent, spec) or None
    return None


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    spec = config.getoption("--shard")
    if not spec:
        return
    slow = _seconds()
    cost = {item: slow.get(item.nodeid, USUAL[item.nodeid.split("/", 1)[0]]) for item in items}
    # Backend tests of other shards were never collected, so all that are here belong to this one.
    mine = _share(cost, spec if items and items[0].nodeid.startswith("e2e/") else "1/1")
    # xdist hands every worker one block of the list to start with: each block gets its share of the slow tests, slowest first.
    workers = int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1"))
    items[:] = [item for worker in range(workers) for item in mine[worker::workers]]
