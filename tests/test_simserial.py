"""The displays a program clocks its bytes into (src/perfboard_studio/simserial.py): what each
chip makes of its edges, and both on a board with a program."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise

import pytest

from perfboard_studio.model import PerfDocument
from perfboard_studio.simbus import DotScreen
from perfboard_studio.simparts import digits_shown
from perfboard_studio.simserial import Max7219, Max7219Row, Tm1637
from perfboard_studio.simulation import Simulation

from .test_simchip import on, program
from .test_simulation import LOOKUP, R, circuit, codes, part, pins_of, stock


class Lines:
    """The wires of a chip, moved one at a time."""

    def __init__(self, chip: Tm1637 | Max7219 | Max7219Row, levels: Sequence[int]) -> None:
        self.chip = chip
        self.levels = [bool(level) for level in levels]

    def set(self, which: int, high: int) -> None:
        if self.levels[which] is not bool(high):
            self.levels[which] = bool(high)
            self.chip = self.chip.hear(which, bool(high), self.levels)


def tell(lines: Lines, *data: int) -> None:
    """One frame to a TM1637: a start, bytes with the lowest bit first, a stop."""
    lines.set(1, 0)
    for byte in data:
        for k in range(8):
            lines.set(0, 0)
            lines.set(1, byte >> k & 1)
            lines.set(0, 1)
        assert not lines.chip.pulls
        lines.set(0, 0)
        assert lines.chip.pulls
        lines.set(1, 1)
        lines.set(0, 1)
        lines.set(0, 0)
        assert not lines.chip.pulls
    lines.set(1, 0)
    lines.set(0, 1)
    lines.set(1, 1)


def put(lines: Lines, *data: int) -> None:
    """Bytes to a MAX7219, highest bit first, and then CS."""
    lines.set(1, 0)
    for byte in data:
        for k in reversed(range(8)):
            lines.set(0, byte >> k & 1)
            lines.set(2, 1)
            lines.set(2, 0)
    lines.set(1, 1)


def test_a_tm1637_takes_bytes_in_a_row_or_one_by_its_place() -> None:
    lines = Lines(Tm1637(), (1, 1))
    tell(lines, 0x40)
    tell(lines, 0xC0, 1, 2, 3, 4)
    assert lines.chip.ram == (1, 2, 3, 4, 0, 0)
    tell(lines, 0x44)
    tell(lines, 0xC2, 0x7F)
    assert lines.chip.ram == (1, 2, 0x7F, 4, 0, 0)
    assert lines.chip.bright is None
    tell(lines, 0x8B)
    assert lines.chip.bright == 3
    tell(lines, 0x80)
    assert lines.chip.bright is None


def test_a_max7219_wakes_dark_and_shows_as_many_rows_as_it_is_told() -> None:
    lines = Lines(Max7219(), (0, 1, 0))
    put(lines, 1, 0xF0)
    put(lines, 2, 0x0F)
    assert not any(lines.chip.lit)
    put(lines, 0x0C, 1)
    assert lines.chip.lit == (0xF0, 0, 0, 0, 0, 0, 0, 0)
    put(lines, 0x0B, 7)
    assert lines.chip.lit[:2] == (0xF0, 0x0F)
    put(lines, 0x09, 0x02)
    put(lines, 2, 0x83)
    assert lines.chip.lit[:2] == (0xF0, 0x80 | 0x79)
    put(lines, 0x0F, 1)
    assert lines.chip.lit == (255,) * 8


def test_a_max7219_takes_the_last_sixteen_bits_and_nothing_shorter() -> None:
    lines = Lines(Max7219(), (0, 1, 0))
    put(lines, 0x0C, 1, 0x01, 0xAA)
    assert (lines.chip.awake, lines.chip.rows[0]) == (False, 0xAA)
    put(lines, 0x0C)
    assert not lines.chip.awake


def test_a_row_of_max7219s_hears_what_as_many_behind_one_another_would() -> None:
    """The long register is a shortcut: the same edges to three chips, each on the one before."""
    row, one = Lines(Max7219Row((Max7219(),) * 3), (0, 1, 0)), [Lines(Max7219(), (0, 1, 0)) for _ in range(3)]

    def every(which: int, high: int) -> None:
        row.set(which, high)
        for lines in one[::-1]:  # The last first: it hears what the one before it held until now.
            lines.set(which, high)
        if which != 1:
            for before, after in pairwise(one):
                after.set(0, before.chip.out)

    for message in ((0x0C, 1), (3, 0x81, 2, 0x42, 1, 0x24), (7,), (5, 0xFF, 0x0B, 7), (0x0B, 7, 0x0C, 1, 0x0A, 9)):
        every(1, 0)
        for byte in message:
            for k in reversed(range(8)):
                every(0, byte >> k & 1)
                every(2, 1)
                every(2, 0)
        every(1, 1)
        assert [(chip.rows, chip.awake, chip.last, chip.bright) for chip in row.chip.chips] == [
            (lines.chip.rows, lines.chip.awake, lines.chip.last, lines.chip.bright) for lines in one]
    assert any(any(chip.rows) for chip in row.chip.chips[1:])


def board(clock: str = "D2", data: str = "D3", load: str = "D10"):
    t, m = pins_of("tm1637-display"), pins_of("max7219-matrix")
    other = "D12" if load == "D10" else "D10"
    return circuit(
        [stock("A1", "arduino-nano"), stock("J1", "tm1637-display"),
         stock("J2", "max7219-matrix")],
        P5V=f"{on('+5V')} J1.{t['VCC']} J2.{m['VCC']}",
        GND=f"{on('GND')} J1.{t['GND']} J2.{m['GND']}",
        N1=f"{on(clock)} J1.{t['CLK']}", N2=f"{on(data)} J1.{t['DIO']}",
        N3=f"{on(other)} J2.{m['DIN']}", N4=f"{on('D11')} J2.{m['CLK']}",
        N5=f"{on(load)} J2.{m['CS']}",
    )


def shown(simulation: Simulation) -> str:
    return digits_shown(
        {lamp.which: lamp.level for lamp in simulation.lamps() if lamp.ref == "J1"}, 4
    )


@pytest.mark.parametrize("window", [0.05, 5.0])
def test_a_program_writes_on_both(window: float) -> None:
    simulation = Simulation(board(), LOOKUP, window=window, programs={"A1": program("clocked")})
    simulation.advance(0.05)
    assert simulation.chips["A1"].take_sent() == b"ack\n"
    assert shown(simulation) == "12.34"
    screen = simulation.screen("J2")
    assert isinstance(screen, DotScreen) and screen.red and screen.level > 0.9
    rows = ["".join("#" if screen.pages[x] >> y & 1 else "." for x in range(8)) for y in range(8)]
    assert rows == [
        "...#....", "...##...", "######..", "#######.", "######..", "...##...", "...#....",
        "........",
    ]
    assert not simulation.findings
    # What they light is drawn from the supply: 25 dots at 5 mA each.
    drawn = simulation.models["J2"].read(simulation._solver.v).amps
    assert drawn == pytest.approx(0.122, rel=0.03)


def test_wires_that_are_swapped_leave_it_dark_and_are_told() -> None:
    simulation = Simulation(
        board("D3", "D2", "D12"), LOOKUP, window=0.5, programs={"A1": program("clocked")}
    )
    simulation.advance(0.5)
    assert shown(simulation) == ""
    assert codes(simulation) >= {"display-hears-nothing-clk-dio"}
    screen = simulation.screen("J2")
    assert isinstance(screen, DotScreen) and not any(screen.pages)


def test_a_max7219_hands_on_what_it_heard_sixteen_clocks_ago() -> None:
    chip, first = Max7219(), 0xA5C3
    said = [first >> k & 1 for k in range(15, -1, -1)]
    heard = []
    for bit in (*said, *[0] * 16):
        for high in (True, False):
            chip = chip.hear(2, high, (bool(bit), False, high))
        heard.append(int(chip.out))
    assert heard[15:31] == said and not any(heard[:15])


def driven(iset: str = "R1.1", ohms: str = "10k", behind: str = "") -> PerfDocument:
    """Four digits on a MAX7219 of their own, their cathodes on its DIG pins."""
    chip, shows = pins_of("max7219"), pins_of("cc56-12")
    segments = {f"S{name}": f"U1.{chip[f'SEG{name.upper()}']} U2.{shows[name]}"
                for name in ("a", "b", "c", "d", "e", "f", "g", "DP")}
    digits = {f"K{k}": f"U1.{chip[f'DIG{k}']} U2.{shows[f'DIG{k + 1}']}" for k in range(4)}
    return circuit(
        [stock("A1", "arduino-nano"), stock("U1", "max7219"), stock("U2", "cc56-12"),
         part("R1", ohms, R), *([part("R2", "10k", R)] if behind else [])],
        OUT=f"U1.{chip['DOUT']} {behind}",
        P5V=f"{on('+5V')} U1.{chip['V+']} R1.2 {behind and 'R2.2'}", GND=f"{on('GND')} U1.4 U1.9",
        SET=f"U1.{chip['ISET']} {iset}", DIN=f"{on('D12')} U1.{chip['DIN']}",
        CLK=f"{on('D11')} U1.{chip['CLK']}", LOAD=f"{on('D10')} U1.{chip['LOAD']}",
        **segments, **digits,
    )


@pytest.mark.parametrize("behind", ["", "R2.1"])
def test_a_max7219_lights_the_digits_wired_to_it(behind: str) -> None:
    """With something on its DOUT it hears the circuit's own edges, and alone the program's."""
    simulation = Simulation(driven(behind=behind), LOOKUP, window=0.1,
                            programs={"A1": program("digits")})
    assert simulation.models["U1"].spi is None if behind else simulation.models["U1"].spi
    steps = 0
    solve = simulation._solver.step

    def step() -> None:
        nonlocal steps
        steps += 1
        solve()

    simulation._solver.step = step  # type: ignore[method-assign]
    simulation.advance(0.004)
    # Ten messages of sixteen bits: some 480 edges, solved for only where a part needs them.
    assert steps > 900 if behind else steps < 150
    simulation.advance(0.12)
    levels = {lamp.which: lamp.level for lamp in simulation.lamps() if lamp.ref == "U2"}
    assert digits_shown(levels, 4) == "12.34"
    assert min(level for which, level in levels.items() if which in ("1B", "2A", "4G")) > 0.05
    assert levels["1A"] < 0.001
    assert not simulation.findings and not simulation.skipped


@pytest.mark.parametrize(("iset", "ohms", "code"), [
    ("", "10k", "iset-open"), ("R1.1", "4k7", "iset-too-low")])
def test_a_max7219_says_what_its_iset_wants(iset: str, ohms: str, code: str) -> None:
    simulation = Simulation(driven(iset, ohms), LOOKUP, window=0.1, programs={"A1": program("digits")})
    simulation.advance(0.12)
    assert code in {finding.code for finding in simulation.findings}


def scroller(size: str, *, straight: bool = True) -> PerfDocument:
    m = pins_of("max7219-matrix")
    through = [] if straight else [part("R1", "1k", "r-axial-4")]
    return circuit(
        [stock("A1", "arduino-nano"), stock("J1", "max7219-matrix", size), *through],
        P5V=f"{on('+5V')} J1.{m['VCC']}", GND=f"{on('GND')} J1.{m['GND']}",
        N1=f"{on('D11')} J1.{m['DIN']}", N3=f"{on('D10')} J1.{m['CS']}",
        **({"N2": f"{on('D13')} J1.{m['CLK']}"} if straight else
           {"N2": f"{on('D13')} R1.1", "N4": f"R1.2 J1.{m['CLK']}"}),
    )


WORD = [
    "######..#######.######..#######.",
    "##...##.##......##...##.##......",
    "##...##.##......##...##.##......",
    "######..#####...######..#####...",
    "##......##......##.##...##......",
    "##......##......##..##..##......",
    "##......#######.##...##.##......",
    "................................",
]


def dots(simulation: Simulation) -> list[str]:
    screen = simulation.screen("J1")
    assert isinstance(screen, DotScreen) and (screen.height, len(screen.pages)) == (8, screen.width)
    return ["".join("#" if column >> y & 1 else "." for column in screen.pages) for y in range(8)]


@pytest.mark.parametrize("straight", [True, False])
def test_a_word_runs_over_a_board_of_four_matrices(straight: bool) -> None:
    simulation = Simulation(scroller("MAX7219 8x32", straight=straight), LOOKUP, window=0.5,
                            programs={"A1": program("word")})
    assert ("J1", "display-matrices") in simulation.notes
    simulation.advance(0.1)
    assert dots(simulation) == WORD
    lit = sum(row.count("#") for row in WORD)
    assert simulation.models["J1"].read(simulation._solver.v).amps == pytest.approx(
        0.004 + 0.005 * lit * 7 / 32, rel=0.03)
    simulation.advance(0.35)
    moved = dots(simulation)
    steps = next(k for k in range(1, 8) if moved == [row[k:] + row[:k] for row in WORD])
    assert 2 <= steps <= 5
    assert not simulation.findings


@pytest.mark.parametrize(("size", "width"), [
    ("MAX7219 8x8", 8), ("MAX7219", 8), ("MAX7219 32x8", 32), ("MAX7219 8 x 64", 64), ("MAX7219 8x12", 8)])
def test_a_matrix_is_as_wide_as_its_value_says(size: str, width: int) -> None:
    simulation = Simulation(scroller(size), LOOKUP)
    screen = simulation.screen("J1")
    assert isinstance(screen, DotScreen) and screen.width == width
