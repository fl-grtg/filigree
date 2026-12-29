"""Ranges of a live text that stay with it through every edit, in the format the editor uses for comments:
two Yjs relative positions, base64, joined by a dot. All indexes here are characters of the Python string.

pycrdt can write and read such positions, but up to 0.14 it counts the bytes of the text inside a block where Yjs counts
UTF-16 units: behind the first ä of a block every place is wrong, or it panics. Both agree on the start of a block, so
only that is asked of pycrdt; which blocks there are is read from the update, whose format Yjs keeps stable.
"""
from __future__ import annotations

import base64
from bisect import bisect_right
from functools import cached_property
from typing import NamedTuple

from pycrdt import Assoc, StickyIndex, Text

_ITEM, _NAME = 0, b"\x01\x05typst"  # a character, or the text itself when there is none to hold on to
_AFTER, _BEFORE = b"\x00", b"\x41"
_GC, _DELETED, _STRING, _FORMAT, _SKIP = 0, 1, 4, 6, 10


class _Block(NamedTuple):
    clock: int
    size: int  # in UTF-16 units, as clocks count
    text: str | None  # None for what is deleted or no text


def _number(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        value |= (data[at] & 127) << shift
        shift += 7
        at += 1
        if data[at - 1] < 128:
            return value, at


def _varint(n: int) -> bytes:
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    return bytes([*out, n])


def _units(text: str) -> int:
    return len(text) if text.isascii() else len(text.encode("utf-16-le")) // 2


def _characters(text: str, units: int) -> int:
    return units if text.isascii() else len(text.encode("utf-16-le")[:units * 2].decode("utf-16-le", "ignore"))


def _blocks(update: bytes) -> dict[int, list[_Block]]:
    """The blocks of every client, in the order of their clocks."""
    found: dict[int, list[_Block]] = {}
    clients, at = _number(update, 0)
    for _ in range(clients):
        count, at = _number(update, at)
        client, at = _number(update, at)
        clock, at = _number(update, at)
        blocks = found.setdefault(client, [])
        for _ in range(count):
            info, at = update[at], at + 1
            kind, text = info & 31, None
            if kind not in (_GC, _SKIP):
                for flag in (0x80, 0x40):  # the neighbours it was written between
                    if info & flag:
                        at = _number(update, _number(update, at)[1])[1]
                if not info & 0xC0:  # without neighbours, what it belongs to: a name or an item
                    named, at = _number(update, at)
                    size, at = _number(update, at)
                    at = at + size if named else _number(update, at)[1]
                    if info & 0x20:
                        size, at = _number(update, at)
                        at += size
            if kind in (_GC, _SKIP, _DELETED):
                size, at = _number(update, at)
            elif kind == _STRING:
                size, at = _number(update, at)
                text = update[at:at + size].decode()
                at += size
                size = _units(text)
            elif kind == _FORMAT:
                for _ in range(2):
                    size, at = _number(update, at)
                    at += size
                size = 1
            else:
                raise ValueError(f"unknown content {kind}")
            blocks.append(_Block(clock, size, text))
            clock += size
    return found


class Places:
    """Writes and reads ranges in one state of a text; after a change to the text a new one is needed."""

    def __init__(self, shared: Text) -> None:
        self.shared = shared
        self.text = str(shared)

    @cached_property
    def _blocks(self) -> dict[int, list[_Block]]:
        return _blocks(self.shared.doc.get_update())

    def _start(self, client: int, block: _Block) -> tuple[int, bool]:
        """Byte at which a block starts, and whether its text is there; otherwise the place where it was."""
        after, before = (StickyIndex.decode(bytes([_ITEM]) + _varint(client) + _varint(block.clock) + assoc, self.shared).get_index()
                         for assoc in (_AFTER, _BEFORE))
        return after, before != after

    def _id(self, at: int) -> tuple[int, int]:
        """(client, clock) of the character at `at`."""
        byte = len(self.text[:at].encode())
        data = self.shared.sticky_index(byte, Assoc.AFTER).encode()
        client, i = _number(data, 1)
        clock, _ = _number(data, i)
        if self.text.isascii():
            return client, clock
        blocks = self._blocks[client]
        # clock is the start of the right block plus bytes, so that block starts at or before it.
        for n in range(bisect_right(blocks, clock, key=lambda b: b.clock) - 1, -1, -1):
            block, inside = blocks[n], clock - blocks[n].clock
            if block.text is not None and inside < len(block.text.encode()) and self._start(client, block) == (byte - inside, True):
                return client, block.clock + _units(block.text.encode()[:inside].decode())
        raise ValueError("no block for this place")

    def write(self, start: int, end: int, wide: bool = False) -> str:
        """wide: what is typed right behind the range belongs to it too."""
        def after(at: int) -> bytes:
            if at >= len(self.text):
                return _NAME + _AFTER
            client, clock = self._id(at)
            return bytes([_ITEM]) + _varint(client) + _varint(clock) + _AFTER

        def before(at: int) -> bytes:
            if at <= 0:
                return _NAME + _BEFORE
            client, clock = self._id(at - 1)
            return bytes([_ITEM]) + _varint(client) + _varint(clock + _units(self.text[at - 1]) - 1) + _BEFORE
        return ".".join(base64.b64encode(x).decode() for x in (after(start), after(end) if wide else before(end)))

    def _index(self, data: bytes) -> int:
        if data[0] != _ITEM:
            if data[:-1] != _NAME:
                raise ValueError("a place in another text")
            return 0 if data[-1:] == _BEFORE else len(self.text)
        client, i = _number(data, 1)
        clock, i = _number(data, i)
        blocks = self._blocks[client]
        block = blocks[bisect_right(blocks, clock, key=lambda b: b.clock) - 1]
        inside = clock - block.clock
        if not 0 <= inside < block.size:
            raise ValueError("a place of a later state")
        byte, there = self._start(client, block)
        first = len(self.text.encode()[:byte].decode())
        if not there or block.text is None:
            return first
        return first + _characters(block.text, inside + (data[i:i + 1] == _BEFORE))

    def read(self, encoded: str | None) -> tuple[int, int] | None:
        """Where the range is now. None when it cannot be read or is of another state of the text."""
        if not encoded:
            return None
        try:
            start, end = (self._index(base64.b64decode(part)) for part in encoded.split("."))
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException:  # pycrdt panics on a place it does not know, and a panic is no Exception
            return None
        return (start, end) if start <= end else None
