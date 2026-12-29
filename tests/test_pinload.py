"""What a controller's pin is asked for and cannot do (``pinload``), and the one step that puts each right."""

from __future__ import annotations

import pytest

from perfboard_studio.catalog import CATALOG, catalog_part
from perfboard_studio.command import CommandBus
from perfboard_studio.commands import AddNetPayload, AddPartPayload, ConnectPinsPayload
from perfboard_studio.erc import RULES, run_erc
from perfboard_studio.leadwiring import GIVERS
from perfboard_studio.model import NetNode
from perfboard_studio.pinload import (
    _LOW_AT_REST,
    _NOT_HIGH,
    _NOT_LOW,
    ON_ITS_MEMORY,
    READS_ONLY,
    pin_asks,
    reads_volts,
)
from perfboard_studio.quickfix import suggest_quick_fixes
from perfboard_studio.signalpin import _HEARD, READ_AS_VOLTS, TOLD
from perfboard_studio.system import circuit_parts

from .test_powerup import LOOKUP, bench

PIN_RULES = {"load-on-pin", "base-no-resistor", "pin-only-reads", "pin-floats", "pin-reads-no-volts", "pin-on-flash",
             "pin-at-start"}


def wired(parts: dict[str, str], nets: dict[str, tuple[str, str]]) -> CommandBus:
    """Parts by catalogue id, a resistor as "r 1k"; nets by name: their class, and "U1.D3 M1.1"."""
    bus = bench(*((ref, id_) for ref, id_ in parts.items() if not id_.startswith("r ")))
    for ref, id_ in parts.items():
        if id_.startswith("r "):
            assert bus.dispatch("part.add", AddPartPayload(ref=ref, footprint_id="r-axial-4", value=id_[2:])).ok
    for name, (kind, ends) in nets.items():
        nodes = []
        for ref, pin in (end.split(".") for end in ends.split()):
            part = catalog_part(parts[ref])
            numbers = [number for number, called in part.pin_names or () if called == pin] if part is not None else []
            nodes.append(NetNode(ref, numbers[0] if numbers else pin))
        assert bus.dispatch("net.add", AddNetPayload(name=name, net_class=kind, nodes=tuple(nodes))).ok, name
    return bus


def told(bus: CommandBus) -> set[tuple[str, str]]:
    return {(one.rule, one.refs[0]) for one in run_erc(bus.document, LOOKUP) if one.rule in PIN_RULES}


GND, V5, V3 = ("ground", "U1.GND"), ("power", "U1.+5V"), ("power", "U1.3V3")
LED = {"D1": "led-5mm", "R1": "r 330"}

#: What is wrong, the rule that says so, and the step that puts it right.
WRONG = {
    "a motor on two pins": ({"U1": "arduino-nano", "M1": "dc-motor-130"},
                            {"A": ("signal", "U1.D3 M1.1"), "B": ("signal", "U1.D4 M1.2")}, "load-on-pin", "M1", None),
    "a relay's coil": ({"U1": "arduino-nano", "K1": "srd-05vdc-sl-c"},
                       {"C": ("signal", "U1.D7 K1.2"), "GND": ("ground", "U1.GND K1.5"), "+5V": V5},
                       "load-on-pin", "K1", "by-a-transistor"),
    "a fan": ({"U1": "arduino-nano", "M1": "fan-5v"},
              {"C": ("signal", "U1.D7 M1.1"), "GND": ("ground", "U1.GND M1.2"), "+5V": V5},
              "load-on-pin", "M1", "by-a-transistor"),
    "a bare base": ({"U1": "arduino-nano", "Q1": "bc547", **LED},
                    {"B": ("signal", "U1.D3 Q1.B"), "GND": ("ground", "U1.GND Q1.E"), "C": ("signal", "Q1.C D1.K"),
                     "A": ("signal", "D1.A R1.1"), "+5V": ("power", "U1.+5V R1.2")},
                    "base-no-resistor", "Q1", "add-base-resistor"),
    "an LED on GPIO34": ({"U1": "esp32-devkitc", **LED},
                         {"L": ("signal", "U1.IO34 R1.1"), "A": ("signal", "R1.2 D1.A"), "GND": ("ground", "U1.GND D1.K")},
                         "pin-only-reads", "D1", "another-pin"),
    "a servo on A6": ({"U1": "arduino-nano", "J1": "servo-header"},
                      {"S": ("signal", "U1.A6 J1.PWM"), "+5V": ("power", "U1.+5V J1.+"), "GND": ("ground", "U1.GND J1.-")},
                      "pin-only-reads", "J1", "another-pin"),
    "a sensor board's data on D35": ({"U1": "esp32-devkit-v1", "J1": "gy-521"},
                                {"SDA": ("signal", "U1.D35 J1.SDA"), "SCL": ("signal", "U1.D22 J1.SCL")},
                                "pin-only-reads", "J1", "another-pin"),
    "a button on GPIO35": ({"U1": "esp32-devkitc", "SW1": "push-button-panel"},
                           {"B": ("signal", "U1.IO35 SW1.1"), "GND": ("ground", "U1.GND SW1.2")},
                           "pin-floats", "SW1", "another-pin"),
    "a button up to 5 V": ({"U1": "arduino-nano", "SW1": "push-button-panel"},
                           {"B": ("signal", "U1.D3 SW1.1"), "+5V": ("power", "U1.+5V SW1.2"), "GND": GND},
                           "pin-floats", "SW1", "add-pull-down"),
    "a button up to 5 V, and no ground yet": (
        {"U1": "arduino-nano", "SW1": "push-button-panel"},
        {"B": ("signal", "U1.D3 SW1.1"), "+5V": ("power", "U1.+5V SW1.2")}, "pin-floats", "SW1", "add-pull-down"),
    "a knob on D3": ({"U1": "arduino-nano", "RV1": "rv09-pot"},
                     {"W": ("signal", "U1.D3 RV1.W"), "+5V": ("power", "U1.+5V RV1.3"), "GND": ("ground", "U1.GND RV1.1")},
                     "pin-reads-no-volts", "RV1", "another-pin"),
    "a light sensor on GP2": ({"U1": "raspberry-pi-pico", "R1": "gl5528", "R2": "r 10k"},
                              {"L": ("signal", "U1.GP2 R1.2 R2.1"), "3V3": ("power", "U1.3V3 R1.1"), "GND": ("ground", "U1.GND R2.2")},
                              "pin-reads-no-volts", "R1", "another-pin"),
    "a sensor on the memory": ({"U1": "esp32-devkitc", "J1": "dht22"},
                               {"D": ("signal", "U1.CMD J1.DATA")}, "pin-on-flash", "J1", "another-pin"),
    "a button's pull-up on GPIO12": (
        {"U1": "esp32-devkit-v1", "SW1": "push-button-panel", "R1": "r 10k"},
        {"D": ("signal", "U1.D12 SW1.A R1.1"), "3V3": ("power", "U1.3V3 R1.2"), "GND": ("ground", "U1.GND SW1.B")},
        "pin-at-start", "R1", "another-pin"),
    "a transistor on GPIO0": (
        {"U1": "wemos-d1-mini", "Q1": "bc547", "R1": "r 1k"},
        {"D": ("signal", "U1.D3 R1.1"), "B": ("signal", "R1.2 Q1.B"), "GND": ("ground", "U1.GND Q1.E")},
        "pin-at-start", "R1", "another-pin"),
    "a motion sensor on GPIO0": (
        {"U1": "esp32-devkitc", "J1": "hc-sr501"}, {"D": ("signal", "U1.IO0 J1.OUT")}, "pin-at-start", "J1", "another-pin"),
}


@pytest.mark.parametrize("case", WRONG)
def test_what_a_pin_cannot_do_is_told_and_put_right(case: str) -> None:
    parts, nets, rule, ref, mends = WRONG[case]
    parts = {name: id_ for name, id_ in parts.items()}
    bus = wired(parts, nets)
    assert told(bus) == {(rule, ref)}
    fixes = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule=rule, refs=(ref, "U1"))
    assert [one.id for one in fixes] == ([] if mends is None else [mends])
    for fix in fixes:
        before = bus.document
        done = bus.dispatch(fix.command_type, fix.payload)
        assert done.ok, done
        assert not told(bus)
        # And nothing else is wrong that was not.
        assert {one.rule for one in run_erc(bus.document, LOOKUP)} <= {one.rule for one in run_erc(before, LOOKUP)}
        bus.undo()
        assert bus.document.nets == before.nets


def test_a_pull_down_takes_a_ground_pin_that_is_free() -> None:
    """The controller's own ground on a supply is told of itself; a pull-down cannot be hung on it."""
    nets = {"B": ("signal", "U1.D3 SW1.1"), "+5V": ("power", "U1.+5V SW1.2")}
    grounds = pins_of_the_nano("GND")
    assert len(grounds) == 2
    for taken in (1, 2):
        bus = wired({"U1": "arduino-nano", "SW1": "push-button-panel"}, nets)
        supply = next(net for net in bus.document.nets if net.name == "+5V")
        assert bus.dispatch("net.connect", ConnectPinsPayload(
            id=supply.id, nodes=tuple(NetNode("U1", pin) for pin in grounds[:taken]))).ok
        offered = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="pin-floats", refs=("SW1", "U1"))
        assert [fix.id for fix in offered if fix.id == "add-pull-down"] == ["add-pull-down"][:2 - taken]
        for fix in offered:
            result = bus.dispatch(fix.command_type, fix.payload)
            assert result.ok, result
            bus.undo()


def pins_of_the_nano(called: str) -> list[str]:
    part = catalog_part("arduino-nano")
    assert part is not None
    return [number for number, name in part.pin_names or () if name == called]


def test_a_load_moved_behind_a_transistor_keeps_its_pin() -> None:
    parts, nets, rule, ref, _ = WRONG["a relay's coil"]
    bus = wired(parts, nets)
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule=rule, refs=(ref, "U1"))
    assert bus.dispatch(fix.command_type, fix.payload).ok
    d7 = next(number for number, name in catalog_part("arduino-nano").pin_names if name == "D7")  # type: ignore[union-attr]
    assert any(NetNode("U1", d7) in net.nodes for net in bus.document.nets)
    assert {part.footprint_id[:2] for part in circuit_parts(bus.document)} >= {"to", "d-", "r-"}
    assert not any(one.severity == "error" for one in run_erc(bus.document, LOOKUP))


RIGHT = {
    "a button to ground on GPIO0": ({"U1": "esp32-devkitc", "SW1": "push-button-panel"},
                                    {"D": ("signal", "U1.IO0 SW1.A"), "GND": ("ground", "U1.GND SW1.B")}),
    "a transistor on GPIO12": (
        {"U1": "esp32-devkitc", "Q1": "bc547", "R1": "r 1k"},
        {"D": ("signal", "U1.IO12 R1.1"), "B": ("signal", "R1.2 Q1.B"), "GND": ("ground", "U1.GND Q1.E")}),
    "an LED on a plain pin": ({"U1": "arduino-nano", **LED},
                              {"L": ("signal", "U1.D3 R1.1"), "A": ("signal", "R1.2 D1.A"), "GND": ("ground", "U1.GND D1.K")}),
    "a knob on A6": ({"U1": "arduino-nano", "RV1": "rv09-pot"},
                     {"W": ("signal", "U1.A6 RV1.W"), "+5V": ("power", "U1.+5V RV1.3"), "GND": ("ground", "U1.GND RV1.1")}),
    "a knob on an ESP32's second converter": (
        {"U1": "esp32-devkitc", "RV1": "rv09-pot"},
        {"W": ("signal", "U1.IO13 RV1.W"), "3V3": ("power", "U1.3V3 RV1.3"), "GND": ("ground", "U1.GND RV1.1")}),
    "a motion sensor on GPIO34": ({"U1": "esp32-devkitc", "J1": "hc-sr501"}, {"O": ("signal", "U1.IO34 J1.OUT")}),
    "a button to ground": ({"U1": "arduino-nano", "SW1": "push-button-panel"},
                           {"B": ("signal", "U1.D3 SW1.1"), "GND": ("ground", "U1.GND SW1.2")}),
    "a button to 5 V with its resistor": (
        {"U1": "arduino-nano", "SW1": "push-button-panel", "R1": "r 10k"},
        {"B": ("signal", "U1.D3 SW1.1 R1.1"), "+5V": ("power", "U1.+5V SW1.2"), "GND": ("ground", "U1.GND R1.2")}),
    "a button on GPIO34 with its resistor": (
        {"U1": "esp32-devkitc", "SW1": "push-button-panel", "R1": "r 10k"},
        {"B": ("signal", "U1.IO34 SW1.1 R1.1"), "3V3": ("power", "U1.3V3 R1.2"), "GND": ("ground", "U1.GND SW1.2")}),
    # An ESP32 can hold a pin down by itself.
    "a button to 3.3 V on an ESP32": ({"U1": "esp32-devkitc", "SW1": "push-button-panel"},
                                      {"B": ("signal", "U1.IO13 SW1.1"), "3V3": ("power", "U1.3V3 SW1.2")}),
    "a switch between the two": (
        {"U1": "arduino-nano", "SW1": "ss-12d00"},
        {"B": ("signal", "U1.D3 SW1.COM"), "+5V": ("power", "U1.+5V SW1.A"), "GND": ("ground", "U1.GND SW1.B")}),
    "a base behind its resistor": ({"U1": "arduino-nano", "Q1": "bc547", "R1": "r 1k"},
                                   {"P": ("signal", "U1.D3 R1.1"), "B": ("signal", "R1.2 Q1.B"), "GND": ("ground", "U1.GND Q1.E")}),
    "a gate straight on a pin": ({"U1": "arduino-nano", "Q1": "irlz44n"},
                                 {"G": ("signal", "U1.D3 Q1.G"), "GND": ("ground", "U1.GND Q1.S")}),
    "a relay's contact": ({"U1": "arduino-nano", "K1": "srd-05vdc-sl-c"},
                          {"C": ("signal", "U1.D3 K1.COM"), "GND": ("ground", "U1.GND K1.NO")}),
    # GPIO34 watches a light somebody else drives.
    "an LED another pin drives": (
        {"U1": "esp32-devkitc", **LED},
        {"L": ("signal", "U1.IO34 U1.IO13 R1.1"), "A": ("signal", "R1.2 D1.A"), "GND": ("ground", "U1.GND D1.K")}),
    "a motor its driver turns": ({"U1": "arduino-nano", "U2": "pololu-drv8833", "M1": "dc-motor-130"},
                                 {"A": ("signal", "U1.D3 U2.AOUT1 M1.1"), "B": ("signal", "U2.AOUT2 M1.2")}),
}


@pytest.mark.parametrize("case", RIGHT)
def test_what_a_pin_can_do_is_not_told_of(case: str) -> None:
    assert not told(wired(*RIGHT[case]))


def test_the_tables_name_pins_there_are() -> None:
    """A name that no pin has is a pin nobody is told of."""
    named = {part.id: {name.upper() for _number, name in part.pin_names or ()} for part in CATALOG}
    for table in (READS_ONLY, ON_ITS_MEMORY, _NOT_HIGH, _NOT_LOW, _LOW_AT_REST, TOLD, _HEARD, READ_AS_VOLTS):
        for id_, pins in table.items():
            if named[id_]:
                assert {pin.upper() for pin in pins} <= named[id_], id_
    for id_ in GIVERS:
        assert reads_volts(id_) <= named[id_], id_
        assert not READS_ONLY.get(id_, frozenset()) - reads_volts(id_), id_
        assert not set(GIVERS[id_].digital) & (READS_ONLY.get(id_, frozenset()) | ON_ITS_MEMORY.get(id_, frozenset())), id_
    assert set(RULES) >= PIN_RULES


def test_nothing_is_asked_of_a_circuit_with_no_controller() -> None:
    assert not pin_asks(bench(("M1", "dc-motor-130"), ("Q1", "bc547")).document, LOOKUP)
