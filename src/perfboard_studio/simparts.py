"""What each part on the board is made of, for the simulation: the models.

One function per family of part, each turning a :class:`PartView` -- a part as the document
describes it, with the circuit node every pin is on -- into a :class:`PartModel`: the
elements ``simsolver`` solves, the knobs a person can turn, and the limits worth warning
about. ``model_for`` picks the function; a part it knows nothing about comes back as an
:class:`Unmodelled` with the reason, and is NEVER replaced by something plausible.

THE NUMBERS ARE TYPICAL DATASHEET VALUES, not a manufacturer's SPICE deck: a BC547 has a gain
of 290, a red LED drops 2.0 V at 20 mA. That is enough to say whether an LED lights, how fast
a 555 runs and which resistor gets hot, and not enough to design an amplifier's distortion.
Where even the typical value was a guess -- an LED of no stated colour, a transistor known only
by its symbol -- the model carries a note, and the window shows it.

A PIN IS FOUND BY ITS NAME FIRST, exactly as ERC finds one, since the part's own names are the
document's answer to which leg is which. A chip nobody named the pins of falls back on its
datasheet's numbering, which is safe only because the VALUE already said which chip it is.

Hangs off ``simsolver``, ``simlogic`` and ``model`` (and ``ledcolour``); nothing here has seen a netlist.
"""

from __future__ import annotations

import math
import re
from collections import deque
from collections.abc import Callable, Hashable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from typing import Any, Literal, Protocol

from .i2caddress import i2c_address, impossible_address
from .ledcolour import LedColour, led_colour
from .model import Footprint, PartSymbol, supply_kind
from .simbus import Backpack, ColourScreen, DotScreen, Lights, Oled, Sh1106, TwoWire
from .simlcd import LCD_PINS, READABLE, LcdMemory, LcdScreen, clock, read_out, screen
from .simlogic import DIGITAL
from .simsolver import (
    VT,
    Behaviour,
    Bjt,
    Capacitor,
    Clock,
    Diode,
    Discrete,
    Element,
    Inductor,
    Mosfet,
    Resistor,
    Winding,
)

# ---------------------------------------------------------------------------
# What goes in and what comes out
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PartView:
    """A part as a model reads it."""

    ref: str
    value: str
    symbol: PartSymbol | None
    footprint: Footprint
    #: Pin numbers in the package's own order.
    pins: tuple[str, ...]
    #: Pin number -> the name it goes by, upper case, or "" when nobody named it.
    names: dict[str, str]
    #: Pin number -> circuit node.
    nodes: dict[str, int]
    #: The nodes nothing else is on: a pin left open.
    open_nodes: frozenset[int]
    #: A node inside the part, that no pin is on.
    inner: Callable[[], int]
    #: What time it is as the run begins, where whoever runs it says.
    starts: datetime | None = None

    @property
    def text(self) -> str:
        """The value as a type number is compared: upper case, no spaces or dashes."""
        return re.sub(r"[\s\-_]+", "", self.value.upper())


#: What a person can do to a part while it runs. ``button`` and ``touch`` spring back,
#: ``contact``, ``motion``, ``magnet``, ``partner``, ``sky`` and ``finger`` stay, ``throw`` picks one of ``choices``, and the rest
#: are a position from 0 to 1.
type ControlKind = Literal[
    "button", "contact", "throw", "pot", "light", "temperature", "load", "distance", "touch", "clap",
    "motion", "magnet", "field", "moisture", "current", "reflection", "signal", "lean", "humidity",
    "turn", "key", "pressure", "tilt", "weight", "loudness", "output",
    "colour", "angle", "heat", "card", "draw",
    "partner", "co2", "sky", "memory", "finger", "pulse",
]
#: The ones that are let go of, and the ones that stay where they are put.
SPRING_BACK: frozenset[ControlKind] = frozenset({"button", "touch", "key", "clap"})
STAY: frozenset[ControlKind] = frozenset({"contact", "motion", "magnet", "partner", "sky", "memory", "finger"})


@dataclass(slots=True)
class Control:
    ref: str
    kind: ControlKind
    value: float
    apply: Callable[[float], None]
    #: For a ``throw``, what each position is called, and for a ``card`` the numbers of the cards
    #: after an empty one for none; the value is an index into it.
    choices: tuple[str, ...] = ()
    #: Which of the part's own it is, where there are several: a joystick's "VRX".
    which: str = ""
    #: What works a contact, where its part says so: "door", "float", "magnet", "upright",
    #: "pushed", "thermocouple" or "electrodes".
    by: str = ""

    @property
    def key(self) -> str:
        """What ``Simulation.set_control`` calls it: the part, and which of its controls."""
        return f"{self.ref} {self.which}" if self.which else self.ref


@dataclass(frozen=True, slots=True)
class Reading:
    """What one part is doing now."""

    volts: float | None = None
    amps: float | None = None
    #: A word for its state, one of ``STATES``, or "".
    state: str = ""
    #: How far a servo has turned, or a stepper been stepped, in degrees.
    turned: float | None = None
    #: How fast a motor turns, in turns a minute.
    rpm: float | None = None
    #: The pitch of what a buzzer or a loudspeaker plays, and None while it is quiet.
    hz: float | None = None
    #: Which track a music player is at.
    track: int | None = None
    #: What each output that is on has: its number, how far a servo there is turned, in degrees,
    #: or None where it is too quick for one, and how much of the time it is up. Of a board with
    #: several relays, the ones that are pulled in, and of a block of switches the closed ones.
    channels: tuple[tuple[int, float | None, float], ...] = ()


#: Every word ``Reading.state`` can hold: the window says each in its own language.
STATES: tuple[str, ...] = (
    "lit", "dark", "conducting", "off", "saturated", "closed", "open", "energised", "released",
    "high", "low", "sounding", "silent", "unpowered", "regulating", "dropping-out", "breakdown",
    "running", "in-reset", "stopped", "turning", "still", "forwards", "backwards", "braking",
    "charging", "playing", "paused", "listening", "unlocked", "locked", "valve-open", "valve-shut",
    "shaking", "pumping",
)

#: One limit passed: which message, and its numbers. See ``simulation.MESSAGES``. A "peak" among
#: them is what is allowed for a moment.
type Alarm = tuple[str, dict[str, float]]
type Volts = Sequence[float]


@dataclass(slots=True)
class Far:
    """The far end of a module that carries bytes through the air: what has come out there, and
    how to say something back."""

    came: bytearray = field(default_factory=bytearray)
    says: Callable[[bytes], None] = lambda _said: None

    def take_sent(self) -> bytes:
        """What has come out since this was last asked."""
        came = bytes(self.came)
        self.came.clear()
        return came


@dataclass(slots=True)
class PartModel:
    #: The family, for the window's list: one of ``KINDS``.
    kind: str
    elements: list[Element]
    read: Callable[[Volts], Reading]
    controls: list[Control] = field(default_factory=list)
    #: Assumptions worth telling: codes from ``simulation.MESSAGES``.
    notes: list[str] = field(default_factory=list)
    #: The most it may turn into heat for long, in watts, and None where nobody says.
    max_watts: float | None = None
    #: Asked with the voltages now and every element's current averaged over a moment.
    alarms: Callable[[Volts, float], Iterator[Alarm]] | None = None
    #: Told of every step: the voltages after it, and how long it was.
    hears: Callable[[Volts, float], None] | None = None
    #: The lamps in it: (which one, its colour, its junction). One for an LED, more in an RGB.
    lamps: list[tuple[str, LedColour | None, Diode]] = field(default_factory=list)
    #: How many seven-segment digits its lamps make up. They are called "A" to "G" and "DP",
    #: with the digit's number in front, "2A", where it is one of several.
    digits: int = 0
    #: How many LEDs stand in a row in one body, each on its own two pins: "A1" and up, a bar.
    bar: int = 0
    #: The point of the second of them is a clock's colon.
    colon: bool = False
    #: How brightly each lamp glows that a chip inside it lights, 0 to 1, by the names above.
    glows: Callable[[Volts], Mapping[str, float]] | None = None
    #: What a character display shows, with these voltages on it.
    screen: Callable[[Volts], LcdScreen | DotScreen | ColourScreen | Lights] | None = None
    #: Where it listens on I2C.
    bus: Bus | None = None
    #: An I2C multiplexer's channels: SDA, SCL, and whether each is joined to its own two now.
    lanes: tuple[tuple[int, int, Callable[[], bool]], ...] = ()
    #: Where it listens for pulses too short to solve the circuit for.
    strip: Strip | None = None
    #: Where it listens on SPI.
    spi: Spi | None = None
    #: Where it is spoken to on SPI, and speaks itself.
    talk: Talk | None = None
    #: The pairs of nodes that say the same, each at its own side's voltage: a level shifter's.
    passes: tuple[tuple[int, int], ...] = ()
    #: The nodes this part holds at a voltage: a regulator's output. No supply is guessed onto
    #: one of these.
    drives: tuple[int, ...] = ()
    #: The two nodes it takes AC at, where it makes DC of it.
    takes_ac: tuple[int, int] | None = None
    #: The two ends of what it measures a current through: one rail, for who asks what feeds what.
    shunt: tuple[int, int] | None = None
    #: Pins that do nothing useful left open: a CMOS input, a gate. (pin number, node)
    inputs: list[tuple[str, int]] = field(default_factory=list)
    #: Outputs that pull down and let go, and never push up. (pin number, node)
    pulls: list[tuple[str, int]] = field(default_factory=list)
    #: The voltage it needs at its input to do its job, for guessing an unnamed supply.
    wants_volts: float | None = None
    #: Asked while a program runs: how many seconds until the part moves a pin by its own clock,
    #: so that what the program then reads is not from before it. Infinity for nothing in sight,
    #: and nought when it has just done so and the voltages at hand do not show it yet.
    due: Callable[[], float] | None = None
    #: The fastest it moves by itself without an edge to it, in hertz, or nought while it does not:
    #: a step longer than that would show a slower wave, which is not there.
    waves: Callable[[], float] | None = None
    #: The files on its memory card, by name.
    files: Callable[[], Mapping[str, bytes]] | None = None
    #: The far end of what it sends through the air, where somebody may read and answer.
    far: Far | None = None
    #: The nodes it cannot work without: its supply and its ground.
    power: tuple[int, ...] = ()
    #: Others it wants joined all of them, or none.
    needs: tuple[int, ...] = ()
    #: What its pin is called that keeps it off, with power and all: "RESET".
    off_pin: str = ""


@dataclass(frozen=True, slots=True)
class Bus:
    """A part on I2C wires: their nodes, who it is there, and whether it has power."""

    data: int
    clock: int
    device: TwoWire
    awake: Callable[[], bool]
    #: Whether a pin of the circuit puts it to sleep, so that a program can give each of two the
    #: same to begin with an address of its own.
    sleeps: bool = False
    #: Another address it answers at besides its own, along with every other of its kind.
    also: int | None = None
    #: The multiplexers between it and who speaks, and its channel on each; and whether every one
    #: of them has that channel open.
    behind: tuple[tuple[str, int], ...] = ()
    open: Callable[[], bool] = lambda: True
    #: The level converters its wires come through.
    over: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Strip:
    """A part told by the pulses of one pin: its node, what hears each edge as (when, whether it
    went up), and whether it has power."""

    data: int
    pulse: Callable[[float, bool], None]
    awake: Callable[[], bool]


class Listener(Protocol):
    """What hears the wires of a :class:`Spi`: "clock", "data", "dc", "cs" and "reset"."""

    #: Says where a wire stands at the moment something is heard.
    level: Callable[[str], bool]
    #: Whether a chip tells it straight away and the circuit's edges are not for it.
    direct: bool

    def edge(self, which: str, high: bool) -> None: ...
    def byte(self, value: int) -> None: ...


@dataclass(frozen=True, slots=True)
class Spi:
    """A part that only listens, on a clock, a data wire and what goes with them: each one's
    node by its name, what hears them, and whether it has power."""

    wires: Mapping[str, int]
    ear: Listener
    awake: Callable[[], bool]


class Talker(Protocol):
    """Who is at the other end of a :class:`Talk`."""

    now: float

    def select(self) -> None:
        """Its select pin has gone down, and what follows is a new message."""
        ...

    def release(self) -> None:
        """Its select pin is up again: the message is over."""
        ...

    def byte(self, value: int) -> int:
        """A byte for it, and the one it gives back meanwhile."""
        ...


@dataclass(frozen=True, slots=True)
class Talk:
    """A part that answers on SPI: the nodes of its clock, of what it is told, of what it says and
    of its select pin, who it is, and whether it has power."""

    clock: int
    data: int
    back: int
    select: int
    device: Talker
    awake: Callable[[], bool]
    #: Its other pins a program moves: the node of each, and what hears an edge as (when, whether
    #: it went up).
    others: tuple[tuple[int, Callable[[float, bool], None]], ...] = ()
    #: Whether it holds what it says high while nobody has selected it, so nobody else is heard.
    holds: bool = False


#: Every ``PartModel.kind``.
KINDS: tuple[str, ...] = (
    "resistor", "capacitor", "inductor", "potentiometer", "diode", "bridge", "zener", "led",
    "transistor", "mosfet", "jfet", "regulator", "reference", "timer", "opamp", "comparator", "logic",
    "driver", "optocoupler", "switch", "relay", "solenoid", "buzzer", "fuse", "light-sensor", "thermistor",
    "supply", "connector", "microcontroller",
    "motor", "load", "servo", "amplifier", "analog-switch", "temperature-sensor", "distance-sensor",
    "display", "sensor",
)


@dataclass(frozen=True, slots=True)
class Unmodelled:
    """A part left out, and why: a code from ``simulation.MESSAGES``."""

    reason: str


# ---------------------------------------------------------------------------
# Reading a value
# ---------------------------------------------------------------------------

_NUMBER = re.compile(
    r"^(?P<num>\d+(?:[.,]\d+)?|[.,]\d+)(?:\s*(?P<prefix>MEG|[PNUΜMKG]|R)(?P<tail>\d+)?|\s*E)?"
    r"\s*(?P<unit>F|H|Ω|OHMS?|R)?(?![A-Z0-9])",
    re.IGNORECASE,
)
#: "10,000", "10 000" and "10.000": a number in threes, which no decimal is written in.
_IN_THREES = re.compile(
    r"([1-9]\d{0,2})(([ ,.\u00a0\u202f'])\d{3}(?:\3\d{3})*)(?![\d.,])"
    r"(?!\s*(?:M?W|V)\b)\s*([KMG](?!F))?",
    re.IGNORECASE,
)
#: A prefix or a unit written out: "10 kilo ohm", "100 nanofarad".
_IN_WORDS = tuple(
    (re.compile(rf"(?<=[\d\s]){word}[\s-]*(?=OHM|Ω|FARAD|HENR|\W|$)", re.IGNORECASE), letter)
    for word, letter in (
        ("KILO", "k"), ("MEGA", "MEG"), ("MI[CK]RO", "u"), ("NANO", "n"), ("PI[CK]O", "p"),
        ("MILI|MILLI", "m"),
    )
)
_FACTOR = {"": 1.0, "R": 1.0, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6,
           "G": 1e9}
type Quantity = Literal["ohms", "farads", "henries"]


def quantity(text: str, what: Quantity) -> float | None:
    """The number a value spells -- "4k7", "0.1uF", "100 nF 50V", "10kΩ 1%" -- or None.

    None means None: nothing is assumed for a value nobody can read, and a bare number is
    ohms on a resistor and unreadable on a capacitor, except a ceramic's printed three-digit
    code ("104"), which is picofarads and a power of ten. Read as far as it made sense, "10
    000" and "10 kilo ohm" were ten ohms, without a word.

    On a resistor a small "m" is MEGA, as ``resistorcode.parse_resistance`` reads it for the
    colour bands: "4m7" is how half the netlists spell 4M7, and nobody fits a milliohm by
    writing one. Only "10mΩ", its unit spelt out, is milli.
    """
    text = text.strip().replace("µ", "u").replace("μ", "u")
    if what == "farads" and re.fullmatch(r"[1-9]\d[0-7]", text):
        return int(text[:2]) * 10.0 ** int(text[2]) * 1e-12
    for word, letter in _IN_WORDS:
        text = word.sub(letter, text, count=1)
    text = re.sub(r"(?<=[pnum])FARADS?|(?<=\d)\s*FARADS?", "F", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<=[pnum])HENR(?:Y|IES)|(?<=\d)\s*HENR(?:Y|IES)", "H", text, flags=re.IGNORECASE)
    threes = _IN_THREES.match(text)
    # "4.700k" and "1.000uF" are a decimal to three places.
    if threes and (threes[3] not in ".," or not threes[4]) and (threes[3] != "." or what == "ohms"):
        end = threes.end(2)
        text = threes[1] + re.sub(r"\D", "", threes[2]) + text[end:]
    match = _NUMBER.match(text)
    if match is None:
        return None
    prefix = match["prefix"] or ""
    unit = (match["unit"] or "").upper()
    tail = match["tail"]
    if prefix.upper() == "MEG":
        factor = 1e6
    elif prefix == "m" and what == "ohms":
        factor = 1e-3 if unit else 1e6
    else:
        # A capital M is mega; on a capacitor or a coil it can only be a careless milli.
        key = prefix if prefix in ("m", "M") else prefix.lower()
        key = {"r": "R", "g": "G"}.get(key, key)
        factor = 1e-3 if key == "M" and what != "ohms" else _FACTOR[key]
    wanted = {"farads": ("F",), "henries": ("H",), "ohms": ("", "R", "Ω", "OHM", "OHMS")}[what]
    if unit and unit not in wanted:
        return None
    if what == "ohms" and prefix.lower() in ("p", "n", "u"):
        return None
    if what != "ohms" and not unit and prefix.lower() not in ("p", "n", "u", "m"):
        return None
    digits = match["num"].replace(",", ".")
    if tail:
        if "." in digits:
            return None
        digits += "." + tail
    number = float(digits) * factor
    return number if number > 0 or what == "ohms" else None


_VOLTS = re.compile(r"(?<![\dA-Z.,])([+-]?)(\d+)(?:[.,](\d+))?\s*V(?:DC)?(\d*)(?![A-Z]{2})", re.IGNORECASE)


def volts_in(text: str) -> float | None:
    """The voltage a value or a net's name states: "+12V", "3V3", "9V BAT", "SRD-05VDC"."""
    match = _VOLTS.search(text)
    if match is None:
        return None
    sign, whole, part, tail = match.groups()
    number = float(f"{whole}.{part or tail or 0}")
    return -number if sign == "-" else number


_BARE_VOLTS = re.compile(r"(?:DC\s*)?(\d+(?:[.,]\d+)?)(?:\s*VOLTS?|(?<=[.,]\d)\s*AAA?)?", re.IGNORECASE)
_ROUND_CELLS = re.compile(r"(?<![\dA-Z.,])(\d+)\s*[X×*]?\s*AA?A(?![A-Z])", re.IGNORECASE)
_LITHIUM = re.compile(r"LI-?PO|LI-?ION|(?<!\d)(?:18650|14500|21700)(?!\d)", re.IGNORECASE)
_IN_SERIES = re.compile(r"(?<![\dA-Z])(\d)\s*S(?![A-Z])", re.IGNORECASE)


def cell_volts(value: str) -> float | None:
    """The voltage of a battery as people write one down: "9V", or "5" and "3.7" with no unit
    -- on a resistor that is ohms, on a battery it can only be volts -- "3xAA", "CR2032", "2S
    LiPo". None where it does not say: "Battery", "AA holder"."""
    if (volts := volts_in(value)) is not None:
        return volts
    if bare := _BARE_VOLTS.fullmatch(value.strip()):
        # "200" and "18650" are a size or a capacity.
        volts = float(bare[1].replace(",", "."))
        if 0.5 <= volts <= 60:
            return volts
    if cells := _ROUND_CELLS.search(value):
        return 1.5 * int(cells[1]) if 1 <= int(cells[1]) <= 16 else None
    if re.search(r"CR(?:1[26]|20|24)\d\d", value, re.IGNORECASE):
        return 3.0
    if _LITHIUM.search(value):
        series = _IN_SERIES.search(value)
        return 3.7 * (int(series[1]) if series and series[1] != "0" else 1)
    return None


def cell_ohms(value: str, volts: float) -> tuple[float, float]:
    """What is inside a battery in series with its volts, and the current it can only be giving
    to a short. A fresh AA has 0.15 to 0.3 ohm (Energizer E91), a coin cell up to 15 (its data
    sheet, at 1 kHz), an 18650 some 22 milliohms (Samsung 25R) and with its holder, its leads and
    its protection nearer a tenth, and a 9 V block between one and two."""
    volts = abs(volts)
    if re.search(r"CR(?:1[26]|20|24)\d\d", value, re.IGNORECASE):
        return 15.0, 0.1
    if not _ROUND_CELLS.search(value):
        cells = max(round(volts / 3.7), 1)
        if _LITHIUM.search(value) or 3.6 <= volts / cells <= 4.2:
            return 0.1 * cells, 3.0
        if 8.0 < volts < 10.0:
            return 1.5, 0.8
    return max(0.2 * volts / 1.5, 0.2), 3.0


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _ramp(x: float, width: float) -> float:
    """0 well below zero and x well above, with a bend ``width`` wide."""
    z = x / width
    if z > 40:
        return x
    return width * math.log1p(math.exp(z)) if z > -200 else 0.0


def pin_of(part: PartView, *names: str) -> str | None:
    """The first pin called one of ``names``."""
    for name in names:
        for number in part.pins:
            if part.names[number] == name:
                return number
    return None


def node_of(part: PartView, *names: str) -> int | None:
    number = pin_of(part, *names)
    return None if number is None else part.nodes[number]


def name_of(part: PartView, *names: str) -> str:
    """What the first pin called one of ``names`` is called, or ""."""
    number = pin_of(part, *names)
    return "" if number is None else part.names[number]


def _unnamed(part: PartView) -> bool:
    return not any(part.names.values())


def _by_name_or_number(
    part: PartView, wanted: Sequence[tuple[str, ...]], datasheet: Sequence[str]
) -> list[int] | None:
    """The nodes of the leads called ``wanted``, each with its other spellings; or, on a part
    nobody named a pin of, the ones the datasheet numbers so. None when neither answers."""
    found = [node_of(part, *names) for names in wanted]
    if all(node is not None for node in found):
        return [node for node in found if node is not None]
    if _unnamed(part) and all(number in part.nodes for number in datasheet):
        return [part.nodes[number] for number in datasheet]
    return None


def _across(a: int, b: int, element: Element, state: str = "") -> Callable[[Volts], Reading]:
    def read(v: Volts) -> Reading:
        return Reading(v[a] - v[b], element.currents(v)[0], state)

    return read


# ---------------------------------------------------------------------------
# Two leads
# ---------------------------------------------------------------------------

#: What an ordinary quarter-watt resistor may turn into heat.
RESISTOR_WATTS = 0.25


def _stated_watts(value: str) -> float | None:
    """The power a value spells: "0.5W", "2 W", and "1/4W", which is a quarter and not four."""
    match = re.search(r"(?:(\d+)\s*/\s*(\d+)|(\d+(?:[.,]\d+)?))\s*W\b", value.upper())
    if match is None:
        return None
    if match[1]:
        return int(match[1]) / int(match[2]) if int(match[2]) else None
    return float(match[3].replace(",", "."))


def _resistor(part: PartView) -> PartModel | Unmodelled:
    ohms = quantity(part.value, "ohms")
    if ohms is None:
        return Unmodelled("no-value")
    a, b = (part.nodes[p] for p in part.pins)
    element = Resistor(a, b, ohms)
    watts = _stated_watts(part.value) or RESISTOR_WATTS
    return PartModel("resistor", [element], _across(a, b, element), max_watts=watts)


def _capacitor(part: PartView) -> PartModel | Unmodelled:
    farads = quantity(part.value, "farads")
    if farads is None:
        return Unmodelled("no-value")
    a, b = (part.nodes[p] for p in part.pins)
    polarised = part.footprint.body.archetype == "radial-electrolytic"
    plus = pin_of(part, "+")
    if plus is not None:
        a = part.nodes[plus]
        b = next(part.nodes[p] for p in part.pins if p != plus)
    element = Capacitor(a, b, farads)
    rated = volts_in(part.value)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        across = v[a] - v[b]
        if polarised and across < -1.0:
            yield "capacitor-reversed", {"volts": -across}
        if rated is not None and abs(across) > abs(rated) * 1.02:
            yield "capacitor-overvoltage", {"volts": abs(across), "limit": abs(rated)}

    return PartModel("capacitor", [element], _across(a, b, element), alarms=alarms)


def _inductor(part: PartView) -> PartModel | Unmodelled:
    henries = quantity(part.value, "henries")
    if henries is None:
        return Unmodelled("no-value")
    a, b = (part.nodes[p] for p in part.pins)
    # A small choke's wire is about an ohm at 100 uH and goes with the turns.
    element = Inductor(a, b, henries, max(0.05, math.sqrt(henries / 1e-4)))
    return PartModel("inductor", [element], _across(a, b, element))


def _anode_cathode(part: PartView) -> tuple[int, int] | None:
    if len(part.pins) != 2:
        return None
    a = pin_of(part, "A", "ANODE", "+")
    k = pin_of(part, "K", "C", "CATHODE", "-")
    if a is not None and k is not None:
        return part.nodes[a], part.nodes[k]
    if not _unnamed(part):
        return None
    first, second = part.pins
    if part.footprint.body.archetype == "led-round":
        return part.nodes[first], part.nodes[second]
    # An axial diode's band is at pin 1 in every library here (netlist_export says the same).
    return (part.nodes[second], part.nodes[first]) if part.footprint.polarized else None


def _row[*Row](table: Sequence[tuple[str, tuple[*Row]]], text: str) -> tuple[*Row] | None:
    """The first row of a table of types whose pattern begins ``text``."""
    return next((row for pattern, row in table if re.match(pattern, text)), None)


#: Diode: saturation current, ideality, and the current it is made for.
_DIODES: tuple[tuple[str, tuple[float, float, float]], ...] = (
    (r"1N(4148|4448|914)", (2.5e-9, 1.75, 0.2)),
    (r"1N400[1-7]", (7e-9, 1.8, 1.0)),
    (r"1N540[0-8]", (1e-8, 1.6, 3.0)),
    # Within a tenth of a volt of Vishay's curve up to 200 mA; at a full ampere it drops more yet.
    (r"UF400[5-7]", (1.3e-6, 3.0, 1.0)),
    (r"UF400[1-4]", (2.8e-8, 2.0, 1.0)),
    (r"1N58(17|18|19)", (1e-6, 1.05, 1.0)),
    (r"1N58(20|21|22)", (3e-6, 1.05, 3.0)),
    (r"BAT41", (1e-7, 1.05, 0.1)),
    (r"BAT46", (1e-7, 1.05, 0.15)),
    (r"BAT48", (1e-7, 1.05, 0.35)),
    (r"BAT(42|43|85|86)", (1e-7, 1.05, 0.2)),
    # Germanium: some 0.3 V at a milliampere, and its sheet promises less than 1 V at five.
    (r"1N(34|60|270)A?(?!\d)", (2e-7, 1.3, 0.05)),
)

#: The 1N47xx one-watt zeners, from 1N4728.
_1N47 = (3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1, 10, 11, 12, 13, 15, 16, 18,
         20, 22, 24, 27, 30, 33, 36, 39, 43, 47, 51, 56, 62, 68, 75, 82, 91, 100)


def _zener_volts(part: PartView) -> float | None:
    text = part.text
    if (match := re.match(r"1N47(\d\d)", text)) and 28 <= int(match[1]) <= 64:
        return _1N47[int(match[1]) - 28]
    if match := re.match(r"BZX\d\d[A-Z]?(\d+)V(\d*)", text):
        return float(f"{match[1]}.{match[2] or 0}")
    if part.symbol == "zener":
        return volts_in(part.value)
    return None


def _diode(part: PartView) -> PartModel | Unmodelled:
    leads = _anode_cathode(part)
    if leads is None:
        return Unmodelled("pins-unnamed")
    anode, cathode = leads
    volts = _zener_volts(part)
    notes: list[str] = []
    if volts is not None:
        element = Diode(anode, cathode, 1e-12, 1.5 * VT, volts, max(0.03, 0.012 * volts))
        watts = 1.0 if part.text.startswith("1N47") else 0.5

        def read_zener(v: Volts) -> Reading:
            amps = element.currents(v)[0]
            state = "breakdown" if amps < -1e-5 else "conducting" if amps > 1e-5 else "off"
            return Reading(v[anode] - v[cathode], amps, state)

        return PartModel("zener", [element], read_zener, max_watts=watts)
    if part.symbol == "zener":
        return Unmodelled("no-value")
    known = _row(_DIODES, part.text)
    if known is None:
        notes.append("generic-diode")
    saturation, ideality, limit = known or (7e-9, 1.8, 1.0)
    junction = Diode(anode, cathode, saturation, ideality * VT)

    def read(v: Volts) -> Reading:
        amps = junction.currents(v)[0]
        return Reading(v[anode] - v[cathode], amps, "conducting" if amps > 1e-5 else "off")

    def alarms(v: Volts, watts: float) -> Iterator[Alarm]:
        # The average heat over the forward drop is the average current, near enough.
        if watts > limit * 0.9:
            yield "over-current", {"amps": watts / 0.9, "limit": limit}

    return PartModel("diode", [junction], read, notes=notes, alarms=alarms)


#: The average current a bridge of four diodes is made for: Rectron's DB101 to DB107 and Diodes'
#: DF005M to DF10M one ampere, the round 2W005 to 2W10 two and W005M to W10M one and a half.
_BRIDGES: tuple[tuple[str, tuple[float]], ...] = (
    (r"DB10[1-7]|DF(005|0[12468]|10)", (1.0,)),
    (r"2W(005|0[12468]|10)", (2.0,)),
    (r"W(005|0[12468]|10)M?", (1.5,)),
)


def _bridge(part: PartView) -> PartModel | None:
    """Four diodes in one part, by its legs: "+", "-" and two for AC."""
    named = {name: part.nodes[number] for number, name in part.names.items()}
    into = [part.nodes[n] for n, name in part.names.items() if re.fullmatch(r"~|AC[12]?|~[12]", name)]
    if len(into) != 2 or not {"+", "-"} <= named.keys() or len(part.pins) != 4:
        return None
    plus, minus = named["+"], named["-"]
    known = _row(_BRIDGES, part.text)
    limit = known[0] if known else 1.0
    # 0.96 V at what it is made for; the datasheets give 1.0 V to 1.1 V as the most.
    scale = 1.8 * VT
    saturation = limit * math.exp(-0.96 / scale)
    up = [Diode(node, plus, saturation, scale) for node in into]
    down = [Diode(minus, node, saturation, scale) for node in into]

    def read(v: Volts) -> Reading:
        amps = sum(one.currents(v)[0] for one in up)
        # No state: on AC it conducts and stops a hundred times a second.
        return Reading(v[plus] - v[minus], amps)

    def alarms(_v: Volts, watts: float) -> Iterator[Alarm]:
        # Two of the four are in the way at a time.
        if watts > limit * 1.9:
            # An empty capacitor behind it takes many times that for a moment, which it is made for.
            yield "over-current", {"amps": watts / 1.9, "limit": limit, "peak": 30.0 * limit}

    return PartModel(
        "bridge", [*up, *down], read, notes=[] if known else ["generic-diode"], alarms=alarms,
        drives=(plus,), takes_ac=(into[0], into[1]), needs=(plus, minus),
    )


#: An indicator LED's drop at 20 mA, and what its datasheet gives as the most it may carry.
_LED_VOLTS: dict[LedColour, float] = {
    "red": 2.0, "orange": 2.05, "amber": 2.1, "yellow": 2.1, "green": 2.2, "blue": 3.2,
    "violet": 3.3, "white": 3.2, "warm-white": 3.2, "infrared": 1.25,
}
LED_FULL_AMPS = 0.02
#: What an LED carries before anybody would call it lit, and how far under its full voltage
#: that is.
LED_LIT_AMPS = 2e-4
LED_LIT_SHORT = 0.5
LED_MAX_AMPS = 0.03
#: Backwards by this much and never lit, an LED is most likely in the wrong way round. Over
#: what a second one across it the other way would leave on it, which is a circuit people draw.
LED_IN_BACKWARDS = 2.5


def led_volts(colour: LedColour | None) -> float:
    """What an LED of a colour has across it at 20 mA; red where nobody said."""
    return _LED_VOLTS[colour or "red"]


def led_junction(anode: int, cathode: int, colour: LedColour | None) -> Diode:
    at_20ma = _LED_VOLTS[colour or "red"]
    # 0.15 V less at a quarter of the current, which is what the datasheets' curves do.
    scale = 0.15 / math.log(4)
    return Diode(anode, cathode, LED_FULL_AMPS * math.exp(-at_20ma / scale), scale)


def _infrared(anode: int, cathode: int) -> PartModel:
    """An infrared LED: Vishay's TSAL6200 has 1.35 V on it at the 100 mA it may carry and 1.2 V
    at 12 mA. It has no lamp in it for the picture, since nobody sees one light."""
    most, scale = 0.1, 0.0707
    junction = Diode(anode, cathode, most * math.exp(-1.35 / scale), scale)

    def read(v: Volts) -> Reading:
        amps = junction.currents(v)[0]
        return Reading(v[anode] - v[cathode], amps, "conducting" if amps > 1e-5 else "off")

    def alarms(v: Volts, watts: float) -> Iterator[Alarm]:
        if watts > most * 1.35 * 1.08:
            yield "led-over-current", {"amps": max(junction.currents(v)[0], watts / 1.45),
                                       "limit": most}
        back = v[cathode] - v[anode]
        if back > 5.05:
            yield "led-reversed", {"volts": back}
        elif back > LED_IN_BACKWARDS:
            yield "led-backwards", {"volts": back}

    return PartModel("led", [junction], read, notes=["led-infrared"], alarms=alarms)


def _led(part: PartView) -> PartModel | Unmodelled:
    leads = _anode_cathode(part)
    if leads is None:
        return _led_group(part)
    colour = led_colour(part.value)
    if colour == "infrared" or re.match(r"TSAL\d|TSUS\d", part.text):
        return _infrared(*leads)
    junction = led_junction(*leads, colour)
    anode, cathode = leads
    at_limit = LED_MAX_AMPS * _LED_VOLTS[colour or "red"]

    def read(v: Volts) -> Reading:
        amps = junction.currents(v)[0]
        return Reading(v[anode] - v[cathode], amps, "lit" if amps > LED_LIT_AMPS else "dark")

    lit = False

    def alarms(v: Volts, watts: float) -> Iterator[Alarm]:
        nonlocal lit
        lit = lit or junction.currents(v)[0] > LED_LIT_AMPS
        if watts > at_limit * 1.08:
            yield "led-over-current", {"amps": max(junction.currents(v)[0], watts / 2.2),
                                       "limit": LED_MAX_AMPS}
        back = v[cathode] - v[anode]
        if back > 5.05:
            yield "led-reversed", {"volts": back}
        elif back > LED_IN_BACKWARDS and not lit:
            yield "led-backwards", {"volts": back}

    return PartModel(
        "led", [junction], read, notes=[] if colour else ["led-colour"], alarms=alarms,
        lamps=[("", colour, junction)],
    )


def _led_group(part: PartView) -> PartModel | Unmodelled:
    """Several LEDs sharing a lead: an RGB LED (RA GA BA to K, or A to RK GK BK), a
    seven-segment digit (a to g and DP, to CC or from CA) or a row of them (a to g and DP to
    every one's own DIG1, DIG2...)."""
    row = sorted(
        (p for p in part.pins if re.fullmatch(r"DIG\d", part.names[p])),
        key=lambda p: part.names[p],
    )
    if row:
        return _digits(part, row)
    lamps: list[tuple[str, LedColour | None, Diode]] = []
    common_anode = {part.nodes[p] for p in part.pins if part.names[p] == "CA"}
    common_cathode = {part.nodes[p] for p in part.pins if part.names[p] == "CC"}
    colours: dict[str, LedColour] = {"R": "red", "G": "green", "B": "blue"}
    extra: list[Element] = []
    if len(common_anode | common_cathode) >= 1 and not (common_anode and common_cathode):
        shared = common_anode or common_cathode
        first, *others = sorted(shared)
        extra = [Resistor(first, other, 0.01) for other in others]
        for pin in part.pins:
            if part.names[pin] in SEGMENTS:
                node = part.nodes[pin]
                ends = (first, node) if common_anode else (node, first)
                lamps.append((part.names[pin], "red", led_junction(*ends, "red")))
    else:
        for pin in part.pins:
            name = part.names[pin]
            if len(name) == 2 and name[0] in colours and name[1] in "AK":
                other = node_of(part, "K" if name[1] == "A" else "A")
                if other is None:
                    return Unmodelled("pins-unnamed")
                ends = (part.nodes[pin], other) if name[1] == "A" else (other, part.nodes[pin])
                colour = colours[name[0]]
                lamps.append((name[0], colour, led_junction(*ends, colour)))
    if not lamps:
        return Unmodelled("pins-unnamed")
    return PartModel(
        "led", [*extra, *(d for _, _, d in lamps)], all_lit(lamps), lamps=lamps,
        digits=1 if common_anode or common_cathode else 0,
    )


def _numbered(part: PartView, one: str, other: str) -> list[tuple[int, int, int]]:
    """Each pair of a part that is nothing but pairs, "A1" and "K1" and up: its number and its
    two nodes. Empty for any other part."""
    at = {part.names[pin]: part.nodes[pin] for pin in part.pins}
    ways = len(part.pins) // 2
    if ways < 2 or set(at) != {f"{side}{n}" for side in (one, other) for n in range(1, ways + 1)}:
        return []
    return [(n, at[f"{one}{n}"], at[f"{other}{n}"]) for n in range(1, ways + 1)]


def _bar(part: PartView, pairs: Sequence[tuple[int, int, int]]) -> PartModel:
    """A row of LEDs in one block, joined to one another nowhere."""
    colour = led_colour(part.value) or "red"
    lamps = [(f"A{n}", colour, led_junction(anode, cathode, colour)) for n, anode, cathode in pairs]
    lit = False

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        nonlocal lit
        lit = lit or any(d.currents(v)[0] > LED_LIT_AMPS for _, _, d in lamps)
        back = max(v[cathode] - v[anode] for _, anode, cathode in pairs)
        if back > 5.05:
            yield "led-reversed", {"volts": back}
        elif back > LED_IN_BACKWARDS and not lit:
            yield "led-backwards", {"volts": back}

    return PartModel("led", [d for _, _, d in lamps], all_lit(lamps), alarms=alarms,
                     lamps=list(lamps), bar=len(lamps))


def all_lit(lamps: Sequence[tuple[str, LedColour | None, Diode]]) -> Callable[[Volts], Reading]:
    def read(v: Volts) -> Reading:
        amps = sum(max(0.0, d.currents(v)[0]) for _, _, d in lamps)
        return Reading(None, amps, "lit" if amps > LED_LIT_AMPS else "dark")

    return read


def _digits(part: PartView, row: Sequence[str]) -> PartModel | Unmodelled:
    """Digits that share their segments' pins and are lit in turn. Which way round they are is
    in the part's number alone."""
    way = re.search(r"C([AC])\d|COMMON(ANODE|CATHODE)|\d{4}([AB])[SH]", part.text)
    if way is None:
        return Unmodelled("pins-unnamed")
    # The unbranded ones are 3461AS and 3461BS: the A is a common CATHODE there.
    common_anode = way[1] == "A" or way[2] == "ANODE" or way[3] == "B"
    lamps: list[tuple[str, LedColour | None, Diode]] = []
    for pin in part.pins:
        name = part.names[pin]
        if name not in SEGMENTS:
            continue
        for number, digit in enumerate(row, 1):
            ends = (part.nodes[digit], part.nodes[pin])
            junction = led_junction(*(ends if common_anode else ends[::-1]), "red")
            lamps.append((f"{number}{name}", "red", junction))
    if not lamps:
        return Unmodelled("pins-unnamed")
    return PartModel("led", [d for _, _, d in lamps], all_lit(lamps), lamps=lamps,
                     digits=len(row))


#: A digit's segments: the seven, clockwise from the top with the middle last, and the point.
SEGMENTS = ("A", "B", "C", "D", "E", "F", "G", "DP")

#: What each set of segments is read as.
_GLYPHS = {
    frozenset(lit): glyph for glyph, lit in {
        "0": "ABCDEF", "1": "BC", "2": "ABDEG", "3": "ABCDG", "4": "BCFG", "5": "ACDFG",
        "6": "ACDEFG", "7": "ABC", "8": "ABCDEFG", "9": "ABCDFG", "A": "ABCEFG", "b": "CDEFG",
        "C": "ADEF", "c": "DEG", "d": "BCDEG", "E": "ADEFG", "F": "AEFG", "H": "BCEFG",
        "L": "DEF", "P": "ABEFG", "U": "BCDEF", "o": "CDEG", "r": "EG", "n": "CEG", "-": "G",
        "_": "D", "°": "ABFG", " ": "",
    }.items()
} | {frozenset("ABCFG"): "9"}  # with no tail, as a CD4511 writes it


def digits_shown(levels: Mapping[str, float], digits: int) -> str:
    """What somebody reads off a display whose lamps glow at ``levels``: "12.5", with a "?" for
    a digit that is no character, and nothing where all of it is dark."""
    most = max(levels.values(), default=0.0)
    if most < 0.01:
        return ""
    said = ""
    for number in range(1, digits + 1):
        front = "" if digits == 1 else str(number)
        lit = {s for s in SEGMENTS if levels.get(front + s, 0.0) > most / 3}
        said += _GLYPHS.get(frozenset(lit - {"DP"}), "?") + ("." if "DP" in lit else "")
    return said


# ---------------------------------------------------------------------------
# Transistors
# ---------------------------------------------------------------------------

#: Type -> (1 NPN / -1 PNP, gain, Darlington, collector current limit, collector-emitter
#: voltage limit, watts with no heatsink, which pin is which on the package it comes in).
_BJTS: tuple[tuple[str, tuple[int, float, bool, float, float, float, str]], ...] = (
    (r"BC546", (1, 290, False, 0.1, 65, 0.5, "CBE")),
    (r"BC54[89]", (1, 290, False, 0.1, 30, 0.5, "CBE")),
    (r"BC5(47|50)", (1, 290, False, 0.1, 45, 0.5, "CBE")),
    (r"BC556", (-1, 290, False, 0.1, 65, 0.5, "CBE")),
    (r"BC55[89]", (-1, 290, False, 0.1, 30, 0.5, "CBE")),
    (r"BC5(57|60)", (-1, 290, False, 0.1, 45, 0.5, "CBE")),
    (r"BC337", (1, 250, False, 0.8, 45, 0.625, "CBE")),
    (r"BC338", (1, 250, False, 0.8, 25, 0.625, "CBE")),
    (r"BC327", (-1, 250, False, 0.8, 45, 0.625, "CBE")),
    (r"BC328", (-1, 250, False, 0.8, 25, 0.625, "CBE")),
    (r"P2N2222A?", (1, 200, False, 0.6, 40, 0.625, "CBE")),
    (r"(PN|2N|MPS)2222A", (1, 200, False, 0.6, 40, 0.625, "EBC")),
    (r"(PN|2N|MPS)2222", (1, 200, False, 0.6, 30, 0.625, "EBC")),
    (r"(PN|2N)2907A", (-1, 200, False, 0.6, 60, 0.625, "EBC")),
    (r"(PN|2N)2907", (-1, 200, False, 0.6, 40, 0.625, "EBC")),
    (r"(2N|MPS)3904", (1, 200, False, 0.2, 40, 0.625, "EBC")),
    (r"(2N|MPS)3906", (-1, 200, False, 0.2, 40, 0.625, "EBC")),
    (r"2N5088", (1, 400, False, 0.05, 30, 0.625, "EBC")),
    (r"2N5089", (1, 400, False, 0.05, 25, 0.625, "EBC")),
    (r"SS?8050", (1, 160, False, 1.5, 25, 1.0, "EBC")),
    (r"SS?8550", (-1, 160, False, 1.5, 25, 1.0, "EBC")),
    (r"(2S|KS)?C945", (1, 200, False, 0.15, 50, 0.25, "ECB")),
    (r"(2S|KS)?C1815", (1, 200, False, 0.15, 50, 0.4, "ECB")),
    (r"(2S|KS)?A1015", (-1, 200, False, 0.15, 50, 0.4, "ECB")),
    (r"2N5551", (1, 120, False, 0.6, 160, 0.625, "EBC")),
    (r"2N5401", (-1, 120, False, 0.6, 150, 0.625, "EBC")),
    (r"BD135", (1, 100, False, 1.5, 45, 1.25, "ECB")),
    (r"BD137", (1, 100, False, 1.5, 60, 1.25, "ECB")),
    (r"BD139", (1, 100, False, 1.5, 80, 1.25, "ECB")),
    (r"BD136", (-1, 100, False, 1.5, 45, 1.25, "ECB")),
    (r"BD138", (-1, 100, False, 1.5, 60, 1.25, "ECB")),
    (r"BD140", (-1, 100, False, 1.5, 80, 1.25, "ECB")),
    (r"TIP120", (1, 1000, True, 5.0, 60, 2.0, "BCE")),
    (r"TIP121", (1, 1000, True, 5.0, 80, 2.0, "BCE")),
    (r"TIP122", (1, 1000, True, 5.0, 100, 2.0, "BCE")),
    (r"TIP125", (-1, 1000, True, 5.0, 60, 2.0, "BCE")),
    (r"TIP126", (-1, 1000, True, 5.0, 80, 2.0, "BCE")),
    (r"TIP127", (-1, 1000, True, 5.0, 100, 2.0, "BCE")),
    (r"TIP31C", (1, 50, False, 3.0, 100, 2.0, "BCE")),
    (r"TIP31B", (1, 50, False, 3.0, 80, 2.0, "BCE")),
    (r"TIP31A", (1, 50, False, 3.0, 60, 2.0, "BCE")),
    (r"TIP31", (1, 50, False, 3.0, 40, 2.0, "BCE")),
    (r"TIP32C", (-1, 50, False, 3.0, 100, 2.0, "BCE")),
    (r"TIP32B", (-1, 50, False, 3.0, 80, 2.0, "BCE")),
    (r"TIP32A", (-1, 50, False, 3.0, 60, 2.0, "BCE")),
    (r"TIP32", (-1, 50, False, 3.0, 40, 2.0, "BCE")),
    (r"TIP41C", (1, 50, False, 6.0, 100, 2.0, "BCE")),
    (r"TIP41B", (1, 50, False, 6.0, 80, 2.0, "BCE")),
    (r"TIP41A", (1, 50, False, 6.0, 60, 2.0, "BCE")),
    (r"TIP41", (1, 50, False, 6.0, 40, 2.0, "BCE")),
    (r"TIP42C", (-1, 50, False, 6.0, 100, 2.0, "BCE")),
    (r"TIP42B", (-1, 50, False, 6.0, 80, 2.0, "BCE")),
    (r"TIP42A", (-1, 50, False, 6.0, 60, 2.0, "BCE")),
    (r"TIP42", (-1, 50, False, 6.0, 40, 2.0, "BCE")),
)


def _its_own(ref: str) -> float:
    """How far this one is off the type's middle, -1 to 1: the same every time, and well apart
    for two that are numbered one after the other."""
    number = int("".join(re.findall(r"\d", ref)) or 0)
    return 2 * (number * 0.6180339887 % 1) - 1


#: How much two transistors of a type differ here in what they carry at one voltage. Real ones
#: differ by more. Were they alike to the last digit, a flasher made of two equal halves would
#: stand on its edge for good, both of its LEDs on.
_SPREAD = 0.03


def _transistor(
    c: int, b: int, e: int, sign: int, beta: float, darlington: bool, volts: float,
    inner: Callable[[], int], own: float = 0.0,
) -> list[Element]:
    # What lets go when a coil's current has nowhere else to run: the collector breaking down
    # is what a missing flyback diode does to a real one.
    # The other way it holds until the emitter gives way at about 7 V, unless it is a power
    # Darlington, which has a diode there.
    ends = (e, c) if sign > 0 else (c, e)
    other_way = (1e-18, VT) if darlington else (5e-3 * math.exp(-7 / 0.05), 0.05)
    guard = Diode(*ends, *other_way, volts * 1.3)
    if not darlington:
        return [Bjt(c, b, e, sign=sign, beta=beta, saturation=1e-14 * (1 + _SPREAD * own)), guard]
    middle = inner()
    each = math.sqrt(beta)
    return [
        Bjt(c, b, middle, sign=sign, beta=each, saturation=1e-14 * (1 + _SPREAD * own)),
        Bjt(c, middle, e, sign=sign, beta=each, saturation=1e-13),
        Resistor(middle, e, 8e3),
        guard,
    ]


def _bjt(part: PartView) -> PartModel | Unmodelled:
    notes: list[str] = []
    known = _row(_BJTS, part.text)
    if known is None:
        if part.symbol not in ("npn", "pnp"):
            return Unmodelled("unknown-part")
        known = (1 if part.symbol == "npn" else -1, 200, False, 0.5, 40, 0.5, "")
        notes.append("generic-transistor")
    sign, beta, darlington, limit, volts, watts, legs = known
    numbers = [str(legs.index(x) + 1) for x in "CBE"] if legs else ["?"]
    found = _by_name_or_number(
        part, (("C", "COLLECTOR"), ("B", "BASE"), ("E", "EMITTER")), numbers
    )
    if found is None:
        return Unmodelled("pins-unnamed")
    c, b, e = found
    elements = _transistor(c, b, e, sign, beta, darlington, volts, part.inner, _its_own(part.ref))
    breakdown = elements[-1]

    def collector(v: Volts) -> float:
        first = elements[0].currents(v)[0]
        return first + (elements[1].currents(v)[0] if darlington else 0.0)

    def read(v: Volts) -> Reading:
        amps = collector(v)
        vce = v[c] - v[e]
        state = "off"
        if abs(amps) > 1e-5:
            state = "saturated" if abs(vce) < (1.1 if darlington else 0.25) else "conducting"
        return Reading(vce, amps, state)

    # What a base stands is a part of what the collector does: a fiftieth in a Darlington.
    base_limit = max(0.05, limit * (0.02 if darlington else 0.2))

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        base = abs(elements[0].currents(v)[1])
        if base > base_limit:
            yield "base-over-current", {"amps": base}
        amps = abs(collector(v))
        if amps > limit:
            yield "over-current", {"amps": amps, "limit": limit}
        if sign * (v[b] - v[c]) > 0.5 and sign * (v[e] - v[c]) > 0.3:
            yield "transistor-backwards", {}
        if abs(breakdown.currents(v)[0]) > 1e-3 and abs(v[c] - v[e]) > volts:
            yield "breakdown", {"volts": abs(v[c] - v[e]), "limit": volts}

    return PartModel("transistor", elements, read, notes=notes, max_watts=watts, alarms=alarms)


#: Type -> (1 N / -1 P, threshold, on-resistance and the gate voltage it is given at, current
#: limit, voltage limit, watts with no heatsink, legs). The power types with an N are
#: Infineon's and the ones without it Vishay's: another chip, with other figures.
_MOSFETS: tuple[tuple[str, tuple[int, float, float, float, float, float, float, str]], ...] = (
    (r"2N7000", (1, 2.1, 1.8, 10, 0.2, 60, 0.4, "SGD")),
    (r"2N7002", (1, 2.1, 1.8, 10, 0.115, 60, 0.2, "GSD")),
    (r"BS170", (1, 2.1, 1.8, 10, 0.5, 60, 0.83, "DGS")),
    (r"IRLZ44N", (1, 1.6, 0.025, 5, 47, 55, 2.0, "GDS")),
    (r"IRLZ44", (1, 1.6, 0.028, 5, 50, 60, 2.0, "GDS")),
    (r"IRLZ34N", (1, 1.6, 0.046, 5, 30, 55, 2.0, "GDS")),
    (r"IRLZ34", (1, 1.6, 0.05, 5, 30, 60, 2.0, "GDS")),
    (r"IRL540N", (1, 1.6, 0.053, 5, 36, 100, 2.0, "GDS")),
    (r"IRL540", (1, 1.6, 0.077, 5, 28, 100, 2.0, "GDS")),
    (r"IRFZ44N", (1, 3.0, 0.0175, 10, 49, 55, 2.0, "GDS")),
    (r"IRFZ44", (1, 3.0, 0.028, 10, 50, 60, 2.0, "GDS")),
    (r"IRF540N", (1, 3.0, 0.044, 10, 33, 100, 2.0, "GDS")),
    (r"IRF540", (1, 3.0, 0.077, 10, 28, 100, 2.0, "GDS")),
    (r"IRF520N", (1, 3.0, 0.2, 10, 9.7, 100, 2.0, "GDS")),
    (r"IRF520", (1, 3.0, 0.27, 10, 9.2, 100, 2.0, "GDS")),
    (r"IRF530N", (1, 3.0, 0.09, 10, 17, 100, 2.0, "GDS")),
    (r"IRF530", (1, 3.0, 0.16, 10, 14, 100, 2.0, "GDS")),
    (r"IRF3205", (1, 3.0, 0.008, 10, 110, 55, 2.0, "GDS")),
    (r"IRF9540N", (-1, 3.0, 0.117, 10, 23, 100, 2.0, "GDS")),
    (r"IRF9540", (-1, 3.0, 0.2, 10, 19, 100, 2.0, "GDS")),
    (r"IRF4905", (-1, 3.0, 0.02, 10, 74, 55, 2.0, "GDS")),
    (r"IRF9Z34N", (-1, 3.0, 0.1, 10, 19, 55, 2.0, "GDS")),
    (r"IRF9Z34", (-1, 3.0, 0.14, 10, 18, 60, 2.0, "GDS")),
)


def _gate_limit(text: str) -> float:
    """What the gate stands: 20 V for most, less for the logic-level ones made to turn on at
    5 V. International Rectifier's say 16 V and Vishay's, which have no N, 10 V."""
    if re.match(r"IRLML2502", text):
        return 12.0
    if re.match(r"IRL(Z\d\d|\d+)", text):
        return 10.0 if re.match(r"IRL(Z\d\d|[5-9]\d\d)(?![\dN])", text) else 16.0
    return 20.0


def _mosfet(part: PartView) -> PartModel | Unmodelled:
    notes: list[str] = []
    known = _row(_MOSFETS, part.text)
    if known is None:
        if part.symbol not in ("nmos", "pmos"):
            return Unmodelled("unknown-part")
        known = (1 if part.symbol == "nmos" else -1, 3.0, 0.1, 10, 10, 55, 0.5, "")
        notes.append("generic-transistor")
    sign, threshold, ohms, at, limit, volts, watts, legs = known
    numbers = [str(legs.index(x) + 1) for x in "DGS"] if legs else ["?"]
    found = _by_name_or_number(part, (("D", "DRAIN"), ("G", "GATE"), ("S", "SOURCE")), numbers)
    if found is None:
        return Unmodelled("pins-unnamed")
    d, g, s = found
    gate_limit = _gate_limit(part.text)
    channel = Mosfet(d, g, s, sign=sign, threshold=threshold, k=1 / (ohms * (at - threshold)))
    ends = (s, d) if sign > 0 else (d, s)
    body = Diode(*ends, 1e-11, 1.2 * VT, volts * 1.1)

    def drain(v: Volts) -> float:
        return channel.currents(v)[0] + body.currents(v)[1 if sign > 0 else 0]

    def read(v: Volts) -> Reading:
        amps = drain(v)
        vds = v[d] - v[s]
        driven = sign * (v[g] - v[s]) > threshold
        state = "off"
        if abs(amps) > 1e-5:
            state = "saturated" if driven and abs(vds) < 0.5 else "conducting"
        elif driven:
            state = "saturated"
        return Reading(vds, amps, state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        amps = abs(drain(v))
        if amps > limit:
            yield "over-current", {"amps": amps, "limit": limit}
        if abs(v[g] - v[s]) > gate_limit:
            yield "gate-overvoltage", {"volts": abs(v[g] - v[s]), "limit": gate_limit}
        if body.currents(v)[0] > 1e-3 and sign * (v[s] - v[d]) > 0.4:
            yield "mosfet-backwards", {}
        if body.currents(v)[0] < -1e-3:
            yield "breakdown", {"volts": abs(v[d] - v[s]), "limit": volts}

    gate = pin_of(part, "G", "GATE") or numbers[1]
    return PartModel(
        "mosfet", [channel, body], read, notes=notes, max_watts=watts, alarms=alarms,
        inputs=[(gate, g)],
    )


#: Type -> (what it carries with its gate on its source, and the gate voltage that shuts it, both of a
#: middling one; gate voltage limit, gate current limit, watts, legs). The sheets give a wide span:
#: 1 to 5 mA and -0.5 to -6 V for a 2N5457. Drain and source are the same thing in all of them.
_JFETS: tuple[tuple[str, tuple[float, float, float, float, float, str]], ...] = (
    (r"(MMBF)?J201", (0.5e-3, -0.7, 40, 0.05, 0.625, "DSG")),
    (r"(2N|MMBF)5457", (3e-3, -2.4, 25, 0.01, 0.31, "DSG")),
    (r"(2N|MMBF)5458", (6e-3, -4.0, 25, 0.01, 0.31, "DSG")),
    (r"(2N|MMBF)5459", (9e-3, -5.8, 25, 0.01, 0.31, "DSG")),
    (r"MPF102", (8e-3, -3.5, 25, 0.01, 0.35, "DSG")),
    (r"2N3819", (10e-3, -3.0, 25, 0.01, 0.35, "SGD")),
    (r"(MMBF)?J111", (100e-3, -5.0, 35, 0.05, 0.625, "DSG")),
    (r"(MMBF)?J112", (40e-3, -3.0, 35, 0.05, 0.625, "DSG")),
    (r"(MMBF)?J113", (12e-3, -1.6, 35, 0.05, 0.625, "DSG")),
)


def _jfet(part: PartView) -> PartModel | Unmodelled:
    """An N-channel JFET: open with its gate on its source, and shut by a gate below it. The square
    law of a :class:`Mosfet` with a threshold under nought, and the gate's two junctions."""
    notes = ["jfet-spread"]
    known = _row(_JFETS, part.text)
    if known is None:
        if part.symbol != "njf":
            return Unmodelled("unknown-part")
        known = (3e-3, -2.4, 25, 0.01, 0.31, "")
        notes = ["generic-transistor"]
    full, shut, gate_volts, gate_amps, watts, legs = known
    numbers = [str(legs.index(x) + 1) for x in "DGS"] if legs else ["?"]
    found = _by_name_or_number(part, (("D", "DRAIN"), ("G", "GATE"), ("S", "SOURCE")), numbers)
    if found is None:
        return Unmodelled("pins-unnamed")
    d, g, s = found
    channel = Mosfet(d, g, s, sign=1, threshold=shut, k=2 * full / shut**2)
    junctions = [Diode(g, end, 1e-14, VT, gate_volts * 1.2) for end in (d, s)]

    def drain(v: Volts) -> float:
        return channel.currents(v)[0] - junctions[0].currents(v)[0]

    def read(v: Volts) -> Reading:
        amps = drain(v)
        return Reading(v[d] - v[s], amps, "conducting" if abs(amps) > 1e-6 else "off")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        amps = sum(junction.currents(v)[0] for junction in junctions)
        if amps > gate_amps:
            yield "over-current", {"amps": amps, "limit": gate_amps}
        across = max(v[d], v[s]) - v[g]
        if amps < -1e-3 and across > gate_volts:
            yield "breakdown", {"volts": across, "limit": gate_volts}

    gate = pin_of(part, "G", "GATE") or numbers[1]
    return PartModel("jfet", [channel, *junctions], read, notes=notes, max_watts=watts,
                     alarms=alarms, inputs=[(gate, g)])


# ---------------------------------------------------------------------------
# Regulators and references
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Regulator:
    #: Output against the common pin; negative for a negative regulator.
    volts: float
    dropout: float
    limit: float
    #: What its common pin gives back: a 7805's own running current, an LM317's 50 uA.
    quiescent: float
    legs: str  # I, C (ground or adjust), O, in pin order
    max_in: float
    adjustable: bool = False


def _regulator_type(text: str, package: str) -> _Regulator | None:
    """The figures are the datasheets'. Where makers differ and the value names none, the
    input limit is the lowest any of them gives: a 7905 stands 35 V from onsemi and 25 from TI."""
    small = package == "to92"
    if match := re.match(r"(?:[A-Z]{1,3})?78([LM]?)(\d\d)", text):
        light, out = match[1] == "L", int(match[2])
        return _Regulator(out, 1.7 if light else 2.0,
                          0.1 if light else 0.5 if match[1] == "M" else 1.5, 0.004,
                          "OCI" if light and small else "ICO",
                          40 if out == 24 else 30 if light and out < 12 else 35)
    if match := re.match(r"(?:[A-Z]{1,3})?79([LM]?)(\d\d)", text):
        light, out = match[1] == "L", int(match[2])
        most = 30 if light else 25 if re.match(r"(LM)?79\d", text) else 35
        return _Regulator(-out, 1.7, 0.1 if light else 0.5 if match[1] == "M" else 1.5, 0.003,
                          "CIO", most if out < 12 else 35)
    if match := re.match(r"LM[123]([13])7(?!\d)([LM]?)", text):
        amps = {"L": 0.1, "M": 0.5}.get(match[2], 1.5)
        if match[1] == "1":
            return _Regulator(1.25, 1.7, amps, 5e-5, "COI", 40, True)
        # The small one in a TO-92 has its legs as the LM317 does.
        return _Regulator(-1.25, 1.7, amps, 5e-5, "COI" if match[2] == "L" and small else "CIO",
                          40, True)
    if match := re.match(r"(?:LD|AMS|LM|NCP|AZ|TLV)?1117(?:V|T|S)?(33|50|18|25|3\.3|5\.0|1\.8|2\.5)", text):
        volts = float(match[1]) if "." in match[1] else int(match[1]) / 10
        return _Regulator(volts, 1.1, 0.8, 0.005, "COI", 15)
    if match := re.match(r"LM2940[A-Z]{0,3}?(5|8|9|10|12|15)(\.0)?(?!\d)", text):
        return _Regulator(int(match[1]), 0.5, 1.9, 0.01, "ICO", 26)
    if match := re.match(r"MCP1700(?:33|3302|3\.3)", text):
        return _Regulator(3.3, 0.18, 0.25, 2e-6, "CIO", 6)
    if match := re.match(r"HT75(33|50)", text):
        return _Regulator(int(match[1]) / 10, 0.2, 0.1, 3e-6, "CIO", 24)
    if match := re.match(r"MCP1702(33|50)", text):
        volts = int(match[1]) / 10
        return _Regulator(volts, 0.33 if volts == 5 else 0.525, 0.25, 2e-6, "CIO", 13.2)
    if match := re.match(r"HT73(33|50)", text):
        return _Regulator(int(match[1]) / 10, 0.2, 0.25, 4e-6, "CIO", 12)
    return None


def linear_regulator(value: str, package: str) -> tuple[float, float] | None:
    """The most a linear regulator gives and what it keeps for itself, in amperes, by its value and
    its body; None for a type that is not known, and for a converter that switches."""
    kind = _regulator_type(re.sub(r"[\s\-_]+", "", value.upper()), package)
    return None if kind is None else (kind.limit, kind.quiescent)


def linear_dropout(value: str, package: str) -> float | None:
    """How far over its output a linear regulator's input has to stay, in volts; None as above."""
    kind = _regulator_type(re.sub(r"[\s\-_]+", "", value.upper()), package)
    return None if kind is None else kind.dropout


def _regulator(part: PartView) -> PartModel | Unmodelled:
    kind = _regulator_type(part.text, part.footprint.body.archetype)
    if kind is None:
        return Unmodelled("unknown-part")
    common = ("ADJ", "ADJ/GND", "GND", "COM", "GND/ADJ")
    found = _by_name_or_number(
        part,
        (("IN", "VIN", "VI", "INPUT"), common, ("OUT", "VOUT", "VO", "OUTPUT")),
        [str(kind.legs.index(x) + 1) for x in "ICO"],
    )
    if found is None:
        return Unmodelled("pins-unnamed")
    source, com, out = found
    sign = 1 if kind.volts > 0 else -1
    nominal = abs(kind.volts)
    width = 2e-3
    strength = 10.0

    def law(at: Volts) -> Sequence[float]:
        vin = sign * (at[0] - at[1])
        vout = sign * (at[2] - at[1])
        wanted = nominal - _ramp(nominal - (vin - kind.dropout), 0.01)
        amps = strength * _ramp(wanted - vout, width)
        amps = kind.limit * math.tanh(amps / kind.limit)
        idle = kind.quiescent * math.tanh(max(vin, 0.0) / 2)
        return (sign * (amps + idle), -sign * idle, -sign * amps)

    element = Behaviour((source, com, out), law)

    def dropped(v: Volts) -> bool:
        vin = sign * (v[source] - v[com])
        return vin > 0.7 and sign * (v[out] - v[com]) < nominal * 0.96

    def read(v: Volts) -> Reading:
        amps = -element.currents(v)[2]
        vin = sign * (v[source] - v[com])
        state = "unpowered" if vin < 0.7 else "dropping-out" if dropped(v) else "regulating"
        return Reading(v[out], amps, state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        vin = sign * (v[source] - v[com])
        amps = abs(element.currents(v)[2])
        if amps > kind.limit * 0.98:
            yield "regulator-limit", {"amps": amps, "limit": kind.limit}
        elif dropped(v) and vin < nominal + kind.dropout:
            # An adjustable one is short of the output its two resistors ask for, which is
            # its reference times what they divide the output by.
            across = v[out] - v[com]
            wanted = kind.volts * (v[out] / across if abs(across) > 0.05 else 1.0)
            short = {"volts": abs(v[source]), "limit": abs(wanted) + kind.dropout}
            if kind.adjustable:
                yield "regulator-set-high", {**short, "output": abs(wanted)}
            else:
                yield "regulator-dropout", short
        elif (
            vin < nominal + 0.5 and not kind.adjustable
            and sign * (v[out] - v[com]) > max(nominal * 1.1, vin + 0.7)
        ):
            # On its output is more than it makes, and its input has too little to make it from.
            yield "regulator-backwards", {}
        elif vin > nominal and sign * (v[out] - v[com]) > nominal * 1.1:
            across = v[out] - v[com]
            yield "regulator-pushed", {"volts": abs(v[out]),
                                       "limit": abs(kind.volts * v[out] / across)}
        if vin > kind.max_in:
            yield "over-voltage", {"volts": vin, "limit": kind.max_in}
        elif vin < -0.7 and not kind.adjustable:
            # An adjustable one's own common is held up by its output while its input drops.
            yield "supply-reversed", {"volts": -vin}

    package = part.footprint.body.archetype
    return PartModel(
        "regulator", [element], read,
        max_watts=2.0 if package == "to220" else 0.6,
        alarms=alarms, drives=(out,),
        wants_volts=sign * (12.0 if kind.adjustable else max(nominal + 4.0, 5.0)),
        power=(source, com),
    )


#: The most a part that is not simulated takes on its supply pin, by its catalogue id: the top
#: of the operating range in its chip's datasheet (Nordic nRF24L01+, Espressif ESP8266EX, NXP
#: MFRC522, Bosch BMP280 and BME280, Analog Devices AD8232 and DS18B20, Aosong DHT11 and DHT22,
#: the HC-SR04's manual, Hitachi HD44780U, Maxim MAX7219). None of these boards has a regulator.
SUPPLY_LIMITS: dict[str, float] = {
    "nrf24l01": 3.6, "esp-01": 3.6, "rc522-module": 3.6, "gy-bmp280": 3.6,
    "gy-bme280-3v3": 3.6, "sparkfun-ad8232": 3.5,
}

_THREE_VOLTS = re.compile(r"\+?3(V3|[.,]3V)")


def supply_limits(known: str, names: dict[str, str]) -> list[tuple[str, float]]:
    """The supply pins of a part that is not simulated, each with the most it takes: infinity
    where nothing here knows. A pin called 3V3 says it itself, whatever board it is on."""
    most = SUPPLY_LIMITS.get(known, math.inf)
    return [
        (number, min(most, 3.6) if _THREE_VOLTS.fullmatch(name) else most)
        for number, name in names.items() if is_supply_name(name)
    ]


def onboard_regulator(part: PartView) -> PartModel:
    """The regulator soldered to a microcontroller board, whose legs nobody sees."""
    made = _regulator(part)
    assert isinstance(made, PartModel)
    return made


def _tl431(part: PartView) -> PartModel | Unmodelled:
    found = _by_name_or_number(part, (("REF",), ("A", "ANODE"), ("K", "C", "CATHODE")), "123")
    if found is None:
        return Unmodelled("pins-unnamed")
    ref, anode, cathode = found

    def law(at: Volts) -> Sequence[float]:
        over = at[0] - at[1] - 2.495
        head = at[2] - at[1]
        amps = 0.15 * math.tanh(5.0 * _ramp(over, 1e-3) / 0.15) * math.tanh(max(head, 0.0))
        return (0.0, -amps, amps)

    element = Behaviour((ref, anode, cathode), law)

    def read(v: Volts) -> Reading:
        amps = element.currents(v)[2]
        return Reading(v[cathode] - v[anode], amps, "conducting" if amps > 1e-4 else "off")

    return PartModel("reference", [element], read, max_watts=0.7)


def _charge_pump(part: PartView) -> PartModel | Unmodelled:
    """ICL7660 and its like: as far under ground as its supply is over it, by carrying a capacitor to
    and fro ten thousand times a second. What comes of that is drawn, and not each trip: 55 ohms at
    5 V, more on a lower supply, and falling away past some 50 mA, as in the LMC7660's sheet. An
    LT1054 loses 0.35 V at 10 mA and 1.1 V at 100, on any supply from 3.5 V."""
    strong = part.text.startswith("LT1054")
    names = (("V+", "VCC"), ("GND",), ("VOUT",), ("CAP+",), ("CAP-",))
    nodes = [node for name in names if (node := node_of(part, *name)) is not None]
    if len(nodes) < len(names):
        return Unmodelled("pins-unnamed")
    plus, gnd, out, top, bottom = nodes
    pumps = not {top, bottom} & part.open_nodes and top != bottom

    def law(at: Volts) -> Sequence[float]:
        volts = max(at[0] - at[1], 0.05)
        if strong:
            wakes = 0.5 + 0.5 * math.tanh((volts - 3.2) * 10)
            short = _ramp(at[2] - (at[1] - volts + 0.27), 1e-3)
            taken = 0.2 * math.tanh(short / 8.3 / 0.2) * wakes
            idle = 2.5e-3 * wakes
            return (taken + idle, -2 * taken - idle, taken) if pumps else (idle, -idle, 0.0)
        most = 0.011 * volts
        # How far the output has come up from where it would stand with nothing on it.
        short = _ramp(at[2] - (at[1] - volts), 1e-3)
        taken = most * math.tanh(short * volts / 275.0 / most) * (0.5 + 0.5 * math.tanh((volts - 1.3) * 10))
        idle = 1.2e-4 * math.tanh(volts)
        return (taken + idle, -2 * taken - idle, taken) if pumps else (idle, -idle, 0.0)

    element = Behaviour((plus, gnd, out), law)
    # The capacitor stands at the supply while it is carried, its plus on CAP+.
    elements: list[Element] = [element, Resistor(plus, top, 1e3), Resistor(bottom, gnd, 1e3)]
    low = node_of(part, "LV")
    limit = 15.0 if strong else 12.0 if re.match(r"L?TC1044", part.text) else 10.0
    least = 3.2 if strong else 1.4

    def read(v: Volts) -> Reading:
        return Reading(v[out] - v[gnd], element.currents(v)[2], "" if v[plus] - v[gnd] > least else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        volts = v[plus] - v[gnd]
        yield from supply_alarms(volts, True, limit)
        if low == gnd and volts > 3.6:
            yield "pump-lv-grounded", {"volts": volts, "limit": 3.5}
        if not pumps and volts > least:
            yield "pump-cap-missing", {}

    return PartModel("regulator", elements, read, notes=["charge-pump"], max_watts=1.4, alarms=alarms,
                     drives=(out,) if pumps else (), wants_volts=5.0, power=(plus, gnd))


# ---------------------------------------------------------------------------
# Chips with a state
# ---------------------------------------------------------------------------


class Powered(Discrete):
    """A chip between two supply pins: outputs are switches to one rail or the other, inputs
    draw nothing, and below its lowest supply it does nothing at all."""

    #: (alive, input levels, memory, listening). What the outputs are follows from the second and the
    #: third. It does not listen in the first step it is alive, when every chip's outputs come up, so
    #: that the first level of the one is no edge to the next.
    state: tuple[bool, tuple[bool, ...], Any, bool]

    def __init__(
        self,
        vdd: int,
        vss: int,
        inputs: Sequence[int],
        outputs: Sequence[int],
        *,
        logic: Callable[[Any, tuple[bool, ...]], Hashable],
        drive: Callable[[Any, tuple[bool, ...]], Sequence[bool | None]],
        memory: Any,
        lowest: float,
        ohms: Callable[[float], float],
        levels: tuple[float, float] = (0.48, 0.52),
        fixed_levels: tuple[float, float] | None = None,
        high: tuple[float, float] | None = None,
    ) -> None:
        self.nodes = (vdd, vss, *inputs, *outputs)
        #: How far under the supply an output that is high stays, and its ohms, where they are its own.
        self._high = high
        self._in = tuple(inputs)
        self._out = tuple(outputs)
        self._vdd = vdd
        self._vss = vss
        self._logic = logic
        self._drive = drive
        self._reset = memory
        self._lowest = lowest
        self._ohms = ohms
        self._levels = levels
        self._fixed = fixed_levels
        self._g = 1 / ohms(5.0)
        quiet = tuple(False for _ in inputs)
        self.state = (False, quiet, memory, False)

    def _thresholds(self, v: Volts) -> tuple[float, float]:
        low = v[self._vss]
        if self._fixed is not None:
            return low + self._fixed[0], low + self._fixed[1]
        span = v[self._vdd] - low
        return low + self._levels[0] * span, low + self._levels[1] * span

    def next_state(self, v: Volts) -> Hashable:
        alive, levels, memory, _ = self.state
        span = v[self._vdd] - v[self._vss]
        if span < (self._lowest * 0.85 if alive else self._lowest):
            return (False, tuple(False for _ in levels), self._reset, False)
        falls, rises = self._thresholds(v)
        now = tuple(
            v[node] > (falls if was else rises) for node, was in zip(self._in, levels, strict=True)
        )
        return (True, now, self._logic(memory, now) if alive else memory, alive)

    def margins(self, v: Volts) -> Sequence[float]:
        falls, rises = self._thresholds(v)
        span = v[self._vdd] - v[self._vss]
        alive, levels, _, _ = self.state
        out = [span - (self._lowest * 0.85 if alive else self._lowest)]
        for node, was in zip(self._in, levels, strict=True):
            out.append(v[node] - (falls if was else rises))
        return out

    def accepted(self, v: Volts) -> None:
        self._g = 1 / self._ohms(max(v[self._vdd] - v[self._vss], 1.0))

    def outputs(self) -> Sequence[bool | None]:
        alive, levels, memory, _ = self.state
        return self._drive(memory, levels) if alive else [None] * len(self._out)

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        count = len(self.nodes)
        first = 2 + len(self._in)
        s = self._s
        for k, level in enumerate(self.outputs()):
            if level is None:
                continue
            i = first + k
            rail = 0 if level else 1
            g = self._g
            if level and self._high is not None:
                drop, ohms = self._high
                g = 1 / ohms
                b[self.nodes[rail]] += g * drop
                b[self.nodes[i]] -= g * drop
            a[s[i * count + i]] += g
            a[s[rail * count + rail]] += g
            a[s[i * count + rail]] -= g
            a[s[rail * count + i]] -= g

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * len(self.nodes)
        first = 2 + len(self._in)
        for k, level in enumerate(self.outputs()):
            if level is None:
                continue
            rail = 0 if level else 1
            i = self._g * (v[self._out[k]] - v[self.nodes[rail]])
            if level and self._high is not None:
                i = (v[self._out[k]] - v[self.nodes[rail]] + self._high[0]) / self._high[1]
            out[first + k] += i
            out[rail] -= i
        return tuple(out)


class Timer555(Discrete):
    """A 555 by its insides: a divider, two comparators, a flip-flop, an output and a
    discharge transistor. The state is (alive, output high)."""

    state: tuple[bool, bool]

    def __init__(self, nodes: Sequence[int], *, cmos: bool) -> None:
        #: gnd, trig, out, reset, ctrl, thr, dis, vcc
        self.nodes = tuple(nodes)
        self.state = (False, False)
        self._lowest = 2.0 if cmos else 4.0
        # A bipolar 555's high is two junctions under its supply; a CMOS one's is not.
        self._high_drop = 0.0 if cmos else 1.2
        self._high_g = 1 / (60.0 if cmos else 6.0)
        self._low_g = 1 / (30.0 if cmos else 10.0)
        self._dis_g = 1 / (40.0 if cmos else 15.0)
        self._divider = 1e5 if cmos else 5e3

    def _levels(self, v: Volts) -> tuple[float, float, float, float]:
        """How far the supply, reset, trigger and threshold are past their marks."""
        gnd, trig, _out, reset, ctrl, thr, _dis, vcc = (v[n] for n in self.nodes)
        lowest = self._lowest * (0.85 if self.state[0] else 1.0)
        return (vcc - gnd - lowest, reset - gnd - 0.7, (ctrl - gnd) / 2 - (trig - gnd), thr - ctrl)

    def next_state(self, v: Volts) -> Hashable:
        power, reset, trigger, threshold = self._levels(v)
        if power <= 0:
            return (False, False)
        high = self.state[1]
        if reset <= 0:
            high = False
        elif trigger > 0:
            high = True
        elif threshold > 0:
            high = False
        return (True, high)

    def margins(self, v: Volts) -> Sequence[float]:
        return self._levels(v)

    def _links(self) -> list[tuple[int, int, float, float]]:
        """(node, node, conductance, voltage in series): a current from the first to the
        second of g x (difference - voltage). Indices into ``nodes``."""
        r = 1 / self._divider
        links = [(7, 4, r, 0.0), (4, 0, r / 2, 0.0), (7, 3, 1e-5, 0.0)]
        alive, high = self.state
        if alive and high:
            links.append((7, 2, self._high_g, self._high_drop))
        elif alive:
            links.append((2, 0, self._low_g, 0.0))
            links.append((6, 0, self._dis_g, 0.0))
        return links

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        s = self._s
        for i, j, g, volts in self._links():
            a[s[i * 8 + i]] += g
            a[s[j * 8 + j]] += g
            a[s[i * 8 + j]] -= g
            a[s[j * 8 + i]] -= g
            b[self.nodes[i]] += g * volts
            b[self.nodes[j]] -= g * volts

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * 8
        for i, j, g, volts in self._links():
            amps = g * (v[self.nodes[i]] - v[self.nodes[j]] - volts)
            out[i] += amps
            out[j] -= amps
        return tuple(out)


#: What a 555's leads are called, in the order ``Timer555`` takes them, and the datasheet's numbers.
_TIMER_LEADS = (
    ("GND", "VSS"), ("TRIG", "TRI", "TR"), ("OUT", "OUTPUT", "Q"), ("RESET", "RST", "R"),
    ("CTRL", "CV", "CONT", "CONTROL"), ("THR", "THRES", "THRESH"), ("DIS", "DISCH", "DISCHARGE"),
    ("VCC", "V+", "VDD"))


def _timer(part: PartView) -> PartModel | Unmodelled:
    """A 555, or the two of a 556, which share their supply. One of those that is not used is let be."""
    two = "556" in part.text
    halves: list[list[int]] = []
    leads: list[list[tuple[str, int]]] = []
    for front, numbers in (("1", ("7", "6", "5", "4", "3", "2", "1", "14")),
                           ("2", ("7", "8", "9", "10", "11", "12", "13", "14"))) if two else (("", "12345678"),):
        nodes = _by_name_or_number(part, [
            names if names[0] in ("GND", "VCC") else tuple(front + name for name in names)
            for names in _TIMER_LEADS
        ], numbers)
        if nodes is None:
            return Unmodelled("pins-unnamed")
        halves.append(nodes)
        leads.append([
            (pin_of(part, *(front + name for name in _TIMER_LEADS[at])) or numbers[at], nodes[at])
            for at in (1, 5)
        ])
    cmos = re.search(r"(TLC|LMC|ICM|TS|C?7)(7?55[56])", part.text) is not None
    chips = [Timer555(nodes, cmos=cmos) for nodes in halves]
    gnd, vcc = halves[0][0], halves[0][7]
    used = [k for k, nodes in enumerate(halves) if not {nodes[2], nodes[6]} <= part.open_nodes] or [0]
    # What the datasheets recommend, not the 18 V both are destroyed past.
    limit = 15.0 if cmos else 16.0
    first = chips[used[0]]

    def read(v: Volts) -> Reading:
        alive, high = first.state
        amps = -first.currents(v)[2]
        return Reading(v[first.nodes[2]] - v[gnd], amps, "unpowered" if not alive else "high" if high else "low")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vcc] - v[gnd], first.state[0], limit)
        amps = max(abs(chip.currents(v)[2]) for chip in chips)
        if amps > 0.2:
            yield "over-current", {"amps": amps, "limit": 0.2}

    return PartModel("timer", [*chips], read, max_watts=0.6, alarms=alarms,
                     inputs=[lead for k in used for lead in leads[k]],
                     power=(vcc, gnd))


def supply_alarms(volts: float, _alive: bool, most: float) -> Iterator[Alarm]:
    if volts > most:
        yield "over-voltage", {"volts": volts, "limit": most}
    elif volts < -0.7:
        yield "supply-reversed", {"volts": -volts}


#: How strong an output of each family is and what it takes: its lowest supply and its highest, the
#: ohms of an output at that supply, and the amps one may carry, where a sheet says so.
_FAMILIES: Mapping[str, tuple[float, float, Callable[[float], float], float | None]] = {
    # A 4000-series output is a few hundred ohms, and fewer the higher its supply.
    "4000": (3.0, 18.0, lambda volts: 2200.0 / max(volts, 3.0), None),
    "HC": (2.0, 6.0, lambda _volts: 45.0, 0.035),
    "LS": (4.0, 5.5, lambda _volts: 15.0, 0.024),
}


def _digital(part: PartView) -> PartModel | Unmodelled:
    for pattern, make in DIGITAL:
        if re.match(pattern + r"(?!\d)", part.text):
            chip = make()
            break
    else:
        return Unmodelled("unknown-part")
    family = "4000" if "74" not in part.text[:4] else "LS" if re.search(r"74(LS)?47", part.text) else "HC"
    lowest, most, ohms, limit = _FAMILIES[family]
    if chip.high is not None:
        limit = 0.025
    vdd = node_of(part, "VCC", "VDD", "V+")
    vss = node_of(part, "GND", "VSS", "V-")

    def lead(name: str) -> str | None:
        return pin_of(part, name) if not name.isdigit() else name if name in part.nodes else None

    inputs = [lead(name) for name in chip.inputs]
    outputs = [lead(name) for name in chip.outputs]
    if vdd is None or vss is None or None in inputs or None in outputs:
        return Unmodelled("pins-unnamed")
    input_nodes = [part.nodes[p] for p in inputs if p is not None]
    output_nodes = [part.nodes[p] for p in outputs if p is not None]
    ttl = family == "LS" or re.search(r"74(HCT|ACT)", part.text) is not None
    element = Powered(
        vdd, vss, input_nodes, output_nodes,
        logic=chip.logic, drive=chip.drive, memory=chip.memory, lowest=lowest, ohms=ohms,
        levels=(0.36, 0.58) if chip.schmitt else (0.48, 0.52),
        fixed_levels=(1.35, 1.45) if ttl else None, high=chip.high,
    )
    elements: list[Element] = [element]
    elements += [Resistor(vdd, node, 2e4)
                 for node, name in zip(input_nodes, chip.inputs, strict=True) if name in chip.pulled]
    if family == "LS":
        elements.append(Resistor(vdd, vss, 700))

    def read(v: Volts) -> Reading:
        return Reading(v[vdd] - v[vss], None, "" if element.state[0] else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vdd] - v[vss], element.state[0], most)
        if limit is not None:
            first = 2 + len(input_nodes)
            amps = max(abs(i) for i in element.currents(v)[first:])
            if amps > limit:
                yield "over-current", {"amps": amps, "limit": limit}

    return PartModel(
        "logic", elements, read, max_watts=0.5, alarms=alarms,
        inputs=[
            (p, part.nodes[p]) for p, name in zip(inputs, chip.inputs, strict=True)
            if p is not None and name not in chip.both_ways + chip.pulled
        ],
        notes=["starts-cleared"] if chip.memory != 0 else [], power=(vdd, vss),
    )


# ---------------------------------------------------------------------------
# Op-amps and comparators
# ---------------------------------------------------------------------------

#: Type -> (bandwidth, slew V/s, how far short of its top and bottom rail the output stops,
#: output current limit, supply limit).
_OPAMPS: tuple[tuple[str, tuple[float, float, float, float, float, float]], ...] = (
    (r"LM(358|324|2904|2902)B", (1e6, 5e5, 1.4, 0.02, 0.03, 40)),
    (r"LM290[24](?!V)", (1e6, 5e5, 1.4, 0.02, 0.03, 26)),
    (r"LM(358|324|2904|2902|158|258|224|124)", (1e6, 5e5, 1.4, 0.02, 0.03, 32)),
    (r"TL06[124]", (1e6, 3.5e6, 1.5, 1.5, 0.02, 36)),
    (r"TL0[78][124]", (3e6, 1.3e7, 1.5, 1.5, 0.03, 36)),
    (r"(NE|SA|LM)?5532", (1e7, 9e6, 1.5, 1.5, 0.038, 36)),
    (r"(LM|UA|µA|MC1)?741", (1e6, 5e5, 1.5, 1.5, 0.025, 36)),
    (r"LM833", (9e6, 7e6, 1.5, 1.5, 0.03, 36)),
    (r"(RC|JRC|NJM|MC)?4558", (4e6, 2.2e6, 1.5, 1.5, 0.03, 36)),
    (r"MCP60(01|02|04)", (1e6, 6e5, 0.03, 0.03, 0.02, 6)),
    (r"MCP62(01|02|04)", (2e6, 1.1e6, 0.03, 0.03, 0.02, 6)),
    (r"LM(393|339|2903|2901|193|293|139|239)", (0, 0, 0, 0, 0.016, 36)),
    (r"LM[123]11(?!\d)", (0, 0, 0, 0, 0.05, 36)),
)


def _amplifier(part: PartView) -> PartModel | Unmodelled:
    known = _row(_OPAMPS, part.text)
    if known is None:
        return Unmodelled("unknown-part")
    bandwidth, slew, top, bottom, limit, most = known
    vcc = node_of(part, "VCC", "V+", "VS+", "VDD", "VS")
    vee = node_of(part, "GND", "V-", "VS-", "VSS", "VEE")
    channels: list[tuple[str, int, int, int]] = []
    inputs: list[tuple[str, int]] = []
    outputs: list[tuple[str, int]] = []
    for k in ("", "1", "2", "3", "4"):
        out = pin_of(part, f"OUT{k}") or (pin_of(part, "COL") if not k else None)
        plus = pin_of(part, f"IN{k}+", f"+IN{k}")
        minus = pin_of(part, f"IN{k}-", f"-IN{k}")
        if out is not None and plus is not None and minus is not None:
            channels.append((k, part.nodes[plus], part.nodes[minus], part.nodes[out]))
            # An unused half with everything open is common, and is only untidy.
            if part.nodes[out] not in part.open_nodes:
                inputs += [(plus, part.nodes[plus]), (minus, part.nodes[minus])]
                outputs.append((out, part.nodes[out]))
    if vcc is None or vee is None or not channels:
        return Unmodelled("pins-unnamed")
    comparator = bandwidth == 0
    elements: list[Element] = []
    for _k, plus_node, minus_node, out_node in channels:
        if comparator:
            # An LM311 has the far end of its output transistor on a pin of its own.
            low = node_of(part, "EMIT")
            elements.append(_Comparator(
                plus_node, minus_node, out_node, vcc, vee, vee if low is None else low
            ))
        else:
            elements += _op_amp(plus_node, minus_node, out_node, vcc, vee, part.inner(),
                                bandwidth, slew, top, bottom, limit)

    def read(v: Volts) -> Reading:
        if v[vcc] - v[vee] < 2.0:
            return Reading(None, None, "unpowered")
        return Reading(v[channels[0][3]], None, "")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vcc] - v[vee], True, most)

    return PartModel("comparator" if comparator else "opamp", elements, read, max_watts=0.6,
                     alarms=alarms, inputs=inputs, power=(vcc, vee), pulls=outputs if comparator else [])


def _op_amp(
    plus: int, minus: int, out: int, vcc: int, vee: int, inside: int,
    bandwidth: float, slew: float, top: float, bottom: float, limit: float,
) -> list[Element]:
    """Two stages and one capacitor: the slope the capacitor charges at is the slew rate, the
    frequency its gain falls to one at is the bandwidth, and it stops short of the rails."""
    farads = 30e-12
    gm = 2 * math.pi * bandwidth * farads
    most = slew * farads
    leak = gm / 1e5

    def first(at: Volts) -> Sequence[float]:
        p, n, x, high, low = at
        amps = most * math.tanh(gm * (p - n) / most)
        # Walls at the two ends of the swing, a tenth of a volt deep at full charge.
        over = max(0.0, x - (high - top))
        under = max(0.0, (low + bottom) - x)
        wall = most * 100 * (over * over - under * under) + (over - under) * most * 5
        # A chip with no supply holds nothing.
        alive = 0.5 + 0.5 * math.tanh((high - low - 2.0) * 4)
        return (0.0, 0.0, leak * x - amps * alive + wall, 0.0, 0.0)

    def second(at: Volts) -> Sequence[float]:
        x, o, high, low = at
        alive = 0.5 + 0.5 * math.tanh((high - low - 2.0) * 4)
        amps = alive * limit * math.tanh((x - o) / (50.0 * limit))
        # What it gives comes out of one supply pin and what it takes goes into the other.
        given = _ramp(amps, limit * 1e-3)
        return (0.0, -amps, given, amps - given)

    return [
        Behaviour((plus, minus, inside, vcc, vee), first),
        Capacitor(inside, 0, farads),
        Behaviour((inside, out, vcc, vee), second),
    ]


class _Comparator(Discrete):
    """An open-collector comparator: pulls its output down, or lets go of it. A millivolt
    either way of equal does not change its mind, which is about its real offset."""

    state: bool

    def __init__(self, plus: int, minus: int, out: int, vcc: int, vee: int, low: int) -> None:
        self.nodes = (plus, minus, out, vcc, vee, low)
        self.state = False

    def _pull(self, v: Volts) -> tuple[float, float]:
        power = v[self.nodes[3]] - v[self.nodes[4]] - 2.0
        difference = v[self.nodes[1]] - v[self.nodes[0]]
        return power, difference + (1e-3 if self.state else -1e-3)

    def next_state(self, v: Volts) -> Hashable:
        power, pull = self._pull(v)
        return power > 0 and pull > 0

    def margins(self, v: Volts) -> Sequence[float]:
        return self._pull(v)

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        if self.state:
            g = 1 / 40.0
            s = self._s
            a[s[2 * 6 + 2]] += g
            a[s[5 * 6 + 5]] += g
            a[s[2 * 6 + 5]] -= g
            a[s[5 * 6 + 2]] -= g

    def currents(self, v: Volts) -> tuple[float, ...]:
        amps = (v[self.nodes[2]] - v[self.nodes[5]]) / 40.0 if self.state else 0.0
        return (0.0, 0.0, amps, 0.0, 0.0, -amps)


# ---------------------------------------------------------------------------
# Drivers, optocouplers
# ---------------------------------------------------------------------------


def _darlington_array(part: PartView) -> PartModel | Unmodelled:
    """ULN2003 and ULN2803: a Darlington per channel, its base resistor, and a diode from
    each output to COM."""
    gnd = node_of(part, "GND", "E")
    com = node_of(part, "COM")
    channels = [
        (part.nodes[i], part.nodes[o])
        for k in range(1, 9)
        if (i := pin_of(part, f"IN{k}")) is not None and (o := pin_of(part, f"OUT{k}")) is not None
    ]
    if gnd is None or com is None or not channels:
        return Unmodelled("pins-unnamed")
    elements: list[Element] = []
    collectors: list[tuple[Element, Element]] = []
    for source, out in channels:
        base = part.inner()
        pair = _transistor(out, base, gnd, 1, 1000, True, 50, part.inner)
        elements += [Resistor(source, base, 2700), *pair, Diode(out, com, 1e-9, 1.8 * VT)]
        collectors.append((pair[0], pair[1]))

    def read(v: Volts) -> Reading:
        amps = sum(a.currents(v)[0] + b.currents(v)[0] for a, b in collectors)
        return Reading(None, amps, "conducting" if amps > 1e-4 else "off")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        most = max(a.currents(v)[0] + b.currents(v)[0] for a, b in collectors)
        if most > 0.5:
            yield "over-current", {"amps": most, "limit": 0.5}

    return PartModel("driver", elements, read, max_watts=1.0, alarms=alarms, power=(gnd,))


def photo_transistor(
    part: PartView, anode: int, cathode: int, collector: int, emitter: int,
    share: Callable[[], float], *, base: int | None = None, drop: float = 1.2, at: float = 0.02,
) -> tuple[list[Element], Diode]:
    """An infrared LED and the transistor its light falls on, which carries ``share`` of the
    LED's current; the LED has ``drop`` volts on it ``at`` so many amps. The last of the
    elements carries the collector's current."""
    inside = part.inner()
    base = part.inner() if base is None else base
    beta, sense, scale = 200.0, 2.0, 1.95 * VT
    light = Behaviour(
        (anode, inside, collector, base),
        lambda v: (0.0, 0.0, (i := max(0.0, v[0] - v[1]) / sense * share() / beta), -i),
    )
    diode = Diode(inside, cathode, at * math.exp(-(drop - sense * at) / scale), scale)
    first, *rest = _transistor(collector, base, emitter, 1, beta, False, 35, part.inner)
    return [Resistor(anode, inside, sense), diode, light, Resistor(base, emitter, 1e7),
            *rest, first], diode


def _optocoupler(part: PartView) -> PartModel | Unmodelled:
    four = re.match(r"(PC|EL|LTV|TLP)?(817|521|521GB)", part.text) is not None
    six = re.match(r"(4N(25|26|27|28|35|36|37)|(IL|MCT)\d)", part.text) is not None
    if not four and not six:
        return Unmodelled("unknown-part")
    found = _by_name_or_number(
        part, (("A", "ANODE"), ("K", "CATHODE"), ("C", "COLLECTOR"), ("E", "EMITTER")),
        "1243" if four else "1254",
    )
    if found is None:
        return Unmodelled("pins-unnamed")
    anode, cathode, collector, emitter = found
    base = node_of(part, "B", "BASE") if six else None
    # Half the LED's current comes out of a PC817's collector at worst; one and a bit typically.
    elements, diode = photo_transistor(
        part, anode, cathode, collector, emitter, lambda: 1.2 if four else 1.0, base=base
    )

    def read(v: Volts) -> Reading:
        amps = elements[-1].currents(v)[0]
        return Reading(v[collector] - v[emitter], amps, "conducting" if amps > 1e-5 else "off")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        amps = diode.currents(v)[0]
        if amps > 0.05:
            yield "over-current", {"amps": amps, "limit": 0.05}

    return PartModel("optocoupler", elements, read, max_watts=0.2, alarms=alarms)


# ---------------------------------------------------------------------------
# Things a person moves
# ---------------------------------------------------------------------------

_CLOSED_OHMS = 0.05
_OPEN_OHMS = 1e10


def _contact(a: int, b: int, *, closed: bool = False) -> Resistor:
    return Resistor(a, b, _CLOSED_OHMS if closed else _OPEN_OHMS)


#: The families a trimmer is sold by, which says nothing of its resistance.
_TRIMMERS = re.compile(r"\b(?:3006|3266|3296|3306|3362|3386|RM0?65)[A-Z]?(?:-1(?=-))?-?", re.IGNORECASE)
_ASSUMED_POT = 1e4


def pot_ohms(value: str) -> float | None:
    """A potentiometer's resistance, and nought where its value is only the family it is of. The
    three digits printed on a trimmer are two and how many noughts: 103 is 10k."""
    text = _TAPER_WORDS.sub(" ", _TRIMMERS.sub(" ", value)).strip()
    if text != value.strip() and not re.search(r"\d", text):
        return 0.0
    if printed := re.fullmatch(r"[ABCW]?([1-9]\d)([1-6])(?:LF)?", text, re.IGNORECASE):
        return int(printed[1]) * 10.0 ** int(printed[2])
    text = re.sub(r"^[ABCW][\s-]?(?=\d)|(?<=[KM])[\s-]?[ABCW]$", "", text, flags=re.IGNORECASE)
    return quantity(text, "ohms")


#: How a taper is said in words beside the ohms.
_TAPER_WORDS = re.compile(r"\b((?P<back>(REV(ERSE)?|ANTI|INV(ERSE)?)[\s.-]*)?(LOG(ARITHMIC)?|AUDIO)|LIN(EAR)?)\b", re.IGNORECASE)
#: How far along its track an audio potentiometer's wiper is at half a turn: Alpha's 15A curve,
#: which is what an A stands for.
_AUDIO_HALFWAY = 0.15


def pot_taper(value: str) -> str:
    """"A" for an audio taper, "C" for one that is audio from the other end, and "B" for linear."""
    text = _TRIMMERS.sub(" ", value).strip().upper()
    if said := _TAPER_WORDS.search(text):
        return "B" if said[0].startswith("LIN") else "C" if said["back"] else "A"
    letter = re.match(r"([AC])[\s-]?\d", text) or re.search(r"\d[KM][\s-]?([AC])$", text)
    return letter[1] if letter else "B"


def _along(taper: str, turned: float) -> float:
    """How far along the track the wiper is, for how far the shaft is turned."""
    if taper == "C":
        return 1 - _along("A", 1 - turned)
    if taper == "B":
        return turned
    steep = (1 / _AUDIO_HALFWAY - 1) ** 2
    return float((steep**turned - 1) / (steep - 1))


def _potentiometer(part: PartView) -> PartModel | Unmodelled:
    ohms = pot_ohms(part.value)
    if ohms is None or ohms < 0:
        return Unmodelled("no-value")
    notes = [] if ohms else ["trimmer-assumed"]
    taper = pot_taper(part.value)
    if taper != "B":
        notes.append("audio-taper" if taper == "A" else "reverse-taper")
    ohms = ohms or _ASSUMED_POT
    if len(part.pins) != 3:
        return Unmodelled("pins-unnamed")
    wiper = pin_of(part, "W", "WIPER") or part.pins[1]
    first, last = (p for p in part.pins if p != wiper)
    low, mid, high = part.nodes[first], part.nodes[wiper], part.nodes[last]
    below = Resistor(low, mid, ohms / 2)
    above = Resistor(mid, high, ohms / 2)
    # The last thousandth of the track is the wiper's own contact.
    end = ohms * 1e-3 + 1.0

    def turn(position: float) -> None:
        along = _along(taper, position)
        below.set_ohms(end + ohms * along)
        above.set_ohms(end + ohms * (1 - along))

    turn(0.5)
    return PartModel(
        "potentiometer", [below, above],
        lambda v: Reading(v[mid], None, ""),
        [Control(part.ref, "pot", 0.5, turn)], notes, 0.25,
    )


#: What works a contact, by what its part's value starts with.
_WORKED_BY = (("DOOR", "door"), ("FLOAT", "float"), ("REED", "magnet"), ("SW520", "upright"), ("TILT", "upright"),
              ("LIMIT", "pushed"), ("ENDSTOP", "pushed"), ("MICROSWITCH", "pushed"))


def _worked_by(part: PartView) -> str:
    return next((by for name, by in _WORKED_BY if part.text.startswith(name)), "")


def _button(part: PartView, *, latches: bool, closed_at_first: bool = False) -> PartModel | Unmodelled:
    """A push button or an on-off contact: whatever is called A against whatever is called B,
    or the two leads of a part with two."""
    if len(part.pins) == 2:
        a, b = (part.nodes[p] for p in part.pins)
    else:
        one = node_of(part, "A")
        two = node_of(part, "B")
        if one is None or two is None:
            return Unmodelled("pins-unnamed")
        a, b = one, two
    blade = _contact(a, b)
    closed = [False]

    def press(value: float) -> None:
        closed[0] = value > 0.5
        blade.set_ohms(_CLOSED_OHMS if closed[0] else _OPEN_OHMS)

    press(float(closed_at_first))
    return PartModel(
        "switch", [blade],
        lambda v: Reading(v[a] - v[b], blade.currents(v)[0], "closed" if closed[0] else "open"),
        [Control(part.ref, "contact" if latches else "button", float(closed_at_first), press,
                 by=_worked_by(part))],
    )


def _switch_block(part: PartView, pairs: Sequence[tuple[int, int, int]]) -> PartModel:
    """Several small switches in one body, each its own two pins, open as they are sold."""
    blades = [_contact(a, b) for _, a, b in pairs]
    closed: set[int] = set()

    def slide(n: int, blade: Resistor, value: float) -> None:
        (closed.add if value > 0.5 else closed.discard)(n)
        blade.set_ohms(_CLOSED_OHMS if value > 0.5 else _OPEN_OHMS)

    return PartModel(
        "switch", list(blades),
        lambda _v: Reading(None, None, "closed" if closed else "open",
                           channels=tuple((n, None, 1.0) for n in sorted(closed))),
        [Control(part.ref, "contact", 0.0, partial(slide, n, blade), which=str(n))
         for (n, _, _), blade in zip(pairs, blades, strict=True)],
    )


def _poles(part: PartView) -> list[tuple[str, str, str]]:
    """Each pole of a switch with several that move together, as its common pin and its two sides:
    A1, COM1, B1, A2, COM2, B2 and on, or 1A, 1COM, 1B. Empty where the names do not say so."""
    poles: dict[str, dict[str, str]] = {}
    for pin in part.pins:
        said = re.fullmatch(r"(\d)?(A|B|COM|C)(\d)?", part.names[pin])
        if said is None or bool(said[1]) == bool(said[3]):
            return []
        poles.setdefault(said[1] or said[3], {})["COM" if said[2] == "C" else said[2]] = pin
    if any(len(pole) != 3 for pole in poles.values()) or 3 * len(poles) != len(part.pins):
        return []
    return [(pole["COM"], pole["A"], pole["B"]) for _, pole in sorted(poles.items())]


def _ganged(part: PartView, poles: Sequence[tuple[str, str, str]]) -> PartModel:
    """A DPDT toggle or a 3PDT footswitch: every pole goes over at once. Starts on the A side."""
    ways = [[_contact(part.nodes[com], part.nodes[side], closed=k == 0) for k, side in enumerate(sides)]
            for com, *sides in poles]

    def throw(value: float) -> None:
        for pole in ways:
            for k, blade in enumerate(pole):
                blade.set_ohms(_CLOSED_OHMS if k == round(value) else _OPEN_OHMS)

    return PartModel(
        "switch", [blade for pole in ways for blade in pole], lambda _v: Reading(),
        [Control(part.ref, "throw", 0.0, throw,
                 tuple(", ".join(part.names[pole[side]] for pole in poles) for side in (1, 2)))],
    )


def _changeover(part: PartView) -> PartModel | Unmodelled:
    """A slide or toggle switch: COM to one side or the other. Starts on the first."""
    if poles := _poles(part):
        return _ganged(part, poles)
    com = pin_of(part, "COM", "C")
    if com is None or len(part.pins) != 3:
        return Unmodelled("pins-unnamed")
    sides = [p for p in part.pins if p != com]
    blades = [_contact(part.nodes[com], part.nodes[p], closed=k == 0) for k, p in enumerate(sides)]

    def throw(value: float) -> None:
        for k, blade in enumerate(blades):
            blade.set_ohms(_CLOSED_OHMS if k == round(value) else _OPEN_OHMS)

    node = part.nodes[com]
    return PartModel(
        "switch", list(blades),
        lambda v: Reading(v[node], sum(b.currents(v)[0] for b in blades), ""),
        [Control(part.ref, "throw", 0.0, throw, tuple(part.names[p] or p for p in sides),
                 by=_worked_by(part))],
    )


def light_lux(value: float) -> float:
    """The light a ``light`` control's 0 to 1 stands for, on the sensors that measure it: a
    hundred lux in the middle, which is a room in the evening, and the sun's at the end."""
    return 10 ** (4 * value) if value > 0 else 0.0


def _light_sensor(part: PartView) -> PartModel:
    a, b = (part.nodes[p] for p in part.pins)
    element = Resistor(a, b, 1e4)

    def shine(value: float) -> None:
        # A GL5528: a megohm in the dark, 10-20k in a room, a few hundred ohms in the sun.
        element.set_ohms(10 ** (6 - 3.6 * value))

    shine(0.5)
    return PartModel("light-sensor", [element], _across(a, b, element),
                     [Control(part.ref, "light", 0.5, shine)], notes=["light-sensor"])


#: The span of a ``temperature`` control's 0 to 1, in degrees Celsius.
TEMPERATURE_RANGE = (-20.0, 100.0)


def _thermistor(part: PartView) -> PartModel | Unmodelled:
    at_25 = quantity(part.value, "ohms") or 1e4
    a, b = (part.nodes[p] for p in part.pins)
    element = Resistor(a, b, at_25)
    cold, hot = TEMPERATURE_RANGE

    def warm(value: float) -> None:
        kelvin = 273.15 + cold + (hot - cold) * value
        element.set_ohms(at_25 * math.exp(3950 * (1 / kelvin - 1 / 298.15)))

    start = (25 - cold) / (hot - cold)
    warm(start)
    return PartModel("thermistor", [element], _across(a, b, element),
                     [Control(part.ref, "temperature", start, warm)], notes=["thermistor"])


#: The sensors that give a voltage for a temperature: volts at 0 degrees, volts for each more,
#: the lowest supply and the highest, what it draws, and the most its output gives.
_THERMOMETERS: tuple[tuple[str, tuple[float, float, float, float, float, float]], ...] = (
    (r"LM35(?!\d)", (0.0, 0.01, 4.0, 30.0, 6e-5, 0.01)),
    (r"TMP35", (0.0, 0.01, 2.7, 5.5, 5e-5, 2.5e-4)),
    (r"TMP36", (0.5, 0.01, 2.7, 5.5, 5e-5, 2.5e-4)),
    (r"TMP37", (0.0, 0.02, 2.7, 5.5, 5e-5, 2.5e-4)),
)


def _thermometer(part: PartView) -> PartModel | Unmodelled:
    known = _row(_THERMOMETERS, part.text)
    if known is None:
        return Unmodelled("unknown-part")
    at_zero, each, lowest, most, idle, limit = known
    found = _by_name_or_number(
        part, (("+VS", "VS", "VCC", "V+", "VDD", "VIN"), ("VOUT", "OUT"), ("GND",)), "123"
    )
    if found is None:
        return Unmodelled("pins-unnamed")
    supply, out, gnd = found
    cold, hot = TEMPERATURE_RANGE
    start = (25 - cold) / (hot - cold)
    degrees = [25.0]

    def warm(value: float) -> None:
        degrees[0] = cold + (hot - cold) * value

    def law(at: Volts) -> Sequence[float]:
        span = at[0] - at[2]
        alive = step(span - lowest * 0.9, 0.05)
        # On one supply it cannot say anything under its ground.
        wanted = max(at_zero + each * degrees[0], 0.0)
        amps = alive * limit * math.tanh((wanted - (at[1] - at[2])) / (limit * 1.0))
        given = _ramp(amps, 1e-6)
        quiet = idle * alive
        return (given + quiet, -amps, amps - given - quiet)

    element = Behaviour((supply, out, gnd), law)

    def read(v: Volts) -> Reading:
        state = "" if v[supply] - v[gnd] > lowest * 0.9 else "unpowered"
        return Reading(v[out] - v[gnd], -element.currents(v)[1], state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[supply] - v[gnd], True, most)

    return PartModel(
        "temperature-sensor", [element], read,
        [Control(part.ref, "temperature", start, warm)], notes=["temperature-sensor"],
        max_watts=0.3, alarms=alarms, drives=(out,), power=(supply, gnd),
    )


def _character_display(part: PartView) -> PartModel | Unmodelled:
    """A character display on its sixteen pins, of as many letters as its value says."""
    named = [pin_of(part, name) for name in LCD_PINS]
    vdd, vss = node_of(part, "VDD", "VCC"), node_of(part, "VSS", "GND")
    contrast = node_of(part, "VO", "V0", "VEE")
    if vdd is None or vss is None or contrast is None or None in named:
        return Unmodelled("pins-unnamed")
    pins = [pin for pin in named if pin is not None]
    nodes = [part.nodes[pin] for pin in pins]
    size = re.search(r"(16|20|8)X?0?([124])", part.text)
    columns, rows = (int(size[1]), int(size[2])) if size else (16, 2)
    chip = Powered(
        vdd, vss, nodes, nodes[3:], logic=clock, drive=read_out, memory=LcdMemory(),
        lowest=2.7, ohms=lambda _volts: 1000.0, fixed_levels=(0.6, 2.2),
    )
    # Its inputs but E are pulled up inside, weakly; the glass hangs on a chain of resistors
    # from its supply to VO, which is what VO rises to where it is left open.
    elements: list[Element] = [
        chip, Resistor(vdd, vss, 4e3), Resistor(vdd, contrast, 1.1e4),
        *(Resistor(vdd, node, 4e4) for k, node in enumerate(nodes) if k != 2),
    ]
    lamps: list[tuple[str, LedColour | None, Diode]] = []
    anode, cathode = node_of(part, "A", "LED+", "BLA"), node_of(part, "K", "LED-", "BLK")
    if anode is not None and cathode is not None:
        middle = part.inner()
        lamps = [("light", "green", led_junction(middle, cathode, "green"))]
        elements += [Resistor(anode, middle, 150.0), lamps[0][2]]

    def dark(v: Volts) -> float:
        """How black it gets: nothing under 3.2 V across the glass and all of it at 4.2."""
        return min(max(v[vdd] - v[contrast] - 3.2, 0.0), 1.0) if chip.state[0] else 0.0

    def shows(v: Volts) -> LcdScreen:
        return screen(chip.state[2], dark(v), columns, rows)

    def read(v: Volts) -> Reading:
        amps = (v[vdd] - v[vss]) / 4e3
        return Reading(v[vdd] - v[vss], amps, "" if chip.state[0] else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vdd] - v[vss], chip.state[0], 5.5)
        if chip.state[0] and chip.state[2].started and dark(v) < READABLE:
            yield "lcd-faint", {"volts": v[contrast] - v[vss],
                                "limit": max(v[vdd] - v[vss] - 4.0, 0.0)}

    return PartModel(
        "display", elements, read, alarms=alarms, lamps=lamps, wants_volts=5.0,
        power=(vdd, vss), screen=shows,
        # Its lower four data pins are left open by everybody who writes over four wires.
        inputs=[(pin, part.nodes[pin]) for k, pin in enumerate(pins) if not 3 <= k < 7],
    )


class Awake(Powered):
    """The part of a module that knows whether it has power, and forgets when it has not."""

    def __init__(self, vdd: int, vss: int, lowest: float, forget: Callable[[], None]) -> None:
        super().__init__(
            vdd, vss, (), (), logic=lambda memory, _x: memory, drive=lambda _m, _x: (),
            memory=0, lowest=lowest, ohms=lambda _volts: 1.0,
        )
        self._forget = forget
        self._was = False

    def accepted(self, v: Volts) -> None:
        if self._was and not self.state[0]:
            self._forget()
        self._was = self.state[0]


def bus_pins(part: PartView) -> tuple[int, int, int, int] | None:
    """The nodes of a module's supply, ground, SDA and SCL."""
    nodes = (node_of(part, "VCC", "VDD", "5V", "VIN"), node_of(part, "GND", "VSS"),
             node_of(part, "SDA", "SDI"), node_of(part, "SCL", "SCK"))
    if any(node is None for node in nodes):
        return None
    vcc, gnd, data, clock_ = (node for node in nodes if node is not None)
    return vcc, gnd, data, clock_


def _backpack_display(part: PartView) -> PartModel | Unmodelled:
    """A character display with a PCF8574 on its back, its contrast trimmer already right."""
    pins = bus_pins(part)
    if pins is None:
        return Unmodelled("pins-unnamed")
    vcc, gnd, data, clock_ = pins
    size = re.search(r"(16|20)X?0?([24])", part.text)
    columns, rows = (int(size[1]), int(size[2])) if size else (16, 2)
    middle = part.inner()
    feed = Resistor(vcc, middle, 150.0)
    device = Backpack(
        i2c_address("lcd-1602-i2c", part.value, {}) or 0x27,
        lambda on: feed.set_ohms(150.0 if on else _OPEN_OHMS),
    )
    awake = Awake(vcc, gnd, 2.7, device.forget)
    light = led_junction(middle, gnd, "blue")

    def dark(v: Volts) -> float:
        return min(max(v[vcc] - v[gnd] - 3.6, 0.0), 1.0) if awake.state[0] else 0.0

    def shows(v: Volts) -> LcdScreen:
        return replace(screen(device.memory, dark(v), columns, rows), blue=True)

    def read(v: Volts) -> Reading:
        state = "" if awake.state[0] else "unpowered"
        return Reading(v[vcc] - v[gnd], feed.currents(v)[0] + (v[vcc] - v[gnd]) / 4e3, state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vcc] - v[gnd], awake.state[0], 5.5)
        if awake.state[0] and dark(v) < READABLE:
            yield "display-starved", {"volts": v[vcc] - v[gnd], "limit": 4.5}

    return PartModel(
        "display",
        [awake, Resistor(vcc, gnd, 4e3), feed, light, *pulled_up(vcc, data, clock_, 4.7e3)],
        read, alarms=alarms, lamps=[("light", "blue", light)], wants_volts=5.0,
        power=(vcc, gnd), screen=shows, notes=["i2c-bytes", *_said_wrongly("lcd-1602-i2c", part)],
        bus=Bus(data, clock_, device, lambda: awake.state[0]),
    )


def _said_wrongly(part_id: str, part: PartView) -> tuple[str, ...]:
    """What to tell of a value with an address in it that a part like this cannot have."""
    return () if impossible_address(part_id, part.value) is None else ("address-not-possible",)


def pulled_up(vcc: int, data: int, clock_: int, ohms: float) -> list[Element]:
    return [Resistor(vcc, data, ohms), Resistor(vcc, clock_, ohms)]


def held_by_its_own(vcc: int, gnd: int, data: int, clock_: int, ohms: float) -> list[Element]:
    """The same where the resistors go to the 3.3 V a board's own regulator makes of its supply,
    0.2 V under that where it is less."""

    def law(at: Volts) -> Sequence[float]:
        rail = 3.3 - _ramp(3.3 - _ramp(at[0] - at[1] - 0.2, 0.01), 0.01)
        one, other = ((rail - at[k] + at[1]) / ohms for k in (2, 3))
        return (one + other, 0.0, -one, -other)

    return [Behaviour((vcc, gnd, data, clock_), law)]


def _oled(part: PartView) -> PartModel | Unmodelled:
    """An SSD1306 or SH1106 module of 128 by 64 dots. It has a regulator of its own, so what it takes at
    most is its seller's to say."""
    pins = bus_pins(part)
    if pins is None:
        return Unmodelled("pins-unnamed")
    vcc, gnd, data, clock_ = pins
    chip = Sh1106 if "SH1106" in part.text else Oled
    device = chip(i2c_address("ssd1306-i2c-gnd-vcc", part.value, {}) or 0x3C)
    awake = Awake(vcc, gnd, 2.6, device.forget)

    def read(v: Volts) -> Reading:
        volts = v[vcc] - v[gnd]
        return Reading(volts, volts / 400.0, "" if awake.state[0] else "unpowered")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[vcc] - v[gnd], awake.state[0], math.inf)
        if isinstance(device, Sh1106) and device.overrun:
            yield "display-other-chip", {}

    return PartModel(
        "display", [awake, Resistor(vcc, gnd, 400.0), *pulled_up(vcc, data, clock_, 1e4)],
        read, alarms=alarms, wants_volts=5.0, power=(vcc, gnd),
        screen=lambda _v: device.screen(awake.state[0]),
        notes=["i2c-bytes", *_said_wrongly("ssd1306-i2c-gnd-vcc", part)],
        bus=Bus(data, clock_, device, lambda: awake.state[0]),
    )


def on_two_wires(part: PartView) -> PartModel | Unmodelled | None:
    """The model of a module that is spoken to over I2C, where there is one of it."""
    if not {"SDA", "SCL"} <= set(part.names.values()):
        return None
    if re.search(r"SSD1306|SH1106", part.text):
        return _oled(part)
    if re.search(r"LCD|1602|2004", part.text):
        return _backpack_display(part)
    return None


#: What an HC-SR04 can be told to see, in centimetres.
_NEAR_CM, _FAR_CM = 2.0, 400.0


def distance_cm(value: float) -> float:
    """What a ``distance`` control at ``value``, 0 to 1, stands for: finer close by, where most
    of what anybody measures is."""
    return _NEAR_CM + (_FAR_CM - _NEAR_CM) * value * value


class _Echo(Discrete):
    """An HC-SR04: a pulse of ten microseconds on TRIG sends it off, and ECHO is then high for
    as long as sound takes there and back. Its clock is a capacitor charged a tenth of a volt a
    millisecond; the state is what it is doing and where that clock stood when it began."""

    state: tuple[Literal["off", "waits", "asked", "sends", "hears"], float]
    FARADS = 1e-7
    _RATE = 100.0

    def __init__(self, plus: int, trig: int, echo: int, minus: int, clock: int) -> None:
        self.nodes = (plus, trig, echo, minus, clock)
        self.state = ("off", 0.0)
        self.centimetres = 30.0
        self._clock = 0.0
        self._shown: Hashable = self.state

    def accepted(self, v: Volts) -> None:
        self._clock = v[self.nodes[4]] - v[self.nodes[3]]
        self._shown = self.state

    def due(self) -> float:
        """How long until ECHO moves."""
        if self.state != self._shown:
            return 0.0
        return max(self._until() - self._clock, 0.0) / self._RATE

    def _until(self) -> float:
        """Where the clock stands when what it is doing is done."""
        doing, since = self.state
        if doing == "sends":
            return since + 450e-6 * self._RATE
        if doing == "hears":
            return since + self.centimetres * 2 / 34300 * self._RATE
        return math.inf

    def next_state(self, v: Volts) -> Hashable:
        plus, trig, _, minus, clock = self.nodes
        doing, _ = self.state
        span = v[plus] - v[minus]
        if span < (4.0 if doing == "off" else 3.8):
            return ("off", 0.0)
        asked = v[trig] - v[minus] > (0.8 if doing == "asked" else 2.0)
        if doing == "off":
            return ("waits", 0.0)
        if doing == "waits":
            return ("asked", 0.0) if asked else self.state
        if doing == "asked":
            if asked:
                return self.state
            return ("sends", round(v[clock], 9)) if v[clock] > 8e-6 * self._RATE else ("waits", 0.0)
        if v[clock] < self._until():
            return self.state
        return ("hears", self._until()) if doing == "sends" else ("waits", 0.0)

    def margins(self, v: Volts) -> Sequence[float]:
        plus, trig, _, minus, clock = self.nodes
        doing, _ = self.state
        until = self._until()
        return (
            v[plus] - v[minus] - (4.0 if doing == "off" else 3.8),
            v[trig] - v[minus] - (0.8 if doing == "asked" else 2.0),
            0.0 if until == math.inf else v[clock] - until,
        )

    def _links(self) -> list[tuple[int, int, float]]:
        doing, _ = self.state
        # It draws 15 mA, and too little to work on does not stop that at once: were it to, a weak
        # supply would come back up, and the part be on and off without end.
        links = [(0, 3, 3e-3)]
        if doing != "off":
            links.append((2, 0 if doing == "hears" else 3, 1 / 200.0))
        if doing in ("off", "waits"):
            links.append((4, 3, 0.1))
        return links

    def _charge(self) -> float:
        return 0.0 if self.state[0] in ("off", "waits") else self.FARADS * self._RATE

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        for i, j, g in self._links():
            a[self._s[i * 5 + i]] += g
            a[self._s[j * 5 + j]] += g
            a[self._s[i * 5 + j]] -= g
            a[self._s[j * 5 + i]] -= g
        b[self.nodes[4]] += self._charge()
        b[self.nodes[3]] -= self._charge()

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * 5
        for i, j, g in self._links():
            amps = g * (v[self.nodes[i]] - v[self.nodes[j]])
            out[i] += amps
            out[j] -= amps
        out[4] -= self._charge()
        out[3] += self._charge()
        return tuple(out)


def _distance_sensor(part: PartView) -> PartModel | Unmodelled:
    plus, trig = node_of(part, "VCC", "5V", "+5V"), node_of(part, "TRIG", "TRIGGER")
    echo, minus = node_of(part, "ECHO"), node_of(part, "GND")
    if plus is None or trig is None or echo is None or minus is None:
        return Unmodelled("pins-unnamed")
    clock = part.inner()
    ears = _Echo(plus, trig, echo, minus, clock)
    start = 0.26  # about 30 cm

    def move(value: float) -> None:
        ears.centimetres = distance_cm(value)

    move(start)

    def read(v: Volts) -> Reading:
        doing = ears.state[0]
        state = "unpowered" if doing == "off" else "high" if doing == "hears" else "low"
        return Reading(v[plus] - v[minus], ears.currents(v)[0], state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, 5.5)

    number = next(p for p in part.pins if part.nodes[p] == trig)
    return PartModel(
        "distance-sensor", [ears, Clock(clock, minus, _Echo.FARADS)], read,
        [Control(part.ref, "distance", start, move)], notes=["distance-sensor"], alarms=alarms,
        inputs=[(number, trig)], wants_volts=5.0, power=(plus, minus), drives=(echo,),
        due=ears.due,
    )


# ---------------------------------------------------------------------------
# Relay, buzzer, fuse
# ---------------------------------------------------------------------------


#: How much of its rated voltage a relay's coil needs to move the contact.
_PULLS_IN = 0.75


class _Steady:
    """Whether a voltage stands still: asked at every step, it follows one that moves."""

    def __init__(self) -> None:
        self._at = 0.0

    def still(self, volts: float) -> bool:
        if abs(volts - self._at) <= 0.02 * abs(self._at):
            return True
        self._at = volts
        return False


class _Blade(Discrete):
    """A relay's contact: COM on NC until the coil's current pulls it to NO. ``moves`` is how
    much of what its rated voltage gives does that. Without a contact it is what the coil pulls."""

    state: bool

    def __init__(
        self, com: int | None, no: int | None, nc: int | None, coil: Inductor, pull: float,
        moves: float = _PULLS_IN,
    ) -> None:
        self._moves = moves
        self._coil = coil
        self._pull = pull
        self._links = [(com, no, True), (com, nc, False)]
        self.nodes = tuple(n for n in (com, no, nc) if n is not None) + coil.nodes
        self._place = {n: k for k, n in enumerate(self.nodes)}
        self.state = False

    def _amps(self, v: Volts) -> float:
        return abs(self._coil.stored(v))

    def next_state(self, v: Volts) -> Hashable:
        return self._amps(v) > self._pull * (0.2 if self.state else self._moves)

    def margins(self, v: Volts) -> Sequence[float]:
        return [self._amps(v) - self._pull * (0.2 if self.state else self._moves)]

    def margins_before(self, v: Volts) -> Sequence[float]:
        # What the coil carried when the step began. Its terms are the new step's by now, so
        # asking it about the old voltages would answer something else.
        return [abs(self._coil.x) - self._pull * (0.2 if self.state else self._moves)]

    def _closed(self) -> Iterator[tuple[int, int]]:
        for one, other, energised in self._links:
            if one is not None and other is not None and energised == self.state:
                yield one, other

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        count = len(self.nodes)
        g = 1 / _CLOSED_OHMS
        for one, other in self._closed():
            i, j = self._place[one], self._place[other]
            a[self._s[i * count + i]] += g
            a[self._s[j * count + j]] += g
            a[self._s[i * count + j]] -= g
            a[self._s[j * count + i]] -= g

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * len(self.nodes)
        for one, other in self._closed():
            amps = (v[one] - v[other]) / _CLOSED_OHMS
            out[self._place[one]] += amps
            out[self._place[other]] -= amps
        return tuple(out)


def _relay(part: PartView) -> PartModel | Unmodelled:
    volts = volts_in(part.value)
    if volts is None or volts <= 0:
        return Unmodelled("no-value")
    coil = [p for p in part.pins if part.names[p].startswith("COIL")]
    notes: list[str] = []
    contacts: tuple[int | None, int | None, int | None]
    if len(coil) == 2:
        contacts = (node_of(part, "COM"), node_of(part, "NO"), node_of(part, "NC"))
    elif _unnamed(part) and len(part.pins) == 5 and part.footprint.id == "relay-spdt":
        # The generic relay's coil is its first column; which contact is which it never says.
        coil = list(part.pins[:2])
        contacts = (None, None, None)
        notes.append("relay-contacts")
    else:
        return Unmodelled("pins-unnamed")
    a, b = (part.nodes[p] for p in coil)
    # A sugar-cube relay's coil is 0.36 W whatever its voltage, and lets go in milliseconds.
    ohms = volts * volts / 0.36
    winding = Inductor(a, b, ohms * 2e-3, ohms)
    blade = _Blade(*contacts, winding, volts / ohms)
    level = _Steady()

    def read(v: Volts) -> Reading:
        return Reading(v[a] - v[b], winding.currents(v)[0],
                       "energised" if blade.state else "released")

    def alarms(v: Volts, watts: float) -> Iterator[Alarm]:
        across = abs(v[a] - v[b])
        if watts > 0.36 * 1.7:
            yield "coil-overvoltage", {"volts": across, "limit": volts * 1.3}
        # Its current has come up to what the voltage gives and has not moved the contact.
        full = abs(winding.currents(v)[0]) * ohms > across * 0.95
        if level.still(across) and full and not blade.state and across > volts * 0.3:
            yield "coil-undervoltage", {"volts": across, "limit": volts * _PULLS_IN}

    return PartModel("relay", [winding, blade], read, notes=notes, alarms=alarms)


_SOLENOID_NAMES = re.compile(r"S[OE]LENOID(?:(LOCK|K[Iİ]L[Iİ]T)|VALVE|VALF|VANA)(\d+(?:\.\d+)?V)?(?:DC)?")


def _solenoid(part: PartView, lock: bool) -> PartModel:
    """A door lock or a water valve that a coil pulls open, on its two wires. At 12 V the lock
    takes 650 mA and works from 9 V (Adafruit 1512), and the valve 320 mA and opens from 6 V
    (Adafruit 997); one for another voltage is taken for the same watts."""
    a, b = (part.nodes[p] for p in part.pins)
    volts = volts_in(part.value) or 12.0
    watts, moves = (7.8, 0.75) if lock else (3.84, 0.5)
    ohms = volts * volts / watts
    # Neither page says how much inductance: 5 ms is a guess.
    winding = Inductor(a, b, ohms * 5e-3, ohms)
    # Its current only ever comes near what the voltage gives.
    slide = _Blade(None, None, None, winding, volts / ohms, moves * 0.98)
    level = _Steady()
    moved, rests = ("unlocked", "locked") if lock else ("valve-open", "valve-shut")

    def read(v: Volts) -> Reading:
        return Reading(v[a] - v[b], winding.currents(v)[0], moved if slide.state else rests)

    def alarms(v: Volts, heat: float) -> Iterator[Alarm]:
        across = abs(v[a] - v[b])
        if heat > watts * 1.7:
            yield "coil-overvoltage", {"volts": across, "limit": volts * 1.3}
        full = abs(winding.currents(v)[0]) * ohms > across * 0.95
        if level.still(across) and full and not slide.state and across > volts * 0.2:
            yield "coil-undervoltage", {"volts": across, "limit": volts * moves}
        if lock and slide.state:
            yield "lock-held", {}

    return PartModel("solenoid", [winding, slide], read, notes=["solenoid"], alarms=alarms)


#: What a 12 mm active buzzer beeps at: 2300 Hz, give or take 500 (the TMB-12A05's datasheet,
#: quick-teck.co.uk/Management/EEUploadFile/1420788438.pdf).
_BEEP_HZ = 2300.0


def _buzzer(part: PartView) -> PartModel | Unmodelled:
    plus = pin_of(part, "+", "RED")
    minus = pin_of(part, "-", "BLACK")
    if len(part.pins) != 2:
        return Unmodelled("pins-unnamed")
    a = part.nodes[plus or part.pins[0]]
    b = part.nodes[minus or part.pins[1]]
    level, swing = _Steady(), _Swing()

    def hears(v: Volts, h: float) -> None:
        swing.follow(v[a] - v[b], h)

    def sounds(element: Element) -> Callable[[Volts], Reading]:
        return lambda v: Reading(
            v[a] - v[b], element.currents(v)[0], "sounding" if swing.heard else "silent", hz=swing.hz)

    def silent(v: Volts, _watts: float) -> Iterator[Alarm]:
        across = abs(v[a] - v[b])
        if level.still(across) and across > 1.0:
            yield "buzzer-steady", {"volts": across}

    if "PIEZO" in part.text:
        disc = Capacitor(a, b, 20e-9)
        # A pin fills it within a microsecond, at every edge of a tone. How exactly is nobody's
        # business, and it took forty steps.
        disc.slack = 100.0
        return PartModel("buzzer", [disc], sounds(disc), alarms=silent, hears=hears)
    passive = "PASSIVE" in part.text or "CEM1203" in part.text
    element = Resistor(a, b, 42.0 if passive else 170.0)
    if passive:
        return PartModel("buzzer", [element], sounds(element), notes=["buzzer"], alarms=silent, hears=hears)

    def backwards(v: Volts, _watts: float) -> Iterator[Alarm]:
        if v[b] - v[a] > 1.0:
            yield "supply-reversed", {"volts": v[b] - v[a]}

    def read(v: Volts) -> Reading:
        across = v[a] - v[b]
        # It has its own oscillator, which wants about 3 V.
        beeps = across > 3.0
        return Reading(across, element.currents(v)[0], "sounding" if beeps else "silent",
                       hz=_BEEP_HZ if beeps else None)

    return PartModel("buzzer", [element], read, notes=["buzzer"], alarms=backwards)


def _fuse(part: PartView) -> PartModel:
    a, b = (part.nodes[p] for p in part.pins)
    element = Resistor(a, b, 0.3)
    return PartModel("fuse", [element], _across(a, b, element), notes=["fuse"])


# ---------------------------------------------------------------------------
# Motors, and what drives them
# ---------------------------------------------------------------------------


def step(x: float, width: float) -> float:
    """0 well below zero and 1 well above."""
    return 0.5 + 0.5 * math.tanh(x / width)


@dataclass(frozen=True, slots=True)
class _Brushed:
    """A brushed motor by its sheet: what it takes at 3 V running, and its winding."""

    note: str
    amps: float
    ohms: float
    #: The rotor's weight seen from the wires, as a capacitor.
    farads: float
    #: Turns a minute at 3 V, where they are worth saying.
    rpm: float | None = None
    does: str = "turning"
    #: The fewest volts it moves at, and the most it is made for.
    least: float = 0.16
    most: float | None = None
    #: It can be held still by hand.
    held: bool = False


#: A Mabuchi FA-130 at 3 V, from Pololu's page for it (pololu.com/product/77/specs): 2.1 A
#: held still and 150 mA running free. Its winding is 3 V / 2.1 A, and what it turns against
#: by itself is what takes 150 mA of the voltage it makes. 12300 turns running free are Mabuchi's
#: for the FA-130RA-18100, which also gives the sheet's 9710 at 0.56 A. Up to speed in a tenth of
#: a second.
#: What it stands for long is another matter: the sheet says 3 V, and the yellow gear motors with
#: one in them are sold for up to 6.
_FA130 = _Brushed("motor", 0.15, 3.0 / 2.1, 0.05, rpm=12300, most=6.5, held=True)
#: The 10 mm coin motor: 28 ohm by its sheet (Adafruit 1201), and by Adafruit's own measurements
#: 40, 60, 80 and 100 mA at 2, 3, 4 and 5 V, which is a straight line. Its weight is a guess that
#: has it up to speed in some 60 ms.
_COIN = _Brushed("vibration-motor", 0.06, 28.0, 5e-3, does="shaking", least=1.6, most=5.5)
#: A small pump under water: 120 mA at 3 V and 180 at 4.5, and it starts at 1 V (the maker's sheet
#: for Adafruit 4546); the ones like it are sold for 2.5 to 6 V. Nobody says what it takes held
#: still, so its winding is a guess, and nothing here holds it.
_PUMP = _Brushed("water-pump", 0.12, 8.0, 0.02, does="pumping", least=1.0, most=6.2)


def _motor(part: PartView, kind: _Brushed = _FA130) -> PartModel | Unmodelled:
    """A brushed motor. The voltage it makes as it turns is its speed, so the rotor is a
    capacitor the winding charges and what brakes it a resistor across that."""
    if len(part.pins) != 2:
        return Unmodelled("pins-unnamed")
    a, b = (part.nodes[p] for p in part.pins)
    speed = part.inner()
    # What it makes at 3 V, and what takes its current of that.
    made = 3.0 - kind.amps * kind.ohms
    against = made / kind.amps
    winding = Winding(a, b, speed, 3e-4, kind.ohms)
    drag = Resistor(speed, 0, against)

    def brake(value: float) -> None:
        drag.set_ohms(against * (1.0 - value) ** 2 + 0.05)

    def read(v: Volts) -> Reading:
        moves = abs(v[speed]) > kind.least * made / 3.0
        return Reading(v[a] - v[b], winding.currents(v)[0], kind.does if moves else "still",
                       rpm=abs(v[speed]) / made * kind.rpm if moves and kind.rpm is not None else None)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        if kind.most is not None and abs(v[a] - v[b]) > kind.most:
            yield "over-voltage", {"volts": abs(v[a] - v[b]), "limit": kind.most}

    return PartModel(
        "motor", [winding, Capacitor(speed, 0, kind.farads), drag], read, notes=[kind.note], alarms=alarms,
        controls=[Control(part.ref, "load", 0.0, brake)] if kind.held else [], wants_volts=3.0,
    )


@dataclass(frozen=True, slots=True)
class _FanSheet:
    note: str
    volts: float
    amps: float
    #: What it takes at most, which is as it starts.
    starts: float
    least: float
    most: float


#: Two 40 mm fans by Orion's sheet for them, the OD4010-05HB and the OD4010-12HB: 8000 turns each,
#: and kept from harm the wrong way round.
_FANS = {
    "5": _FanSheet("fan-5v", 5.0, 0.10, 0.30, 4.5, 5.5),
    "12": _FanSheet("fan-12v", 12.0, 0.07, 0.09, 10.8, 13.2),
}
_FAN_RPM = 8000


def _fan(part: PartView, sheet: _FanSheet) -> PartModel | Unmodelled:
    """A fan with its own electronics: it takes current one way round only, and next to none while
    there is too little for it to run on. No sheet says where that begins; here it is at six tenths
    of what the fan is made for."""
    plus, minus = node_of(part, "+", "V+", "VCC", "RED"), node_of(part, "-", "GND", "BLACK")
    if plus is None or minus is None:
        plus, minus = (part.nodes[p] for p in part.pins)
    speed = part.inner()
    #: Of its full speed a second for each part of it that is missing: there in half a second or so.
    hurry, farads = 5.0, 1e-3

    def law(at: Volts) -> Sequence[float]:
        share = (at[0] - at[1]) / sheet.volts
        runs = step(share - 0.6, 0.02)
        lacks = runs * share - at[2]
        amps = runs * (0.98 * sheet.amps * share
                       + (sheet.starts - sheet.amps) * 0.5 * (lacks + math.hypot(lacks, 0.02)))
        # Its electronics, on too little to run: what leaks through a transistor that is off is less.
        amps += 0.02 * sheet.amps * _ramp(share - 0.05, 0.005)
        return (amps, -amps, -lacks * hurry * farads)

    rotor = Behaviour((plus, minus, speed), law)

    def read(v: Volts) -> Reading:
        turns = v[speed] > 0.1
        return Reading(v[plus] - v[minus], rotor.currents(v)[0], "turning" if turns else "still",
                       rpm=v[speed] * _FAN_RPM if turns else None)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        across = v[plus] - v[minus]
        yield from supply_alarms(across, True, sheet.most)
        if 1.0 < across < 0.6 * sheet.volts and v[speed] < 0.1:
            yield "fan-starved", {"volts": across, "limit": sheet.least}

    return PartModel("motor", [rotor, Capacitor(speed, 0, farads)], read, notes=[sheet.note], alarms=alarms,
                     wants_volts=sheet.volts)


class _PulseWidth(Discrete):
    """How long a pulse lasted, in milliseconds, as what a capacitor has charged to at a volt each,
    up to ten: the state is (powered, high now, the last pulse's length, whether it is past ten)."""

    state: tuple[bool, bool, float, bool]
    _MOST = 10.0
    _FARADS = 1e-9

    def __init__(self, signal: int, plus: int, minus: int, ramp: int) -> None:
        self.nodes = (signal, plus, minus, ramp)
        self.state = (False, False, 0.0, False)

    def next_state(self, v: Volts) -> Hashable:
        signal, plus, minus, ramp = self.nodes
        powered, high, last, over = self.state
        if v[plus] - v[minus] < (2.7 if powered else 3.0):
            return (False, False, last, False)
        now = v[signal] - v[minus] > (1.0 if high else 1.6)
        if high and not now and 0.3 < v[ramp] < 3.0:
            last = round(v[ramp], 4)
        return (True, now, last, now and (over or v[ramp] > self._MOST))

    def margins(self, v: Volts) -> Sequence[float]:
        signal, plus, minus, _ = self.nodes
        powered, high, _, _ = self.state
        return (v[plus] - v[minus] - (2.7 if powered else 3.0),
                v[signal] - v[minus] - (1.0 if high else 1.6))

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        # A steady current while it is high, up to its most; and emptied between pulses.
        _, high, _, over = self.state
        if not high:
            a[self._s[3 * 4 + 3]] += 1e-3
        elif not over:
            b[self.nodes[3]] += self._FARADS * 1000.0

    def currents(self, v: Volts) -> tuple[float, ...]:
        return (0.0, 0.0, 0.0, 0.0)


#: Where a servo stands for a pulse, as Arduino's Servo library sends them.
SERVO_MS = (0.544, 2.4)


def _servo(part: PartView) -> PartModel | Unmodelled:
    """A hobby servo on its three-pin plug: it stands where the length of its pulse says."""
    signal = node_of(part, "PWM", "SIG", "S")
    plus = node_of(part, "+", "V+", "VCC", "5V", "+5V")
    minus = node_of(part, "-", "GND")
    if signal is None or plus is None or minus is None:
        return Unmodelled("pins-unnamed")
    ramp, place = part.inner(), part.inner()
    pulse = _PulseWidth(signal, plus, minus, ramp)
    low, high = SERVO_MS

    def pull(at: Volts) -> float:
        """Which way it is being driven and how hard, -1 to 1: ``at`` is +, - and its place,
        a volt to a full turn of 180 degrees."""
        powered, _, last, _ = pulse.state
        if not powered or not last:
            return 0.0
        wanted = (min(max(last, low), high) - low) / (high - low)
        return math.tanh((wanted - at[2]) / 0.02)

    farads = 1e-6

    def law(at: Volts) -> Sequence[float]:
        push = pull(at)
        # 60 degrees in a tenth of a second at 4.8 V; and 10 mA waiting, 200 more on its way.
        amps = (0.01 + 0.2 * abs(push)) * step(at[0] - at[1] - 2.5, 0.3)
        return (amps, -amps, -push * farads * (60 / 180) / 0.1)

    shaft = Behaviour((plus, minus, place), law)

    def read(v: Volts) -> Reading:
        at = (v[plus], v[minus], v[place])
        state = "turning" if abs(pull(at)) > 0.2 else "still" if pulse.state[0] else "unpowered"
        return Reading(v[plus] - v[minus], shaft.currents(v)[0], state,
                       turned=180.0 * min(max(v[place], 0.0), 1.0))

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, 6.0)

    number = next(p for p in part.pins if part.nodes[p] == signal)
    return PartModel(
        "servo", [pulse, Clock(ramp, 0, _PulseWidth._FARADS), Capacitor(place, 0, farads),
                  shaft],
        read, notes=["servo"], alarms=alarms, inputs=[(number, signal)], wants_volts=5.0,
        power=(plus, minus),
    )


_MOTOR_NAMES = re.compile(
    r"MOTOR(130)?\d?|(MABUCHI|TAMIYA)?FA130\w*"
    r"|((BRUSHED|DC|GEAR(ED)?|HOBBY|N20|TOY|TT)+MOTOR|MOTOR(DC|N20|TT))\d?(\d+(\.\d+)?V)?"
)
_COIN_NAMES = re.compile(r"(MINI|MICRO|COIN|PANCAKE)*(VIBRATI(ON|NG)|COIN|PANCAKE)MOTOR\d?(\d+(\.\d+)?V)?")
_PUMP_NAMES = re.compile(r"(MINI|MICRO|DC|SUBMERSIBLE)*WATERPUMP([3-6](\.\d+)?V)?")
#: Only where the part is drawn as a motor: "FAN 12V" on a terminal is as likely a fan's supply.
_FAN_NAMES = re.compile(r"(COOLING|DC|MINI)*FAN(5|12)V(DC)?")
_SERVO_NAMES = re.compile(r"((TOWERPRO|HOBBY|MICRO|MINI)?(SERVO|SG90|MG9\d{1,2}))+[RS]?\d?")


#: The whole of a value that is a buzzer, as the Library places one.
_BUZZER_NAMES = re.compile(r"((ACTIVE|PASSIVE|PIEZO)?BUZZER|PIEZO(DISC)?|CEM1203(\(42\))?)(\d+V)?")


_SPEAKER_OHMS = r"(\d+(?:\.\d+)?)(?:R|OHMS?|[ΩΩ])"
_SPEAKER_NAMES = re.compile(
    rf"(?:{_SPEAKER_OHMS})?(?:\d+(?:\.\d+)?W)?(?:LOUD)?(?:SPEAKER|HOPARL[OÖ]R)"
    rf"(?:{_SPEAKER_OHMS})?(?:\d+(?:\.\d+)?W)?"
)


class _Swing:
    """Whether a voltage goes up and down as a tone does: it has turned round twice within the
    last twentieth of a second, which is as low as anybody hears. A button makes it turn once."""

    _LEAST, _LONGEST = 0.04, 0.05

    def __init__(self) -> None:
        self._now = 0.0
        self._least = self._LEAST
        self._up = True
        self._from = 0.0
        self._far: float | None = None
        #: When it turned round, for the last four times up and down.
        self._turned: deque[float] = deque(maxlen=9)

    def follow(self, volts: float, h: float) -> None:
        self._now += h
        far = volts if self._far is None else self._far
        beyond = volts - far if self._up else far - volts
        if self._turned and self._now - self._turned[-1] >= self._LONGEST:
            self._turned.clear()  # a tone before this one
            self._least = self._LEAST
        if turns := beyond < -self._least:
            self._up = not self._up
            self._from = far
            self._turned.append(self._now)
        if beyond > 0 or turns or self._far is None:
            self._far = volts
            # Where a step overshoots a little it has not turned.
            self._least = max(self._LEAST, abs(volts - self._from) / 10)

    @property
    def heard(self) -> bool:
        return len(self._turned) > 1 and self._now - self._turned[-2] < self._LONGEST

    @property
    def hz(self) -> float | None:
        """Counted here and not in the trace, which keeps too few points for a tone."""
        times = (len(self._turned) - 1) // 2
        if not self.heard or times < 1:
            return None
        return times / (self._turned[-1] - self._turned[-1 - 2 * times])


def _speaker(part: PartView, ohms: str | None) -> PartModel:
    """A loudspeaker as the resistance its value gives, or 8 ohms."""
    a, b = (part.nodes[p] for p in part.pins)
    coil, swing = Resistor(a, b, max(float(ohms or 8), 1.0)), _Swing()

    def read(v: Volts) -> Reading:
        return Reading(v[a] - v[b], coil.currents(v)[0], "sounding" if swing.heard else "silent", hz=swing.hz)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        across = v[a] - v[b]
        if abs(across) > 0.3 and not swing.heard:
            yield "speaker-steady", {"volts": abs(across)}

    return PartModel("buzzer", [coil], read, notes=[] if ohms else ["speaker"], alarms=alarms,
                     hears=lambda v, h: swing.follow(v[a] - v[b], h))


def _load(part: PartView) -> PartModel:
    """What somebody plugs in at a terminal called "Load": it takes the current that is set, for as
    long as there are a few tenths of a volt to push it."""
    minus = 0
    plus = next(node for node in part.nodes.values() if node != minus)
    asked = [LOAD_AMPS_FIRST]

    def draw(value: float) -> None:
        asked[0] = value * LOAD_AMPS_MOST

    def law(at: Volts) -> Sequence[float]:
        amps = asked[0] * math.tanh(_ramp(at[0] - at[1], 0.03) / 0.3)
        return amps, -amps

    taken = Behaviour((plus, minus), law)
    return PartModel(
        "load", [taken], lambda v: Reading(v[plus] - v[minus], taken.currents(v)[0]),
        notes=["load"], controls=[Control(part.ref, "draw", LOAD_AMPS_FIRST / LOAD_AMPS_MOST, draw)],
    )


#: What a load can be set to take, and what it takes until then, in amperes.
LOAD_AMPS_MOST, LOAD_AMPS_FIRST = 1.0, 0.1


def plugged_in(part: PartView) -> PartModel | Unmodelled | None:
    """What is on the end of a plug or of loose wires, where the part's value names it and
    nothing else; None for any other. "MOTOR 12V" on a terminal is a motor's supply and stays
    a plug, and so does one that only mentions a motor: see ``names_a_load``."""
    if len(part.pins) == 2 and part.symbol in (None, "motor"):
        if _COIN_NAMES.fullmatch(part.text):
            return _motor(part, _COIN)
        if _PUMP_NAMES.fullmatch(part.text):
            return _motor(part, _PUMP)
    if len(part.pins) == 2 and part.symbol == "motor":
        if (fan := _FAN_NAMES.fullmatch(part.text)) is not None:
            return _fan(part, _FANS[fan[2]])
        if re.search(r"FAN|PUMP|VIBRA", part.text):
            return Unmodelled("plugged-in")  # Another one than these, and no FA-130 either.
    if len(part.pins) == 2 and (
        part.symbol == "motor"
        or (part.symbol is None and _MOTOR_NAMES.fullmatch(part.text))
    ):
        return _motor(part)
    if len(part.pins) == 2 and (coil := _SOLENOID_NAMES.fullmatch(part.text)) is not None:
        return _solenoid(part, coil[1] is not None)
    if part.symbol is None and len(part.pins) == 3 and _SERVO_NAMES.fullmatch(part.text):
        return _servo(part)
    if part.symbol is None and len(part.pins) == 2 and _BUZZER_NAMES.fullmatch(part.text):
        return _buzzer(part)
    if part.symbol is None and len(part.pins) == 2 and (
        named := _SPEAKER_NAMES.fullmatch(part.text)
    ):
        return _speaker(part, named[1] or named[2])
    if part.symbol is None and len(part.pins) == 2 and re.fullmatch(r"(OUTPUT)?LOAD\d*|Y[UÜ]K\d*", part.text) and (
        sorted(node == 0 for node in part.nodes.values()) == [False, True]
    ):
        return _load(part)
    return None


def names_a_load(value: str) -> bool:
    """Whether a plug's value speaks of something that turns, sounds or opens. "Motor board" may be what feeds
    the board or what the board drives; it is the wiring that says which."""
    return re.search(r"MOTOR|SERVO|PUMP|SPEAKER|HOPARL|S[OE]LENOID|VALVE", value.upper()) is not None


def way(first: bool, second: bool) -> str:
    """What an H-bridge does with its motor, by which of its two sides is up."""
    return ("braking" if second else "forwards") if first else "backwards" if second else "off"


def said_together(turns: Sequence[str]) -> str:
    """One word for what several motors do: their own where they agree, or that something turns."""
    if len(set(turns)) == 1:
        return turns[0]
    return "turning" if {"forwards", "backwards"} & set(turns) else ""


def _half_bridges(part: PartView) -> PartModel | Unmodelled:
    """L293D: four outputs that push or pull through its transistors, which keep a volt and
    more for themselves, and a diode from each to both supplies. The L293 has no diodes, and
    it and the SN754410 carry 1 A where the L293D carries 0.6 (TI's datasheets)."""
    logic, power = node_of(part, "VCC1", "VSS"), node_of(part, "VCC2", "VS")
    gnd = node_of(part, "GND")
    channels = [
        (node_of(part, f"EN{'12' if k < 3 else '34'}", f"{'1,2' if k < 3 else '3,4'}EN"),
         node_of(part, f"{k}A", f"IN{k}"), node_of(part, f"{k}Y", f"OUT{k}"))
        for k in (1, 2, 3, 4)
    ]
    if logic is None or power is None or gnd is None:
        return Unmodelled("pins-unnamed")
    limit = 0.6 if "L293D" in part.text else 1.0
    elements: list[Element] = [Resistor(logic, gnd, 200.0)]
    bridges: list[Behaviour] = []

    def law(at: Volts) -> Sequence[float]:
        enable, control, vcc1, vcc2, ground, out = at
        on = step(enable - ground - 1.5, 0.05) * step(vcc1 - ground - 4.0, 0.2)
        up = on * step(control - ground - 1.5, 0.05)
        # 1.4 V short of the supply and 1.2 V off ground at the limit, most of it there at
        # none, and no more than twice the limit.
        given = up * 2 * limit * math.tanh(_ramp(vcc2 - 0.8 - out, 0.03) / 1.2)
        taken = (on - up) * 2 * limit * math.tanh(_ramp(out - ground - 0.7, 0.03) / 0.95)
        return (0.0, 0.0, 0.0, given, -taken, taken - given)

    for enable, control, out in channels:
        if enable is None or control is None or out is None:
            return Unmodelled("pins-unnamed")
        bridge = Behaviour((enable, control, logic, power, gnd, out), law)
        bridges.append(bridge)
        elements.append(bridge)
        if re.match(r"L293D|SN754410", part.text):
            elements += [Diode(out, power, 1e-9, 2.5 * VT), Diode(gnd, out, 1e-9, 2.5 * VT)]

    def most(v: Volts) -> float:
        return max(abs(bridge.currents(v)[5]) for bridge in bridges)

    def ways(v: Volts) -> list[str]:
        """What each two outputs do with a motor between them; one from an output to a supply is
        a load like any other."""
        turns = []
        for a, b in ((0, 1), (2, 3)):
            given, back = (bridges[k].currents(v)[5] for k in (a, b))
            if max(abs(given), abs(back)) < 1e-3:
                continue
            if abs(given + back) > 0.1 * abs(given):
                return []
            turns.append(way(*(v[bridges[k].nodes[1]] - v[gnd] > 1.5 for k in (a, b))))
        return turns

    def read(v: Volts) -> Reading:
        powered = v[logic] - v[gnd] > 4.0
        amps = most(v)
        state = "unpowered" if not powered else "off" if amps <= 1e-3 else (
            said_together(turns) if (turns := ways(v)) else "conducting")
        return Reading(v[power] - v[gnd], amps, state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[logic] - v[gnd], True, 7.0)
        yield from supply_alarms(v[power] - v[gnd], True, 36.0)
        if (amps := most(v)) > limit:
            yield "over-current", {"amps": amps, "limit": limit, "peak": 2 * limit}

    outs = {out for _, _, out in channels}
    used = [(p, part.nodes[p]) for p in part.pins
            if any(part.nodes[p] in (e, c) and out not in part.open_nodes for e, c, out in channels)]
    return PartModel("driver", elements, read, max_watts=2.0, alarms=alarms, inputs=used,
                     drives=tuple(o for o in outs if o is not None),
                     power=(logic, power, gnd))


# ---------------------------------------------------------------------------
# An audio amplifier, and switches for signals
# ---------------------------------------------------------------------------


def _audio_amplifier(part: PartView) -> PartModel | Unmodelled:
    """LM386, by its datasheet's own drawing: the two inputs' emitters stand 150 ohms and
    1.35 kilohms apart, the output gives 15 kilohms' worth of that current twice over, and it
    rests at half the supply. A capacitor across the 1.35 k (pins 1 and 8) makes 20 into 200."""
    gains = [part.nodes[p] for p in part.pins if part.names[p] == "GAIN"]
    plus, minus = node_of(part, "IN+", "+IN"), node_of(part, "IN-", "-IN")
    supply, gnd = node_of(part, "VS", "VCC", "V+"), node_of(part, "GND")
    out = node_of(part, "VOUT", "OUT")
    if len(gains) != 2 or None in (plus, minus, supply, gnd, out):
        return Unmodelled("pins-unnamed")
    assert plus is not None and minus is not None and out is not None
    assert supply is not None and gnd is not None
    near, far = gains
    limit = 0.7

    def emitters(at: Volts) -> Sequence[float]:
        p, n, x, y = at
        return (0.0, 0.0, (x - n - 1.3) / 150.0, (y - p - 1.3) / 1.0)

    def output(at: Volts) -> Sequence[float]:
        n, x, ground, vs, o = at
        span = vs - ground
        alive = step(span - 3.0, 0.3)
        wanted = span / 2 + 30e3 * (x - n - 1.3) / 150.0
        # It stops a volt under the supply and a third of one off ground.
        bottom, top = 0.3, max(span - 1.0, 0.4)
        wanted = bottom + _ramp(wanted - bottom, 0.05)
        wanted = top - _ramp(top - wanted, 0.05)
        amps = alive * limit * math.tanh((wanted - (o - ground)) / (0.3 * limit))
        given = _ramp(amps, 1e-3)
        quiet = 4e-3 * alive
        return (0.0, 0.0, amps - given - quiet, given + quiet, -amps)

    stage = Behaviour((minus, near, gnd, supply, out), output)
    elements: list[Element] = [
        Resistor(plus, gnd, 50e3), Resistor(minus, gnd, 50e3), Resistor(near, far, 1350.0),
        Behaviour((plus, minus, near, far), emitters), stage,
    ]
    most = 22.0 if "N4" in part.text else 15.0

    def read(v: Volts) -> Reading:
        if v[supply] - v[gnd] < 3.0:
            return Reading(v[out] - v[gnd], None, "unpowered")
        return Reading(v[out] - v[gnd], -stage.currents(v)[4], "")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[supply] - v[gnd], True, most)

    return PartModel("amplifier", elements, read, max_watts=0.7, alarms=alarms,
                     power=(supply, gnd))


class _SignalSwitches(Powered):
    """Switches for signals inside a chip: which pairs of its pins are joined follows from its
    inputs. The pins' order is the supply, ground, the inputs, then each switch's two ends."""

    def __init__(
        self, vdd: int, vss: int, inputs: Sequence[int], ends: Sequence[tuple[int, int]], *,
        joined: Callable[[tuple[bool, ...]], Sequence[bool]], lowest: float,
        ohms: Callable[[float], float],
    ) -> None:
        super().__init__(
            vdd, vss, inputs, [node for pair in ends for node in pair],
            logic=lambda memory, _x: memory, drive=lambda _m, _x: (), memory=0,
            lowest=lowest, ohms=ohms,
        )
        self._joined = joined
        self._count = len(ends)

    def closed(self) -> Sequence[bool]:
        alive, levels, _, _ = self.state
        return self._joined(levels) if alive else [False] * self._count

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        count, g, s = len(self.nodes), self._g, self._s
        for k, on in enumerate(self.closed()):
            if on:
                i = 2 + len(self._in) + 2 * k
                a[s[i * count + i]] += g
                a[s[(i + 1) * count + i + 1]] += g
                a[s[i * count + i + 1]] -= g
                a[s[(i + 1) * count + i]] -= g

    def currents(self, v: Volts) -> tuple[float, ...]:
        out = [0.0] * len(self.nodes)
        for k, on in enumerate(self.closed()):
            if on:
                i = 2 + len(self._in) + 2 * k
                out[i] = self._g * (v[self.nodes[i]] - v[self.nodes[i + 1]])
                out[i + 1] = -out[i]
        return tuple(out)


def _signal_switches(part: PartView) -> PartModel | Unmodelled:
    """4066, four switches with a pin to close each, 4051, one of eight onto one, and 4053, three
    that each go to their X while their pin is low and to their Y while it is high."""
    vdd, vss = node_of(part, "VDD", "VCC"), node_of(part, "VSS", "GND")
    one_of_eight, three_ways = "4051" in part.text, "4053" in part.text
    fast = "74" in part.text[:4]
    # The CD4051 calls its address A, B and C, and its enable INH.
    names = [("S0", "A"), ("S1", "B"), ("S2", "C"), ("~E", "INH")] if one_of_eight else [
        ("A",), ("B",), ("C",), ("INH", "~E")] if three_ways else [
        (f"CTL{x}",) for x in "ABCD"]
    controls = [pin_of(part, *each) for each in names]
    pairs = (
        [("COM", f"A{k}") for k in range(8)] if one_of_eight
        else [(f"{x}COM", f"{x}{way}") for x in "ABC" for way in "XY"] if three_ways
        else [(f"{x}1", f"{x}2") for x in "ABCD"]
    )
    ends = [(node_of(part, x), node_of(part, y)) for x, y in pairs]
    found = [(x, y) for x, y in ends if x is not None and y is not None]
    if vdd is None or vss is None or None in controls or len(found) != len(pairs):
        return Unmodelled("pins-unnamed")

    def chosen(levels: tuple[bool, ...]) -> Sequence[bool]:
        if three_ways:
            return [not levels[3] and levels[k // 2] == bool(k % 2) for k in range(6)]
        if not one_of_eight:
            return levels
        s0, s1, s2, off = levels
        return [not off and k == s0 + 2 * s1 + 4 * s2 for k in range(8)]

    pins = [p for p in controls if p is not None]
    switches = _SignalSwitches(
        vdd, vss, [part.nodes[p] for p in pins], found, joined=chosen,
        lowest=2.0 if fast else 3.0,
        # On-resistance falls as the supply rises: some 470 ohms at 5 V for the 4000 series
        # and 125 at 15; the 74HC ones are nearer 70 at 5 V.
        ohms=(lambda volts: 350.0 / max(volts, 2.0)) if fast
        else (lambda volts: 470.0 * (5.0 / max(volts, 3.0)) ** 1.2),
    )
    most = 11.0 if fast else 18.0
    # The voltage a 4051's or a 4053's switches may pass goes down to its VEE, which is ground or below.
    under = node_of(part, "VEE") if one_of_eight or three_ways else None

    def read(v: Volts) -> Reading:
        on = any(switches.closed())
        state = "unpowered" if not switches.state[0] else "closed" if on else "open"
        return Reading(v[vdd] - v[vss], None, state)

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        low = v[vss] if under is None else min(v[vss], v[under])
        yield from supply_alarms(v[vdd] - low, switches.state[0], most)

    return PartModel("analog-switch", [switches], read, max_watts=0.5, alarms=alarms,
                     inputs=[(p, part.nodes[p]) for p in pins], power=(vdd, vss))


# ---------------------------------------------------------------------------
# Which model
# ---------------------------------------------------------------------------

type _Maker = Callable[[PartView], PartModel | Unmodelled]

#: Chips and three-legged parts, by what is printed on them.
_BY_VALUE: tuple[tuple[str, _Maker], ...] = (
    (r"([A-Z]{1,3})?7?55[56](?!\d)", _timer),
    (r"TL431", _tl431),
    (r"(ICL|LMC|MAX|TC|LTC|SI)?(7660|1044)(?!\d)|LT1054", _charge_pump),
    (r"ULN2[08]0[34]", _darlington_array),
    (r"(PC|EL|LTV|TLP)?(817|521)(?!\d)|4N(25|26|27|28|35|36|37)", _optocoupler),
    (r"L293|SN754410", _half_bridges),
    (r"LM386", _audio_amplifier),
    (r"HCSR04", _distance_sensor),
    (r"(LCD|WC|HD44780|QAPASS)?-?((16|20|8)X?0?[124]|HD44780)(?!\d|.*I2C)", _character_display),
    (r"(CD|HEF|HCF|MC1|(SN)?74HCT?)?40(51|53|66)(?!\d)", _signal_switches),
)


def model_for(part: PartView) -> PartModel | Unmodelled:
    """The model of a part that is not a connector or a source, or why there is none."""
    symbol = part.symbol
    archetype = part.footprint.body.archetype
    two = len(part.pins) == 2
    if symbol == "zener":
        return _diode(part)
    if symbol == "led" or archetype == "led-round":
        return _led(part)
    if symbol == "fuse" and two:
        return _fuse(part)
    if symbol == "buzzer":
        return _buzzer(part)
    if symbol == "inductor" and two:
        return _inductor(part)
    if symbol == "potentiometer" or archetype == "potentiometer":
        return _potentiometer(part)
    if (bridge := _bridge(part)) is not None:
        return bridge
    if symbol == "button":
        return _button(part, latches=False)
    if symbol == "switch":
        return _button(part, latches=True) if two else _changeover(part)
    if symbol == "relay" or archetype == "relay-box":
        return _relay(part)
    if archetype == "tactile-switch":
        return _button(part, latches=False)
    if symbol == "regulator":
        return _regulator(part)
    # A ball tilt switch is closed while it stands on its leads, as it does on a board on a
    # table; a reed closes when a magnet comes near.
    if two and re.match(r"SW520|TILT", part.text):
        return _button(part, latches=True, closed_at_first=True)
    if two and re.match(r"REED", part.text):
        return _button(part, latches=True)
    if archetype == "crystal-hc49":
        return Unmodelled("crystal")
    text = part.text
    if two and re.match(r"GL55\d\d|LDR", text):
        return _light_sensor(part)
    if two and re.match(r"NTC", text):
        return _thermistor(part)
    if two and archetype in ("axial-cylinder", "axial-upright"):
        if part.footprint.polarized or _zener_volts(part) is not None:
            return _diode(part)
        if _row(_DIODES, text) is not None:
            return _diode(part)
        if quantity(part.value, "ohms") is None and quantity(part.value, "henries") is not None:
            return _inductor(part)
        return _resistor(part)
    if two and archetype in ("radial-electrolytic", "disc-ceramic", "box-film"):
        return _capacitor(part)
    if two and archetype == "generic-box" and _BUZZER_NAMES.fullmatch(text):
        return _buzzer(part)
    if archetype in ("to92", "to220", "dip", "smd-adapter", "generic-box"):
        called = set(part.names.values())
        if {"CA", "CC"} & called or {"DIG1", "A", "B", "G"} <= called:
            return _led_group(part)
        if pairs := _numbered(part, "A", "K"):
            return _bar(part, pairs)
        if pairs := _numbered(part, "A", "B"):
            return _switch_block(part, pairs)
        for pattern, make in _BY_VALUE:
            if re.match(pattern, text):
                return make(part)
        for make in (_regulator, _thermometer, _digital, _amplifier, _bjt, _jfet, _mosfet):
            made = make(part)
            if not (isinstance(made, Unmodelled) and made.reason == "unknown-part"):
                return made
        if archetype == "generic-box" and {"A", "COM", "B"} == set(part.names.values()):
            return _changeover(part)
    if not part.value.strip():
        return Unmodelled("no-value")
    if two and re.fullmatch(r"\d+([.,]\d+)?[MK]HZ", text):
        return Unmodelled("crystal")
    return Unmodelled("unknown-part")


def is_supply_name(name: str) -> bool:
    """Whether a pin or a net of this name is where power comes IN: a positive rail by the
    model's own rule, or one of the names a raw supply goes by before it is a rail."""
    text = name.strip().upper()
    if supply_kind(text) == "positive":
        return True
    if re.fullmatch(r"\+?\d+(?:[.,]\d+)?V\d*|\+?\d+V\d+", text):
        return True
    return re.fullmatch(
        r"\+|V(IN|RAW|BAT|BUS|MOT|S|M|POS|SUP|UNREG)\+?|VSUPPLY|RAW|BAT(T|TERY)?\+?|PWR|POWER|"
        r"DC(_?IN)?\+?|IN\+|VIN\+|\+VIN|\+V", text
    ) is not None
