"""A right-click on a part with no power offers what it can be powered from."""

from __future__ import annotations

import sys

import pytest
import shiboken6
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QDialog, QMenu

from perfboard_studio.catalog import catalog_part
from perfboard_studio.commands import AddPartPayload, PlaceComponentPayload
from perfboard_studio.model import HoleCoord
from perfboard_studio.powerup import power_choices
from perfboard_studio.simulation import Simulation
from perfboard_studio.snippets import BUILTIN_SNIPPETS
from perfboard_studio.ui import main as main_module
from perfboard_studio.ui.main import MainWindow, pins_in_short

from .test_header_home import _qapp  # noqa: F401
from .test_simchip import program
from .test_ui import _blank_window, _close


def add(window: MainWindow, ref: str, id_: str, at: tuple[int, int] | None = None) -> None:
    part = catalog_part(id_)
    assert part is not None
    said = dict(ref=ref, footprint_id=part.footprint_id, value=part.placed_value,
                pin_names=part.pin_names, symbol=part.symbol, pin_roles=part.pin_roles)
    if at is None:
        result = window.bus.dispatch("part.add", AddPartPayload(**said))
    else:
        result = window.bus.dispatch(
            "component.place", PlaceComponentPayload(anchor=HoleCoord(*at), **said))
    assert result.ok, result


def symbol_menu(window: MainWindow, ref: str) -> QMenu:
    menu = QMenu(window)
    window._add_symbol_entries(menu, ref)
    return menu


def test_a_sensor_is_powered_from_the_sheet_in_one_step() -> None:
    window = _blank_window()
    try:
        add(window, "U1", "arduino-nano")
        add(window, "U2", "dht22")
        menu = symbol_menu(window, "U2")
        first = menu.actions()[0]
        assert first.text() == "Power It from" and first.menu() is not None
        offered = first.menu().actions()
        assert [action.text() for action in offered] == ["+5V (U1)", "3V3 (U1)"]
        before = window.bus.document
        offered[0].trigger()
        nets = {net.name: {n.component_ref for n in net.nodes} for net in window.bus.document.nets}
        assert nets == {"+5V": {"U1", "U2"}, "GND": {"U1", "U2"}}
        assert "U2" in window.statusBar().currentMessage()
        assert symbol_menu(window, "U2").actions()[0].text() != "Power It from"
        window.bus.undo()
        assert window.bus.document == before
    finally:
        _close(window)


def test_a_modules_i2c_goes_to_the_controllers_own_pins_in_one_step() -> None:
    window = _blank_window()
    try:
        add(window, "U1", "arduino-nano")
        add(window, "J1", "ds1307-tiny-rtc")
        words = "Connect Its I2C to U1 (SDA A4, SCL A5)"
        [action] = [a for a in symbol_menu(window, "J1").actions() if a.text() == words]
        before = window.bus.document
        action.trigger()
        joined = {frozenset(n.component_ref for n in net.nodes) for net in window.bus.document.nets}
        assert joined == {frozenset(("U1", "J1"))} and len(window.bus.document.nets) == 2
        assert "I2C" in window.statusBar().currentMessage()
        assert words not in [a.text() for a in symbol_menu(window, "J1").actions()]
        window.bus.undo()
        assert window.bus.document == before
    finally:
        _close(window)


def test_a_sensors_signals_go_to_free_pins_of_the_controller_in_one_step() -> None:
    window = _blank_window()
    try:
        add(window, "U1", "arduino-nano")
        add(window, "U2", "hc-sr04")
        words = "Connect Its Signal Pins to U1 (TRIG → D2, ECHO → D3)"
        [action] = [a for a in symbol_menu(window, "U2").actions() if a.text() == words]
        before = window.bus.document
        action.trigger()
        assert {net.name for net in window.bus.document.nets} == {"U2_TRIG", "U2_ECHO"}
        assert "Connect U2 to U1" in window.statusBar().currentMessage()
        assert not any("Signal Pins" in a.text() for a in symbol_menu(window, "U2").actions())
        window.bus.undo()
        assert window.bus.document == before
        add(window, "K1", "keypad-4x4")
        said = [a.text() for a in symbol_menu(window, "K1").actions()]
        assert "Connect Its Signal Pins to U1 (D2 … D9)" in said
    finally:
        _close(window)


def test_a_screens_pins_are_named_and_not_said_to_be_a_range() -> None:
    assert pins_in_short(["GP2", "GP3", "GP6", "GP7"]) == "GP2, GP3, GP6, GP7"
    assert pins_in_short(["GP2", "GP3", "GP4", "GP5"]) == "GP2 … GP5"
    assert pins_in_short([f"D{k}" for k in (13, 14, 18, 19, 23, 25, 26, 27)]) == "D13, D14, D18, D19, D23, …"
    window = _blank_window()
    try:
        add(window, "U1", "arduino-nano")
        add(window, "U2", "adafruit-ili9341-tft")
        [action] = [a for a in symbol_menu(window, "U2").actions() if "Signal Pins" in a.text()]
        assert "(D13, D11, D12, D10, D9, D8)" in action.text()
        assert "CLK → D13" in action.toolTip() and "RST → D8" in action.toolTip()
    finally:
        _close(window)


def test_a_plain_part_is_connected_whole_and_says_so() -> None:
    window = _blank_window()
    try:
        add(window, "U1", "arduino-nano")
        before = window.bus.document
        for ref, id_, pins in (("LED1", "led-5mm", "D2"), ("SW1", "tact-6x6", "D3")):
            add(window, ref, id_)
            added = window.bus.document
            words = f"Connect It to U1 ({pins})"
            [action] = [a for a in symbol_menu(window, ref).actions() if a.text() == words]
            action.trigger()
            assert window.bus.document != added and "U1" in window.statusBar().currentMessage()
            assert not any("Connect It" in a.text() for a in symbol_menu(window, ref).actions())
        assert len(window.bus.document.parts) == 4, "the LED brought its resistor"
        for _ in range(4):
            window.bus.undo()
        assert window.bus.document == before
    finally:
        _close(window)


def test_an_echo_of_5_v_brings_its_resistors_to_an_esp32_and_the_menu_says_so() -> None:
    window = _blank_window()
    try:
        add(window, "U1", "esp32-devkitc")
        add(window, "U2", "hc-sr04")
        five = next(c for c in power_choices(window.bus.document, window.lookup, "U2")
                    if c.volts == 5.0)
        window.power_part(five)
        [action] = [a for a in symbol_menu(window, "U2").actions() if "Signal Pins" in a.text()]
        assert "two resistors" in action.toolTip()
        parts = len(window.bus.document.parts)
        action.trigger()
        assert len(window.bus.document.parts) == parts + 2
    finally:
        _close(window)


def test_a_card_reader_of_3_3_v_brings_all_its_resistors_and_the_menu_says_how_many() -> None:
    window = _blank_window()
    try:
        add(window, "U1", "arduino-nano")
        add(window, "U2", "rc522-module")
        window.power_part(power_choices(window.bus.document, window.lookup, "U2")[0])
        [action] = [a for a in symbol_menu(window, "U2").actions() if "Signal Pins" in a.text()]
        parts = len(window.bus.document.parts)
        action.trigger()
        assert (brought := len(window.bus.document.parts) - parts) == 8
        assert f"{brought} resistors" in action.toolTip()
        run = Simulation(window.bus.document, window.lookup, window=0.5,
                         programs={"U1": program("cards")})
        run.set_control("U2", 1.0)
        run.advance(0.2)
        said = bytes(run.chips["U1"].chip.sent).decode("latin-1").split()
        assert not run.findings and said[0] == "v92" and "73A15C0E" in said
    finally:
        _close(window)


def _insert(window: MainWindow, monkeypatch, name: str) -> None:
    chosen = next(one for one in BUILTIN_SNIPPETS if one.id == name)
    monkeypatch.setattr(main_module, "_answer", lambda _dialog: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(main_module.SnippetsDialog, "chosen", lambda _self: chosen)
    window.on_insert_snippet()


def _on(window: MainWindow, net: str) -> set[str]:
    return {node.component_ref for one in window.bus.document.nets if one.name == net
            for node in one.nodes}


def test_a_ready_circuit_runs_on_the_controller_that_is_there(monkeypatch) -> None:
    window = _blank_window()
    try:
        add(window, "U1", "arduino-nano")
        _insert(window, monkeypatch, "night-light")
        for name in ("+5V", "GND"):
            assert "U1" in _on(window, name) and len(_on(window, name)) > 1, name
        window.bus.undo()
        assert [part.ref for part in window.bus.document.parts] == ["U1"]
    finally:
        _close(window)


def test_a_controller_added_after_a_circuit_is_offered_to_feed_it(monkeypatch) -> None:
    window = _blank_window()
    try:
        _insert(window, monkeypatch, "night-light")
        add(window, "U1", "arduino-nano")
        actions = symbol_menu(window, "U1").actions()
        assert not any("Power It" in action.text() for action in actions)
        [action] = [a for a in actions if a.text() == "Power +5V from It"]
        action.trigger()
        assert "U1" in _on(window, "+5V") and "U1" in _on(window, "GND")
        assert not any("from It" in a.text() for a in symbol_menu(window, "U1").actions())
    finally:
        _close(window)


def test_a_dht22_brings_its_pull_up_and_the_menu_says_so() -> None:
    window = _blank_window()
    try:
        add(window, "U1", "arduino-nano")
        add(window, "U2", "dht22")
        window.power_part(power_choices(window.bus.document, window.lookup, "U2")[0])
        [action] = [a for a in symbol_menu(window, "U2").actions() if "Signal Pins" in a.text()]
        assert "4.7k resistor" in action.toolTip()
        parts = len(window.bus.document.parts)
        action.trigger()
        assert len(window.bus.document.parts) == parts + 1
    finally:
        _close(window)


def test_a_part_with_its_supply_and_no_signal_is_work_left_and_not_a_fault_yet() -> None:
    window = _blank_window()
    try:
        add(window, "U1", "arduino-nano")
        add(window, "U2", "ssd1306-i2c-gnd-vcc")
        window.power_part(power_choices(window.bus.document, window.lookup, "U2")[0])
        window._run_board_checks(window.bus.document)
        assert "part-not-joined" in {f.rule for f in window._last_erc}
        assert "part-not-joined" not in {f.rule for f in window._erc_shown()}
    finally:
        _close(window)


def test_what_has_to_be_known_of_a_supply_is_in_the_menu_and_said_once_it_is_wired() -> None:
    window = _blank_window()
    try:
        add(window, "U1", "raspberry-pi-pico")
        add(window, "BT1", "battery-18650-holder")
        choice = next(c for c in power_choices(window.bus.document, window.lookup, "U1") if c.note)
        window.power_part(choice)
        assert choice.note in window.statusBar().currentMessage()
        window.bus.undo()
        [action] = [a for a in symbol_menu(window, "U1").actions() if "Power It" in a.text()]
        offered = action.menu().actions() if action.menu() is not None else [action]
        assert any(choice.note in one.toolTip() for one in offered)
    finally:
        _close(window)


def test_one_supply_is_offered_by_name_and_a_battery_with_its_voltage() -> None:
    window = _blank_window()
    try:
        add(window, "BT1", "battery-9v-clip")
        add(window, "U1", "arduino-nano")
        assert symbol_menu(window, "U1").actions()[0].text() == "Power It from V+ · 9 V (BT1)"
        assert not symbol_menu(window, "BT1").actions()[0].text().startswith("Power")
    finally:
        _close(window)


def test_the_board_offers_the_same_for_one_part_and_not_for_two() -> None:
    window = _blank_window()
    try:
        add(window, "U1", "arduino-nano", (3, 3))
        add(window, "U2", "dht22", (14, 6))
        ids = {c.ref: c.id for c in window.bus.document.components}
        away = QPoint(-5000, -5000)
        window.scene.select_components([ids["U2"]])
        first = window.board_menu(away).actions()[0]
        assert first.text() == "Power It from"
        window.scene.select_components(list(ids.values()))
        assert window.board_menu(away).actions()[0].text() != "Power It from"
    finally:
        _close(window)


def test_a_part_that_waits_for_a_controller_is_offered_one_that_takes_it() -> None:
    window = _blank_window()
    try:
        add(window, "U2", "dht22")
        add(window, "U3", "ne555")
        [offer] = [a for a in symbol_menu(window, "U2").actions() if a.text() == "Add a Controller"]
        assert [a.text() for a in offer.menu().actions()] == [
            "Arduino Nano", "ESP32 DevKit V1", "ESP32-DevKitC V4", "Raspberry Pi Pico", "Blue Pill"]
        assert "Add a Controller" not in [a.text() for a in symbol_menu(window, "U3").actions()]
        before = window.bus.document
        offer.menu().actions()[0].trigger()
        parts = {part.value: part.ref for part in window.bus.document.parts}
        nano = parts["Arduino Nano"]
        assert _on(window, "+5V") >= {nano, "U2"} and _on(window, "GND") == {nano, "U2"}
        assert "Add a Controller" not in [a.text() for a in symbol_menu(window, "U2").actions()]
        window.bus.undo()
        assert window.bus.document == before
    finally:
        _close(window)


def test_a_window_that_is_destroyed_calls_nothing_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its panels are hidden once more on the way, and a lambda connected to that still ran."""
    raised: list[object] = []
    monkeypatch.setattr(sys, "excepthook", lambda _kind, error, _trace: raised.append(error))
    window = _blank_window()
    window.show()
    QApplication.processEvents()
    shiboken6.delete(window)
    QApplication.processEvents()
    assert not raised


def _pick(monkeypatch, name: str, controller: str | None, *, accept: bool = True) -> list[str]:
    """Have the window of circuit blocks answered: ``name`` in it, with ``controller`` in its row,
    or what stands there for None. What it was called is in the list this gives back."""
    titles: list[str] = []

    def answer(dialog: main_module.SnippetsDialog) -> QDialog.DialogCode:
        titles.append(dialog.windowTitle())
        dialog._populate_list(name)
        combo = dialog.controller_combo
        if controller is not None:
            combo.setCurrentIndex(combo.findText(controller))
        if accept:
            dialog._accept_current()
        return QDialog.DialogCode(dialog.result())

    monkeypatch.setattr(main_module, "_answer", answer)
    return titles


def test_a_block_comes_with_its_controller_in_one_step(monkeypatch) -> None:
    window = _blank_window()
    try:
        titles = _pick(monkeypatch, "traffic-light", "Raspberry Pi Pico")
        window.on_insert_snippet()
        values = [part.value for part in window.bus.document.parts]
        assert titles == ["Circuit Blocks"] and "Raspberry Pi Pico" in values and len(values) > 5
        window.bus.undo()
        assert not window.bus.document.parts
        # None is what stands there until one is picked.
        _pick(monkeypatch, "traffic-light", None)
        window.on_insert_snippet()
        assert len(window.bus.document.parts) == len(values) - 1
    finally:
        _close(window)


def test_home_starts_from_a_ready_circuit(monkeypatch) -> None:
    window = _blank_window()
    try:
        window.on_home()
        home = window._home
        titles = _pick(monkeypatch, "traffic-light", None, accept=False)
        home.ready_button.click()
        assert titles == ["Ready Circuits"] and window.home_is_showing()
        _pick(monkeypatch, "traffic-light", None)
        home.ready_button.click()
        assert not window.home_is_showing() and window.schematic_is_showing()
        assert "Arduino Nano" in [part.value for part in window.bus.document.parts]
        assert not window.schematic_view.selected_refs and window._schematic_ref is None
        first = window.bus
        window.bus.undo()
        assert not window.bus.document.parts
        window.bus.redo()
        # Over that circuit it is a new design, once the question about it is answered.
        window.on_home()
        monkeypatch.setattr(type(window), "_offer_to_save", lambda _self: False)
        window._home.ready_button.click()
        assert window.bus is first and window.bus.document.parts
        window.on_home()
        monkeypatch.setattr(type(window), "_offer_to_save", lambda _self: True)
        _pick(monkeypatch, "night-light", None)
        window._home.ready_button.click()
        assert window.bus is not first
        # A new design is called what it started from, and Undo takes the parts before the name.
        assert window.bus.document.meta.name == "Night Light"
        window.bus.undo()
        assert not window.bus.document.parts and window.bus.document.meta.name == "Night Light"
        window.bus.redo()
        # A circuit no controller waits for comes as it is, into a sheet with nothing else on it.
        assert "Red LED" not in [part.value for part in window.bus.document.parts]
        assert window.bus.document.parts
    finally:
        _close(window)


def test_placing_and_wiring_from_the_sheet_bring_the_board_to_the_front(monkeypatch) -> None:
    window = _blank_window()
    monkeypatch.setattr(type(window), "_offer_a_board_size", lambda *_args, **_more: True)
    _insert(window, monkeypatch, "guitar-booster")
    window.show_schematic()
    assert window.schematic_is_showing()
    window.on_schematic_place_all()
    assert window.bus.document.components and window.board_is_showing()
    window.show_schematic()
    window.on_quick_autowire()
    assert window.bus.document.conductors and window.board_is_showing()
    _close(window)
