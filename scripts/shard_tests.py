"""`pytest --shard=i/N`: splits the tests by how long they take and runs the slowest first. Both conftest.py files import it."""
import os
from pathlib import Path

import pytest

SLOW_TESTS = Path(__file__).with_name("slow_tests.txt")  # "seconds test id"; every other test counts as a usual one
USUAL = {"e2e": 2.5, "tests": 0.15}


def pytest_addoption(parser):
    parser.addoption("--shard", default="", help="Run shard i/N (1-based), e.g. --shard=1/3")


def _seconds() -> dict[str, float]:
    lines = [line.split(" ", 1) for line in SLOW_TESTS.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]
    return {test: float(seconds) for seconds, test in lines}


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    spec = config.getoption("--shard")
    if not spec:
        return
    idx, total = (int(n) for n in spec.split("/", 1))
    if not 1 <= idx <= total:
        raise pytest.UsageError(f"invalid --shard={spec!r}")
    slow = _seconds()
    cost = {item: slow.get(item.nodeid, USUAL[item.nodeid.split("/", 1)[0]]) for item in items}
    load = [0.0] * total
    mine = []
    # Every shard and every worker collects the same tests in the same order, so all of them come to the same split.
    for item in sorted(items, key=cost.__getitem__, reverse=True):
        lightest = load.index(min(load))
        load[lightest] += cost[item]
        if lightest == idx - 1:
            mine.append(item)
    # xdist hands every worker one block of the list to start with: each block gets its share of the slow tests, slowest first.
    workers = int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1"))
    items[:] = [item for worker in range(workers) for item in mine[worker::workers]]
