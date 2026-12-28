"""Switching the board on (src/perfboard_studio/simulation.py and simparts.py).

The circuits are drawn here pin by pin and the expected numbers come from the datasheet's own
formulas, so a model that drifted would be caught by the formula and not by an old run.
"""

from __future__ import annotations

import math
import pathlib
import string
from collections.abc import Sequence
from dataclasses import replace
from itertools import pairwise

import pytest

from perfboard_studio.breadboard import breadboard
from perfboard_studio.catalog import CATALOG
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import (
    Board,
    BodyArchetype,
    ComponentInstance,
    DocumentMeta,
    HoleCoord,
    Net,
    NetNode,
    PerfDocument,
    SchematicPart,
)
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.simparts import (
    KINDS,
    STATES,
    SUPPLY_LIMITS,
    cell_ohms,
    digits_shown,
    quantity,
    supply_limits,
    volts_in,
)
from perfboard_studio.simulation import MESSAGES, Drive, SimFinding, Simulation, message_fields

LOOKUP = footprint_lookup()
EXAMPLES = pathlib.Path(__file__).resolve().parent.parent / "examples"
BY_ID = {part.id: part for part in CATALOG}

R, DISC, CAN, LED = "r-axial-3", "c-disc-p2", "c-elec-d5-p2", "led-5mm"


def part(ref: str, value: str, footprint: str) -> SchematicPart:
    return SchematicPart(id=f"c-{ref.lower()}", ref=ref, value=value, footprint_id=footprint)


def stock(ref: str, catalog_id: str, value: str | None = None) -> SchematicPart:
    """A part as the Library places it: its names, its symbol and its value."""
    known = BY_ID[catalog_id]
    return SchematicPart(
        id=f"c-{ref.lower()}", ref=ref, value=known.placed_value if value is None else value,
        footprint_id=known.footprint_id, pin_names=known.pin_names, symbol=known.symbol,
        pin_roles=known.pin_roles,
    )


def circuit(parts: list[SchematicPart], **nets: str) -> PerfDocument:
    """``nets`` are "R1.1 D1.2" by name: GND is a ground, and P5V is the power net +5V."""
    made = []
    for name, pins in nets.items():
        shown = name.replace("P", "+", 1) if name.startswith("P") and name[1:2].isdigit() else name
        net_class = "ground" if name == "GND" else "power" if shown != name else "signal"
        nodes = tuple(NetNode(*pin.split(".")) for pin in pins.split())
        made.append(Net(id=f"n-{name}", name=shown, nodes=nodes, net_class=net_class))
    return PerfDocument(
        meta=DocumentMeta(name="t", created="", modified=""),
        board=Board(type="perfboard", cols=30, rows=30, pitch=2.54, thickness=1.6,
                    material="FR4", pad_diameter=2.0, drill_diameter=1.0),
        parts=tuple(parts),
        nets=tuple(made),
    )


def run(doc: PerfDocument, seconds: float = 1.0, *, window: float = 1.0) -> Simulation:
    simulation = Simulation(doc, LOOKUP, window=window)
    assert simulation.advance(seconds)
    return simulation


def volts(simulation: Simulation, name: str) -> float:
    node = simulation.node_named(name)
    assert node is not None, [n.name for n in simulation.nodes]
    return simulation.volts[node.index]


def rises(simulation: Simulation, name: str, level: float) -> list[float]:
    node = simulation.node_named(name)
    assert node is not None
    found = []
    trace = list(simulation.trace)
    for (_, before), (t, after) in pairwise(trace):
        if before[node.index] < level <= after[node.index]:
            found.append(t)
    return found


def codes(simulation: Simulation) -> set[str]:
    return {finding.code for finding in simulation.findings}


# -- values ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "ohms"),
    [("330", 330), ("330R", 330), ("4k7", 4700), ("4.7k", 4700), ("10 kΩ", 1e4), ("1M", 1e6),
     ("4R7", 4.7), ("10k 1%", 1e4), ("2,2k", 2200), ("0R", 0), ("10K", 1e4), ("1MEG", 1e6),
     ("220 ohm", 220), ("100 5%", 100), ("47 1W", 47),
     ("10,000", 1e4), ("10 000", 1e4), ("10.000 ohm", 1e4), ("1,000,000", 1e6), ("4.700k", 4700),
     ("0,100", 0.1), ("10.00", 10), ("100 100mW", 100), ("10 kilo ohm", 1e4), ("1 mega-ohm", 1e6),
     ("220E", 220), ("0E", 0), ("1E3", None),
     ("", None), ("3296W", None), ("100nF", None), ("R1", None), ("LDR", None), ("1N4148", None)],
)
def test_a_resistors_value_is_read_or_refused(text: str, ohms: float | None) -> None:
    assert quantity(text, "ohms") == (None if ohms is None else pytest.approx(ohms))


@pytest.mark.parametrize(
    ("text", "farads"),
    [("100nF", 1e-7), ("0.1uF", 1e-7), ("4u7", 4.7e-6), ("22pF", 22e-12), ("470µF 25V", 470e-6),
     ("104", 1e-7), ("223", 22e-9), ("10u", 1e-5), ("0.01uF", 1e-8),
     ("100", 10e-12), ("10k", None), ("", None), ("0.1", None),
     ("2,200uF 16V", 2.2e-3), ("1 000 uF", 1e-3), ("2.200uF", 2.2e-6), ("0,100uF", 1e-7),
     ("10 microfarad", 1e-5), ("100 nanofarads", 1e-7), ("22 pico farad", 22e-12)],
)
def test_a_capacitors_value_is_read_or_refused(text: str, farads: float | None) -> None:
    assert quantity(text, "farads") == (None if farads is None else pytest.approx(farads))


@pytest.mark.parametrize(
    ("text", "expected"),
    [("+12V", 12), ("3V3", 3.3), ("9V BAT", 9), ("SRD-05VDC-SL-C", 5), ("-12V", -12),
     ("5V IN", 5), ("100uF 25V", 25), ("1.5 V", 1.5), ("DC IN", None), ("VIN", None),
     ("CD4017", None), ("", None)],
)
def test_a_voltage_is_read_where_one_is_written(text: str, expected: float | None) -> None:
    assert volts_in(text) == (None if expected is None else pytest.approx(expected))


# -- an LED, and what it says ----------------------------------------------


def led_circuit(ohms: str, colour: str = "Red LED") -> PerfDocument:
    return circuit(
        [stock("J1", "power-header-2", "5V"), part("R1", ohms, R), part("D1", colour, LED)],
        P5V="J1.1 R1.1", A="R1.2 D1.1", GND="D1.2 J1.2",
    )


def test_an_led_lights_with_the_current_its_resistor_gives_it() -> None:
    simulation = run(led_circuit("330"))
    reading = simulation.reading("D1")
    assert reading is not None
    assert reading.amps == pytest.approx((5 - 1.9) / 330, rel=0.05)
    assert reading.state == "lit"
    assert not simulation.findings
    assert simulation.supply_amps("J1") == pytest.approx(reading.amps, rel=0.01)


def test_an_led_with_no_resistor_to_speak_of_is_reported() -> None:
    simulation = run(led_circuit("10"))
    finding = next(f for f in simulation.findings if f.code == "led-over-current")
    assert finding.ref == "D1"
    assert "30 mA" in finding.message


def test_a_hot_resistor_is_reported_with_its_watts() -> None:
    doc = circuit(
        [stock("J1", "power-header-2", "12V"), part("R1", "100", R)],
        P12V="J1.1 R1.1", GND="R1.2 J1.2",
    )
    simulation = run(doc)
    assert simulation.watts("R1") == pytest.approx(1.44, rel=0.02)
    assert "over-power" in codes(simulation)


def test_an_led_backwards_stays_dark() -> None:
    doc = circuit(
        [stock("J1", "power-header-2", "5V"), part("R1", "330", R), part("D1", "LED", LED)],
        P5V="J1.1 R1.1", A="R1.2 D1.2", GND="D1.1 J1.2",
    )
    simulation = run(doc)
    reading = simulation.reading("D1")
    assert reading is not None and reading.state == "dark"
    assert ("D1", "led-colour") in simulation.notes

    found = next(f for f in simulation.findings if f.ref == "D1")
    assert found.code == "led-backwards" and found.numbers["volts"] == pytest.approx(5.0, abs=0.1)


def test_an_led_the_right_way_round_or_with_another_across_it_is_not_accused() -> None:
    """Two LEDs either way round across each other say which way a supply is wired: one of
    them is always backwards, by no more than the other's own drop."""
    led = [part("D1", "red LED", LED), part("D2", "green LED", LED)]
    simulation = run(circuit(
        [stock("J1", "power-header-2", "5V"), part("R1", "330", R), *led],
        P5V="J1.1 R1.1", A="R1.2 D1.1 D2.2", GND="D1.2 D2.1 J1.2",
    ))
    assert simulation.reading("D1").state == "lit" and simulation.reading("D2").state == "dark"
    assert "led-backwards" not in codes(simulation)


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.perf")), ids=lambda p: p.stem)
def test_no_example_has_an_led_in_backwards(path: pathlib.Path) -> None:
    simulation = run(parse_document_or_throw(path.read_text(encoding="utf-8")), 2.0)
    assert "led-backwards" not in codes(simulation)


# -- the 555 ---------------------------------------------------------------


def astable(r1: str, r2: str, c: str, chip: str = "NE555") -> PerfDocument:
    return circuit(
        [stock("J1", "power-header-2", "9V"), stock("U1", "ne555", chip), part("R1", r1, R),
         part("R2", r2, R), part("C1", c, DISC), part("C2", "10nF", DISC),
         part("R3", "10k", R)],
        P9V="J1.1 U1.8 U1.4 R1.1", GND="J1.2 U1.1 C1.2 C2.2 R3.2", DIS="U1.7 R1.2 R2.1",
        THR="U1.6 U1.2 R2.2 C1.1", CTRL="U1.5 C2.1", OUT="U1.3 R3.1",
    )


@pytest.mark.parametrize(
    ("r1", "r2", "c", "ohms1", "ohms2", "farads"),
    [("10k", "100k", "1uF", 1e4, 1e5, 1e-6), ("10k", "15k", "10nF", 1e4, 1.5e4, 1e-8),
     ("4k7", "47k", "100nF", 4.7e3, 4.7e4, 1e-7)],
)
@pytest.mark.parametrize("steps", [500, 4000])
def test_a_555_runs_at_its_datasheets_frequency(
    r1: str, r2: str, c: str, ohms1: float, ohms2: float, farads: float, steps: int
) -> None:
    """0.693 (R1 + 2 R2) C, at any step length: the step is cut back to land on a threshold,
    so the period belongs to the circuit."""
    period = math.log(2) * (ohms1 + 2 * ohms2) * farads
    simulation = run(astable(r1, r2, c), 8 * period, window=period * 24 * 500 / steps)
    edges = rises(simulation, "OUT", 4.0)
    # The first cycle starts from an empty capacitor and is longer, in the formula's terms by
    # ln 3 for ln 2; the trace of the finer run only reaches back over the last few.
    edges = [edge for edge in edges if edge > 1.5 * period]
    assert len(edges) >= 2
    measured = (edges[-1] - edges[0]) / (len(edges) - 1)
    assert measured == pytest.approx(period, rel=0.015)


def test_the_frequency_read_off_the_trace_is_the_circuits() -> None:
    simulation = run(astable("10k", "100k", "1uF"), 2.0, window=1.0)
    out, supply = simulation.node_named("OUT"), simulation.node_named("+9V")
    assert out is not None and supply is not None
    assert simulation.frequency(out.index) == pytest.approx(1.44 / 210e3 / 1e-6, rel=0.02)
    assert simulation.frequency(supply.index) is None
    # Looked at more closely, the run goes on from where it was with a shorter memory.
    simulation.set_window(0.2)
    assert simulation.advance(2.5)
    assert simulation.trace[-1][0] - simulation.trace[0][0] <= 0.22


def test_a_555s_output_and_a_cmos_555s_reach_what_theirs_reach() -> None:
    high = {}
    for chip in ("NE555", "TLC555"):
        simulation = run(astable("10k", "100k", "1uF", chip), 1.0)
        node = simulation.node_named("OUT")
        assert node is not None
        high[chip] = max(v[node.index] for _, v in simulation.trace)
    assert high["NE555"] == pytest.approx(9 - 1.2, abs=0.1)
    assert high["TLC555"] == pytest.approx(9, abs=0.1)


def test_a_555_held_in_reset_does_nothing() -> None:
    doc = circuit(
        [stock("J1", "power-header-2", "9V"), stock("U1", "ne555"), part("R1", "10k", R),
         part("R2", "10k", R), part("C1", "100nF", DISC)],
        P9V="J1.1 U1.8 R1.1", GND="J1.2 U1.1 U1.4 C1.2", DIS="U1.7 R1.2 R2.1",
        THR="U1.6 U1.2 R2.2 C1.1",
    )
    simulation = run(doc, 0.1, window=0.1)
    reading = simulation.reading("U1")
    assert reading is not None and reading.state == "low"


def test_an_oscillator_has_no_rest_and_says_so() -> None:
    assert not Simulation(astable("10k", "100k", "1uF"), LOOKUP).settle()
    simulation = Simulation(led_circuit("330"), LOOKUP)
    assert simulation.settle()
    reading = simulation.reading("D1")
    assert reading is not None and reading.state == "lit"


# -- transistors, relays, regulators, amplifiers ----------------------------


def relay_circuit(*, flyback: bool) -> PerfDocument:
    parts = [stock("J1", "power-header-2", "5V"), stock("K1", "srd-05vdc-sl-c"),
             stock("Q1", "bc337"), part("R1", "470", R), stock("SW1", "tact-6x6"),
             part("R2", "330", R), part("D2", "Green LED", LED)]
    low, high = "K1.5 Q1.1", "J1.1 K1.2 SW1.1 K1.1"
    if flyback:
        parts.append(stock("D1", "1n4148"))
        low, high = f"{low} D1.2", f"{high} D1.1"
    return circuit(parts, P5V=high, COIL=low, BASE="R1.2 Q1.2", SW="SW1.2 R1.1",
                   GND="Q1.3 J1.2 D2.2", LOAD="K1.3 R2.1", LED="R2.2 D2.1")


def test_a_button_pulls_a_relay_in_and_its_contact_lights_a_lamp() -> None:
    simulation = run(relay_circuit(flyback=True), 0.1, window=0.2)
    states = lambda: (simulation.reading("K1").state, simulation.reading("D2").state)  # type: ignore[union-attr]  # noqa: E731
    assert states() == ("released", "dark")
    simulation.set_control("SW1", 1)
    simulation.advance(0.2)
    assert states() == ("energised", "lit")
    simulation.set_control("SW1", 0)
    simulation.advance(0.3)
    assert states() == ("released", "dark")
    assert not simulation.findings


def test_a_relay_with_no_flyback_diode_breaks_its_transistor_down() -> None:
    simulation = run(relay_circuit(flyback=False), 0.05, window=0.2)
    simulation.set_control("SW1", 1)
    simulation.advance(0.15)
    assert "breakdown" not in codes(simulation)
    simulation.set_control("SW1", 0)
    simulation.advance(0.25)
    assert [f.ref for f in simulation.findings if f.code == "breakdown"] == ["Q1"]


@pytest.mark.parametrize(
    ("regulator", "output"), [("7805", 5.0), ("7812", 12.0), ("ld1117v33", 3.3), ("78l05", 5.0)]
)
def test_a_regulator_holds_its_output_and_says_when_it_cannot(regulator: str, output: float) -> None:
    names = {name: number for number, name in BY_ID[regulator].pin_names}
    doc = circuit(
        [stock("J1", "power-header-2", "15V"), stock("U1", regulator), part("R1", "1k", R),
         part("C1", "10uF", CAN)],
        P15V=f"J1.1 U1.{names['IN']}", GND=f"J1.2 U1.{names['GND']} R1.2 C1.2",
        VOUT=f"U1.{names['OUT']} R1.1 C1.1",
    )
    simulation = run(doc)
    assert volts(simulation, "VOUT") == pytest.approx(output, rel=0.01)
    assert not simulation.findings
    simulation.set_supply("J1", output + 0.5)
    simulation.advance(2.0)
    assert volts(simulation, "VOUT") < output * 0.96
    assert "regulator-dropout" in codes(simulation)


def test_an_lm317_gives_what_its_two_resistors_ask_for() -> None:
    doc = circuit(
        [stock("J1", "power-header-2", "15V"), stock("U1", "lm317t"), part("R1", "240", R),
         part("R2", "1k5", R)],
        P15V="J1.1 U1.3", VOUT="U1.2 R1.1", ADJ="U1.1 R1.2 R2.1", GND="R2.2 J1.2",
    )
    expected = 1.25 * (1 + 1500 / 240) + 50e-6 * 1500
    assert volts(run(doc), "VOUT") == pytest.approx(expected, rel=0.01)


def test_an_op_amp_amplifies_by_its_resistors_and_stops_at_its_rail() -> None:
    doc = circuit(
        [stock("J1", "power-header-2", "9V"), stock("U1", "lm358"), stock("RV1", "rv09-pot"),
         part("R1", "10k", R), part("R2", "20k", R)],
        P9V="J1.1 U1.8 RV1.3", GND="J1.2 U1.4 RV1.1 R1.2", IN="RV1.2 U1.3",
        FB="U1.2 R1.1 R2.1", OUT="U1.1 R2.2",
    )
    simulation = run(doc, 0.0)
    simulation.set_control("RV1", 0.2)
    simulation.advance(0.05)
    assert volts(simulation, "OUT") == pytest.approx(3 * volts(simulation, "IN"), rel=0.005)
    assert volts(simulation, "IN") == pytest.approx(1.8, rel=0.02)
    simulation.set_control("RV1", 1.0)
    simulation.advance(0.1)
    assert volts(simulation, "OUT") == pytest.approx(9 - 1.4, abs=0.2)


def test_a_comparator_only_pulls_down() -> None:
    doc = circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", "lm393"), stock("RV1", "rv09-pot"),
         part("R1", "10k", R), part("R2", "10k", R), part("R3", "10k", R)],
        P5V="J1.1 U1.8 RV1.3 R1.1 R3.1", GND="J1.2 U1.4 RV1.1 R2.2", REF="R1.2 R2.1 U1.2",
        IN="RV1.2 U1.3", OUT="U1.1 R3.2",
    )
    simulation = run(doc, 0.0)
    for position, expected in ((0.9, 5.0), (0.1, 0.0), (0.7, 5.0)):
        simulation.set_control("RV1", position)
        simulation.advance(simulation.time + 0.05)
        assert volts(simulation, "OUT") == pytest.approx(expected, abs=0.1)


def test_a_mosfet_and_an_optocoupler_switch() -> None:
    doc = circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", "pc817"), stock("Q1", "irlz44n"),
         part("R1", "330", R), part("R2", "10k", R), part("R3", "100", R),
         stock("SW1", "tact-6x6")],
        P5V="J1.1 SW1.1 U1.4 R3.1", LED_A="SW1.2 R1.1", LED_B="R1.2 U1.1",
        GND="U1.2 J1.2 R2.2 Q1.3", GATE="U1.3 R2.1 Q1.1", LOAD="R3.2 Q1.2",
    )
    simulation = run(doc, 0.1)
    assert volts(simulation, "LOAD") == pytest.approx(5.0, abs=0.01)
    simulation.set_control("SW1", 1)
    simulation.advance(0.2)
    assert volts(simulation, "LOAD") == pytest.approx(0.0, abs=0.05)
    assert volts(simulation, "GATE") > 4.0


# -- logic -----------------------------------------------------------------


def _spare(chip: str) -> list[str]:
    """The inputs of the gates under test nobody uses, tied down as a builder ties them."""
    return [n for n, name in BY_ID[chip].pin_names if name[0] in "234" and name[1:] in ("A", "B")]


TRUTH = {
    "74hc00": lambda a, b: not (a and b), "74hc08": lambda a, b: a and b,
    "74hc32": lambda a, b: a or b, "74hc86": lambda a, b: a != b,
    "cd4011": lambda a, b: not (a and b), "cd4093": lambda a, b: not (a and b),
}


@pytest.mark.parametrize("chip", sorted(TRUTH))
def test_a_gate_keeps_its_truth_table(chip: str) -> None:
    parts = [stock("J1", "power-header-2", "5V"), stock("U1", chip), part("J2", "IN", "hdr-1x2"),
             part("R1", "100k", R)]
    spare = " ".join(f"U1.{pin}" for pin in _spare(chip))
    doc = circuit(parts, P5V="J1.1 U1.14", GND=f"J1.2 U1.7 R1.2 {spare}", A="J2.1 U1.1",
                  B="J2.2 U1.2", Y="U1.3 R1.1")
    simulation = Simulation(doc, LOOKUP, window=0.1)
    for a in (False, True):
        for b in (False, True):
            for pin, on in (("J2.1", a), ("J2.2", b)):
                simulation.set_drive(pin, Drive("high" if on else "low", 5.0))
            simulation.advance(simulation.time + 0.01)
            assert (volts(simulation, "Y") > 2.5) == TRUTH[chip](a, b), (a, b)


def test_a_4017_walks_its_outputs_and_starts_again() -> None:
    known = {name: number for number, name in BY_ID["cd4017"].pin_names}
    outputs = {f"N{k}": f"U1.{known[f'Q{k}']} R{k}.1" for k in range(10)}
    grounds = " ".join(f"R{k}.2" for k in range(10))
    doc = circuit(
        [stock("J1", "power-header-2", "9V"), stock("U1", "cd4017"), part("J2", "CLK", "hdr-1x2"),
         *(part(f"R{k}", "10k", R) for k in range(10))],
        P9V=f"J1.1 U1.{known['VDD']}",
        GND=f"J1.2 U1.{known['VSS']} U1.{known['INH']} U1.{known['RESET']} {grounds}",
        CLK=f"J2.1 U1.{known['CLK']}", **outputs,
    )
    simulation = Simulation(doc, LOOKUP, window=1.0)
    simulation.set_drive("J2.1", Drive("low", 9.0))
    seen = []
    for _ in range(12):
        simulation.advance(simulation.time + 0.01)
        seen.append([k for k in range(10) if volts(simulation, f"N{k}") > 4])
        for kind in ("high", "low"):
            simulation.set_drive("J2.1", Drive(kind, 9.0))  # type: ignore[arg-type]
            simulation.advance(simulation.time + 0.01)
    assert seen == [[k % 10] for k in range(12)]


def test_a_595_shifts_in_and_shows_only_when_latched() -> None:
    known = {name: number for number, name in BY_ID["74hc595"].pin_names}
    doc = circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", "74hc595"), part("J2", "IN", "hdr-1x3"),
         part("R1", "10k", R), part("R2", "10k", R)],
        P5V=f"J1.1 U1.{known['VCC']} U1.{known['SRCLR']}",
        GND=f"J1.2 U1.{known['GND']} U1.{known['OE']} R1.2 R2.2",
        SER=f"J2.1 U1.{known['SER']}", CLK=f"J2.2 U1.{known['SRCLK']}",
        LATCH=f"J2.3 U1.{known['RCLK']}", A=f"U1.{known['QA']} R1.1", B=f"U1.{known['QB']} R2.1",
    )
    simulation = Simulation(doc, LOOKUP, window=1.0)

    def put(pin: str, high: bool) -> None:
        simulation.set_drive(pin, Drive("high" if high else "low"))
        simulation.advance(simulation.time + 0.005)

    for pin in ("J2.1", "J2.2", "J2.3"):
        put(pin, False)
    for bit in (True, False):
        put("J2.1", bit)
        put("J2.2", True)
        put("J2.2", False)
    assert volts(simulation, "B") < 0.5
    put("J2.3", True)
    assert volts(simulation, "A") < 0.5
    assert volts(simulation, "B") > 4.5


def test_a_schmitt_inverter_with_a_resistor_and_a_capacitor_oscillates() -> None:
    known = {name: number for number, name in BY_ID["74hc14"].pin_names}
    spare = " ".join(f"U1.{known[f'{k}A']}" for k in range(2, 7))
    doc = circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", "74hc14"), part("R1", "100k", R),
         part("C1", "1uF", DISC)],
        P5V="J1.1 U1.14", GND=f"J1.2 U1.7 C1.2 {spare}", IN="U1.1 R1.1 C1.1", OUT="U1.2 R1.2",
    )
    simulation = run(doc, 1.0)
    low, high = 0.36, 0.58
    period = 0.1 * math.log((1 - low) / (1 - high) * high / low)
    edges = rises(simulation, "OUT", 2.5)[1:]
    assert len(edges) > 5
    assert (edges[-1] - edges[0]) / (len(edges) - 1) == pytest.approx(period, rel=0.03)


def test_an_input_left_open_is_reported() -> None:
    doc = circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", "74hc14")],
        P5V="J1.1 U1.14", GND="J1.2 U1.7 U1.3 U1.5 U1.9 U1.11 U1.13",
    )
    open_inputs = [f.pin for f in run(doc, 0.01).findings if f.code == "floating-input"]
    assert open_inputs == ["1"]


# -- what is left out, and what comes from outside -------------------------


def test_a_microcontroller_is_left_out_and_its_pin_is_a_persons_to_set() -> None:
    names = {name: number for number, name in BY_ID["arduino-nano"].pin_names}
    doc = circuit(
        [stock("A1", "arduino-nano"), part("R1", "330", R), part("D1", "Red LED", LED),
         part("C1", "100nF", DISC)],
        P5V=f"A1.{names['+5V']} C1.1", D2=f"A1.{names['D2']} R1.1", MID="R1.2 D1.1",
        GND=f"A1.{names['GND']} D1.2 C1.2",
    )
    simulation = run(doc, 0.1)
    assert [(s.ref, s.reason) for s in simulation.skipped] == [("A1", "no-program")]
    uncertain = {node.name for node in simulation.nodes if node.uncertain}
    assert uncertain == {"D2"}
    # Its 5 V pin is an output: the module's own regulator, fed from its USB socket.
    assert [(s.label, s.volts, s.assumed) for s in simulation.supplies] == [("+5V", 5.0, False)]
    lit = lambda: simulation.reading("D1").state == "lit"  # type: ignore[union-attr]  # noqa: E731
    assert not lit()
    pin = next(p for p in simulation.drive_pins if p.name == "D2")
    simulation.set_drive(pin.id, Drive("high", pin.volts))
    simulation.advance(0.2)
    assert lit()
    simulation.set_drive(pin.id, Drive("square", pin.volts, hz=20.0))
    simulation.advance(1.2)
    edges = rises(simulation, "D2", 2.0)
    assert (edges[-1] - edges[0]) / (len(edges) - 1) == pytest.approx(0.05, rel=1e-3)


def test_a_part_whose_value_nobody_can_read_is_named_and_left_open() -> None:
    doc = circuit(
        [stock("J1", "power-header-2", "5V"), part("R1", "", R), part("R2", "1k", R)],
        P5V="J1.1 R1.1", MID="R1.2 R2.1", GND="R2.2 J1.2",
    )
    simulation = run(doc)
    assert [(s.ref, s.reason) for s in simulation.skipped] == [("R1", "no-value")]
    assert volts(simulation, "MID") == pytest.approx(0.0, abs=1e-3)
    assert next(n for n in simulation.nodes if n.name == "MID").uncertain


def test_a_circuit_with_nothing_to_power_it_says_so() -> None:
    doc = circuit([part("R1", "1k", R), part("R2", "1k", R)], A="R1.1 R2.1", B="R1.2 R2.2")
    assert codes(run(doc, 0.1)) == {"no-supply"}


def test_a_voltage_nobody_stated_is_marked_as_assumed() -> None:
    doc = circuit(
        [stock("J1", "power-header-2"), part("R1", "1k", R)], VIN="J1.1 R1.1", GND="J1.2 R1.2"
    )
    simulation = run(doc, 0.1)
    assert simulation.supplies[0].assumed
    simulation.set_supply("J1", 7.0)
    simulation.advance(0.2)
    assert not simulation.supplies[0].assumed
    assert volts(simulation, "VIN") == pytest.approx(7.0, rel=0.01)


def test_a_battery_and_a_switch_off_the_board() -> None:
    doc = circuit(
        [stock("BT1", "battery-9v-clip"), stock("SW1", "ss-12d00"), part("R1", "1k", R)],
        BAT="BT1.1 SW1.2", VCC="SW1.1 R1.1", GND="BT1.2 R1.2",
    )
    simulation = run(doc, 0.1)
    assert volts(simulation, "VCC") == pytest.approx(9.0, rel=0.01)
    simulation.set_control("SW1", 1)
    simulation.advance(0.2)
    assert volts(simulation, "VCC") == pytest.approx(0.0, abs=0.01)


def test_what_was_set_by_hand_survives_a_rebuild_and_a_held_button_does_not() -> None:
    doc = relay_circuit(flyback=True)
    simulation = run(doc, 0.01)
    simulation.set_supply("J1", 6.0)
    simulation.set_control("SW1", 1)
    again = Simulation(doc, LOOKUP)
    again.restore(simulation.settings())
    assert again.supplies[0].volts == 6.0
    assert next(c for c in again.controls if c.ref == "SW1").value == 0


# -- the board as it is wired ----------------------------------------------


def example(name: str) -> PerfDocument:
    return parse_document_or_throw((EXAMPLES / name).read_text(encoding="utf-8"))


def test_a_finished_board_runs_as_its_circuit_does() -> None:
    doc = example("led-heart-555.perf")
    results = []
    for wiring in ("circuit", "board"):
        simulation = Simulation(doc, LOOKUP, wiring=wiring)  # type: ignore[arg-type]
        simulation.advance(4.0)
        results.append({node.name: round(simulation.volts[node.index], 3)
                        for node in simulation.nodes})
        assert not simulation.findings
        assert not simulation.skipped
    assert results[0] == results[1]


def test_a_board_with_no_copper_is_dead_and_its_circuit_is_not() -> None:
    from dataclasses import replace

    doc = replace(example("ne555-astable.perf"), conductors=())
    assert volts(run(doc, 1.0), "VCC") == pytest.approx(5.0, abs=0.01)
    board = Simulation(doc, LOOKUP, wiring="board")
    board.advance(1.0)
    reading = board.reading("U1")
    assert reading is not None and reading.state == "unpowered"
    # The one net in pieces is told apart by the pin each piece starts at.
    pieces = [node.name for node in board.nodes if node.name.startswith("VCC")]
    assert len(pieces) == len(set(pieces)) > 1


def test_a_bridge_on_the_board_is_one_node_with_both_names() -> None:
    from dataclasses import replace

    from perfboard_studio.geometry import pin_hole
    from perfboard_studio.model import WireConductor

    doc = example("ne555-astable.perf")
    chip = next(c for c in doc.components if c.ref == "U1")
    footprint = LOOKUP(chip.footprint_id)
    assert footprint is not None
    ends = tuple(pin_hole(chip, footprint, pin) for pin in ("8", "1"))
    assert None not in ends
    short = WireConductor(id="w-short", kind="insulated-wire", side="bottom", path=ends)  # type: ignore[arg-type]
    board = Simulation(replace(doc, conductors=(*doc.conductors, short)), LOOKUP, wiring="board")
    board.advance(1.0)
    assert any(node.name == "GND + VCC" for node in board.nodes)
    assert not board.supplies or "supply-overload" in codes(board)
    assert [f.pin for f in board.findings if f.code == "nets-joined"] == ["GND + VCC"]


def test_a_part_still_in_the_design_is_not_on_the_board() -> None:
    board = Simulation(led_circuit("330"), LOOKUP, wiring="board")
    assert {(s.ref, s.reason) for s in board.skipped} == {
        ("J1", "not-on-board"), ("R1", "not-on-board"), ("D1", "not-on-board")
    }


# -- the whole of what there is --------------------------------------------


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.perf")), ids=lambda p: p.stem)
@pytest.mark.parametrize("wiring", ["circuit", "board"])
def test_every_shipped_board_runs(path: pathlib.Path, wiring: str) -> None:
    simulation = Simulation(example(path.name), LOOKUP, wiring=wiring)  # type: ignore[arg-type]
    assert simulation.advance(2.0)
    assert not simulation.lost
    assert simulation.supplies
    assert all(abs(v) < 60 for v in simulation.volts)


def test_the_same_run_twice_is_the_same_run() -> None:
    doc = example("led-heart-555.perf")
    first, second = (Simulation(doc, LOOKUP) for _ in range(2))
    first.advance(2.0)
    # Stopping to answer the window does not change where the steps fall.
    while not second.advance(2.0, lambda: False):
        pass
    assert first.time == second.time
    assert list(first.volts) == list(second.volts)


def test_every_part_the_library_sells_is_run_or_left_out_with_a_reason() -> None:
    """Each alone, with nothing wired: a model that raises on a part would take the window's
    whole panel with it, and a part that is neither run nor listed would be a silent hole."""
    kinds = set()
    for known in CATALOG:
        doc = circuit([stock("X1", known.id)], GND="X1.1 X1.2")
        simulation = Simulation(doc, LOOKUP)
        simulation.advance(0.01)
        modelled = "X1" in simulation.models
        skipped = [entry.reason for entry in simulation.skipped]
        footprint = LOOKUP(known.footprint_id)
        assert footprint is not None
        passes_through = not modelled and not skipped
        if passes_through:
            assert known.category in ("connector", "power"), known.id
        assert all(reason in MESSAGES for reason in skipped)
        assert all(code in MESSAGES for _, code in simulation.notes)
        if modelled:
            kinds.add(simulation.models["X1"].kind)
            reading = simulation.reading("X1")
            assert reading is not None
            assert reading.state in ("", *STATES), (known.id, reading.state)
    assert kinds <= set(KINDS)


def test_an_adjustable_regulator_set_too_high_is_told_so_until_it_is_turned_down() -> None:
    """The example's trimmer stands in the middle, which asks for 14.4 V out of 12."""
    simulation = run(example("lm317-supply.perf"))
    [found] = simulation.findings
    assert found.code == "regulator-set-high" and found.numbers["output"] == pytest.approx(14.4, abs=0.2)
    assert "set it lower" in found.message
    simulation.set_control("RV1", 0.1)
    simulation.advance(simulation.time + 0.5)
    assert not simulation.findings
    simulation.set_control("RV1", 0.5)
    simulation.advance(simulation.time + 0.5)
    assert codes(simulation) == {"regulator-set-high"}
    simulation.set_supply("J1", 24.0)
    simulation.advance(simulation.time + 0.5)
    assert not simulation.findings


def test_every_message_takes_the_numbers_its_finding_carries() -> None:
    for code, template in MESSAGES.items():
        fields = {name for _, name, _, _ in string.Formatter().parse(template) if name}
        assert fields <= {"ref", "pin", "volts", "amps", "watts", "limit", "output", "address"}, code
        numbers = dict.fromkeys(fields - {"ref", "pin"}, 1.0)
        finding = SimFinding(code, "R1", "3", numbers)
        assert "{" not in finding.message
        assert set(message_fields(finding)) >= fields


@pytest.mark.parametrize(
    ("value", "volts"),
    [("TIP120", 60), ("TIP122", 100), ("TIP127", 100), ("TIP31C", 100), ("TIP31", 40),
     ("BC546B", 65), ("BC547B", 45), ("BC548C", 30), ("BC557", 45), ("PN2222A", 40),
     ("2N3904", 40), ("BC337-40", 45), ("BC550C", 45)],
)
def test_a_transistor_is_held_to_its_own_types_voltage(value: str, volts: float) -> None:
    """The family's figure was used for every member, so a TIP122 was called a 60 V part."""
    from perfboard_studio.simparts import _BJTS, _row

    row = _row(_BJTS, value.replace("-", ""))
    assert row is not None and row[4] == volts


@pytest.mark.parametrize(
    ("value", "watts"),
    [("4.7k 1/4W", 0.25), ("100 1/2W", 0.5), ("1k 1/8 W", 0.125), ("10k 2W", 2.0),
     ("10k 0,5W", 0.5), ("10k", 0.25)],
)
def test_a_resistor_is_held_to_the_power_written_on_it(value: str, watts: float) -> None:
    """A quarter of a watt was read as the 4 W its last figure says, and never warned."""
    doc = circuit([stock("J1", "power-header-2", "5V"), part("R1", value, R)],
                  P5V="J1.1 R1.1", GND="R1.2 J1.2")
    assert Simulation(doc, LOOKUP).models["R1"].max_watts == pytest.approx(watts)


def test_a_small_m_on_a_resistor_is_the_mega_its_bands_say() -> None:
    from perfboard_studio.resistorcode import parse_resistance

    for text in ("4m7", "1m", "4M7", "1M", "10k", "4k7", "330R", "4R7", "220", "10,000", "10.000", "10k 1%",
                 "4.700k"):
        assert quantity(text, "ohms") == pytest.approx(parse_resistance(text)), text
    assert quantity("10mΩ", "ohms") == pytest.approx(0.01)


def test_asking_an_oscillator_to_settle_leaves_it_where_it_was() -> None:
    """Only the voltages were put back: the capacitor lost its charge and the chip its state."""
    asked, left = (run(astable("10k", "100k", "1uF"), 0.5) for _ in range(2))
    assert not asked.settle()
    assert list(asked.volts) == list(left.volts)
    for simulation in (asked, left):
        simulation.advance(1.0)
    assert asked.time == left.time
    assert list(asked.volts) == list(left.volts)


def sine_circuit() -> Simulation:
    doc = circuit([stock("J1", "power-header-2", "5V"), part("J2", "IN", "hdr-1x2"),
                   part("R1", "10k", R), part("R2", "10k", R)],
                  P5V="J1.1", GND="J1.2 R2.2", IN="J2.1 R1.1", OUT="R1.2 R2.1")
    return Simulation(doc, LOOKUP, window=1.0)


def test_a_sine_is_never_shown_as_a_slower_one() -> None:
    """Nothing but a sine's own pace stops a step jumping over whole cycles of it: 997 Hz over
    ten seconds read as 2.94 Hz."""
    simulation = sine_circuit()
    out = simulation.node_named("OUT")
    assert out is not None
    simulation.set_drive("J2.1", Drive("sine", 2.0, hz=50.0))
    simulation.advance(1.0)
    assert simulation.frequency(out.index) == pytest.approx(50.0, rel=0.01)
    assert max(v[out.index] for _, v in simulation.trace) == pytest.approx(1.0, rel=0.03)
    # Past what a second's worth of trace can hold, it says nothing rather than a wrong thing.
    simulation.set_drive("J2.1", Drive("sine", 2.0, hz=4997.0))
    simulation.advance(1.4)
    assert simulation.frequency(out.index) is None
    reach = max(high[out.index] for t, _, high in simulation.folds if t > 1.1)
    assert reach == pytest.approx(1.0, rel=0.03)
    simulation.set_window(0.01)
    simulation.advance(1.42)
    assert simulation.frequency(out.index) == pytest.approx(4997.0, rel=0.01)


def test_a_square_wave_too_fast_for_the_trace_has_no_frequency() -> None:
    simulation = sine_circuit()
    out = simulation.node_named("OUT")
    assert out is not None
    simulation.set_drive("J2.1", Drive("square", 2.0, hz=5003.0))
    simulation.advance(0.3)
    assert simulation.frequency(out.index) is None


def test_a_mosfets_gate_and_legs_are_its_own() -> None:
    from perfboard_studio.simparts import _MOSFETS, _gate_limit, _row

    assert [_gate_limit(t) for t in ("IRLZ44N", "IRL540N", "IRL540", "IRFZ44N", "2N7000")] == [
        16.0, 16.0, 10.0, 20.0, 20.0]
    assert [_gate_limit(t) for t in ("IRL2505", "IRL3803", "IRLML2502", "IRLZ44")] == [
        16.0, 16.0, 12.0, 10.0]
    # Vishay's IRFZ44 is not Infineon's IRFZ44N.
    pairs = {t: row[2:6] for t in ("IRFZ44", "IRFZ44N", "IRF9540", "IRF9540N")
             if (row := _row(_MOSFETS, t))}
    assert pairs == {"IRFZ44": (0.028, 10, 50, 60), "IRFZ44N": (0.0175, 10, 49, 55),
                     "IRF9540": (0.2, 10, 19, 100), "IRF9540N": (0.117, 10, 23, 100)}
    legs = [row[-1] for t in ("2N7000", "2N7002") if (row := _row(_MOSFETS, t))]
    assert legs == ["SGD", "GSD"]


@pytest.mark.parametrize(
    ("value", "package", "amps", "most", "legs"),
    [("7805", "to220", 1.5, 35, "ICO"), ("78M05", "to220", 0.5, 35, "ICO"),
     ("7824", "to220", 1.5, 40, "ICO"), ("78L05", "to92", 0.1, 30, "OCI"),
     ("78L12", "to92", 0.1, 35, "OCI"), ("7905", "to220", 1.5, 25, "CIO"),
     ("L7905CV", "to220", 1.5, 35, "CIO"), ("MC7905", "to220", 1.5, 35, "CIO"),
     ("7912", "to220", 1.5, 35, "CIO"), ("79M05", "to220", 0.5, 35, "CIO"),
     ("79L05", "to92", 0.1, 30, "CIO"), ("LM317T", "to220", 1.5, 40, "COI"),
     ("LM317M", "to220", 0.5, 40, "COI"), ("LM337T", "to220", 1.5, 40, "CIO"),
     ("LM337LZ", "to92", 0.1, 40, "COI"), ("MCP170250", "to92", 0.25, 13.2, "CIO")],
)
def test_a_regulator_is_held_to_its_datasheet(
    value: str, package: str, amps: float, most: float, legs: str
) -> None:
    """Read off the makers' sheets, 2026-12-24. The small and the middle types had the big
    one's current, and the 5 V ones the 12 V ones' input."""
    from perfboard_studio.simparts import _regulator_type

    kind = _regulator_type(value, package)
    assert kind is not None and (kind.limit, kind.max_in, kind.legs) == (amps, most, legs)


@pytest.mark.parametrize(
    ("value", "most"),
    [("LM358N", 32), ("LM2904N", 26), ("LM2904VQ", 32), ("LM2904B", 40), ("NE5532P", 36),
     ("TL062", 36), ("RC4558P", 36), ("MCP6002", 6)],
)
def test_an_op_amp_is_held_to_its_datasheets_supply(value: str, most: float) -> None:
    from perfboard_studio.simparts import _OPAMPS, _row

    row = _row(_OPAMPS, value)
    assert row is not None and row[5] == most


def test_no_archetype_is_forgotten() -> None:
    """Every kind of body the registry can make is either run, passed through or refused."""
    from typing import get_args

    seen = {LOOKUP(p.footprint_id).body.archetype for p in CATALOG if LOOKUP(p.footprint_id)}  # type: ignore[union-attr]
    assert seen <= set(get_args(BodyArchetype))


# -- motors, drivers, an amplifier, signal switches ------------------------


def amps_of(simulation: Simulation, ref: str) -> float:
    reading = simulation.reading(ref)
    assert reading is not None and reading.amps is not None
    return reading.amps


def state_of(simulation: Simulation, ref: str) -> str:
    reading = simulation.reading(ref)
    assert reading is not None
    return reading.state


def test_a_motor_draws_its_stall_current_first_and_its_free_current_later() -> None:
    doc = circuit([stock("J1", "power-header-2", "3V"), stock("M1", "dc-motor-130")],
                  P3V="J1.1 M1.1", GND="J1.2 M1.2")
    simulation = Simulation(doc, LOOKUP, window=1.0)
    assert simulation.advance(0.004)
    # The data it is made from: 2.1 A stalled and 150 mA free, at 3 V.
    assert amps_of(simulation, "M1") == pytest.approx(2.0, abs=0.15)
    assert simulation.advance(1.0)
    assert amps_of(simulation, "M1") == pytest.approx(0.15, abs=0.01)
    assert state_of(simulation, "M1") == "turning"
    fast = simulation.reading("M1")
    assert fast is not None and fast.rpm == pytest.approx(12300, rel=0.01)
    simulation.set_control("M1", 1.0)
    assert simulation.advance(2.0)
    assert amps_of(simulation, "M1") == pytest.approx(2.0, abs=0.15)
    assert state_of(simulation, "M1") == "still"


@pytest.mark.parametrize("hz", [490.0, 980.0])
@pytest.mark.parametrize("diode", [False, True])
@pytest.mark.parametrize("switch", ["2n2222a", "tip120", "irlz44n"])
def test_a_motor_can_be_driven_with_pwm(switch: str, diode: bool, hz: float) -> None:
    """At what analogWrite sends. The rotor's capacitor hung on the transistor's own node and
    the matrix lost that node to rounding, so the run stopped at the first edge or soon after."""
    legs = {name: number for number, name in BY_ID[switch].pin_names}
    c, b, e = (f"Q1.{legs[name]}" for name in ("DGS" if "G" in legs else "CBE"))
    parts = [stock("J1", "power-header-2", "5V"), part("J2", "SIG", "hdr-1x2"),
             stock("M1", "dc-motor-130"), stock("Q1", switch), part("R1", "1k", R)]
    nets = {"P5V": "J1.1 M1.1", "LOW": f"M1.2 {c}", "SIG": "J2.1 R1.1", "IN": f"R1.2 {b}",
            "GND": f"J1.2 J2.2 {e}"}
    if diode:
        ends = {name: number for number, name in BY_ID["1n4007"].pin_names}
        parts.append(stock("D1", "1n4007"))
        nets["LOW"] += f" D1.{ends['A']}"
        nets["P5V"] += f" D1.{ends['K']}"
    simulation = Simulation(circuit(parts, **nets), LOOKUP, window=1.0)
    simulation.set_drive("J2.1", Drive("square", 5.0, hz))
    assert simulation.advance(0.1), simulation.lost
    assert not simulation.lost
    assert state_of(simulation, "M1") == "turning"
    low = simulation.node_named("LOW")
    assert low is not None
    highest = max([v[low.index] for _, v in simulation.trace]
                  + [high[low.index] for _, _, high in simulation.folds])
    # The diode is what holds the winding's kick down.
    assert highest < 7.0 if diode else highest > 40.0


@pytest.mark.parametrize(
    ("value", "package", "kind"),
    [("DC motor", "wire-2", "motor"), ("MOTOR", "hdr-1x2", "motor"),
     ("FA-130RA", "wire-2", "motor"), ("MOTOR 12V", "hdr-1x2", "left out"),
     ("MOTOR PWR", "wire-2", "left out"), ("SERVO", "hdr-1x3", "servo"),
     ("SG90", "hdr-1x3", "servo"), ("SERVO SUPPLY", "hdr-1x3", "left out"),
     ("DC motor 6V", "wire-2", "motor"), ("TT motor", "wire-2", "motor"),
     ("N20 motor", "wire-2", "motor"), ("MG996R", "hdr-1x3", "servo"),
     ("SG90 servo", "hdr-1x3", "servo"), ("Tower Pro SG90", "hdr-1x3", "servo"),
     ("Pump", "wire-2", "left out"), ("Pump 6V", "wire-2", "left out"), ("Motor of the lid", "wire-2", "left out"),
     ("Motor driver", "hdr-1x4", "left out"),
     ("MOTOR R", R, "resistor"), ("100uF MOTOR", CAN, "capacitor")],
)
def test_only_a_plug_that_is_named_a_motor_is_one(
    value: str, package: str, kind: str | None
) -> None:
    """What only mentions one, and does not feed the board either, is said to be left out."""
    pins = {pin.number: "" for pin in LOOKUP(package).pins}  # type: ignore[union-attr]
    named = dict(zip(pins, ("PWM", "+", "-"), strict=True)) if len(pins) == 3 else {}
    plug = replace(part("X1", value, package), pin_names=tuple(named.items()))
    doc = circuit([stock("J1", "power-header-2", "5V"), plug], P5V="J1.1 X1.2", GND="J1.2 X1.1")
    simulation = Simulation(doc, LOOKUP)
    model = simulation.models.get("X1")
    if kind == "left out":
        assert model is None and [s.ref for s in simulation.skipped] == ["X1"]
        return
    # A resistor of "MOTOR R" ohms has no model at all.
    assert (model.kind if model else None) == (None if kind == "resistor" else kind)


@pytest.mark.parametrize(
    "value", ["MOTOR 12V", "MOTOR PWR", "MOTOR IN", "MOTOR VCC", "MOTOR +", "Motor board"])
def test_a_terminal_that_feeds_motors_is_a_supply(value: str) -> None:
    """A supply terminal called "MOTOR 12V" was a motor across its own supply."""
    doc = circuit([part("J1", value, "screw-terminal-2"), part("R1", "1k", R)],
                  VM="J1.1 R1.1", GND="J1.2 R1.2")
    simulation = Simulation(doc, LOOKUP)
    assert [s.label for s in simulation.supplies] == ["J1"]
    assert not simulation.models.keys() - {"R1"} and not simulation.skipped


@pytest.mark.parametrize(("value", "limit"), [("L293D", 0.6), ("L293", 1.0), ("SN754410", 1.0)])
def test_each_half_bridge_is_held_to_its_own_current(value: str, limit: float) -> None:
    doc = bridge("high", "low")
    values = {"U1": value, "R1": "12"}
    simulation = run(replace(
        doc, parts=tuple(replace(p, value=values.get(p.ref, p.value)) for p in doc.parts)))
    over = [f.numbers["limit"] for f in simulation.findings if f.code == "over-current"]
    assert over == ([limit] if limit < 0.7 else [])
    # TI gives 2.6 V left in the chip at each one's own limit; this is somewhat past the first.
    assert 2.0 < 12 - (volts(simulation, "A") - volts(simulation, "B")) < 3.3


def bridge(one: str, two: str, enable: str = "J1.1") -> PerfDocument:
    """A motor between two outputs of an L293D, whose inputs go to 5 V or to ground."""
    ties = {"high": "", "low": ""}
    ties[one] += " U1.2"
    ties[two] += " U1.7"
    return circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", "l293d"), part("R1", "20", R),
         stock("J2", "power-header-2", "12V")],
        P5V=f"J1.1 U1.16 {'U1.1' if enable == 'J1.1' else ''}{ties['high']}",
        P12V="J2.1 U1.8", A="U1.3 R1.1", B="U1.6 R1.2",
        GND=f"J1.2 J2.2 U1.4 U1.5 U1.12 U1.13{ties['low']} {'' if enable == 'J1.1' else 'U1.1'}",
    )


def test_a_half_bridge_turns_the_current_round_and_keeps_its_volts() -> None:
    forward, back = run(bridge("high", "low")), run(bridge("low", "high"))
    one = volts(forward, "A") - volts(forward, "B")
    # About 2.6 V of the 12 stay in the chip at 0.6 A by its datasheet, somewhat less at 0.47.
    assert one == pytest.approx(9.5, abs=0.3)
    assert volts(back, "A") - volts(back, "B") == pytest.approx(-one, abs=1e-6)
    off = run(bridge("high", "low", enable="GND"))
    assert abs(volts(off, "A") - volts(off, "B")) < 0.01
    assert state_of(off, "U1") == "off"


@pytest.mark.parametrize(("pulse_ms", "degrees"), [(0.544, 0), (1.472, 90), (2.4, 180)])
def test_a_servo_stands_where_its_pulse_says(pulse_ms: float, degrees: float) -> None:
    doc = circuit([stock("J1", "power-header-2", "5V"), stock("M1", "servo-header"),
                   part("J2", "SIG", "hdr-1x2")],
                  P5V="J1.1 M1.2", S="J2.1 M1.1", GND="J1.2 J2.2 M1.3")
    simulation = Simulation(doc, LOOKUP, window=1.0)
    source = simulation._drive_sources["J2.1"]
    simulation.set_drive("J2.1", Drive("high", 5.0))
    source.set_wave(lambda t: 5.0 if t % 0.02 < pulse_ms / 1000 else 0.0)
    simulation._solver.breaks.append(
        lambda t: min(x for k in (0, 1) for x in (
            (t // 0.02 + k) * 0.02, (t // 0.02 + k) * 0.02 + pulse_ms / 1000) if x > t + 1e-9))
    assert simulation.advance(0.8)
    reading = simulation.reading("M1")
    assert reading.turned == pytest.approx(degrees, abs=2.0)
    assert reading.state == "still"
    assert reading.amps == pytest.approx(0.01, abs=0.005)


@pytest.mark.parametrize(("joined", "gain"), [(False, 20.0), (True, 200.0)])
def test_an_audio_amplifier_has_its_datasheets_two_gains(joined: bool, gain: float) -> None:
    parts = [stock("J1", "power-header-2", "9V"), stock("U1", "lm386"),
             part("J2", "SIG", "hdr-1x2"), part("R1", "1k", R), part("R2", "1", R)]
    nets = {"P9V": "J1.1 U1.6", "GND": "J1.2 J2.2 U1.2 U1.4 R2.2", "IN": "J2.1 R1.1",
            "DIV": "R1.2 R2.1 U1.3", "OUT": "U1.5"}
    if joined:
        parts.append(part("C1", "100uF", CAN))
        nets |= {"G1": "U1.1 C1.1", "G8": "U1.8 C1.2"}
    simulation = Simulation(circuit(parts, **nets), LOOKUP, window=0.05)
    # 5 V through 1000:1 is 5 mV at the input.
    simulation.set_drive("J2.1", Drive("sine", 5.0, 1000.0))
    assert simulation.advance(0.3 if joined else 0.05)
    out = simulation.node_named("OUT").index
    seen = [v[out] for _, v in simulation.trace]
    assert sum(seen) / len(seen) == pytest.approx(4.5, abs=0.1)
    assert (max(seen) - min(seen)) / 2 == pytest.approx(0.005 * gain, rel=0.06)


def test_a_4066_joins_what_its_control_says() -> None:
    for tied, expected in (("P5V", 5 * 1000 / 1470), ("GND", 0.0)):
        nets = {"P5V": "J1.1 U1.14 U1.1", "GND": "J1.2 U1.7 U1.5 U1.6 U1.12 R1.2",
                "OUT": "U1.2 R1.1"}
        nets[tied] += " U1.13"
        simulation = run(circuit(
            [stock("J1", "power-header-2", "5V"), stock("U1", "cd4066"), part("R1", "1k", R)],
            **nets))
        assert volts(simulation, "OUT") == pytest.approx(expected, abs=0.05)
        assert state_of(simulation, "U1") == ("closed" if tied == "P5V" else "open")


@pytest.mark.parametrize(("id_", "address"), [("74hc4051", 0), ("74hc4051", 3), ("cd4051", 6), ("cd4051", 1)])
def test_a_4051_picks_the_one_its_address_names(id_: str, address: int) -> None:
    pins = {name: n for n, name in BY_ID[id_].pin_names}
    # The older one calls them A, B, C and INH.
    if id_ == "cd4051":
        pins |= {"S0": pins["A"], "S1": pins["B"], "S2": pins["C"], "~E": pins["INH"],
                 "VCC": pins["VDD"], "GND": pins["VSS"]}
    high, low = [f"U1.{pins['VCC']}"], [f"U1.{pins[n]}" for n in ("GND", "VEE", "~E")]
    for k in range(3):
        (high if address >> k & 1 else low).append(f"U1.{pins[f'S{k}']}")
    high.append(f"U1.{pins[f'A{address}']}")
    low.append(f"U1.{pins[f'A{(address + 1) % 8}']}")
    simulation = run(circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", id_), part("R1", "10k", R)],
        P5V=" ".join(["J1.1", *high]), GND=" ".join(["J1.2", "R1.2", *low]),
        OUT=f"U1.{pins['COM']} R1.1"))
    assert volts(simulation, "OUT") == pytest.approx(5.0, abs=0.3 if id_ == "cd4051" else 0.06)


def pins_of(catalog_id: str) -> dict[str, str]:
    """A catalog part's pin numbers by their names."""
    return {name: number for number, name in BY_ID[catalog_id].pin_names}


@pytest.mark.parametrize(("sensor", "supply", "at_25", "each"), [
    ("lm35", "P5V", 0.25, 0.01), ("tmp36", "P5V", 0.75, 0.01), ("tmp36", "P3V3", 0.75, 0.01),
])
def test_a_temperature_sensor_gives_the_voltage_of_what_it_is_set_to(
    sensor: str, supply: str, at_25: float, each: float
) -> None:
    pins = pins_of(sensor)
    doc = circuit([stock("U1", sensor), part("R1", "100k", R)], **{supply: f"U1.{pins['+VS']}"},
                  OUT=f"U1.{pins['VOUT']} R1.1", GND=f"U1.{pins['GND']} R1.2")
    simulation = run(doc)
    assert not simulation.findings
    assert volts(simulation, "OUT") == pytest.approx(at_25, abs=0.005)
    simulation.set_control("U1", 1.0)
    assert simulation.advance(1.1)
    assert volts(simulation, "OUT") == pytest.approx(at_25 + 75 * each, abs=0.005)


@pytest.mark.parametrize(("lit", "said"), [
    ("bc", "1"), ("abged", "2"), ("abcdefg", "8"), ("ag", "?"), ("", ""), (("b", "c", "DP"), "1."),
])
def test_a_digit_says_what_its_segments_spell(lit: Sequence[str], said: str) -> None:
    pins = pins_of("sc56-11")
    parts = [stock("BT1", "battery-9v-clip"), stock("U1", "sc56-11"), stock("U2", "sa56-11")]
    nets = {"V": "BT1.1", "G": f"BT1.2 U1.{pins['CC']}"}
    for k, segment in enumerate(lit):
        parts.append(part(f"R{k + 1}", "1k", R))
        nets["V"] += f" R{k + 1}.1"
        nets[f"S{k}"] = f"R{k + 1}.2 U1.{pins[segment]}"
    simulation = run(circuit(parts, **nets))
    levels = {lamp.which: lamp.level for lamp in simulation.lamps() if lamp.ref == "U1"}
    assert digits_shown(levels, 1) == said


@pytest.mark.parametrize(("display", "value", "said"), [
    ("cc56-12", "", "1111"), ("ca56-12", "", "1111"), ("cc56-12", "3461AS", "1111"),
    ("ca56-12", "3461BS", "1111"), ("cc56-12", "3461BS", ""),
])
def test_four_digits_know_from_their_number_which_way_round_they_are(
    display: str, value: str, said: str
) -> None:
    pins = pins_of(display)
    segments = f"U1.{pins['b']} U1.{pins['c']}"
    digits = " ".join(f"U1.{pins[f'DIG{k}']}" for k in range(1, 5))
    made = stock("U1", display)
    parts = [stock("BT1", "battery-9v-clip"), replace(made, value=value or made.value),
             part("R1", "1k", R)]
    a, b = (segments, digits) if display.startswith("cc") else (digits, segments)
    simulation = run(circuit(parts, V="BT1.1 R1.1", A=f"R1.2 {a}", G=f"BT1.2 {b}"))
    assert digits_shown({lamp.which: lamp.level for lamp in simulation.lamps()}, 4) == said


@pytest.mark.parametrize(("lamps", "common", "lit"), [
    ("rgb-led-5mm-cc", "K", "RA"), ("sc56-11", "CC", "a"),
])
def test_one_lamp_of_several_without_a_resistor_is_told(lamps: str, common: str, lit: str) -> None:
    pins = pins_of(lamps)
    parts = [stock("J1", "power-header-2", "5V"), stock("D1", lamps), part("R1", "220", R)]
    bare = run(circuit(parts[:2], V=f"J1.1 D1.{pins[lit]}", GND=f"J1.2 D1.{pins[common]}"))
    assert "led-over-current" in codes(bare)
    behind = run(circuit(parts, V="J1.1 R1.1", A=f"R1.2 D1.{pins[lit]}",
                         GND=f"J1.2 D1.{pins[common]}"))
    assert not behind.findings


def display(contrast: str = "1k", **extra: str) -> PerfDocument:
    """An LCD 1602 off five volts with ``contrast`` between VO and ground, and nothing else."""
    pins = pins_of("lcd-1602")
    parts = [stock("J1", "power-header-2", "5V"), stock("U1", "lcd-1602"),
             part("R1", contrast, R)]
    return circuit(parts, V=f"J1.1 U1.{pins['VDD']} U1.{pins['A']}", VO=f"R1.1 U1.{pins['VO']}",
                   GND=f"J1.2 R1.2 U1.{pins['VSS']} U1.{pins['K']} U1.{pins['RW']}", **extra)


def test_a_character_display_nothing_was_written_to_shows_a_row_of_blocks() -> None:
    screen = run(display()).screen("U1")
    assert screen is not None and screen.blocks and screen.contrast > 0.9
    assert screen.text == ("", "")


def test_only_a_character_display_has_a_screen() -> None:
    simulation = run(display())
    assert simulation.screen("R1") is None and simulation.screen("X9") is None


def test_a_tilt_switch_starts_closed_and_a_reed_open() -> None:
    for switch, level in (("sw-520d", 9.0), ("reed-switch-glass", 0.0)):
        parts = [stock("BT1", "battery-9v-clip"), stock("SW1", switch), part("R1", "1k", R)]
        simulation = run(circuit(parts, V="BT1.1 SW1.1", A="SW1.2 R1.1", G="BT1.2 R1.2"))
        assert volts(simulation, "A") == pytest.approx(level, abs=0.05)
        simulation.set_control("SW1", 0.0 if level else 1.0)
        assert simulation.advance(1.1)
        assert volts(simulation, "A") == pytest.approx(9.0 - level, abs=0.05)


def test_a_regulator_on_three_wires_is_simulated() -> None:
    parts = [stock("BT1", "battery-9v-clip"), stock("U1", "ams1117-33-module"), part("R1", "1k", R)]
    simulation = run(circuit(parts, V="BT1.1 U1.1", G="BT1.2 U1.2 R1.2", O="U1.3 R1.1"))
    assert volts(simulation, "O") == pytest.approx(3.3, abs=0.02)


def test_a_74hc165_takes_eight_inputs_in_and_clocks_them_out_h_first() -> None:
    pins = pins_of("74hc165")
    pattern = {"A": 1, "B": 0, "C": 1, "D": 1, "E": 0, "F": 0, "G": 1, "H": 0}
    high = " ".join(f"U1.{pins[n]}" for n, on in pattern.items() if on)
    low = " ".join(f"U1.{pins[n]}" for n in [k for k, on in pattern.items() if not on]
                   + ["CLKINH", "SER", "GND"])
    simulation = Simulation(circuit(
        [stock("U1", "74hc165"), part("R1", "10k", R), part("R2", "10k", R), part("R3", "10k", R),
         stock("SW1", "tact-6x6"), stock("SW2", "tact-6x6")],
        P5V=f"U1.{pins['VCC']} {high} SW1.1 SW2.1", GND=f"{low} R1.2 R2.2 R3.2",
        LOAD=f"U1.{pins['SH/LD']} SW1.2 R1.1", CLK=f"U1.{pins['CLK']} SW2.2 R2.1",
        Q=f"U1.{pins['QH']} R3.1"), LOOKUP, window=0.1)
    assert simulation.advance(0.01)
    simulation.set_control("SW1", 1.0)
    out = []
    for k in range(9):
        assert simulation.advance(0.02 + k * 0.02)
        out.append(int(volts(simulation, "Q") > 2.5))
        simulation.set_control("SW2", 1.0)
        assert simulation.advance(0.03 + k * 0.02)
        simulation.set_control("SW2", 0.0)
    assert out == [pattern[n] for n in "HGFEDCBA"] + [0]


@pytest.mark.parametrize("to_b", [True, False])
def test_a_74hc245_carries_its_lines_one_way_or_the_other(to_b: bool) -> None:
    pins = pins_of("74hc245")
    here, there = ("A", "B") if to_b else ("B", "A")
    simulation = run(circuit(
        [stock("U1", "74hc245"), part("R1", "10k", R), part("R2", "10k", R)],
        P5V=f"U1.{pins['VCC']} U1.{pins[here + '1']}" + (f" U1.{pins['DIR']}" if to_b else ""),
        GND=f"U1.{pins['GND']} U1.{pins['OE']} U1.{pins[here + '2']} R1.2 R2.2"
            + ("" if to_b else f" U1.{pins['DIR']}"),
        ONE=f"U1.{pins[there + '1']} R1.1", TWO=f"U1.{pins[there + '2']} R2.1"))
    assert volts(simulation, "ONE") > 4.9
    assert volts(simulation, "TWO") < 0.1
    assert not simulation.findings


# -- what a first circuit gets wrong ---------------------------------------


def test_an_led_with_a_leg_in_the_air_says_why_it_is_dark() -> None:
    parts = [stock("BT1", "battery-9v-clip"), part("R1", "470", R), part("D1", "red", LED)]
    half = run(circuit(parts, V="BT1.1 R1.1", M="R1.2 D1.1"))
    assert sorted(said(half)) == [("battery-open", "BT1", "-"), ("led-open", "D1", "2")]
    closed = circuit(parts, V="BT1.1 R1.1", M="R1.2 D1.1", G="BT1.2 D1.2")
    assert "led-open" not in codes(run(closed))
    # Not joined to anything yet: a part still to be drawn in, not a mistake.
    assert "led-open" not in codes(run(circuit(parts, V="BT1.1 R1.1")))


def test_a_555_whose_capacitor_hangs_by_one_leg_says_so() -> None:
    """It ran at megahertz, its LED looked half lit, and nothing said why."""
    doc = parse_document_or_throw((EXAMPLES / "ne555-astable.perf").read_text(encoding="utf-8"))
    loose = replace(doc, nets=tuple(
        replace(net, nodes=tuple(n for n in net.nodes if (n.component_ref, n.pin) != ("C1", "2")))
        for net in doc.nets
    ))
    assert said(Simulation(loose, LOOKUP, wiring="circuit")) == [("leg-open", "C1", "2")]
    assert said(Simulation(doc, LOOKUP, wiring="circuit")) == []


def test_a_resistor_drawn_to_a_rail_or_to_nothing_yet_is_no_loose_leg() -> None:
    parts = [stock("BT1", "battery-9v-clip"), part("R1", "470", R), part("R2", "1k", R)]
    on_a_rail = circuit([stock("J1", "power-header-2", "5V"), *parts[1:]],
                        P5V="J1.1 R1.1", M="R1.2 R2.1", GND="R2.2 J1.2")
    assert "leg-open" not in codes(run(on_a_rail))
    not_yet = circuit(parts, V="BT1.1 R1.1", G="BT1.2 R1.2")
    assert "leg-open" not in codes(run(not_yet))


@pytest.mark.parametrize(("source", "out", "wrong"), [("1", "3", False), ("3", "1", True)])
def test_a_regulator_fed_from_its_output_is_said_to_be_backwards(source, out, wrong) -> None:
    parts = [stock("BT1", "battery-9v-clip"), stock("U1", "7805"), part("R1", "1k", R)]
    doc = circuit(parts, V=f"BT1.1 U1.{source}", G="BT1.2 U1.2 R1.2", O=f"U1.{out} R1.1")
    assert ("regulator-backwards" in codes(run(doc))) is wrong


@pytest.mark.parametrize("between", ["", "diode", "fuse", "resistor", "switch off", "header"])
def test_a_regulator_with_a_spare_battery_on_its_output_is_not_backwards(between) -> None:
    """The battery keeps the rail up while the jack is out, and what is between the jack and
    the input is no reason to turn the regulator round."""
    parts = [stock("J1", "dc-jack-panel", "9V"), stock("BT2", "battery-aa-holder", "5V"),
             stock("U1", "7805"), part("R1", "1k", R)]
    nets = {"G": "J1.2 BT2.2 U1.2 R1.2", "O": "U1.3 BT2.1 R1.1"}
    middle = {
        "diode": (stock("D1", "1n4007"), "2", "1"),
        "fuse": (stock("F1", "ptc-radial"), "1", "2"),
        "resistor": (part("R2", "1", R), "1", "2"),
        "switch off": (stock("SW1", "sw-520d"), "1", "2"),
    }.get(between)
    if between == "":
        nets["V"] = "J1.1 U1.1"
    elif between == "header":
        # Where its power will be plugged in, with nothing on it to say so.
        parts.append(part("J2", "", "hdr-1x2"))
        nets |= {"V": "J2.1 U1.1", "W": "J1.1 J2.2"}
    else:
        assert middle is not None
        added, near, far = middle
        parts.append(added)
        nets |= {"V": f"J1.1 {added.ref}.{near}", "I": f"{added.ref}.{far} U1.1"}
    assert "regulator-backwards" not in codes(run(circuit(parts, **nets)))


def test_a_regulator_in_backwards_with_its_load_on_the_input_is_still_said() -> None:
    parts = [stock("BT1", "battery-9v-clip"), stock("U1", "7805"), part("R1", "470", R),
             part("D1", "red", LED)]
    doc = circuit(parts, V="BT1.1 U1.3", G="BT1.2 U1.2 D1.2", O="U1.1 R1.1", L="R1.2 D1.1")
    assert "regulator-backwards" in codes(run(doc))


@pytest.mark.parametrize("window", [0.001, 0.5])
@pytest.mark.parametrize("how", ["supply", "switch"])
def test_a_regulator_running_its_capacitor_empty_is_not_starved(how: str, window: float) -> None:
    """Somebody switched the board off: nothing about its supply is too low."""
    parts = [stock("BT1", "battery-9v-clip"), stock("U1", "7805"), part("SW1", "", "sw-tactile"),
             part("C1", "100uF", CAN), part("R1", "470", R)]
    doc = circuit(parts, V="BT1.1 SW1.1", I="SW1.3 U1.1 C1.1", O="U1.3 R1.1",
                  G="BT1.2 U1.2 C1.2 R1.2")
    simulation = Simulation(doc, LOOKUP, window=window)
    simulation.set_control("SW1", 1.0)
    assert simulation.advance(0.05)
    battery = simulation.supplies[0]
    if how == "supply":
        simulation.set_supply(battery.id, battery.volts, False)
    else:
        simulation.set_control("SW1", 0.0)
    assert simulation.advance(0.05 + (0.3 if window > 0.1 else 0.06))
    assert volts(simulation, "O") < 4.5
    assert "regulator-dropout" not in codes(simulation)
    # And one that is fed too little is still said.
    simulation.set_control("SW1", 1.0)
    simulation.set_supply(battery.id, 6.0)
    assert simulation.advance(simulation.time + 0.1)
    assert "regulator-dropout" in codes(simulation)


@pytest.mark.parametrize("turned", [False, True])
@pytest.mark.parametrize("between", ["", "switch"])
def test_a_diode_in_backwards_in_front_of_a_chip_says_why_the_board_is_dead(
    between: str, turned: bool
) -> None:
    parts = [stock("BT1", "battery-9v-clip"), stock("D1", "1n4007"), stock("U1", "7805"),
             part("SW1", "", "sw-tactile"), part("R1", "1k", R)]
    anode, cathode = ("1", "2") if turned else ("2", "1")
    nets = {"V": f"BT1.1 D1.{anode}", "G": "BT1.2 U1.2 R1.2", "O": "U1.3 R1.1"}
    if between:
        nets |= {"M": f"D1.{cathode} SW1.1", "I": "SW1.3 U1.1"}
    else:
        nets |= {"M": f"D1.{cathode} U1.1"}
    simulation = Simulation(circuit(parts, **nets), LOOKUP, window=1.0)
    simulation.set_control("SW1", 1.0)
    assert simulation.advance(1.0)
    found = [f for f in simulation.findings if f.code == "diode-backwards"]
    assert [(f.ref, f.pin) for f in found] == ([("D1", "U1")] if turned else [])


def test_a_regulator_in_backwards_behind_a_diode_is_said_too() -> None:
    parts = [stock("BT1", "battery-9v-clip"), stock("D1", "1n4007"), stock("U1", "7805"),
             part("R1", "1k", R)]
    nets = {"V": "BT1.1 D1.2", "G": "BT1.2 U1.2 R1.2"}
    wrong = circuit(parts, M="D1.1 U1.3", O="U1.1 R1.1", **nets)
    assert "regulator-backwards" in codes(run(wrong))
    assert not run(circuit(parts, M="D1.1 U1.1", O="U1.3 R1.1", **nets)).findings


def test_a_regulator_with_its_input_and_ground_swapped_is_supplied_backwards() -> None:
    parts = [stock("BT1", "battery-9v-clip"), stock("U1", "7805"), part("R1", "1k", R)]
    wrong = run(circuit(parts, V="BT1.1 U1.2", G="BT1.2 U1.1 R1.2", O="U1.3 R1.1"))
    assert ("supply-reversed", "U1", "") in said(wrong)


@pytest.mark.parametrize("which", [("Q1",), ("Q2",), ("Q1", "Q2")])
def test_a_flasher_with_a_transistor_in_backwards_is_followed(which: tuple[str, ...]) -> None:
    """Each transistor throws the other over at once, and the run stopped there and then. The
    times are those of the same circuit with 10 pF across every junction."""
    doc = parse_document_or_throw((EXAMPLES / "two-led-flasher.perf").read_text(encoding="utf-8"))
    ends = {"1": "3", "3": "1"}
    turned = replace(doc, nets=tuple(
        replace(net, nodes=tuple(
            replace(n, pin=ends.get(n.pin, n.pin)) if n.component_ref in which else n
            for n in net.nodes
        ))
        for net in doc.nets
    ))
    simulation = Simulation(turned, LOOKUP, wiring="circuit", window=0.5)
    left, right = (simulation.node_named(name) for name in ("Q1_C", "Q2_C"))
    assert left is not None and right is not None
    flips, was = [], None
    for k in range(1, 501):
        assert simulation.advance(k * 0.005)
        now = simulation.volts[left.index] > simulation.volts[right.index]
        if was is not None and now is not was:
            flips.append(simulation.time)
        was = now
    round_trip = flips[-1] - flips[-3]
    assert round_trip == pytest.approx({"Q1": 0.64, "Q2": 0.67}[which[0]] if len(which) == 1
                                       else 0.12, abs=0.03)
    assert {(f.code, f.ref) for f in simulation.findings} >= {
        ("transistor-backwards", ref) for ref in which
    }


def flasher(ref: str, turn: dict[str, str]) -> Simulation:
    """The two-transistor flasher with ``ref``'s pins moved as ``turn`` says; "" is off."""
    doc = parse_document_or_throw((EXAMPLES / "two-led-flasher.perf").read_text(encoding="utf-8"))
    simulation = Simulation(replace(doc, nets=tuple(
        replace(net, nodes=tuple(
            replace(n, pin=turn.get(n.pin, n.pin)) if n.component_ref == ref else n
            for n in net.nodes if n.component_ref != ref or turn.get(n.pin, n.pin)
        ))
        for net in doc.nets
    )), LOOKUP, wiring="circuit", window=2.0)
    assert simulation.advance(2.0)
    return simulation


@pytest.mark.parametrize(("value", "too_big"), [("330", False), ("10k", False), ("100k", True)])
def test_a_resistor_far_too_big_for_its_led_is_named(value: str, too_big: bool) -> None:
    parts = [stock("BT1", "battery-9v-clip"), part("R1", value, R), part("D1", "red", LED)]
    for nets in (
        {"V": "BT1.1 R1.1", "M": "R1.2 D1.1", "G": "BT1.2 D1.2"},
        {"V": "BT1.1 D1.1", "M": "D1.2 R1.1", "G": "BT1.2 R1.2"},
    ):
        found = said(run(circuit(parts, **nets)))
        assert found == ([("led-too-little", "D1", "R1")] if too_big else [])


def test_an_infrared_led_is_not_a_red_one() -> None:
    """The TSAL6200's datasheet: 1.2 V at about 12 mA, and 100 mA is what it may carry."""
    parts = [stock("BT1", "battery-9v-clip"), part("R1", "620", R), stock("D1", "ir-led-5mm")]
    simulation = run(circuit(parts, V="BT1.1 R1.1", M="R1.2 D1.1", G="BT1.2 D1.2"))
    assert volts(simulation, "M") == pytest.approx(1.2, abs=0.03)
    assert simulation.reading("D1").state == "conducting"  # type: ignore[union-attr]
    assert ("D1", "led-infrared") in simulation.notes and not simulation.lamps()
    for value in ("5mm IR", "infrared", "kızılötesi LED", "TSAL6200"):
        named = circuit([*parts[:2], stock("D1", "ir-led-5mm", value)], V="BT1.1 R1.1", G="BT1.2 D1.2", M="R1.2 D1.1")
        assert ("D1", "led-infrared") in run(named).notes, value
    hard = circuit([parts[0], part("R1", "100", R), parts[2]], V="BT1.1 R1.1", M="R1.2 D1.1", G="BT1.2 D1.2")
    assert ("led-over-current", "D1", "") not in said(run(hard))
    turned = circuit(parts, V="BT1.1 R1.1", M="R1.2 D1.2", G="BT1.2 D1.1")
    assert "led-reversed" in codes(run(turned))


def test_an_led_turned_round_behind_its_resistor_is_named() -> None:
    """Its cathode is on the plus through the resistor, and it can only stay dark."""
    assert ("led-backwards", "LED1", "") in said(flasher("LED1", {"1": "2", "2": "1"}))
    assert "led-backwards" not in codes(flasher("LED1", {}))


@pytest.mark.parametrize("leg", ["1", "2", "3"])
def test_a_transistor_with_a_leg_in_the_air_is_named(leg: str) -> None:
    assert ("leg-open", "Q1", leg) in said(flasher("Q1", {leg: ""}))


def test_a_battery_with_its_plus_on_the_ground_is_in_backwards() -> None:
    assert ("battery-backwards", "BT1", "") in said(flasher("BT1", {"1": "2", "2": "1"}))
    # The lower battery of a split supply is meant to be that way round.
    parts = [stock("BT1", "battery-9v-clip"), stock("BT2", "battery-9v-clip"),
             part("R1", "1k", R), part("R2", "1k", R)]
    doc = circuit(parts, P9V="BT1.1 R1.1", GND="BT1.2 BT2.1 R1.2 R2.1", M="BT2.2 R2.2")
    split = replace(doc, nets=tuple(
        replace(net, name="-9V", net_class="power") if net.name == "M" else net for net in doc.nets
    ))
    assert not run(split).findings


def test_an_led_with_both_legs_in_one_net_does_nothing_and_says_so() -> None:
    parts = [stock("BT1", "battery-9v-clip"), part("R1", "470", R), part("D1", "red", LED)]
    simulation = run(circuit(parts, V="BT1.1 R1.1", M="R1.2 D1.1 D1.2 BT1.2"))
    assert [(f.code, f.ref) for f in simulation.findings] == [("part-bypassed", "D1")]


def test_a_resistor_of_no_ohms_may_join_what_is_joined_already() -> None:
    for value, said in (("0R", False), ("470", True)):
        parts = [stock("BT1", "battery-9v-clip"), part("R1", value, R), part("R2", "1k", R)]
        doc = circuit(parts, V="BT1.1 R1.1 R1.2 R2.1", G="BT1.2 R2.2")
        assert ("part-bypassed" in codes(run(doc))) is said


@pytest.mark.parametrize(
    ("pins", "said"),
    [(("1", "3"), ["1, 3"]), (("2", "4"), ["2, 4"]), (("1", "2"), []), (("1", "4"), [])],
)
def test_a_button_wired_on_one_side_is_always_closed_and_says_so(pins, said) -> None:
    parts = [stock("BT1", "battery-9v-clip"), stock("SW1", "tact-6x6"), part("R1", "1k", R)]
    simulation = run(circuit(
        parts, V=f"BT1.1 SW1.{pins[0]}", OUT=f"SW1.{pins[1]} R1.1", G="BT1.2 R1.2"))
    assert [f.pin for f in simulation.findings if f.code == "button-one-side"] == said
    out = simulation.volts[simulation.node_of("R1", "1")]
    assert out == pytest.approx(9.0 if said else 0.0, abs=0.1)


def test_a_button_whose_legs_carry_a_net_across_is_not_wired_wrong() -> None:
    parts = [stock("BT1", "battery-9v-clip"), stock("SW1", "tact-6x6"), part("R1", "1k", R),
             part("R2", "1k", R)]
    # Both legs of one side on two wires, and the other side in use.
    doc = circuit(parts, V="BT1.1 SW1.1", W="SW1.3 R2.1", OUT="SW1.2 R1.1", G="BT1.2 R1.2 R2.2")
    assert "button-one-side" not in codes(run(doc))
    # One net on both legs, the other side still to be drawn.
    doc = circuit(parts, V="BT1.1 SW1.1 SW1.3 R1.1", G="BT1.2 R1.2")
    assert "button-one-side" not in codes(run(doc))


@pytest.mark.parametrize(("rotation", "said"), [(0, False), (90, True)])
def test_an_led_put_along_one_row_of_a_breadboard_says_why_it_is_dark(rotation, said) -> None:
    """The five holes of a row are one piece of metal, so both legs in it are joined."""
    led = ComponentInstance(id="c-d1", ref="D1", value="red", footprint_id=LED,
                            anchor=HoleCoord(10, 5), rotation=rotation)
    doc = replace(circuit([]), board=breadboard("400"), components=(led,))
    board = Simulation(doc, LOOKUP, wiring="board")
    assert ("part-bypassed" in codes(board)) is said


# -- what a part that is not simulated is fed with -------------------------


def pin_called(catalog_id: str, *names: str) -> str:
    return next(n for n, name in BY_ID[catalog_id].pin_names if name.upper() in names)


def fed(catalog_id: str, volts: str, *, backwards: bool = False) -> Simulation:
    plus, ground = pin_called(catalog_id, "VCC", "VDD", "3.3V", "3V3"), pin_called(
        catalog_id, "GND", "VSS")
    if backwards:
        plus, ground = ground, plus
    return run(circuit([stock("J1", "power-header-2", volts), stock("U1", catalog_id)],
                       VS=f"J1.1 U1.{plus}", GND=f"J1.2 U1.{ground}"))


@pytest.mark.parametrize("catalog_id", sorted(SUPPLY_LIMITS))
def test_a_part_that_is_not_simulated_still_says_it_is_fed_too_much(catalog_id: str) -> None:
    most = SUPPLY_LIMITS[catalog_id]
    [finding] = fed(catalog_id, "9V").findings
    assert (finding.code, finding.ref) == ("over-voltage", "U1")
    assert finding.numbers == pytest.approx({"volts": 9.0, "limit": most}, abs=0.1)
    assert not fed(catalog_id, "3.3V" if most < 4 else "5V").findings
    assert [f.code for f in fed(catalog_id, "3.3V", backwards=True).findings] == ["supply-reversed"]


def test_a_display_on_i2c_says_what_is_wrong_with_its_supply() -> None:
    assert codes(fed("lcd-1602-i2c", "9V")) == {"over-voltage"}
    assert codes(fed("lcd-1602-i2c", "3.3V")) == {"display-starved"}
    assert not fed("lcd-1602-i2c", "5V").findings
    assert codes(fed("ssd1306-i2c-vcc-gnd", "5V", backwards=True)) == {"supply-reversed"}


def test_a_distance_sensor_says_what_is_wrong_with_its_supply() -> None:
    assert "over-voltage" in codes(fed("hc-sr04", "9V"))
    assert "over-voltage" not in codes(fed("hc-sr04", "5V"))
    assert "supply-reversed" in codes(fed("hc-sr04", "5V", backwards=True))


def test_five_volts_on_a_pin_called_3v3_is_too_much_on_any_board() -> None:
    assert [f.code for f in fed("esp32-devkitc", "5V").findings] == ["over-voltage"]
    assert not fed("esp32-devkitc", "3.3V").findings
    # Nothing here knows what a display with its own regulator takes, so nothing is said.
    assert supply_limits("ssd1306-i2c-gnd-vcc", {"1": "GND", "2": "VCC"}) == [("2", math.inf)]
    assert not fed("ssd1306-i2c-gnd-vcc", "9V").findings


def test_a_pull_up_to_5_v_does_not_feed_a_boards_3v3() -> None:
    """The board makes its own 3.3 V, which is not simulated, so the pull-up seems to win."""
    pin, ground = pin_called("esp32-devkitc", "3V3"), pin_called("esp32-devkitc", "GND")
    parts = [stock("J1", "power-header-2", "5V"), stock("U1", "esp32-devkitc"), part("R1", "10k", R)]
    simulation = run(circuit(parts, P5V="J1.1 R1.1", X=f"R1.2 U1.{pin}", GND=f"J1.2 U1.{ground}"))
    assert not simulation.findings


@pytest.mark.parametrize("board", ["raspberry-pi-pico", "esp32-devkit-v1", "nodemcu-devkit-1.0"])
@pytest.mark.parametrize("cell", [False, True])
def test_a_boards_usb_5_v_is_there_beside_its_3v3_unless_something_else_runs_it(
    board: str, cell: bool,
) -> None:
    pin = pins_of(board)
    five = pin["VBUS" if "VBUS" in pin else "VIN"]
    other = pin.get("VSYS", five)
    parts = [stock("U1", board), stock("U2", "dht22"), part("R1", "1k", R), stock("D1", "led-5mm"),
             *([stock("BT1", "battery-9v-clip")] if cell else [])]
    nets = {"3V3": f"U1.{pin['3V3']} U2.1", "GND": f"U1.{pin['GND']} U2.4 D1.2", "K": "R1.2 D1.1",
            "5V": f"U1.{five} R1.1"}
    if cell:
        nets["GND"] += " BT1.2"
        if other == five:
            nets["5V"] += " BT1.1"
        else:
            nets["VBAT"] = f"BT1.1 U1.{other}"
    simulation = Simulation(circuit(parts, **nets), LOOKUP)
    fed = {supply.label: supply.volts for supply in simulation.supplies}
    assert fed == ({"BT1": 9.0, "3V3": 3.3} if cell else {"3V3": 3.3, "5V": 5.0})


@pytest.mark.parametrize("closed", [False, True])
def test_a_switch_and_a_diode_bring_the_supply_to_what_they_feed(closed: bool) -> None:
    parts = [stock("BT1", "battery-9v-clip"), stock("SW1", "tact-6x6"), stock("D1", "1n4007"),
             stock("U1", "hc-sr04")]
    simulation = Simulation(circuit(
        parts, V="BT1.1 SW1.1", A="SW1.2 D1.2", B="D1.1 U1.1", GND="BT1.2 U1.4"), LOOKUP, window=1.0)
    simulation.set_control("SW1", float(closed))
    assert simulation.advance(1.0)
    assert ("over-voltage" in codes(simulation)) is closed


def said(simulation: Simulation) -> list[tuple[str, str, str]]:
    return [(finding.code, finding.ref, finding.pin) for finding in simulation.findings]


def test_the_smallest_circuit_there_is_runs_from_its_two_rails() -> None:
    """A resistor on +5V and an LED on GND, one pin on each: that net IS the supply."""
    simulation = run(circuit([part("R1", "330", R), part("D1", "red", LED)],
                             P5V="R1.1", A="R1.2 D1.1", GND="D1.2"))
    assert not simulation.findings
    assert simulation.reading("D1").state == "lit"  # type: ignore[union-attr]
    assert [supply.volts for supply in simulation.supplies] == [5.0]


def test_a_rail_with_one_pin_is_open_where_something_else_feeds_the_circuit() -> None:
    parts = [stock("BT1", "battery-9v-clip"), stock("Q1", "irlz44n"), part("R1", "1k", R)]
    simulation = run(circuit(parts, V="BT1.1 R1.1", K="R1.2 Q1.2", P3V3="Q1.1", GND="BT1.2 Q1.3"))
    assert said(simulation) == [("floating-input", "Q1", "1")]


def switched(rail: str, extra: str = "") -> Simulation:
    """A gate's input with a button to one rail, and a resistor to the other or to nothing."""
    grounds = "U1.7 U1.3 U1.5 U1.9 U1.11 U1.13"
    parts = [stock("SW1", "tact-6x6"), stock("U1", "74hc04"), part("R1", "10k", R)]
    nets = {"P5V": "U1.14", "GND": grounds, "IN": "SW1.2 U1.1 R1.1", "X": "R1.2"}
    nets["GND" if rail == "ground" else "P5V"] += " SW1.1"
    if extra:
        nets["GND" if extra == "ground" else "P5V"] += " R1.2"
        del nets["X"]
    return run(circuit(parts, **nets))


@pytest.mark.parametrize(
    ("rail", "code"), [("supply", "input-needs-pull-down"), ("ground", "input-needs-pull-up")]
)
def test_an_input_only_a_button_holds_is_told_which_resistor_it_wants(rail: str, code: str) -> None:
    # The resistor meant for it hangs by one leg, and that is said as well.
    assert sorted(said(switched(rail))) == [(code, "U1", "1"), ("leg-open", "R1", "2")]
    assert not switched(rail, "ground" if rail == "supply" else "supply").findings


def test_two_inputs_joined_to_each_other_and_nothing_else_are_open() -> None:
    parts = [stock("U1", "74hc00")]
    simulation = run(circuit(parts, P5V="U1.14", X="U1.1 U1.2", GND="U1.7 U1.4 U1.5 U1.9 U1.10 U1.12 U1.13"))
    # Neither pin is alone on its node, but nothing there holds a voltage either.
    assert said(simulation) == [("floating-input", "U1", "1"), ("floating-input", "U1", "2")]


@pytest.mark.parametrize(("left", "pin"), [("1", "1 (GND)"), ("8", "8 (VCC)")])
def test_a_chip_with_a_supply_pin_left_out_says_which(left: str, pin: str) -> None:
    parts = [stock("U1", "ne555"), part("R1", "10k", R), part("C1", "1uF", DISC)]
    nets = {"P5V": ["U1.8", "U1.4", "R1.1"], "GND": ["U1.1", "C1.2"]}
    simulation = run(circuit(
        parts, T="R1.2 U1.2 U1.6 C1.1",
        **{name: " ".join(p for p in pins if p != f"U1.{left}") for name, pins in nets.items()},
    ))
    assert ("power-pin-open", "U1", pin) in said(simulation)


def test_a_chip_not_drawn_in_yet_is_not_accused() -> None:
    parts = [part("R1", "330", R), part("D1", "red", LED), stock("U1", "7805")]
    assert not run(circuit(parts, P5V="R1.1", A="R1.2 D1.1", GND="D1.2")).findings


def test_a_battery_with_one_lead_in_the_air_gives_nothing() -> None:
    parts = [stock("BT1", "battery-9v-clip"), stock("BT2", "battery-9v-clip", "5V"),
             part("R1", "1k", R), part("R2", "1k", R)]
    simulation = run(circuit(parts, A="BT1.1 R1.1", B="BT2.1 R1.2 R2.1", GND="BT1.2 R2.2"))
    assert said(simulation) == [("battery-open", "BT2", "-")]


@pytest.mark.parametrize(("rated", "short"), [("srd-12vdc-sl-c", True), ("srd-05vdc-sl-c", False)])
def test_a_relay_made_for_more_than_it_gets_says_so(rated: str, short: bool) -> None:
    simulation = run(circuit([stock("K1", rated)], P5V="K1.2", GND="K1.5"))
    assert ("coil-undervoltage" in codes(simulation)) is short
    assert simulation.reading("K1").state == ("released" if short else "energised")  # type: ignore[union-attr]


def lights(supply: str, *leds: str, ohms: str = "100") -> Simulation:
    """LEDs in a row behind one resistor."""
    parts = [part("R1", ohms, R)]
    parts += [part(f"D{k}", colour, LED) for k, colour in enumerate(leds, 1)]
    nets = {f"N{k}": f"{'R1.2' if k == 1 else f'D{k - 1}.2'} D{k}.1" for k in range(1, len(leds) + 1)}
    return run(circuit(parts, **{supply: "R1.1", "GND": f"D{len(leds)}.2"}, **nets))


def test_leds_that_need_more_than_the_supply_has_say_so() -> None:
    simulation = lights("P5V", "blue", "blue", "blue")
    assert said(simulation) == [("led-row-starved", "D1", "D1, D2, D3")]
    assert simulation.findings[0].numbers == pytest.approx({"volts": 5.0, "limit": 9.6}, abs=0.05)
    assert not lights("P12V", "blue", "blue", "blue", ohms="150").findings
    assert said(lights("P1V5", "blue")) == [("led-starved", "D1", "")]
    # Next to no current is a resistor too big and not a short supply.
    assert said(lights("P5V", "red", ohms="100k")) == [("led-too-little", "D1", "R1")]


def test_an_led_behind_a_transistor_that_is_off_is_only_off() -> None:
    parts = [part("R1", "330", R), part("D1", "blue", LED), stock("Q1", "irlz44n")]
    assert not run(circuit(parts, P5V="R1.1", A="R1.2 D1.1", K="D1.2 Q1.2", GND="Q1.1 Q1.3")).findings


def test_the_led_that_lights_first_keeps_the_one_beside_it_dark() -> None:
    def pair(other: str) -> Simulation:
        parts = [part("R1", "150", R), part("D1", "red", LED), part("D2", other, LED)]
        return run(circuit(parts, P5V="R1.1", A="R1.2 D1.1 D2.1", GND="D1.2 D2.2"))

    assert said(pair("blue")) == [("led-outshone", "D2", "D1")]
    assert not pair("red").findings


def test_a_buzzer_from_the_library_sounds_and_says_when_it_cannot() -> None:
    def buzzer(catalog_id: str, plus: str = "1") -> Simulation:
        minus = "2" if plus == "1" else "1"
        return run(circuit([stock("BZ1", catalog_id)], P5V=f"BZ1.{plus}", GND=f"BZ1.{minus}"))

    active = buzzer("buzzer-active-12mm")
    assert not active.findings
    assert active.reading("BZ1").state == "sounding"  # type: ignore[union-attr]
    assert active.reading("BZ1").hz == 2300.0  # type: ignore[union-attr]
    assert codes(buzzer("buzzer-active-12mm", plus="2")) == {"supply-reversed"}
    assert codes(buzzer("buzzer-passive-12mm")) == {"buzzer-steady"}
    assert codes(buzzer("piezo-disc-7bb")) == {"buzzer-steady"}


def test_a_passive_buzzer_on_a_tone_is_not_called_silent() -> None:
    parts = [stock("U1", "ne555"), part("R1", "1k", R), part("R2", "10k", R),
             part("C1", "68nF", DISC), part("R3", "100", R), stock("BZ1", "buzzer-passive-12mm")]
    simulation = run(circuit(
        parts, P5V="U1.8 U1.4 R1.1", GND="U1.1 C1.2 BZ1.2", D="R1.2 U1.7 R2.1",
        T="R2.2 U1.6 U1.2 C1.1", O="U1.3 R3.1", B="R3.2 BZ1.1"), 0.3)
    assert not simulation.findings


@pytest.mark.parametrize("catalog_id", ["buzzer-passive-12mm", "piezo-disc-7bb"])
@pytest.mark.parametrize("window", [0.5, 5.0])
def test_what_has_no_tone_of_its_own_says_when_it_is_given_one(catalog_id: str, window: float) -> None:
    simulation = Simulation(circuit(
        [stock("J1", "power-header-2", "5V"), part("J2", "SIG", "hdr-1x2"), part("R1", "100", R), stock("BZ1", catalog_id)],
        P5V="J1.1", S="J2.1 R1.1", B="R1.2 BZ1.1", GND="J1.2 J2.2 BZ1.2"), LOOKUP, window=window)

    def state(drive: Drive, for_s: float) -> str:
        """Its state, and it says a pitch when it sounds and only then: the one it is given."""
        simulation.set_drive("J2.1", drive)
        assert simulation.advance(simulation.time + for_s)
        reading = simulation.reading("BZ1")
        assert reading is not None
        assert reading.hz == (pytest.approx(drive.hz, rel=0.01) if reading.state == "sounding" else None)
        return reading.state

    assert state(Drive("low"), 0.1) == "silent"
    assert state(Drive("square", 5.0, 660.0), 0.1) == "sounding"
    # Quiet again soon after it, high or low, and once more for the edge that starts it.
    assert state(Drive("high", 5.0), 0.12) == "silent"
    assert state(Drive("low"), 0.02) == "silent"
    assert state(Drive("square", 5.0, 65.0), 0.1) == "sounding"
    assert state(Drive("square", 5.0, 4.0), 0.4) == "silent"


def test_a_module_on_two_rails_alone_is_still_held_to_its_supply() -> None:
    vcc, ground = pin_called("nrf24l01", "VCC"), pin_called("nrf24l01", "GND")
    simulation = run(circuit([stock("U1", "nrf24l01")], P5V=f"U1.{vcc}", GND=f"U1.{ground}"))
    assert codes(simulation) == {"over-voltage"}


def test_what_a_supply_gives_is_right_from_the_first_moment() -> None:
    """An average that starts from nothing had a battery's current climbing for seconds beside
    voltages that had stood still since the start."""
    parts = [stock("BT1", "battery-9v-clip"), part("R1", "470", R), part("D1", "red", LED)]
    simulation = run(circuit(parts, V="BT1.1 R1.1", A="R1.2 D1.1", GND="BT1.2 D1.2"), 0.05, window=5.0)
    steady = simulation.reading("R1").amps  # type: ignore[union-attr]
    assert steady is not None and steady > 0.014
    assert simulation.supply_amps(simulation.supplies[0].id) == pytest.approx(steady, rel=0.02)
    assert simulation.watts("R1") == pytest.approx(steady * steady * 470, rel=0.02)


def test_a_push_button_nobody_named_is_joined_along_its_sides() -> None:
    parts = [part("SW1", "", "sw-tactile"), part("R1", "330", R), part("D1", "red", LED)]
    simulation = Simulation(circuit(
        parts, P5V="SW1.1", S="SW1.3 R1.1", A="R1.2 D1.1", GND="D1.2"), LOOKUP, window=1.0)
    lit = []
    for pressed in (0.0, 1.0):
        simulation.set_control("SW1", pressed)
        simulation.advance(simulation.time + 0.2)
        lit.append(simulation.reading("D1").state)  # type: ignore[union-attr]
    assert lit == ["dark", "lit"] and not simulation.skipped


def regulated(end: SchematicPart, chip: str = "7805") -> Simulation:
    parts = [stock("J1", "dc-jack-panel", "9V"), stock("U1", chip), part("R1", "1k", R), end]
    return run(circuit(parts, V="J1.1 U1.1", G=f"J1.2 U1.2 R1.2 {end.ref}.2", O=f"U1.3 R1.1 {end.ref}.1"))


def test_a_power_terminal_on_a_regulators_output_is_where_power_goes_out() -> None:
    """The Library calls it "Power in", so it was a second 9 V supply on the 5 V rail."""
    simulation = regulated(stock("J2", "power-terminal-2"))
    assert [supply.label for supply in simulation.supplies] == ["J1"]
    assert volts(simulation, "O") == pytest.approx(5.0, abs=0.05)
    assert not simulation.findings


def test_a_power_terminal_behind_the_outputs_fuse_is_still_the_output() -> None:
    parts = [stock("J1", "dc-jack-panel", "9V"), stock("U1", "7805"), part("R1", "1k", R),
             stock("F1", "ptc-radial"), stock("J2", "power-terminal-2")]
    simulation = run(circuit(parts, V="J1.1 U1.1", G="J1.2 U1.2 R1.2 J2.2", O="U1.3 F1.1", P="F1.2 R1.1 J2.1"))
    assert [supply.label for supply in simulation.supplies] == ["J1"]
    assert volts(simulation, "P") == pytest.approx(5.0, abs=0.05)


def test_a_higher_supply_on_a_regulators_output_is_reported() -> None:
    assert codes(regulated(stock("BT1", "battery-9v-clip"))) == {"regulator-pushed"}
    # Whoever writes a voltage on a jack has said that it is a supply.
    assert codes(regulated(stock("J2", "dc-jack-panel", "12V"))) == {"regulator-pushed"}
    assert not regulated(stock("BT1", "battery-aa-holder", "5V")).findings


def test_the_only_way_in_is_a_supply_even_on_a_regulators_output() -> None:
    parts = [stock("J1", "dc-jack-panel"), stock("U1", "7805"), part("R1", "1k", R)]
    simulation = run(circuit(parts, O="J1.1 U1.3", G="J1.2 U1.2 R1.2", V="U1.1 R1.1"))
    assert codes(simulation) == {"regulator-backwards"}


def turned(catalog_id: str, legs: str, on: str) -> Simulation:
    """A lamp switched by a transistor whose legs are (load end, control, rail end), low side
    for an N type and high side for a P."""
    load, control, rail = legs
    high = catalog_id in ("bc557", "irf9540n")
    parts = [part("R1", "330", R), part("D1", "red", LED), stock("Q1", catalog_id), part("R2", "10k", R)]
    nets = {"P5V": "R1.1", "GND": "", "A": "R1.2 D1.1", "K": f"D1.2 Q1.{load}", "B": f"R2.2 Q1.{control}"}
    if high:
        nets = {"P5V": "", "GND": "D1.2", "A": "R1.2 D1.1", "K": f"R1.1 Q1.{load}", "B": f"R2.2 Q1.{control}"}
    nets["P5V" if high else "GND"] += f" Q1.{rail}"
    nets["P5V" if on == "plus" else "GND"] += " R2.1"
    return run(circuit(parts, **nets))


@pytest.mark.parametrize(
    ("catalog_id", "right", "on", "code"),
    [("bc547", "123", "plus", "transistor-backwards"), ("bc557", "123", "ground", "transistor-backwards"),
     ("irlz44n", "213", "ground", "mosfet-backwards"), ("irf9540n", "213", "plus", "mosfet-backwards")],
)
def test_a_transistor_with_its_two_ends_swapped_says_so(
    catalog_id: str, right: str, on: str, code: str
) -> None:
    """Pins 1 to 3 are C B E on a BC547 and G D S on an IRF: the most swapped legs there are."""
    assert codes(turned(catalog_id, right[::-1], on)) == {code}
    assert not turned(catalog_id, right, on).findings


def test_a_mosfet_put_in_backwards_on_purpose_is_not_accused() -> None:
    """Reverse-battery protection: a P-channel with the battery on its drain, which conducts
    through its own channel as soon as its source has come up."""
    parts = [stock("BT1", "battery-9v-clip"), stock("Q1", "irf9540n"), part("R1", "1k", R)]
    assert not run(circuit(parts, V="BT1.1 Q1.2", O="Q1.3 R1.1", GND="BT1.2 Q1.1 R1.2")).findings


@pytest.mark.parametrize("order", ["battery first", "connector first"])
@pytest.mark.parametrize("behind", [False, True], ids=["same net", "behind a switch"])
def test_a_plain_connector_on_a_batterys_rail_is_not_a_second_supply(order: str, behind: bool) -> None:
    """A net called V+ is a supply by name, and the connector on it was taken as 5 V beside a
    9 V battery wherever it came first in the list."""
    ends = [stock("BT1", "battery-9v-clip"), part("J1", "OUT", "hdr-1x2")]
    parts = [*(ends if order == "battery first" else reversed(ends)), part("R1", "1k", R),
             stock("SW1", "tact-6x6")]
    nets = {"X": "BT1.1 SW1.1", "V": "SW1.2 J1.1 R1.1"} if behind else {"V": "BT1.1 J1.1 R1.1"}
    doc = circuit(parts, **nets, GND="BT1.2 J1.2 R1.2")
    doc = replace(doc, nets=tuple(
        replace(net, name="V+", net_class="power") if net.name == "V" else net for net in doc.nets))
    simulation = run(doc)
    assert [supply.label for supply in simulation.supplies] == ["BT1"]
    assert not simulation.findings


@pytest.mark.parametrize("window", [0.005, 0.05, 1.0])
def test_a_half_bridges_motor_current_does_not_make_its_mosfets_look_backwards(window: float) -> None:
    """When the high side lets go, the motor's current runs on through the diode inside the low
    side, which is the right way round."""
    parts = [stock("BT1", "battery-9v-clip"), stock("Q1", "irf9540n"), stock("Q2", "irfz44n"),
             stock("M1", "dc-motor-130"), part("J2", "", "hdr-1x2"), part("R1", "10k", R),
             part("R2", "10k", R)]
    simulation = Simulation(circuit(
        parts, V="BT1.1 Q1.3 R1.1", H="J2.1 Q1.1 R1.2", L="J2.2 Q2.1 R2.1",
        O="Q1.2 Q2.2 M1.1", GND="BT1.2 Q2.3 M1.2 R2.2"), LOOKUP, window=window)
    lowest = 0.0
    for turn in range(4):
        simulation.set_drive("J2.1", Drive("low" if turn % 2 == 0 else "open"))
        until = simulation.time + 0.05
        while simulation.time < until:
            simulation.advance(simulation.time + 1e-4)
            lowest = min(lowest, volts(simulation, "O"))
    assert lowest < -0.4  # The diode did conduct.
    assert not codes(simulation) & {"mosfet-backwards", "transistor-backwards"}


@pytest.mark.parametrize(("value", "volts", "assumed"), [
    ("5", 5.0, False), ("3,7", 3.7, False), ("DC 12", 12.0, False), ("9 volt", 9.0, False),
    ("3xAA", 4.5, False), ("4 x AAA", 6.0, False), ("1.5 AA", 1.5, False), ("CR2032", 3.0, False),
    ("18650", 3.7, False), ("2S LiPo", 7.4, False), ("3.7V 18650", 3.7, False),
    ("6F22", 9.0, True), ("200", 9.0, True), ("Battery", 9.0, True), ("AA holder", 4.5, True),
])
def test_a_battery_has_the_voltage_its_value_says(value: str, volts: float, assumed: bool) -> None:
    """"5" and "3xAA" were a 9 V battery, which on a 5 V chip is a warning about nothing."""
    battery = replace(stock("BT1", "battery-9v-clip"), value=value)
    simulation = run(circuit([battery, part("R1", "1k", R)], V="BT1.1 R1.1", GND="BT1.2 R1.2"))
    (supply,) = simulation.supplies
    assert supply.volts == pytest.approx(volts)
    assert supply.assumed is assumed


def test_a_number_on_a_jack_is_its_size() -> None:
    jack = replace(part("J1", "2.1", "hdr-1x2"), symbol="jack")
    simulation = run(circuit([jack, part("R1", "1k", R)], V="J1.1 R1.1", GND="J1.2 R1.2"))
    assert [supply.volts for supply in simulation.supplies] == [5.0]


@pytest.mark.parametrize(("value", "volts", "ohms", "most"), [
    ("9V", 9.0, 1.5, 0.8), ("", 9.0, 1.5, 0.8), ("4xAA", 6.0, 0.8, 3.0), ("6xAA", 9.0, 1.2, 3.0),
    ("AA holder", 4.5, 0.6, 3.0), ("18650 3.7V", 3.7, 0.1, 3.0), ("2S LiPo", 7.4, 0.2, 3.0),
    ("3.7V", 3.7, 0.1, 3.0), ("CR2032", 3.0, 15.0, 0.1), ("3V", 3.0, 0.4, 3.0),
    ("1.5V", 1.5, 0.2, 3.0),
])
def test_a_battery_has_the_resistance_of_its_kind(
    value: str, volts: float, ohms: float, most: float
) -> None:
    assert cell_ohms(value, volts) == (pytest.approx(ohms), most)


def test_a_shorted_battery_of_any_kind_is_told() -> None:
    for id_, value in (("battery-9v-clip", "9V"), ("battery-lipo", "LiPo 3.7V"),
                       ("battery-aa-holder", "4xAA"), ("coin-holder-keystone-1067", "CR2032")):
        simulation = run(circuit(
            [stock("BT1", id_, value), part("R1", "0.01", R)], VCC="BT1.1 R1.1", GND="BT1.2 R1.2",
        ), 0.5)
        assert "supply-overload" in codes(simulation), id_


def _bridged(plug: str, load: str, value: str = "DB107", capacitor: bool = True) -> PerfDocument:
    """A terminal on the AC legs of a bridge, with a load on what it gives."""
    bridge = replace(part("BR1", value, "box-2x2-p3-r2-6.6x9.4x3.5-ccw"),
                     pin_names=(("1", "+"), ("2", "-"), ("3", "AC2"), ("4", "AC1")))
    parts = [part("J1", plug, "screw-terminal-2"), bridge, part("R1", load, R)]
    if capacitor:
        parts.append(part("C1", "1000uF", CAN))
    return circuit(
        parts, A="J1.1 BR1.4", B="J1.2 BR1.3", VRAW="BR1.1 R1.1" + " C1.1" * capacitor,
        GND="BR1.2 R1.2" + " C1.2" * capacitor,
    )


def _swing(simulation: Simulation, name: str) -> tuple[float, float]:
    node = simulation.node_named(name)
    assert node is not None
    seen = [volts[node.index] for at, volts in simulation.trace if at > simulation.time - 0.02]
    return min(seen), max(seen)


def test_a_terminal_on_a_bridges_ac_legs_is_a_transformer() -> None:
    simulation = run(_bridged("9V AC", "1k", capacitor=False), 0.3, window=0.1)
    [supply] = simulation.supplies
    assert (supply.id, supply.volts, supply.hz, supply.assumed) == ("J1", 9.0, 50.0, False)
    assert ("J1", "ac-supply") in simulation.notes and not simulation.skipped
    low, high = _swing(simulation, "VRAW")
    # Down to nothing and up to the peak, less two diodes, a hundred times a second.
    assert low < 0.1 and 9 * math.sqrt(2) - 2.0 < high < 9 * math.sqrt(2) - 1.0
    node = simulation.node_named("VRAW")
    assert node is not None and simulation.frequency(node.index) == pytest.approx(100, abs=1)
    assert simulation.supply_amps("J1") == pytest.approx(0.0070, abs=0.0007)


def test_a_capacitor_behind_a_bridge_holds_it_up() -> None:
    simulation = run(_bridged("AC IN", "220", "DF10M"), 1.0, window=0.1)
    assert simulation.supplies[0].volts == 12.0 and simulation.supplies[0].assumed
    low, high = _swing(simulation, "VRAW")
    # I t / C: some 65 mA for the 8 ms between two peaks, out of a thousand microfarads.
    assert high > 14.0 and 0.2 < high - low < 0.7
    # Filling it took many times what the bridge may carry for long, and only for a moment.
    assert not {f.code for f in simulation.findings} & {"over-current", "supply-overload"}
    assert {f.code for f in run(_bridged("AC IN", "6"), 3.0).findings} >= {"over-current"}


@pytest.mark.parametrize("volts", [12.0, -12.0])
def test_a_bridge_turns_dc_the_right_way_round(volts: float) -> None:
    simulation = Simulation(_bridged("12V DC", "1k"), LOOKUP, window=1.0)
    assert [(s.volts, s.hz) for s in simulation.supplies] == [(12.0, 0.0)]
    simulation.set_supply("J1", volts)
    simulation.advance(0.5)
    assert _swing(simulation, "VRAW") == pytest.approx((10.5, 10.5), abs=0.3)


def _rectified(plug: str, diodes: int, names: tuple[str, str] = ("1", "2"), driver: bool = False) -> PerfDocument:
    """A terminal behind one diode, or behind a bridge made of four."""
    ends = {name: number for number, name in BY_ID["1n4007"].pin_names}
    a, k = ends["A"], ends["K"]
    parts = [replace(part("J1", plug, "screw-terminal-2"), pin_names=(("1", names[0]), ("2", names[1]))),
             *(stock(f"D{at}", "1n4007") for at in range(1, diodes + 1)), part("R1", "1k", R), part("C1", "470uF", CAN)]
    if diodes == 1:
        return circuit(parts, A=f"J1.1 D1.{a}", VRAW=f"D1.{k} R1.1 C1.1", GND="J1.2 R1.2 C1.2")
    nets = {"A": f"J1.1 D1.{a} D2.{k}", "B": f"J1.2 D3.{a} D4.{k}",
            "VRAW": f"D1.{k} D3.{k} R1.1 C1.1", "GND": f"D2.{a} D4.{a} R1.2 C1.2"}
    if driver:
        parts.append(stock("Q1", "irlz44n"))
        nets["A"] += " Q1.2"
        nets["GND"] += " Q1.3 Q1.1"
    return circuit(parts, **nets)


@pytest.mark.parametrize("diodes", [1, 4])
@pytest.mark.parametrize(
    ("plug", "names", "volts", "assumed"),
    [("9V AC", ("1", "2"), 9.0, False), ("9V AC", ("+", "-"), 9.0, False), ("12VAC", ("1", "2"), 12.0, False),
     ("AC IN", ("1", "2"), 12.0, True), ("Trafo 9V", ("1", "2"), 9.0, False)],
)
def test_a_transformer_is_known_by_its_name_and_its_diodes(
    diodes: int, plug: str, names: tuple[str, str], volts: float, assumed: bool
) -> None:
    """It was no supply at all, or 9 V of DC where the terminal's own pins are + and -."""
    simulation = run(_rectified(plug, diodes, names), 0.5, window=0.1)
    [supply] = simulation.supplies
    assert (supply.id, supply.volts, supply.hz, supply.assumed) == ("J1", volts, 50.0, assumed)
    low, high = _swing(simulation, "VRAW")
    dropped = 0.8 if diodes == 1 else 1.5
    assert high == pytest.approx(volts * math.sqrt(2) - dropped, abs=0.3)
    # One diode fills the capacitor half as often, so it sags about twice as far.
    assert (0.3 < high - low < 0.7) if diodes == 1 else (0.1 < high - low < 0.35)
    assert not simulation.findings


def test_the_mains_is_not_run_and_a_drivers_diodes_are_no_bridge() -> None:
    assert not Simulation(_rectified("230V AC", 4), LOOKUP).supplies
    assert not Simulation(_rectified("230V AC", 1), LOOKUP).supplies
    assert Simulation(_rectified("OUT", 4), LOOKUP).supplies[0].hz == 50.0
    assert not Simulation(_rectified("OUT", 4, driver=True), LOOKUP).supplies


@pytest.mark.parametrize("plug", ["12V DC", "12V", "12 V in"])
def test_a_terminal_behind_a_protecting_diode_is_a_supply(plug: str) -> None:
    simulation = run(_rectified(plug, 1), 0.5)
    assert [(s.id, s.volts, s.hz, s.assumed) for s in simulation.supplies] == [("J1", 12.0, 0.0, False)]
    assert volts(simulation, "VRAW") == pytest.approx(11.3, abs=0.2)


def test_an_ac_supply_can_be_turned_and_stays_ac() -> None:
    simulation = run(_bridged("9V AC", "1k"), 0.3, window=0.1)
    simulation.set_supply("J1", 6.0)
    simulation.advance(4.0)
    assert simulation.supplies[0].hz == 50.0
    assert _swing(simulation, "VRAW")[1] == pytest.approx(6 * math.sqrt(2) - 1.5, abs=0.4)


def pump(supply: str = "5V", load: str = "10k", *, cap: bool = True, low: bool = False) -> Simulation:
    p = pins_of("icl7660")
    parts = [stock("J1", "power-header-2", supply), stock("U1", "icl7660"), part("C1", "10uF", CAN),
             part("C2", "10uF", CAN), part("R1", load, R)]
    nets = {f"P{supply}": f"J1.1 U1.{p['V+']}", "GND": f"J1.2 U1.{p['GND']} C2.1 R1.1" + f" U1.{p['LV']}" * low,
            "BELOW": f"U1.{p['VOUT']} C2.2 R1.2"}
    if cap:
        nets |= {"TOP": f"U1.{p['CAP+']} C1.1", "BOTTOM": f"U1.{p['CAP-']} C1.2"}
    return run(circuit(parts, **nets))


def test_a_7660_gives_a_voltage_under_ground_that_sags_under_a_load() -> None:
    """The LMC7660's sheet: -5 V with nothing on it, some -4 at 20 mA and -2.4 at 40."""
    light = pump()
    assert volts(light, "BELOW") == pytest.approx(-4.97, abs=0.03) and not light.findings
    assert volts(pump(load="200"), "BELOW") == pytest.approx(-3.9, abs=0.15)
    assert volts(pump(load="60"), "BELOW") == pytest.approx(-2.4, abs=0.25)
    assert not pump("3V", low=True).findings
    assert volts(pump("9V"), "BELOW") == pytest.approx(-8.97, abs=0.03)


def test_a_7660_without_its_capacitor_or_with_lv_on_ground_is_told() -> None:
    bare = pump(cap=False)
    assert "pump-cap-missing" in codes(bare) and abs(volts(bare, "BELOW")) < 0.01
    assert codes(pump("9V", low=True)) == {"pump-lv-grounded"}


def test_an_op_amp_on_a_7660_follows_a_signal_below_ground() -> None:
    p, o = pins_of("icl7660"), pins_of("tl071")
    simulation = run(circuit(
        [stock("J1", "power-header-2", "9V"), stock("U1", "icl7660"), stock("U2", "tl071"), part("C1", "10uF", CAN),
         part("C2", "10uF", CAN), part("R1", "10k", R), part("R2", "20k", R), part("R3", "10k", R), part("R4", "10k", R)],
        P9V=f"J1.1 U1.{p['V+']} U2.{o['V+']} R3.1",
        GND=f"J1.2 U1.{p['GND']} C2.1 U2.{o['IN+']} R4.2",
        BELOW=f"U1.{p['VOUT']} C2.2 U2.{o['V-']}", TOP=f"U1.{p['CAP+']} C1.1", BOTTOM=f"U1.{p['CAP-']} C1.2",
        MIDDLE="R3.2 R4.1 R1.1", SUM=f"R1.2 R2.1 U2.{o['IN-']}", OUT=f"R2.2 U2.{o['OUT']}",
    ))
    # 9 V through 10k over 10k beside 10k to the summing point: 3 V, turned over and doubled.
    assert volts(simulation, "OUT") == pytest.approx(-6.0, abs=0.05) and not simulation.findings


@pytest.mark.parametrize("id_", ["s8050", "s8550", "c945", "c1815", "a1015", "2n5551", "2n5401", "bd139", "bd140"])
def test_a_transistor_out_of_the_drawer_switches_as_the_type_it_is(id_: str) -> None:
    p = pins_of(id_)
    pnp = BY_ID[id_].symbol == "pnp"
    simulation = run(circuit(
        [stock("J1", "power-header-2", "9V"), stock("Q1", id_), part("R1", "4.7k", R), part("R2", "470", R)],
        P9V="J1.1 " + (f"Q1.{p['E']}" if pnp else "R1.1 R2.1"),
        GND="J1.2 " + ("R1.1 R2.1" if pnp else f"Q1.{p['E']}"),
        BASE=f"R1.2 Q1.{p['B']}", OUT=f"R2.2 Q1.{p['C']}",
    ))
    assert simulation.reading("Q1").state == "saturated" and not simulation.findings
    assert "generic-transistor" not in simulation.models["Q1"].notes


def test_a_uf4007_drops_more_than_a_1n4007() -> None:
    """Vishay's typical curve at 25 C: about 0.7 V at 20 mA and 1.0 at 200."""
    for ohms, drop in (("420", 0.75), ("40", 0.93)):
        simulation = run(circuit(
            [stock("J1", "power-header-2", "9V"), stock("D1", "uf4007"), part("R1", ohms, R)],
            P9V="J1.1 D1.2", MID="D1.1 R1.1", GND="J1.2 R1.2"))
        assert simulation.reading("D1").volts == pytest.approx(drop, abs=0.03)
        assert "generic-diode" not in simulation.models["D1"].notes


def test_an_lm2940_holds_five_volts_from_six() -> None:
    p = pins_of("lm2940-5")

    def out(supply: str) -> Simulation:
        return run(circuit(
            [stock("J1", "power-header-2", supply), stock("U1", "lm2940-5"), part("R1", "50", R)],
            **{f"P{supply}": f"J1.1 U1.{p['IN']}", "GND": f"J1.2 U1.{p['GND']} R1.2", "OUT": f"U1.{p['OUT']} R1.1"}))

    assert volts(out("6V"), "OUT") == pytest.approx(5.0, abs=0.05)
    assert volts(out("5V"), "OUT") == pytest.approx(4.5, abs=0.1)
    assert "over-voltage" in codes(out("30V"))


def _flasher(id_: str, base: str = "47k", supply: str = "5V") -> PerfDocument:
    """Two transistors that switch each other off in turn, both halves alike."""
    p = pins_of(id_)
    parts, nets = [stock("J1", "power-header-2", supply)], {f"P{supply}": "J1.1", "GND": "J1.2"}
    for k, other in ((1, 2), (2, 1)):
        parts += [stock(f"Q{k}", id_), stock(f"D{k}", "led-5mm", "red"), part(f"R{k}", "470", R),
                  part(f"R{k + 2}", base, R), part(f"C{k}", "10uF", CAN)]
        nets[f"P{supply}"] += f" R{k}.1 R{k + 2}.1"
        nets["GND"] += f" Q{k}.{p['E']}"
        nets[f"LED{k}"] = f"R{k}.2 D{k}.1"
        nets[f"OUT{k}"] = f"D{k}.2 Q{k}.{p['C']} C{k}.1"
        nets[f"B{k}"] = f"R{k + 2}.2 Q{k}.{p['B']} C{other}.2"
    return circuit(parts, **nets)


@pytest.mark.parametrize(("id_", "base", "supply"), [
    ("bc547", "47k", "5V"), ("2n3904", "47k", "9V"), ("s8050", "10k", "5V"), ("c945", "100k", "5V"),
])
def test_a_flasher_of_two_equal_halves_flashes(id_: str, base: str, supply: str) -> None:
    """Two transistors alike to the last digit stood on their edge for good, both LEDs lit."""
    simulation = run(_flasher(id_, base, supply), 4.0, window=4.0)
    first, second = (rises(simulation, f"OUT{k}", 1.0) for k in (1, 2))
    assert len(first) >= 3 and len(second) >= 2 and not simulation.findings
    # By turns: one of the other between any two of the first.
    assert all(sum(a < at < b for at in second) == 1 for a, b in pairwise(first))


@pytest.mark.parametrize("right", [True, False])
def test_a_diode_across_a_coil_the_wrong_way_round_is_the_one_that_is_named(right: bool) -> None:
    q, plus, minus = pins_of("bc337"), *(("1", "2") if right else ("2", "1"))
    simulation = run(circuit(
        [stock("J1", "power-header-2", "5V"), stock("Q1", "bc337"), stock("D1", "1n4007"),
         stock("K1", "srd-05vdc-sl-c"), stock("SW1", "tact-6x6"), part("R1", "1k", R), part("R2", "10k", R)],
        P5V=f"J1.1 K1.2 D1.{plus} SW1.1", PRESS="SW1.2 R1.1 R2.1", B=f"R1.2 Q1.{q['B']}",
        COIL=f"Q1.{q['C']} K1.5 D1.{minus}", GND=f"J1.2 Q1.{q['E']} R2.2"), 0.1)
    assert not simulation.findings
    for pressed in (1.0, 0.0):
        simulation.set_control("SW1", pressed)
        assert simulation.advance(simulation.time + 0.5)
    found = [(f.code, f.ref, f.pin) for f in simulation.findings]
    assert found[:1] == ([] if right else [("coil-diode-backwards", "D1", "K1")])


def test_a_zener_the_wrong_way_round_is_told() -> None:
    def shunt(plus: str, minus: str, supply: str = "9V") -> Simulation:
        return run(circuit(
            [stock("J1", "power-header-2", supply), stock("D1", "1n4733a"), part("R1", "470", R), part("R2", "2.2k", R)],
            **{f"P{supply}": "J1.1 R1.1", "OUT": f"R1.2 D1.{plus} R2.1", "GND": f"J1.2 D1.{minus} R2.2"}))

    assert not shunt("1", "2").findings
    wrong = shunt("2", "1")
    assert codes(wrong) == {"zener-backwards"} and volts(wrong, "OUT") < 1.0


def test_two_zeners_back_to_back_are_the_right_way_round() -> None:
    simulation = run(circuit(
        [stock("J1", "power-header-2", "12V"), stock("D1", "1n4733a"), stock("D2", "1n4733a"), part("R1", "470", R)],
        P12V="J1.1 R1.1", OUT="R1.2 D1.1", MID="D1.2 D2.2", GND="J1.2 D2.1"))
    assert volts(simulation, "OUT") == pytest.approx(6.0, abs=0.3)
    assert not simulation.findings


@pytest.mark.parametrize(("id_", "ohms", "told"), [
    ("bc547", "0", True), ("bc547", "1k", False), ("bc557", "0", True), ("tip120", "0", True), ("tip120", "1k", False),
])
def test_a_base_with_no_resistor_is_told_before_the_heat_it_makes(id_: str, ohms: str, told: bool) -> None:
    p, pnp = pins_of(id_), BY_ID[id_].symbol == "pnp"
    simulation = run(circuit(
        [stock("J1", "power-header-2", "5V"), stock("Q1", id_), part("R1", ohms, R), part("R2", "220", R)],
        P5V="J1.1 " + (f"Q1.{p['E']}" if pnp else "R1.1 R2.1"),
        GND="J1.2 " + ("R1.1 R2.1" if pnp else f"Q1.{p['E']}"),
        BASE=f"R1.2 Q1.{p['B']}", OUT=f"R2.2 Q1.{p['C']}"))
    assert [f.code for f in simulation.findings][:1] == (["base-over-current"] if told else [])


@pytest.mark.parametrize(("extra", "told"), [
    ("", True), ("R9.1", False), ("Q1.B", True), ("U2.B", False),
])
def test_an_output_that_only_pulls_down_wants_something_to_bring_it_up(extra: str, told: bool) -> None:
    """An LM393 with an LED from its output to ground: the LED never lights, whatever it says."""
    q, u = pins_of("bc547"), pins_of("tl431")
    parts = [stock("J1", "power-header-2", "5V"), stock("U1", "lm393"), part("R1", "10k", R), part("R2", "10k", R),
             part("R3", "22k", R), part("R4", "10k", R), part("R5", "470", R), stock("D1", "led-5mm", "red")]
    nets = {"P5V": "J1.1 U1.8 R1.1 R3.1", "GND": "J1.2 U1.4 R2.2 R4.2 D1.2", "LOW": "R1.2 R2.1 U1.3",
            "HIGH": "R3.2 R4.1 U1.2", "OUT": "U1.1 R5.1", "LED": "R5.2 D1.1"}
    if extra == "R9.1":
        parts.append(part("R9", "1k", R))
        nets["OUT"] += " R9.1"
        nets["P5V"] += " R9.2"
    elif extra == "Q1.B":
        # Its base leads to ground as well.
        parts.append(stock("Q1", "bc547"))
        nets["OUT"] += f" Q1.{q['B']}"
        nets["GND"] += f" Q1.{q['E']}"
        nets["P5V"] += f" Q1.{q['C']}"
    elif extra == "U2.B":
        # A part that may well have a resistor of its own is not judged.
        parts.append(stock("U2", "tl431"))
        nets["OUT"] += f" U2.{u['K']}"
        nets["GND"] += f" U2.{u['A']} U2.{u['REF']}"
    simulation = run(circuit(parts, **nets), 0.2)
    assert ("output-needs-pull-up" in codes(simulation)) is told


def test_a_hall_switch_with_no_resistor_up_is_told() -> None:
    p = pins_of("a3144")
    nets = {"P5V": f"J1.1 U1.{p['VCC']}", "GND": f"J1.2 U1.{p['GND']} D1.2", "OUT": f"U1.{p['OUT']} R1.1", "LED": "R1.2 D1.1"}
    parts = [stock("J1", "power-header-2", "5V"), stock("U1", "a3144"), part("R1", "470", R), stock("D1", "led-5mm", "red")]
    assert codes(run(circuit(parts, **nets), 0.2)) == {"output-needs-pull-up"}
    # From the supply down into it, as it is meant to be.
    nets = {"P5V": f"J1.1 U1.{p['VCC']} D1.1", "GND": f"J1.2 U1.{p['GND']}", "OUT": f"U1.{p['OUT']} R1.1", "LED": "R1.2 D1.2"}
    assert not run(circuit(parts, **nets), 0.2).findings


@pytest.mark.parametrize(("change", "told"), [
    ({}, False),
    ({"DIS": "R1.2 R2.1"}, True),
    # The one-resistor timer that its own output fills and empties leaves pin 7 alone.
    ({"DIS": "R1.2", "T": "U1.2 U1.6 R2.2 C1.1", "O": "U1.3 R3.1 R2.1"}, False),
])
def test_a_555_with_nothing_on_its_discharge_pin_is_told(change: dict[str, str], told: bool) -> None:
    nets = {"P9V": "J1.1 U1.8 U1.4 R1.1", "DIS": "U1.7 R1.2 R2.1", "T": "U1.2 U1.6 R2.2 C1.1", "O": "U1.3 R3.1",
            "LED": "R3.2 D1.1", "GND": "J1.2 U1.1 C1.2 D1.2", **change}
    simulation = run(circuit(
        [stock("J1", "power-header-2", "9V"), stock("U1", "ne555"), stock("D1", "led-5mm", "red"),
         part("R1", "10k", R), part("R2", "10k", R), part("R3", "470", R), part("C1", "1uF", CAN)], **nets), 0.2)
    found = [(f.ref, f.pin) for f in simulation.findings if f.code == "timer-never-empties"]
    assert found == ([("U1", "7 (DIS)")] if told else [])
    assert (len(rises(simulation, "O", 3.0)) > 2) is not told


@pytest.mark.parametrize(("id_", "leg"), [("lm317t", "ADJ"), ("ld1117v33", "GND"), ("mcp1700-3302", "GND")])
def test_a_regulator_wired_like_a_7805_is_told_which_leg_the_supply_is_on(id_: str, leg: str) -> None:
    """Their legs are ADJ or GND, OUT and IN from the left, or GND, IN and OUT, and a 7805's IN, GND and OUT."""
    simulation = run(circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", id_), part("R1", "1k", R)],
        P5V="J1.1 U1.1", GND="J1.2 U1.2 R1.2", OUT="U1.3 R1.1"), 0.2)
    assert [(f.ref, f.pin) for f in simulation.findings if f.code == "regulator-legs"] == [("U1", leg)]
    right = pins_of(id_)
    good = run(circuit(
        [stock("J1", "power-header-2", "5V"), stock("U1", id_), part("R1", "1k", R)],
        P5V=f"J1.1 U1.{right['IN']}", GND=f"J1.2 U1.{right[leg]} R1.2", OUT=f"U1.{right['OUT']} R1.1"), 0.2)
    assert "regulator-legs" not in codes(good)


@pytest.mark.parametrize(("supply", "told"), [("3V", False), ("6V", False), ("9V", True)])
def test_a_small_motor_on_a_9_v_battery_is_told(supply: str, told: bool) -> None:
    simulation = run(circuit([stock("J1", "power-header-2", supply), stock("M1", "dc-motor-130")],
                             **{f"P{supply}": "J1.1 M1.1", "GND": "J1.2 M1.2"}), 0.5)
    assert ("over-voltage" in codes(simulation)) is told
