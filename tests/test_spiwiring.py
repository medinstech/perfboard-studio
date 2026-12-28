"""A display, a card socket, a reader or a radio on a controller's SPI, in one step."""

from __future__ import annotations

from collections import Counter

import pytest

from perfboard_studio import spiwiring
from perfboard_studio.boardtester import board_test
from perfboard_studio.catalog import catalog_part
from perfboard_studio.commands import AddNetPayload, ConnectPinsPayload, DisconnectPinsPayload
from perfboard_studio.erc import run_erc
from perfboard_studio.firmware import detect_mcus, generate_arduino_smoke_test
from perfboard_studio.leadwiring import GIVERS
from perfboard_studio.model import NetNode
from perfboard_studio.powerup import bus_choices, power_choices
from perfboard_studio.quickfix import suggest_quick_fixes
from perfboard_studio.siglevel import TAKES_3V3
from perfboard_studio.signalpin import signal_choices, unjoined
from perfboard_studio.simbus import ColourScreen, DotScreen
from perfboard_studio.simulation import Simulation
from perfboard_studio.system import circuit_parts

from .test_powerup import LOOKUP, CommandBus, bench, nets


def supplied(bus: CommandBus, *refs: str) -> None:
    for ref in refs:
        while given := power_choices(bus.document, LOOKUP, ref):
            assert bus.dispatch("part.power", given[0].payload).ok


def joined(bus: CommandBus, ref: str) -> dict[str, str]:
    (one,) = signal_choices(bus.document, LOOKUP, ref)
    done = bus.dispatch("part.power", one.payload)
    assert done.ok and done.description == f"Connect {ref} to {one.controller}"
    return dict(one.pairs)


@pytest.mark.parametrize("chip", spiwiring._PORTS)
def test_every_pin_named_is_on_the_part(chip: str) -> None:
    names = {name for _number, name in catalog_part(chip).pin_names}
    port = spiwiring._PORTS[chip]
    assert {port.clock, port.out, port.back, *port.first} <= names
    assert port.only or set(port.first) <= set(GIVERS[chip].digital)


@pytest.mark.parametrize("id_", spiwiring._TALKS)
def test_every_pin_of_a_part_s_spi_is_on_it(id_: str) -> None:
    names = {name for _number, name in catalog_part(id_).pin_names}
    assert set(spiwiring.spi_pins(id_)) | ({spiwiring._TALKS[id_].lamp} - {""}) <= names


@pytest.mark.parametrize("chip", spiwiring._PORTS)
@pytest.mark.parametrize("id_", spiwiring._TALKS)
def test_a_part_is_joined_whole_or_not_offered(chip: str, id_: str) -> None:
    bus = bench(("U1", chip), ("X1", id_))
    supplied(bus, "U1", "X1")
    choices = signal_choices(bus.document, LOOKUP, "X1")
    five_volts = GIVERS[chip].volts != "+3V3"
    if chip == "arduino-nano":
        # Two resistors for each pin that takes 3.3 V, and none for a part that takes 5 V.
        (one,) = choices
        assert len(one.payload.parts) == 2 * len(TAKES_3V3.get(id_, ()))
    if not choices:
        # A radio speaks on a pin of its own, and an ESP8266 has none left to hear it on.
        assert (id_ == "adafruit-rfm9x-lora" and spiwiring._PORTS[chip].only) or five_volts
        return
    pairs = joined(bus, "X1")
    assert set(pairs) == set(spiwiring.spi_pins(id_)) and len(set(pairs.values())) == len(pairs)
    assert not {one.rule for one in run_erc(bus.document, LOOKUP)} & {
        "signal-too-high", "signal-too-high-for-part", "part-not-joined", "i2c-pins", "single-pin-net"}
    bus.undo()
    assert signal_choices(bus.document, LOOKUP, "X1") == choices


def test_two_parts_share_the_bus_and_nothing_else() -> None:
    bus = bench(("U1", "raspberry-pi-pico"), ("U2", "st7735-tft-18"), ("U3", "rc522-module"), ("U4", "micro-sd-module"))
    supplied(bus, "U2", "U3", "U4")
    assert joined(bus, "U2") == {"SCK": "GP18", "SDA": "GP19", "CS": "GP17", "A0": "GP20", "RESET": "GP21"}
    assert joined(bus, "U3") == {
        "SCK": "GP18", "MOSI": "GP19", "MISO": "GP16", "SDA": "GP22", "RST": "GP2"}
    wired = nets(bus)
    assert len(wired["SCK"]) == len(wired["MOSI"]) == 3 and len(wired["MISO"]) == 2
    # The display's light is on the 3.3 V it runs on, as its maker says.
    assert "U2.8" in wired["3V3"]
    # The card socket answers even when nobody asked it, so it is not put beside the reader.
    assert signal_choices(bus.document, LOOKUP, "U4") == ()
    assert "U4" not in {one.ref for one in unjoined(bus.document, LOOKUP)}
    (said,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "spi-held"]
    assert said.refs == ("U3", "U4", "U1") and said.message.startswith(
        "U4 holds the MISO wire of U1 even when nobody asks it, so U3 is not heard beside it.")


@pytest.mark.parametrize(("first", "then"), [("micro-sd-module", "rc522-module"), ("rc522-module", "micro-sd-module")])
def test_a_card_module_that_talks_over_the_reader_is_said_wired_or_not(first: str, then: str) -> None:
    def held(bus: CommandBus) -> list[tuple[str, ...]]:
        return [one.refs for one in run_erc(bus.document, LOOKUP) if one.rule == "spi-held"]

    card, reader = ("U2", "U3") if first == "micro-sd-module" else ("U3", "U2")
    bus = bench(("U1", "raspberry-pi-pico"), ("U2", first), ("U3", then))
    supplied(bus, "U2", "U3")
    assert held(bus) == [], "nobody is on the bus yet"
    joined(bus, "U2")
    assert held(bus) == [(reader, card, "U1")]
    # Drawn onto the same wire by hand it is no better.
    part = catalog_part(then)
    pin = next(number for number, name in part.pin_names if name == "MISO")
    wire = next(net for net in bus.document.nets if net.name == "MISO")
    assert bus.dispatch("net.connect", ConnectPinsPayload(id=wire.id, nodes=(NetNode("U3", pin),))).ok
    assert held(bus) == [(reader, card, "U1")]


@pytest.mark.parametrize("id_", ["max6675-module", "adafruit-max31855"])
@pytest.mark.parametrize("chip", ["arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico"])
def test_a_thermocouple_beside_a_card_module_gets_pins_of_its_own(chip: str, id_: str) -> None:
    """Its program moves the wires itself, so it does not need the bus."""
    bus = bench(("U1", chip), ("U2", "micro-sd-module"), ("U3", id_))
    supplied(bus, "U2", "U3")
    bused = joined(bus, "U2")
    if not signal_choices(bus.document, LOOKUP, "U3"):
        assert chip != "arduino-nano", "what it answers is as high as its supply, too high for 3.3 V"
        return
    own = joined(bus, "U3")
    assert len(set(own.values())) == 3 and not set(own.values()) & set(bused.values())
    assert not {one.rule for one in run_erc(bus.document, LOOKUP)} & {"spi-held", "part-not-joined"}


def test_a_pin_of_the_bus_that_does_something_else_is_left_alone() -> None:
    bus = bench(("U1", "arduino-nano"), ("U2", "nrf24l01"), ("D1", "led-5mm"))
    pin = next(number for number, name in catalog_part("arduino-nano").pin_names if name == "D13")
    assert bus.dispatch("net.add", AddNetPayload(name="BLINK", net_class="signal", nodes=(NetNode("U1", pin),))).ok
    assert bus.dispatch("net.connect", ConnectPinsPayload(
        id=bus.document.nets[0].id, nodes=(NetNode("D1", "1"),))).ok
    assert signal_choices(bus.document, LOOKUP, "U2") == ()


@pytest.mark.parametrize("id_", ["adafruit-bme280", "adafruit-bmp280", "adafruit-bmp280-stemma-qt"])
def test_adafruit_s_sensors_are_joined_by_the_names_they_print(id_: str) -> None:
    bus = bench(("U1", "arduino-nano"), ("U2", id_), ("U3", id_), ("U4", "gy-521"))
    supplied(bus, "U2", "U3", "U4")
    for ref in ("U4", "U2", "U3"):
        (bus_,) = bus_choices(bus.document, LOOKUP, ref)
        assert bus.dispatch("part.power", bus_.payload).ok
    sda = {number for number, name in catalog_part(id_).pin_names if name == "SDI"}.pop()
    assert {f"U2.{sda}", f"U3.{sda}"} < nets(bus)["SDA"]
    (clash,) = [one for one in run_erc(bus.document, LOOKUP) if one.rule == "i2c-same-address"]
    assert "0x77" in clash.message
    # Its board holds the address up, so what moves it is a wire to the ground.
    (fix,) = suggest_quick_fixes(bus.document, LOOKUP, group="erc", rule="i2c-same-address", refs=clash.refs)
    assert bus.dispatch(fix.command_type, fix.payload).ok
    sdo = {number for number, name in catalog_part(id_).pin_names if name == "SDO"}.pop()
    assert f"U3.{sdo}" in nets(bus)["GND"]
    assert not [one for one in run_erc(bus.document, LOOKUP) if one.rule == "i2c-same-address"]


@pytest.mark.parametrize("id_", ["adafruit-ili9341-tft", "adafruit-tft-1-14", "st7735-tft-18", "nokia-5110"])
def test_a_display_wired_by_the_menu_is_tried(id_: str) -> None:
    """The supply, the bus, the ready program and the simulator's own screen."""
    bus = bench(("U1", "arduino-nano"), ("X1", id_))
    supplied(bus, "X1")
    joined(bus, "X1")
    (report,) = detect_mcus(bus.document, LOOKUP)
    program = board_test(report)
    assert program is not None
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U1": program})
    simulation.advance(1.5)
    said = simulation.chips["U1"].take_sent().decode()
    screen = simulation.screen("X1")
    assert not simulation.findings
    if isinstance(screen, DotScreen):
        assert "squares" in said and screen.pages.count(255) == screen.pages.count(0) == 252
        return
    assert "three stripes of colour" in said and isinstance(screen, ColourScreen)
    dots = Counter(screen.pixels[at:at + 2] for at in range(0, len(screen.pixels), 2))
    assert [count for _dot, count in dots.most_common(4)][1:] == [768, 768, 768]


def on_its_spi(chip: str, *others: str) -> CommandBus:
    """An RC522 on a controller's own SPI, by the menu, and other parts with their supply."""
    bus = bench(("U1", chip), ("X1", "rc522-module"), *((f"X{n}", id_) for n, id_ in enumerate(others, 2)))
    supplied(bus, *(f"X{n}" for n in range(1, len(others) + 2)))
    joined(bus, "X1")
    return bus


def test_a_card_held_to_the_reader_says_its_number_beside_a_display_on_the_same_wires() -> None:
    bus = on_its_spi("arduino-nano", "adafruit-ili9341-tft")
    # Through the resistors of the first the second still sees that the wires are the SPI's.
    assert {"SCK": "D13", "MOSI": "D11"}.items() <= {
        {"CLK": "SCK"}.get(own, own): its for own, its in joined(bus, "X2").items()}.items()
    (report,) = detect_mcus(bus.document, LOOKUP)
    program = board_test(report)
    assert program is not None
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U1": program})
    simulation.advance(1.5)
    simulation.set_control("X1", 2.0)
    simulation.advance(4.5)
    said = simulation.chips["U1"].take_sent().decode()
    assert "X1 RC522: answers" in said and "X1 RC522: card B4 2D 96 F8" in said
    screen = simulation.screen("X2")
    assert isinstance(screen, ColourScreen) and len(set(screen.pixels)) > 2
    assert not simulation.findings


def test_a_reader_is_tried_only_where_the_spi_library_finds_it() -> None:
    def kinds(bus: CommandBus) -> set[str]:
        return {device.kind for device in detect_mcus(bus.document, LOOKUP)[0].devices}

    for chip in ("arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico"):
        bus = on_its_spi(chip)
        assert kinds(bus) == {"rfid"}
        sketch = generate_arduino_smoke_test(detect_mcus(bus.document, LOOKUP)[0])
        assert "#include <SPI.h>" in sketch and "watchCards(PIN_X1_SDA" in sketch
    # SS is an output from SPI.begin() on, and an echo drives it already.
    bus = on_its_spi("arduino-nano", "hc-sr04")
    nets_ = {net.name: net.id for net in bus.document.nets}
    select = next(net for net in bus.document.nets if net.name == "X1_SDA_5V")
    nano = next(node for node in select.nodes if node.component_ref == "U1")
    assert bus.dispatch("net.disconnect", DisconnectPinsPayload(id=nets_["X1_SDA_5V"], nodes=(nano,))).ok
    echo = next(number for number, said in catalog_part("hc-sr04").pin_names if said == "ECHO")
    d8 = next(number for number, said in catalog_part("arduino-nano").pin_names if said == "D8")
    assert bus.dispatch("net.add", AddNetPayload(name="ECHO", net_class="signal", nodes=(nano, NetNode("X2", echo)))).ok
    assert bus.dispatch("net.connect", ConnectPinsPayload(id=nets_["X1_SDA_5V"], nodes=(NetNode("U1", d8),))).ok
    assert "rfid" not in kinds(bus)


def test_a_part_of_3v3_joins_wires_another_part_has_already() -> None:
    bus = bench(("U1", "arduino-nano"), ("X1", "nrf24l01"), ("X2", "rc522-module"), ("X3", "nokia-5110"))
    supplied(bus, "X1", "X2", "X3")
    for ref in ("X1", "X2", "X3"):
        joined(bus, ref)
    wired = nets(bus)
    # The radio takes 5 V and is on the wire itself; the other two are behind a resistor each.
    assert len(wired["SCK"]) == 4 and {node[0] for node in wired["SCK"]} == {"U", "X", "R"}
    assert len({node for node in wired["MISO"]}) == 3
    refs = [part.ref for part in circuit_parts(bus.document)]
    assert len(refs) == len(set(refs)) == 4 + 2 * (4 + 5)
    assert not [one for one in run_erc(bus.document, LOOKUP) if one.rule in ("signal-too-high-for-part", "single-pin-net")]


def test_a_radio_answers_the_board_s_own_test() -> None:
    bus = bench(("U1", "arduino-nano"), ("X1", "nrf24l01"))
    supplied(bus, "X1")
    joined(bus, "X1")
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert [device.kind for device in report.devices] == ["radio"]
    assert "findRadio(PIN_X1_CSN)" in generate_arduino_smoke_test(report)
    program = board_test(report)
    assert program is not None
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U1": program})
    simulation.advance(1.0)
    assert "X1 nRF24L01+: answers" in simulation.chips["U1"].take_sent().decode()
    assert not simulation.findings


def test_a_memory_card_is_read_and_never_written_to() -> None:
    bus = bench(("U1", "arduino-nano"), ("X1", "micro-sd-module"))
    supplied(bus, "X1")
    joined(bus, "X1")
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert {device.kind for device in report.devices} == {"sd"}
    assert "readSd(PIN_X1_CS" in generate_arduino_smoke_test(report)
    program = board_test(report)
    assert program is not None
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U1": program})
    simulation.advance(1.5)
    assert "X1 Micro SD: reads its card" in simulation.chips["U1"].take_sent().decode()
    files = simulation.models["X1"].files
    assert files is not None and files() == {}
    simulation.set_control("X1", 0.0)
    simulation.advance(6.0)
    assert "X1 Micro SD: no card answers" in simulation.chips["U1"].take_sent().decode()


def test_a_converter_and_two_shift_registers_are_joined_beside_what_else_is_on_the_bus() -> None:
    bus = bench(("U1", "arduino-nano"), ("U2", "mcp3008"), ("U3", "nrf24l01"), ("U4", "74hc595"), ("U5", "74hc165"))
    supplied(bus, "U2", "U3", "U4", "U5")
    assert joined(bus, "U2") == {"CLK": "D13", "DIN": "D11", "DOUT": "D12", "CS/SHDN": "D10"}
    assert joined(bus, "U3")["CSN"] == "D9"
    assert joined(bus, "U4") == {"SER": "D2", "SRCLK": "D3", "RCLK": "D4"}
    assert joined(bus, "U5") == {"SH/LD": "D5", "CLK": "D6", "QH": "D7"}


@pytest.mark.parametrize("id_", ["mcp3008", "mcp3208", "74hc595", "74hc165"])
def test_a_logic_chip_beside_a_3_3_v_controller_runs_on_its_voltage(id_: str) -> None:
    bus = bench(("U1", "esp32-devkitc"), ("U2", id_))
    supplied(bus, "U2")
    (supply,) = [net for net in bus.document.nets if net.net_class == "power"]
    assert supply.name == "3V3" and joined(bus, "U2")
    assert not [one for one in run_erc(bus.document, LOOKUP) if one.rule == "signal-too-high"]


@pytest.mark.parametrize("id_", ["mcp3008", "mcp3208", "74hc165"])
def test_one_already_on_5_v_is_not_joined_to_a_3_3_v_pin(id_: str) -> None:
    bus = bench(("U1", "esp32-devkitc"), ("U2", id_))
    names = {name: number for number, name in catalog_part(id_).pin_names}
    assert bus.dispatch("net.add", AddNetPayload(
        name="+5V", net_class="power", voltage_v=5.0,
        nodes=(NetNode("U2", names.get("VDD") or names["VCC"]),))).ok
    assert signal_choices(bus.document, LOOKUP, "U2") == ()


def test_a_thermocouple_board_is_joined_and_tells_the_heat() -> None:
    bus = bench(("U1", "arduino-nano"), ("X1", "adafruit-max31855"))
    supplied(bus, "X1")
    assert joined(bus, "X1") == {"CLK": "D13", "DO": "D12", "CS": "D10"}
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert {device.kind for device in report.devices} == {"max31855"}
    assert "readHot(PIN_SCK, PIN_MISO, PIN_X1_CS, true, celsius)" in generate_arduino_smoke_test(report)
    program = board_test(report)
    assert program is not None
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U1": program})
    simulation.advance(1.0)
    assert "X1 MAX31855: 25.00 C" in simulation.chips["U1"].take_sent().decode()
    assert not simulation.findings


@pytest.mark.parametrize("chip", ["arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico"])
def test_a_max6675_is_joined_by_its_three_wires(chip: str) -> None:
    bus = bench(("U1", chip), ("X1", "max6675-module"))
    supplied(bus, "X1")
    assert set(joined(bus, "X1")) == {"SCK", "SO", "CS"}
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert {device.kind for device in report.devices} == {"max6675"}
    sketch = generate_arduino_smoke_test(report)
    assert "readHot(PIN_SCK, PIN_MISO, PIN_X1_CS, false, celsius)" in sketch and "SPI.h" not in sketch


@pytest.mark.parametrize(("part", "hottest"), [("max6675-module", 1000.0), ("adafruit-max31855", None)])
def test_the_board_s_test_reads_the_heat_and_tells_a_thermocouple_that_is_off(part: str, hottest: float | None) -> None:
    bus = bench(("U1", "arduino-nano"), ("X1", part))
    supplied(bus, "X1")
    joined(bus, "X1")
    (report,) = detect_mcus(bus.document, LOOKUP)
    program = board_test(report)
    assert program is not None
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U1": program})
    chip = simulation.chips["U1"]
    if hottest is not None:
        simulation.set_control("X1", 230.0 / hottest)
    simulation.advance(3.5)
    said = chip.take_sent().decode().split("\r\n")[:-1]
    assert said[-1].endswith(": 230.00 C" if hottest is not None else ": 25.00 C")
    simulation.set_control("X1 TC", 0.0)
    simulation.advance(7.0)
    assert chip.take_sent().decode().split("\r\n")[-2].endswith(": no thermocouple")
    assert not simulation.findings


def test_an_mcp3208_is_read_the_way_an_mcp3008_is() -> None:
    """The same question gets the first ten of its twelve bits: half the supply is about 512."""
    bus = bench(("U1", "arduino-nano"), ("U2", "mcp3208"), ("RV1", "rv09-pot"))
    supplied(bus, "U2")
    assert set(joined(bus, "U2")) == {"CLK", "DIN", "DOUT", "CS/SHDN"}
    names = {name: number for number, name in catalog_part("mcp3208").pin_names}
    (supply,) = [net for net in bus.document.nets if net.net_class == "power"]
    (ground,) = [net for net in bus.document.nets if net.net_class == "ground"]
    for net, pin in ((supply, "3"), (ground, "1")):
        assert bus.dispatch("net.connect", ConnectPinsPayload(id=net.id, nodes=(NetNode("RV1", pin),))).ok
    assert bus.dispatch("net.add", AddNetPayload(
        name="HALF", nodes=(NetNode("RV1", "2"), NetNode("U2", names["CH0"])))).ok
    (report,) = detect_mcus(bus.document, LOOKUP)
    assert {device.kind for device in report.devices} == {"channels"}
    program = board_test(report)
    assert program is not None
    simulation = Simulation(bus.document, LOOKUP, window=1.0, programs={"U1": program})
    simulation.advance(1.0)
    said = simulation.chips["U1"].take_sent().decode()
    (line,) = [one for one in said.splitlines() if one.startswith("U2 ")]
    assert 500 <= int(line.split(":")[1].split()[0]) <= 524, said
