"""CI runs every backend test file in exactly one shard."""
from pathlib import Path

from scripts.shard_tests import _files


def test_every_file_is_in_exactly_one_shard():
    folder = Path(__file__).parent
    shards = [_files(folder, f"{i}/4") for i in range(1, 5)]
    assert all(shards)
    assert sorted(path for shard in shards for path in shard) == sorted(folder.glob("test_*.py"))
