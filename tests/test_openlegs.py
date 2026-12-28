"""A leg nobody has wired on a part whose others are (src/perfboard_studio/openlegs.py)."""

from __future__ import annotations

import dataclasses

import pytest

from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import create_document_id_generator, create_standard_registry
from perfboard_studio.erc import run_erc
from perfboard_studio.model import NetNode, PerfDocument
from perfboard_studio.openlegs import open_legs
from perfboard_studio.quickfix import suggest_quick_fixes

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
    ("C1", "2"), ("SW1", "2"), ("J1", "2"), ("RV1", "1"), ("RV1", "3"), ("Q1", pins_of("bc547")["E"])])
def test_the_wire_that_is_missing_is_put_back_in_one_step(ref: str, pin: str) -> None:
    doc = without(lamp(), ref, pin)
    (fix,) = suggest_quick_fixes(doc, LOOKUP, group="erc", rule="leg-open", refs=(ref,))
    bus = CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert {net.name: set(net.nodes) for net in bus.document.nets} == {net.name: set(net.nodes) for net in lamp().nets}


@pytest.mark.parametrize(("ref", "pin"), [("C1", "1"), ("R1", "1"), ("R1", "2"), ("Q1", pins_of("bc547")["B"])])
def test_nothing_is_guessed_for_a_leg_that_may_go_anywhere(ref: str, pin: str) -> None:
    assert not suggest_quick_fixes(without(lamp(), ref, pin), LOOKUP, group="erc", rule="leg-open", refs=(ref,))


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
