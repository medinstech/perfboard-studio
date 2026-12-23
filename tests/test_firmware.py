"""Tests for MCU detection, pin-map tracing, firmware generation, and FirmwareDialog."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from perfboard_studio import persist
from perfboard_studio.catalog import catalog_part
from perfboard_studio.commands import DEFAULT_BOARD
from perfboard_studio.firmware import (
    detect_mcus,
    generate_arduino_smoke_test,
    generate_micropython_pins,
    generate_pins_header,
    pin_map_to_tsv,
    sketch_stem,
)
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import (
    ComponentInstance,
    DocumentMeta,
    HoleCoord,
    Net,
    NetNode,
    PerfDocument,
)
from perfboard_studio.ui.firmwaredialog import FirmwareDialog

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
LOOKUP = footprint_lookup()


def _example(name: str) -> PerfDocument:
    return persist.parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))


def test_ne555_is_not_detected_as_mcu() -> None:
    assert detect_mcus(_example("ne555-astable"), LOOKUP) == ()


def test_nano_relay_pin_map_and_code_generation() -> None:
    doc = _example("nano-relay")
    reports = detect_mcus(doc, LOOKUP)
    assert len(reports) == 1
    rep = reports[0]
    assert rep.ref == "A1"
    assert rep.family == "avr-arduino"
    assert rep.programming.interface == "usb-builtin"
    assert rep.programming.has_usb is True

    by_net = {p.net_name: p for p in rep.pins}
    assert by_net["RELAY_ON"].code_pin == "2"
    assert by_net["RELAY_ON"].role == "relay"
    assert by_net["RELAY_ON"].direction == "OUTPUT"
    assert by_net["RELAY_ON"].macro_name == "PIN_RELAY_K1"

    assert by_net["LED_ON"].code_pin == "13"
    assert by_net["LED_ON"].role == "led"
    assert by_net["LED_ON"].macro_name == "PIN_LED_D2"

    assert by_net["BUTTON"].code_pin == "3"
    assert by_net["BUTTON"].role == "button"
    assert by_net["BUTTON"].direction == "INPUT_PULLUP"
    assert by_net["BUTTON"].active_low is True
    assert by_net["BUTTON"].macro_name == "PIN_BTN_SW1"

    hdr = generate_pins_header(rep, doc.meta.name)
    assert "#pragma once" in hdr
    assert "#define PIN_RELAY_K1" in hdr
    assert "inline void initBoardPins()" in hdr

    ino = generate_arduino_smoke_test(rep, doc.meta.name)
    assert "void setup()" in ino and "void loop()" in ino
    assert "PIN_RELAY_K1" in ino and "PIN_LED_D2" in ino and "PIN_BTN_SW1" in ino

    tsv = pin_map_to_tsv(rep)
    assert "PIN_RELAY_K1" in tsv and "RELAY_ON" in tsv


def test_atmega328_relay_detects_uart_header_and_peripherals() -> None:
    doc = _example("atmega328-relay")
    reports = detect_mcus(doc, LOOKUP)
    assert len(reports) == 1
    rep = reports[0]
    assert rep.ref == "U1"
    assert rep.programming.is_bare_chip is True
    assert rep.programming.interface == "uart-header"
    assert rep.programming.header_refs == ("J3",)

    by_net = {p.net_name: p for p in rep.pins}
    assert by_net["RELAY_DRIVE"].code_pin == "7"
    assert by_net["RELAY_DRIVE"].role == "relay"
    assert by_net["AIN0"].code_pin == "A0"
    assert by_net["AIN0"].role == "analog"
    assert by_net["AIN0"].macro_name == "PIN_POT_RV1"
    assert by_net["PB0"].code_pin == "8"
    assert by_net["PB0"].role == "header"
    assert by_net["PB3"].code_pin == "11"
    assert by_net["PB4"].code_pin == "12"
    assert by_net["PB5"].code_pin == "13"


def test_bare_attiny85_without_header_warns_none() -> None:
    part = catalog_part("attiny85")
    led = catalog_part("led-5mm")
    assert part is not None and led is not None
    doc = PerfDocument(
        meta=DocumentMeta(name="tiny", created="", modified=""),
        board=DEFAULT_BOARD,
        components=(
            ComponentInstance(
                id="c-u1",
                ref="U1",
                value=part.value or part.name,
                footprint_id=part.footprint_id,
                anchor=HoleCoord(2, 2),
                pin_names=part.pin_names,
            ),
            ComponentInstance(
                id="c-d1",
                ref="D1",
                value=led.value or led.name,
                footprint_id=led.footprint_id,
                anchor=HoleCoord(10, 2),
                pin_names=led.pin_names,
            ),
        ),
        nets=(Net(id="n1", name="LED_PIN", nodes=(NetNode("U1", "5"), NetNode("D1", "1"))),),
    )
    reports = detect_mcus(doc, LOOKUP)
    assert len(reports) == 1
    rep = reports[0]
    assert rep.family == "attiny"
    assert rep.programming.is_bare_chip is True
    assert rep.programming.interface == "none"
    ino = generate_arduino_smoke_test(rep, "tiny")
    assert "Serial.begin" not in ino  # ATtiny85 has no hardware Serial


def test_esp32_and_pico_generate_micropython_module() -> None:
    led = catalog_part("led-5mm")
    assert led is not None
    for cat_id, pin_num in (("esp32-devkitc", "4"), ("raspberry-pi-pico", "1")):
        mcu = catalog_part(cat_id)
        assert mcu is not None
        doc = PerfDocument(
            meta=DocumentMeta(name=cat_id, created="", modified=""),
            board=DEFAULT_BOARD,
            components=(
                ComponentInstance(
                    id="c-u1",
                    ref="U1",
                    value=mcu.value or mcu.name,
                    footprint_id=mcu.footprint_id,
                    anchor=HoleCoord(2, 2),
                    pin_names=mcu.pin_names,
                ),
                ComponentInstance(
                    id="c-d1",
                    ref="D1",
                    value="LED",
                    footprint_id=led.footprint_id,
                    anchor=HoleCoord(20, 2),
                    pin_names=led.pin_names,
                ),
            ),
            nets=(Net(id="n1", name="SIG", nodes=(NetNode("U1", pin_num), NetNode("D1", "1"))),),
        )
        rep = detect_mcus(doc, LOOKUP)[0]
        assert rep.supports_micropython is True
        py = generate_micropython_pins(rep, cat_id)
        assert "from machine import ADC, Pin" in py
        assert "PIN_LED_D1 = Pin(" in py
        assert "def smoke_test()" in py


def test_sketch_stem_is_arduino_safe() -> None:
    assert sketch_stem("Arduino Nano Relay Driver", "A1") == "Arduino_Nano_Relay_Driver"
    assert sketch_stem("12V Kontrol Kartı!", "U1").startswith("board_U1_")


def test_firmware_dialog_copy_and_empty_state() -> None:
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)

    selected_nets: list[str] = []
    statuses: list[str] = []

    dlg = FirmwareDialog(
        None,
        _example("nano-relay"),
        LOOKUP,
        on_select_net=selected_nets.append,
        on_status=statuses.append,
    )
    assert dlg.reports and dlg.pin_table.rowCount() >= 3
    first_item = dlg.pin_table.item(0, 0)
    assert first_item is not None
    dlg.pin_table.itemClicked.emit(first_item)
    assert selected_nets

    dlg.tabs.setCurrentIndex(1)
    dlg.copy_btn.click()
    assert statuses and "pins.h" in statuses[-1]
    assert "#pragma once" in app.clipboard().text()
    dlg.close()

    empty_dlg = FirmwareDialog(None, _example("ne555-astable"), LOOKUP)
    assert not empty_dlg.reports
    assert not empty_dlg.empty_label.isHidden()
    assert not empty_dlg.copy_btn.isEnabled()
    empty_dlg.close()
