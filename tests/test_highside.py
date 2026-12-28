"""A PNP or a P-channel MOSFET its controller cannot switch off (src/perfboard_studio/highside.py)."""

from __future__ import annotations

import dataclasses

import pytest

from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import create_document_id_generator, create_standard_registry
from perfboard_studio.erc import run_erc
from perfboard_studio.highside import stay_on
from perfboard_studio.model import PerfDocument
from perfboard_studio.quickfix import suggest_quick_fixes
from perfboard_studio.simchip import Program
from perfboard_studio.simulation import Simulation

from .test_simulation import LOOKUP, R, circuit, part, pins_of, stock, volts

_ENDS = {"2n2907a": ("E", "B", "C"), "bd140": ("E", "B", "C"), "irf9540n": ("S", "G", "D")}


def high_side(
    id_: str, *, supply: str = "12V", chip: str = "arduino-nano", pin: str = "D13", resistor: bool = True, up: bool = False,
) -> PerfDocument:
    """The transistor between a supply and a lamp's worth of resistor, and a controller's pin on it."""
    q, u = pins_of(id_), pins_of(chip)
    top, control, bottom = (f"Q1.{q[name]}" for name in _ENDS[id_])
    nets = {f"P{supply}": f"J1.1 {top}", "GND": f"J1.2 U1.{u['GND']} R2.2", "OUT": f"{bottom} R2.1"}
    parts = [stock("U1", chip), stock("J1", "power-header-2", supply), stock("Q1", id_), part("R2", "1k", R)]
    if resistor:
        parts.append(part("R1", "4.7k", R))
        nets |= {"LAMP": f"U1.{u[pin]} R1.1", "BASE": f"R1.2 {control}"}
    else:
        nets["LAMP"] = f"U1.{u[pin]} {control}"
    if chip == "arduino-nano" and supply != "5V":
        nets[f"P{supply}"] += f" U1.{u['VIN']}"
    if up:
        parts.append(part("R3", "10k", R))
        nets[f"P{supply}"] += " R3.1"
        nets["BASE" if resistor else "LAMP"] += " R3.2"
    return circuit(parts, **nets)


def told(doc: PerfDocument) -> list[str]:
    return [found.message for found in run_erc(doc, LOOKUP) if found.rule == "stays-on"]


def lit(doc: PerfDocument) -> list[bool]:
    """Whether the load is on, all through a program that switches D13 every half second."""
    simulation = Simulation(doc, LOOKUP, programs={"U1": Program.blink("blink", (5,), 16_000_000)})
    seen = []
    for k in range(1, 25):
        assert simulation.advance(k * 0.1), simulation.error
        seen.append(volts(simulation, "OUT") > 5)
    return seen


@pytest.mark.parametrize("id_", _ENDS)
def test_12_v_is_not_switched_off_by_a_pin_of_5(id_: str) -> None:
    lead = _ENDS[id_][0]
    assert told(high_side(id_, resistor=True)) == told(high_side(id_, up=True)) == [
        f"Q1 stays on whatever the program does: its {lead} is on 12 V, and D13 of U1 goes up to 5 V only, "
        "which does not switch it off."]
    # From the 5 V the pin itself has, it does.
    assert not told(high_side(id_, supply="5V"))


def test_5_v_is_not_switched_off_by_a_pin_of_3_3_where_the_transistor_is_a_pnp() -> None:
    assert told(high_side("2n2907a", supply="5V", chip="esp32-devkitc", pin="IO23"))
    # A P-channel MOSFET with legs wants two volts before it is on, and 1.7 are left.
    assert not told(high_side("irf9540n", supply="5V", chip="esp32-devkitc", pin="IO23"))
    assert told(high_side("irf9540n", supply="9V", chip="esp32-devkitc", pin="IO23"))


@pytest.mark.parametrize("up", [False, True])
@pytest.mark.parametrize("id_", _ENDS)
def test_one_click_puts_a_small_npn_between_and_the_program_switches_the_load(id_: str, up: bool) -> None:
    doc = high_side(id_, resistor=id_ != "irf9540n", up=up)
    assert all(lit(doc)[2:])
    (fix,) = suggest_quick_fixes(doc, LOOKUP, group="erc", rule="stays-on", refs=("Q1", "U1"))
    assert fix.label_key == "Add a Driver Transistor"
    bus = CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert not stay_on(bus.document, LOOKUP)
    assert not [one for one in run_erc(bus.document, LOOKUP) if one.severity in ("error", "warning")]
    # The pin keeps its net's name, which is its name in the program.
    assert any(net.name == "LAMP" and any(node.component_ref == "U1" for node in net.nodes) for net in bus.document.nets)
    assert len(bus.document.parts) + len(bus.document.components) == len(doc.parts) + len(doc.components) + (2 if up else 3)
    seen = lit(bus.document)
    assert True in seen and False in seen
    assert bus.undo() is not None and bus.document == doc


def test_what_a_battery_gives_is_known_where_its_net_does_not_say() -> None:
    doc = high_side("irf9540n", supply="9V")
    nets = tuple(dataclasses.replace(net, name="V+", net_class="power") if net.net_class == "power" else net for net in doc.nets)
    assert "on 9 V" in told(dataclasses.replace(doc, nets=nets))[0]


def test_a_pnp_with_no_resistor_is_not_joined_to_another_transistor() -> None:
    doc = high_side("2n2907a", resistor=False)
    assert told(doc) and not suggest_quick_fixes(doc, LOOKUP, group="erc", rule="stays-on", refs=("Q1", "U1"))
