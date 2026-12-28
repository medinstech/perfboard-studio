"""The ready programs on a controller whose own processor is not simulated.

An ESP32, a Pico, an ESP8266 and a Pro Micro run programs no emulator here can. What their circuit
does with a ready program (``boardtester``) can be seen all the same: the ATmega328P that program
was built for stands in for the chip, each of its pins on the pad the circuit uses, fed with the
board's own voltage. The sketch written for the real board does the same with the same parts. What
is not its own is the speed, how finely it reads a voltage, and all it does by radio.

:func:`job_program` and :func:`board_test` are ``boardtester``'s for the chips that program was built
for, and answer for these boards too, with ``Program.seat`` saying which pin is where.
Pure, like the rest of the engine.
"""

from __future__ import annotations

from dataclasses import replace

from . import boardtester
from .firmware import ON_SPI, McuReport, PinMapping
from .jobs import Job
from .simchip import Program, chip_pin

#: Where a stand-in's SPI is, clock, out and back, and its I2C, data and clock: inside the chip
#: they are on these pins and no others.
_SPI = ("13", "11", "12")
_I2C = ("A4", "A5")
#: The rest of its pins in the order they are given out. 0 and 1 are its serial port. Those with a
#: timer behind them, for what is dimmed or turned at a speed; the ones that read a voltage; and
#: the plain ones, with the two that can only read a voltage nowhere but in their own.
_STEADY = ("5", "6", "9", "10", "3", "11")
_READS = ("A0", "A1", "A2", "A3", "A6", "A7", "A4", "A5")
_PLAIN = ("4", "7", "8", "2", "12", "13")
#: The parts that may be driven at a speed.
_AT_A_SPEED = frozenset({"motor", "bridge", "servo", "buzzer"})


def _places(report: McuReport) -> dict[str, str] | None:
    """Which of the stand-in's pins each wired pin becomes, by its constant; None for more than
    it has."""
    fixed: dict[str, str] = {}
    steady: set[str] = set()
    for device in report.devices:
        leads = {lead: constant for lead, constant in device.pins}
        if device.kind in ON_SPI:
            fixed |= dict(zip(device.constants, _SPI, strict=False))
        elif {"SDA", "SCL"} <= leads.keys():
            fixed |= {leads["SDA"]: _I2C[0], leads["SCL"]: _I2C[1]}
        elif device.kind in _AT_A_SPEED:
            steady |= set(device.constants)
    read = {constant for device in report.devices if device.kind == "analog" for constant in device.constants}

    def ways(pin: PinMapping) -> tuple[str, ...]:
        digital = (*_READS[:4], *_READS[6:])
        if pin.macro_name in read or pin.role == "analog":
            return _READS
        if pin.macro_name in steady or pin.role == "led":
            return (*_STEADY, *_PLAIN, *digital)
        return (*_PLAIN, *digital[:4], *reversed(_STEADY), *digital[4:])

    places = dict(fixed)
    taken = set(fixed.values())
    # The ones with the least choice first.
    for pin in sorted(report.pins, key=lambda pin: (len(ways(pin)), ways(pin)[0] in _PLAIN)):
        if pin.macro_name in places:
            continue
        free = next((one for one in ways(pin) if one not in taken), None)
        if free is None:
            return None
        places[pin.macro_name] = free
        taken.add(free)
    return places


def _stood_in(report: McuReport) -> tuple[McuReport, tuple[tuple[int, str], ...]] | None:
    places = _places(report)
    if not places:
        return None
    seat = [(chip_pin(at if at[0] == "A" else f"D{at}"), pin.pin_number)
            for pin in report.pins for at in (places[pin.macro_name],)]
    return replace(
        report, family="avr-arduino", board_hint="",
        pins=tuple(replace(pin, code_pin=places[pin.macro_name]) for pin in report.pins),
    ), tuple((at, number) for at, number in seat if at is not None)


def job_program(job: Job, report: McuReport) -> Program | None:
    """The program that does what the circuit is for, on the board's own chip or a stand-in's."""
    if (made := boardtester.job_program(job, report)) is not None or report.family == "attiny":
        return made
    if (other := _stood_in(report)) is None or (made := boardtester.job_program(job, other[0])) is None:
        return None
    return replace(made, seat=other[1])


def board_test(report: McuReport) -> Program | None:
    """The one that tries every part, likewise."""
    if (made := boardtester.board_test(report)) is not None or report.family == "attiny":
        return made
    if (other := _stood_in(report)) is None or (made := boardtester.board_test(other[0])) is None:
        return None
    return replace(made, seat=other[1])


__all__ = ["board_test", "job_program"]
