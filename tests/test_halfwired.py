"""Circuits that are one wire or one small part short (src/perfboard_studio/halfwired.py)."""

from __future__ import annotations

import pytest

from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import create_document_id_generator, create_standard_registry
from perfboard_studio.erc import run_erc
from perfboard_studio.model import PerfDocument
from perfboard_studio.quickfix import suggest_quick_fixes
from perfboard_studio.simulation import Simulation

from .test_simulation import CAN, LOOKUP, R, circuit, part, pins_of, stock, volts

_RULES = ("regulator-no-capacitor", "regulator-legs", "timer-legs", "sensor-no-divider", "crystal-no-capacitors", "too-many-servos")
J5, J12 = stock("J1", "power-header-2", "5V"), stock("J1", "power-header-2", "12V")
N = pins_of("arduino-nano")


def told(doc: PerfDocument) -> list[tuple[str, tuple[str, ...]]]:
    return [(found.rule, found.refs) for found in run_erc(doc, LOOKUP) if found.rule in _RULES]


def mended(doc: PerfDocument) -> PerfDocument:
    found = next(one for one in run_erc(doc, LOOKUP) if one.rule in _RULES)
    (fix,) = suggest_quick_fixes(doc, LOOKUP, group="erc", rule=found.rule, refs=found.refs)
    bus = CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))
    assert bus.dispatch(fix.command_type, fix.payload).ok
    return bus.document


def regulated(id_: str, *, swapped: bool, supply: str = "12V", held: str = "100uF") -> PerfDocument:
    u = pins_of(id_)
    first, last = ("OUT", "IN") if swapped else ("IN", "OUT")
    parts = [stock("J1", "power-header-2", supply), stock("U1", id_), part("R1", "1k", R)]
    kept = [part("C1", held, CAN)] if held else []
    return circuit(parts + kept, **{
        f"P{supply}": f"J1.1 U1.{u[first]}", "GND": f"J1.2 U1.{u['GND']} R1.2" + " C1.2" * len(kept),
        "MADE": f"U1.{u[last]} R1.1" + " C1.1" * len(kept)})


@pytest.mark.parametrize(("id_", "least", "short"), [("ld1117v33", "10", "1uF"), ("lm2940-5", "22", "10uF"), ("mcp1700-3302", "1", "100nF")])
def test_a_low_dropout_regulator_gets_the_capacitor_it_is_steady_with(id_: str, least: str, short: str) -> None:
    for held in ("", short):
        doc = regulated(id_, swapped=False, supply="5V", held=held)
        (found,) = [one for one in run_erc(doc, LOOKUP) if one.rule in _RULES]
        assert found.message == f"U1 needs at least {least} µF from its OUT to ground: without it the voltage it makes is not steady."
        assert not told(mended(doc))
    # As much as it asks for, more, or a value nobody can read; and no regulator that is steady without.
    for held in (f"{least}uF", f"{least} µF", "470uF", "big"):
        assert not told(regulated(id_, swapped=False, supply="5V", held=held)), held
    assert not told(regulated("7805", swapped=False, held=""))


def test_a_regulator_nobody_has_wired_through_is_not_told_yet() -> None:
    u = pins_of("ld1117v33")
    for nets in ({"P5V": f"J1.1 U1.{u['IN']}", "GND": f"J1.2 U1.{u['GND']}"},
                 {"GND": f"J1.2 U1.{u['GND']} R1.2", "MADE": f"U1.{u['OUT']} R1.1"}):
        assert not told(circuit([J5, stock("U1", "ld1117v33"), part("R1", "1k", R)], **nets))


@pytest.mark.parametrize("id_", ["7805", "78l05", "ld1117v33", "lm2940-5"])
def test_a_supply_on_a_regulators_output_is_moved_to_its_input(id_: str) -> None:
    doc = regulated(id_, swapped=True)
    assert told(doc) == [("regulator-legs", ("U1",))] and not told(regulated(id_, swapped=False))
    right = mended(doc)
    assert not told(right)
    simulation = Simulation(right, LOOKUP)
    assert simulation.advance(0.1) and 3.2 < volts(simulation, "MADE") < 5.1


def test_a_regulator_beside_the_supply_it_makes_is_let_be() -> None:
    """5 V on a 7805's output with its input not wired yet: the net may have been named for what it makes."""
    assert not told(regulated("7805", swapped=True, supply="5V"))


def test_an_lm317_wired_like_a_7805_is_told() -> None:
    u = pins_of("lm317t")
    doc = circuit([J12, stock("U1", "lm317t"), part("R1", "1k", R)], P12V=f"J1.1 U1.{u['ADJ']}",
                  GND=f"J1.2 U1.{u['OUT']} R1.2", MADE=f"U1.{u['IN']} R1.1")
    assert told(doc) == [("regulator-legs", ("U1",))]


def timer(id_: str = "ne555", *, without: tuple[str, ...] = (), dis: str = "TOP") -> PerfDocument:
    t = pins_of(id_)
    nets = {"P5V": f"J1.1 U1.{t.get('VCC') or t['VDD']} U1.{t['RESET']} R1.1", "GND": f"J1.2 U1.{t['GND']} C1.2 D1.2",
            "OUT": f"U1.{t['OUT']} R3.1", "LOAD": "R3.2 D1.1", "TOP": "R1.2 R2.1", "T": "R2.2 C1.1"}
    if "THR" not in without:
        nets["T"] += f" U1.{t['THR']}"
    if "TRIG" not in without:
        nets["T"] += f" U1.{t['TRIG']}"
    if "DIS" not in without:
        nets[dis] += f" U1.{t['DIS']}"
    return circuit([J5, stock("U1", id_), part("R1", "10k", R), part("R2", "47k", R), part("R3", "470", R),
                    part("C1", "10uF", CAN), stock("D1", "led-5mm")], **nets)


@pytest.mark.parametrize("id_", ["ne555", "tlc555"])
def test_a_timer_with_a_leg_forgotten_is_told(id_: str) -> None:
    assert not told(timer(id_)) and not told(timer(id_, dis="T"))
    messages = [run_erc(timer(id_, without=(leg,)), LOOKUP)[0].message for leg in ("DIS", "THR", "TRIG")]
    assert messages == ["U1's DIS is on nothing, so nothing empties its capacitor: its output changes once and stays so.",
                        "U1's THR is on nothing, so once started it never knows when to stop.",
                        "U1's TRIG is on nothing, so it starts by chance or never."]


def test_a_timer_that_its_own_output_fills_and_empties_needs_no_dis() -> None:
    t = pins_of("ne555")
    doc = circuit([J5, stock("U1", "ne555"), part("R1", "47k", R), part("C1", "10uF", CAN), part("R3", "1k", R)],
                  P5V=f"J1.1 U1.{t['VCC']} U1.{t['RESET']}", GND=f"J1.2 U1.{t['GND']} C1.2 R3.2",
                  OUT=f"U1.{t['OUT']} R1.1 R3.1", T=f"R1.2 C1.1 U1.{t['TRIG']} U1.{t['THR']}")
    assert not told(doc)


def light(*, pin: str = "A0", other: str | None = None, side: str = "P5V", id_: str = "gl5528") -> PerfDocument:
    nets = {"P5V": f"J1.1 U1.{N['+5V']}", "GND": f"J1.2 U1.{N['GND']}", "LIGHT": f"U1.{N[pin]} R1.2"}
    nets[side] += " R1.1"
    parts = [J5, stock("U1", "arduino-nano"), stock("R1", id_)]
    if other:
        parts.append(part("R2", "10k", R))
        nets["LIGHT"] += " R2.1"
        nets[other] += " R2.2"
    return circuit(parts, **nets)


@pytest.mark.parametrize(("side", "other"), [("P5V", "GND"), ("GND", "P5V")])
@pytest.mark.parametrize("id_", ["gl5528", "ntc-mf52"])
def test_a_sensor_that_is_a_resistor_gets_its_other_half(side: str, other: str, id_: str) -> None:
    doc = light(side=side, id_=id_)
    assert told(doc) == [("sensor-no-divider", ("R1", "U1"))] and not told(light(side=side, other=other, id_=id_))
    right = mended(doc)
    assert not told(right)
    simulation = Simulation(right, LOOKUP)
    assert simulation.advance(0.1) and 0.3 < volts(simulation, "LIGHT") < 4.7


def bare(*, caps: bool) -> PerfDocument:
    u = pins_of("atmega328p")
    nets = {"P5V": f"J1.1 U1.{u['VCC']} U1.{u['AVCC']}", "GND": "J1.2 U1.8 U1.22", "X1": "U1.9 Y1.1", "X2": "U1.10 Y1.2"}
    parts = [J5, stock("U1", "atmega328p"), stock("Y1", "crystal-hc49us")]
    if caps:
        parts += [part("C1", "22pF", "c-disc-p2"), part("C2", "22pF", "c-disc-p2")]
        nets["X1"] += " C1.1"
        nets["X2"] += " C2.1"
        nets["GND"] += " C1.2 C2.2"
    return circuit(parts, **nets)


def test_a_chips_crystal_gets_its_two_capacitors() -> None:
    assert told(bare(caps=False)) == [("crystal-no-capacitors", ("Y1",))] and not told(bare(caps=True))
    right = mended(bare(caps=False))
    assert not told(right)
    new = {"C1", "C2"}
    held = {net.name: {node.component_ref for node in net.nodes} & new for net in right.nets}
    assert held["X1"] | held["X2"] == new and len(held["X1"]) == len(held["X2"]) == 1 and held["GND"] == new


def servos(count: int, *, own: bool = False) -> PerfDocument:
    each = range(1, count + 1)
    nets = {"P5V": f"U1.{N['+5V']} " + " ".join(f"M{k}.2" for k in each) + (" J1.1" if own else ""),
            "GND": f"U1.{N['GND']} " + " ".join(f"M{k}.3" for k in each) + (" J1.2" if own else "")}
    nets |= {f"S{k}": f"U1.{N[f'D{k + 4}']} M{k}.1" for k in each}
    return circuit([stock("U1", "arduino-nano"), *(stock(f"M{k}", "servo-header") for k in each), *([J5] if own else [])], **nets)


def test_three_servos_on_a_controllers_own_5_v_are_told() -> None:
    assert told(servos(3)) == [("too-many-servos", ("M1", "M2", "M3", "U1"))]
    assert not told(servos(2)) and not told(servos(4, own=True))
