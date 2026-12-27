"""The ATtiny85: an ATmega328P's little sister, with eight legs, one port and no serial port.

Most of what it has is the ATmega328P's own -- the port, the first timer, the ADC, the EEPROM, the
watchdog, the interrupts of a pin -- at other addresses, and with a few bits elsewhere in their
registers. So it is that chip (``atmega.py``) with its registers under the numbers they have
there, and this is where the two part:

* ``_SAME`` is which register is which, and ``_split`` the ones that hold several of the other's.
* :class:`_Quick` is its second timer, which counts to a register of its own.
* The USI, eight bits that go out at one pin and come in at another, one for every tick of a clock
  the program makes. An ATtiny85's I2C and its SPI are both made of it. What comes in from the
  circuit is worked out when the program reads it, which is when the circuit has got there.

WHAT IS LEFT OUT IS SAID, as there: the fast clock of the second timer, and the USI on a clock
that is not the program's own.

Hangs off ``atmega``. The addresses, the bits and the vectors are avr-libc's (``iotnx5.h``), and
what they do Atmel's datasheet 2586Q.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType

from .atmega import ATmega328P, PinState, _Timer
from .avr import Fault

TINY_FLASH = 8192
#: Where the stack pointer and the flags are: the processor's own.
_PROCESSOR = (0x5D, 0x5E, 0x5F)

_PINB, _DDRB, _PORTB = 0x23, 0x24, 0x25  # by the other chip's numbers, as all that follow
_ADMUX, _LIMIT = 0x7C, 0x86
_USISR, _USICR, _USIDR = 0xD0, 0xD1, 0xD2  # nowhere there: these are free

#: This chip's address of a register -> the ATmega328P's, where all of its bits are the same.
_SAME = {
    0x23: 0x7B, 0x24: 0x78, 0x25: 0x79, 0x26: 0x7A, 0x27: _ADMUX, 0x28: 0x50, 0x35: 0x6B,
    0x36: _PINB, 0x37: _DDRB, 0x38: _PORTB, 0x3C: 0x3F, 0x3D: 0x40, 0x3E: 0x41, 0x3F: 0x42,
    0x41: 0x60, 0x46: 0x61, 0x48: 0x48, 0x49: 0x47, 0x4A: 0x44, 0x52: 0x46, 0x53: 0x45,
    0x54: 0x54, 0x57: 0x57,
    # The second timer: GTCCR and TCCR1 stand where the other's TCCR1A and B do.
    0x4B: 0x84, 0x4C: 0x80, 0x4D: _LIMIT, 0x4E: 0x83, 0x4F: 0x82, 0x50: 0x81,
}
#: The ones only a program changes, which it then reads out of memory like any other.
_KEPT = (0x23, 0x27, 0x35, 0x37, 0x38, 0x3E, 0x3F, 0x48, 0x49, 0x4A, 0x4B, 0x4C, 0x4D, 0x4E, 0x50,
         0x53, 0x57)
_MCUCR, _PLLCSR, _TIFR, _TIMSK, _GIFR, _GIMSK = 0x55, 0x47, 0x58, 0x59, 0x5A, 0x5B
#: TIFR and TIMSK here: (bit, timer, its bit there). The same bits of GIFR and GIMSK after them.
_OF_TIMERS = ((1, 0, 0), (4, 0, 1), (3, 0, 2), (2, 1, 0), (6, 1, 1), (5, 1, 2))
_OUTSIDE, _CHANGED = 6, 5


class _Quick(_Timer):
    """Timer 1: eight bits, any power of two for a clock, and OCR1C to count to."""

    def __init__(self, chip: ATtiny85) -> None:
        super().__init__(chip, 1, 0x80, False, (1, 4))

    def _ticks(self, chosen: int) -> int:
        chosen = self.chip.d[self.tccrb] & 15
        return 1 << chosen - 1 if chosen else 0

    def _read_mode(self) -> tuple[str, str]:
        first, second = self.chip.d[self.tccrb], self.chip.d[self.tccra]
        if (first | second) & 0x40:
            return "fast", "limit"
        return ("clear", "limit") if first & 0x80 else ("normal", "full")

    def _measure(self) -> None:
        self.top = self.chip.d[_LIMIT] if self.mode[1] == "limit" else self.full
        self.period = self.top + 1

    def _drives(self, which: int) -> int:
        how = self.chip.d[self.tccra if which else self.tccrb] >> 4 & 3
        # With a PWM this also puts it the other way up on the pin beside, which is left out.
        return 2 if how == 1 and self.mode[0] == "fast" else how

    def write(self, address: int, value: int, cycle: int) -> None:
        if address == _LIMIT:
            self.chip.d[address] = value
            self.arrange(cycle)
        else:
            super().write(address, value, cycle)

    @property
    def addresses(self) -> tuple[int, ...]:
        return (*super().addresses, _LIMIT)


class ATtiny85(ATmega328P):
    """The chip, running a program. Its pins are PB0 to PB5, by the numbers they have there."""

    wants_present = frozenset({0x36, 0x2F})
    ram, ram_end = 0x60, 0x25F
    eeprom_bytes = 512
    outside: Mapping[int, int] = MappingProxyType({2: 0})
    signature_row: Mapping[int, int] = MappingProxyType(
        {0: 0x1E, 1: 0x80, 2: 0x93, 3: 0x80, 4: 0x0B})
    interrupts = (
        (1, 0x3C, 0, 0x3D, 0, True), (2, 0x3B, 0, 0x68, 0, True),
        (3, 0x36, 1, 0x6F, 1, True), (4, 0x36, 0, 0x6F, 0, True), (5, 0x35, 0, 0x6E, 0, True),
        (8, 0x7A, 4, 0x7A, 3, True), (9, 0x36, 2, 0x6F, 2, True), (10, 0x35, 1, 0x6E, 1, True),
        (11, 0x35, 2, 0x6E, 2, True), (12, 0x60, 7, 0x60, 6, True),
        (13, _USISR, 7, _USICR, 7, False), (14, _USISR, 6, _USICR, 6, False),
    )

    def __init__(self, flash: bytes, hz: int, *, watched: Sequence[int] = range(6)) -> None:
        # Its program counter goes round at the end of its flash, and programs jump back over it.
        super().__init__(flash[:TINY_FLASH] * 4, hz, watched=watched)
        self.hears_writes = frozenset(
            {*_SAME, _MCUCR, _PLLCSR, _TIFR, _TIMSK, _GIFR, _GIMSK, 0x2D, 0x2E, 0x2F})
        self.hears_reads = self.hears_writes - {*_KEPT, _MCUCR, _TIMSK, _GIMSK, 0x2D}
        #: A program that starts with a long jump was built for a chip with room for one.
        self._foreign = flash[:2] == b"\x0c\x94" or flash[TINY_FLASH:].strip(b"\xff") != b""

    def _registers(self) -> bytearray:
        return bytearray(256)

    def _own_timers(self) -> tuple[_Timer, ...]:
        return _Timer(self, 0, 0x44, False, (0, 1)), _Quick(self)

    def reset(self, why: int = 0x02) -> None:
        self.d[:] = bytes(256)
        #: What came in at the USI's pin, the last first: a level, or the cycle to look it up at.
        self._came: list[bool | int] = [False] * 8
        self._usi_out = False
        self._usi_clock = False
        #: Whether its count goes by the program's strobe alone: a bit that reads as nothing.
        self._usi_strobed = False
        #: When the pin it comes in at went up or down in the circuit.
        self._heard_at: list[tuple[int, bool]] = [(0, False)]
        super().reset(why)
        self.d[_LIMIT] = self.d[0x83] = 255
        self._keep()

    def _keep(self) -> None:
        memory, d = self.cpu.d, self.d
        for here in _KEPT:
            memory[here] = d[_SAME[here]]

    def run(self, until: int) -> None:
        if self._foreign:
            raise Fault("program-other-chip", 0)
        super().run(until)

    # -- registers ---------------------------------------------------------

    def read(self, address: int, cycle: int) -> int:
        if (there := _SAME.get(address)) is not None and address in self.hears_reads:
            return super().read(there, cycle)
        if address not in self.hears_reads:
            if address < 32 or address in _PROCESSOR:
                raise Fault("program-register", self.cpu.pc)
            return self.cpu.d[address]
        self.stirs += 1
        d = self.d
        if address == _TIFR:
            return sum((self._timers[timer].flags(cycle) >> theirs & 1) << ours
                       for ours, timer, theirs in _OF_TIMERS)
        if address == _GIFR:
            return (d[0x3C] & 1) << _OUTSIDE | (d[0x3B] & 1) << _CHANGED
        if address == _PLLCSR:
            # Told to start, its fast clock is said to be steady at once.
            return self.cpu.d[address] & 6 | (self.cpu.d[address] >> 1 & 1)
        if address == 0x2E:
            return d[_USISR]
        return self._usi_byte()

    def reader(self, address: int) -> Callable[[int], int]:
        if address in (0x36, 0x4F, 0x52):
            return super().reader(_SAME[address])
        return lambda cycle: self.read(address, cycle)

    def set_bit(self, address: int, bit: int, on: bool, cycle: int) -> None:
        mask = 1 << bit
        if address == 0x36:
            if on:
                self.write(address, mask, cycle)
        elif address == 0x2E:
            # A flag is put out by writing it, and the count beside it stays.
            if bit < 4 or on:
                kept = self.d[_USISR] & 15
                self.write(address, (kept | mask if on else kept & ~mask) & 255, cycle)
        else:
            was = self.read(address, cycle)
            self.write(address, was | mask if on else was & ~mask, cycle)

    def write(self, address: int, value: int, cycle: int) -> None:
        there = _SAME.get(address)
        memory, d = self.cpu.d, self.d
        if there is not None:
            super().write(there, value, cycle)
            if address == 0x36:
                memory[0x38] = d[_PORTB]
            elif address in _KEPT:
                memory[address] = d[there]
            if address in (0x36, 0x37, 0x38):
                self._usi_look(cycle)
        elif address in (_TIFR, _TIMSK):
            for timer in (0, 1):
                bits = sum((value >> ours & 1) << theirs
                           for ours, which, theirs in _OF_TIMERS if which == timer)
                super().write((0x35 if address == _TIFR else 0x6E) + timer, bits, cycle)
            memory[address] = value & 0x7E
        elif address in (_GIFR, _GIMSK):
            flags = address == _GIFR
            super().write(0x3C if flags else 0x3D, value >> _OUTSIDE & 1, cycle)
            super().write(0x3B if flags else 0x68, value >> _CHANGED & 1, cycle)
            memory[address] = value & 0x60
        elif address == _MCUCR:
            d[0x69], d[0x53] = value & 3, value >> 5 & 1 | value >> 2 & 6
            super().write(0x55, value >> 2 & 0x10, cycle)
            memory[address] = value
        elif address == _PLLCSR:
            memory[address] = value & 0x86
            if value & 4:
                self.miss("timer-fast-clock")
        elif address in (0x2D, 0x2E, 0x2F):
            self.stirs += 1
            self._write_usi(address, value, cycle)
        elif address < 32 or address in _PROCESSOR:
            raise Fault("program-register", self.cpu.pc)
        else:
            memory[address] = value

    # -- analog in ---------------------------------------------------------

    def _sample(self, chosen: int) -> None:
        pins = (5, 2, 4, 3)
        volts, gain = self.volts, 1.0
        channel = chosen & 15
        if channel < 4:
            seen = volts[pins[channel]]
        elif channel < 12:
            # The difference of two pins, as it is or twenty times.
            plus, minus = ((4, 4), (4, 3), (5, 5), (5, 2))[(channel - 4) // 2]
            seen, gain = volts[plus] - volts[minus], 20.0 if channel & 1 else 1.0
        else:
            seen = {12: 1.1, 15: 0.314}.get(channel, 0.0)
        if chosen & 0x80:
            reference = 2.56 if chosen & 0x10 else 1.1
        else:
            reference = volts[0] if chosen & 0x40 else self.supply
        ratio = seen * gain / reference if reference > 0.1 else 0.0
        self._adc_low = max(0, min(1023, int(ratio * 1024)))

    @property
    def wires_by_usi(self) -> bool:
        """Whether its program has the USI do I2C, whose two pins are then these alone."""
        return bool(self.d[_USICR] & 0x20)

    # -- the USI -----------------------------------------------------------

    def _write_usi(self, address: int, value: int, cycle: int) -> None:
        d = self.d
        if address == 0x2F:
            self._came = [bool(value >> k & 1) for k in range(8)]
            self._latch(cycle)
        elif address == 0x2E:
            d[_USISR] = d[_USISR] & ~value & 0xE0 | value & 15
            self._weigh()
        else:
            d[_USICR] = value & 0xFC
            self._usi_strobed = bool(value & 2)
            self.cpu.d[0x2D] = value & 0xFC
            if value & 0x0C == 4:
                self.miss("usi-timer")
            self._usi_clock = self._level(2)
            for pin in (0, 1, 2):
                self.pin_moved(pin, cycle)
            self._latch(cycle)
            if value & 0x0E == 2:
                self._shift(cycle)
                self._tick()
            if value & 1:
                super().write(_PINB, 4, cycle)
                self.cpu.d[0x38] = d[_PORTB]
                self._usi_look(cycle)
                if value & 0x0A == 0x0A:
                    self._tick()
            self._weigh()

    def _usi_look(self, cycle: int) -> None:
        """Its clock's pin may have moved: a bit goes on one edge of it, and the next one is put
        out on the other."""
        how = self.d[_USICR]
        if not how & 0x30:
            return
        now = self._level(2)
        if now is self._usi_clock:
            self._latch(cycle)
            return
        self._usi_clock = now
        if how & 8:
            if now is not bool(how & 4):
                self._shift(cycle)
            if not self._usi_strobed:
                self._tick()
        self._latch(cycle)

    def _shift(self, cycle: int) -> None:
        known = 0 in self.ears or 0 not in self._watched
        self._came = [self._level(0) if known else cycle, *self._came[:7]]

    def _tick(self) -> None:
        d = self.d
        count = (d[_USISR] & 15) + 1
        d[_USISR] = d[_USISR] & 0xF0 | count & 15
        if count > 15:
            self.raise_flag(_USISR, 6)

    def _latch(self, cycle: int) -> None:
        """What it puts out: its last bit, held while the clock is where that is being read."""
        how = self.d[_USICR]
        if not how & 8 or self._level(2) is bool(how & 4):
            self._usi_out = self._told_bit(self._came[7])
        for pin in (0, 1):
            self.pin_moved(pin, cycle)

    def _told_bit(self, bit: bool | int) -> bool:
        if isinstance(bit, bool):
            return bit
        return next((high for at, high in reversed(self._heard_at) if at <= bit), False)

    def _usi_byte(self) -> int:
        self._came = [self._told_bit(bit) for bit in self._came]
        return sum(1 << k for k, high in enumerate(self._came) if high)

    def look(self, volts: Sequence[float], cycle: int) -> None:
        super().look(volts, cycle)
        if self._high[0] is not self._heard_at[-1][1]:
            self._heard_at.append((cycle, self._high[0]))
            del self._heard_at[:-256]

    def pin_moved(self, pin: int, cycle: int) -> None:
        was = self._state[0]
        super().pin_moved(pin, cycle)
        # SDA going down while SCL is up is a start, whoever makes it, and let go of there a stop.
        now = self._state[0]
        if pin == 0 and self.d[_USICR] & 0x20 and "low" in (was, now) and was != now and self._level(2):
            self.raise_flag(_USISR, 7 if now == "low" else 5)

    def pin_state(self, pin: int) -> PinState:
        d = self.d
        how = d[_USICR] >> 4 & 3
        out, up = d[_DDRB] >> pin & 1, d[_PORTB] >> pin & 1
        if how >= 2 and out and pin in (0, 2):
            # Two wires that several share: it pulls them down or lets go.
            return "low" if not up or (pin == 0 and not self._usi_out) else "in"
        if how == 1 and out and pin == 1:
            return "high" if self._usi_out else "low"
        return super().pin_state(pin)


__all__ = ["TINY_FLASH", "ATtiny85"]
