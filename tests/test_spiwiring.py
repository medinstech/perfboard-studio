"""A display, a card socket, a reader or a radio on a controller's SPI, in one step."""

from __future__ import annotations

import pytest

from perfboard_studio import spiwiring
from perfboard_studio.catalog import catalog_part
from perfboard_studio.commands import AddNetPayload, ConnectPinsPayload
from perfboard_studio.erc import run_erc
from perfboard_studio.leadwiring import GIVERS
from perfboard_studio.model import NetNode
from perfboard_studio.powerup import bus_choices, power_choices
from perfboard_studio.quickfix import suggest_quick_fixes
from perfboard_studio.signalpin import signal_choices, unjoined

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
    if five_volts and not spiwiring._TALKS[id_].takes_5v and chip == "arduino-nano":
        assert choices == () and unjoined(bus.document, LOOKUP) == ()
        return
    if not choices:
        # A radio speaks on a pin of its own, and an ESP8266 has none left to hear it on.
        assert (id_ == "adafruit-rfm9x-lora" and spiwiring._PORTS[chip].only) or five_volts
        return
    pairs = joined(bus, "X1")
    assert set(pairs) == set(spiwiring.spi_pins(id_)) and len(set(pairs.values())) == len(pairs)
    assert not {one.rule for one in run_erc(bus.document, LOOKUP)} & {
        "signal-too-high", "part-not-joined", "i2c-pins", "single-pin-net"}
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
