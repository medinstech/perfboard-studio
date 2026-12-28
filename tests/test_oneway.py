"""Outputs that only pull down, and LEDs that ask for more volts than there are (src/perfboard_studio/oneway.py)."""

from __future__ import annotations

import pytest

from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import create_document_id_generator, create_standard_registry
from perfboard_studio.erc import run_erc
from perfboard_studio.model import PerfDocument
from perfboard_studio.quickfix import suggest_quick_fixes
from perfboard_studio.simulation import Simulation

from .test_simulation import LOOKUP, R, circuit, part, pins_of, stock, volts

_RULES = ("only-pulls-down", "wrong-display", "led-stays-dark")
J5, J12 = stock("J1", "power-header-2", "5V"), stock("J1", "power-header-2", "12V")


def told(doc: PerfDocument) -> list[tuple[str, tuple[str, ...]]]:
    return [(found.rule, found.refs) for found in run_erc(doc, LOOKUP) if found.rule in _RULES]


def mended(doc: PerfDocument) -> PerfDocument:
    found = next(one for one in run_erc(doc, LOOKUP) if one.rule == "only-pulls-down")
    (fix,) = suggest_quick_fixes(doc, LOOKUP, group="erc", rule=found.rule, refs=found.refs)
    bus = CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))
    assert bus.dispatch(fix.command_type, fix.payload).ok
    return bus.document


def hall(*, led: str = "down", up: bool = False, controller: bool = False) -> PerfDocument:
    """A Hall sensor and an LED from its output to ground, or from the supply to it."""
    h = pins_of("a3144")
    parts = [J5, stock("U1", "a3144"), part("R1", "1k", R), stock("D1", "led-5mm")]
    nets = {"P5V": f"J1.1 U1.{h['VCC']}", "GND": f"J1.2 U1.{h['GND']}", "OUT": f"U1.{h['OUT']}"}
    if led == "down":
        nets["OUT"] += " R1.1"
        nets["LIT"] = "R1.2 D1.1"
        nets["GND"] += " D1.2"
    else:
        nets["P5V"] += " R1.1"
        nets["LIT"] = "R1.2 D1.1"
        nets["OUT"] += " D1.2"
    if up:
        parts.append(part("R2", "10k", R))
        nets["P5V"] += " R2.1"
        nets["OUT"] += " R2.2"
    if controller:
        n = pins_of("arduino-nano")
        parts.append(stock("U2", "arduino-nano"))
        nets["P5V"] += f" U2.{n['+5V']}"
        nets["GND"] += f" U2.{n['GND']}"
        nets["OUT"] += f" U2.{n['D2']}"
    return circuit(parts, **nets)


def test_an_led_from_a_hall_sensor_to_ground_gets_nothing() -> None:
    assert told(hall()) == [("only-pulls-down", ("D1", "U1"))]


def test_nothing_is_said_where_something_else_brings_the_wire_up() -> None:
    assert not told(hall(led="up")) and not told(hall(up=True)) and not told(hall(controller=True))


def comparator(*, up: bool = False) -> PerfDocument:
    """An LM393 whose output is to switch an NPN on."""
    c, q = pins_of("lm393"), pins_of("2n3904")
    parts = [J5, stock("U1", "lm393"), stock("Q1", "2n3904"), stock("D1", "led-5mm"),
             *(part(ref, value, R) for ref, value in (("R1", "4.7k"), ("R2", "330"), ("R3", "10k"), ("R4", "10k")))]
    nets = {"P5V": f"J1.1 U1.{c['VCC']} R2.1 R3.1", "GND": f"J1.2 U1.{c['GND']} Q1.{q['E']} R4.2 U1.{c['IN1-']}",
            "MID": f"R3.2 R4.1 U1.{c['IN1+']}", "OUT": f"U1.{c['OUT1']} R1.1", "BASE": f"R1.2 Q1.{q['B']}",
            "LIT": "R2.2 D1.1", "LOW": f"D1.2 Q1.{q['C']}"}
    if up:
        parts.append(part("R5", "10k", R))
        nets["P5V"] += " R5.1"
        nets["OUT"] += " R5.2"
    return circuit(parts, **nets)


def test_a_comparator_does_not_switch_a_transistor_on_by_itself_and_a_resistor_mends_it() -> None:
    doc = comparator()
    assert told(doc) == [("only-pulls-down", ("Q1", "U1"))]
    right = mended(doc)
    assert not told(right) and not told(comparator(up=True))
    for one, lit in ((doc, False), (right, True)):
        simulation = Simulation(one, LOOKUP)
        assert simulation.advance(0.1), simulation.error
        assert (volts(simulation, "LOW") < 1) is lit


def driver(*, far: str) -> PerfDocument:
    """A relay on an ULN2003, whose other end is on ``far``."""
    u, n = pins_of("uln2003a"), pins_of("arduino-nano")
    nets = {"P12V": f"J1.1 U1.{n['VIN']} U2.{u['COM']}", "GND": f"J1.2 U1.{n['GND']} U2.{u['GND']}",
            "D5": f"U1.{n['D5']} U2.{u['IN1']}", "COIL": f"U2.{u['OUT1']} K1.2"}
    nets[far] += " K1.5"
    return circuit([J12, stock("U1", "arduino-nano"), stock("U2", "uln2003a"), stock("K1", "srd-12vdc-sl-c")], **nets)


def test_a_relay_from_an_uln2003_to_ground_is_moved_to_the_supply() -> None:
    doc = driver(far="GND")
    assert told(doc) == [("only-pulls-down", ("K1", "U2"))]
    right = mended(doc)
    assert not told(right) and not told(driver(far="P12V"))
    assert {(node.component_ref, node.pin) for net in right.nets if net.name == "+12V" for node in net.nodes} >= {("K1", "5")}


@pytest.mark.parametrize(("chip", "display", "right"), [
    ("cd4511", "sc56-11", True), ("cd4511", "sa56-11", False), ("74ls47", "sa56-11", True), ("74ls47", "sc56-11", False),
    ("cd4026", "sc56-11", True), ("cd4026", "sa56-11", False),
])
def test_a_segment_driver_and_its_display_are_of_one_kind(chip: str, display: str, right: bool) -> None:
    u, d = pins_of(chip), pins_of(display)
    plus, minus = ("VCC", "GND") if chip == "74ls47" else ("VDD", "VSS")
    parts, nets = [J5, stock("U1", chip), stock("D1", display)], {"P5V": f"J1.1 U1.{u[plus]}", "GND": f"J1.2 U1.{u[minus]}"}
    for k, segment in enumerate("abcdefg", 1):
        parts.append(part(f"R{k}", "330", R))
        nets |= {f"S{k}": f"U1.{u[segment]} R{k}.1", f"T{k}": f"R{k}.2 D1.{d[segment]}"}
    assert told(circuit(parts, **nets)) == ([] if right else [("wrong-display", ("D1", "U1"))])


def row(*colours: str, supply: str = "5V") -> PerfDocument:
    parts = [stock("J1", "power-header-2", supply), part("R1", "100", R)]
    nets = {f"P{supply}": "J1.1 R1.1", "A1": "R1.2 D1.1"}
    for k, colour in enumerate(colours, 1):
        parts.append(stock(f"D{k}", "led-5mm", colour))
        nets["GND" if k == len(colours) else f"A{k + 1}"] = f"D{k}.2 " + ("J1.2" if k == len(colours) else f"D{k + 1}.1")
    return circuit(parts, **nets)


def test_a_row_of_leds_that_its_supply_does_not_light_is_told_once() -> None:
    assert told(row("white", "white", "white")) == [("led-stays-dark", ("D1", "D2", "D3"))]
    assert not told(row("white", "white", "white", supply="12V")) and not told(row("red", "red"))
    assert told(row("blue", "blue", supply="5V")) == [("led-stays-dark", ("D1", "D2"))]


def test_a_blue_led_on_3_3_v_is_let_be() -> None:
    """It is dimmer there, and people do it all day."""
    assert not told(row("blue", supply="3.3V")) and not told(row("white", supply="3.3V"))
