"""A leg nobody has wired on a part whose others are (src/perfboard_studio/openlegs.py)."""

from __future__ import annotations

import dataclasses

import pytest

from perfboard_studio.catalog import catalog_part
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import create_document_id_generator, create_standard_registry
from perfboard_studio.erc import run_erc
from perfboard_studio.model import NetNode, PerfDocument
from perfboard_studio.openlegs import open_legs
from perfboard_studio.quickfix import suggest_quick_fixes

from .test_pinload import wired
from .test_simulation import CAN, LOOKUP, R, circuit, part, pins_of, stock

N = pins_of("arduino-nano")
NANO = stock("U1", "arduino-nano")


def told(doc: PerfDocument) -> list[tuple[str, str, str]]:
    return [(one.kind, one.ref, one.name) for one in open_legs(doc, LOOKUP)]


def without(doc: PerfDocument, ref: str, pin: str) -> PerfDocument:
    """The circuit with one leg off its net."""
    return dataclasses.replace(doc, nets=tuple(
        dataclasses.replace(net, nodes=tuple(node for node in net.nodes if node != NetNode(ref, pin))) for net in doc.nets))


def lamp() -> PerfDocument:
    q = pins_of("bc547")
    return circuit(
        [NANO, stock("J1", "power-header-2", "5V"), stock("D1", "led-5mm"), stock("SW1", "tact-6x6"), stock("Q1", "bc547"),
         stock("RV1", "rv09-pot"), part("R1", "330", R), part("R2", "1k", R), part("C1", "10uF", CAN)],
        P5V=f"J1.1 U1.{N['+5V']} R1.1 RV1.1 C1.1", GND=f"J1.2 U1.{N['GND']} Q1.{q['E']} RV1.3 SW1.2 C1.2",
        LED="R1.2 D1.1", LOW=f"D1.2 Q1.{q['C']}", BASE=f"R2.2 Q1.{q['B']}", D5=f"U1.{N['D5']} R2.1", D2=f"U1.{N['D2']} SW1.1",
        A0=f"U1.{N['A0']} RV1.2")


def test_a_circuit_with_every_leg_wired_is_let_be() -> None:
    assert not told(lamp()) and not run_erc(lamp(), LOOKUP)


@pytest.mark.parametrize(("ref", "pin", "kind", "name"), [
    ("C1", "1", "leg", "+"), ("C1", "2", "leg", "-"), ("SW1", "2", "leg", "B"), ("J1", "2", "leg", "-"),
    ("RV1", "1", "end", "1"), ("RV1", "3", "end", "3"), ("Q1", pins_of("bc547")["E"], "transistor", "E"),
])
def test_one_leg_off_is_told_by_its_name(ref: str, pin: str, kind: str, name: str) -> None:
    doc = without(lamp(), ref, pin)
    assert told(doc) == [(kind, ref, name)]
    (found,) = [one for one in run_erc(doc, LOOKUP) if one.rule == "leg-open"]
    assert found.refs == (ref,) and found.pins == (NetNode(ref, pin),)


@pytest.mark.parametrize(("ref", "pin"), [
    ("C1", "2"), ("SW1", "2"), ("J1", "2"), ("RV1", "1"), ("RV1", "3"), ("Q1", pins_of("bc547")["E"]),
    ("R1", "2"), ("Q1", pins_of("bc547")["B"])])
def test_the_wire_that_is_missing_is_put_back_in_one_step(ref: str, pin: str) -> None:
    doc = without(lamp(), ref, pin)
    (fix,) = suggest_quick_fixes(doc, LOOKUP, group="erc", rule="leg-open", refs=(ref,))
    bus = CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert {net.name: set(net.nodes) for net in bus.document.nets} == {net.name: set(net.nodes) for net in lamp().nets}


@pytest.mark.parametrize(("ref", "pin"), [("C1", "1"), ("R1", "1")])
def test_nothing_is_guessed_for_a_leg_that_may_go_anywhere(ref: str, pin: str) -> None:
    assert not suggest_quick_fixes(without(lamp(), ref, pin), LOOKUP, group="erc", rule="leg-open", refs=(ref,))


def test_a_knob_turned_from_a_supply_is_not_joined_to_ground() -> None:
    """Its wiper is on the supply: with an end on ground, one end of its turn is a short circuit."""
    doc = without(lamp(), "RV1", "3")
    doc = dataclasses.replace(doc, nets=tuple(
        dataclasses.replace(net, name="+9V", net_class="power") if net.name == "A0" else net for net in doc.nets))
    assert ("end", "RV1", "3") in told(doc)
    assert not suggest_quick_fixes(doc, LOOKUP, group="erc", rule="leg-open", refs=("RV1",))


def test_a_leg_alone_on_its_net_is_told_once() -> None:
    doc = circuit([NANO, stock("D1", "led-5mm"), stock("J1", "power-header-2", "5V")],
                  P5V=f"J1.1 U1.{N['+5V']}", GND=f"J1.2 U1.{N['GND']} D1.2", LONE="D1.1")
    assert not told(doc)
    assert [one.rule for one in run_erc(doc, LOOKUP) if "D1" in one.refs] == ["single-pin-net"]


@pytest.mark.parametrize("id_", ["adafruit-bh1750", "ssd1306-i2c-gnd-vcc", "lcd-1602-i2c", "ds3231-rtc", "adafruit-ina219", "gy-521"])
def test_a_module_with_a_wire_missing_is_told_which(id_: str) -> None:
    u = pins_of(id_)
    vcc = u.get("VCC") or u["VIN"]
    doc = circuit([NANO, stock("J1", "power-header-2", "5V"), stock("U2", id_)],
                  P5V=f"J1.1 U1.{N['+5V']} U2.{vcc}", GND=f"J1.2 U1.{N['GND']} U2.{u['GND']}",
                  SDA=f"U1.{N['A4']} U2.{u['SDA']}", SCL=f"U1.{N['A5']} U2.{u['SCL']}")
    assert not told(doc)
    for name in ("SDA", "SCL"):
        nets = tuple(net for net in doc.nets if net.name != name)
        assert told(dataclasses.replace(doc, nets=nets)) == [("bus", "U2", name)]
    for pin in (vcc, u["GND"]):
        (found,) = [one for one in run_erc(without(doc, "U2", pin), LOOKUP) if one.rule == "supply-unconnected"]
        assert found.pins == (NetNode("U2", pin),)


def test_a_knob_used_as_a_resistor_and_a_plain_header_have_a_pin_to_spare() -> None:
    doc = circuit([stock("J1", "power-header-2", "5V"), stock("RV1", "rv09-pot"), part("R1", "330", R), stock("D1", "led-5mm"),
                   part("J2", "", "hdr-1x2")],
                  P5V="J1.1 RV1.1", MID="RV1.2 R1.1 J2.1", LED="R1.2 D1.1", GND="J1.2 D1.2")
    assert not told(doc)


def test_a_player_nobody_tells_what_to_play_is_told() -> None:
    p = pins_of("dfplayer-mini")
    nets = {"P5V": f"J1.1 U1.{N['+5V']} U2.{p['VCC']}", "GND": f"J1.2 U1.{N['GND']} U2.{p['GND']} SW1.2",
            "TX": f"U1.{N['D10']} U2.{p['TX']}"}
    parts = [NANO, stock("J1", "power-header-2", "5V"), stock("U2", "dfplayer-mini"), stock("SW1", "tact-6x6")]
    assert ("told", "U2", "RX") in told(circuit(parts, **nets))
    assert not told(circuit(parts, **nets, PLAY=f"SW1.1 U2.{p['IO1']}"))


#: One end off, and what the one-step fix joins it to: the rule, the part, the fix and the lead.
MENDED = {
    "a resistor whose far end came off": (
        {"U1": "arduino-nano", "R1": "r 330", "D1": "led-5mm"},
        {"RED": ("signal", "U1.D3"), "LED": ("signal", "R1.2 D1.A"), "GND": ("ground", "U1.GND D1.K")},
        "leg-open", "R1", "join-loose-ends", ("RED", "R1.1")),
    "the pin that wire came off": (
        {"U1": "arduino-nano", "U2": "hc-sr04"},
        {"+5V": ("power", "U1.+5V U2.VCC"), "GND": ("ground", "U1.GND U2.GND"), "TRIG": ("signal", "U1.D3 U2.TRIG"),
         "ECHO": ("signal", "U1.D4")}, "single-pin-net", "ECHO", "join-loose-ends", ("ECHO", "U2.ECHO")),
    "the banded end of a motor's diode": (
        {"U1": "arduino-nano", "M1": "dc-motor-130", "Q1": "irlz44n", "D1": "1n4007"},
        {"+5V": ("power", "U1.+5V M1.1"), "LOW": ("signal", "M1.2 Q1.D D1.A"), "D3": ("signal", "U1.D3 Q1.G"),
         "GND": ("ground", "U1.GND Q1.S")}, "leg-open", "D1", "leg-to-supply", ("+5V", "D1.K")),
    "a battery's plus": (
        {"BT1": "battery-9v-clip", "U1": "7805", "D1": "led-5mm", "R1": "r 1k"},
        {"+9V": ("power", "U1.IN"), "+5V": ("power", "U1.OUT R1.1"), "L": ("signal", "R1.2 D1.A"),
         "GND": ("ground", "BT1.- U1.GND D1.K")}, "leg-open", "BT1", "leg-to-supply", ("+9V", "BT1.+")),
    "a button above its pull-down": (
        {"U1": "arduino-nano", "SW1": "tact-6x6", "R1": "r 10k", "U2": "dht22", "R2": "r 10k"},
        {"+5V": ("power", "U1.+5V U2.VDD"), "BTN": ("signal", "U1.D3 SW1.1 R1.1"), "DATA": ("signal", "U1.D4 U2.DATA"),
         "GND": ("ground", "U1.GND R1.2 U2.GND")}, "leg-open", "SW1", "leg-to-supply", ("+5V", "SW1.2")),
}


@pytest.mark.parametrize("case", MENDED)
def test_an_end_that_came_off_goes_back_where_it_was(case: str) -> None:
    parts, nets, rule, about, fix_id, (net_name, lead) = MENDED[case]
    bus = wired(parts, nets)
    net_id = next((net.id for net in bus.document.nets if net.name == about), None)
    fixes = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule=rule, refs=() if net_id else (about,), net_id=net_id)
    assert fixes[0].id == fix_id
    assert bus.dispatch(fixes[0].command_type, fixes[0].payload).ok
    ref, name = lead.split(".")
    pins = [] if parts[ref].startswith("r ") else [number for number, called in catalog_part(parts[ref]).pin_names if called == name]
    net = next(net for net in bus.document.nets if net.name == net_name)
    assert {(node.component_ref, node.pin) for node in net.nodes} & {(ref, pin) for pin in pins or [name]}


@pytest.mark.parametrize(("parts", "nets", "ref"), [
    # On ground it would sound for ever: it is a transistor that has to switch it.
    ({"U1": "arduino-nano", "BZ1": "buzzer-active-12mm", "R1": "r 1k", "R2": "r 1k"},
     {"+5V": ("power", "U1.+5V BZ1.+ R1.1 R2.1"), "GND": ("ground", "U1.GND")}, "BZ1"),
    # Two loose wires and one leg: which of them it was is not known.
    ({"U1": "arduino-nano", "R1": "r 330", "D1": "led-5mm"},
     {"A": ("signal", "U1.D3"), "B": ("signal", "U1.D4"), "LED": ("signal", "R1.2 D1.A"), "GND": ("ground", "U1.GND D1.K")}, "R1"),
])
def test_what_could_go_to_two_places_is_not_joined(parts: dict[str, str], nets: dict[str, tuple[str, str]], ref: str) -> None:
    assert not suggest_quick_fixes(wired(parts, nets).document, LOOKUP, group="erc", rule="leg-open", refs=(ref,))


def test_a_battery_with_a_lead_off_is_not_given_a_second_one() -> None:
    parts, nets, *_rest = MENDED["a battery's plus"]
    doc = wired(parts, nets).document
    for one in run_erc(doc, LOOKUP):
        fixes = suggest_quick_fixes(doc, LOOKUP, group="erc", rule=one.rule, refs=one.refs, net_id=next(iter(one.net_ids), None))
        assert "bring-power-in" not in [fix.id for fix in fixes]
