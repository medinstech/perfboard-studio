"""The ATmega328P around its processor: pins, timers, interrupts, serial, analog.

The chip on an Arduino Uno, a Nano and a Pro Mini, running the program somebody built for it.
``avr.py`` is the processor; this is every register a program talks to the world through.

IT KNOWS NO CIRCUIT. What its pins do comes out as :attr:`ATmega328P.moves`, each with the
cycle it happened on, and what is on them goes in through :meth:`ATmega328P.look`. Between the
two ``simulation.py`` keeps the clocks: the chip runs ahead of the circuit until a pin moves or
the program wants to read one, and then waits for the circuit to get there. ``slack`` is how
many cycles old a voltage may be when it is read.

WHAT IS LEFT OUT IS SAID. A register that does something here has code here. One that does
something on the real chip and nothing here puts a name in :attr:`ATmega328P.missing` the first
time a program uses it, and the window shows it; the program is never left to believe it.

I2C goes by whole bytes: whoever ``on_two_wire`` finds at an address is handed them, and where
it finds nobody the program sees what it does with the module unplugged.

Hangs off ``avr``, and ``simbus`` for what can answer.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from typing import Literal

from .avr import CYCLES, FLAG_I, PENDING, RAM, RAM_END, STOP, Cpu, Fault
from .simbus import OnPins, Tap, TwoWire
from .simline import WireEar

#: What a pin does to its net: nothing, holds it at one rail or the other, or a weak pull-up.
type PinState = Literal["in", "low", "high", "pullup"]

#: The chip's pins in the order ``moves`` numbers them: PB0-7, PC0-7, PD0-7. PC7 is not one.
PORTS = "BCD"
_PIN, _DDR, _PORT = (0x23, 0x26, 0x29), (0x24, 0x27, 0x2A), (0x25, 0x28, 0x2B)
_PCMSK = (0x6B, 0x6C, 0x6D)
_TIFR = (0x35, 0x36, 0x37)
_TIMSK = (0x6E, 0x6F, 0x70)
_PCIFR, _EIFR, _EIMSK, _EECR, _EEDR = 0x3B, 0x3C, 0x3D, 0x3F, 0x40
_GTCCR, _SPCR, _SPSR, _SPDR, _ACSR, _SMCR = 0x43, 0x4C, 0x4D, 0x4E, 0x50, 0x53
_MCUSR, _MCUCR, _SPMCSR, _WDTCSR, _CLKPR, _PCICR, _EICRA = 0x54, 0x55, 0x57, 0x60, 0x61, 0x68, 0x69
_ADCL, _ADCSRA, _ADCSRB, _ADMUX = 0x78, 0x7A, 0x7B, 0x7C
_ASSR, _TWBR, _TWSR, _TWDR, _TWCR = 0xB6, 0xB8, 0xB9, 0xBB, 0xBC
_UCSRA, _UCSRB, _UCSRC, _UBRRL, _UBRRH, _UDR = 0xC0, 0xC1, 0xC2, 0xC4, 0xC5, 0xC6

#: Every interrupt, first served first: (word address, flag register, flag bit, enable register,
#: enable bit, whether serving it clears the flag).
_INTERRUPTS: tuple[tuple[int, int, int, int, int, bool], ...] = (
    (0x02, _EIFR, 0, _EIMSK, 0, True), (0x04, _EIFR, 1, _EIMSK, 1, True),
    (0x06, _PCIFR, 0, _PCICR, 0, True), (0x08, _PCIFR, 1, _PCICR, 1, True),
    (0x0A, _PCIFR, 2, _PCICR, 2, True), (0x0C, _WDTCSR, 7, _WDTCSR, 6, True),
    (0x0E, 0x37, 1, 0x70, 1, True), (0x10, 0x37, 2, 0x70, 2, True), (0x12, 0x37, 0, 0x70, 0, True),
    (0x14, 0x36, 5, 0x6F, 5, True), (0x16, 0x36, 1, 0x6F, 1, True), (0x18, 0x36, 2, 0x6F, 2, True),
    (0x1A, 0x36, 0, 0x6F, 0, True),
    (0x1C, 0x35, 1, 0x6E, 1, True), (0x1E, 0x35, 2, 0x6E, 2, True), (0x20, 0x35, 0, 0x6E, 0, True),
    (0x22, _SPSR, 7, _SPCR, 7, True), (0x24, _UCSRA, 7, _UCSRB, 7, False),
    (0x26, _UCSRA, 5, _UCSRB, 5, False), (0x28, _UCSRA, 6, _UCSRB, 6, True),
    (0x2A, _ADCSRA, 4, _ADCSRA, 3, True), (0x30, _TWCR, 7, _TWCR, 0, False),
)
_ENABLES = frozenset(entry[3] for entry in _INTERRUPTS)

_NEVER = 1 << 62


class _Timer:
    """One of the three timers.

    Its count is worked out when it is wanted, from the cycle it was last set on. What it
    DOES on the way -- a flag, an interrupt, an edge on a PWM pin -- is a mark, a place in its
    period; ``due`` is the next one anybody would notice.
    """

    def __init__(
        self, chip: ATmega328P, number: int, base: int, wide: bool, outputs: tuple[int, int]
    ) -> None:
        self.chip = chip
        self.number = number
        self.wide = wide
        self.outputs = outputs
        self.tccra, self.tccrb, self.tcnt = base, base + 1, base + (4 if wide else 2)
        self.ocr = (base + 8, base + 10) if wide else (base + 3, base + 4)
        self.icr = base + 6
        self.tifr, self.timsk = _TIFR[number], _TIMSK[number]
        self.full = 0xFFFF if wide else 0xFF
        self.wipe()

    def wipe(self) -> None:
        self.every = 0  # cycles to a tick; 0 is stopped
        self.place = 0  # where in the period it was at tick ``since``
        self.since = 0
        self.seen = 0  # the last tick whose marks have been made
        self.over = False  # past its top, on the way to the end of its range
        self.compare = [0, 0]
        self.waiting: list[int | None] = [None, None]
        self.mode: tuple[str, str] = ("normal", "full")
        self.level: list[bool] = [False, False]
        self.temp = 0
        self.top = self.full
        self.period = self.full + 1
        self.stale()

    def stale(self) -> None:
        """Something it goes by was changed: what was worked out ahead no longer stands."""
        self._due: int | None = None
        self._quiet = 0  # no mark of any kind falls before this tick
        self._ahead: list[tuple[int, str, bool]] | None = None

    # -- its settings ------------------------------------------------------

    def _read_mode(self) -> tuple[str, str]:
        d = self.chip.d
        low = d[self.tccra] & 3
        if self.wide:
            return (
                ("normal", "full"), ("both", "255"), ("both", "511"), ("both", "1023"),
                ("clear", "ocr"), ("fast", "255"), ("fast", "511"), ("fast", "1023"),
                ("both", "icr"), ("both", "ocr"), ("both", "icr"), ("both", "ocr"),
                ("clear", "icr"), ("normal", "full"), ("fast", "icr"), ("fast", "ocr"),
            )[low | (d[self.tccrb] >> 1 & 12)]
        return (
            ("normal", "full"), ("both", "255"), ("clear", "ocr"), ("fast", "255"),
            ("normal", "full"), ("both", "ocr"), ("normal", "full"), ("fast", "ocr"),
        )[low | (d[self.tccrb] >> 1 & 4)]

    def _ticks(self, chosen: int) -> int:
        """How many cycles it takes for one, by what its clock is set to."""
        if self.number == 2:
            return (0, 1, 8, 32, 64, 128, 256, 1024)[chosen]
        if chosen > 5:
            self.chip.miss("timer-clock-pin")
        return (0, 1, 8, 64, 256, 1024, 0, 0)[chosen]

    def arrange(self, cycle: int) -> None:
        """Its registers were written: take the settings up from where the count is."""
        count, down = self.count(cycle)
        d = self.chip.d
        chosen = d[self.tccrb] & 7
        self.every = self._ticks(chosen)
        self.mode = self._read_mode()
        if self.mode[0] not in ("fast", "both"):
            self.compare = [
                was if new is None else new
                for was, new in zip(self.compare, self.waiting, strict=True)
            ]
            self.waiting = [None, None]
        self._measure()
        self.put(count, cycle, down)

    def _measure(self) -> None:
        kind, end = self.mode
        d = self.chip.d
        if end == "ocr":
            self.top = self.compare[0]
        elif end == "icr":
            self.top = d[self.icr] | d[self.icr + 1] << 8
        else:
            self.top = self.full if end == "full" else int(end)
        self.period = max(2 * self.top, 1) if kind == "both" else self.top + 1

    def put(self, count: int, cycle: int, down: bool = False) -> None:
        self.since = self.seen = cycle // self.every if self.every else 0
        self.over = count > self.top
        both = self.mode[0] == "both"
        if self.over and both:
            count, self.over = self.top, False
        self.place = (self.period - count) % self.period if both and down else count
        self.stale()
        self.chip.soon()

    def count(self, cycle: int) -> tuple[int, bool]:
        """The number in its counter, and whether it is on its way down."""
        place = self.place
        if self.every:
            place += cycle // self.every - self.since
        if self.over:
            return (place if place <= self.full else place - self.full - 1), False
        place %= self.period
        if self.mode[0] == "both" and place > self.top:
            return self.period - place, True
        return place, False

    # -- its marks ---------------------------------------------------------

    def _marks(self) -> list[tuple[int, str]]:
        """(place in the period, what happens there), in the order they happen."""
        kind, _ = self.mode
        out: list[tuple[int, str]] = []
        for which, name in enumerate("AB"):
            at = self.compare[which]
            if at > self.top:
                continue
            if kind == "both":
                out.append((at % self.period, "up" + name))
                out.append(((self.period - at) % self.period, "down" + name))
            else:
                out.append(((at + 1) % self.period, "match" + name))
        # The bottom comes after a match on the same tick: a PWM at its top stays on.
        out.append((0, "bottom"))
        if kind == "both":
            out.append((self.top % self.period, "top"))
        return sorted(out, key=lambda mark: mark[0])

    def _drives(self, which: int) -> int:
        """How a compare output is wired: 0 not at all, 1 toggles, 2 plain, 3 upside down."""
        how = self.chip.d[self.tccra] >> (6 - 2 * which) & 3
        if how == 1 and self.mode[0] in ("fast", "both") and (which or self.mode[1] != "ocr"):
            return 0
        return how

    def _matters(self, what: str) -> bool:
        d = self.chip.d
        kind = self.mode[0]
        if what == "bottom":
            return (
                bool(d[self.timsk] & (1 if self.mode[0] != "clear" else 0))
                or (self.top != self.full and self.mode[1] == "icr" and bool(d[self.timsk] & 32))
                or (kind in ("fast", "both") and (self.waiting != [None, None]
                                                 or self._driven(0) or self._driven(1)))
            )
        if what == "top":
            return self.waiting != [None, None]
        which = "AB".index(what[-1])
        return bool(d[self.timsk] & (2 << which)) or self._driven(which)

    def _driven(self, which: int) -> bool:
        """Whether an edge of a compare output reaches a pin that is an output."""
        port, bit = divmod(self.outputs[which], 8)
        return bool(self._drives(which)) and bool(self.chip.d[_DDR[port]] >> bit & 1)

    def due(self) -> int:
        """The cycle of the next mark that matters."""
        if self._due is None:
            self._due = _NEVER
            if self.every and self.over:
                self._due = (self.since + self.full + 1 - self.place) * self.every
            elif self.every:
                now = (self.place + self.seen - self.since) % self.period
                waits = [(at - now - 1) % self.period + 1 for at, _, shows in self._plan() if shows]
                if waits:
                    self._due = (self.seen + min(waits)) * self.every
        return self._due

    def _plan(self) -> list[tuple[int, str, bool]]:
        """Its marks, and whether each one matters."""
        if self._ahead is None:
            self._ahead = [(at, what, self._matters(what)) for at, what in self._marks()]
        return self._ahead

    def catch_up(self, cycle: int) -> None:
        """Make every mark up to ``cycle``."""
        if not self.every:
            return
        tick = cycle // self.every
        if tick < self._quiet:
            return
        while self.seen < tick:
            if self.over:
                end = self.since + self.full + 1 - self.place
                if tick < end:
                    self.seen = tick
                    return
                self.seen = self.since = end
                self.place = 0
                self.over = False
                self.stale()
                self.chip.raise_flag(self.tifr, 0)
                continue
            now = (self.place + self.seen - self.since) % self.period
            ahead = tick - self.seen
            marks = [((at - now - 1) % self.period + 1, k, what, shows)
                     for k, (at, what, shows) in enumerate(self._plan())]
            noticed = [wait for wait, _, _, shows in marks if shows]
            # Only as far as the next one that shows: what comes after may move with it.
            upto = min([ahead, *noticed])
            for wait, _, what, _ in sorted(marks):
                if wait <= upto:
                    self._make(what, (self.seen + (wait if wait == upto else upto)) * self.every)
            self.seen += upto
            self._due = None
            if self._changed:
                self._changed = False
                place = (self.place + self.seen - self.since) % self.period
                count = self.period - place if self.mode[0] == "both" and place > self.top else place
                down = self.mode[0] == "both" and place > self.top
                self._measure()
                self.since = self.seen
                self.over = count > self.top and self.mode[0] != "both"
                count = min(count, self.top) if not self.over else count
                self.place = (self.period - count) % self.period if down else count
                self.stale()
        if not self.over:
            now = (self.place + self.seen - self.since) % self.period
            self._quiet = self.seen + min((at - now - 1) % self.period + 1 for at, _, _ in self._plan())

    _changed = False

    def _make(self, what: str, cycle: int) -> None:
        chip = self.chip
        kind, end = self.mode
        if what == "bottom":
            if kind != "clear":
                chip.raise_flag(self.tifr, 0)
            if end == "icr" and kind != "both":
                chip.raise_flag(self.tifr, 5)
            if kind == "fast":
                self._take_compare()
                for which in (0, 1):
                    how = self._drives(which)
                    if how > 1:
                        self._edge(which, how == 2, cycle)
            return
        if what == "top":
            if end == "icr":
                chip.raise_flag(self.tifr, 5)
            self._take_compare()
            return
        which = "AB".index(what[-1])
        chip.raise_flag(self.tifr, 1 + which)
        how = self._drives(which)
        if not how:
            return
        if how == 1:
            if what[:4] != "down":
                self._edge(which, not self.level[which], cycle)
        elif kind == "both":
            full = self.compare[which] >= self.top
            on = what[:4] == "down"
            if full or self.compare[which] == 0:
                on = full
            self._edge(which, on if how == 2 else not on, cycle)
        else:
            on = how == 3
            if kind == "fast" and self.compare[which] >= self.top:
                return
            self._edge(which, on, cycle)

    def _take_compare(self) -> None:
        for which, new in enumerate(self.waiting):
            if new is not None:
                self.compare[which] = new
                self._changed = True
        self.waiting = [None, None]

    def _edge(self, which: int, high: bool, cycle: int) -> None:
        if self.level[which] != high:
            self.level[which] = high
            if self._driven(which):
                self.chip.pin_moved(self.outputs[which], cycle)

    def override(self, pin: int) -> bool | None:
        """The level a compare output holds a pin at, or None where it holds none."""
        for which in (0, 1):
            if self.outputs[which] == pin and self._drives(which):
                return self.level[which]
        return None

    # -- its registers -----------------------------------------------------

    def low_count(self, cycle: int) -> int:
        if self.every and not self.over and self.mode[0] != "both":
            count = (self.place + cycle // self.every - self.since) % self.period
        else:
            count = self.count(cycle)[0]
        self.temp = count >> 8
        return count & 255

    def flags(self, cycle: int) -> int:
        if self.every and cycle // self.every >= self._quiet and not self.chip.clocks_stopped:
            self.catch_up(cycle)
        return self.chip.d[self.tifr]

    def read(self, address: int, cycle: int) -> int:
        if address == self.tcnt:
            return self.low_count(cycle)
        if self.wide and address == self.icr:
            self.temp = self.chip.d[self.icr + 1]
            return self.chip.d[self.icr]
        return self.temp  # the high half, held since the low one was read

    def write(self, address: int, value: int, cycle: int) -> None:
        d = self.chip.d
        if address in (self.tccra, self.tccrb):
            before = [self._drives(k) for k in (0, 1)]
            d[address] = value
            self.arrange(cycle)
            for which in (0, 1):
                if self._drives(which) != before[which]:
                    self.chip.pin_moved(self.outputs[which], cycle)
            return
        if self.wide and address in (self.tcnt + 1, self.ocr[0] + 1, self.ocr[1] + 1, self.icr + 1):
            self.temp = value
            return
        if self.wide:
            value |= self.temp << 8
        if address == self.tcnt:
            self.put(value, cycle)
        elif address == self.icr and self.wide:
            d[self.icr], d[self.icr + 1] = value & 255, value >> 8
            self.arrange(cycle)
        else:
            which = self.ocr.index(address)
            d[address] = value & 255
            if self.wide:
                d[address + 1] = value >> 8
            self.waiting[which] = value
            self.stale()
            if self.mode[0] in ("fast", "both") and self.every:
                self.chip.soon()
            else:
                self.arrange(cycle)
                self.compare[which] = value
                self.waiting[which] = None
                self._measure()
                self.put(self.count(cycle)[0], cycle)

    @property
    def addresses(self) -> tuple[int, ...]:
        two = (self.tcnt, *self.ocr, *((self.icr,) if self.wide else ()))
        return (self.tccra, self.tccrb, *two, *((a + 1 for a in two) if self.wide else ()))


class ATmega328P:
    """The chip, running a program. ``hz`` is its clock."""

    hears_reads: frozenset[int]
    hears_writes: frozenset[int]
    wants_present = frozenset(_PIN)
    ram, ram_end = RAM, RAM_END
    #: Its interrupts, what the pins of the outside ones are, and how much its EEPROM holds.
    interrupts = _INTERRUPTS
    outside: Mapping[int, int] = {18: 0, 19: 1}
    eeprom_bytes = 1024
    #: Which chip it is, and what its oscillator was measured to need.
    signature_row: Mapping[int, int] = {0: 0x1E, 1: 0x80, 2: 0x95, 4: 0x0F}

    def __init__(self, flash: bytes, hz: int, *, watched: Sequence[int] = range(24)) -> None:
        """``watched`` is the pins with something on them: the rest move without a word."""
        self.hz = hz
        self._watched = frozenset(watched)
        self.cpu: Cpu = Cpu(flash, self)
        #: The peripherals' registers by their addresses on this chip.
        self.d: bytearray = self._registers()
        #: What the pins did and nobody has taken yet: (cycle, pin, what it does now).
        self.moves: deque[tuple[int, int, PinState | Callable[[], None]]] = deque()
        #: What the program sent on its serial port, and what waits to be sent to it.
        self.sent = bytearray()
        self.to_receive: deque[int] = deque()
        #: Names of what the program used and this chip has not got, in the order it did.
        self.missing: list[str] = []
        #: What is at an address on the I2C wires just now, for whoever put the chip in to say.
        self.on_two_wire: Callable[[int], TwoWire | None] = lambda _address: None
        #: Who hears a pin's pulses as they are, by the pin: their edges are moves only as far as a
        #: picture needs them, like those of ``lonely``.
        self.on_pulse: dict[int, Callable[[float, bool], None]] = {}
        #: Those of them that something else in the circuit is on too: they are moves as well.
        self.shared: frozenset[int] = frozenset()
        #: The pins that lead nowhere. Only a picture is made of them, so one that moves again
        #: within ``lonely_gap`` cycles does not have the circuit solved for it: it is ``late``.
        self.lonely: frozenset[int] = frozenset()
        self.lonely_gap = 0
        #: Nobody hears the SPI port, so its bits are not made one by one.
        self.unheard = False
        self.late: set[int] = set()
        self._shown_until = [0] * 24
        #: Who hears the bytes of the SPI port whole, where only such parts are on its wires.
        self.on_byte: Callable[[int], None] | None = None
        #: Asked first with a byte of the SPI port: whoever is selected and speaks itself answers
        #: with one, and the circuit has no part in it.
        self.on_exchange: Callable[[int], int | None] | None = None
        #: Two pins on which a program does I2C by itself, each with who follows them and which of
        #: the two it is: (SDA, SCL).
        self.ears: dict[int, tuple[WireEar, tuple[int, int]]] = {}
        #: The addresses nobody answered at, each with how often, and whether anybody ever did.
        self.unanswered: dict[int, int] = {}
        self.answered = False
        #: Every address called, after the two pins it was called over, SDA and SCL: how often,
        #: and how often somebody answered.
        self.calls: dict[tuple[int, int, int], list[int]] = {}
        #: Who writes down what is said on I2C and SPI, while anybody wants it.
        self.tap: Tap | None = None
        #: Whether the SPI port has sent a byte bit by bit, which no ``tap`` hears of.
        self.sent_by_bits = False
        #: How many bytes the program has sent on SPI.
        self.sent_spi = 0
        self.eeprom = bytearray(b"\xff" * self.eeprom_bytes)
        self.volts: list[float] = [0.0] * 24
        self.analog_only: list[float] = [0.0, 0.0]  # ADC6 and ADC7
        self.supply = 5.0
        self.reference = 5.0  # what the AREF pin is at, where something holds it
        #: The cycle the circuit has got to, and how far behind a reading of it may be.
        self.circuit_at = 0
        self.slack = 0
        #: Something out there moves a pin at this cycle: what a program reads after it must
        #: come from after it.
        self.known_until = _NEVER
        self.stirs = self.looks = 0
        #: How many times slower than ``hz`` the program made its own clock.
        self.divided = 1
        self._divide_ref = (0, 0.0)
        self._timers = self._own_timers()
        self._by_address: dict[int, _Timer] = {a: t for t in self._timers for a in t.addresses}
        reads = {a for t in self._timers for a in (t.tcnt, t.tcnt + t.wide)}
        reads |= {0x86, 0x87, *_TIFR, *_PIN, _UDR, _ACSR, _ADCL, _ADCL + 1, _SPDR, _SPSR}
        self._heard = self.hears_reads = frozenset(reads)
        self.hears_writes = frozenset(
            {*self._by_address, *_PIN, *_DDR, *_PORT, *_TIFR, *_ENABLES, _PCIFR, _EIFR, _EECR,
             _GTCCR, _SPDR, _SPSR, _ACSR, _SPMCSR, _WDTCSR, _CLKPR, _ADCSRA, _ADCSRB, _ASSR,
             _TWCR, _UCSRA, _UCSRC, _UBRRL, _UDR, _MCUCR, _EICRA, *_PCMSK}
        )
        self._events: list[tuple[int, int, bool, Callable[[int], None]]] = []
        self._count = 0
        self._state: list[PinState] = ["in"] * 24
        self._high = [False] * 24
        #: What each port reads as, until one of its pins changes.
        self._levels: list[int | None] = [None] * 3
        self._asleep = False
        self._stopped_clocks: list[int] | None = None
        self.reset(0x01)

    def _registers(self) -> bytearray:
        return self.cpu.d

    def _own_timers(self) -> tuple[_Timer, ...]:
        return (
            _Timer(self, 0, 0x44, False, (24 - 8 + 6, 24 - 8 + 5)),
            _Timer(self, 1, 0x80, True, (1, 2)),
            _Timer(self, 2, 0xB0, False, (3, 24 - 8 + 3)),
        )

    # -- resetting ---------------------------------------------------------

    def reset(self, why: int = 0x02) -> None:
        """Start again: 1 power came on, 2 the reset pin, 8 the watchdog."""
        cycle = self.cpu.x[CYCLES]
        self._row_asked = False
        self.cpu.reset()
        d = self.d
        d[_MCUSR] = why
        d[_UCSRA], d[_UCSRC] = 0x20, 0x06
        d[_TWSR], d[_TWDR] = 0xF8, 0xFF
        self._events.clear()
        self._spoken_to: TwoWire | None = None
        for timer in self._timers:
            timer.wipe()
            timer.since = timer.seen = 0
        self._asleep = False
        self._stopped_clocks = None
        self._divide(1, cycle)
        self._received: deque[int] = deque()
        self._shifting: int | None = None
        self._buffered: int | None = None
        self._line_free = 0
        self._frame_from: int | None = None
        self._line: list[tuple[int, bool]] = []
        self._adc_first = True
        self._adc_low = 0
        self._adc_high = 0
        self._spi_in = 0
        self._bits: dict[int, bool] = {}
        self._watchdog_from = cycle
        self._watchdog_unlocked = 0
        self._clock_unlocked = 0
        self._eeprom_unlocked = 0
        for ear, _ in self.ears.values():
            ear.reset()
        for pin in range(24):
            self.pin_moved(pin, cycle)

    # -- time --------------------------------------------------------------

    @property
    def cycle(self) -> int:
        return self.cpu.x[CYCLES]

    def seconds(self, cycle: int) -> float:
        at, t = self._divide_ref
        return t + (cycle - at) * self.divided / self.hz

    def cycle_at(self, seconds: float) -> int:
        at, t = self._divide_ref
        return at + round((seconds - t) * self.hz / self.divided)

    def _divide(self, by: int, cycle: int) -> None:
        self._divide_ref = (cycle, self.seconds(cycle))
        self.divided = by
        self.soon()

    def at(self, cycle: int, do: Callable[[int], None], *, present: bool = False) -> None:
        """Have ``do`` called when the clock gets to ``cycle``; ``present`` for one that looks
        at the circuit, which has to have got there too."""
        self._count += 1
        self._events.append((cycle, self._count, present, do))
        self._events.sort(key=lambda event: event[:2])
        self.soon()

    def soon(self) -> None:
        """Something may be due earlier than was thought: look again."""
        self.cpu.x[STOP] = 0

    def run(self, until: int) -> None:
        """Go on to about cycle ``until``: past it by a path's length, or short of it where a
        pin moved or the program wants a voltage the circuit has not got to."""
        cpu, x = self.cpu, self.cpu.x
        while x[CYCLES] < until and not self.moves:
            now = x[CYCLES]
            while self._events and self._events[0][0] <= now:
                cycle, _, present, do = self._events[0]
                if present and not self.present(cycle):
                    return
                del self._events[0]
                do(cycle)
            if self._stopped_clocks is None:
                for timer in self._timers:
                    timer.catch_up(now)
            self._watch(now)
            if x[PENDING]:
                self._asleep = False
                self._start_clocks(now)
                if x[FLAG_I]:
                    self._serve()
            if self.moves:
                return
            stop = min(until, self._events[0][0] if self._events else _NEVER, self._watchdog_due())
            if self._stopped_clocks is None:
                stop = min(stop, *(timer.due() for timer in self._timers))
            if self._asleep:
                x[CYCLES] = max(x[CYCLES], stop)
                if self.listens and not self._near(x[CYCLES]):
                    return
                continue
            x[STOP] = max(stop, x[CYCLES] + 1)
            pc = cpu.pc
            cpu.run()
            if cpu.pc == pc and x[CYCLES] == now and not self.present(now):
                return

    def _near(self, cycle: int) -> bool:
        return cycle - self.circuit_at <= self.slack and cycle <= self.known_until

    def present(self, cycle: int) -> bool:
        """Whether a pin can be read now: every move of its own has reached the circuit, and
        the circuit is no further behind than it may be."""
        return not self.moves and self._near(cycle)

    def counts_up(self, address: int) -> int:
        timer = self._by_address[address]
        plain = timer.mode[0] in ("normal", "fast") and timer.top == 255 and not timer.over
        return timer.every if plain and not self.clocks_stopped else 0

    def present_until(self) -> int:
        return min(self.circuit_at + self.slack, self.known_until)

    @property
    def listens(self) -> bool:
        """Whether an edge on a pin interrupts it, so that it must hear of each in time."""
        d = self.d
        return bool(d[_EIMSK] & 3 or d[_PCICR] & 7 or d[0x6F] & 32)

    # -- interrupts --------------------------------------------------------

    def raise_flag(self, register: int, bit: int) -> None:
        self.d[register] |= 1 << bit
        self._weigh()

    def _weigh(self) -> None:
        """Whether any interrupt is waiting."""
        d = self.d
        for _, f, fb, e, eb, _ in self.interrupts:
            if d[f] >> fb & 1 and d[e] >> eb & 1:
                self.cpu.x[PENDING] = 1
                self.soon()
                return
        self.cpu.x[PENDING] = 0

    def _serve(self) -> None:
        d = self.d
        for vector, f, fb, e, eb, clears in self.interrupts:
            if d[f] >> fb & 1 and d[e] >> eb & 1:
                if clears:
                    d[f] &= ~(1 << fb) & 255
                if e == _WDTCSR and d[_WDTCSR] & 8:
                    d[_WDTCSR] &= ~0x40 & 255  # next time it resets the chip
                self.cpu.interrupt(vector)
                break
        self._weigh()

    def sleep(self) -> None:
        d = self.d
        if not d[_SMCR] & 1:
            return
        self._asleep = True
        if d[_SMCR] >> 1 & 7 > 1 and self._stopped_clocks is None:
            now = self.cycle
            for timer in self._timers:
                timer.catch_up(now)
            self._stopped_clocks = [timer.count(now)[0] for timer in self._timers]

    @property
    def clocks_stopped(self) -> bool:
        return self._stopped_clocks is not None

    def _start_clocks(self, now: int) -> None:
        if self._stopped_clocks is not None:
            counts, self._stopped_clocks = self._stopped_clocks, None
            for timer, count in zip(self._timers, counts, strict=True):
                timer.put(count, now)

    # -- the watchdog ------------------------------------------------------

    def kick(self, cycle: int) -> None:
        self._watchdog_from = cycle

    def _watchdog_due(self) -> int:
        d = self.d[_WDTCSR]
        if not d & 0x48:
            return _NEVER
        steps = (d & 7) | (d >> 2 & 8)
        return self._watchdog_from + int(0.016 * 2 ** min(steps, 9) * self.hz / self.divided)

    def _watch(self, now: int) -> None:
        if now < self._watchdog_due():
            return
        self._watchdog_from = now
        d = self.d
        if d[_WDTCSR] & 0x40:
            self.raise_flag(_WDTCSR, 7)
        else:
            self.reset(0x08)

    # -- pins --------------------------------------------------------------

    def pin_state(self, pin: int) -> PinState:
        d = self.d
        port, bit = divmod(pin, 8)
        if pin == 17 and d[_UCSRB] & 8:
            return "high" if self._bits.get(17, True) else "low"
        if d[_DDR[port]] >> bit & 1:
            level: bool | None = None
            if pin in (3, 5) and d[_SPCR] & 0x40:
                level = self._bits.get(pin, bool(d[_SPCR] & 8) if pin == 5 else False)
            else:
                for timer in self._timers:
                    level = timer.override(pin) if level is None else level
            if level is None:
                level = bool(d[_PORT[port]] >> bit & 1)
            return "high" if level else "low"
        pulled = d[_PORT[port]] >> bit & 1 and not d[_MCUCR] & 0x10
        return "pullup" if pulled else "in"

    def puts_out(self, pin: int) -> bool:
        """Whether a pin is up as far as the chip has a say in it."""
        return self._state[pin] in ("high", "pullup")

    def pin_moved(self, pin: int, cycle: int) -> None:
        """Look again at what a pin does, and pass it on if that changed."""
        now = self.pin_state(pin)
        if now != (was := self._state[pin]):
            self._state[pin] = now
            self._levels[pin >> 3] = None
            if pin in self.ears:
                self._wires_moved(pin)
                return
            if pin in self.on_pulse and {was, now} == {"high", "low"}:
                self.on_pulse[pin](self.seconds(cycle), now == "high")
                drawn = pin not in self.shared
            else:
                drawn = pin in self.lonely and not self.listens
            if drawn and not self._is_shown(pin, cycle):
                self.late.add(pin)
                return
            if pin in self._watched:
                self.moves.append((cycle, pin, now))
                self.soon()

    def _is_shown(self, pin: int, cycle: int) -> bool:
        """Whether a picture of the run needs what a pin does now."""
        if cycle < self._shown_until[pin]:
            return False
        self._shown_until[pin] = cycle + self.lonely_gap
        return True

    def caught_up(self, cycle: int) -> list[int]:
        """The pins of ``late`` whose last move is to be shown by now, which they then are."""
        due = [pin for pin in self.late if pin in self.lonely or self._is_shown(pin, cycle)]
        self.late.difference_update(due)
        return due

    def _draw_byte(self, value: int, cycle: int, lasts: int, rest: bool) -> None:
        """Let a picture show that a byte went by which nobody in the circuit has to hear."""
        for pin, during in ((5, not rest), (3, value > 0)):
            if pin in self._watched and during != (self._state[pin] == "high") and self._is_shown(
                    pin, cycle):
                self.moves.append((cycle, pin, "high" if during else "low"))
                self.at(cycle + lasts, lambda c, pin=pin: self._as_it_is(pin, c))  # type: ignore[misc]
                self.soon()

    def _as_it_is(self, pin: int, cycle: int) -> None:
        self.moves.append((cycle, pin, self._state[pin]))
        self.soon()

    def follow(self, data: int, clock: int, find: Callable[[int], TwoWire | None]) -> None:
        """Have somebody follow the I2C a program does by itself on these two pins, where
        ``find`` says who is at an address."""
        ear = WireEar(lambda address, reading: self._calls(address, reading, find, (data, clock)),
                      self._told_two_wire)
        self.ears[data] = self.ears[clock] = (ear, (data, clock))

    def _wires_moved(self, pin: int) -> None:
        ear, wires = self.ears[pin]
        ear.moved(*(self._let_go(wire) for wire in wires))
        for wire in wires:
            self._levels[wire >> 3] = None

    def _let_go(self, pin: int) -> bool:
        """Whether a wire is up as far as the chip has a say in it: it holds it there, or leaves
        it to what the circuit does with it."""
        return self.puts_out(pin) or (self._state[pin] == "in" and self._high[pin])

    def look(self, volts: Sequence[float], cycle: int) -> None:
        """What is on the pins at ``cycle``: the circuit has got that far."""
        self.circuit_at = cycle
        self.volts[:] = volts
        d = self.d
        self._frame_over(cycle)
        low, high = 0.3 * self.supply, 0.6 * self.supply
        for port in range(3):
            changed = 0
            for bit in range(8):
                pin = port * 8 + bit
                was = self._high[pin]
                if pin in self._watched and pin not in self.lonely:
                    now = volts[pin] > (low if was else high)
                else:
                    # Nothing is on it, so it is where the chip itself puts it.
                    now = self._state[pin] in ("high", "pullup")
                if now != was:
                    self._high[pin] = now
                    self._levels[port] = None
                    changed |= 1 << bit
                    if pin in self.outside:
                        self._external(self.outside[pin], now)
                    if pin == 16:
                        self._line_moved(now, cycle)
                    # With ICR1 as its top the timer has no capture: the pin is let go of.
                    first = self._timers[1]
                    capture = first.wide and first.every and first.mode[1] != "icr"
                    if pin == 0 and capture and bool(d[0x81] & 0x40) == now:
                        count = self._timers[1].count(self.cycle)[0]
                        d[0x86], d[0x87] = count & 255, count >> 8
                        self.raise_flag(_TIFR[1], 5)
            if changed & d[_PCMSK[port]]:
                self.raise_flag(_PCIFR, port)
        for pin, which in self.outside.items():
            if not d[_EICRA] >> 2 * which & 3 and d[_EIMSK] >> which & 1 and not self._high[pin]:
                self.raise_flag(_EIFR, which)

    def _external(self, which: int, now: bool) -> None:
        how = self.d[_EICRA] >> 2 * which & 3
        if how == 1 or how == (3 if now else 2):
            self.raise_flag(_EIFR, which)

    # -- registers ---------------------------------------------------------

    def miss(self, name: str) -> None:
        if name not in self.missing:
            self.missing.append(name)

    def read(self, address: int, cycle: int) -> int:
        d = self.d
        if address < 32 or 0x5D <= address <= 0x5F:
            raise Fault("program-register", self.cpu.pc)
        if address in _PIN:
            self.looks += 1
            return self._port_level(_PIN.index(address))
        if address in self._heard:
            self.stirs += 1
        timer = self._by_address.get(address)
        if timer is not None and address in self._heard:
            return timer.read(address, cycle)
        if address in _TIFR:
            return self._timers[_TIFR.index(address)].flags(cycle)
        if address == _UDR:
            if self._received:
                value = self._received.popleft()
                if not self._received:
                    d[_UCSRA] &= ~0x80 & 255
                self._weigh()
                return value
            return 0
        elif address == _SPDR:
            d[_SPSR] &= ~0x80 & 255
            return self._spi_in
        elif address == _ADCL:
            self._adc_high = d[_ADCL + 1]
            return d[_ADCL]
        elif address == _ACSR:
            self.miss("comparator")
        return d[address]

    def reader(self, address: int) -> Callable[[int], int]:
        """What ``read`` does, with the looking up done: ``delay`` reads a timer's count and
        its flags half a million times a second."""
        timer = self._by_address.get(address)
        if timer is not None and address == timer.tcnt:
            return timer.low_count
        if address in _TIFR:
            return self._timers[_TIFR.index(address)].flags
        if address in _PIN:
            port = _PIN.index(address)
            return lambda _cycle: self._port_level(port)
        return lambda cycle: self.read(address, cycle)

    def _port_level(self, port: int) -> int:
        """The eight pins of a port as a program reads them. Kept from one reading to the next:
        a program waiting for a pin reads it a million times a second."""
        level = self._levels[port]
        if level is None:
            level = self._levels[port] = sum(
                1 << bit for bit in range(8) if self._level(port * 8 + bit)
            )
        return level

    def _level(self, pin: int) -> bool:
        if pin == 15:
            return False
        if pin in self.ears:
            ear, (data, _) = self.ears[pin]
            return self._let_go(pin) and not (pin == data and ear.pulls)
        if pin in self._watched and pin not in self.lonely:
            return self._high[pin]
        return self._state[pin] in ("high", "pullup")

    def set_bit(self, address: int, bit: int, on: bool, cycle: int) -> None:
        mask = 1 << bit
        if address in _PIN or address in _TIFR or address in (_PCIFR, _EIFR):
            if on:
                self.write(address, mask, cycle)
            return
        was = self.d[address]
        self.write(address, was | mask if on else was & ~mask, cycle)

    def write(self, address: int, value: int, cycle: int) -> None:
        d = self.d
        if address < 32 or 0x5D <= address <= 0x5F:
            raise Fault("program-register", self.cpu.pc)
        timer = self._by_address.get(address)
        if timer is not None and address in (timer.tccra, timer.tccrb) and d[address] == value:
            # As it was: Arduino's digitalRead takes the PWM off its pin every time it looks.
            return
        if address not in _PORT and address not in _DDR and address not in _PIN:
            self.stirs += 1
        if timer is not None:
            timer.catch_up(cycle)
            timer.write(address, value, cycle)
        elif address in _PORT or address in _DDR or address in _PIN:
            self._write_port(address, value, cycle)
            return
        elif address in _TIFR:
            self._timers[_TIFR.index(address)].catch_up(cycle)
            d[address] &= ~value & 255
            self._weigh()
        elif address in (_PCIFR, _EIFR):
            d[address] &= ~value & 255
            self._weigh()
        elif address in _TIMSK:
            self._timers[_TIMSK.index(address)].catch_up(cycle)
            d[address] = value
            self._timers[_TIMSK.index(address)].stale()
            self._weigh()
            self.soon()
        elif address == _UDR:
            self._send(value, cycle)
        elif address in (_UCSRA, _UCSRB, _UCSRC, _UBRRL):
            self._write_serial(address, value, cycle)
        elif address == _ADCSRA:
            self._write_adc(value, cycle)
        elif address == _ADCSRB:
            d[address] = value
        elif address == _EECR:
            self._write_eeprom(value, cycle)
        elif address in (_SPCR, _SPDR, _SPSR):
            self._write_spi(address, value, cycle)
        elif address == _TWCR:
            self._write_two_wire(value, cycle)
        elif address == _WDTCSR:
            if value & 0x18 == 0x18:
                self._watchdog_unlocked = cycle + 4
                d[address] = d[address] & 0x67 | value & 0x18
            elif cycle <= self._watchdog_unlocked + 4:
                d[address] = value & 0x6F | d[address] & ~value & 0x80
                self._watchdog_from = cycle
            else:
                d[address] = d[address] & 0x2F | value & 0x40
            self._weigh()
            self.soon()
        elif address == _CLKPR:
            if value == 0x80:
                self._clock_unlocked = cycle + 8
            elif cycle <= self._clock_unlocked:
                d[address] = value & 15
                self._divide(1 << min(value & 15, 8), cycle)
        elif address == _MCUCR:
            d[address] = value
            for pin in range(24):
                self.pin_moved(pin, cycle)
        elif address == _GTCCR:
            if value & 3:
                self.miss("timer-sync")
        elif address == _ACSR:
            d[address] = value
            if value & 0x7F:
                self.miss("comparator")
        elif address == _ASSR:
            d[address] = value & 0x60
            if value & 0x20:
                self.miss("timer-crystal")
        elif address == _SPMCSR:
            # Asked for its signature row, it is done by the time anybody looks here again.
            self._row_asked = value == 0x21
            if not self._row_asked:
                self.miss("flash-writing")
        else:
            d[address] = value
            if address in _ENABLES:
                self._weigh()
                self.soon()

    def signature(self, address: int) -> int | None:
        if not self._row_asked:
            return None
        self._row_asked = False
        return self.signature_row.get(address & 31, 255)

    def _write_port(self, address: int, value: int, cycle: int) -> None:
        d = self.d
        if address in _PIN:
            address += 2
            value ^= d[address]
        changed = d[address] ^ value
        d[address] = value
        if not changed:
            return
        self.stirs += 1
        port = (address - 0x23) // 3
        for bit in range(8):
            if changed >> bit & 1:
                self.pin_moved(port * 8 + bit, cycle)
        if address in _DDR:
            for timer in self._timers:
                timer.stale()  # a PWM output that was nobody's business may be somebody's now
            self.soon()

    # -- the serial port ---------------------------------------------------

    @property
    def _bit_cycles(self) -> int:
        d = self.d
        rate = (d[_UBRRL] | (d[_UBRRH] & 15) << 8) + 1
        return rate * (8 if d[_UCSRA] & 2 else 16)

    @property
    def baud(self) -> float:
        return self.hz / self.divided / self._bit_cycles

    @property
    def _frame_bits(self) -> int:
        c = self.d[_UCSRC]
        return 7 + (c >> 1 & 3) + (1 if c & 0x20 else 0) + (1 if c & 8 else 0)

    def _write_serial(self, address: int, value: int, cycle: int) -> None:
        d = self.d
        if address == _UCSRA:
            d[address] = d[address] & ~(value & 0x40) & 0xFC | value & 3
        else:
            d[address] = value
        if address == _UCSRC and value & 0xC0:
            self.miss("serial-synchronous")
        if address == _UCSRB:
            self.pin_moved(17, cycle)
            self.listen()
        self._weigh()
        self.soon()

    def _send(self, value: int, cycle: int) -> None:
        d = self.d
        if not d[_UCSRB] & 8:
            return
        if self._shifting is None:
            self._shift_out(value, cycle)
        elif self._buffered is None:
            self._buffered = value
            d[_UCSRA] &= ~0x20 & 255
        self._weigh()

    def _shift_out(self, value: int, cycle: int) -> None:
        self._shifting = value
        bit = self._bit_cycles
        if 17 in self._watched:
            size = 5 + (self.d[_UCSRC] >> 1 & 3)
            line = [False, *(bool(value >> k & 1) for k in range(size)), True]
            for k, high in enumerate(line):
                if k == 0 or high != line[k - 1]:
                    self.at(cycle + k * bit, lambda c, high=high: self._put(17, high, c))  # type: ignore[misc]
        self.at(cycle + self._frame_bits * bit, self._shifted)

    def _put(self, pin: int, high: bool, cycle: int) -> None:
        self._bits[pin] = high
        self.pin_moved(pin, cycle)

    def _shifted(self, cycle: int) -> None:
        if self._shifting is not None:
            self.sent.append(self._shifting)
        self._shifting = None
        if self._buffered is not None:
            value, self._buffered = self._buffered, None
            self._shift_out(value, cycle)
            self.d[_UCSRA] |= 0x20
        else:
            self.d[_UCSRA] |= 0x40
        self._weigh()

    def receive(self, data: bytes) -> None:
        """Bytes sent to the program, one frame after another as its port is set."""
        self.to_receive.extend(data)
        self.listen()

    def _line_moved(self, high: bool, cycle: int) -> None:
        """The receiving pin went up or down in the circuit. Down with nothing on its way is
        the start of a frame."""
        if self._frame_from is not None:
            self._line.append((cycle, high))
        elif not high and self.d[_UCSRB] & 16:
            self._frame_from = cycle
            self._line = [(cycle, False)]

    def _frame_over(self, cycle: int) -> None:
        """Read a frame off the edges it was made of, once the circuit is past the middle of
        its stop bit. It goes the way typed bytes do, one frame's time to each: the circuit may
        come up to several at once."""
        start, bit = self._frame_from, self._bit_cycles
        if start is None or cycle < start + (self._frame_bits - 0.5) * bit:
            return
        value = 0
        for k in range(5 + (self.d[_UCSRC] >> 1 & 3)):
            middle = start + (k + 1.5) * bit
            if next(high for at, high in reversed(self._line) if at <= middle):
                value |= 1 << k
        self._frame_from = None
        self.receive(bytes([value]))

    def listen(self) -> None:
        if self.to_receive and self.d[_UCSRB] & 16 and self._line_free <= self.cycle:
            self._line_free = self.cycle + self._frame_bits * self._bit_cycles
            self.at(self._line_free, self._arrived)

    def _arrived(self, _cycle: int) -> None:
        d = self.d
        if self.to_receive and d[_UCSRB] & 16:
            value = self.to_receive.popleft()
            if len(self._received) < 2:
                self._received.append(value)
                self.raise_flag(_UCSRA, 7)
            else:
                d[_UCSRA] |= 8
        self._line_free = 0
        self.listen()

    # -- analog in ---------------------------------------------------------

    def _write_adc(self, value: int, cycle: int) -> None:
        d = self.d
        was = d[_ADCSRA]
        busy = was & 0x40
        flag = was & 0x10 & ~value
        d[_ADCSRA] = value & 0xEF | flag | (busy if value & 0x80 else 0)
        if not value & 0x80:
            self._adc_first = True
            d[_ADCSRA] &= ~0x40 & 255
        elif value & 0x40 and not busy:
            self._convert(cycle)
        if value & 0x20 and d[_ADCSRB] & 7:
            self.miss("adc-trigger")
        self._weigh()

    def _convert(self, cycle: int) -> None:
        d = self.d
        each = 1 << max(d[_ADCSRA] & 7, 1)
        first = self._adc_first
        self._adc_first = False
        chosen = d[_ADMUX]
        self.at(cycle + int((13.5 if first else 1.5) * each), lambda c: self._sample(chosen),
                present=True)
        self.at(cycle + (25 if first else 13) * each, self._converted)

    def _sample(self, chosen: int) -> None:
        channel = chosen & 15
        reference = (self.reference, self.supply, 0.0, 1.1)[chosen >> 6]
        if chosen >> 6 == 2:
            self.miss("adc-reference")
        if channel < 6:
            volts = self.volts[8 + channel]
        elif channel < 8:
            volts = self.analog_only[channel - 6]
        else:
            volts = {8: 0.314, 14: 1.1}.get(channel, 0.0)
        ratio = volts / reference if reference > 0.1 else 0.0
        self._adc_low = max(0, min(1023, int(ratio * 1024)))

    def _converted(self, cycle: int) -> None:
        d = self.d
        if not d[_ADCSRA] & 0x80:
            return
        value = self._adc_low << (6 if d[_ADMUX] & 0x20 else 0)
        d[_ADCL], d[_ADCL + 1] = value & 255, value >> 8
        d[_ADCSRA] &= ~0x40 & 255
        self.raise_flag(_ADCSRA, 4)
        if d[_ADCSRA] & 0x20 and not d[_ADCSRB] & 7:
            d[_ADCSRA] |= 0x40
            self._convert(cycle)

    # -- EEPROM ------------------------------------------------------------

    def _write_eeprom(self, value: int, cycle: int) -> None:
        d = self.d
        at = (d[0x41] | d[0x42] << 8) % self.eeprom_bytes
        if value & 8:
            self.miss("eeprom-interrupt")
        if value & 1:
            d[_EEDR] = self.eeprom[at]
            self.cpu.x[CYCLES] += 4
        if value & 2 and cycle <= self._eeprom_unlocked and not d[_EECR] & 2:
            self.eeprom[at] = d[_EEDR]
            d[_EECR] = 2
            self.at(cycle + int(0.0034 * self.hz / self.divided), self._eeprom_written)
        elif value & 4:
            self._eeprom_unlocked = cycle + 6
            d[_EECR] = d[_EECR] & 2 | 4
        else:
            d[_EECR] = d[_EECR] & 2

    def _eeprom_written(self, _cycle: int) -> None:
        self.d[_EECR] &= ~2 & 255

    # -- SPI and I2C -------------------------------------------------------

    def _write_spi(self, address: int, value: int, cycle: int) -> None:
        d = self.d
        if address == _SPSR:
            d[address] = d[address] & 0xFE | value & 1
            return
        if address == _SPCR:
            d[address] = value
            if value & 0x50 == 0x40:
                self.miss("spi-slave")
            for pin in (3, 5):
                self.pin_moved(pin, cycle)
            self._weigh()
            return
        if d[_SPCR] & 0x50 != 0x50:
            return
        self.sent_spi += 1
        d[_SPSR] &= ~0x80 & 255
        bit = (4, 16, 64, 128)[d[_SPCR] & 3] >> (d[_SPSR] & 1)
        rest, late = bool(d[_SPCR] & 8), bool(d[_SPCR] & 4)
        order = range(8) if d[_SPCR] & 0x20 else range(7, -1, -1)

        def turned(byte: int) -> int:
            return sum((byte >> which & 1) << 7 - k for k, which in enumerate(order)) if (
                d[_SPCR] & 0x20) else byte

        if self.on_exchange is not None and (came := self.on_exchange(turned(value))) is not None:
            self._spi_in = turned(came)
            self._draw_byte(value, cycle, 8 * bit, rest)
            self.at(cycle + 8 * bit + 1, lambda c: self.raise_flag(_SPSR, 7))
            return
        if self.on_byte is not None:
            self.on_byte(turned(value))
            self._draw_byte(value, cycle, 8 * bit, rest)
            self._spi_in = 255 if self._high[4] else 0
            self.at(cycle + 8 * bit + 1, lambda c: self.raise_flag(_SPSR, 7))
            return
        if self.unheard:
            if self.tap is not None:
                self.tap.exchanged("", turned(value))
            self._spi_in = 255 if self._level(4) else 0
            self._put(3, bool(value >> order[0] & 1), cycle)
            self._put(5, not rest, cycle)

            def over(c: int) -> None:
                self._put(5, rest, c)
                self.raise_flag(_SPSR, 7)

            self.at(cycle + 8 * bit + 1, over)
            return
        self.sent_by_bits = True
        self._spi_in = 0
        for k, which in enumerate(order):
            start = cycle + k * bit
            high = bool(value >> which & 1)
            half = bit // 2
            # The first edge of a bit samples it, or with CPHA the second does.
            out, first, second = (start + 0, start, start + half) if late else (
                start, start + half, start + bit)
            self.at(out, lambda c, high=high: self._put(3, high, c))  # type: ignore[misc]
            self.at(first, lambda c: self._put(5, not rest, c))
            self.at(second, lambda c: self._put(5, rest, c))
            if 4 in self._watched and 4 not in self.lonely:
                self.at(second if late else first, lambda c, which=which: self._spi_bit(which),  # type: ignore[misc]
                        present=True)
        self.at(cycle + 8 * bit + 1, lambda c: self.raise_flag(_SPSR, 7))

    def _spi_bit(self, which: int) -> None:
        if self._high[4]:
            self._spi_in |= 1 << which

    def _call_two_wire(self, said: int) -> int:
        """Call an address, and answer with what the status register then says."""
        reading = said & 1
        self._spoken_to = found = self._calls(said >> 1, bool(reading), self.on_two_wire, (12, 13))
        if found is None:
            return 0x48 if reading else 0x20
        found.begin()
        return 0x40 if reading else 0x18

    def _calls(
        self, address: int, reading: bool, find: Callable[[int], TwoWire | None], wires: tuple[int, int],
    ) -> TwoWire | None:
        found = find(address)
        if self.tap is not None:
            self.tap.called(address, reading, found)
        count = self.calls.setdefault((*wires, address), [0, 0])
        count[0] += 1
        count[1] += found is not None
        if found is None:
            self.unanswered[address] = self.unanswered.get(address, 0) + 1
        else:
            self.answered = True
        return found

    def _told_two_wire(self, found: TwoWire, value: int) -> None:
        """What a byte changes on the circuit, where the program worked the wires by itself."""
        if self.tap is not None:
            self.tap.passed(value)
        if isinstance(found, OnPins) and (act := found.act()) is not None:
            self.moves.append((self.cycle, -1, act))
            self.soon()

    def _write_two_wire(self, value: int, cycle: int) -> None:
        """The master's end of the bus. Whoever is on it takes and gives whole bytes; where
        nobody is, a start goes through and no address is answered."""
        d = self.d
        if not value & 4:
            # Switched off: it has forgotten who it was speaking to and that it had started.
            d[_TWSR] = d[_TWSR] & 3 | 0xF8
            self._spoken_to = None
        if not value & 0x80 or not value & 4:
            d[_TWCR] = value & 0x7F | d[_TWCR] & 0x80 & ~value
            self._weigh()
            return
        d[_TWCR] = value & 0x6F
        bit = 16 + 2 * d[_TWBR] * 4 ** (d[_TWSR] & 3)
        #: Who is asked for a byte, or has just been told one, where the circuit has a say in it.
        asked = told = None
        came: int | None = None
        if value & 0x10:
            d[_TWSR] = d[_TWSR] & 3 | 0xF8
            self._spoken_to = None
            if not value & 0x20:
                self._weigh()
                return
        if value & 0x20:
            answer = 0x08 if d[_TWSR] & 0xF8 == 0xF8 else 0x10
        elif d[_TWSR] & 0xF8 in (0x08, 0x10):
            answer = self._call_two_wire(d[_TWDR])
        elif self._spoken_to is None:
            answer = 0x30
        elif d[_TWSR] & 0xF8 in (0x40, 0x50):
            if isinstance(self._spoken_to, OnPins):
                asked = self._spoken_to
            else:
                came = self._spoken_to.read() & 255
                if self.tap is not None:
                    self.tap.passed(came)
            answer = 0x50 if value & 0x40 else 0x58
        else:
            self._spoken_to.write(d[_TWDR])
            if self.tap is not None:
                self.tap.passed(d[_TWDR])
            if isinstance(self._spoken_to, OnPins):
                told = self._spoken_to
            answer = 0x28

        def done(at: int) -> None:
            nonlocal came
            if told is not None and (act := told.act()) is not None:
                self.moves.append((at, -1, act))
                self.soon()
            if not d[_TWCR] & 4:
                return
            if asked is not None:
                came = asked.read() & 255
                if self.tap is not None:
                    self.tap.passed(came)
                if (act := asked.act()) is not None:
                    self.moves.append((at, -1, act))
                    self.soon()
            if came is not None:
                d[_TWDR] = came
            d[_TWSR] = d[_TWSR] & 3 | answer
            self.raise_flag(_TWCR, 7)

        self.at(cycle + (bit if value & 0x20 else 9 * bit), done, present=asked is not None)
        self._weigh()
