"""A micro SD card on its little board, and what a program has written to it.

The card is one of 4 GB, as it comes from the shop: one partition with an empty FAT32 on it. A
program speaks to it over SPI like to a radio (``simradio``), a byte at a time, and it does what
the SD Association's Physical Layer Simplified Specification has under "SPI mode": it is woken,
says what it is, and reads and writes blocks of 512 bytes. A block is on it two milliseconds after
its last byte, where a real one takes from under one to over a hundred.

Only the blocks somebody wrote are held. What the files on it are is read off those again, as a
computer would, for the window to show. A card is new each time the simulation starts.

Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import re
import struct
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass

from .simparts import (
    Alarm,
    Awake,
    Control,
    PartModel,
    PartView,
    Reading,
    Talk,
    Unmodelled,
    Volts,
    node_of,
    step,
    supply_alarms,
)
from .simsolver import Behaviour, Resistor

BLOCK = 512
#: How many blocks the card has, where its partition starts and how many of them make a cluster.
_BLOCKS, _START, _CLUSTER = 7744512, 8192, 64
_SIZE = _BLOCKS - _START
_TABLE = -(-_SIZE // (_CLUSTER * BLOCK // 4))
#: What is in front of the tables, so that the files begin at a round number.
_AHEAD = 8192 - 2 * _TABLE
_END = 0x0FFFFFF8
#: How long it takes to wake, and to keep a block.
_WAKES, _KEEPS = 20e-3, 2e-3
_IDLE, _BAD_COMMAND, _BAD_CHECK, _BAD_PLACE = 1, 4, 8, 0x40


def _formatted() -> dict[int, bytes]:
    """The blocks of an empty card that are not all noughts."""
    entry = struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", 0x0C, b"\xfe\xff\xff", _START, _SIZE)
    first = bytes(446) + entry + bytes(48) + b"\x55\xaa"
    boot = (b"\xebX\x90MSDOS5.0" + struct.pack(
        "<HBHBHHBHHHIIIHHIHH12xBBBI11s8s", BLOCK, _CLUSTER, _AHEAD, 2, 0, 0, 0xF8, 0, 63, 255,
        _START, _SIZE, _TABLE, 0, 0, 2, 1, 6, 0x80, 0, 0x29, 0x12345678, b"NO NAME    ",
        b"FAT32   ")).ljust(510, b"\0") + b"\x55\xaa"
    free = (_SIZE - _AHEAD - 2 * _TABLE) // _CLUSTER - 1
    info = (b"RRaA" + bytes(480) + b"rrAa" + struct.pack("<II", free, 3) + bytes(12)
            + b"\0\0\x55\xaa")
    table = struct.pack("<III", _END, 0x0FFFFFFF, _END).ljust(BLOCK, b"\0")
    return {0: first, _START: boot, _START + 1: info, _START + 6: boot, _START + 7: info,
            _START + _AHEAD: table, _START + _AHEAD + _TABLE: table}


class Files:
    """What a computer would find on the card."""

    def __init__(self, blocks: dict[int, bytes]) -> None:
        self._blocks = blocks

    def _chain(self, cluster: int) -> Iterator[int]:
        seen: set[int] = set()
        while 2 <= cluster < _END and cluster not in seen:
            seen.add(cluster)
            yield cluster
            block = self._blocks.get(_START + _AHEAD + cluster // 128, bytes(BLOCK))
            cluster = int.from_bytes(block[cluster % 128 * 4:][:4], "little") & 0x0FFFFFFF

    def _read(self, cluster: int, size: int | None) -> bytes:
        """What a chain of clusters holds: the first ``size`` bytes of it, or all of it."""
        out = bytearray()
        for one in self._chain(cluster):
            first = _START + _AHEAD + 2 * _TABLE + (one - 2) * _CLUSTER
            for block in range(first, first + _CLUSTER):
                if size is not None and len(out) >= size:
                    return bytes(out[:size])
                out += self._blocks.get(block, bytes(BLOCK))
        return bytes(out[:size])

    def _folder(self, cluster: int, before: str, deep: int) -> Iterator[tuple[str, bytes]]:
        data, long = self._read(cluster, None), ""
        for at in range(0, len(data), 32):
            entry = data[at:at + 32]
            kind = entry[11]
            if entry[0] == 0:
                return
            if entry[0] == 0xE5:
                long = ""
            elif kind & 0x3F == 0x0F:
                part = (entry[1:11] + entry[14:26] + entry[28:32]).decode("utf-16-le", "replace")
                long = part.split("\0")[0] + ("" if entry[0] & 0x40 else long)
            elif not kind & 0x08:
                name, end = (entry[a:b].decode("cp437").rstrip() for a, b in ((0, 8), (8, 11)))
                name, long = before + (long or (f"{name}.{end}" if end else name)), ""
                start = struct.unpack("<H4xH", entry[20:28])
                first = start[0] << 16 | start[1]
                if not kind & 0x10:
                    yield name, self._read(first, int.from_bytes(entry[28:], "little"))
                elif entry[0] != ord(".") and deep < 8:
                    yield from self._folder(first, name + "/", deep + 1)

    def all(self) -> dict[str, bytes]:
        """Every file by its name, those in folders with the folder's in front."""
        return dict(self._folder(2, "", 0))


@dataclass(slots=True)
class _Writing:
    """Blocks on their way to the card: where the next goes, whether more follow it, and what has
    come of it, which is None until it has begun."""

    at: int
    many: bool
    came: bytearray | None = None


class SdCard:
    """A card in its holder, spoken to by :class:`~perfboard_studio.simparts.Talk`."""

    def __init__(self) -> None:
        self.now = 0.0
        self.here = True
        self.blocks = _formatted()
        #: How often a block has been written, for whoever shows what is on it.
        self.writes = 0
        self.reset()

    def reset(self) -> None:
        """Its power has gone. What is written stays."""
        self._idle = True
        self._ready_at: float | None = None
        self._busy_until = 0.0
        self._special = False
        self._command = bytearray()
        self._out: deque[int] = deque()
        self._reading: int | None = None
        self._writing: _Writing | None = None
        self._erase = [0, 0]

    def insert(self, value: float) -> None:
        self.here = value > 0.5
        self.reset()

    def select(self) -> None:
        self._command.clear()

    def release(self) -> None:
        self._command.clear()
        self._out.clear()
        # Let go of, it forgets a block that was not finished; only of many can another follow.
        if self._writing is not None:
            self._writing = _Writing(self._writing.at, True) if self._writing.many else None

    def byte(self, value: int) -> int:
        if not self.here:
            return 0xFF
        if self._out:
            back = self._out.popleft()
        elif self.now < self._busy_until:
            back = 0
        else:
            back = 0xFF
            if self._reading is not None:
                self._send_block()
        starts = value & 0xC0 == 0x40  # as no sign that a block begins does
        writing = self._writing
        if writing is not None and not self._command and (writing.came is not None or not starts):
            self._take(value)
        elif self._command or starts:
            self._command.append(value)
            if len(self._command) == 6:
                command, argument, check = struct.unpack(">BIB", self._command)
                self._command.clear()
                self._do(command & 0x3F, argument, check)
        return back

    # -- blocks ------------------------------------------------------------

    def _send_block(self) -> None:
        assert self._reading is not None
        self._out.append(0xFE)
        self._out += self.blocks.get(self._reading, bytes(BLOCK))
        self._out += b"\0\0"
        self._reading += 1

    def _take(self, value: int) -> None:
        writing = self._writing
        assert writing is not None
        if writing.came is None:
            if value == (0xFC if writing.many else 0xFE):
                writing.came = bytearray()
            elif value == 0xFD and writing.many:
                self._writing = None
                self._out.append(0xFF)
                self._busy_until = self.now + _KEEPS
            return
        writing.came.append(value)
        if len(writing.came) < BLOCK + 2:
            return
        self.blocks[writing.at] = bytes(writing.came[:BLOCK])
        self.writes += 1
        self._out.append(0x05)
        self._busy_until = self.now + _KEEPS
        self._writing = _Writing(writing.at + 1, True) if writing.many else None

    # -- commands ----------------------------------------------------------

    def _say(self, *said: int) -> None:
        """Answer: a byte's time to think, whether it is awake, and what else there is."""
        self._out.clear()
        self._out += (0xFF, said[0] | self._idle, *said[1:])

    def _table(self, said: bytes) -> None:
        """Answer with one of its own short tables."""
        self._say(0, 0xFF, 0xFE, *said, 0, 0)

    def _do(self, command: int, argument: int, check: int) -> None:
        special, self._special = self._special, False
        self._writing = None
        if command == 0:
            if check != 0x95:
                self._say(_BAD_CHECK)
                return
            self.reset()
            self._say(0)
        elif command == 8:
            self._say(0, 0, 0, argument >> 8 & 0x0F, argument & 0xFF)
        elif command == 55:
            self._special = True
            self._say(0)
        elif special and command == 41:
            if self._ready_at is None:
                self._ready_at = self.now + _WAKES
            # Not told that big ones are understood, a big one never wakes.
            self._idle = self._idle and not (argument & 1 << 30 and self.now >= self._ready_at)
            self._say(0)
        elif command == 58:
            self._say(0, 0x40 if self._idle else 0xC0, 0xFF, 0x80, 0)
        elif command == 59 or (special and command == 23):
            self._say(0)
        elif command == 13:
            self._say(0, 0, *((0xFF, 0xFE, *bytes(66)) if special else ()))
        elif self._idle:
            self._say(_BAD_COMMAND)
        elif command == 9:
            size = _BLOCKS // 1024 - 1
            self._table(bytes([0x40, 0x0E, 0, 0x32, 0x5B, 0x59, 0, size >> 16, size >> 8 & 255,
                               size & 255, 0x7F, 0x80, 0x0A, 0x40, 0, 1]))
        elif command == 10:
            self._table(b"\x01PSSIM04\x10\0\0\0\x01\x01\xa1\x01")
        elif command == 12:
            self._reading = None
            self._say(0)
        elif command == 16:
            self._say(0 if argument == BLOCK else _BAD_PLACE)
        elif command in (17, 18, 24, 25, 32, 33) and argument >= _BLOCKS:
            self._say(_BAD_PLACE)
        elif command == 17:
            self._say(0, 0xFF, 0xFE, *self.blocks.get(argument, bytes(BLOCK)), 0, 0)
        elif command == 18:
            self._reading = argument
            self._say(0)
        elif command in (24, 25):
            self._writing = _Writing(argument, command == 25)
            self._say(0)
        elif command in (32, 33):
            self._erase[command - 32] = argument
            self._say(0)
        elif command == 38:
            for at in [at for at in self.blocks if self._erase[0] <= at <= self._erase[1]]:
                del self.blocks[at]
            self.writes += 1
            self._busy_until = self.now + _KEEPS
            self._say(0)
        else:
            self._say(_BAD_COMMAND)


class Memory:
    """The files on a card, read again only when something has been written."""

    def __init__(self, card: SdCard) -> None:
        self._card = card
        self._at = -1
        self._files: dict[str, bytes] = {}

    def files(self) -> dict[str, bytes]:
        if self._at != self._card.writes:
            self._at = self._card.writes
            self._files = Files(self._card.blocks).all()
        return self._files


def sd_module(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a micro SD card module, or None for anything else."""
    if not re.match(r"(MICRO)?SD(CARD)?(MODULE|READER|ADAPTER)?$|CATALEX", part.text):
        return None
    ends = [node_of(part, *names) for names in (
        ("VCC", "5V"), ("GND",), ("CS", "SS"), ("SCK", "CLK"), ("MOSI", "DI"), ("MISO", "DO"))]
    if None in ends:
        return Unmodelled("pins-unnamed")
    plus, minus, select, clock, data, back = (node for node in ends if node is not None)
    card = SdCard()
    memory = Memory(card)
    # Its regulator keeps about a volt of what it is given, and a card wants 2.7.
    up = Awake(plus, minus, 3.7, card.reset)
    draws = Resistor(plus, minus, 5.0 / 20e-3)

    def held(at: Volts) -> tuple[float, float, float]:
        # The buffer on it is always on, and passes on what a card that is not asked leaves high.
        amps = step(at[0] - at[1] - 3.7, 0.05) * (3.3 - (at[2] - at[1])) / 50.0
        return max(amps, 0.0), min(amps, 0.0), -amps


    def read(v: Volts) -> Reading:
        volts = v[plus] - v[minus]
        return Reading(volts, draws.currents(v)[0], "" if up.state[0] else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        volts = v[plus] - v[minus]
        yield from supply_alarms(volts, True, 5.5)
        if volts > 2.0 and not up.state[0]:
            yield "sd-needs-5v", {"volts": volts}

    return PartModel(
        "sensor",
        [up, draws, Resistor(select, plus, 1e5), Behaviour((plus, minus, back), held),
         *(Resistor(node, minus, 1e7) for node in (clock, data, back))],
        read, [Control(part.ref, "memory", 1.0, card.insert)],
        notes=["sd-card"], alarms=alarms, wants_volts=5.0, power=(plus, minus),
        talk=Talk(clock, data, back, select, card, lambda: bool(up.state[0]), holds=True),
        files=memory.files,
    )


__all__ = ["BLOCK", "Files", "Memory", "SdCard", "sd_module"]
