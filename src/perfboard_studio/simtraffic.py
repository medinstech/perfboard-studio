"""What a program said on its I2C and SPI wires, to whom, and what became of it.

A display that stays blank is mostly one that was never spoken to: the program calls 0x27 and the
display is at 0x3F. The bytes go by whole in a run (``simbus``), so nothing of this is on the
scope; here it is written down instead. A :class:`Transfer` is one message as it went by,
:class:`Called` what became of every address a program has called, and :func:`in_words` puts into
words what the parts it knows were told.

Only what goes by whole is seen. An SPI byte that is made bit by bit in the circuit, because a
shift register or somebody else of the circuit is on those wires, is not, and neither is SPI a
program does by hand (``Simulation.unseen_spi`` says where the first of these happens).

Hangs off ``simbus`` and the parts on it, and ``simulation`` hangs off this.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .simbus import Backpack, Oled, TwoWire
from .simi2c import Bosch, Ds1307, Ds3231, Eeprom, Mpu6050, Registers
from .simlcd import LcdMemory, character, clock

#: How many messages are kept, and how many bytes of each.
MOST_KEPT = 2000
MOST_BYTES = 32

#: How long a pause ends a message on SPI wires with no select to end it.
_PAUSE = 1e-3


@dataclass(frozen=True, slots=True)
class Transfer:
    """One message: on I2C from an address to the next, on SPI while one part is selected."""

    #: When it began, in the run's seconds, and the reference of the chip whose program it is.
    at: float
    chip: str
    bus: Literal["i2c", "spi"]
    #: None on SPI, where nobody has one.
    address: int | None
    reading: bool
    #: The first of its bytes, and how many there were.
    data: bytes
    count: int
    #: Whether anybody was there. On SPI nobody says so, and it is whether somebody was selected.
    acked: bool
    #: The reference of who that was, or "".
    who: str
    #: What came back meanwhile, on SPI, from a part that speaks.
    back: bytes = b""
    #: How often it went by, the same each time and with nothing between: a program that asks a part
    #: whether it is ready does so thousands of times.
    times: int = 1


type Why = Literal[
    "", "nobody-there", "not-here", "other-address", "other-pins", "wires-swapped", "wire-missing", "no-power",
    "low-supply", "converter-off", "held-off", "grounds-apart", "channel-closed", "busy", "not-simulated",
]

#: What :attr:`Called.text` says, by :attr:`Called.why`.
CALLED_TEMPLATES: Mapping[Why, str] = {
    "": "{who} answers",
    "nobody-there": "nobody answers: nothing is on these two wires",
    "not-here": "nobody answers: nothing on these wires has this address",
    "other-address": "nobody answers, and the program never calls {others}",
    "other-pins": "nobody answers: on other pins than the program uses there is {others}",
    "wires-swapped": "nobody answers: {others} is there, with its SDA and SCL the wrong way round",
    "wire-missing": "nobody answers: {others} is there, but its {lead} goes to no pin of the chip",
    "no-power": "nobody answers: {others} is there and has no power",
    "low-supply": "nobody answers: {others} is there, but its supply is too low for it",
    "converter-off": "nobody answers: {others} is behind {lead}, which has no power",
    "held-off": "nobody answers: {others} has power, but its {lead} pin keeps it off",
    "grounds-apart": "nobody answers: {others} is there, but its ground is not joined to the chip's",
    "channel-closed": "nobody answers: {others} is behind a channel of a multiplexer that the program has not opened",
    "busy": "nobody answers: {others} is there, and was busy each time",
    "not-simulated": "nobody answers: {others} is there, but is not simulated",
}


@dataclass(frozen=True, slots=True)
class Called:
    """One address a program has called."""

    chip: str
    address: int
    times: int
    #: Whether anybody ever answered, and who.
    acked: bool
    who: str
    #: Why nobody did.
    why: Why
    #: Whom that is about, each with its address: the parts nobody has called, or the one that is
    #: at this address and cannot hear.
    nearby: tuple[tuple[str, int], ...] = ()
    #: That one's pin the reason is about, or the level converter in front of it.
    pin: str = ""

    @property
    def text(self) -> str:
        others = ", ".join(f"{ref} (0x{address:02X})" for ref, address in self.nearby)
        return CALLED_TEMPLATES[self.why].format(who=self.who, others=others, lead=self.pin)


type SpiWhy = Literal[
    "", "never-selected", "wrong-pins", "wire-missing", "no-power", "low-supply", "held-off", "grounds-apart", "talked-over",
]

#: What :attr:`Selected.text` says, by :attr:`Selected.why`.
SELECTED_TEMPLATES: Mapping[SpiWhy, str] = {
    "": "hears what the program sends",
    "never-selected": "is never selected: the program does not pull its {lead} low, which is on {at}",
    "wrong-pins": "hears nothing: the chip's SPI is on other pins ({at})",
    "wire-missing": "hears nothing: its {lead} goes to no pin of the chip",
    "no-power": "hears nothing: it has no power",
    "low-supply": "hears nothing: its supply is too low for it",
    "held-off": "hears nothing: its {lead} pin keeps it off",
    "grounds-apart": "hears nothing: its ground is not joined to the chip's",
    "talked-over": "is not heard: {at} holds the MISO wire",
}


@dataclass(frozen=True, slots=True)
class Selected:
    """A part on SPI, for a chip whose program has sent something there: SPI has no addresses, and
    nobody says that they are there."""

    chip: str
    who: str
    #: How often its select pin was pulled low. Nought for one that has none, or none that moves.
    times: int
    #: How many bytes it has heard.
    count: int
    #: Why it is no use to the program, and "" where nothing is known against it.
    why: SpiWhy
    #: The pin of the part that is about, by name.
    pin: str = ""
    #: The chip's pin that one is on; for "wrong-pins" each wire with where it is and where it should
    #: be, "MOSI: D12 → D11"; and for "talked-over" who does it.
    at: str = ""

    @property
    def text(self) -> str:
        return SELECTED_TEMPLATES[self.why].format(lead=self.pin, at=self.at)


@dataclass(frozen=True, slots=True)
class Said:
    """What some transfers one after the other came to: the places of the first and of the last."""

    first: int
    last: int
    who: str
    text: str


# ---------------------------------------------------------------------------
# Writing it down
# ---------------------------------------------------------------------------


class _Message:
    """A transfer that may still go on."""

    __slots__ = ("acked", "address", "at", "back", "before", "bus", "chip", "count", "data", "last", "reading",
                 "times", "who")

    def __init__(self, at: float, chip: str, bus: Literal["i2c", "spi"], address: int | None,
                 reading: bool, who: str, before: object) -> None:
        self.at = self.last = at
        self.chip, self.bus, self.address, self.reading = chip, bus, address, reading
        self.who, self.acked, self.before = who, bool(who), before
        self.data, self.back, self.count, self.times = bytearray(), bytearray(), 0, 1

    def transfer(self) -> Transfer:
        return Transfer(self.at, self.chip, self.bus, self.address, self.reading, bytes(self.data),
                        self.count, self.acked, self.who, bytes(self.back), self.times)

    def is_like(self, other: _Message) -> bool:
        return (self.chip, self.address, self.reading, self.who, self.count, self.data, self.back) == (
            other.chip, other.address, other.reading, other.who, other.count, other.data, other.back
        ) and self.bus == other.bus and self.count <= MOST_BYTES


class Log:
    """The last messages of a run, of all its chips."""

    def __init__(self) -> None:
        self._kept: deque[_Message] = deque()
        #: How many have been let go of.
        self.dropped = 0

    def add(self, message: _Message) -> None:
        """A new message has begun, so the one before it is whole."""
        kept = self._kept
        if len(kept) > 1 and kept[-1].is_like(kept[-2]):
            kept.pop()
            kept[-1].times += 1
        kept.append(message)
        if len(self._kept) > MOST_KEPT:
            self._kept.popleft()
            self.dropped += 1

    def transfers(self) -> tuple[Transfer, ...]:
        return tuple(message.transfer() for message in self._kept)

    def before(self) -> tuple[object, ...]:
        """For each transfer, what its part was in the middle of (``simbus.Backpack.before``)."""
        return tuple(message.before for message in self._kept)


class ChipTap:
    """What one chip tells of each byte (``simbus.Tap``), and who is who."""

    def __init__(self, log: Log, chip: str, now: Callable[[], float], names: Mapping[int, str]) -> None:
        """``names`` is the references by ``id`` of what answers."""
        self._log = log
        self._chip = chip
        self._now = now
        self._names = names
        self._open: _Message | None = None
        self._spi: _Message | None = None

    def called(self, address: int, reading: bool, found: TwoWire | None) -> None:
        who = "" if found is None else self._names.get(id(found), "")
        self._open = _Message(self._now(), self._chip, "i2c", address, reading, who, getattr(found, "before", None))
        self._open.acked = found is not None
        self._log.add(self._open)

    def passed(self, value: int) -> None:
        one = self._open
        if one is not None:
            one.count += 1
            if one.count <= MOST_BYTES:
                one.data.append(value)

    def exchanged(self, who: str, told: int, came: int | None = None, selected: bool = False) -> None:
        """A byte on SPI, to ``who`` or to nobody. ``selected`` is whether a wire ends the message."""
        now, one = self._now(), self._spi
        if one is None or one.who != who or (not selected and now - one.last > _PAUSE):
            one = self._spi = _Message(now, self._chip, "spi", None, False, who, None)
            self._log.add(one)
        one.last = now
        one.count += 1
        if one.count <= MOST_BYTES:
            one.data.append(told)
            if came is not None:
                one.back.append(came)

    def over(self) -> None:
        """A select has moved: what comes next on SPI is a new message."""
        self._spi = None


# ---------------------------------------------------------------------------
# In words
# ---------------------------------------------------------------------------

#: How many bytes a graphic display's whole picture is: what one lot of them is counted up to.
_PICTURE = 1024

_SAID: tuple[str, ...] = (
    'writes "{text}"',
    "clears the screen",
    "goes to row {row}, column {column}",
    "switches the display on",
    "switches the display off",
    "switches the light on",
    "switches the light off",
    "sets the display up",
    "says where to draw",
    "sends {count} bytes of picture",
    "sends {count} bytes of picture, all of it dark",
    "reads {count} bytes from {register}: {purpose}",
    "reads {count} bytes from {register}",
    "reads {count} bytes, going on where it was",
    "writes {value} to {register}: {purpose}",
    "writes {value} to {register}",
    "writes {count} bytes to {register}: {purpose}",
    "writes {count} bytes to {register}",
    "asks for {register}: {purpose}",
    "asks for {register}",
)
def _of_one(template: str) -> str:
    return template.replace("{count} bytes", "one byte")


#: Everything :func:`in_words` can say. ``purpose`` is one of :data:`PURPOSES`.
SAID_TEMPLATES: tuple[str, ...] = (
    *_SAID, *(_of_one(template) for template in _SAID if "{count} bytes" in template and "writes" not in template))

#: What a register is for.
PURPOSES: tuple[str, ...] = (
    "which chip it is", "its calibration", "how it measures", "whether it is measuring", "start over",
    "what it measures", "asleep or awake", "the time", "its settings", "memory of the program's own",
    "how warm it is",
)

_NAMES: tuple[tuple[type, tuple[tuple[int, int, str], ...]], ...] = (
    (Bosch, ((0x88, 0xA1, "its calibration"), (0xE1, 0xE7, "its calibration"), (0xD0, 0xD0, "which chip it is"),
             (0xE0, 0xE0, "start over"), (0xF2, 0xF2, "how it measures"), (0xF3, 0xF3, "whether it is measuring"),
             (0xF4, 0xF5, "how it measures"), (0xF7, 0xFE, "what it measures"))),
    (Mpu6050, ((0x75, 0x75, "which chip it is"), (0x6B, 0x6B, "asleep or awake"), (0x1A, 0x1C, "how it measures"),
               (0x3B, 0x48, "what it measures"))),
    (Ds3231, ((0x00, 0x06, "the time"), (0x0E, 0x0F, "its settings"), (0x11, 0x12, "how warm it is"))),
    (Ds1307, ((0x00, 0x06, "the time"), (0x07, 0x07, "its settings"),
              (0x08, 0x3F, "memory of the program's own"))),
)

#: Something a transfer did: the template, and its fields. Two of a kind one after the other are one.
type _Deed = tuple[str, dict[str, object]]


def in_words(
    transfers: Sequence[Transfer], before: Sequence[object], devices: Mapping[str, object],
    sizes: Mapping[str, tuple[int, int]],
) -> tuple[Said, ...]:
    """What the parts it knows were told, in the order it began. ``before`` is :meth:`Log.before`'s,
    ``devices`` who each reference is on the wires, and ``sizes`` the columns and rows of each
    character display."""
    by_part: dict[str, list[int]] = {}
    for k, one in enumerate(transfers):
        if one.bus == "i2c" and one.who:
            by_part.setdefault(one.who, []).append(k)
    found: list[Said] = []
    for who, places in by_part.items():
        device = devices.get(who)
        mine = [(k, transfers[k], before[k]) for k in places]
        deeds: Iterator[tuple[int, int, _Deed]]
        if isinstance(device, Backpack):
            deeds = _letters(mine, *sizes.get(who, (16, 2)))
        elif isinstance(device, Oled):
            deeds = _dots(mine, device.followed_by)
        elif isinstance(device, (Registers, Eeprom)):
            deeds = _registers(mine, device)
        else:
            continue
        found += [Said(first, last, who, (_of_one(template) if fields.get("count") == 1 else template).format(**fields))
                  for first, last, (template, fields) in _run_together(deeds)]
    return tuple(sorted(found, key=lambda one: (one.first, one.last)))


def _run_together(deeds: Iterator[tuple[int, int, _Deed]]) -> Iterator[tuple[int, int, _Deed]]:
    """Letters one after the other are one text, setting up is done once, and a picture is one up to
    a screenful, with where each piece of it goes."""
    held: tuple[int, int, _Deed] | None = None
    for first, last, (template, fields) in deeds:
        if held is not None:
            start, _, (was, had) = held
            if was == template and was == 'writes "{text}"':
                held = (start, last, (was, {"text": f"{had['text']}{fields['text']}"}))
                continue
            if was == template and was in ("sets the display up", "says where to draw"):
                held = (start, last, (was, had))
                continue
            drawn = int(str(had["count"])) if "of picture" in was else 0
            if drawn < _PICTURE and template == "says where to draw" and drawn:
                held = (start, last, (was, had))
                continue
            if "of picture" in template and (0 < drawn < _PICTURE or was == "says where to draw"):
                # Dark all through only where each of them was.
                both = template if not drawn or was == template else "sends {count} bytes of picture"
                held = (start, last, (both, {"count": drawn + int(str(fields["count"]))}))
                continue
            yield held
        held = (first, last, (template, fields))
    if held is not None:
        yield held


def _letters(
    mine: Sequence[tuple[int, Transfer, object]], columns: int, rows: int,
) -> Iterator[tuple[int, int, _Deed]]:
    """A character display behind its expander: what comes of each byte is a change of its pins."""
    lit: bool | None = None
    began = -1
    for k, one, before in mine:
        if one.reading:
            continue
        memory = before if isinstance(before, LcdMemory) else LcdMemory()
        for value in one.data:
            if lit is not bool(value & 8):
                if lit is not None or not value & 8:
                    yield k, k, ("switches the light on" if value & 8 else "switches the light off", {})
                lit = bool(value & 8)
            was = memory
            memory = clock(memory, [bool(value >> bit & 1) for bit in (0, 1, 2)] + [False] * 4
                           + [bool(value >> bit & 1) for bit in (4, 5, 6, 7)])
            if not was.enable or memory.enable or value & 2:
                continue
            if memory.halfway:
                began = k
                continue
            whole = value & 0xF0 if was.eight_bits else was.half | value >> 4
            first = k if was.eight_bits or began < 0 else began
            yield first, k, _on_letters(was, memory, whole, bool(value & 1), columns, rows)


def _on_letters(
    was: LcdMemory, memory: LcdMemory, value: int, letter: bool, columns: int, rows: int,
) -> _Deed:
    if letter and not was.drawing:
        return 'writes "{text}"', {"text": character(value)}
    if not letter and value & 0x80:
        line, column = (1, memory.address - 64) if memory.address >= 64 else (0, memory.address)
        if rows > 2 and column >= columns:
            line, column = line + 2, column - columns
        return "goes to row {row}, column {column}", {"row": line + 1, "column": column + 1}
    if value == 1 and not letter:
        return "clears the screen", {}
    if memory.on is not was.on:
        return "switches the display on" if memory.on else "switches the display off", {}
    return "sets the display up", {}


def _dots(
    mine: Sequence[tuple[int, Transfer, object]], followed_by: Mapping[int, int],
) -> Iterator[tuple[int, int, _Deed]]:
    """An SSD1306 or an SH1106: each message begins with whether commands or dots follow."""
    for k, one, before in mine:
        if one.reading:
            continue
        waiting = list(before) if isinstance(before, tuple) else []
        data, at = one.data, 0
        while at < len(data):
            control, at = data[at], at + 1
            # With its highest bit it is for one byte only, and another of these comes.
            end = min(at + 1, len(data)) if control & 0x80 else len(data)
            told, at = data[at:end], end
            if control & 0x40:
                more = one.count - len(data) if end == len(data) else 0
                dark = not more and not any(told)
                if told:
                    yield k, k, ("sends {count} bytes of picture, all of it dark" if dark
                                 else "sends {count} bytes of picture", {"count": (len(told) + more) * one.times})
                continue
            for value in told:
                waiting.append(value)
                if len(waiting) <= followed_by.get(waiting[0], 0):
                    continue
                command, waiting = waiting[0], []
                if command in (0xAE, 0xAF):
                    yield k, k, ("switches the display on" if command == 0xAF else "switches the display off", {})
                elif command < 0x20 or command in (0x21, 0x22) or 0xB0 <= command < 0xB8:
                    yield k, k, ("says where to draw", {})
                else:
                    yield k, k, ("sets the display up", {})


def _registers(
    mine: Sequence[tuple[int, Transfer, object]], device: object,
) -> Iterator[tuple[int, int, _Deed]]:
    """A chip whose first byte, or a memory's first two, says where."""
    wide = 2 if isinstance(device, Eeprom) else 1
    names = next((names for kind, names in _NAMES if isinstance(device, kind)), ())
    asked: tuple[int, int] | None = None

    def about(at: int) -> tuple[str, dict[str, object]]:
        what = next((what for low, high, what in names if low <= at <= high), "")
        return (": {purpose}" if what else ""), {"register": f"0x{at:0{2 * wide}X}", "purpose": what}

    for k, one, _ in mine:
        if asked is not None and not one.reading:
            more, fields = about(asked[1])
            yield asked[0], asked[0], ("asks for {register}" + more, fields)
            asked = None
        if one.reading:
            if asked is None:
                yield k, k, ("reads {count} bytes, going on where it was", {"count": one.count})
                continue
            more, fields = about(asked[1])
            yield asked[0], k, ("reads {count} bytes from {register}" + more, {**fields, "count": one.count})
            asked = None
        elif one.count >= wide:
            at, told = int.from_bytes(one.data[:wide]), one.count - wide
            if not told:
                asked = (k, at)
                continue
            more, fields = about(at)
            if told == 1:
                yield k, k, ("writes {value} to {register}" + more, {**fields, "value": f"0x{one.data[wide]:02X}"})
            else:
                yield k, k, ("writes {count} bytes to {register}" + more, {**fields, "count": told})
    if asked is not None:
        more, fields = about(asked[1])
        yield asked[0], asked[0], ("asks for {register}" + more, fields)


__all__ = [
    "CALLED_TEMPLATES", "MOST_BYTES", "MOST_KEPT", "PURPOSES", "SAID_TEMPLATES", "SELECTED_TEMPLATES", "Called",
    "ChipTap", "Log", "Said", "Selected", "SpiWhy", "Transfer", "Why", "in_words",
]
