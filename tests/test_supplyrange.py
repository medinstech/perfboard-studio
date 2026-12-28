"""A part on a supply it does not run on is told of, and moved to one that it does (``supplyrange``)."""

from __future__ import annotations

import dataclasses

import pytest

from perfboard_studio.catalog import CATALOG
from perfboard_studio.commands import UpdatePartPayload
from perfboard_studio.erc import run_erc
from perfboard_studio.model import supply_kind
from perfboard_studio.powerup import NOT_POWERED
from perfboard_studio.quickfix import suggest_quick_fixes
from perfboard_studio.siglevel import MOTOR_SUPPLY
from perfboard_studio.supplyrange import _ENDS_AT, _INLETS, SUPPLY_V, WAYS_IN, net_volts, off_range

from .test_pinload import wired
from .test_powerup import LOOKUP

NANO, NINE = {"U1": "arduino-nano"}, {"U1": "arduino-nano", "BT1": "battery-9v-clip"}
#: What is wrong: the part, whether it is too much, the volts, and where the one step puts it.
OFF = {
    "9 V on a Nano's 5 V pin": (
        NINE, {"+9V": ("power", "BT1.+ U1.+5V"), "GND": ("ground", "BT1.- U1.GND")}, "U1", True, 9.0, "VIN"),
    # What the battery gives counts, and not what somebody called the net.
    "9 V on a net called +5V": (
        NINE, {"+5V": ("power", "BT1.+ U1.+5V"), "GND": ("ground", "BT1.- U1.GND")}, "U1", True, 9.0, None),
    # A connector says what comes in by its value, as a battery does.
    "9 V from a header on a Nano's 5 V pin": (
        NANO | {"J1": "power-header-2"}, {"VCC": ("power", "J1.+ U1.+5V"), "GND": ("ground", "J1.- U1.GND")},
        "U1", True, 9.0, "VIN"),
    "a servo on 3.3 V": (
        NANO | {"J1": "servo-header"},
        {"3V3": ("power", "U1.3V3 J1.+"), "GND": ("ground", "U1.GND J1.-")}, "J1", False, 3.3, "+5V"),
    "a distance sensor on an ESP32's 3.3 V": (
        {"U1": "esp32-devkitc", "J1": "hc-sr04"},
        {"3V3": ("power", "U1.3V3 J1.VCC"), "GND": ("ground", "U1.GND J1.GND")}, "J1", False, 3.3, "5V"),
    "a radio on 5 V": (
        NANO | {"J1": "nrf24l01"},
        {"+5V": ("power", "U1.+5V J1.VCC"), "GND": ("ground", "U1.GND J1.GND")}, "J1", True, 5.0, "3V3"),
    "a sensor on the battery": (
        NINE | {"J1": "dht11"},
        {"+9V": ("power", "BT1.+ U1.VIN J1.VDD"), "GND": ("ground", "BT1.- U1.GND J1.GND")}, "J1", True, 9.0, "+5V"),
    "a regulator that has too little": (
        NANO | {"U2": "7805"}, {"+5V": ("power", "U1.+5V U2.IN"), "GND": ("ground", "U1.GND U2.GND")}, "U2", False, 5.0, None),
    "a motor's supply on 5 V": (
        NANO | {"U2": "pololu-a4988"},
        {"+5V": ("power", "U1.+5V U2.VDD U2.VMOT"), "GND": ("ground", "U1.GND U2.GND")}, "U2", False, 5.0, None),
}


@pytest.mark.parametrize("case", OFF)
def test_a_supply_a_part_does_not_run_on_is_told_and_changed(case: str) -> None:
    parts, nets, ref, over, volts, to = OFF[case]
    bus = wired(parts, nets)
    for part in bus.document.parts:
        if part.value == "DC IN":
            assert bus.dispatch("part.update", UpdatePartPayload(id=part.id, value="9V")).ok
    (off,) = off_range(bus.document, LOOKUP)
    assert (off.ref, off.over, off.volts) == (ref, over, volts)
    rule = "supply-too-high" if over else "supply-too-low"
    (told,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule.startswith("supply-too")]
    assert told.rule == rule and told.refs == (ref,)
    fixes = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule=rule, refs=(ref,))
    assert len(fixes) == (to is not None)
    for fix in fixes:
        done = bus.dispatch(fix.command_type, fix.payload)
        assert done.ok, done
        assert not off_range(bus.document, LOOKUP)
        assert not [one for one in run_erc(bus.document, LOOKUP) if one.severity == "error"]
        at = {name for net in bus.document.nets if net.net_class == "power" for node in net.nodes
              for part in CATALOG if part.id == parts.get(node.component_ref)
              for number, name in part.pin_names or () if number == node.pin} | {net.name for net in bus.document.nets}
        assert to in at


RIGHT = {
    "9 V at VIN": (NINE, {"+9V": ("power", "BT1.+ U1.VIN"), "GND": ("ground", "BT1.- U1.GND")}),
    "a motion sensor on 9 V": (
        NINE | {"J1": "hc-sr501"}, {"+9V": ("power", "BT1.+ U1.VIN J1.VCC"), "GND": ("ground", "BT1.- U1.GND J1.GND")}),
    # An ESP32 board starts from one lithium cell more often than not.
    "a cell at VIN": ({"U1": "esp32-devkit-v1", "BT1": "battery-lipo"},
                      {"VBAT": ("power", "BT1.+ U1.VIN"), "GND": ("ground", "BT1.- U1.GND")}),
    # Nobody says what a jack of no voltage gives.
    "a jack that does not say": ({"U1": "arduino-nano", "J1": "dc-jack-panel"},
                                 {"V+": ("power", "J1.+ U1.+5V"), "GND": ("ground", "J1.- U1.GND")}),
}


@pytest.mark.parametrize("case", RIGHT)
def test_a_supply_a_part_runs_on_is_not_told_of(case: str) -> None:
    assert not off_range(wired(*RIGHT[case]).document, LOOKUP)


def test_a_connector_named_after_its_load_brings_nothing() -> None:
    bus = wired(NANO | {"J1": "power-header-2"}, {"VCC": ("power", "J1.+ U1.+5V"), "GND": ("ground", "J1.- U1.GND")})
    header = next(part for part in bus.document.parts if part.ref == "J1")
    for value, said in (("12V fan", None), ("12V", 12.0), ("DC IN 12 V", 12.0), ("DC IN", None)):
        assert bus.dispatch("part.update", UpdatePartPayload(id=header.id, value=value)).ok
        assert net_volts(bus.document, LOOKUP, bus.document.nets[0]) == said, value


def test_what_somebody_said_a_net_carries_comes_first() -> None:
    doc = wired(NINE, {"+5V": ("power", "BT1.+ U1.+5V"), "GND": ("ground", "BT1.- U1.GND")}).document
    net = doc.nets[0]
    assert net_volts(doc, LOOKUP, net) == 9.0
    assert net_volts(doc, LOOKUP, dataclasses.replace(net, voltage_v=5.0)) == 5.0


def test_every_range_is_held_to_a_pin() -> None:
    """A part with a range and no pin found for it would be told of nothing."""
    by_id = {part.id: part for part in CATALOG}
    assert set(SUPPLY_V) | set(_ENDS_AT) | set(WAYS_IN) <= set(by_id)
    assert not set(SUPPLY_V) & set(_ENDS_AT) and not (set(SUPPLY_V) | set(_ENDS_AT)) & NOT_POWERED
    for id_ in (*SUPPLY_V, *_ENDS_AT):
        roles = dict(by_id[id_].pin_roles or ())
        pins = [name.upper() for number, name in by_id[id_].pin_names or ()
                if (roles.get(number) == "power" if roles else name.upper() in _INLETS)]
        motor = MOTOR_SUPPLY.get(id_, ("",))[0]
        assert [name for name in pins if name != motor] or motor, id_
        if not roles:
            assert all(supply_kind(name) in ("positive", None) for name in pins), id_
