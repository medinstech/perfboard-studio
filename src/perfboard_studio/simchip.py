"""A microcontroller in the simulated circuit: which parts are one, and its two clocks.

``atmega.py`` runs a program and knows no circuit; ``simsolver`` runs a circuit and knows no
program. This puts one in the other: a :class:`ChipPort` is the pins as the solver sees them,
switches to the chip's own supply and ground, and a :class:`ChipRun` keeps the two in step.

THE CHIP GOES FIRST, AND WAITS. It runs ahead until a pin moves, and the solver then steps to
exactly that moment before the pin is thrown; or until the program reads a pin the circuit has
not got to, and the solver catches up before the program is told. So a pulse is as long as the
program makes it and an input is what the circuit had there, to within ``slack``.

WHICH PARTS: an ATtiny85 and an ATmega328P in their own packages, and the boards the second is soldered to -- an Arduino
Nano and a Pro Mini, found by their names -- and a board made to plug onto an Arduino Uno, which
is only connectors here and is known by what its pins are called. Any other microcontroller is
refused by name rather than run on the wrong chip: a Nano Every is not a Nano.

Hangs off ``atmega``, ``attiny`` and ``simsolver``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping, Sequence, Set
from dataclasses import dataclass, field
from typing import Literal

from .atmega import ATmega328P, PinState
from .attiny import ATtiny85
from .avr import CYCLES, FLASH_BYTES, Fault, read_hex
from .siglevel import TAKES_5V
from .simsolver import Element

type ChipKind = Literal["chip", "nano", "pro-mini", "uno", "tiny", "stand-in"]

#: Boards that say Arduino or Nano and carry another processor.
_ANOTHER = re.compile(
    r"EVERY|\b33\b|ESP|RP2040|NRF|\bR4\b|BLE|IOT|2560|32U4|LEONARDO|MICRO\b|\bDUE\b|\bZERO\b|WIFI|4809"
    r"|JETSON|NANOPI|328PB|168|1284|MATTER"
)
#: How strongly a pin holds its net, and how weakly its pull-up does: the datasheet's figures
#: at 5 V, 0.5 V or so lost at 20 mA and 20 to 50 kilohms.
PIN_OHMS = 25.0
PULLUP_OHMS = 35e3
#: What the datasheet calls the absolute maximum for one pin.
PIN_LIMIT = 0.04
#: Below this an Arduino's fuses hold the chip in reset.
_BROWN_OUT = 2.7
#: The longest the chip runs on its own, in seconds: a window has to be able to answer.
_AHEAD = 2e-3

_NOTHING = -(1 << 60)
_FOREVER = 1 << 62


@dataclass(frozen=True, slots=True)
class Program:
    """A program for the chip: what it is called and what is in its flash."""

    name: str
    flash: bytes
    #: On a board whose own chip is not simulated (``standin``): the chip's pin, as in
    #: ``ChipPins.pins``, and the number of the board's pin it is put on.
    seat: tuple[tuple[int, str], ...] = ()

    @staticmethod
    def from_hex(name: str, text: str) -> Program:
        """Raises :class:`avr.HexError` for a file that is not one."""
        return Program(name, read_hex(text))

    @staticmethod
    def blink(name: str, pins: Iterable[int], hz: int, *, tiny: bool = False) -> Program:
        """Every one of ``pins`` on for half a second and off for half, the lot together: what
        shows that a board's lamps and relays are wired, before there is a program for it.

        Written here in the chip's own instructions. Timer 1 counts the half seconds and the
        processor sleeps through them, so it costs the simulation next to nothing. ``tiny`` is
        for an ATtiny85, whose registers are elsewhere."""
        if tiny:
            return _tiny_blink(name, sum(1 << pin for pin in set(pins)), hz)
        ports = [0, 0, 0]
        for pin in pins:
            ports[pin // 8] |= 1 << pin % 8
        r16, masks = 16, (17, 18, 19)
        top = max(1, round(hz / 256 / 2) - 1)

        def store(address: int, value: int) -> list[int]:
            return [load(r16, value), 0x9200 | r16 << 4, address]

        load, out = _load, _out
        main = [load(r, mask) for r, mask in zip(masks, ports, strict=True)]
        main += [out(ddr, r) for ddr, r in zip((0x04, 0x07, 0x0A), masks, strict=True)]
        main += [out(port, r) for port, r in zip((0x05, 0x08, 0x0B), masks, strict=True)]
        main += [*store(0x89, top >> 8), *store(0x88, top & 255)]  # OCR1A
        main += store(0x81, 0x0C)  # TCCR1B: back to nought at OCR1A, a 256th of the clock
        main += store(0x6F, 0x02)  # TIMSK1: an interrupt at OCR1A
        main += [load(r16, 1), out(0x33, r16)]  # SMCR: sleep is allowed
        main += [0x9478, 0x9588, 0xCFFE]  # sei; sleep; back to sleep
        # The interrupt writes ones to PINx, which turns those pins over.
        turn_over = [*(out(pin, r) for pin, r in zip((0x03, 0x06, 0x09), masks, strict=True)),
                     0x9518]
        return Program(name, _laid_out(0x16, turn_over, main))  # TIMER1_COMPA


def _load(register: int, value: int) -> int:
    return 0xE000 | (value & 0xF0) << 4 | (register - 16) << 4 | value & 0x0F


def _out(address: int, register: int) -> int:
    return 0xB800 | (address & 0x30) << 5 | register << 4 | address & 0x0F


def _laid_out(at: int, interrupt: Sequence[int], main: Sequence[int]) -> bytes:
    """A program of one interrupt, whose place is ``at``, and what comes before the first."""
    words = [0xC000 | at + len(interrupt) - 1, *[0x9518] * (at - 1), *interrupt, *main]
    return b"".join(word.to_bytes(2, "little") for word in words).ljust(FLASH_BYTES, b"\xff")


def _tiny_blink(name: str, mask: int, hz: int) -> Program:
    # Its timers are too short for half a second at 16 MHz: this is an eighth, and the fourth turns.
    chosen = next((k for k in range(1, 15) if hz / 8 / (1 << k - 1) <= 256), 15)
    top = min(max(1, round(hz / 8 / (1 << chosen - 1)) - 1), 255)
    main: list[int] = []
    for address, value in (
        (0x17, mask), (0x18, mask),  # DDRB, PORTB
        (0x2E, top), (0x2D, top), (0x30, 0x80 | chosen),  # OCR1A, OCR1C, TCCR1: back at OCR1C
        (0x39, 0x40), (0x35, 0x20),  # TIMSK: an interrupt at OCR1A; MCUCR: sleep is allowed
    ):
        main += [_load(16, value), _out(address, 16)]
    main += [_load(17, mask), _load(18, 0), 0x9478, 0x9588, 0xCFFE]
    return Program(name, _laid_out(3, [
        0x9523, 0x7023, 0xF409, _out(0x16, 17), 0x9518,  # one more, of four: is it the fourth?
    ], main))


@dataclass(frozen=True, slots=True)
class ChipPins:
    """Which of a part's pins is which of the chip's, by the part's own pin numbers."""

    kind: ChipKind
    #: The chip's pin (PB0-7 are 0-7, PC 8-15, PD 16-23, and 24 and 25 are ADC6 and 7).
    pins: dict[int, str] = field(default_factory=dict)
    supply: str | None = None
    ground: str | None = None
    #: Where a board takes the higher voltage its own regulator brings down.
    raw: str | None = None
    reference: str | None = None
    clock: tuple[str, ...] = ()
    #: What the chip runs at where the part says so; None where a crystal has to.
    hz: int | None = 16_000_000
    #: What the board's own regulator makes.
    volts: float = 5.0
    #: The part's own pin numbers -> what is printed beside them.
    said: dict[str, str] = field(default_factory=dict)
    #: What is printed beside the ones that take 5 V though the chip runs on less.
    takes_5v: frozenset[str] = frozenset()

    @property
    def on_a_board(self) -> bool:
        """Whether the chip came on a board a computer can feed, and not as itself."""
        return self.kind not in ("chip", "tiny")


def clock_pins(pins: ChipPins) -> tuple[int, ...]:
    """The chip's pins a crystal takes, which are then no pins of the program's."""
    if not pins.clock:
        return ()
    return (3, 4) if pins.kind == "tiny" else (6, 7)


def chip_pin(name: str) -> int | None:
    """The chip's pin a name means, in either of the ways they are named: Arduino's numbers
    or the datasheet's ports."""
    for token in re.findall(r"[A-Z]+\d*", name.upper()):
        if match := re.fullmatch(r"D(\d+)", token):
            number = int(match[1])
            return 16 + number if number < 8 else number - 8 if number < 14 else None
        if match := re.fullmatch(r"(?:A|ADC)([0-7])", token):
            number = int(match[1])
            return 8 + number if number < 6 else 18 + number
        if match := re.fullmatch(r"P([BCD])([0-7])", token):
            return "BCD".index(match[1]) * 8 + int(match[2])
        if token in ("RX", "RXD", "RXI"):
            return 16
        if token in ("TX", "TXD", "TXO"):
            return 17
        if token in ("MOSI", "MISO", "SCK"):
            return {"MOSI": 3, "MISO": 4, "SCK": 5}[token]
    return None


def is_another_chip(text: str) -> bool:
    return _ANOTHER.search(text.upper()) is not None


def pins_of(value: str, known: str, archetype: str, names: Mapping[str, str]) -> ChipPins | None:
    """How the chip sits in a part; None for a part that is not one of these.

    ``known`` is the catalogue's id for it or "", ``names`` pin number -> name in upper case.
    """
    text = f"{value} {known}".upper()
    flat = re.sub(r"[\s\-_]", "", text)
    if is_another_chip(text.replace("-", " ")):
        return None
    if archetype == "dip" and len(names) == 28 and "328" in flat:
        kind: ChipKind = "chip"
    elif archetype == "dip" and len(names) == 8 and re.search(r"TINY85", flat):
        kind = "tiny"
    elif archetype != "module-board":
        return None
    elif "PROMINI" in flat:
        kind = "pro-mini"
    elif "NANO" in flat:
        kind = "nano"
    else:
        return None

    def first(*wanted: str) -> str | None:
        return next((n for want in wanted for n, name in names.items() if name == want), None)

    pins: dict[int, str] = {}
    for number, name in names.items():
        at = 14 if name in ("RESET", "RST", "~RESET") else chip_pin(name)
        if at is not None:
            pins.setdefault(at, number)
    supply = first("VCC", "+5V", "5V", "VDD")
    ground = first("GND")
    if supply is None or ground is None or len(pins) < 6:
        return None
    if kind == "tiny":
        return ChipPins(kind, pins, supply, ground, clock=tuple(
            pins[at] for at in (3, 4) if at in pins), hz=None, said=dict(names))
    clock = tuple(n for n, name in names.items() if name in ("XTAL1", "XTAL2", "PB6", "PB7"))
    slow = kind == "pro-mini" and re.search(r"3[.,]?3V|3V3|8MHZ", flat) is not None
    return ChipPins(
        kind, pins, supply, ground,
        first("VIN", "RAW") if kind != "chip" else None, first("AREF"), clock,
        None if kind == "chip" else 8_000_000 if slow else 16_000_000, 3.3 if slow else 5.0,
        dict(names),
    )


#: The boards another chip can stand in for, by catalogue id: the pin its own chip is fed on, the
#: ones its regulator is, how many volts that makes, and what it draws with its radio off, in amperes.
#: The ESP32's and the ESP8266's currents are Espressif's for a radio asleep and the processor at
#: work, the others' the usual ones.
_STOOD_IN: Mapping[str, tuple[str, tuple[str, ...], float, float]] = {
    **dict.fromkeys(("esp32-devkitc", "esp32-devkit-v1", "esp32-s3-devkitc-1", "esp32-cam"),
                    ("3V3", ("5V", "VIN"), 3.3, 0.05)),
    **dict.fromkeys(("esp32-c3-devkitm-1", "seeed-xiao-esp32c3", "seeed-xiao-rp2040"), ("3V3", ("5V",), 3.3, 0.025)),
    "raspberry-pi-pico": ("3V3", ("VSYS", "VBUS"), 3.3, 0.025),
    "blue-pill": ("3V3", ("5V",), 3.3, 0.03),
    **dict.fromkeys(("nodemcu-devkit-1.0", "wemos-d1-mini"), ("3V3", ("VIN", "5V"), 3.3, 0.015)),
    "esp-01": ("VCC", (), 3.3, 0.015),
    "sparkfun-pro-micro": ("VCC", ("RAW",), 5.0, 0.03),
}


def stand_in_pins(known: str, names: Mapping[str, str], wired: Set[str]) -> ChipPins | None:
    """How a chip standing in for a board's own is fed there, with none of its other pins yet; None
    for a board nothing stands in for. ``wired`` is the pins the circuit uses: a board has its
    ground, and some their supply, on several, which are one inside it."""
    if (board := _STOOD_IN.get(known)) is None:
        return None
    feeds, raws, volts, _ = board

    def first(*wanted: str) -> str | None:
        found = [number for want in wanted for number, name in names.items() if name == want]
        return next((number for number in found if number in wired), found[0] if found else None)

    supply, ground, raw = first(feeds), first("GND"), first(*raws)
    if supply is None or ground is None:
        return None
    return ChipPins("stand-in", {}, supply, ground, raw, volts=volts, said=dict(names),
                    takes_5v=TAKES_5V.get(known, frozenset()))


def stand_in_amps(known: str) -> float:
    return _STOOD_IN[known][3]


def crystal_hz(value: str) -> int | None:
    """What a crystal's value says it runs at."""
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*(M|K)", value.upper())
    if match is None:
        return None
    return int(float(match[1].replace(",", ".")) * (1e6 if match[2] == "M" else 1e3))


class ChipPort(Element):
    """The chip's pins on the circuit: each a resistance to its supply, to ground or to
    neither. ``states`` is what the program has them do now."""

    def __init__(self, supply: int, ground: int, pins: Mapping[int, int]) -> None:
        """``pins`` is the chip's pin -> its node, for the ones that lead anywhere."""
        self.order = tuple(pins)
        self.nodes = (supply, ground, *pins.values())
        self.states: dict[int, PinState] = {}

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        s, count = self._s, len(self.nodes)
        for k, pin in enumerate(self.order, 2):
            state = self.states.get(pin, "in")
            if state == "in":
                continue
            rail = 1 if state == "low" else 0
            g = 1 / (PULLUP_OHMS if state == "pullup" else PIN_OHMS)
            a[s[k * count + k]] += g
            a[s[rail * count + rail]] += g
            a[s[k * count + rail]] -= g
            a[s[rail * count + k]] -= g

    def amps(self, pin: int, v: Sequence[float]) -> float:
        """What flows into a pin."""
        state = self.states.get(pin, "in")
        if state == "in":
            return 0.0
        at = v[self.nodes[2 + self.order.index(pin)]]
        g = 1 / (PULLUP_OHMS if state == "pullup" else PIN_OHMS)
        return g * (at - v[self.nodes[1 if state == "low" else 0]])

    def currents(self, v: Sequence[float]) -> tuple[float, ...]:
        out = [0.0] * len(self.nodes)
        for k, pin in enumerate(self.order, 2):
            amps = self.amps(pin, v)
            out[k] += amps
            out[1 if self.states.get(pin, "in") == "low" else 0] -= amps
        return tuple(out)


#: What a chip is doing, as ``Reading.state`` says it.
type ChipState = Literal["running", "in-reset", "stopped", "unpowered"]


class ChipRun:
    """One chip, its program and how far each has got."""

    def __init__(
        self, ref: str, program: Program, hz: int, port: ChipPort, *, alone: Mapping[int, int],
        analog: Mapping[int, int], reset: int | None, reference: int | None, kind: ChipKind = "chip",
    ) -> None:
        """``alone`` is the pins that lead nowhere and so are in no element, ``analog`` ADC6
        and ADC7's nodes, ``reset`` and ``reference`` those pins'."""
        self.ref = ref
        self.kind = kind
        self.program = program
        self.port = port
        self.state: ChipState = "unpowered"
        #: Why the program stopped, where it did.
        self.fault: Fault | None = None
        self.chip = (ATtiny85 if kind == "tiny" else ATmega328P)(
            program.flash, hz, watched=(*port.order, *alone))
        self._alone = dict(alone)
        self.chip.lonely = frozenset(alone)
        #: What ``Solver.alone`` is to hold for them.
        self.standing: dict[int, float] = dict.fromkeys(alone.values(), 0.0)
        self._analog = dict(analog)
        self._reset = reset
        self._reference = reference
        #: Every pin of the chip that is in the circuit, by its number there -> its node.
        self.reached = {**dict(zip(port.order, port.nodes[2:], strict=True)),
                        **{at + 24: node for at, node in analog.items()}}
        self._node = {**dict(zip(port.order, port.nodes[2:], strict=True)), **alone}
        self._looked = -1.0
        self._offset = 0.0
        self._due = math.inf

    def node_at(self, pin: int) -> int | None:
        """The node a pin of the chip is on."""
        return self._node.get(pin)

    # -- the two clocks ----------------------------------------------------

    def set_slack(self, seconds: float, seen: float) -> None:
        """How old a voltage may be when the program reads it, and how long something lasts that
        can be told apart in a picture of the run."""
        self.chip.slack = max(1, int(seconds * self.chip.hz))
        self.chip.lonely_gap = int(seen * self.chip.hz)

    def expect(self, t: float, due: float) -> None:
        """Something on the circuit moves ``due`` seconds after its time ``t``, or never."""
        self._due = due
        self.chip.known_until = self.chip.cycle_at(t + due) if due < math.inf else _FOREVER

    def hold(self, t: float, v: Sequence[float], reach: float) -> tuple[float | None, bool]:
        """Take the chip on from the circuit's time ``t``, with ``v`` on its pins. Answers how
        far the circuit may go before asking again, and whether a pin has just moved."""
        chip = self.chip
        if self.state != "running" and not self._start(t, v):
            return None, False
        supply = v[self.port.nodes[0]] - v[self.port.nodes[1]]
        if supply < _BROWN_OUT * 0.95:
            return None, self._stop("unpowered")
        if self._reset is not None and v[self._reset] - v[self.port.nodes[1]] < 0.2 * supply:
            return None, self._stop("in-reset")
        moved = self._throw(t, v)
        if t > self._looked and not moved:
            self._look(t, v, supply)
        if not chip.moves:
            ahead = min(chip.slack / chip.hz, max(self._due, 1e-6)) if chip.listens else _AHEAD
            goal = chip.cycle_at(t + min(reach, ahead))
            try:
                if chip.cycle < goal:
                    chip.run(goal)
            except Fault as fault:
                self.fault = fault
                self._stop("stopped")
                return None, True
            moved = self._throw(t, v) or moved
        at = chip.moves[0][0] if chip.moves else chip.cycle
        return max(chip.seconds(at), t + 1e-9), moved

    def _throw(self, t: float, v: Sequence[float]) -> bool:
        """Make every move the circuit has got to."""
        chip = self.chip
        moved = False
        while chip.moves and chip.seconds(chip.moves[0][0]) <= t + 1e-9:
            _, pin, state = chip.moves.popleft()
            moved = True
            if callable(state):
                # Not a pin of its own, but one of a chip it speaks to.
                state()
                continue
            self._put(pin, state, v)
        for pin in chip.caught_up(chip.cycle):
            moved = moved or pin not in self._alone
            self._put(pin, chip.pin_state(pin), v)
        if moved:
            # The voltages at hand are from before it: the program must not read them.
            chip.circuit_at = _NOTHING
        return moved

    def _put(self, pin: int, state: PinState, v: Sequence[float]) -> None:
        self.port.states[pin] = state
        if pin in self._alone:
            up = state in ("high", "pullup")
            self.standing[self._alone[pin]] = v[self.port.nodes[0 if up else 1]]

    def _look(self, t: float, v: Sequence[float], supply: float) -> None:
        chip = self.chip
        ground = v[self.port.nodes[1]]
        volts = [0.0] * 24
        for pin, node in self._node.items():
            volts[pin] = v[node] - ground
        for which, node in self._analog.items():
            chip.analog_only[which] = v[node] - ground
        chip.supply = supply
        held = v[self._reference] - ground if self._reference is not None else 0.0
        chip.reference = held if held > 0.5 else supply
        self._looked = t
        chip.look(volts, chip.cycle_at(t))

    def _start(self, t: float, v: Sequence[float]) -> bool:
        """Come out of reset, if there is power and nothing holds it there."""
        if self.state == "stopped":
            return False
        supply = v[self.port.nodes[0]] - v[self.port.nodes[1]]
        if supply < _BROWN_OUT:
            self.state = "unpowered"
            return False
        if self._reset is not None and v[self._reset] - v[self.port.nodes[1]] < 0.4 * supply:
            self.state = "in-reset"
            return False
        why = 0x01 if self.state == "unpowered" else 0x02
        self.chip.cpu.x[CYCLES] = max(self.chip.cycle, self.chip.cycle_at(t))
        self.chip.reset(why)
        self.state = "running"
        self._looked = -1.0
        return True

    def _stop(self, state: ChipState) -> bool:
        self.state = state
        self.chip.moves.clear()
        self.port.states.clear()
        self.standing.update(dict.fromkeys(self.standing, 0.0))
        return True

    # -- its serial port ---------------------------------------------------

    def take_sent(self) -> bytes:
        """What the program has sent since this was last asked."""
        sent = bytes(self.chip.sent)
        self.chip.sent.clear()
        return sent

    def send(self, data: bytes) -> None:
        self.chip.receive(data)
        self.chip.soon()
