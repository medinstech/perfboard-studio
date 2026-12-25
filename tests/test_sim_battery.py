"""The simulator offers a battery to a circuit that has nothing to run from."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from perfboard_studio.catalog import catalog_part
from perfboard_studio.commands import AddNetPayload, AddPartPayload
from perfboard_studio.model import DocumentMeta, NetNode
from perfboard_studio.ui import main as main_module
from tests.test_ui import _close, _window_on

WHEN = "2026-01-01T00:00:00.000Z"


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication(["perfboard-studio-tests"])


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(main_module.MainWindow, "_create_3d_widget", lambda self: None)
    made = _window_on(
        main_module.create_starter_document(DocumentMeta(name="x", created=WHEN, modified=WHEN))
    )
    yield made
    if made._simulation_window is not None:
        made._simulation_window.close()
    _close(made)


def add(window, name: str, payload) -> None:
    result = window.bus.dispatch(name, payload)
    assert result.ok, result


def resistor_and_led(window) -> None:
    add(window, "part.add", AddPartPayload(ref="R1", footprint_id="r-axial-3", value="470"))
    add(window, "part.add", AddPartPayload(
        ref="D1", footprint_id="led-5mm", value="red", pin_names=(("1", "A"), ("2", "K")),
    ))
    add(window, "net.add", AddNetPayload(name="N1", nodes=(NetNode("R1", "2"), NetNode("D1", "1"))))


def simulator(window):
    window.on_simulate()
    window._simulation_window.timer.stop()
    return window._simulation_window


def test_a_circuit_with_no_supply_is_offered_a_battery_and_runs_from_it(window) -> None:
    resistor_and_led(window)
    shown = simulator(window)
    assert not shown.battery_button.isHidden()
    shown.battery_button.click()
    parts = {part.ref: part for part in window.bus.document.parts}
    assert parts["BT1"].symbol == "battery" and "4.5V" in parts["BT1"].value
    assert window.schematic_is_showing() and window._schematic_ref == "BT1"
    assert "BT1" in window.statusBar().currentMessage()
    # Once it is there it is not offered again.
    assert shown.battery_button.isHidden()
    add(window, "net.add", AddNetPayload(name="V", nodes=(NetNode("R1", "1"), NetNode("BT1", "1"))))
    add(window, "net.add", AddNetPayload(name="G", nodes=(NetNode("D1", "2"), NetNode("BT1", "2"))))
    for _ in range(20):
        shown.tick(0.05)
    node = shown.simulation.node_named("N1")
    # An LED's drop above the battery's minus: it is lit.
    assert 1.5 < shown.simulation.volts[node.index] < 2.5
    # One step takes it back out.
    for _ in range(3):
        window.bus.undo()
    assert {part.ref for part in window.bus.document.parts} == {"R1", "D1"}


def test_a_battery_is_not_offered_where_it_is_no_help(window) -> None:
    # Nothing drawn: the page says what to draw.
    shown = simulator(window)
    assert shown.battery_button.isHidden()
    # A circuit with a supply of its own.
    window._load_path(main_module.examples_dir() / "ne555-astable.perf")
    shown = simulator(window)
    assert shown.battery_button.isHidden()


@pytest.mark.parametrize(
    "supply",
    ["battery-aa-holder", "battery-9v-clip", "dc-jack-panel", "power-terminal-2", "power-header-2"],
)
@pytest.mark.parametrize("joined", [False, True])
def test_a_supply_drawn_but_not_on_the_board_yet_is_not_offered_again(
    window, supply, joined
) -> None:
    resistor_and_led(window)
    part = catalog_part(supply)
    add(window, "part.add", AddPartPayload(
        ref="P1", footprint_id=part.footprint_id, value=part.placed_value,
        pin_names=part.pin_names, pin_roles=part.pin_roles, symbol=part.symbol,
    ))
    if joined:
        for name, end, pin in (("V", ("R1", "1"), "1"), ("G", ("D1", "2"), "2")):
            nodes = (NetNode(*end), NetNode("P1", pin))
            add(window, "net.add", AddNetPayload(name=name, nodes=nodes))
    shown = simulator(window)
    shown.wiring_box.setCurrentIndex(shown.wiring_box.findData("board"))
    shown.wiring_box.activated.emit(shown.wiring_box.currentIndex())
    assert not shown.simulation.supplies and shown.battery_button.isHidden()
    # Named as what it is: there, and not reaching the board.
    assert "P1" in shown.note.text()
    assert "P1" in shown.warning_table.item(0, 1).text()


def test_the_battery_offered_is_one_a_five_volt_chip_takes(window) -> None:
    resistor_and_led(window)
    shown = simulator(window)
    shown.battery_button.click()
    (supply,) = shown.simulation.supplies
    assert supply.volts == 4.5 and not supply.assumed


def test_two_supplies_drawn_and_not_wired_are_said_as_two(window) -> None:
    resistor_and_led(window)
    part = catalog_part("battery-aa-holder")
    for ref in ("BT1", "BT2"):
        add(window, "part.add", AddPartPayload(
            ref=ref, footprint_id=part.footprint_id, value=part.placed_value,
            pin_names=part.pin_names, symbol=part.symbol,
        ))
    shown = simulator(window)
    shown.wiring_box.setCurrentIndex(shown.wiring_box.findData("board"))
    shown.wiring_box.activated.emit(shown.wiring_box.currentIndex())
    assert "BT1, BT2 are drawn" in shown.note.text()
