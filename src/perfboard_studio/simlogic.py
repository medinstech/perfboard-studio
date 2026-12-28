"""The logic chips of the simulation: what each one reads, what it drives, and what it remembers.

One :class:`Digital` a chip, by the names of its pins, and ``DIGITAL`` says which type number is which.
Nothing here is a circuit: ``simparts`` puts a chip between its two supply pins, and gives its outputs
the strength of its family. Read off the makers' sheets, truth table by truth table.

Hangs off nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

type Logic = Callable[[Any, tuple[bool, ...]], Hashable]
type Drive = Callable[[Any, tuple[bool, ...]], Sequence[bool | None]]


@dataclass(frozen=True, slots=True)
class Digital:
    """A logic chip by its pins' names: what it reads, what it drives and how. A name that is a number
    is the pin of that number, for a chip that has an input A and an output a.

    What a clock was last is kept in the memory, None before there is any: one that is high already as
    the power comes has not risen, and is not counted."""

    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    logic: Logic
    drive: Drive
    memory: Any = 0
    schmitt: bool = False
    #: The inputs that are outputs at other times, and are not called open when they are.
    both_ways: tuple[str, ...] = ()
    #: The inputs that are high by themselves when nothing is on them, as a TTL chip's are.
    pulled: tuple[str, ...] = ()
    #: How far under its supply an output that is high stays, and the ohms on top of that, where it
    #: is not just as strong as one that is low.
    high: tuple[float, float] | None = None


def _gates(
    letters: str, count: int, rule: Callable[[tuple[bool, ...]], bool], *, schmitt: bool = False
) -> Digital:
    """``count`` like gates, named the way the datasheets name them: 1A 1B 1Y, 2A 2B 2Y."""
    width = len(letters)

    def drive(_memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        return [rule(x[k * width : (k + 1) * width]) for k in range(count)]

    return Digital(
        tuple(f"{k + 1}{letter}" for k in range(count) for letter in letters),
        tuple(f"{k + 1}Y" for k in range(count)),
        lambda memory, _x: memory,
        drive,
        schmitt=schmitt,
    )


def _decade() -> Digital:
    """CD4017: counts rising clocks (or falling inhibits) while the other lets it."""

    def logic(memory: Any, x: tuple[bool, ...]) -> Hashable:
        was, count = memory
        clock, inhibit, reset = x
        gated = clock and not inhibit
        if reset:
            return (gated, 0)
        return (gated, (count + 1) % 10 if gated and was is False else count)

    def drive(memory: Any, _x: tuple[bool, ...]) -> Sequence[bool | None]:
        count = memory[1]
        return [*(count == k for k in range(10)), count < 5]

    return Digital(("CLK", "INH", "RESET"), (*(f"Q{k}" for k in range(10)), "COUT"),
                    logic, drive, (None, 0), schmitt=True)


def _oscillating_counter() -> Digital:
    """CD4060: 14 stages, and two inverters in front of them to make an oscillator of. It counts
    as its clock input falls; reset holds both still. Its first three stages and its eleventh
    have no pin."""
    stages = (4, 5, 6, 7, 8, 9, 10, 12, 13, 14)

    def logic(memory: Any, x: tuple[bool, ...]) -> Hashable:
        was, count = memory
        clock, reset = x
        if reset:
            return (clock, 0)
        return (clock, (count + bool(was and not clock)) % (1 << 14))

    def drive(memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        runs = x[0] and not x[1]
        return [*(bool(memory[1] >> k - 1 & 1) for k in stages), not runs, runs]

    return Digital(("PHI", "RESET"), (*(f"Q{k}" for k in stages), "~PHO", "PHO"),
                    logic, drive, (None, 0))


def _flip_flops() -> Digital:
    """CD4013: two D flip-flops, each with its own set and reset."""

    def logic(memory: Any, x: tuple[bool, ...]) -> Hashable:
        out = []
        for k, (was, q) in enumerate(memory):
            data, clock, set_, reset = x[k * 4 : k * 4 + 4]
            if set_ or reset:
                q = set_
            elif clock and was is False:
                q = data
            out.append((clock, q))
        return tuple(out)

    def drive(memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        out: list[bool | None] = []
        for k, (_was, q) in enumerate(memory):
            both = x[k * 4 + 2] and x[k * 4 + 3]
            out += [q or both, not q or both]
        return out

    return Digital(("D1", "CLK1", "SET1", "RESET1", "D2", "CLK2", "SET2", "RESET2"),
                    ("Q1", "~Q1", "Q2", "~Q2"), logic, drive, ((None, False), (None, False)))


def _shift_register() -> Digital:
    """74HC595: a shift register, and the latch its outputs are read from."""

    def logic(memory: Any, x: tuple[bool, ...]) -> Hashable:
        shift_was, latch_was, bits, latched = memory
        serial, shift, latch, clear_not, _enable_not = x
        new = bits
        if not clear_not:
            new = (False,) * 8
        elif shift and shift_was is False:
            new = (serial, *bits[:7])
        if latch and latch_was is False:
            latched = bits
        return (shift, latch, new, latched)

    def drive(memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        _s, _l, bits, latched = memory
        parallel = [None] * 8 if x[4] else list(latched)
        return [*parallel, bits[7]]

    empty = (False,) * 8
    return Digital(("SER", "SRCLK", "RCLK", "SRCLR", "OE"),
                    (*(f"Q{c}" for c in "ABCDEFGH"), "QH'"), logic, drive,
                    (None, None, empty, empty))


def _shift_register_in() -> Digital:
    """74HC165: eight inputs taken in at once while SH/LD is low, and clocked out of QH, H
    first."""

    def logic(memory: Any, x: tuple[bool, ...]) -> Hashable:
        was, bits = memory
        shift, clock, inhibit, serial, *inputs = x
        gated = clock or inhibit
        if not shift:
            return (gated, tuple(inputs))
        return (gated, (serial, *bits[:7]) if gated and was is False else bits)

    return Digital(("SH/LD", "CLK", "CLKINH", "SER", *"ABCDEFGH"), ("QH", "~QH"), logic,
                    lambda memory, _x: [memory[1][7], not memory[1][7]], (None, (False,) * 8))


def _transceiver() -> Digital:
    """74HC245: eight lines carried from A to B while DIR is high and from B to A while it is
    low, and neither while OE is high."""
    sides = (*(f"A{k}" for k in range(1, 9)), *(f"B{k}" for k in range(1, 9)))

    def drive(_memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        to_b, off, *levels = x
        idle: list[bool | None] = [None] * 8
        if off:
            return [*idle, *idle]
        return [*idle, *levels[:8]] if to_b else [*levels[8:], *idle]

    return Digital(("DIR", "OE", *sides), sides, lambda memory, _x: memory, drive,
                    both_ways=sides)


def _one_of_eight() -> Digital:
    def drive(_memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        a, b, c, g2a, g2b, g1 = x
        chosen = a + 2 * b + 4 * c if g1 and not g2a and not g2b else -1
        return [k != chosen for k in range(8)]

    return Digital(("A", "B", "C", "~G2A", "~G2B", "G1"), tuple(f"Y{k}" for k in range(8)),
                    lambda memory, _x: memory, drive)


# -- counters ----------------------------------------------------------------


def _counter(clock: str, clear: str, stages: Sequence[tuple[str, int]], bits: int) -> Digital:
    """One that counts in twos as its clock falls, and stands at nought while its reset is high.
    ``stages`` are its outputs, each with the bit it shows."""

    def logic(memory: Any, x: tuple[bool, ...]) -> Hashable:
        was, count = memory
        now, reset = x
        return (now, 0 if reset else (count + bool(was and not now)) % (1 << bits))

    return Digital((clock, clear), tuple(name for name, _ in stages), logic,
                   lambda memory, _x: [bool(memory[1] >> bit & 1) for _, bit in stages], (None, 0),
                   schmitt=True)


def _side_by_side(*halves: Digital) -> Digital:
    """Several of one kind in a package that share nothing but the supply."""
    reads: list[slice] = []
    for half in halves:
        start = reads[-1].stop if reads else 0
        reads.append(slice(start, start + len(half.inputs)))

    def logic(memory: Any, x: tuple[bool, ...]) -> Hashable:
        return tuple(h.logic(m, x[at]) for h, m, at in zip(halves, memory, reads, strict=True))

    def drive(memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        return [level for h, m, at in zip(halves, memory, reads, strict=True) for level in h.drive(m, x[at])]

    return Digital(
        tuple(name for h in halves for name in h.inputs), tuple(name for h in halves for name in h.outputs),
        logic, drive, tuple(h.memory for h in halves), schmitt=any(h.schmitt for h in halves),
    )


def _two_counters() -> Digital:
    """74HC393."""
    return _side_by_side(*(
        _counter(f"{k}CLK", f"{k}CLR", [(f"{k}Q{c}", bit) for bit, c in enumerate("ABCD")], 4) for k in (1, 2)))


# -- seven segments ----------------------------------------------------------

#: The segments each digit lights, with the tails on the 6 and the 9 and without them.
_WITH_TAILS = ("abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg")
_NO_TAILS = (*_WITH_TAILS[:6], "cdefg", *_WITH_TAILS[7:9], "abcfg")


def _counting_digit() -> Digital:
    """CD4026: a decade counter that lights the segments of its own count. Its carry is high for the
    first half of the ten, and the segment c that is not switched off with the display only goes low
    at 2."""
    counts = _decade()

    def drive(memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        count, shows = memory[1], x[3]
        return [shows, count < 5, count != 2, *(shows and c in _WITH_TAILS[count] for c in "abcdefg")]

    return Digital(("CLK", "INH", "RESET", "DEI"), ("DEO", "COUT", "UCS", *"ABCDEFG"),
                   lambda memory, x: counts.logic(memory, x[:3]), drive, (None, 0), schmitt=True)


def _latched_digit() -> Digital:
    """CD4511: the number on A to D as segments, held while LE is high; nothing for ten and over. Its
    outputs are transistors that lift a segment to within a volt of the supply, and hardly pull down."""

    def logic(memory: Any, x: tuple[bool, ...]) -> Hashable:
        a, b, c, d, _test_not, _blank_not, hold = x
        return memory if hold else a + 2 * b + 4 * c + 8 * d

    def drive(memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        lit = _NO_TAILS[memory] if memory < 10 else ""
        if not x[4]:
            lit = "abcdefg"
        elif not x[5]:
            lit = ""
        return [c in lit for c in "abcdefg"]

    # A B C D, ~LT ~BL LE, and a to g.
    return Digital(("7", "1", "2", "6", "3", "4", "5"), ("13", "12", "11", "10", "9", "15", "14"),
                   logic, drive, high=(0.6, 45.0))


def _sinking_digit() -> Digital:
    """74LS47: the number on A to D as segments that are pulled low, for a common anode. Ten to
    fourteen are signs of their own. A nought is left dark while RBI is low, and BI/RBO, which darkens
    any digit from outside, is then pulled low to say so."""
    signs = (*_NO_TAILS, "deg", "cdg", "bfg", "adfg", "defg", "")

    def drive(_memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        a, b, c, d, test_not, blank_not, ripple_not = x
        number = a + 2 * b + 4 * c + 8 * d
        dark = test_not and not ripple_not and number == 0
        lit = "" if dark or not blank_not else "abcdefg" if not test_not else signs[number]
        return [*(False if c in lit else None for c in "abcdefg"), False if dark else None]

    # A B C D, ~LT ~BI/RBO ~RBI, and a to g.
    leads = ("7", "1", "2", "6", "3", "4", "5")
    return Digital(leads, ("13", "12", "11", "10", "9", "15", "14", "4"),
                   lambda memory, _x: memory, drive, pulled=leads)


# -- registers and latches ---------------------------------------------------


def _set_and_clear() -> Digital:
    """74HC74: two D flip-flops, each set and cleared by a low."""
    flips = _flip_flops()

    def turned(x: tuple[bool, ...]) -> tuple[bool, ...]:
        return tuple(level if k % 4 < 2 else not level for k, level in enumerate(x))

    return Digital(tuple(name for k in (1, 2) for name in (f"{k}D", f"{k}CLK", f"~{k}PRE", f"~{k}CLR")),
                   ("1Q", "~1Q", "2Q", "~2Q"), lambda memory, x: flips.logic(memory, turned(x)),
                   lambda memory, x: flips.drive(memory, turned(x)), flips.memory)


def _bare_shift_register() -> Digital:
    """74HC164: takes in A and B together, and its outputs move as it does."""

    def logic(memory: Any, x: tuple[bool, ...]) -> Hashable:
        was, bits = memory
        a, b, clock, clear_not = x
        if not clear_not:
            return (clock, (False,) * 8)
        return (clock, (a and b, *bits[:7]) if clock and was is False else bits)

    return Digital(("A", "B", "CLK", "~CLR"), tuple(f"Q{c}" for c in "ABCDEFGH"), logic,
                   lambda memory, _x: memory[1], (None, (False,) * 8))


def _strobed_shift_register() -> Digital:
    """CD4094: its outputs follow the register while STROBE is high, and let go while OE is low. What
    leaves it is on QS as the clock rises, and on Q'S half a clock later."""

    def logic(memory: Any, x: tuple[bool, ...]) -> Hashable:
        was, bits, latched, late = memory
        data, clock, strobe, _enable = x
        if clock and was is False:
            bits = (data, *bits[:7])
        elif was and not clock:
            late = bits[7]
        return (clock, bits, bits if strobe else latched, late)

    def drive(memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        _was, bits, latched, late = memory
        return [*(latched if x[3] else [None] * 8), bits[7], late]

    empty = (False,) * 8
    return Digital(("DATA", "CLK", "STROBE", "OE"), (*(f"Q{k}" for k in range(1, 9)), "QS", "Q'S"),
                   logic, drive, (None, empty, empty, False))


def _latch() -> Digital:
    """74HC573: eight that follow while LE is high and stay as they were while it is low."""

    def drive(memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        return [None] * 8 if x[0] else memory

    return Digital(("~OE", "LE", *(f"{k}D" for k in range(1, 9))), tuple(f"{k}Q" for k in range(1, 9)),
                   lambda memory, x: x[2:] if x[1] else memory, drive, (False,) * 8)


def _row_of_buffers() -> Digital:
    """74HC541: eight outputs that say what their inputs do while both enables are low."""

    def drive(_memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        return [None] * 8 if x[0] or x[1] else x[2:]

    return Digital(("~OE1", "~OE2", *(f"A{k}" for k in range(1, 9))), tuple(f"Y{k}" for k in range(1, 9)),
                   lambda memory, _x: memory, drive)


def _buffers(groups: Mapping[str, Sequence[tuple[str, str]]]) -> Digital:
    """Outputs that say what their inputs do, each group of them while its own enable is low."""
    pairs = [(k, *pair) for k, group in enumerate(groups.values()) for pair in group]
    count = len(groups)

    def drive(_memory: Any, x: tuple[bool, ...]) -> Sequence[bool | None]:
        return [None if x[k] else x[count + at] for at, (k, _, _) in enumerate(pairs)]

    return Digital((*groups, *(source for _, source, _ in pairs)), tuple(out for _, _, out in pairs),
                   lambda memory, _x: memory, drive)


#: Every digital chip there is a model of, by the number both families share.
DIGITAL: tuple[tuple[str, Callable[[], Digital]], ...] = (
    (r"(SN)?74(HC|HCT|AC|ACT)00", lambda: _gates("AB", 4, lambda x: not all(x))),
    (r"(SN)?74(HC|HCT|AC|ACT)02", lambda: _gates("AB", 4, lambda x: not any(x))),
    (r"(SN)?74(HC|HCT|AC|ACT)04", lambda: _gates("A", 6, lambda x: not x[0])),
    (r"(SN)?74(HC|HCT|AC|ACT)08", lambda: _gates("AB", 4, all)),
    (r"(SN)?74(HC|HCT|AC|ACT)14", lambda: _gates("A", 6, lambda x: not x[0], schmitt=True)),
    (r"(SN)?74(HC|HCT|AC|ACT)32", lambda: _gates("AB", 4, any)),
    (r"(SN)?74(HC|HCT|AC|ACT)74", _set_and_clear),
    (r"(SN)?74(HC|HCT|AC|ACT)86", lambda: _gates("AB", 4, lambda x: x[0] != x[1])),
    (r"(SN)?74(HC|HCT|AC|ACT)125", lambda: _buffers({f"~{k}OE": [(f"{k}A", f"{k}Y")] for k in range(1, 5)})),
    (r"(SN)?74(HC|HCT|AC|ACT)138", _one_of_eight),
    (r"(SN)?74(HC|HCT|AC|ACT)164", _bare_shift_register),
    (r"(SN)?74(HC|HCT|AC|ACT)165", _shift_register_in),
    (r"(SN)?74(HC|HCT|AC|ACT)244", lambda: _buffers(
        {f"~{g}OE": [(f"{g}A{k}", f"{g}Y{k}") for k in range(1, 5)] for g in (1, 2)})),
    (r"(SN)?74(HC|HCT|AC|ACT)245", _transceiver),
    (r"(SN)?74(HC|HCT|AC|ACT)393", _two_counters),
    (r"(SN)?74(HC|HCT|AC|ACT)541", _row_of_buffers),
    (r"(SN)?74(HC|HCT|AC|ACT)573", _latch),
    (r"(SN)?74(HC|HCT|AC|ACT)595", _shift_register),
    (r"(SN)?74(LS)?47", _sinking_digit),
    (r"(CD|HEF|HCF|MC1)?4001", lambda: _gates("AB", 4, lambda x: not any(x))),
    (r"(CD|HEF|HCF|MC1)?4011", lambda: _gates("AB", 4, lambda x: not all(x))),
    (r"(CD|HEF|HCF|MC1)?4093", lambda: _gates("AB", 4, lambda x: not all(x), schmitt=True)),
    (r"(CD|HEF|HCF|MC1)?4013", _flip_flops),
    (r"(CD|HEF|HCF|MC1)?4017", _decade),
    (r"(CD|HEF|HCF|MC1)?4026", _counting_digit),
    (r"(CD|HEF|HCF|MC1)?4040", lambda: _counter("CLK", "RESET", [(f"Q{k + 1}", k) for k in range(12)], 12)),
    (r"(CD|HEF|HCF|MC1)?4060", _oscillating_counter),
    (r"(CD|HEF|HCF|MC1)?4069", lambda: _gates("A", 6, lambda x: not x[0])),
    (r"(CD|HEF|HCF|MC1)?4071", lambda: _gates("AB", 4, any)),
    (r"(CD|HEF|HCF|MC1)?4081", lambda: _gates("AB", 4, all)),
    (r"(CD|HEF|HCF|MC1)?4094", _strobed_shift_register),
    (r"(CD|HEF|HCF|MC1)?4511", _latched_digit),
)
