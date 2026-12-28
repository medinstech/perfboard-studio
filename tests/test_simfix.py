"""The button beside a warning of a running circuit: what it offers, and that it is right."""

from __future__ import annotations

import os
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from perfboard_studio.command import CommandBus
from perfboard_studio.commands import SwapPinsPayload
from perfboard_studio.erc import RULES as CHECKED
from perfboard_studio.simfix import RULES, fixes_for
from perfboard_studio.simulation import MESSAGES, Simulation

from .test_jobs import cut, given
from .test_powerup import bench
from .test_readycircuit import put
from .test_simulation import LOOKUP, codes, stock
from .test_ui import _blank_window, _close


def test_every_name_in_the_table_is_one_of_theirs() -> None:
    assert not RULES.keys() - MESSAGES.keys()
    assert not {rule for rules in RULES.values() for rule in rules} - set(CHECKED)


def swapped(id_: str, ref: str, one: str, other: str) -> CommandBus:
    bus = given(id_)
    assert bus.dispatch("net.swapPins", SwapPinsPayload(ref=ref, pin_a=one, pin_b=other)).ok
    return bus


@pytest.mark.parametrize(("id_", "ref", "one", "other", "told"), [
    ("distance-alarm", "U1", "1", "2", "supply-on-wrong-pin"),
    ("motor-speed", "Q1", "1", "2", "control-on-load"),
    ("button-lamp", "SW1", "2", "", "leg-open"),
    # The wire is there, and so is the leg.
    ("knob-servo", "J1", "1", "", "floating-input"),
])
def test_one_step_puts_it_right(id_: str, ref: str, one: str, other: str, told: str) -> None:
    if other:
        bus = swapped(id_, ref, one, other)
    else:
        bus = given(id_)
        cut(bus, ref, one)
    simulation = Simulation(bus.document, LOOKUP)
    assert codes(simulation) == {told}
    (fix,) = [fix for fix, found in zip(fixes_for(bus.document, LOOKUP, simulation.findings), simulation.findings,
                                        strict=True) if found.code == told]
    assert fix is not None and bus.dispatch(fix.command_type, fix.payload).ok
    after = Simulation(bus.document, LOOKUP)
    after.advance(0.2)
    assert told not in codes(after)


def test_a_transistor_of_the_other_kind_is_changed_for_the_right_one() -> None:
    bus = given("door-alarm")
    wrong = replace(bus.document, parts=tuple(
        replace(stock("Q1", "bc557"), id=p.id) if p.ref == "Q1" else p for p in bus.document.parts))
    simulation = Simulation(wrong, LOOKUP)
    assert codes(simulation) == {"pnp-for-npn"}
    (fix,) = fixes_for(wrong, LOOKUP, simulation.findings)
    assert fix is not None


def test_a_capsule_with_a_leg_off_is_told_and_joined() -> None:
    bus = bench()
    put(bus, "clap-light-555")
    cut(bus, "MK1", "2")
    findings = Simulation(bus.document, LOOKUP).findings
    assert [(f.code, f.ref) for f in findings] == [("power-pin-open", "MK1")]
    (fix,) = fixes_for(bus.document, LOOKUP, findings)
    assert fix is not None and bus.dispatch(fix.command_type, fix.payload).ok
    assert not Simulation(bus.document, LOOKUP).findings


def test_a_battery_with_a_lead_off_is_not_given_another_beside_it() -> None:
    bus = given("plant-watering")
    cut(bus, "BT1", "1")
    findings = Simulation(bus.document, LOOKUP).findings
    assert {f.code for f in findings} == {"battery-open", "rail-unfed"}
    fixes = fixes_for(bus.document, LOOKUP, findings)
    told = [f.code for f in findings]
    assert fixes[told.index("rail-unfed")] is None
    lead = fixes[told.index("battery-open")]
    assert lead is not None and bus.dispatch(lead.command_type, lead.payload).ok
    assert not Simulation(bus.document, LOOKUP).findings


def test_a_circuit_with_nothing_wrong_asks_nobody() -> None:
    bus = given("distance-alarm")
    assert fixes_for(bus.document, LOOKUP, Simulation(bus.document, LOOKUP).findings) == []


def test_the_button_beside_a_warning_changes_the_circuit_and_runs_it_again() -> None:
    app = QApplication.instance() or QApplication([])
    window = _blank_window()
    try:
        window.bus = window._new_bus(swapped("distance-alarm", "U1", "1", "2").document)
        window._subscribe_bus()
        window.on_simulate()
        running = window._simulation_window
        assert running is not None and running.simulation is not None
        running.timer.stop()
        running._show_tables()
        table = running.warning_table
        assert codes(running.simulation) == {"supply-on-wrong-pin"} and not table.isColumnHidden(2)
        button = table.cellWidget(0, 2)
        assert isinstance(button, QPushButton) and button.text()
        running.tabs.setCurrentWidget(table)
        app.processEvents()
        assert button.width() >= button.sizeHint().width() and button.height() >= button.sizeHint().height()
        button.click()
        app.processEvents()
        window.flush_pending_checks()
        running._show_tables()
        assert not codes(running.simulation) and table.rowCount() == 0 and table.isColumnHidden(2)
        window.bus.undo()
        window.flush_pending_checks()
        running._show_tables()
        assert codes(running.simulation) == {"supply-on-wrong-pin"} and table.cellWidget(0, 2) is not None
    finally:
        _close(window)
