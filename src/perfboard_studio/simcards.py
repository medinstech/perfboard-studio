"""An RC522, the reader of 13.56 MHz cards, and two cards to hold in front of it.

Every byte its SPI is sent gets one back at the same time, and a program asks it a dozen things
for each card it looks for, so it is spoken to a byte at a time by the chip's own SPI port and
the circuit is not solved for the bits: those wires do not move on the scope. On other pins than
that port's it is not followed, and the window says so.

What its registers do is NXP's MFRC522 datasheet, revision 3.9: the FIFO, the CRC, the timer that
says that nobody answered, and the commands Idle, CalcCRC, Transceive, MFAuthent and SoftReset.
The cards are MIFARE Classic 1K ones as NXP's MF1S50yyX datasheet has them, new from the factory:
they are asked, chosen by their number, opened with a key, read, written and sent to sleep. The
access bits in a sector's last block are kept and not obeyed, and the cipher is not worked out,
since nobody but the two ends of it sees that.

Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator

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
    supply_alarms,
)
from .simsolver import Resistor

#: The numbers of the two cards.
CARDS: tuple[str, ...] = ("73 A1 5C 0E", "B4 2D 96 F8")

_COMMAND, _IRQ, _DIVIRQ, _ERROR = 0x01, 0x04, 0x05, 0x06
_STATUS2, _FIFO, _LEVEL, _CONTROL, _FRAMING = 0x08, 0x09, 0x0A, 0x0C, 0x0D
_MODE, _TX, _CRC_HIGH, _CRC_LOW = 0x11, 0x14, 0x21, 0x22
_TIMER_MODE, _PRESCALER, _RELOAD_HIGH, _RELOAD_LOW, _VERSION = 0x2A, 0x2B, 0x2C, 0x2D, 0x37
_CALC_CRC, _TRANSCEIVE, _AUTHENTICATE, _SOFT_RESET = 3, 12, 14, 15

#: What its registers hold after a reset, where that is not nought.
_AT_FIRST = {
    0x01: 0x20, 0x02: 0x80, 0x04: 0x14, 0x07: 0x21, 0x0B: 0x08, 0x0C: 0x10, 0x11: 0x3F, 0x14: 0x80,
    0x16: 0x10, 0x17: 0x84, 0x18: 0x84, 0x19: 0x4D, 0x1C: 0x62, 0x1F: 0xEB, 0x21: 0xFF, 0x22: 0xFF,
    0x23: 0x88, 0x24: 0x26, 0x25: 0x87, 0x26: 0x48, 0x27: 0x88, 0x28: 0x20, 0x29: 0x20, 0x33: 0x80,
    0x36: 0x40, 0x37: 0x92, 0x3C: 0xFF, 0x3E: 0x03,
}
_CRC_PRESETS = (0x0000, 0x6363, 0xA671, 0xFFFF)
_ACK, _NAK = b"\x0a", b"\x04"


def crc_a(data: bytes, preset: int = 0x6363) -> bytes:
    """The check at the end of a card's messages, its low byte first."""
    crc = preset
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0x8408 if crc & 1 else 0)
    return crc.to_bytes(2, "little")


class Card:
    """A MIFARE Classic 1K. ``hears`` answers a message with the card's own, or with nothing."""

    def __init__(self, number: bytes) -> None:
        self.number = number
        check = number[0] ^ number[1] ^ number[2] ^ number[3]
        self._named = number + bytes([check])
        trailer = b"\xff" * 6 + b"\xff\x07\x80\x69" + b"\xff" * 6
        self.memory = bytearray((bytes(48) + trailer) * 16)
        self.memory[:8] = self._named + b"\x08\x04\x00"
        self.leaves()

    def leaves(self) -> None:
        """It is out of the field, and with no power it remembers what is written and no more."""
        self._state = "idle"
        self._slept = False
        self._open: int | None = None
        self._writing: int | None = None

    def closes(self) -> None:
        """The reader's cipher is off, so what it says next is nothing to an opened card."""
        if self._open is not None:
            self._lost()

    def _lost(self) -> bytes:
        """It was told what it did not expect, and waits to be asked again."""
        self._state = "asleep" if self._slept else "idle"
        self._open = self._writing = None
        return b""

    def unlock(self, which: int, block: int, key: bytes, number: bytes) -> bool:
        """A sector opened with its key A or B."""
        self._writing = None
        trailer = (block | 3) * 16
        at = trailer + (10 if which & 1 else 0)
        fits = self._state == "chosen" and block < 64 and number == self.number
        if not fits or self.memory[at:at + 6] != key:
            self._lost()
            return False
        self._open = block >> 2
        return True

    def hears(self, said: bytes, bits: int) -> bytes:
        if bits == 7:
            if len(said) != 1 or not (
                (said[0] == 0x26 and self._state == "idle")
                or (said[0] == 0x52 and self._state in ("idle", "asleep"))
            ):
                return self._lost()
            self._slept = self._state == "asleep"
            self._state = "asked"
            return b"\x04\x00"
        if self._state == "asked" and said == b"\x93\x20":
            return self._named
        if len(said) < 3 or crc_a(said[:-2]) != said[-2:]:
            return self._lost()
        told = said[:-2]
        if self._state == "asked" and told == b"\x93\x70" + self._named:
            self._state = "chosen"
            return b"\x08" + crc_a(b"\x08")
        if self._state != "chosen":
            return self._lost()
        if self._writing is not None:
            return self._written(told)
        if told == b"\x50\x00":
            self._state, self._slept, self._open = "asleep", True, None
            return b""
        if len(told) != 2 or self._open is None or told[0] not in (0x30, 0xA0):
            return self._lost()
        block = told[1]
        if block >> 2 != self._open or (told[0] == 0xA0 and block == 0):
            self._lost()
            return _NAK
        if told[0] == 0xA0:
            self._writing = block
            return _ACK
        held = bytearray(self.memory[block * 16:block * 16 + 16])
        if block & 3 == 3:
            held[:6] = bytes(6)  # the first key is never read back
        return bytes(held) + crc_a(bytes(held))

    def _written(self, told: bytes) -> bytes:
        block, self._writing = self._writing, None
        assert block is not None
        if len(told) != 16:
            self._lost()
            return _NAK
        self.memory[block * 16:block * 16 + 16] = told
        return _ACK


class Reader:
    """The chip on the module: sixty-four registers, and what a program does through them."""

    def __init__(self) -> None:
        self.cards = [Card(bytes.fromhex(number)) for number in CARDS]
        self.card: Card | None = None
        self.now = 0.0
        self.heard = 0
        self.reset()

    def reset(self) -> None:
        self._r = bytearray(64)
        for at, value in _AT_FIRST.items():
            self._r[at] = value
        self._queue = bytearray()
        self._late: float | None = None
        self.select()
        if self.card is not None:
            self.card.leaves()

    def hold(self, which: int) -> None:
        """Put one of the cards in front of it, or with 0 take the one there away."""
        if self.card is not None:
            self.card.leaves()
        self.card = self.cards[which - 1] if which else None

    # -- on its wires ------------------------------------------------------

    def select(self) -> None:
        """What follows is a new message: its first byte says which register, and which way."""
        self._first = True
        self._reads = False
        self._at = 0

    def release(self) -> None:
        """Nothing waits for the end of a message."""

    def byte(self, value: int) -> int:
        self.heard += 1
        if self._first:
            self._first = False
            self._reads, self._at = bool(value & 0x80), value >> 1 & 63
            return 0
        if self._reads:
            came = self._read(self._at)
            self._reads, self._at = bool(value & 0x80), value >> 1 & 63
            return came
        self._write(self._at, value)
        return 0

    # -- its registers -----------------------------------------------------

    def _read(self, at: int) -> int:
        if self._late is not None and self.now >= self._late:
            self._late = None
            self._r[_IRQ] |= 1
        if at == _FIFO:
            return self._queue.pop(0) if self._queue else 0
        if at == _LEVEL:
            return len(self._queue)
        return self._r[at]

    def _write(self, at: int, value: int) -> None:
        r = self._r
        if at in (_IRQ, _DIVIRQ):
            # The highest bit says whether the others marked are put on or out.
            r[at] = r[at] | value & 0x7F if value & 0x80 else r[at] & ~value & 0x7F
        elif at == _FIFO:
            if len(self._queue) < 64:
                self._queue.append(value)
            else:
                r[_ERROR] |= 0x10
        elif at == _LEVEL:
            if value & 0x80:
                self._queue.clear()
                r[_ERROR] &= ~0x10 & 255
        elif at == _COMMAND:
            self._start(value)
        elif at == _FRAMING:
            r[at] = value & 0x7F
            if value & 0x80 and r[_COMMAND] & 15 == _TRANSCEIVE:
                self._send(value & 7)
        elif at == _STATUS2:
            # The cipher is put on by the chip itself, and only out by the program.
            closed = r[at] & ~value & 8
            r[at] = value & 0xC0 | r[at] & value & 8
            if closed and self.card is not None:
                self.card.closes()
        elif at == _CONTROL:
            if value & 0x80:
                self._late = None
            elif value & 0x40:
                self._start_timer()
        elif at not in (_ERROR, 0x07, _CRC_HIGH, _CRC_LOW, _VERSION):
            r[at] = value

    def _start(self, value: int) -> None:
        r, command = self._r, value & 15
        r[_COMMAND] = value & 0x3F
        if command == _SOFT_RESET:
            self.reset()
        elif command == _CALC_CRC:
            crc = crc_a(bytes(self._queue), _CRC_PRESETS[r[_MODE] & 3])
            r[_CRC_LOW], r[_CRC_HIGH] = crc
            self._queue.clear()
            r[_DIVIRQ] |= 4
        elif command == _TRANSCEIVE:
            r[_ERROR] = 0
        elif command == _AUTHENTICATE:
            self._unlock()

    def _start_timer(self) -> None:
        r = self._r
        slow = (r[_TIMER_MODE] & 15) << 8 | r[_PRESCALER]
        count = r[_RELOAD_HIGH] << 8 | r[_RELOAD_LOW]
        self._late = self.now + (2 * slow + 1) * (count + 1) / 13.56e6

    def _in_field(self) -> Card | None:
        return self.card if self._r[_TX] & 3 else None

    def _send(self, bits: int) -> None:
        r = self._r
        said = bytes(self._queue)
        self._queue.clear()
        r[_IRQ] |= 0x40
        card = self._in_field()
        came = card.hears(said, bits) if card is not None else b""
        if came:
            self._late = None
            self._queue += came
            # An ACK or its opposite is half a byte.
            r[_CONTROL] = r[_CONTROL] & 0xF8 | (4 if came in (_ACK, _NAK) else 0)
            r[_IRQ] |= 0x20
        elif r[_TIMER_MODE] & 0x80:
            self._start_timer()

    def _unlock(self) -> None:
        r, said = self._r, bytes(self._queue)
        self._queue.clear()
        card = self._in_field()
        if card is not None and len(said) >= 12 and card.unlock(
            said[0], said[1], said[2:8], said[8:12]
        ):
            r[_STATUS2] |= 8
            r[_COMMAND] &= 0x30
            r[_IRQ] |= 0x10
        elif r[_TIMER_MODE] & 0x80:
            self._start_timer()


class _Up(Awake):
    """Whether it has power and is not held in reset."""

    def __init__(self, vdd: int, vss: int, reset: int, forget: Callable[[], None]) -> None:
        super().__init__(vdd, vss, 2.5, forget)
        self._pin = reset
        self._vss = vss
        self.free = False

    def accepted(self, v: Volts) -> None:
        super().accepted(v)
        free = v[self._pin] - v[self._vss] > 1.5
        if self.free and not free:
            self._forget()
        self.free = free


def card_reader(part: PartView) -> PartModel | Unmodelled | None:
    """The model of an RC522, or None for anything else."""
    if not re.match(r"(MF)?RC522|RFIDRC522", part.text):
        return None
    ends = [node_of(part, *names) for names in (
        ("3.3V", "VCC", "3V3"), ("GND",), ("RST",), ("SDA", "SS", "CS", "NSS"), ("SCK",), ("MOSI",),
        ("MISO",))]
    if None in ends:
        return Unmodelled("pins-unnamed")
    plus, minus, reset, select, clock, data, back = (node for node in ends if node is not None)
    reader = Reader()
    up = _Up(plus, minus, reset, reader.reset)
    feed = Resistor(plus, minus, 200.0)

    def awake() -> bool:
        return bool(up.state[0]) and up.free

    def read(v: Volts) -> Reading:
        volts = v[plus] - v[minus]
        state = "unpowered" if not up.state[0] else "" if up.free else "in-reset"
        return Reading(volts, volts / 200.0, state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, 3.6)

    return PartModel(
        "sensor",
        [up, feed, Resistor(reset, plus, 1e4),
         *(Resistor(node, minus, 1e7) for node in (select, clock, data, back))],
        read, [Control(part.ref, "card", 0.0, lambda value: reader.hold(round(value)),
                       choices=("", *CARDS))],
        notes=["card-reader"], alarms=alarms, wants_volts=3.3, power=(plus, minus),
        talk=Talk(clock, data, back, select, reader, awake), off_pin="RST",
    )


__all__ = ["CARDS", "Card", "Reader", "card_reader", "crc_a"]
