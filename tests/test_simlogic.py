"""The logic chips of the simulation (src/perfboard_studio/simlogic.py): each by its truth table, and
some of them soldered to what they are bought for."""

from __future__ import annotations

import re
from typing import Any

import pytest

from perfboard_studio.simlogic import DIGITAL, Digital
from perfboard_studio.simparts import digits_shown
from perfboard_studio.simulation import Simulation

from .test_simulation import BY_ID, LOOKUP, R, circuit, codes, part, pins_of, rises, stock, volts

NEW = ("cd4001", "cd4071", "cd4081", "cd4069", "cd4026", "cd4040", "cd4094", "cd4511", "74hc02", "74hc74",
       "74hc125", "74hc164", "74hc244", "74hc393", "74hc541", "74hc573", "74ls47")


class Chip:
    """One by itself, its inputs set by name."""

    def __init__(self, id_: str) -> None:
        text = BY_ID[id_].placed_value.upper()
        (make,) = [make for pattern, make in DIGITAL if re.match(pattern + r"(?!\d)", text)]
        self.chip: Digital = make()
        self.names = {name.upper(): number for number, name in BY_ID[id_].pin_names}
        self.memory: Any = self.chip.memory
        self.levels = dict.fromkeys(self.chip.inputs, False)

    def set(self, **levels: int) -> Chip:
        """``n1OE`` is ~1OE, and ``_1A`` is 1A."""
        for name, level in levels.items():
            name = name.removeprefix("_")
            name = f"~{name[1:]}" if name[0] == "n" else name
            self.levels[name if name in self.levels else self.names[name]] = bool(level)
        x = tuple(self.levels.values())
        self.memory = self.chip.logic(self.memory, x)
        # Asked again with nothing moved, it stays where it is: the solver asks every step.
        assert self.chip.logic(self.memory, x) == self.memory
        return self

    def tick(self, name: str = "CLK", times: int = 1) -> Chip:
        for _ in range(times):
            self.set(**{name: 1}).set(**{name: 0})
        return self

    def __getitem__(self, names: str) -> str:
        """Its outputs of these names as 1, 0 and z for one that has let go."""
        out = dict(zip(self.chip.outputs, self.chip.drive(self.memory, tuple(self.levels.values())), strict=True))
        return "".join("z" if out[name] is None else str(int(bool(out[name]))) for name in names.split())


@pytest.mark.parametrize("id_", NEW)
def test_every_pin_a_model_names_is_one_the_library_gives_the_chip(id_: str) -> None:
    pins = pins_of(id_)
    top, ground = (next(pins[n] for n in names if n in pins) for names in (("VCC", "VDD"), ("GND", "VSS")))
    run = Simulation(circuit([stock("J1", "power-header-2", "5V"), stock("U1", id_)],
                             P5V=f"J1.1 U1.{top}", GND=f"J1.2 U1.{ground}"), LOOKUP)
    run.advance(0.01)
    assert not run.skipped and run.reading("U1").state == ""
    # Between them, what it reads and what it drives are all of its legs but the two of its supply.
    chip = Chip(id_).chip
    used = {pins.get(name) or pins.get(name.lower(), name) for name in (*chip.inputs, *chip.outputs)}
    assert used | {top, ground} == set(pins.values())


@pytest.mark.parametrize(("id_", "table"), [
    ("cd4001", "1000"), ("74hc02", "1000"), ("cd4071", "0111"), ("cd4081", "0001"),
])
def test_a_gate_is_its_truth_table(id_: str, table: str) -> None:
    chip = Chip(id_)
    assert "".join(chip.set(_1A=k >> 1, _1B=k & 1)["1Y"] for k in range(4)) == table
    assert "".join(chip.set(_4A=k >> 1, _4B=k & 1)["4Y"] for k in range(4)) == table


def test_binary_counters_count_as_their_clock_falls() -> None:
    chip = Chip("cd4040")
    assert chip.set(CLK=1)["Q1"] == "0" and chip.set(CLK=0)["Q1"] == "1"
    assert chip.tick(times=2047)["Q12 Q11 Q1"] == "100"
    assert chip.tick(times=2048)["Q12 Q1"] == "00"
    assert chip.tick(times=5).set(RESET=1)["Q1 Q2 Q3"] == "000"
    two = Chip("74hc393").tick("_1CLK", 10).tick("_2CLK", 3)
    assert two["1QD 1QC 1QB 1QA"] == "1010" and two["2QD 2QC 2QB 2QA"] == "0011"
    assert two.set(_1CLR=1)["1QD 1QB 2QA"] == "001"


def test_a_74hc74_divides_by_two_and_its_set_and_clear_are_low() -> None:
    chip = Chip("74hc74").set(n1PRE=1, n1CLR=1, n2PRE=1, n2CLR=1)
    said = ""
    for _ in range(4):
        chip.set(_1D=chip["~1Q"] == "1").tick("_1CLK")
        said += chip["1Q"]
    assert said == "1010"
    assert chip.set(n1PRE=0)["1Q ~1Q"] == "10" and chip.set(n1PRE=1, n1CLR=0)["1Q ~1Q"] == "01"
    assert chip.set(n1PRE=0)["1Q ~1Q"] == "11"


def test_shift_registers_take_in_a_bit_a_clock() -> None:
    chip = Chip("74hc164").set(nCLR=1, A=1)
    assert chip.tick()["QA"] == "0"
    assert chip.set(B=1).tick(times=2).set(B=0).tick()["QA QB QC QD"] == "0110"
    assert chip.set(nCLR=0)["QA QB QC QD QH"] == "00000"

    chip = Chip("cd4094").set(DATA=1)
    assert chip.tick()["Q1 QS"] == "z0"
    # Held until the strobe, and then followed for as long as it is high.
    assert chip.set(OE=1)["Q1 Q2"] == "00" and chip.set(STROBE=1)["Q1 Q2"] == "10"
    assert chip.set(DATA=0).tick()["Q1 Q2"] == "01"
    chip.set(STROBE=0).tick(times=5)
    assert chip["Q1 Q2 QS Q'S"] == "0100"
    assert chip.set(CLK=1)["QS Q'S"] == "10" and chip.set(CLK=0)["QS Q'S"] == "11"


def test_a_latch_holds_and_a_buffer_lets_go() -> None:
    chip = Chip("74hc573").set(LE=1, _1D=1, _8D=1)
    assert chip["1Q 2Q 8Q"] == "101"
    assert chip.set(LE=0).set(_1D=0, _2D=1)["1Q 2Q 8Q"] == "101" and chip.set(nOE=1)["1Q 8Q"] == "zz"
    chip = Chip("74hc125").set(_1A=1, _2A=1, n2OE=1)
    assert chip["1Y 2Y 3Y"] == "1z0"
    chip = Chip("74hc244").set(_1A1=1, _2A4=1, n2OE=1)
    assert chip["1Y1 1Y2 2Y4"] == "10z" and chip.set(n1OE=1, n2OE=0)["1Y1 2Y3 2Y4"] == "z01"
    chip = Chip("74hc541").set(A1=1, A8=1)
    assert chip["Y1 Y2 Y8"] == "101" and chip.set(**{"n" + "OE1": 1})["Y1 Y8"] == "zz"
    assert chip.set(nOE1=0, nOE2=1)["Y1 Y8"] == "zz"


def test_a_4026_counts_and_shows_what_it_counts() -> None:
    chip = Chip("cd4026")
    assert chip["A G DEO COUT UCS"] == "00011"
    segments = "A B C D E F G"
    assert chip.set(DEI=1)[segments] == "1111110"
    assert chip.tick(times=2)[segments] == "1101101" and chip["UCS COUT DEO"] == "011"
    assert chip.set(INH=1).tick()[segments] == "1101101"
    assert chip.set(INH=0).tick(times=4)[segments] == "1011111" and chip["COUT"] == "0"
    assert chip.tick(times=3)[segments] == "1111011" and chip.tick()["COUT"] == "1"
    assert chip.tick(times=3).set(RESET=1)[segments] == "1111110"


def digit(id_: str, number: int, supply: str = "5V", ohms: str = "330", **ties: str) -> Simulation:
    """``number`` on A to D of a decoder with its digit, as the sheets draw it. ``ties`` puts a pin
    on a net, or leaves it open with ""."""
    pins = {name: pin for pin, name in BY_ID[id_].pin_names}
    sinks = id_ == "74ls47"
    shown = pins_of("sa56-11" if sinks else "sc56-11")
    rail = f"P{supply}"
    nets = {rail: ["J1.1", f"U1.{pins['VCC' if sinks else 'VDD']}"], "GND": ["J1.2", f"U1.{pins['GND' if sinks else 'VSS']}"]}
    if not sinks:
        ties = {"~LT": rail, "~BL": rail, "LE": "GND", **ties}
    for bit, name in enumerate("ABCD"):
        ties.setdefault(name, rail if number >> bit & 1 else "GND")
    for name, net in ties.items():
        if net:
            nets.setdefault(net, []).append(f"U1.{pins[name]}")
    parts = [stock("J1", "power-header-2", supply), stock("U1", id_), stock("D1", "sa56-11" if sinks else "sc56-11")]
    common = "CA" if "CA" in shown else "CC"
    nets[rail if sinks else "GND"].append(f"D1.{shown[common]}")
    for k, name in enumerate("abcdefg", 1):
        parts.append(part(f"R{k}", ohms, R))
        nets[f"S{k}"] = [f"U1.{pins[name]}", f"R{k}.1"]
        nets[f"T{k}"] = [f"R{k}.2", f"D1.{shown[name]}"]
    run = Simulation(circuit(parts, **{net: " ".join(on) for net, on in nets.items()}), LOOKUP)
    assert run.advance(0.02)
    return run


def reads(run: Simulation) -> str:
    model = run.models["D1"]
    return digits_shown({name: diode.currents(run.volts)[0] * 50 for name, _, diode in model.lamps}, model.digits)


@pytest.mark.parametrize("id_", ["cd4511", "74ls47"])
def test_a_decoder_and_its_digit_show_the_number(id_: str) -> None:
    said = ""
    for number in range(10):
        run = digit(id_, number)
        assert not run.findings, (number, run.findings)
        said += reads(run)
    # Without its tail a 6 is the letter b to anyone, which these two chips are known for.
    assert said == "012345b789"
    assert reads(digit(id_, 15)) == ""


def test_a_4511_lifts_a_segment_to_a_volt_under_its_supply() -> None:
    run = digit("cd4511", 8, "9V")
    # 7.5 mA to the ohms and the drop of its sheet's sixth figure: some 1 V at 15 mA.
    amps = run.reading("R1").amps
    assert amps is not None and abs(amps) == pytest.approx(0.017, abs=0.002)
    assert 9 - volts(run, "S1") == pytest.approx(1.35, abs=0.1)
    assert reads(digit("cd4511", 3, **{"~BL": "GND"})) == "" and reads(digit("cd4511", 3, **{"~LT": "GND"})) == "8"
    hard = digit("cd4511", 8, "9V", ohms="100")
    assert hard.advance(0.3) and "over-current" in codes(hard)


def test_a_74ls47_leaves_a_leading_nought_dark_and_says_so() -> None:
    for number, shows, ripple in ((0, "", 0.0), (1, "1", 5.0)):
        run = digit("74ls47", number, **{"~RBI": "GND", "~BI/RBO": "RBO"})
        assert reads(run) == shows and volts(run, "RBO") == pytest.approx(ripple, abs=0.1)
    assert reads(digit("74ls47", 7, **{"~BI/RBO": "GND"})) == "" and reads(digit("74ls47", 7, **{"~LT": "GND"})) == "8"
    # Its inputs are high by themselves: with nothing on A to D it is asked for a fifteen.
    assert reads(digit("74ls47", 0, A="", B="", C="", D="")) == ""
    high = digit("74ls47", 1, "9V")
    assert high.advance(0.3) and "over-voltage" in codes(high)


def test_the_two_timers_of_a_556_run_each_at_its_own_pace() -> None:
    p = pins_of("ne556")
    parts = [stock("J1", "power-header-2", "9V"), stock("U1", "ne556")]
    nets = {"P9V": f"J1.1 U1.{p['VCC']} U1.{p['1RESET']} U1.{p['2RESET']}", "GND": f"J1.2 U1.{p['GND']}"}
    for k, farads in ((1, "1uF"), (2, "2.2uF")):
        parts += [part(f"R{k}1", "10k", R), part(f"R{k}2", "47k", R), part(f"C{k}", farads, "c-disc-p2")]
        nets["P9V"] += f" R{k}1.1"
        nets["GND"] += f" C{k}.2"
        nets[f"DIS{k}"] = f"R{k}1.2 R{k}2.1 U1.{p[f'{k}DIS']}"
        nets[f"CAP{k}"] = f"R{k}2.2 C{k}.1 U1.{p[f'{k}THR']} U1.{p[f'{k}TRIG']}"
        nets[f"OUT{k}"] = f"U1.{p[f'{k}OUT']} R{k}3.1"
        nets["GND"] += f" R{k}3.2"
        parts.append(part(f"R{k}3", "10k", R))
    run = Simulation(circuit(parts, **nets), LOOKUP, window=1.0)
    assert run.advance(1.0) and not run.findings and not run.skipped
    for name, farads in (("OUT1", 1e-6), ("OUT2", 2.2e-6)):
        first, second, *_ = rises(run, name, 4.0)[1:]
        assert second - first == pytest.approx(0.693 * (10e3 + 2 * 47e3) * farads, rel=0.03)


def test_a_half_of_a_556_that_is_not_used_is_not_called_open() -> None:
    p = pins_of("ne556")
    nets = {"P9V": f"J1.1 U1.{p['VCC']} U1.{p['2RESET']}", "GND": f"J1.2 U1.{p['GND']} U1.{p['2TRIG']} R1.2",
            "OUT": f"U1.{p['2OUT']} R1.1"}
    run = Simulation(circuit([stock("J1", "power-header-2", "9V"), stock("U1", "ne556"), part("R1", "1k", R)], **nets), LOOKUP)
    run.advance(0.05)
    assert run.reading("U1").state == "high"
    assert [(f.code, f.pin) for f in run.findings] == [("floating-input", p["2THR"])]


def test_a_clock_that_is_high_as_the_power_comes_is_not_counted() -> None:
    """A 555 starts high, and so does the carry of a 4026: two digits began at 11."""
    c, t = pins_of("cd4026"), pins_of("ne555")
    run = Simulation(circuit(
        [stock("J1", "power-header-2", "9V"), stock("U1", "ne555"), stock("U2", "cd4026"), stock("U3", "cd4026"),
         part("R1", "10k", R), part("R2", "68k", R), part("C1", "1uF", "c-disc-p2")],
        P9V=f"J1.1 U1.{t['VCC']} U1.{t['RESET']} R1.1 U2.{c['VDD']} U2.{c['DEI']} U3.{c['VDD']} U3.{c['DEI']}",
        GND=f"J1.2 U1.{t['GND']} C1.2 " + " ".join(f"{u}.{c[n]}" for u in ("U2", "U3") for n in ("VSS", "INH", "RESET")),
        DIS=f"R1.2 R2.1 U1.{t['DIS']}", CAP=f"R2.2 C1.1 U1.{t['THR']} U1.{t['TRIG']}",
        CLK=f"U1.{t['OUT']} U2.{c['CLK']}", CARRY=f"U2.{c['COUT']} U3.{c['CLK']}",
        ONES=f"U2.{c['a']}", TENS=f"U3.{c['a']}",
    ), LOOKUP)
    # A nought has its segment a, and a one has not.
    assert run.advance(0.05) and min(volts(run, "ONES"), volts(run, "TENS")) > 8
    assert run.advance(0.17) and volts(run, "ONES") < 1 < volts(run, "TENS")
    # The tenth clock is the first the second one sees.
    assert run.advance(1.15) and volts(run, "TENS") < 1
