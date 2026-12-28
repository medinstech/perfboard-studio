"""Tests for MCU detection, pin-map tracing, firmware generation, and FirmwareDialog."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from perfboard_studio import persist
from perfboard_studio.catalog import CATALOG, catalog_part
from perfboard_studio.commands import DEFAULT_BOARD
from perfboard_studio.firmware import (
    PinMapping,
    detect_mcus,
    generate_arduino_smoke_test,
    generate_micropython_pins,
    generate_pins_header,
    pin_map_to_tsv,
    programming_comment,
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
    pin_name_of,
)
from perfboard_studio.ui import firmwaredialog, i18n
from perfboard_studio.ui.firmwaredialog import FirmwareDialog

from .test_jobs import given, put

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


def _wired(
    parts: dict[str, str], nets: dict[str, tuple[str, ...]], name: str = "bench"
) -> PerfDocument:
    """A design from catalog or footprint ids (``{"U1": "arduino-nano"}``) and nets of ``REF.label``, a
    label being the pin's printed name or, where it has none, its number."""
    components = []
    numbers: dict[tuple[str, str], str] = {}
    for index, (ref, part_id) in enumerate(parts.items()):
        part = catalog_part(part_id)
        component = ComponentInstance(
            id=f"c-{ref}",
            ref=ref,
            value="" if part is None else part.value or part.name,
            footprint_id=part_id if part is None else part.footprint_id,
            anchor=HoleCoord(2 + index, 2),
            pin_names=() if part is None else part.pin_names,
        )
        components.append(component)
        footprint = LOOKUP(component.footprint_id)
        assert footprint is not None, part_id
        for pin in footprint.pins:
            numbers.setdefault((ref, pin.number), pin.number)
            label = pin_name_of(component, pin)
            if label:
                numbers.setdefault((ref, label), pin.number)
    return PerfDocument(
        meta=DocumentMeta(name=name, created="", modified=""),
        board=DEFAULT_BOARD,
        components=tuple(components),
        nets=tuple(
            Net(
                id=f"n-{net}",
                name=net,
                nodes=tuple(
                    NetNode(ref, numbers[ref, label])
                    for ref, _dot, label in (node.partition(".") for node in nodes)
                ),
            )
            for net, nodes in nets.items()
        ),
    )


def _only_pin(doc: PerfDocument, net: str) -> PinMapping:
    (report,) = detect_mcus(doc, LOOKUP)
    (pin,) = [p for p in report.pins if p.net_name == net]
    return pin


#: Every catalog part this module should call a microcontroller. The rest of the catalog is
#: checked against it, because the parts that were wrongly in it were an LCD and an EEPROM.
MICROCONTROLLERS = {
    "arduino-nano", "atmega328p", "attiny84", "attiny85", "blue-pill", "esp-01", "esp32-c3-devkitm-1", "esp32-cam",
    "esp32-devkit-v1", "esp32-devkitc", "esp32-s3-devkitc-1", "nodemcu-devkit-1.0",
    "raspberry-pi-pico", "seeed-xiao-esp32c3", "seeed-xiao-rp2040", "sparkfun-pro-micro",
    "sparkfun-pro-mini", "wemos-d1-mini",
}


def test_only_microcontrollers_are_called_one() -> None:
    """D0-D7 on an LCD and A0-A2 on an EEPROM, an I/O expander, an ADC and four logic chips
    were read as GPIO names, so a board with a 24LC256 on it was offered an Arduino sketch."""
    found = {
        part.id
        for part in CATALOG
        if LOOKUP(part.footprint_id) is not None and detect_mcus(_wired({"U1": part.id}, {}), LOOKUP)
    }
    assert found == MICROCONTROLLERS


@pytest.mark.parametrize(
    ("part_id", "label", "gpio"),
    [
        # Seeed's pin map, and arduino-esp32's variants/XIAO_ESP32C3/pins_arduino.h.
        ("seeed-xiao-rp2040", "D0", "26"),
        ("seeed-xiao-rp2040", "D6/TX", "0"),
        ("seeed-xiao-rp2040", "D10/MOSI", "3"),
        ("seeed-xiao-esp32c3", "D0", "2"),
        ("seeed-xiao-esp32c3", "D6/TX", "21"),
        ("seeed-xiao-esp32c3", "D10/MOSI", "10"),
        ("esp32-devkit-v1", "D23", "23"),
        ("esp32-devkit-v1", "TX2", "17"),
        ("esp32-devkitc", "TX", "1"),
        ("esp32-c3-devkitm-1", "RX", "20"),
        ("nodemcu-devkit-1.0", "RX", "3"),
        # ST's Arduino core calls a pin what its chip does.
        ("blue-pill", "PB12", "PB12"),
        ("blue-pill", "PA0", "PA0"),
    ],
)
def test_a_printed_label_becomes_the_gpio_it_is_wired_to(
    part_id: str, label: str, gpio: str
) -> None:
    doc = _wired({"U1": part_id, "D1": "led-5mm"}, {"SIG": (f"U1.{label}", "D1.A")})
    assert _only_pin(doc, "SIG").code_pin == gpio


def test_the_flash_lines_of_an_esp32_are_not_offered_as_pins() -> None:
    """D2 on an ESP32-DevKitC is the flash chip's data line (GPIO9). It came out as GPIO2."""
    doc = _wired({"U1": "esp32-devkitc", "D1": "led-5mm"}, {"SIG": ("U1.D2", "D1.A")})
    assert detect_mcus(doc, LOOKUP)[0].pins == ()


def test_an_led_fed_through_its_resistor_from_the_supply_is_active_low() -> None:
    """+5V, resistor, LED, pin is the usual way round to light an LED with a LOW, and only
    the LED wired straight to the supply was recognised."""
    doc = _wired(
        {"U1": "arduino-nano", "D1": "led-5mm", "R1": "r-axial-3"},
        {"+5V": ("U1.+5V", "R1.1"), "MID": ("R1.2", "D1.A"), "SINK": ("D1.K", "U1.D5")},
    )
    pin = _only_pin(doc, "SINK")
    assert (pin.role, pin.active_low) == ("led", True)
    report = detect_mcus(doc, LOOKUP)[0]
    assert "digitalWrite(PIN_LED_D1, HIGH);" in generate_pins_header(report)


@pytest.mark.parametrize(
    ("transistor", "nets", "active_low"),
    [
        # An NPN sinking the LED from a supply: HIGH lights it, though the pin's side of the
        # LED is the cathode and the other side is the supply.
        ("bc547", {"GND": ("U1.GND", "Q1.E"), "LOAD": ("Q1.C", "D1.K"), "+5V": ("D1.A",)}, False),
        # A PNP feeding it from the supply: LOW lights it.
        ("bc557", {"+5V": ("Q1.E",), "LOAD": ("Q1.C", "D1.A"), "GND": ("U1.GND", "D1.K")}, True),
    ],
)
def test_a_transistor_decides_which_level_lights_the_led(
    transistor: str, nets: dict[str, tuple[str, ...]], active_low: bool
) -> None:
    doc = _wired(
        {"U1": "arduino-nano", "Q1": transistor, "R1": "r-axial-3", "D1": "led-5mm"},
        {"DRIVE": ("U1.D4", "R1.1"), "BASE": ("R1.2", "Q1.B"), **nets},
    )
    pin = _only_pin(doc, "DRIVE")
    assert (pin.role, pin.active_low) == ("led", active_low)


def test_a_line_nobody_can_tell_the_direction_of_is_not_driven() -> None:
    """A header or a module's line may be a sensor's output, and the generated code drove
    every one of them LOW: a short circuit through both chips, from calling initBoardPins()."""
    doc = _wired(
        {"U1": "raspberry-pi-pico", "J1": "hdr-1x4"}, {"SENSE": ("U1.GP5", "J1.1")}
    )
    report = detect_mcus(doc, LOOKUP)[0]
    assert report.pins[0].direction == "INPUT"
    assert "OUTPUT);" not in generate_pins_header(report)
    assert "PIN_SENSE" in generate_arduino_smoke_test(report)
    assert "pinMode(PIN_SENSE" not in generate_arduino_smoke_test(report)
    assert "PIN_SENSE = Pin(5, Pin.IN)" in generate_micropython_pins(report)


def test_an_icsp_header_needs_every_line_a_programmer_uses() -> None:
    """Two of an ATmega's port B pins on a connector were called a programming header, and
    the dialog said the bare chip was ready to program."""
    lines = {"N1": ("U1.MOSI", "J1.1"), "N2": ("U1.MISO", "J1.2"), "N3": ("U1.SCK", "J1.3")}
    parts = {"U1": "atmega328p", "J1": "hdr-1x4"}
    without_reset = detect_mcus(_wired(parts, lines), LOOKUP)[0]
    assert without_reset.programming.interface == "none"
    whole = detect_mcus(_wired(parts, {**lines, "RST": ("U1.RESET", "J1.4")}), LOOKUP)[0]
    assert whole.programming.interface == "icsp-header"
    assert whole.programming.header_refs == ("J1",)


def test_micropython_reads_an_analog_pin_the_way_its_port_does() -> None:
    """ADC.read() does not exist on the RP2040, and the ESP8266's one ADC takes a channel."""
    for part_id, label, made in (
        ("raspberry-pi-pico", "GP26", "ADC(Pin(26))"),
        ("nodemcu-devkit-1.0", "A0", "ADC(0)"),
    ):
        doc = _wired({"U1": part_id, "RV1": "pot-3"}, {"POT": (f"U1.{label}", "RV1.2")})
        code = generate_micropython_pins(detect_mcus(doc, LOOKUP)[0])
        assert f"PIN_POT_RV1 = {made}" in code
        assert "PIN_POT_RV1.read_u16()" in code
        # Nothing else in the loop waits, and it printed as fast as the port would take it.
        assert "time.sleep_ms(250)" in code
        compile(code, "pins.py", "exec")


def test_a_name_somebody_typed_cannot_break_the_generated_code() -> None:
    doc = _wired(
        {"U1": "raspberry-pi-pico", "D1": "led-5mm"},
        {"SIG": ("U1.GP5", "D1.A")},
        name='The "big"\nboard\\',
    )
    report = detect_mcus(doc, LOOKUP)[0]
    ino = generate_arduino_smoke_test(report, doc.meta.name)
    assert '// Board: The "big" board\n' in ino
    assert 'smoke test: The \\"big\\" board"' in ino
    compile(generate_micropython_pins(report, doc.meta.name), "pins.py", "exec")


def test_a_constant_never_takes_a_name_that_is_already_used() -> None:
    """PIN_A0 is a macro in the Arduino core, so ``const int PIN_A0 = A0;`` did not compile;
    and a net called LED_2 met the second pin of a net called LED."""
    doc = _wired(
        {"U1": "arduino-nano", "J1": "hdr-1x4"},
        {"A0": ("U1.A0", "J1.1"), "SIG_2": ("U1.D2", "J1.2"), "SIG": ("U1.D3", "U1.D4", "J1.3")},
    )
    names = [p.macro_name for p in detect_mcus(doc, LOOKUP)[0].pins]
    assert sorted(names) == ["PIN_NET_A0", "PIN_SIG", "PIN_SIG_2", "PIN_SIG_3"]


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


def test_what_a_pin_is_wired_to_is_said_in_the_windows_language() -> None:
    """The table's last column was the comment the generated code carries, in English under
    a Turkish heading. The code keeps it."""
    before = i18n.language()
    report = detect_mcus(_example("nano-relay"), LOOKUP)[0]
    try:
        i18n.set_language("tr")
        said = {pin.role: firmwaredialog.summary_text(pin) for pin in report.pins}
        # Every phrasing the engine has, and none left in English.
        for template in firmwaredialog.SUMMARY_TEMPLATES:
            assert i18n.t(template) != template, template
        far = dataclasses.replace(
            report.pins[0],
            role="button",
            summary="button SW1 to GND, needs its own pull-up resistor (none inside this pin)",
        )
        assert firmwaredialog.summary_text(far).startswith("buton SW1, GND'ye, kendi pull-up")
        # A net somebody called "relay K1" is a name, not a sentence.
        named = dataclasses.replace(report.pins[0], role="gpio", summary="relay K1")
        assert firmwaredialog.summary_text(named) == "relay K1"
    finally:
        i18n.set_language(before)
    assert said["relay"] == "röle K1, R1 -> Q1 üzerinden"
    assert said["led"] == "LED D2, R2 üzerinden"
    assert said["button"] == "buton SW1, GND'ye"
    assert "relay K1 via R1 -> Q1" in generate_pins_header(report)


def _two_circuits() -> PerfDocument:
    bus = given("doorbell")
    put(bus, "power-meter")
    return bus.document


def test_firmware_dialog_has_the_sketch_that_does_what_the_circuit_is_for(monkeypatch, tmp_path) -> None:
    """For an ESP32 or a Pico, which the simulator has no ready program for, it is here only."""
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    dialog = FirmwareDialog(None, _example("parking-sensor"), LOOKUP)
    assert dialog.tabs.isTabVisible(dialog._job_tab)
    assert dialog.tabs.tabToolTip(dialog._job_tab).startswith("Run the parking sensor\n")
    opened: list[str] = []
    monkeypatch.setattr(firmwaredialog.QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    monkeypatch.setattr(firmwaredialog.QDesktopServices, "openUrl", lambda url: opened.append(url.fileName()))
    dialog.open_ide_btn.click()
    dialog.tabs.setCurrentIndex(dialog._job_tab)
    assert dialog._active_text()[1] == "Parking_Sensor_parking_aid.ino"
    dialog.open_ide_btn.click()
    assert opened == ["Parking_Sensor_test.ino", "Parking_Sensor_parking_aid.ino"]
    written = (tmp_path / "Parking_Sensor_parking_aid" / opened[1]).read_text(encoding="utf-8")
    assert "parkingAid(PIN_" in written
    dialog.close()
    # Two circuits on one controller have a program each.
    both = FirmwareDialog(None, _two_circuits(), LOOKUP)
    assert not dialog.job_combo.isVisibleTo(dialog._job_page) and both.job_combo.isVisibleTo(both._job_page)
    assert both.job_combo.count() == 2
    both.tabs.setCurrentIndex(both._job_tab)
    names = []
    for row in range(2):
        both.job_combo.setCurrentIndex(row)
        both.job_combo.activated.emit(row)
        names.append(both._active_text()[1])
        assert both.job_combo.currentText() in both.tabs.tabToolTip(both._job_tab)
    assert {name.split("_", 1)[1] for name in names} == {"doorbell.ino", "power_meter.ino"}
    assert both._active_text()[0] == both.job_edit.toPlainText() != ""
    both.close()
    # A board that says nothing of a purpose has no such page.
    bare = FirmwareDialog(None, _wired({"U1": "raspberry-pi-pico"}, {}), LOOKUP)
    assert not bare.tabs.isTabVisible(bare._job_tab)
    bare.close()


def test_firmware_dialog_offers_python_only_where_it_runs(monkeypatch, tmp_path) -> None:
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    nano = FirmwareDialog(None, _example("nano-relay"), LOOKUP)
    assert not nano.tabs.isTabVisible(nano._python_tab)
    pico = FirmwareDialog(None, _wired({"U1": "raspberry-pi-pico"}, {}), LOOKUP)
    assert pico.tabs.isTabVisible(pico._python_tab)

    # A folder that cannot be written is said, not raised out of the button's slot.
    said: list[str] = []
    monkeypatch.setattr(firmwaredialog.QMessageBox, "warning", lambda *a: said.append(a[2]))
    monkeypatch.setattr(
        firmwaredialog.QFileDialog,
        "getSaveFileName",
        lambda *a: (str(tmp_path / "missing" / "pins.h"), ""),
    )
    nano.save_btn.click()
    assert len(said) == 1 and "pins.h" in said[0]
    nano.close()
    pico.close()


def test_the_pin_map_names_the_part_at_the_end_of_a_line() -> None:
    """ "SDA" or "header J1" beside a pin says nothing of what to look for on the bench."""
    from .test_jobs import given, job_of
    said = {pin.macro_name: pin.summary for pin in job_of(given("oven-thermometer"))[1].pins}
    assert said["PIN_J1_CS"] == "J1 CS (MAX6675)" and said["PIN_SDA"] == "U1 SDA (SSD1306 OLED)"
    assert {pin.summary for pin in job_of(given("desk-clock"))[1].pins} >= {"J1 SDA, J2 SDA", "J1 SCL, J2 SCL"}
    assert "SW1 (Float switch)" in {pin.summary for pin in job_of(given("tank-filler"))[1].pins}


def test_a_blue_pill_is_programmed_over_its_own_pins_and_reads_volts_on_its_port_a() -> None:
    doc = _wired(
        {"U1": "blue-pill", "RV1": "rv09-pot", "J1": "lcd-1602-i2c"},
        {"KNOB": ("U1.PA0", "RV1.2"), "SDA": ("U1.PB7", "J1.SDA"), "SCL": ("U1.PB6", "J1.SCL")})
    (report,) = detect_mcus(doc, LOOKUP)
    assert (report.family, report.programming.interface) == ("stm32", "swd-pins")
    assert "ST-Link" in programming_comment(report)
    # A knob is read as volts there, and on a pin that reads none it is no knob.
    assert "analog" in {one.kind for one in report.devices}
    off = _wired({"U1": "blue-pill", "RV1": "rv09-pot"}, {"KNOB": ("U1.PB12", "RV1.2")})
    assert "analog" not in {one.kind for one in detect_mcus(off, LOOKUP)[0].devices}
    sketch = generate_arduino_smoke_test(report)
    assert "Wire.setSDA(PIN_SDA);" in sketch and all(f"= {pin} " in sketch for pin in ("PA0", "PB6", "PB7"))


def test_a_port_expander_is_no_controller_for_all_its_gp_pins() -> None:
    from .test_powerup import bench

    assert detect_mcus(bench(("U1", "mcp23008")).document, LOOKUP) == ()
    (tiny,) = detect_mcus(bench(("U1", "attiny84")).document, LOOKUP)
    assert tiny.family == "generic-mcu"
