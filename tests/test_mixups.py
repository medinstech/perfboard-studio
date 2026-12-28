"""Leads that are the wrong way round, told of from what is at their other ends, and turned (``mixups``)."""

from __future__ import annotations

import pytest

from perfboard_studio.catalog import CATALOG, catalog_part
from perfboard_studio.erc import run_erc
from perfboard_studio.mixups import COUNTERPART, mixups
from perfboard_studio.quickfix import suggest_quick_fixes

from .test_pinload import wired
from .test_powerup import LOOKUP

S, P, G = "signal", "power", "ground"
NANO, ESP = {"U1": "arduino-nano"}, {"U1": "esp32-devkitc"}
SWITCHED = {"B": (S, "U1.D3 R1.1"), "BB": (S, "R1.2 Q1.B"), "+5V": (P, "U1.+5V R2.1"), "L": (S, "R2.2 D1.A")}
LAMP = NANO | {"Q1": "bc547", "D1": "led-5mm", "R1": "r 1k", "R2": "r 330"}
CARD = {"+5V": (P, "U1.+5V J1.VCC"), "GND": (G, "U1.GND J1.GND"), "SCK": (S, "U1.D13 J1.SCK"), "CS": (S, "U1.D10 J1.CS")}
RADIO = {"5V": (P, "U1.5V J1.VCC"), "GND": (G, "U1.GND J1.GND")}
#: What is wired, the rule that tells of it, the part, and the one step that puts it right, or none.
WRONG = {
    "a transistor upside down": (
        LAMP, SWITCHED | {"K": (S, "D1.K Q1.E"), "GND": (G, "U1.GND Q1.C")}, "transistor-reversed", "Q1", "swap-leads"),
    "a MOSFET upside down": (
        NANO | {"Q1": "irlz44n", "D1": "led-5mm", "R2": "r 330"},
        {"GT": (S, "U1.D3 Q1.G"), "+5V": (P, "U1.+5V R2.1"), "L": (S, "R2.2 D1.A"), "K": (S, "D1.K Q1.S"),
         "GND": (G, "U1.GND Q1.D")}, "transistor-reversed", "Q1", "swap-leads"),
    "a transistor with its load on its base": (
        LAMP, SWITCHED | {"BB": (S, "R1.2 Q1.C"), "K": (S, "D1.K Q1.B")}, "transistor-reversed", "Q1", "swap-leads"),
    "a transistor with its base on ground": (
        LAMP, SWITCHED | {"BB": (S, "R1.2 Q1.E"), "GND": (G, "U1.GND Q1.B")}, "transistor-reversed", "Q1", "swap-leads"),
    "a MOSFET with a motor on its gate": (
        NANO | {"Q1": "irlz44n", "M1": "dc-motor-130"},
        {"D3": (S, "U1.D3 Q1.D"), "+5V": (P, "U1.+5V M1.1"), "L": (S, "M1.2 Q1.G"), "GND": (G, "U1.GND Q1.S")},
        "transistor-reversed", "Q1", "swap-leads"),
    "an LED from a pin to ground, turned": (
        NANO | {"D1": "led-5mm", "R1": "r 330"},
        {"A": (S, "U1.D3 R1.1"), "B": (S, "R1.2 D1.K"), "GND": (G, "U1.GND D1.A")}, "polarity-reversed", "D1", "flip-polarity"),
    "an LED from the supply to a pin, turned": (
        NANO | {"D1": "led-5mm", "R1": "r 330"},
        {"A": (P, "U1.+5V R1.1"), "B": (S, "R1.2 D1.K"), "D3": (S, "U1.D3 D1.A")}, "polarity-reversed", "D1", "flip-polarity"),
    "a serial pair straight across": (
        ESP | {"J1": "hc-05"}, RADIO | {"A": (S, "U1.TX J1.TXD"), "B": (S, "U1.RX J1.RXD")}, "wires-not-crossed", "J1", "swap-leads"),
    "one serial wire on its like": (
        ESP | {"J1": "hc-05"}, RADIO | {"A": (S, "U1.TX J1.TXD")}, "wires-not-crossed", "J1", None),
    "a sensor's supply and its data": (
        NANO | {"U2": "dht22"}, {"+5V": (P, "U1.+5V U2.DATA"), "D2": (S, "U1.D2 U2.VDD"), "GND": (G, "U1.GND U2.GND")},
        "supply-on-wrong-net", "U2", "swap-leads"),
    "a sensor's supply and its data, on a wire that took the pin's name": (
        NANO | {"U2": "dht22"}, {"+5V": (P, "U1.+5V U2.DATA"), "VDD": (P, "U1.D2 U2.VDD"), "GND": (G, "U1.GND U2.GND")},
        "supply-on-wrong-net", "U2", "swap-leads"),
    "a servo's ground and its signal": (
        NANO | {"J1": "servo-header"}, {"+5V": (P, "U1.+5V J1.+"), "D9": (S, "U1.D9 J1.-"), "GND": (G, "U1.GND J1.PWM")},
        "supply-on-wrong-net", "J1", "swap-leads"),
    "a radio fed over the divider of its RX": (
        NANO | {"J1": "hc-05", "R1": "r 1k", "R2": "r 2k"},
        {"+5V": (P, "U1.+5V J1.RXD"), "A": (S, "U1.D3 R1.1"), "B": (S, "R1.2 R2.1 J1.VCC"), "GND": (G, "U1.GND J1.GND R2.2")},
        "supply-on-wrong-net", "J1", "swap-leads"),
    "a card's two data wires": (
        NANO | {"J1": "micro-sd-module"}, CARD | {"A": (S, "U1.D12 J1.MOSI"), "B": (S, "U1.D11 J1.MISO")},
        "wires-not-crossed", "J1", "swap-leads"),
    "a button from the supply to ground": (
        NANO | {"SW1": "push-button-panel"}, {"+5V": (P, "U1.+5V SW1.A"), "GND": (G, "U1.GND SW1.B")}, "supply-shorted", "SW1", None),
    "a knob's middle on the supply": (
        NANO | {"RV1": "rv09-pot"}, {"A0": (S, "U1.A0 RV1.1"), "+5V": (P, "U1.+5V RV1.W"), "GND": (G, "U1.GND RV1.3")},
        "supply-shorted", "RV1", None),
}


@pytest.mark.parametrize("case", WRONG)
def test_leads_the_wrong_way_round_are_told_of_and_turned(case: str) -> None:
    parts, nets, rule, ref, fix_id = WRONG[case]
    bus = wired(parts, nets)
    assert [one.ref for one in mixups(bus.document, LOOKUP)] == [ref]
    (told,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == rule]
    assert told.refs[0] == ref
    fixes = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule=rule, refs=told.refs)
    assert [fix.id for fix in fixes] == ([fix_id] if fix_id else [])
    for fix in fixes:
        done = bus.dispatch(fix.command_type, fix.payload)
        assert done.ok, done
        assert not mixups(bus.document, LOOKUP)
        assert rule not in {one.rule for one in run_erc(bus.document, LOOKUP)}


RIGHT = {
    "a transistor on the supply's side": (
        LAMP, {"B": (S, "U1.D3 R1.1"), "BB": (S, "R1.2 Q1.B"), "+5V": (P, "U1.+5V Q1.C"), "E": (S, "Q1.E R2.1"),
               "L": (S, "R2.2 D1.A"), "GND": (G, "U1.GND D1.K")}),
    "an LED a pin pulls down": (
        NANO | {"D1": "led-5mm", "R1": "r 330"}, {"A": (P, "U1.+5V R1.1"), "B": (S, "R1.2 D1.A"), "D3": (S, "U1.D3 D1.K")}),
    # Two pins, either of which can be the high one.
    "an LED between two pins": (
        NANO | {"D1": "led-5mm", "R1": "r 330"}, {"A": (S, "U1.D3 R1.1"), "B": (S, "R1.2 D1.K"), "D4": (S, "U1.D4 D1.A")}),
    "a sensor that a pin feeds": (
        NANO | {"U2": "dht22"}, {"VDD": (P, "U1.D2 U2.VDD"), "D3": (S, "U1.D3 U2.DATA"), "GND": (G, "U1.GND U2.GND")}),
    "a sensor that a pin feeds, with its data on the same wire": (
        NANO | {"U2": "dht22"}, {"VDD": (P, "U1.D2 U2.VDD U2.DATA"), "GND": (G, "U1.GND U2.GND")}),
    # A coil's diode, whose other end has slipped onto a pin: it is no lamp.
    "a diode from a pin to the supply": (
        NANO | {"D1": "1n4007"}, {"+5V": (P, "U1.+5V D1.K"), "D3": (S, "U1.D3 D1.A")}),
    "a serial pair crossed": (ESP | {"J1": "hc-05"}, RADIO | {"A": (S, "U1.TX J1.RXD"), "B": (S, "U1.RX J1.TXD")}),
    "a serial pair on pins a program names": (
        NANO | {"J1": "hc-05"}, {"A": (S, "U1.D3 J1.RXD"), "B": (S, "U1.D2 J1.TXD")}),
    # An ESP32 takes its SPI's pins from the program.
    "a card on an ESP32's pins the other way": (
        ESP | {"J1": "micro-sd-module"}, {"A": (S, "U1.IO19 J1.MOSI"), "B": (S, "U1.IO23 J1.MISO")}),
    "a button to ground": (NANO | {"SW1": "push-button-panel"}, {"D3": (S, "U1.D3 SW1.A"), "GND": (G, "U1.GND SW1.B")}),
    "a switch that picks the supply or ground": (
        NANO | {"SW1": "toggle-panel"}, {"+5V": (P, "U1.+5V SW1.A"), "D3": (S, "U1.D3 SW1.COM"), "GND": (G, "U1.GND SW1.B")}),
    "a knob across the supply": (
        NANO | {"RV1": "rv09-pot"}, {"A0": (S, "U1.A0 RV1.W"), "+5V": (P, "U1.+5V RV1.1"), "GND": (G, "U1.GND RV1.3")}),
}


@pytest.mark.parametrize("case", RIGHT)
def test_leads_the_right_way_round_are_not_told_of(case: str) -> None:
    assert not mixups(wired(*RIGHT[case]).document, LOOKUP)


def test_a_ground_on_the_supply_is_not_answered_by_turning_two_other_leads() -> None:
    bus = wired(NANO | {"U2": "dht22"}, {"+5V": (P, "U1.+5V U2.DATA"), "D2": (S, "U1.D2 U2.VDD"), "3V3": (P, "U1.3V3 U2.GND")})
    told = {one.refs: one for one in run_erc(bus.document, LOOKUP) if one.rule == "supply-on-wrong-net"}
    assert set(told) == {("U2",), ("U2", "U1")}
    fixes = {refs: [fix.id for fix in suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule=one.rule, refs=refs,
                                                          net_id=one.net_ids[0])] for refs, one in told.items()}
    assert fixes == {("U2",): [], ("U2", "U1"): ["swap-leads"]}


def test_no_part_with_a_supply_and_a_ground_of_its_own_is_a_short() -> None:
    """A motion sensor reads as a switch does, and has the supply on one lead and ground on another."""
    tried = 0
    for part in CATALOG:
        roles = dict(part.pin_roles or ())
        up = next((number for number, role in roles.items() if role == "power"), None)
        down = next((number for number, role in roles.items() if role == "ground"), None)
        if up is None or down is None or part.id == "arduino-nano":
            continue
        bus = wired(NANO | {"X1": part.id}, {"+5V": (P, f"U1.+5V X1.{up}"), "GND": (G, f"U1.GND X1.{down}")})
        assert not mixups(bus.document, LOOKUP), part.id
        tried += 1
    assert tried > 60


def test_a_bare_relay_has_its_diode_on_its_coil_and_not_on_its_contacts() -> None:
    bus = wired(NANO | {"Q1": "bc547", "K1": "srd-05vdc-sl-c", "R1": "r 1k", "J1": "battery-9v-clip"}, {
        "B": (S, "U1.D3 R1.1"), "BB": (S, "R1.2 Q1.B"), "+5V": (P, "U1.+5V K1.5"), "C": (S, "Q1.C K1.2"),
        "GND": (G, "U1.GND Q1.E J1.-"), "+9V": (P, "J1.+ K1.1")})
    (told,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "coil-no-diode"]
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="coil-no-diode", refs=told.refs)
    assert bus.dispatch(fix.command_type, fix.payload).ok
    (diode,) = [part.ref for part in bus.document.parts if part.ref.startswith("D")]
    assert {net.name for net in bus.document.nets for node in net.nodes if node.component_ref == diode} == {"+5V", "C"}
    assert not {"coil-no-diode", "polarity-reversed"} & {one.rule for one in run_erc(bus.document, LOOKUP)}


#: The + and the - of one part changed over, or its two ends: the rule, the part and the fix.
TURNED = {
    "a BC557 for a BC547": (LAMP | {"Q1": "bc557"}, SWITCHED | {"K": (S, "D1.K Q1.C"), "GND": (G, "U1.GND Q1.E")},
                           "transistor-wrong-kind", "Q1", "other-kind"),
    "a P-MOSFET on the ground's side": (
        NANO | {"Q1": "irf9540n", "M1": "fan-5v"},
        {"D3": (S, "U1.D3 Q1.G"), "+5V": (P, "U1.+5V M1.1"), "L": (S, "M1.2 Q1.D"), "GND": (G, "U1.GND Q1.S")},
        "transistor-wrong-kind", "Q1", "other-kind"),
    "an NPN on the supply's side": (
        NANO | {"Q1": "bc547", "D1": "led-5mm", "R1": "r 1k", "R2": "r 330"},
        {"B": (S, "U1.D3 R1.1"), "BB": (S, "R1.2 Q1.B"), "+5V": (P, "U1.+5V Q1.E"), "C": (S, "Q1.C R2.1"),
         "L": (S, "R2.2 D1.A"), "GND": (G, "U1.GND D1.K")}, "transistor-wrong-kind", "Q1", "other-kind"),
    "a servo": (NANO | {"J1": "servo-header"}, {"+5V": (P, "U1.+5V J1.-"), "D9": (S, "U1.D9 J1.PWM"), "GND": (G, "U1.GND J1.+")},
                "polarity-reversed", "J1", "flip-polarity"),
    "a player with two grounds": (
        NANO | {"U2": "dfplayer-mini"}, {"+5V": (P, "U1.+5V U2.GND"), "GND": (G, "U1.GND U2.VCC U2.14")},
        "supply-on-wrong-net", "U2", "swap-leads"),
    "a buzzer a transistor switches": (
        NANO | {"BZ1": "buzzer-active-12mm", "Q1": "bc547", "R1": "r 1k"},
        {"+5V": (P, "U1.+5V BZ1.-"), "C": (S, "BZ1.+ Q1.C"), "B": (S, "R1.2 Q1.B"), "D3": (S, "U1.D3 R1.1"),
         "GND": (G, "U1.GND Q1.E")}, "polarity-reversed", "BZ1", "flip-polarity"),
    "the diode across a motor behind a resistor": (
        NANO | {"M1": "vibration-motor", "D1": "1n4007", "Q1": "irlz44n", "R1": "r 22"},
        {"+5V": (P, "U1.+5V R1.1 D1.A"), "M": (S, "R1.2 M1.1"), "L": (S, "M1.2 D1.K Q1.D"), "D3": (S, "U1.D3 Q1.G"),
         "GND": (G, "U1.GND Q1.S")}, "polarity-reversed", "D1", "flip-polarity"),
}


@pytest.mark.parametrize("case", TURNED)
def test_a_part_with_its_two_ends_changed_over_is_told_of_and_turned(case: str) -> None:
    parts, nets, rule, ref, fix_id = TURNED[case]
    bus = wired(parts, nets)
    told = [one for one in run_erc(bus.document, LOOKUP) if one.rule == rule]
    assert told and all(one.refs[0] == ref for one in told)
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule=rule, refs=told[0].refs)
    assert fix.id == fix_id
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert rule not in {one.rule for one in run_erc(bus.document, LOOKUP)}


def test_every_counterpart_is_the_other_kind_with_the_same_legs() -> None:
    other = {"npn": "pnp", "pnp": "npn", "nmos": "pmos", "pmos": "nmos"}
    for mine, its in COUNTERPART.items():
        a, b = catalog_part(mine), catalog_part(its)
        assert a is not None and b is not None and a.symbol is not None
        assert (b.symbol, b.footprint_id, b.pin_names) == (other[a.symbol], a.footprint_id, a.pin_names), (mine, its)
