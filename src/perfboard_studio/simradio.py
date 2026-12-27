"""An nRF24L01+ radio, and the air between two of them.

A program speaks to it over SPI like to a card reader (``simcards``): each byte is answered by the
model itself and the circuit is not solved for the bits. What its registers and commands do is
Nordic's nRF24L01+ product specification, revision 1.0, and so are the times: 130 microseconds to
start sending, a message as long in the air as its bits take, an answer after it, and another try
where there is none.

The radios of one design hear one another, near and with nothing lost, when they are on the same
channel at the same speed with the same address and the same size of message. A radio by itself is
taken to have a partner that answers whatever it sends and says nothing of its own, which can be
switched off. The IRQ pin is not moved.

Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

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

_CONFIG, _ANSWERS, _PIPES, _WIDTH, _RETRIES, _CHANNEL, _SETUP = 0, 1, 2, 3, 4, 5, 6
_STATUS, _OBSERVED, _POWER, _FIRST, _TO, _SIZES, _QUEUES = 7, 8, 9, 0x0A, 0x10, 0x11, 0x17
_DYNAMIC, _FEATURE = 0x1C, 0x1D
_HEARD, _SENT, _GIVEN_UP = 0x40, 0x20, 0x10

#: From standing by to sending or listening, and from power-down to standing by.
_SETTLES, _WAKES = 130e-6, 1.5e-3
#: How short a pulse on CE is not seen.
_PULSE = 10e-6


def _at_first() -> dict[int, bytearray]:
    ones = {0: 0x08, 1: 0x3F, 2: 0x03, 3: 0x03, 4: 0x03, 5: 0x02, 6: 0x0E, 0x0C: 0xC3, 0x0D: 0xC4,
            0x0E: 0xC5, 0x0F: 0xC6}
    held = {at: bytearray([ones.get(at, 0)]) for at in (*range(0x18), _DYNAMIC, _FEATURE)}
    held[_FIRST], held[_FIRST + 1] = bytearray(b"\xe7" * 5), bytearray(b"\xc2" * 5)
    held[_TO] = bytearray(b"\xe7" * 5)
    return held


@dataclass(slots=True)
class _Waiting:
    """A message in one of the queues."""

    data: bytearray
    #: Which pipe it came in by or answers on, and when it was there to be read.
    pipe: int = 0
    since: float = 0.0
    told: bool = False
    #: Nobody is to answer it.
    alone: bool = False


@dataclass(slots=True)
class _Sending:
    began: float
    #: When the next thing happens: the message is over, or its answer is.
    due: float
    tries: int = 0
    answered: bool = False
    back: bytearray | None = None


@dataclass(slots=True)
class Air:
    """What the radios of a design have in common."""

    radios: list[Radio] = field(default_factory=list)

    def goes_on(self, now: float) -> None:
        for radio in self.radios:
            radio.goes_on(now)


class Radio:
    """One chip, spoken to by :class:`~perfboard_studio.simparts.Talk`."""

    def __init__(self) -> None:
        self.air = Air([self])
        self.now = 0.0
        #: Whether a partner that is not in the design answers what it sends.
        self.partner = True
        #: Whether it has power, which its circuit says.
        self.powered = False
        #: Whether CE is on a pin of a chip, that says itself when it moves.
        self.told_ce = False
        #: Why nobody heard the last messages it sent, as a code of ``simulation.MESSAGES``.
        self.why = ""
        self._lost = 0
        self.reset()

    def reset(self) -> None:
        self.r = _at_first()
        self._out: list[_Waiting] = []
        self._in: list[_Waiting] = []
        self._again = False
        self._sending: _Sending | None = None
        self._ce = False
        self._ce_since = 0.0
        self._up_since = 0.0
        self._command = 0xFF
        self._place = -1
        self._reply = b""
        self._new = bytearray()

    # -- its registers -----------------------------------------------------

    def _is(self, at: int, mask: int) -> bool:
        return bool(self.r[at][0] & mask)

    @property
    def up(self) -> bool:
        return self.powered and self._is(_CONFIG, 2)

    @property
    def listening(self) -> bool:
        return self.up and self._is(_CONFIG, 1) and self._ce

    def _ripe(self) -> list[_Waiting]:
        """What has come in by now. Another chip's clock may be a little ahead of this one's."""
        return [one for one in self._in if one.since <= self.now]

    def _status(self) -> int:
        ripe = self._ripe()
        for one in ripe:
            if not one.told:
                one.told = True
                self.r[_STATUS][0] |= _HEARD
        pipe = ripe[0].pipe if ripe else 7
        return self.r[_STATUS][0] & 0x70 | pipe << 1 | (len(self._out) >= 3)

    def _register(self, at: int) -> bytes:
        if at == _STATUS:
            return bytes([self._status()])
        if at == _QUEUES:
            came, going = len(self._ripe()), len(self._out)
            return bytes([self._again << 6 | (going >= 3) << 5 | (not going) << 4
                          | (came >= 3) << 1 | (not came)])
        return bytes(self.r.get(at, b"\0"))

    # -- on its wires ------------------------------------------------------

    def select(self) -> None:
        self._place = -1
        self._reply = b""

    def release(self) -> None:
        """CSN is up: a message that was being written is whole."""
        if self._place > 0 and self._new and len(self._out) < 3:
            command, data = self._command, self._new
            if command in (0xA0, 0xB0):
                self._again = False
                self._out.append(_Waiting(data, alone=command == 0xB0))
                self._begin(self.now)
            elif command & 0xF8 == 0xA8:
                self._out.append(_Waiting(data, pipe=command & 7))
        self._new = bytearray()
        self._place = -1

    def byte(self, value: int) -> int:
        self.air.goes_on(self.now)
        self._place += 1
        if self._place == 0:
            said = self._status()
            self._command = value
            self._new = bytearray()
            self._obey(value)
            return said
        at = self._place - 1
        if self._command & 0xE0 == 0x20:
            self._write(self._command & 31, at, value)
        elif len(self._new) < 32 and (
            self._command in (0xA0, 0xB0) or self._command & 0xF8 == 0xA8
        ):
            self._new.append(value)
        return self._reply[at] if at < len(self._reply) else 0

    def _obey(self, command: int) -> None:
        if command < 0x20:
            self._reply = self._register(command)
        elif command == 0x61:
            if ripe := self._ripe():
                self._reply = bytes(ripe[0].data)
                self._in.remove(ripe[0])
        elif command == 0x60:
            ripe = self._ripe()
            self._reply = bytes([len(ripe[0].data) if ripe else 0])
        elif command == 0xE1:
            self._out.clear()
            self._again = False
            self._sending = None
        elif command == 0xE2:
            self._in = [one for one in self._in if one.since > self.now]
        elif command == 0xE3:
            self._again = bool(self._out)

    def _write(self, at: int, place: int, value: int) -> None:
        if at == _STATUS:
            self.r[at][0] &= ~(value & 0x70) & 255
            self._begin(self.now)
        elif at in self.r and at not in (_OBSERVED, _POWER, _QUEUES) and place < len(self.r[at]):
            was_up = self.up
            self.r[at][place] = value
            if at == _CONFIG:
                if self.up and not was_up:
                    self._up_since = self.now
                if not self.up or self._is(_CONFIG, 1):
                    self._sending = None
                self._ce_since = self.now
                self._begin(self.now)
            elif at == _CHANNEL:
                self.r[_OBSERVED][0] = 0

    def enable(self, seconds: float, high: bool) -> None:
        """CE moves."""
        self.now = max(self.now, seconds)
        self.air.goes_on(seconds)
        if high == self._ce:
            return
        self._ce = high
        if high:
            self._ce_since = seconds
            self._begin(seconds)
        elif self._sending is not None and seconds - self._ce_since < _PULSE:
            self._sending = None

    # -- in the air --------------------------------------------------------

    def _speed(self) -> float:
        setup = self.r[_SETUP][0]
        return 250e3 if setup & 0x20 else 2e6 if setup & 8 else 1e6

    def _wide(self) -> int:
        return (self.r[_WIDTH][0] & 3) + 2

    def _lasts(self, size: int) -> float:
        """How long a message of ``size`` bytes is in the air."""
        check = 2 if self._is(_CONFIG, 4) else 1
        return (8 * (1 + self._wide() + size + check) + 9) / self._speed()

    def _dynamic(self, pipe: int) -> bool:
        return self._is(_FEATURE, 4) and self._is(_DYNAMIC, 1 << pipe)

    def _begin(self, at: float) -> None:
        if (self._sending is not None or not self._out or not self._ce or not self.up
                or self._is(_CONFIG, 1) or self._is(_STATUS, _GIVEN_UP)):
            return
        began = max(at, self._up_since + _WAKES)
        self.r[_OBSERVED][0] &= 0xF0
        self._sending = _Sending(began, began + _SETTLES + self._lasts(len(self._out[0].data)))

    def goes_on(self, now: float) -> None:
        """Everything that has happened in the air by ``now``."""
        while (s := self._sending) is not None and s.due <= now:
            at = s.due
            message = self._out[0]
            wanted = self._is(_ANSWERS, 1) and not message.alone
            if not s.answered:
                heard, s.back = self._heard_by_somebody(message, at, wanted)
                if wanted and heard:
                    s.answered = True
                    s.due = at + _SETTLES + self._lasts(len(s.back or b""))
                    continue
                if wanted:
                    self._not_heard(s, at)
                    continue
            if s.back:
                self._in.append(_Waiting(s.back, since=at))
            self._lost, self.why = 0, ""
            self._sending = None
            self.r[_STATUS][0] |= _SENT
            if not self._again:
                self._out.pop(0)
            self._begin(at)

    def _not_heard(self, s: _Sending, at: float) -> None:
        retries = self.r[_RETRIES][0]
        if s.tries < retries & 15:
            s.tries += 1
            self.r[_OBSERVED][0] = self.r[_OBSERVED][0] & 0xF0 | s.tries
            s.due = (at + ((retries >> 4) + 1) * 250e-6 + _SETTLES
                     + self._lasts(len(self._out[0].data)))
            return
        lost = min((self.r[_OBSERVED][0] >> 4) + 1, 15)
        self.r[_OBSERVED][0] = self.r[_OBSERVED][0] & 0x0F | lost << 4
        self.r[_STATUS][0] |= _GIVEN_UP
        self._sending = None
        self._lost += 1
        # At first the other one may not have started: three in a row are no accident.
        if self._lost >= 3:
            self.why = next(
                (why for other in self.air.radios if other is not self and other.listening
                 and (why := self._differs(other)[0])), "")

    def _differs(self, other: Radio) -> tuple[str, int]:
        """What keeps ``other`` from hearing a message of this one's, or "", and by which pipe it
        comes in."""
        if self.r[_CHANNEL] != other.r[_CHANNEL]:
            return "radio-channel", 0
        if self._speed() != other._speed():
            return "radio-speed", 0
        wide = self._wide()
        to = bytes(self.r[_TO][:wide])
        for pipe in range(6):
            own = bytes(other.r[_FIRST + pipe])
            if pipe > 1:
                own += bytes(other.r[_FIRST + 1][1:])
            if other._is(_PIPES, 1 << pipe) and wide == other._wide() and own[:wide] == to:
                break
        else:
            return "radio-address", 0
        size = len(self._out[0].data) if self._out else 0
        if self._dynamic(0) != other._dynamic(pipe) or (
            not self._dynamic(0) and other.r[_SIZES + pipe][0] != size
        ):
            return "radio-size", pipe
        return "", pipe

    def _heard_by_somebody(
        self, message: _Waiting, at: float, wanted: bool
    ) -> tuple[bool, bytearray | None]:
        """Whether anybody answers, and the message its answer brings."""
        if len(self.air.radios) == 1:
            return self.partner, None
        answered, back = False, None
        for other in self.air.radios:
            if other is self or not other.listening or at - other._ce_since < _SETTLES:
                continue
            if self.r[_CHANNEL] == other.r[_CHANNEL]:
                other.r[_POWER][0] = 1
            differs, pipe = self._differs(other)
            if differs or len(other._in) >= 3:
                continue
            other._in.append(_Waiting(bytearray(message.data), pipe, at))
            if wanted and other._is(_ANSWERS, 1 << pipe):
                answered = True
                if other._is(_FEATURE, 2):
                    mine = next((one for one in other._out if one.pipe == pipe), None)
                    if mine is not None:
                        back = mine.data
                        other._out.remove(mine)
                        other.r[_STATUS][0] |= _SENT
        return answered, back


class _Up(Awake):
    """Whether it has power, and where its CE is where no chip says so."""

    def __init__(self, plus: int, minus: int, enable: int, radio: Radio) -> None:
        super().__init__(plus, minus, 1.9, radio.reset)
        self._enable, self._ground, self._radio = enable, minus, radio

    def accepted(self, v: Volts) -> None:
        super().accepted(v)
        radio = self._radio
        radio.powered = bool(self.state[0])
        if not radio.told_ce and radio.powered:
            radio.enable(radio.now, v[self._enable] - v[self._ground] > 1.6)


def radio_module(part: PartView) -> PartModel | Unmodelled | None:
    """The model of an nRF24L01 module, or None for anything else."""
    if not re.match(r"N?RF24L?01", part.text):
        return None
    ends = [node_of(part, *names) for names in (
        ("VCC", "VDD", "3.3V", "3V3"), ("GND",), ("CE",), ("CSN", "CS", "SS"), ("SCK",), ("MOSI",),
        ("MISO",))]
    if None in ends:
        return Unmodelled("pins-unnamed")
    plus, minus, enable, select, clock, data, back = (node for node in ends if node is not None)
    irq = node_of(part, "IRQ")
    radio = Radio()
    up = _Up(plus, minus, enable, radio)

    def read(v: Volts) -> Reading:
        volts = v[plus] - v[minus]
        state = "unpowered" if not up.state[0] else "listening" if radio.listening else ""
        return Reading(volts, volts / 250.0, state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, 3.6)
        if radio.why:
            yield radio.why, {}

    def meet(value: float) -> None:
        radio.partner = value > 0.5

    def told(seconds: float, high: bool) -> None:
        radio.told_ce = True
        radio.enable(seconds, high)

    held = [Resistor(irq, plus, 1e4)] if irq is not None else []
    return PartModel(
        "sensor",
        [up, Resistor(plus, minus, 250.0), *held,
         *(Resistor(node, minus, 1e7) for node in (enable, select, clock, data, back))],
        read, [Control(part.ref, "partner", 1.0, meet)], notes=["radio-partner"], alarms=alarms,
        wants_volts=3.3, power=(plus, minus),
        talk=Talk(clock, data, back, select, radio, lambda: bool(up.state[0]), ((enable, told),)),
    )


def radios_meet(
    models: Sequence[tuple[str, PartModel]], controls: list[Control], notes: list[tuple[str, str]]
) -> None:
    """Have the radios of a design hear one another: with two there, none needs a partner that
    is not."""
    there = {ref: model.talk.device for ref, model in models
             if model.talk is not None and isinstance(model.talk.device, Radio)}
    if len(there) < 2:
        return
    air = Air(list(there.values()))
    for radio in there.values():
        radio.air = air
    controls[:] = [one for one in controls if one.ref not in there]
    notes[:] = [(ref, "radio-together" if ref in there else code) for ref, code in notes]


__all__ = ["Air", "Radio", "radio_module", "radios_meet"]
