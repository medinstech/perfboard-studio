"""What a part can be powered from, and the one step that does it (``powerup.py``)."""

from __future__ import annotations

import re

import pytest

from perfboard_studio.boardtester import board_test
from perfboard_studio.catalog import CATALOG, catalog_part
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    AddNetPayload,
    AddPartPayload,
    DisconnectPinsPayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.erc import run_erc
from perfboard_studio.firmware import detect_mcus
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.leadwiring import lead_wirings
from perfboard_studio.model import DocumentMeta, NetNode
from perfboard_studio.powerup import (
    I2C_PINS,
    MOTOR_SUPPLY,
    NOT_POWERED,
    SUPPLY_V,
    USUAL_V,
    PowerChoice,
    bus_choices,
    fed,
    power_choices,
)
from perfboard_studio.quickfix import suggest_quick_fixes
from perfboard_studio.signalpin import signal_choices
from perfboard_studio.simulation import Simulation
from perfboard_studio.snippets import BUILTIN_SNIPPETS, CircuitSnippet, plan_insert_snippet
from perfboard_studio.system import circuit_parts

LOOKUP = footprint_lookup()


def bench(*parts: tuple[str, str]) -> CommandBus:
    """A design with these catalog parts in it, by reference, and nothing joined."""
    document = create_empty_document(DocumentMeta(name="P", created="2026-01-01", modified="2026-01-01"))
    bus = CommandBus(document, create_standard_registry(), CommandContext(create_document_id_generator(document)))
    for ref, id_ in parts:
        part = catalog_part(id_)
        assert part is not None, id_
        assert bus.dispatch("part.add", AddPartPayload(
            ref=ref, footprint_id=part.footprint_id, value=part.placed_value,
            pin_names=part.pin_names, symbol=part.symbol, pin_roles=part.pin_roles)).ok
    return bus


def choices(bus: CommandBus, ref: str) -> tuple[PowerChoice, ...]:
    return power_choices(bus.document, LOOKUP, ref)


def nets(bus: CommandBus) -> dict[str, set[str]]:
    return {net.name: {f"{n.component_ref}.{n.pin}" for n in net.nodes} for net in bus.document.nets}


def power(bus: CommandBus, ref: str, name: str) -> str:
    choice = next(c for c in choices(bus, ref) if c.name == name)
    result = bus.dispatch("part.power", choice.payload)
    assert result.ok, result
    return result.description


def test_a_board_a_battery_and_a_sensor_are_powered_in_two_steps() -> None:
    bus = bench(("BT1", "battery-9v-clip"), ("U1", "arduino-nano"), ("U2", "dht22"))
    assert choices(bus, "BT1") == ()  # it is what gives
    assert [(c.name, c.volts, c.source) for c in choices(bus, "U1")] == [("V+", 9.0, "BT1")]
    assert power(bus, "U1", "V+") == "Power U1 from V+"
    assert nets(bus) == {"V+": {"BT1.1", "U1.2"}, "GND": {"BT1.2", "U1.4", "U1.7"}}
    assert choices(bus, "U1") == ()
    # Never the battery's own 9 V: this sensor takes six.
    assert [(c.name, c.volts) for c in choices(bus, "U2")] == [("+5V", 5.0), ("3V3", 3.3)]
    before = bus.document
    power(bus, "U2", "+5V")
    assert nets(bus)["+5V"] == {"U1.8", "U2.1"} and "U2.4" in nets(bus)["GND"]
    assert {net.name: net.net_class for net in bus.document.nets} == {
        "V+": "power", "GND": "ground", "+5V": "power"}
    bus.undo()
    assert bus.document == before


def test_the_giver_s_ground_goes_with_its_supply() -> None:
    """A sensor on a bare Nano: 5 V from it is nothing without its ground."""
    bus = bench(("U1", "arduino-nano"), ("U2", "lcd-1602-i2c"))
    power(bus, "U2", "+5V")
    assert nets(bus) == {"+5V": {"U1.8", "U2.2"}, "GND": {"U1.4", "U2.1"}}


def test_a_supply_already_wired_is_joined_and_not_made_again() -> None:
    bus = bench(("U1", "arduino-nano"), ("U2", "dht22"), ("U3", "ds18b20"))
    power(bus, "U2", "+5V")
    assert [c.name for c in choices(bus, "U3")] == ["+5V", "3V3"]
    power(bus, "U3", "+5V")
    assert nets(bus) == {"+5V": {"U1.8", "U2.1", "U3.3"}, "GND": {"U1.4", "U2.4", "U3.1"}}


@pytest.mark.parametrize("added", ["hc-sr04", "esp32-devkit-v1", "nodemcu-devkit-1.0", "servo-header"])
def test_what_takes_a_supply_first_does_not_say_where_its_ground_is(added: str) -> None:
    """The buzzer of the door alarm is the first part on +5V, and its "-" is on the transistor under it."""
    from .test_readycircuit import put

    bus = bench()
    put(bus, "door-alarm")
    part = catalog_part(added)
    assert part is not None
    assert bus.dispatch("part.add", AddPartPayload(
        ref="X1", footprint_id=part.footprint_id, value=part.placed_value,
        pin_names=part.pin_names, symbol=part.symbol, pin_roles=part.pin_roles)).ok
    nets = {net.id: net.name for net in bus.document.nets}
    (first, *_) = power_choices(bus.document, LOOKUP, "X1")
    assert [nets.get(one.net_id or "") for one in first.payload.wirings] == ["+5V", "GND"]


def test_a_part_with_its_supply_and_no_ground_is_given_the_ground() -> None:
    bus = bench(("U1", "arduino-nano"), ("U2", "dht22"), ("U3", "ds18b20"))
    power(bus, "U2", "+5V")
    five = next(net for net in bus.document.nets if net.name == "+5V")
    from perfboard_studio.commands import ConnectPinsPayload

    assert bus.dispatch("net.connect", ConnectPinsPayload(id=five.id, nodes=(NetNode("U3", "3"),))).ok
    (only,) = choices(bus, "U3")
    assert (only.name, only.volts) == ("GND", None)
    assert bus.dispatch("part.power", only.payload).description == "Connect U3 to GND"
    assert "U3.1" in nets(bus)["GND"] and choices(bus, "U3") == ()


def test_a_part_with_two_different_supplies_is_left_to_whoever_knows_it() -> None:
    assert choices(bench(("U1", "arduino-nano"), ("BT1", "battery-9v-clip"), ("U2", "raspberry-pi-pico")), "U2") == ()


@pytest.mark.parametrize(("id_", "wired"), [
    ("adafruit-bh1750", "VIN"), ("adafruit-vl53l0x", "VIN"), ("adafruit-ads1115", "VIN"),
    ("adafruit-bno055", "Vin"), ("ds1307", "VCC"),
])
def test_what_a_board_makes_and_a_coin_cell_s_pin_are_not_supplies_to_choose_between(id_: str, wired: str) -> None:
    bus = bench(("U1", "arduino-nano"), ("U2", id_))
    power(bus, "U2", "+5V")
    part = catalog_part(id_)
    assert part is not None
    number = {name: number for number, name in part.pin_names}
    assert [node for node in nets(bus)["+5V"] if node.startswith("U2.")] == [f"U2.{number[wired]}"]


def test_a_negative_rail_and_a_resistor_offer_nothing() -> None:
    bus = bench(("U1", "dht22"))
    bus.dispatch("part.add", AddPartPayload(ref="J1", footprint_id="hdr-1x2"))
    bus.dispatch("part.add", AddPartPayload(ref="R1", footprint_id="r-axial-4", value="10k"))
    bus.dispatch("net.add", AddNetPayload(name="-12V", net_class="power", nodes=(NetNode("J1", "1"),)))
    assert choices(bus, "U1") == () and choices(bus, "R1") == () and choices(bus, "nobody") == ()


def test_no_part_is_offered_a_supply_that_would_end_it() -> None:
    given = (("U1", "arduino-nano"), ("BT1", "battery-9v-clip"))
    for id_, names in (
        ("nrf24l01", ["3V3"]), ("esp-01", []), ("gy-bme280-3v3", ["3V3"]), ("gy-bme280", ["+5V", "3V3"]),
        ("hc-sr04", ["+5V"]), ("ne555", ["+5V", "V+"]), ("cd4017", ["+5V", "3V3", "V+"]),
        ("buzzer-active-12mm", []), ("ftdi-basic", []), ("rc522-module", ["3V3"]),
    ):
        assert [c.name for c in choices(bench(*given, ("U2", id_)), "U2")] == names, id_
    # A supply that does not say what it is: not for a part 5 V would end.
    for id_, count in (("nrf24l01", 0), ("dht22", 1)):
        bus = bench(("U2", id_))
        bus.dispatch("part.add", AddPartPayload(ref="J1", footprint_id="hdr-1x2"))
        bus.dispatch("net.add", AddNetPayload(name="VCC", net_class="power", nodes=(NetNode("J1", "1"),)))
        assert len(choices(bus, "U2")) == count, id_


def test_the_table_names_parts_there_are_and_the_simulator_agrees() -> None:
    """The simulator's own limits were read against the datasheets part by part; a supply this
    offers is never one it calls too much."""
    ids = {part.id for part in CATALOG}
    assert set(SUPPLY_V) | NOT_POWERED <= ids
    for id_, (least, most) in SUPPLY_V.items():
        assert 0 < least < most, id_
        assert (least, most) != USUAL_V, id_
    judged = 0
    for part in CATALOG:
        _least, most = SUPPLY_V.get(part.id, USUAL_V)
        bus = bench(("J1", "power-header-2"), ("X1", part.id))
        bus.dispatch("net.add", AddNetPayload(name="V+", net_class="power", voltage_v=most, nodes=(NetNode("J1", "1"),)))
        bus.dispatch("net.add", AddNetPayload(name="GND", net_class="ground", nodes=(NetNode("J1", "2"),)))
        offered = choices(bus, "X1")
        if not offered:
            continue
        bus.dispatch("part.power", offered[0].payload)
        # A window long enough to call it: an alarm wants the level held for a part of it.
        simulation = Simulation(bus.document, LOOKUP, window=1.0)
        assert simulation.advance(0.05), part.id
        too_much = [f for f in simulation.findings if f.code == "over-voltage" and f.ref == "X1"]
        assert not too_much, (part.id, most, too_much[0])
        judged += 1
    assert judged > 60


SUPPLY_RULES = {"supply-on-wrong-net", "supply-unconnected", "supply-pin-open", "net-supply-short"}


@pytest.mark.parametrize("part", CATALOG, ids=lambda part: part.id)
def test_every_part_of_the_catalog_is_powered_without_a_word_from_the_checks(part) -> None:
    """Whatever is chosen, no supply pin of it is left over or on the wrong net."""
    base = (("U90", "arduino-nano"), ("BT9", "battery-9v-clip"))
    for at in range(4):
        bus = bench(*base, ("X1", part.id))
        offered = choices(bus, "X1")
        if at >= len(offered):
            break
        assert bus.dispatch("part.power", offered[at].payload).ok
        if part.id in MOTOR_SUPPLY:
            # The motor's own is a second step, and a chip without it says so until then.
            motor = choices(bus, "X1")
            assert [one.source for one in motor] == (["BT9"] if MOTOR_SUPPLY[part.id][2] >= 9 else [])
            if not motor:
                continue
            assert bus.dispatch("part.power", motor[0].payload).ok
        wrong = [f for f in run_erc(bus.document, LOOKUP) if f.rule in SUPPLY_RULES and "X1" in f.refs]
        assert not wrong, (offered[at].name, wrong[0].message)
        assert choices(bus, "X1") == ()


def test_a_chip_left_without_its_supply_is_connected_from_the_checks() -> None:
    from perfboard_studio.commands import ConnectPinsPayload
    from perfboard_studio.quickfix import suggest_quick_fixes

    bus = bench(("U1", "arduino-nano"), ("U2", "dht22"), ("U3", "74hc595"))
    power(bus, "U2", "+5V")
    ground = next(net for net in bus.document.nets if net.name == "GND")
    assert bus.dispatch("net.connect", ConnectPinsPayload(id=ground.id, nodes=(NetNode("U3", "8"),))).ok
    found = [f for f in run_erc(bus.document, LOOKUP) if f.rule == "supply-unconnected" and "U3" in f.refs]
    assert len(found) == 1
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="supply-unconnected", refs=found[0].refs)
    result = bus.dispatch(fix.command_type, fix.payload)
    assert result.ok and result.description == "Power U3 from +5V"
    assert not [f for f in run_erc(bus.document, LOOKUP) if f.rule == "supply-unconnected"]


def test_a_module_s_two_wires_go_to_the_controller_s_own() -> None:
    bus = bench(("U1", "arduino-nano"), ("J1", "lcd-1602-i2c"), ("U2", "gy-521"))
    (choice,) = bus_choices(bus.document, LOOKUP, "J1")
    assert (choice.controller, choice.pins) == ("U1", ("A4", "A5"))
    assert bus.dispatch("part.power", choice.payload).description == "Connect J1 to the I2C of U1"
    assert nets(bus) == {"SDA": {"U1.16", "J1.3"}, "SCL": {"U1.14", "J1.4"}}
    assert bus_choices(bus.document, LOOKUP, "J1") == ()
    # The next one on the same two wires.
    (again,) = bus_choices(bus.document, LOOKUP, "U2")
    assert bus.dispatch("part.power", again.payload).ok
    assert nets(bus) == {"SDA": {"U1.16", "J1.3", "U2.4"}, "SCL": {"U1.14", "J1.4", "U2.3"}}
    assert bus_choices(bus.document, LOOKUP, "U1") == ()


def test_a_pin_in_use_for_something_else_is_not_taken_for_a_bus() -> None:
    bus = bench(("U1", "arduino-nano"), ("U3", "lm35"), ("U2", "gy-521"))
    bus.dispatch("net.add", AddNetPayload(name="HEAT", nodes=(NetNode("U1", "16"), NetNode("U3", "2"))))
    assert bus_choices(bus.document, LOOKUP, "U2") == ()
    # Pull-ups on it are the bus's own.
    bus = bench(("U1", "arduino-nano"), ("U2", "gy-521"))
    bus.dispatch("part.add", AddPartPayload(ref="R1", footprint_id="r-axial-4", value="4.7k"))
    bus.dispatch("net.add", AddNetPayload(name="N1", nodes=(NetNode("U1", "16"), NetNode("R1", "2"))))
    assert len(bus_choices(bus.document, LOOKUP, "U2")) == 1


def test_every_controller_has_the_pins_the_table_names() -> None:
    from perfboard_studio import pinfunctions

    for id_, (sda, scl) in I2C_PINS.items():
        part = catalog_part(id_)
        assert part is not None
        names = [name for _number, name in part.pin_names]
        assert names.count(sda) == names.count(scl) == 1, id_
        (choice,) = bus_choices(bench(("U1", id_), ("J1", "lcd-1602-i2c")).document, LOOKUP, "J1")
        assert choice.pins == (sda, scl)
        pins = pinfunctions.board_pins(id_)
        if pins is None or pins.mcu == "esp32":  # its pins are the program's to choose
            continue
        ports = dict(zip(names, pins.ports, strict=True))
        for name, line in ((sda, "SDA"), (scl, "SCL")):
            assert line in {f.label for f in pinfunctions.port_functions(pins.mcu, ports[name]) if f.kind == "i2c"}


def test_a_boost_module_stands_between_a_battery_and_what_it_feeds() -> None:
    bus = bench(("BT1", "coin-holder-keystone-1067"), ("U1", "mt3608-boost"), ("U2", "dht22"), ("U3", "nrf24l01"))
    assert [(c.name, c.source) for c in choices(bus, "U1")] == [("V+", "BT1")]
    power(bus, "U1", "V+")
    assert nets(bus) == {"V+": {"BT1.1", "U1.1"}, "GND": {"BT1.2", "U1.2", "U1.4"}}
    # What comes out is its trimmer's to say: a 3.3 V part is not put on it unasked.
    assert ("VOUT+", None, "U1") in [(c.name, c.volts, c.source) for c in choices(bus, "U2")]
    assert "VOUT+" not in {c.name for c in choices(bus, "U3")}
    power(bus, "U2", "VOUT+")
    assert nets(bus)["VOUT+"] == {"U1.3", "U2.1"} and "U2.4" in nets(bus)["GND"]


@pytest.mark.parametrize(("supply", "volts", "ohms"), [
    ("battery-9v-clip", 9.0, "820"), ("usb-c-panel", 5.0, "330"), ("battery-18650-holder", 3.7, "180"),
    ("battery-lipo", 3.7, "180")])
def test_an_led_with_no_controller_is_lit_by_the_supply_through_its_resistor(
    supply: str, volts: float, ohms: str,
) -> None:
    bus = bench(("BT1", supply), ("D1", "led-5mm"))
    (choice,) = choices(bus, "D1")
    assert choice.volts == volts and [(one.ref, one.value) for one in choice.payload.parts] == [("R1", ohms)]
    assert bus.dispatch("part.power", choice.payload).ok
    assert run_erc(bus.document, LOOKUP) == ()
    run = Simulation(bus.document, LOOKUP, wiring="circuit", window=1.0)
    assert run.advance(0.1)
    (lamp,) = run.lamps()
    assert lamp.ref == "D1" and lamp.level > 0.2 and not run.findings
    assert choices(bus, "D1") == ()
    bus.undo()
    assert not any(part.ref == "R1" for part in circuit_parts(bus.document))


def test_an_led_beside_a_controller_is_given_a_pin_and_no_supply() -> None:
    assert choices(bench(("BT1", "battery-9v-clip"), ("U1", "arduino-nano"), ("D1", "led-5mm")), "D1") == ()


# ---------------------------------------------------------------------------
# A controller board on a supply of its own, and what stands between
# ---------------------------------------------------------------------------


def _first(bus: CommandBus, ref: str) -> PowerChoice:
    choice = choices(bus, ref)[0]
    assert bus.dispatch("part.power", choice.payload).ok
    return choice


@pytest.mark.parametrize(("supply", "board", "pin"), [
    ("usb-c-panel", "raspberry-pi-pico", "VSYS"), ("battery-lipo", "raspberry-pi-pico", "VSYS"),
    ("usb-c-panel", "esp32-devkitc", "5V"), ("usb-c-panel", "wemos-d1-mini", "5V"),
    ("usb-c-panel", "esp32-s3-devkitc-1", "5V"), ("usb-c-panel", "esp32-c3-devkitm-1", "5V"),
    ("usb-c-panel", "arduino-nano", "+5V"), ("battery-9v-clip", "arduino-nano", "VIN"),
])
def test_a_board_takes_a_supply_at_the_pin_made_for_it(supply: str, board: str, pin: str) -> None:
    bus = bench(("BT1", supply), ("U1", board))
    choice = _first(bus, "U1")
    names = {number: name for number, name in catalog_part(board).pin_names}
    on = {names[one.split(".")[1]] for one in nets(bus)[choice.name] if one.startswith("U1.")}
    assert on == {pin}
    # A battery at VIN is behind a diode of the board's; anywhere else its USB is on the same wire.
    assert bool(choice.note) is (pin != "VIN")
    assert choices(bus, "U1") == ()


@pytest.mark.parametrize(("supply", "board"), [
    ("battery-9v-clip", "raspberry-pi-pico"), ("battery-9v-clip", "esp32-devkitc"),
    ("battery-9v-clip", "wemos-d1-mini"), ("battery-lipo", "esp32-devkitc"),
    ("battery-lipo", "arduino-nano"), ("usb-c-panel", "seeed-xiao-esp32c3"),
])
def test_a_board_is_offered_no_supply_that_would_harm_it_or_not_start_it(supply: str, board: str) -> None:
    assert choices(bench(("BT1", supply), ("U1", board)), "U1") == ()


def test_two_controllers_are_not_offered_each_other() -> None:
    bus = bench(("U1", "arduino-nano"), ("U2", "raspberry-pi-pico"), ("U3", "dht22"))
    assert choices(bus, "U2") == ()
    power(bus, "U3", "+5V")  # The Nano's, now on a net: still the Nano's.
    # The ground alone: each runs from its own USB, and what one tells the other is told against it.
    (only,) = choices(bus, "U2")
    assert (only.name, only.volts) == ("GND", None) and [one.net_class for one in only.payload.wirings] == ["ground"]


def test_a_supply_joins_the_five_volts_a_board_gives_already() -> None:
    bus = bench(("U1", "arduino-nano"), ("U2", "dht22"), ("J1", "usb-c-panel"))
    power(bus, "U2", "+5V")
    _first(bus, "U1")
    assert nets(bus)["+5V"] == {"U1.8", "U2.1", "J1.1"}
    assert "J1.2" in nets(bus)["GND"]
    assert choices(bus, "U1") == ()


def test_a_regulator_comes_with_the_capacitors_its_sheet_asks_for() -> None:
    bus = bench(("BT1", "battery-9v-clip"), ("U1", "7805"), ("U2", "atmega328p"))
    _first(bus, "U1")
    values = {part.ref: part.value for part in circuit_parts(bus.document)}
    assert (values["C1"], values["C2"]) == ("330nF", "100nF")
    assert nets(bus) == {"V+": {"BT1.1", "U1.1", "C1.1"}, "+5V": {"U1.3", "C2.1"},
                         "GND": {"BT1.2", "U1.2", "C1.2", "C2.2"}}
    assert [(one.name, one.volts) for one in choices(bus, "U2")] == [("+5V", 5.0)]
    _first(bus, "U2")
    simulation = Simulation(bus.document, LOOKUP)
    assert simulation.advance(0.05)
    assert simulation.reading("U1").volts == pytest.approx(5.0, abs=0.3)


def test_a_regulator_brings_no_capacitor_where_one_is() -> None:
    bus = bench(("BT1", "battery-9v-clip"), ("U1", "7805"))
    bus.dispatch("part.add", AddPartPayload(ref="C1", footprint_id="c-disc-p2", value="330nF"))
    bus.dispatch("net.add", AddNetPayload(name="V+", net_class="power", nodes=(NetNode("BT1", "1"), NetNode("C1", "1"))))
    _first(bus, "U1")
    assert {part.ref for part in circuit_parts(bus.document)} == {"BT1", "U1", "C1", "C2"}


def test_a_cell_goes_to_its_charger_and_the_circuit_behind_it() -> None:
    bus = bench(("BT1", "battery-18650-holder"), ("U1", "tp4056-module"), ("U2", "mt3608-boost"),
                ("U3", "arduino-nano"), ("U4", "raspberry-pi-pico"))
    # Nothing takes the cell straight: round the charger nothing saves it from running flat.
    assert {one.source for ref in ("U2", "U4") for one in choices(bus, ref)} <= {"U1", "U2"}
    _first(bus, "U1")
    assert nets(bus) == {"CELL+": {"BT1.1", "U1.5"}, "CELL-": {"BT1.2", "U1.6"}}
    # Red and black, as a cell's two wires are, and no other part's supply or ground.
    assert [net.net_class for net in bus.document.nets] == ["power", "ground"]
    assert [(one.name, one.volts) for one in choices(bus, "U2")] == [("OUT+", 3.7)]
    _first(bus, "U2")
    note = _first(bus, "U3").note
    assert "screw" in note
    assert nets(bus)["+5V"] == {"U2.3", "U3.8"}
    assert "U1.6" not in nets(bus)["GND"] and "U1.4" in nets(bus)["GND"]


@pytest.mark.parametrize(("supply", "net"), [("usb-c-panel", "+5V"), ("battery-lipo", None), (None, "5V")])
def test_a_relay_s_coil_is_on_the_five_volts_there_are(supply: str | None, net: str | None) -> None:
    """A Pico run from its VSYS has nothing on its VBUS, and a cell's 3.7 V pulls no relay in."""
    bus = bench(("U1", "raspberry-pi-pico"), ("K1", "srd-05vdc-sl-c"), *((("J1", supply),) if supply else ()))
    if supply:
        _first(bus, "U1")
    offered = lead_wirings(bus.document, LOOKUP, "K1")
    assert [next(w.name for w in one.wirings if w.net_class == "power") for one in offered] == ([net] if net else [])


@pytest.mark.parametrize(("name", "volts", "brought"), [
    ("+5V", None, "J1 USB-C 5V"), ("V+", 9.0, "BT1 9V"), ("+12V", None, "J1 DC IN"), ("CELL", 3.7, "BT1 LiPo 3.7V"),
    # Nobody said: what the part on it can run from.
    ("VCC", None, "J1 USB-C 5V"),
    ("+3V3", None, None),
])
def test_a_circuit_with_no_supply_is_offered_one(name: str, volts: float | None, brought: str | None) -> None:
    bus = bench(("U1", "ne555"), ("U2", "ne555"))
    for net, class_, volt, pin in ((name, "power", volts, "8"), ("GND", "ground", None, "1")):
        assert bus.dispatch("net.add", AddNetPayload(
            name=net, net_class=class_, voltage_v=volt, nodes=(NetNode("U1", pin), NetNode("U2", pin)))).ok
    (missing,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "no-power-entry"]
    fixes = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="no-power-entry", refs=missing.refs)
    if brought is None:
        assert fixes == ()
        return
    (fix,) = fixes
    done = bus.dispatch(fix.command_type, fix.payload)
    assert done.ok and done.description == f"Bring the power in with {brought.split()[0]}"
    (part,) = [one for one in circuit_parts(bus.document) if not one.ref.startswith("U")]
    assert f"{part.ref} {part.value}" == brought
    assert not [one for one in run_erc(bus.document, LOOKUP) if one.rule == "no-power-entry"]
    bus.undo()
    assert len(circuit_parts(bus.document)) == 2


def test_a_supply_a_regulator_makes_is_not_brought_in_again() -> None:
    bus = bench(("U1", "7805"), ("U2", "atmega328p"))
    for net, class_, nodes in (("VIN", "power", ("U1.1",)), ("+5V", "power", ("U1.3", "U2.7")), ("GND", "ground", ("U1.2", "U2.8"))):
        assert bus.dispatch("net.add", AddNetPayload(name=net, net_class=class_, nodes=tuple(
            NetNode(*one.split(".")) for one in nodes))).ok
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="no-power-entry")
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert nets(bus)["VIN"] == {"U1.1", "BT1.1"}


# ---------------------------------------------------------------------------
# A ready circuit beside a controller
# ---------------------------------------------------------------------------


def with_block(bus: CommandBus, id_: str) -> dict[str, set[str]]:
    block = next(one for one in BUILTIN_SNIPPETS if one.id == id_)
    assert bus.dispatch("snippet.insert", fed(bus.document, LOOKUP, plan_insert_snippet(bus.document, block))).ok
    return nets(bus)


def at(chip: str, *names: str) -> set[str]:
    return {f"U90.{number}" for number, said in catalog_part(chip).pin_names if said in names}


def on(wired: dict[str, set[str]], name: str) -> set[str]:
    return {node for node in wired[name] if node.startswith("U90.")}


@pytest.mark.parametrize("chip", ["arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico", "blue-pill"])
@pytest.mark.parametrize("block", BUILTIN_SNIPPETS, ids=lambda one: one.id)
def test_a_ready_circuit_is_joined_to_the_controller_that_is_there(chip: str, block: CircuitSnippet) -> None:
    wired = with_block(bench(("U90", chip)), block.id)
    if block.id == "i2c-pullups":
        assert on(wired, "+3V3") == on(wired, "+3V3") & at(chip, "3V3") != set()
        return
    if block.id == "level-bar":  # Two parts, which the controller's own step joins, resistors and all.
        assert wired == {}
        return
    assert on(wired, "GND") and on(wired, "GND") <= at(chip, "GND")
    # What it makes itself is not put on what the controller makes.
    made = {"reg-7805": "+5V", "li-ion-5v": "+5V", "reg-mcp1700": "+3V3"}.get(block.id)
    assert made is None or not on(wired, made)
    assert not any(on(wired, name) for name in wired if name in ("CELL-", "CELL+", "VIN", "+12V"))


def test_a_button_beside_a_controller_of_3v3_is_pulled_up_to_3v3() -> None:
    wired = with_block(bench(("U90", "esp32-devkitc")), "debounced-button")
    assert "+5V" not in wired and on(wired, "3V3") == at("esp32-devkitc", "3V3")
    assert on(with_block(bench(("U90", "arduino-nano")), "debounced-button"), "+5V") == at("arduino-nano", "+5V")
    # A relay's coil is 5 V's work whoever switches it.
    assert "+5V" in with_block(bench(("U90", "esp32-devkitc")), "npn-relay-driver")


def test_a_second_ready_circuit_goes_where_the_first_is() -> None:
    bus = bench(("U90", "raspberry-pi-pico"))
    with_block(bus, "led-indicator")
    wired = with_block(bus, "night-light")
    assert len(on(wired, "+5V")) == len(on(wired, "GND")) == 1 and len(wired["+5V"]) > 3


def test_a_controller_that_comes_after_a_ready_circuit_is_offered_to_feed_it() -> None:
    bus = bench()
    with_block(bus, "night-light")
    nano = catalog_part("arduino-nano")
    assert bus.dispatch("part.add", AddPartPayload(
        ref="U90", footprint_id=nano.footprint_id, value=nano.placed_value, pin_names=nano.pin_names,
        pin_roles=nano.pin_roles)).ok
    (choice,) = choices(bus, "U90")
    assert (choice.name, choice.source) == ("+5V", "U90")
    fed_by = bus.dispatch("part.power", choice.payload)
    assert fed_by.ok and fed_by.description == "Feed +5V from U90"
    assert on(nets(bus), "+5V") == at("arduino-nano", "+5V") and on(nets(bus), "GND")
    assert choices(bus, "U90") == ()


def test_a_stepper_s_driver_is_on_3v3_beside_an_esp32_and_its_two_wires_are_offered() -> None:
    for chip, supply in (("esp32-devkitc", "3V3"), ("arduino-nano", "+5V")):
        bus = bench(("U90", chip))
        assert on(with_block(bus, "stepper-a4988"), supply)
        (signals,) = signal_choices(bus.document, LOOKUP, "U1")
        assert [mine for mine, _its in signals.pairs] == ["STEP", "DIR"]


def test_a_ready_mp3_player_joined_to_a_nano_plays_in_the_board_s_own_test() -> None:
    bus = bench(("U90", "arduino-nano"))
    with_block(bus, "mp3-player")
    (signals,) = signal_choices(bus.document, LOOKUP, "U1")
    assert bus.dispatch("part.power", signals.payload).ok
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert [device.kind for device in report.devices] == ["player"]
    program = board_test(report)
    assert program is not None
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U90": program})
    simulation.advance(3.0)
    assert "U1 DFPlayer Mini: plays" in simulation.chips["U90"].take_sent().decode()
    player, speaker = simulation.reading("U1"), simulation.reading("LS1")
    assert player is not None and (player.state, player.track) == ("playing", 1)
    assert speaker is not None and speaker.state == "sounding"
    assert not simulation.findings and not run_erc(bus.document, LOOKUP)


@pytest.mark.parametrize("chip", ["arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico", "blue-pill"])
def test_a_sensor_whose_pull_up_is_there_already_still_gets_its_wire(chip: str) -> None:
    """Its data pin was on a net, with the resistor, so nobody offered to take it anywhere."""
    bus = bench(("U90", chip))
    wired = with_block(bus, "thermometer")
    # Beside a 3.3 V controller both run on 3.3 V, and so does what pulls the wire up.
    assert ("+5V" in wired) == (chip == "arduino-nano")
    assert [one.message for one in run_erc(bus.document, LOOKUP) if one.refs[0] == "U1"] == [
        "U1 has its supply, but U90 cannot use it yet: DATA still to be joined."]
    (choice,) = signal_choices(bus.document, LOOKUP, "U1")
    assert choice.payload.parts == () and [name for name, _pin in choice.pairs] == ["DATA"]
    assert bus.dispatch("part.power", choice.payload).ok
    assert len(nets(bus)["DHT_DATA"]) == 3
    assert signal_choices(bus.document, LOOKUP, "U1") == ()
    assert bus.dispatch("part.power", bus_choices(bus.document, LOOKUP, "U2")[0].payload).ok
    assert not run_erc(bus.document, LOOKUP)


@pytest.mark.parametrize(("block", "name"), [
    ("npn-relay-driver", "B"), ("mosfet-lowside", "G"), ("distance-alarm", "B")])
def test_a_transistor_that_waits_to_be_told_is_joined_in_one_step(block: str, name: str) -> None:
    bus = bench(("U90", "arduino-nano"))
    with_block(bus, block)
    (idle,) = [one for one in run_erc(bus.document, LOOKUP)
               if one.rule == "part-not-joined" and one.refs[0].startswith("Q")]
    assert not [one for one in run_erc(bus.document, LOOKUP) if one.rule == "single-pin-net" and one.pins == idle.pins]
    (choice,) = signal_choices(bus.document, LOOKUP, idle.refs[0])
    # A pin that can dim or slow what it switches.
    assert choice.pairs == ((name, "D3"),)
    assert bus.dispatch("part.power", choice.payload).ok
    assert signal_choices(bus.document, LOOKUP, idle.refs[0]) == ()
    assert "part-not-joined" not in {one.rule for one in run_erc(bus.document, LOOKUP) if one.refs[0] == idle.refs[0]}
    # Nobody waits where nothing could tell it.
    alone = bench()
    with_block(alone, block)
    assert "part-not-joined" not in {one.rule for one in run_erc(alone.document, LOOKUP)}


def test_a_night_light_s_transistor_waits_for_nobody() -> None:
    bus = bench(("U90", "arduino-nano"))
    with_block(bus, "night-light")
    assert "part-not-joined" not in {one.rule for one in run_erc(bus.document, LOOKUP)}


def test_the_distance_alarm_measures_and_sounds() -> None:
    bus = bench(("U90", "arduino-nano"))
    with_block(bus, "distance-alarm")
    for ref in ("U1", "Q1"):
        assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, ref)[0].payload).ok
    assert not run_erc(bus.document, LOOKUP)
    (report,) = detect_mcus(bus.document, LOOKUP)
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U90": board_test(report)})
    simulation.advance(3.0)
    said = simulation.chips["U90"].take_sent().decode()
    assert re.search(r"U1 HC-SR04: \d+\.\d+ cm", said) and "BZ1 Buzzer: beeps" in said
    assert not simulation.findings


@pytest.mark.parametrize(("part", "kind", "answers"), [
    ("gy-neo6mv2", "gps", ("looks for satellites", "knows its place")),
    ("hc-05", "air", ("says hello",)), ("hc-06", "air", ("says hello",)), ("hc-12", "air", ("says hello",)),
    ("sparkfun-hx711", "scale", ("0",))])
def test_a_serial_module_or_a_scale_joined_by_the_menu_answers_the_board_s_own_test(
        part: str, kind: str, answers: tuple[str, ...]) -> None:
    bus = bench(("U90", "arduino-nano"), ("U1", part))
    while left := choices(bus, "U1"):
        assert bus.dispatch("part.power", left[0].payload).ok
    assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, "U1")[0].payload).ok
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert [device.kind for device in report.devices] == [kind]
    program = board_test(report)
    assert program is not None
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U90": program})
    far = simulation.models["U1"].far
    assert (far is not None) == (kind == "air")
    simulation.advance(4.5)
    said = [line.rsplit(": ", 1)[-1] for line in simulation.chips["U90"].take_sent().decode().split("\r\n") if line]
    assert set(said) == set(answers) and not simulation.findings
    if far is not None:
        # The divider holds its RXD low until the program begins, which is one byte of nothing first,
        # and how long that is decides which.
        assert far.take_sent().find(b"Hello!\r\n") in (0, 1)


def test_a_motor_s_supply_that_nothing_brings_is_said_and_given_a_way_in() -> None:
    """The Nano is a way in for 5 V, and nobody said that the driver's 12 V came from nowhere."""
    bus = bench(("U90", "arduino-nano"))
    with_block(bus, "stepper-a4988")
    (found,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "no-power-entry"]
    assert found.message.startswith("Nothing brings +12V onto the board")
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="no-power-entry", refs=("U1",))
    assert bus.dispatch(fix.command_type, fix.payload).ok
    wired = nets(bus)
    assert {"J2.1"} <= wired["+12V"] and "J2.2" in wired["GND"] and not wired["+5V"] & {"J2.1", "J2.2"}
    assert "no-power-entry" not in {one.rule for one in run_erc(bus.document, LOOKUP)}


@pytest.mark.parametrize(("chip", "logic"), [("arduino-nano", "+5V"), ("esp32-devkitc", "3V3")])
@pytest.mark.parametrize("driver", ["sparkfun-tb6612fng", "pololu-a4988"])
def test_a_driver_is_given_its_logic_s_supply_and_then_its_motor_s(driver: str, chip: str, logic: str) -> None:
    """Two supply pins and nobody to say which was which: it was offered nothing at all."""
    bus = bench(("U90", chip), ("U1", driver), ("BT1", "battery-9v-clip"))
    first = choices(bus, "U1")
    assert first[0].name == logic and all(one.volts is not None and one.volts <= 5.5 for one in first)
    # Beside a 3.3 V controller only that: on 5 V it wants more of a signal than there is.
    assert chip == "arduino-nano" or len(first) == 1
    power(bus, "U1", logic)
    # The motor's is the battery, and never what the controller has left.
    assert [(one.name, one.source) for one in choices(bus, "U1")] == [("V+", "BT1")]
    power(bus, "U1", "V+")
    assert choices(bus, "U1") == () and signal_choices(bus.document, LOOKUP, "U1")


def test_a_motor_driver_of_one_supply_is_not_put_on_a_controller_s_3v3() -> None:
    bus = bench(("U90", "esp32-devkitc"), ("U1", "pololu-drv8833"))
    assert [one.volts for one in choices(bus, "U1")] == [5.0]
    bus = bench(("U90", "esp32-devkitc"), ("U1", "pololu-drv8833"), ("BT1", "battery-9v-clip"))
    assert [one.source for one in choices(bus, "U1")] == ["BT1"]


@pytest.mark.parametrize(("driver", "speeds"), [
    ("sparkfun-tb6612fng", {"PWMA", "PWMB"}), ("pololu-drv8833", {"AIN1", "AIN2", "BIN1", "BIN2"}),
    ("l293d", {"EN12", "EN34"}), ("adafruit-drv8871", {"IN1", "IN2"})])
def test_what_sets_a_motor_s_speed_goes_to_pins_that_can(driver: str, speeds: set[str]) -> None:
    bus = bench(("U90", "arduino-nano"), ("U1", driver), ("BT1", "battery-9v-clip"))
    while left := choices(bus, "U1"):
        assert bus.dispatch("part.power", left[0].payload).ok
    (signals,) = signal_choices(bus.document, LOOKUP, "U1")
    pairs = dict(signals.pairs)
    assert {pairs[name] for name in speeds} <= {"D3", "D5", "D6", "D9", "D10", "D11"}
    assert len(set(pairs.values())) == len(pairs)


def test_the_board_s_own_test_turns_a_motor_both_ways_through_its_driver() -> None:
    outputs = {"sparkfun-tb6612fng": ("A01", "A02"), "pololu-drv8833": ("AOUT1", "AOUT2")}
    for driver, ends in outputs.items():
        bus = bench(("U90", "arduino-nano"), ("U1", driver), ("BT1", "battery-9v-clip"), ("M1", "dc-motor-130"))
        while left := choices(bus, "U1"):
            assert bus.dispatch("part.power", left[0].payload).ok
        assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, "U1")[0].payload).ok
        numbers = {name: number for number, name in catalog_part(driver).pin_names}
        for pin, end in enumerate(ends, 1):
            assert bus.dispatch("net.add", AddNetPayload(
                name=f"M{pin}", net_class="signal", nodes=(NetNode("U1", numbers[end]), NetNode("M1", str(pin))))).ok
        (report,) = detect_mcus(bus.document, LOOKUP)
        assert [device.kind for device in report.devices] == ["bridge"]
        simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U90": board_test(report)})
        seen = set()
        for tenth in range(1, 26):
            simulation.advance(tenth / 10)
            reading = simulation.reading("U1")
            assert reading is not None
            seen.add(reading.state)
        assert {"forwards", "backwards"} <= seen, driver
        assert ": turns" in simulation.chips["U90"].take_sent().decode()


def test_a_ccs811_wired_by_hand_is_offered_the_ground_its_wake_pin_wants() -> None:
    bus = bench(("U1", "arduino-nano"), ("X1", "adafruit-ccs811"))
    power(bus, "X1", "+5V")
    # Its board holds !WAKE high, and it hears nobody until that pin is low.
    assert {"X1.3", "X1.6"} <= set(nets(bus)["GND"])
    ground = next(net for net in bus.document.nets if net.name == "GND")
    assert bus.dispatch("net.disconnect", DisconnectPinsPayload(id=ground.id, nodes=(NetNode("X1", "6"),))).ok
    (choice,) = choices(bus, "X1")
    assert choice.name == "GND" and bus.dispatch("part.power", choice.payload).ok
    assert {"X1.3", "X1.6"} <= set(nets(bus)["GND"])


@pytest.mark.parametrize(("driver", "held"), [("pololu-a4988", {"9"}), ("pololu-drv8825", {"9", "11"})])
def test_a_stepper_driver_wired_by_the_menu_is_awake_and_turns_and_has_its_capacitor(
    driver: str, held: set[str],
) -> None:
    """RESET and SLEEP open is a driver that does nothing: a DRV8825 pulls both down."""
    bus = bench(("U90", "arduino-nano"), ("U1", driver), ("BT1", "battery-9v-clip"))
    logic = choices(bus, "U1")
    assert [one.name for one in logic] == ["+5V", "3V3"]
    power(bus, "U1", "+5V")
    assert {f"U1.{pin}" for pin in held} <= set(nets(bus)["+5V"])
    (motor,) = choices(bus, "U1")
    assert [part.value for part in motor.payload.parts] == ["100uF"]
    assert bus.dispatch("part.power", motor.payload).ok and choices(bus, "U1") == ()
    assert {"C1.1", "U1.2"} <= set(nets(bus)["V+"]) and "C1.2" in nets(bus)["GND"]
    assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, "U1")[0].payload).ok
    (report,) = detect_mcus(bus.document, LOOKUP)
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U90": board_test(report)})
    simulation.advance(1.0)
    reading = simulation.reading("U1")
    assert reading is not None and (reading.turned or 0.0) > 90 and not simulation.findings


def test_a_second_driver_takes_the_first_one_s_capacitor_and_pins_wired_by_hand_stay() -> None:
    bus = bench(("U90", "arduino-nano"), ("U1", "pololu-a4988"), ("U2", "pololu-a4988"), ("BT1", "battery-9v-clip"))
    assert bus.dispatch("net.add", AddNetPayload(
        name="AWAKE", net_class="signal", nodes=(NetNode("U2", "9"), NetNode("U2", "11")))).ok
    for ref in ("U1", "U2"):
        while left := choices(bus, ref):
            assert bus.dispatch("part.power", left[0].payload).ok
    assert [part.ref for part in circuit_parts(bus.document) if part.ref[0] == "C"] == ["C1"]
    assert set(nets(bus)["AWAKE"]) == {"U2.9", "U2.11"} and "U1.9" in nets(bus)["+5V"]


def test_an_esp_01_is_enabled_and_not_put_on_a_nano_s_weak_3v3() -> None:
    assert choices(bench(("U90", "arduino-nano"), ("U1", "esp-01")), "U1") == ()
    bus = bench(("U90", "esp32-devkitc"), ("U1", "esp-01"))
    power(bus, "U1", "3V3")
    assert {"U1.6", "U1.8"} <= set(nets(bus)["3V3"])


def test_a_servo_board_s_chip_and_its_servos_have_a_supply_each() -> None:
    bus = bench(("U90", "arduino-nano"), ("U1", "pca9685-servo-driver"))
    power(bus, "U1", "+5V")
    # The servos' is never what a controller has left.
    assert "U1.2" in nets(bus)["+5V"] and "U1.1" not in nets(bus)["+5V"] and choices(bus, "U1") == ()


@pytest.mark.parametrize(("id_", "supply", "ground", "left", "goes_to"), [
    ("pololu-a4988", "14", "4", {"9"}, "+5V"), ("adafruit-ccs811", "1", "3", {"6"}, "GND"),
])
def test_a_part_wired_by_hand_and_held_off_by_an_open_pin_is_switched_on_in_one_step(
    id_: str, supply: str, ground: str, left: set[str], goes_to: str,
) -> None:
    bus = bench(("U90", "arduino-nano"), ("U1", id_))
    number = {name: pin for pin, name in catalog_part("arduino-nano").pin_names}
    for name, kind, here, there in (("+5V", "power", supply, "+5V"), ("GND", "ground", ground, "GND")):
        assert bus.dispatch("net.add", AddNetPayload(
            name=name, net_class=kind, nodes=(NetNode("U1", here), NetNode("U90", number[there])))).ok
    (found,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "pin-holds-it-off"]
    assert {node.pin for node in found.pins} == left
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule=found.rule, refs=found.refs)
    assert fix.label_key == "Switch It On" and bus.dispatch(fix.command_type, fix.payload).ok
    assert {f"U1.{pin}" for pin in left} <= set(nets(bus)[goes_to])
    assert "pin-holds-it-off" not in {one.rule for one in run_erc(bus.document, LOOKUP)}


@pytest.mark.parametrize(("id_", "high", "low"), [
    ("74hc595", {"SRCLR"}, {"OE"}), ("74hc165", set(), {"CLKINH"}), ("74hc245", set(), {"OE"}),
    ("74hc138", {"G1"}, {"~G2A", "~G2B"}), ("74hc4051", set(), {"~E", "VEE"}), ("mcp3008", {"VREF"}, set()),
    ("cd4017", set(), {"INH", "RESET"}), ("cd4060", set(), {"RESET"}),
])
def test_a_logic_chip_is_powered_with_the_pins_that_switch_it_on(id_: str, high: set[str], low: set[str]) -> None:
    bus = bench(("U90", "arduino-nano"), ("U1", id_))
    number = {name: pin for pin, name in catalog_part(id_).pin_names}
    power(bus, "U1", "+5V")
    assert {f"U1.{number[name]}" for name in high} <= set(nets(bus)["+5V"])
    assert {f"U1.{number[name]}" for name in low} <= set(nets(bus)["GND"])
    assert choices(bus, "U1") == ()


def test_a_shift_register_wired_by_hand_gets_both_of_its_open_pins_at_once() -> None:
    bus = bench(("U90", "arduino-nano"), ("U1", "74hc595"))
    for name, kind, here, there in (("+5V", "power", "16", "8"), ("GND", "ground", "8", "4")):
        assert bus.dispatch("net.add", AddNetPayload(
            name=name, net_class=kind, nodes=(NetNode("U1", here), NetNode("U90", there)))).ok
    found = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "pin-holds-it-off"]
    assert [one.message.split(" left open")[0] for one in found] == [
        "U1 cannot be relied on with SRCLR", "U1 cannot be relied on with OE"]
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule=found[0].rule, refs=found[0].refs)
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert "U1.10" in nets(bus)["+5V"] and "U1.13" in nets(bus)["GND"]
    assert "pin-holds-it-off" not in {one.rule for one in run_erc(bus.document, LOOKUP)}


def test_a_multiplexer_beside_a_negative_supply_keeps_its_vee_for_that() -> None:
    bus = bench(("U90", "arduino-nano"), ("U1", "74hc4051"), ("U2", "tl072"))
    assert bus.dispatch("net.add", AddNetPayload(name="-5V", net_class="power", voltage_v=-5.0, nodes=(NetNode("U2", "4"),))).ok
    power(bus, "U1", "+5V")
    assert "U1.7" not in nets(bus)["GND"] and "U1.6" in nets(bus)["GND"]


def test_the_board_s_own_test_turns_a_geared_stepper_a_quarter_and_back() -> None:
    bus = bench(("U90", "arduino-nano"), ("U1", "uln2003-board"))
    power(bus, "U1", "+5V")
    assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, "U1")[0].payload).ok
    (report,) = detect_mcus(bus.document, LOOKUP)
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U90": board_test(report)})
    stood = []
    for fifth in range(1, 21):
        simulation.advance(fifth / 5)
        reading = simulation.reading("U1")
        assert reading is not None and reading.turned is not None
        stood.append(reading.turned)
    assert max(abs(at) for at in stood) > 75 and abs(stood[-1]) < 2 and not simulation.findings


def test_a_ready_pair_of_motors_turns_both_ways_from_a_cell_of_its_own() -> None:
    bus = bench(("U90", "arduino-nano"))
    with_block(bus, "two-motors")
    # A cell's 3.7 V is near enough to a Nano's 3.3 V to be called the same, and no motor goes on that.
    assert not on(nets(bus), "+3V7")
    (found,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "no-power-entry"]
    assert found.message.startswith("Nothing brings +3V7 onto the board")
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="no-power-entry", refs=("U1",))
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert next(part.value for part in circuit_parts(bus.document) if part.ref == "BT1") == "LiPo 3.7V"
    (signals,) = signal_choices(bus.document, LOOKUP, "U1")
    assert bus.dispatch("part.power", signals.payload).ok and not run_erc(bus.document, LOOKUP)
    (report,) = detect_mcus(bus.document, LOOKUP)
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U90": board_test(report)})
    turned: dict[str, set[bool]] = {"M1": set(), "M2": set()}
    for tenth in range(1, 60):
        simulation.advance(tenth / 10)
        for ref, ways in turned.items():
            reading = simulation.reading(ref)
            if reading is not None and reading.volts is not None and abs(reading.volts) > 2:
                ways.add(reading.volts > 0)
    assert turned == {"M1": {True, False}, "M2": {True, False}}
    assert not simulation.findings


@pytest.mark.parametrize("part", ["servo-header", "sensor-board-3pin", "sensor-board-4pin"])
def test_what_is_printed_minus_is_joined_to_ground_and_missed_when_it_is_not(part: str) -> None:
    """The one click that fed a servo joined its + and left its - in the air."""
    bus = bench(("U90", "arduino-nano"), ("U1", part), ("LED1", "led-5mm"))
    assert bus.dispatch("net.add", AddNetPayload(name="+5V", net_class="power", nodes=(NetNode("U90", "8"), NetNode("U1", "2")))).ok
    assert bus.dispatch("net.add", AddNetPayload(name="GND", net_class="ground", nodes=(NetNode("U90", "4"), NetNode("LED1", "2")))).ok
    (found,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "supply-unconnected"]
    assert found.pins == (NetNode("U1", "3"),) and found.refs == ("U1",)
    bus = bench(("U90", "arduino-nano"), ("U1", part))
    assert bus.dispatch("part.power", choices(bus, "U1")[0].payload).ok
    assert {"U90.4"} < nets(bus)["GND"] and "supply-unconnected" not in {one.rule for one in run_erc(bus.document, LOOKUP)}


def test_a_servo_board_answers_and_is_told_from_a_current_sensor_at_its_address() -> None:
    bus = bench(("U90", "arduino-nano"), ("U1", "pca9685-servo-driver"), ("U2", "adafruit-ina219"))
    for ref in ("U1", "U2"):
        power(bus, ref, choices(bus, ref)[0].name)
        if ref == "U2":
            assert "i2c-same-address" not in {one.rule for one in run_erc(bus.document, LOOKUP)}
        assert bus.dispatch("part.power", bus_choices(bus.document, LOOKUP, ref)[0].payload).ok
    assert "i2c-same-address" in {one.rule for one in run_erc(bus.document, LOOKUP)}
    alone = bench(("U90", "arduino-nano"), ("U1", "pca9685-servo-driver"))
    power(alone, "U1", choices(alone, "U1")[0].name)
    assert alone.dispatch("part.power", bus_choices(alone.document, LOOKUP, "U1")[0].payload).ok
    (report,) = detect_mcus(alone.document, LOOKUP)
    run = Simulation(alone.document, LOOKUP, window=1.0, programs={"U90": board_test(report)})
    run.advance(2.0)
    assert "answers at 0x40" in run.chips["U90"].take_sent().decode()


@pytest.mark.parametrize(("id_", "brought", "rail"), [
    ("l293d", "4xAA", "+6V"), ("sparkfun-tb6612fng", "4xAA", "+6V"), ("adafruit-drv8871", "DC IN", "+9V"),
    ("pololu-a4988", "DC IN", "+12V"), ("pololu-drv8825", "DC IN", "+12V")])
def test_a_driver_with_nothing_for_its_motor_says_so_and_is_brought_a_supply(id_: str, brought: str, rail: str) -> None:
    """A TB6612 joined to a Nano and to nothing else had not a word said of it, and no motor turns on that."""
    bus = bench(("A1", "arduino-nano"), ("U1", id_))
    while left := choices(bus, "U1"):
        assert bus.dispatch("part.power", left[0].payload).ok
    assert bus.dispatch("part.power", signal_choices(bus.document, LOOKUP, "U1")[0].payload).ok
    (missing,) = [one for one in run_erc(bus.document, LOOKUP) if "so what it drives has no supply" in one.message]
    assert missing.rule == "supply-unconnected"
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="supply-unconnected", refs=missing.refs)
    assert fix.label_key == "Bring the Power In" and bus.dispatch(fix.command_type, fix.payload).ok
    (part,) = [one for one in circuit_parts(bus.document) if one.symbol == "battery" or one.value == "DC IN"]
    assert part.value == brought and f"{part.ref}.1" in nets(bus)[rail]
    # The controller's ground is the driver's, and a stepper driver has its capacitor.
    assert {f"{part.ref}.2", "A1.4"} <= nets(bus)["GND"]
    assert ("C1.1" in nets(bus)[rail]) == (rail == "+12V")
    while left := choices(bus, "U1"):
        assert bus.dispatch("part.power", left[0].payload).ok
    assert not run_erc(bus.document, LOOKUP)


def test_a_driver_on_a_battery_already_is_brought_no_second_one() -> None:
    bus = bench(("A1", "arduino-nano"), ("U1", "l293d"), ("BT1", "battery-9v-clip"))
    assert bus.dispatch("part.power", choices(bus, "U1")[0].payload).ok
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="supply-unconnected", refs=("U1",))
    assert fix.label_key == "Connect Its Power"
    assert bus.dispatch(fix.command_type, fix.payload).ok
    assert suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="supply-unconnected", refs=("U1",)) == ()


@pytest.mark.parametrize(("supply", "pin"), [("5V", "VCC"), ("9V", "RAW"), ("12V", "RAW")])
def test_a_pro_mini_takes_its_supply_where_its_maker_says(supply: str, pin: str) -> None:
    """It has no USB, and was offered nothing at all: a ready circuit on one had no ground either."""
    from .test_simulation import circuit, pins_of, stock

    u = pins_of("sparkfun-pro-mini")
    doc = circuit([stock("J1", "power-header-2", supply), stock("U1", "sparkfun-pro-mini"), stock("R1", "gl5528")],
                  **{f"P{supply}": "J1.1 R1.1"}, GND="J1.2 R1.2")
    choices = power_choices(doc, LOOKUP, "U1")
    assert choices[0].payload.wirings[0].nodes == (NetNode("U1", u[pin]),)
    assert {node.pin for node in choices[0].payload.wirings[1].nodes} >= {u["GND"]}
