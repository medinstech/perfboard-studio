"""Two on one wire that do not agree, or more on it than it takes, told of and parted (``clashes``)."""

from __future__ import annotations

import pytest

from perfboard_studio.catalog import catalog_part
from perfboard_studio.clashes import _ALSO_DRIVE, clashes
from perfboard_studio.erc import run_erc
from perfboard_studio.quickfix import suggest_quick_fixes
from perfboard_studio.siglevel import RISES

from .test_pinload import wired
from .test_powerup import LOOKUP

S, P, G = "signal", "power", "ground"
NANO, ESP = {"U1": "arduino-nano"}, {"U1": "esp32-devkitc"}
LED = {"D1": "led-5mm", "R1": "r 330"}
#: What is wired, the rule that tells of it, and the one step that puts it right, or none.
CLASHING = {
    "two sensors on one pin": (
        NANO | {"J1": "hc-sr501", "J2": "hc-sr501"},
        {"+5V": (P, "U1.+5V J1.VCC J2.VCC"), "GND": (G, "U1.GND J1.GND J2.GND"), "D": (S, "U1.D3 J1.OUT J2.OUT")},
        "outputs-joined", "another-pin"),
    "two pins of one controller": (
        NANO | LED, {"D": (S, "U1.D3 U1.D4 R1.1"), "L": (S, "R1.2 D1.A"), "GND": (G, "U1.GND D1.K")}, "outputs-joined", None),
    "a board's two voltages": (NANO, {"+5V": (P, "U1.+5V U1.3V3")}, "supplies-joined", "take-pin-off"),
    "a pin on the supply": (NANO, {"+5V": (P, "U1.+5V U1.D3")}, "pin-on-supply", "take-pin-off"),
    "a pin on ground": (NANO, {"GND": (G, "U1.GND U1.D3")}, "pin-on-supply", "take-pin-off"),
    "a knob from 5 V to an ESP32": (
        ESP | {"RV1": "rv09-pot"}, {"A": (S, "U1.IO34 RV1.W"), "5V": (P, "U1.5V RV1.1"), "GND": (G, "U1.GND RV1.3")},
        "too-high-for-pin", "power-from-3v3"),
    "a button from 5 V to an ESP32": (
        ESP | {"SW1": "push-button-panel", "R1": "r 10k"},
        {"D": (S, "U1.IO4 SW1.A R1.1"), "5V": (P, "U1.5V SW1.B"), "GND": (G, "U1.GND R1.2")},
        "too-high-for-pin", "power-from-3v3"),
    "a servo on a battery of its own": (
        NANO | {"J1": "servo-header", "BT1": "battery-aa-holder", "D1": "led-5mm", "R1": "r 330"},
        {"S": (S, "U1.D9 J1.PWM"), "V+": (P, "BT1.+ J1.+"), "GND2": (G, "BT1.- J1.-"), "GND": (G, "U1.GND D1.K"),
         "A": (S, "U1.D3 R1.1"), "B": (S, "R1.2 D1.A")}, "grounds-apart", "join-grounds"),
    # As it is drawn: the battery comes second, and its - makes a net of no name.
    "a servo on a battery nobody named the - of": (
        NANO | {"J1": "servo-header", "BT1": "battery-aa-holder", "SW1": "push-button-panel"},
        {"S": (S, "U1.D9 J1.PWM"), "V+": (P, "BT1.+ J1.+"), "N3": (S, "BT1.- J1.-"), "GND": (G, "U1.GND SW1.B"),
         "A": (S, "U1.D3 SW1.A")}, "grounds-apart", "join-grounds"),
    "a MOSFET on the motor's ground": (
        NANO | {"Q1": "irlz44n", "M1": "dc-motor-130", "BT1": "battery-9v-clip", "D1": "led-5mm", "R1": "r 330", "D2": "1n4007"},
        {"GT": (S, "U1.D5 Q1.G"), "+9V": (P, "BT1.+ M1.1 D2.K"), "D": (S, "M1.2 Q1.D D2.A"), "GND2": (G, "BT1.- Q1.S"),
         "GND": (G, "U1.GND D1.K"), "A": (S, "U1.D3 R1.1"), "B": (S, "R1.2 D1.A")}, "grounds-apart", "join-grounds"),
    "ten ohms before an LED": (
        NANO | {"D1": "led-5mm", "R1": "r 10"}, {"D": (S, "U1.D3 R1.1"), "L": (S, "R1.2 D1.A"), "GND": (G, "U1.GND D1.K")},
        "led-too-bright", "bigger-resistor"),
    "33k before an LED, for 330 ohms": (
        NANO | {"D1": "led-5mm", "R1": "r 33k"}, {"D": (S, "U1.D3 R1.1"), "L": (S, "R1.2 D1.A"), "GND": (G, "U1.GND D1.K")},
        "led-too-dim", "smaller-resistor"),
    "an LED's resistor for 5 V on 9 V": (
        NANO | {"D1": "led-5mm", "R1": "r 150", "BT1": "battery-9v-clip"},
        {"+9V": (P, "BT1.+ U1.VIN D1.A"), "L": (S, "R1.1 D1.K"), "GND": (G, "U1.GND BT1.- R1.2")},
        "led-too-bright", "bigger-resistor"),
}


@pytest.mark.parametrize("case", CLASHING)
def test_two_that_clash_are_told_of_and_parted(case: str) -> None:
    parts, nets, rule, fix_id = CLASHING[case]
    bus = wired(parts, nets)
    assert len(clashes(bus.document, LOOKUP)) == 1
    (told,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == rule]
    fixes = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule=rule, refs=told.refs)
    assert [fix.id for fix in fixes] == ([fix_id] if fix_id else [])
    for fix in fixes:
        done = bus.dispatch(fix.command_type, fix.payload)
        assert done.ok, done
        assert not clashes(bus.document, LOOKUP)
        assert not [one for one in run_erc(bus.document, LOOKUP) if one.severity == "error"]


def test_the_step_is_for_the_net_that_is_told_of() -> None:
    """One controller with two pins on its supply and one on ground: each finding's own are taken off."""
    bus = wired(NANO, {"+5V": (P, "U1.+5V U1.D3 U1.D4"), "GND": (G, "U1.GND U1.D5")})
    told = next(one for one in run_erc(bus.document, LOOKUP) if one.rule == "pin-on-supply" and "GND" in one.message)
    (fix,) = suggest_quick_fixes(
        bus.document, LOOKUP, group="erc", rule="pin-on-supply", refs=told.refs, net_id=told.net_ids[0])
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert {one.net.name for one in clashes(bus.document, LOOKUP)} == {"+5V"}
    left = next(one for one in run_erc(bus.document, LOOKUP) if one.rule == "pin-on-supply")
    (fix,) = suggest_quick_fixes(
        bus.document, LOOKUP, group="erc", rule="pin-on-supply", refs=left.refs, net_id=left.net_ids[0])
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert not clashes(bus.document, LOOKUP)


FINE = {
    # A relay's contacts are a circuit of their own, and may well have a ground of their own.
    "a lamp behind a relay module": (
        NANO | {"J1": "relay-module-1ch", "BT1": "battery-9v-clip", "D1": "led-5mm", "R1": "r 1k"},
        {"+5V": (P, "U1.+5V J1.VCC"), "GND": (G, "U1.GND J1.GND"), "IN": (S, "U1.D3 J1.IN"), "+9V": (P, "BT1.+ R1.1"),
         "A": (S, "R1.2 D1.A"), "GND2": (G, "BT1.- D1.K")}),
    "two cells in series": (
        NANO | {"J1": "servo-header", "BT1": "battery-lipo", "BT2": "battery-lipo"},
        {"S": (S, "U1.D9 J1.PWM"), "V+": (P, "BT1.+ J1.+"), "N3": (S, "BT1.- BT2.+"), "GND": (G, "U1.GND J1.- BT2.-")}),
    # Its PB10 is one of those its maker lets 5 V onto.
    "a knob between 5 V and ground on an STM32's 5 V pin": (
        {"U1": "blue-pill", "RV1": "rv09-pot"},
        {"5V": (P, "U1.5V RV1.3"), "GND": (G, "U1.GND RV1.1"), "K": (S, "U1.PB10 RV1.2")}),
    "two grounds joined by a resistor of none": (
        NANO | {"J1": "servo-header", "R1": "r 0"},
        {"S": (S, "U1.D9 J1.PWM"), "GND2": (G, "J1.- R1.1"), "GND": (G, "U1.GND R1.2")}),
    "a pin that looks at the supply": (NANO, {"+5V": (P, "U1.+5V U1.A0")}),
    "330 ohms before an LED": (NANO | LED, {"D": (S, "U1.D3 R1.1"), "L": (S, "R1.2 D1.A"), "GND": (G, "U1.GND D1.K")}),
    "220 ohms from a pin of 3.3 V": (
        ESP | {"D1": "led-5mm", "R1": "r 220"}, {"D": (S, "U1.IO4 R1.1"), "L": (S, "R1.2 D1.A"), "GND": (G, "U1.GND D1.K")}),
    "a knob on an ESP32's own volts": (
        ESP | {"RV1": "rv09-pot"}, {"A": (S, "U1.IO34 RV1.W"), "3V3": (P, "U1.3V3 RV1.1"), "GND": (G, "U1.GND RV1.3")}),
    "a knob from 5 V to a Nano": (
        NANO | {"RV1": "rv09-pot"}, {"A": (S, "U1.A0 RV1.W"), "+5V": (P, "U1.+5V RV1.1"), "GND": (G, "U1.GND RV1.3")}),
    # Each lets go of MISO while the other is asked.
    "two on one SPI": (
        NANO | {"J1": "max6675-module", "J2": "max6675-module"}, {"MISO": (S, "U1.D12 J1.SO J2.SO")}),
    # Hall switches only pull down: either says so.
    "two that only pull down": (NANO | {"U2": "a3144", "U3": "a3144"}, {"D": (S, "U1.D3 U2.OUT U3.OUT")}),
}


@pytest.mark.parametrize("case", FINE)
def test_what_agrees_is_not_told_of(case: str) -> None:
    assert not clashes(wired(*FINE[case]).document, LOOKUP)


def test_every_output_named_is_on_its_part() -> None:
    for id_, names in {**RISES, **_ALSO_DRIVE}.items():
        part = catalog_part(id_)
        assert part is not None and set(names) <= {name.upper() for _number, name in part.pin_names or ()}, id_
