"""A part's signal pins on free pins of a controller in one step, and what is never picked."""

from __future__ import annotations

import pytest

from perfboard_studio import signalpin
from perfboard_studio.boardtester import board_test
from perfboard_studio.catalog import catalog_part
from perfboard_studio.command import CommandBus
from perfboard_studio.commands import AddNetPayload, AddPartPayload
from perfboard_studio.erc import run_erc
from perfboard_studio.firmware import detect_mcus
from perfboard_studio.leadwiring import GIVERS
from perfboard_studio.model import NetClass, NetNode
from perfboard_studio.signalpin import _TOGETHER, SignalChoice, signal_choices
from perfboard_studio.simulation import Simulation
from perfboard_studio.system import circuit_parts
from perfboard_studio.testcode import DEVICE_PINS, SECOND_DEVICE

from .test_powerup import LOOKUP, bench, choices


def offered(bus: CommandBus, ref: str) -> tuple[SignalChoice, ...]:
    return signal_choices(bus.document, LOOKUP, ref)


def join(bus: CommandBus, ref: str) -> dict[str, str]:
    (choice,) = offered(bus, ref)
    result = bus.dispatch("part.power", choice.payload)
    assert result.ok, result
    return dict(choice.pairs)


def test_parts_are_given_free_pins_one_after_another() -> None:
    bus = bench(("U1", "arduino-nano"), ("U2", "dht22"), ("U3", "hc-sr04"), ("U4", "lm35"),
                ("J1", "ky-023-joystick"))
    assert join(bus, "U2") == {"DATA": "D2"}
    assert join(bus, "U3") == {"TRIG": "D3", "ECHO": "D4"}
    assert join(bus, "U4") == {"VOUT": "A0"}
    assert join(bus, "J1") == {"VRx": "A1", "VRy": "A2", "SW": "D5"}
    assert {net.name for net in bus.document.nets} == {
        "U2_DATA", "U3_TRIG", "U3_ECHO", "U4_VOUT", "J1_VRx", "J1_VRy", "J1_SW"}
    assert not offered(bus, "U2")
    bus.undo()
    assert not any(net.name.startswith("J1") for net in bus.document.nets) and offered(bus, "J1")


def test_only_what_has_no_wire_yet_is_wired() -> None:
    bus = bench(("U1", "arduino-nano"), ("U3", "hc-sr04"))
    trig = next(p.number for p in LOOKUP(catalog_part("hc-sr04").footprint_id).pins[1:2])
    assert bus.dispatch("net.add", AddNetPayload(
        name="U3_ECHO", net_class="signal", nodes=(NetNode("U3", trig), NetNode("U1", "9")))).ok
    assert join(bus, "U3") == {"ECHO": "D3"}
    assert "U3_ECHO_2" in {net.name for net in bus.document.nets}


def test_what_no_pin_is_left_for_is_said_once_and_only_while_that_is_why() -> None:
    def told(bus: CommandBus) -> dict[str, tuple[str, ...]]:
        return {one.rule: one.refs for one in run_erc(bus.document, LOOKUP) if one.rule in (
            "no-pin-left", "part-not-joined", "part-unconnected")}

    # A keypad and four relays take twelve pins, which is one too few for a card reader.
    bus = bench(("U1", "arduino-nano"), ("J1", "keypad-4x4"), ("J2", "relay-module-4ch"), ("J3", "rc522-module"), ("J4", "servo-header"))
    for ref in ("J2", "J3", "J4"):
        assert bus.dispatch("part.power", choices(bus, ref)[0].payload).ok
    assert "no-pin-left" not in told(bus)
    join(bus, "J1")
    join(bus, "J2")
    assert not offered(bus, "J3")
    assert told(bus)["no-pin-left"] == ("J3", "U1") and "part-not-joined" in told(bus), "the servo still has a pin to go on"
    join(bus, "J4")
    assert told(bus) == {"no-pin-left": ("J3", "U1")}
    # Three inputs of a Pico read a voltage.
    knobs = bench(("U1", "raspberry-pi-pico"), *((f"RV{n}", "rv09-pot") for n in range(1, 6)))
    for n in range(1, 4):
        join(knobs, f"RV{n}")
    assert told(knobs) == {"no-pin-left": ("RV4", "RV5", "U1")}
    (said,) = [one.message for one in run_erc(knobs.document, LOOKUP) if one.rule == "no-pin-left"]
    assert said == "U1 has no free pin left for RV4 and RV5."
    knobs.undo()
    assert "no-pin-left" not in told(knobs)


@pytest.mark.parametrize("chip", sorted(GIVERS))
def test_the_serial_port_and_the_i2c_are_left_alone_and_d13_goes_last(chip: str) -> None:
    digital, analog = GIVERS[chip].digital, GIVERS[chip].analog
    names = {name.upper() for _number, name in catalog_part(chip).pin_names}
    assert {*digital, *analog} <= names and len(set(digital)) == len(digital)
    if chip not in ("arduino-nano", "atmega328p", "sparkfun-pro-mini", "sparkfun-pro-micro"):
        return
    assert not {"D0/RX", "D1/TX", "RXD", "TXD", "RXI", "TXO", "A4", "A5", "PC4", "PC5",
                "D2/SDA", "D3/SCL"} & {*digital, *analog}
    assert not {"A6", "A7"} & set(digital)
    if chip != "sparkfun-pro-micro":
        assert digital[-1] in ("D13", "SCK")


def test_nothing_is_offered_without_room_or_to_a_part_that_is_half_a_circuit() -> None:
    bus = bench(("U1", "arduino-nano"), ("K1", "keypad-4x4"), ("K2", "keypad-4x4"),
                ("K3", "keypad-4x4"), ("M1", "dc-motor-130"), ("R1", "gl5528"), ("RV1", "rv09-pot"))
    assert len(join(bus, "K1")) == len(join(bus, "K2")) == 8
    for ref in ("K3", "M1", "U1"):
        assert not offered(bus, ref), ref
    # What reads as a voltage still has the two pins that do nothing else.
    assert join(bus, "R1") == {"2": "A6"} and join(bus, "RV1") == {"W": "A7"}
    three_volts = bench(("U1", "esp32-devkit-v1"), ("U2", "hc-sr04"))
    assert not offered(three_volts, "U2")


def test_the_parts_named_are_the_ones_the_board_s_own_test_asks() -> None:
    for id_, (digital, analog) in signalpin._SIGNALS.items():
        names = {name for _number, name in catalog_part(id_).pin_names}
        assert {*digital, *analog} <= names, id_
        kind, asked = DEVICE_PINS[id_]
        also = {SECOND_DEVICE[id_][1]} if id_ in SECOND_DEVICE else set()
        assert set(asked) | also == {*digital, *analog}, id_
        assert set(asked) <= set(analog if kind == "analog" else digital), id_


#: What only a hand turning it, or a pull-up, makes it say.
_QUIET = {"ky-040-encoder", "keypad-4x4", "tsop38238", "a3144", "ds18b20"}


@pytest.mark.parametrize("id_", sorted(set(signalpin._SIGNALS) - _QUIET))
def test_a_part_wired_by_the_menu_alone_is_tried(id_: str) -> None:
    """The supply, the signals, the ready program and the simulator's model, in three clicks."""
    # The battery is for the motor drivers: some do not start at 5 V, and some want it as well.
    bus = bench(("U1", "arduino-nano"), ("BT1", "battery-9v-clip"), ("X1", id_))
    power = choices(bus, "X1")
    # An L298N board's supply is on its own screw terminals.
    assert power or id_ == "l298n-board"
    while power:
        assert bus.dispatch("part.power", power[0].payload).ok
        power = choices(bus, "X1")
    join(bus, "X1")
    (report,) = detect_mcus(bus.document, LOOKUP)
    program = board_test(report)
    assert program is not None
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U1": program})
    simulation.advance(4.0)
    said = simulation.chips["U1"].take_sent().decode()
    assert "X1" in said and "no answer" not in said, said


@pytest.mark.parametrize(("sensor", "pin"), [("dht11", "DATA"), ("dht22", "DATA"), ("ds18b20", "DQ")])
@pytest.mark.parametrize("chip", ["arduino-nano", "raspberry-pi-pico"])
def test_a_sensor_that_only_pulls_its_wire_down_brings_the_resistor_that_holds_it_up(
    chip: str, sensor: str, pin: str,
) -> None:
    bus = bench(("U1", chip), ("U2", sensor))
    # Before it has a supply there is nothing to hold it up to, and no 3.3 V pin is offered it.
    assert [one.payload.parts for one in offered(bus, "U2")] == ([()] if chip == "arduino-nano" else [])
    supply = choices(bus, "U2")[0]
    assert bus.dispatch("part.power", supply.payload).ok
    (choice,) = signal_choices(bus.document, LOOKUP, "U2")
    assert [(one.ref, one.value) for one in choice.payload.parts] == [("R1", "4.7k")]
    join(bus, "U2")
    nets = {net.name: {f"{node.component_ref}.{node.pin}" for node in net.nodes} for net in bus.document.nets}
    assert len(nets[f"U2_{pin}"]) == 3 and "R1.2" in nets[f"U2_{pin}"] and "R1.1" in nets[supply.name]
    assert not {one.rule for one in run_erc(bus.document, LOOKUP)} & {"no-pull-up", "signal-too-high"}
    bus.undo()
    assert not any(part.ref == "R1" for part in circuit_parts(bus.document))


def test_a_part_with_its_supply_and_no_other_wire_is_told_of_until_one_is_joined() -> None:
    def told(bus: CommandBus) -> list[str]:
        return [one.message for one in run_erc(bus.document, LOOKUP) if one.rule == "part-not-joined"]

    bus = bench(("U1", "sparkfun-pro-mini"), ("U2", "ssd1306-i2c-gnd-vcc"), ("U3", "hc-sr04"),
                ("J1", "ky-023-joystick"))
    assert told(bus) == []  # nothing has its supply yet
    for ref in ("U2", "U3", "J1"):
        assert bus.dispatch("part.power", choices(bus, ref)[0].payload).ok
    said = "{} has its supply, but U1 cannot use it yet: {} still to be joined."
    assert sorted(told(bus)) == [
        said.format("J1", "SW, VRx and VRy"), said.format("U2", "SDA and SCL"), said.format("U3", "TRIG and ECHO")]
    join(bus, "U3")
    pins = {name: NetNode("J1", number) for number, name in catalog_part("ky-023-joystick").pin_names}
    assert bus.dispatch("net.add", AddNetPayload(
        name="X", net_class="signal", nodes=(pins["VRx"], NetNode("U1", "16")))).ok
    # A Pro Mini's own SDA and SCL are not among its header pins, so the display stays to be done.
    assert told(bus) == [said.format("U2", "SDA and SCL")]
    # With no controller in the design there is nobody to join them to.
    assert told(bench(("U2", "ssd1306-i2c-gnd-vcc"), ("U3", "hc-sr04"))) == []


def joined(bus: CommandBus, name: str, *nodes: str, net_class: NetClass = "signal") -> None:
    assert bus.dispatch("net.add", AddNetPayload(name=name, net_class=net_class, nodes=tuple(
        NetNode(*node.split(".")) for node in nodes))).ok


def lit(value: str = "LED", *, resistor_first: bool = False, chip: str = "arduino-nano") -> CommandBus:
    """An LED on ground through its resistor, or with that on the other side, beside a controller."""
    bus = bench(("U1", chip))
    assert bus.dispatch("part.add", AddPartPayload(ref="D1", footprint_id="led-5mm", value=value)).ok
    assert bus.dispatch("part.add", AddPartPayload(ref="R1", footprint_id="r-axial-4", value="330")).ok
    joined(bus, "LED", "R1.2", "D1.1" if resistor_first else "D1.2")
    joined(bus, "GND", "U1.4", "D1.2" if resistor_first else "R1.1", net_class="ground")
    return bus


@pytest.mark.parametrize("value", ["LED", "Green", "kırmızı LED", ""])
@pytest.mark.parametrize("resistor_first", [False, True])
def test_an_led_on_ground_with_its_resistor_waits_for_a_pin(value: str, resistor_first: bool) -> None:
    bus = lit(value, resistor_first=resistor_first)
    (found,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "part-not-joined"]
    assert found.message == (
        f"D1 is wired but for what switches it: join {'R1' if resistor_first else 'A'} to a pin of U1.")
    assert join(bus, "D1") == {"A": "D3"}  # One that can dim it.
    nets = {net.name: {f"{node.component_ref}.{node.pin}" for node in net.nodes} for net in bus.document.nets}
    assert nets["D1_LED"] == {"U1.11", "R1.1" if resistor_first else "D1.1"}
    assert not offered(bus, "D1") and not [one for one in run_erc(bus.document, LOOKUP) if one.rule == "part-not-joined"]


def test_an_led_nothing_limits_and_one_something_lights_are_offered_no_pin() -> None:
    bus = bench(("U1", "arduino-nano"), ("D1", "led-5mm"))
    joined(bus, "GND", "U1.4", "D1.2", net_class="ground")
    assert not offered(bus, "D1"), "it would burn"
    bus = lit()
    joined(bus, "IN", "D1.1", "U1.9")
    assert not offered(bus, "D1")
    bus = bench(("U1", "arduino-nano"))
    assert bus.dispatch("part.add", AddPartPayload(ref="D1", footprint_id="led-5mm", value="BPW34")).ok
    assert not offered(bus, "D1"), "a photodiode in an LED's case"


@pytest.mark.parametrize("low", ["1", "2"])
def test_a_button_on_ground_is_read_whichever_side_that_is(low: str) -> None:
    bus = bench(("U1", "arduino-nano"))
    assert bus.dispatch("part.add", AddPartPayload(ref="SW1", footprint_id="sw-tactile-6x6", value="START")).ok
    joined(bus, "GND", "U1.4", f"SW1.{low}", net_class="ground")
    other = {"1": "2", "2": "1"}[low]
    joined(bus, "GO", f"SW1.{other}")
    (found,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "part-not-joined"]
    assert found.message.startswith("SW1 is wired but for what reads it: join ")
    assert list(join(bus, "SW1").values()) == ["D2"]
    assert next({f"{node.component_ref}.{node.pin}" for node in net.nodes} for net in bus.document.nets
                if net.name == "GO") == {"U1.9", f"SW1.{other}"}


def test_a_part_that_only_powers_is_not_told_of() -> None:
    assert not any(one.rule == "part-not-joined" for one in run_erc(
        bench(("U1", "arduino-nano"), ("M1", "dc-motor-130"), ("RV1", "rv09-pot")).document, LOOKUP))


@pytest.mark.parametrize("chip", ["arduino-nano", "raspberry-pi-pico", "esp32-devkit-v1", "nodemcu-devkit-1.0"])
@pytest.mark.parametrize("id_", ["hc-05", "hc-06", "hc-12"])
def test_a_serial_module_hears_no_more_than_3_3_volts(chip: str, id_: str) -> None:
    bus = bench(("U1", chip), ("J1", id_))
    assert bus.dispatch("part.power", choices(bus, "J1")[0].payload).ok
    (choice,) = signal_choices(bus.document, LOOKUP, "J1")
    pairs = join(bus, "J1")
    nets = {net.name: {f"{node.component_ref}.{node.pin}" for node in net.nodes} for net in bus.document.nets}
    if chip == "arduino-nano":
        assert pairs == {"TXD": "D2", "RXD": "D3"}
        assert [part.value for part in choice.payload.parts] == ["1k", "2k"]
        assert nets["J1_RXD_5V"] > {"R1.1"} and {"R1.2", "R2.1"} < nets["J1_RXD"] and "R2.2" in nets["GND"]
    else:
        assert choice.payload.parts == () and len(nets["J1_RXD"]) == 2
    assert not {one.rule for one in run_erc(bus.document, LOOKUP)} & {"signal-too-high", "part-not-joined"}


def test_a_pro_micro_hears_a_serial_module_only_where_its_library_can() -> None:
    bus = bench(("U1", "sparkfun-pro-micro"), ("J1", "gy-neo6mv2"), ("J2", "hc-05"))
    # Nobody has said that this one is the 5 V kind, so what a module may hear is not known.
    assert offered(bus, "J2") == ()
    assert join(bus, "J1") == {"TX": "D8"}


@pytest.mark.parametrize("id_", sorted(signalpin._UNASKED))
def test_the_rest_name_pins_the_part_has_and_are_joined_whole(id_: str) -> None:
    digital, analog = signalpin._UNASKED[id_]
    names = {name for _number, name in catalog_part(id_).pin_names}
    assert {*digital, *analog} <= names
    assert id_ not in DEVICE_PINS or id_ == "sparkfun-ad8232"
    # An AVR has no I2S for the amplifier.
    bus = bench(("U1", "esp32-devkitc" if id_ == "adafruit-max98357" else "arduino-nano"), ("X1", id_))
    if power := choices(bus, "X1"):
        assert bus.dispatch("part.power", power[0].payload).ok
        # Its ground is in the same step.
        assert any(net.net_class == "ground" and any(node.component_ref == "X1" for node in net.nodes)
                   for net in bus.document.nets)
        assert "part-not-joined" in {one.rule for one in run_erc(bus.document, LOOKUP)}
    assert set(join(bus, "X1")) == {*digital, *analog, *_TOGETHER.get(id_, ())}
    assert "part-not-joined" not in {one.rule for one in run_erc(bus.document, LOOKUP)}


def test_a_motor_driver_takes_the_motor_s_supply_and_the_board_the_other() -> None:
    bus = bench(("U1", "arduino-nano"), ("J1", "dc-jack-panel"), ("U2", "adafruit-drv8871"), ("U3", "uln2003-board"))
    assert choices(bus, "U3")[0].volts == 5.0
    # 5 V does not start it: the jack is what it is offered, and its ground is everybody's.
    (motor,) = choices(bus, "U2")
    assert motor.source == "J1" and bus.dispatch("part.power", motor.payload).ok
    assert join(bus, "U2") == {"IN1": "D3", "IN2": "D5"}


def test_an_mp3_player_hears_a_nano_over_resistors_and_an_rs_485_module_turns_round_on_one_pin() -> None:
    bus = bench(("U1", "arduino-nano"), ("U2", "dfplayer-mini"), ("U3", "max485-module"))
    for ref in ("U2", "U3"):
        assert bus.dispatch("part.power", choices(bus, ref)[0].payload).ok
    assert join(bus, "U2") == {"TX": "D2", "RX": "D3"}
    assert [part.value for part in circuit_parts(bus.document) if part.ref[0] == "R"] == ["1k", "2k"]
    turned = join(bus, "U3")
    assert turned["DE"] == turned["RE"] and len(set(turned.values())) == 3
    assert not {one.rule for one in run_erc(bus.document, LOOKUP)} & {
        "part-not-joined", "signal-too-high", "signal-too-high-for-part"}


def test_an_rs_485_module_s_5_v_come_down_on_the_way_to_an_esp32() -> None:
    bus = bench(("U1", "esp32-devkitc"), ("U2", "max485-module"))
    assert choices(bus, "U2")[0].volts == 5.0
    assert bus.dispatch("part.power", choices(bus, "U2")[0].payload).ok
    join(bus, "U2")
    assert [part.value for part in circuit_parts(bus.document) if part.ref[0] == "R"] == ["1k", "2k"]
    assert "signal-too-high" not in {one.rule for one in run_erc(bus.document, LOOKUP)}


def test_an_i2s_amplifier_is_offered_where_there_is_i2s() -> None:
    def pins(chip: str) -> dict[str, str] | None:
        bus = bench(("U1", chip), ("U2", "adafruit-max98357"))
        assert bus.dispatch("part.power", choices(bus, "U2")[0].payload).ok
        # Nobody is told to join what this controller cannot play to.
        assert ("part-not-joined" in {one.rule for one in run_erc(bus.document, LOOKUP)}) == bool(
            signal_choices(bus.document, LOOKUP, "U2"))
        return join(bus, "U2") if signal_choices(bus.document, LOOKUP, "U2") else None

    assert pins("arduino-nano") is None and pins("nodemcu-devkit-1.0") is None
    assert pins("esp32-devkitc")
    pico = pins("raspberry-pi-pico")
    # The RP2040 has its word select on the pin after the bit clock's, and nowhere else.
    assert pico is not None and int(pico["LRC"][2:]) == int(pico["BCLK"][2:]) + 1
