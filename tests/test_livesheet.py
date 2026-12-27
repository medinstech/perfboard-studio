"""The drawing as the simulation window shows it (``ui/livesheet.py``): a circuit runs in front
of somebody before it is on any board."""

from __future__ import annotations

import os
import pathlib
from dataclasses import replace
from datetime import datetime

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter, QPicture, QWheelEvent
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from perfboard_studio.commands import UpdatePartPayload
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import PerfDocument
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.schematic import build_schematic
from perfboard_studio.ui import livesheet, simpanel, viewsch
from perfboard_studio.ui.simpanel import SimulationWindow

from .test_jobs import given, put
from .test_simulation import circuit, pins_of, stock

EXAMPLES = pathlib.Path(__file__).resolve().parent.parent / "examples"


def example(name: str) -> PerfDocument:
    return parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))


@pytest.fixture
def opened(monkeypatch):
    app = QApplication.instance() or QApplication(["perfboard-studio-tests"])
    assert app is not None
    monkeypatch.setattr(simpanel, "SLICE_S", 60.0)
    made: list[SimulationWindow] = []

    def make(doc: PerfDocument, wiring: str = "") -> SimulationWindow:
        window = SimulationWindow(
            None, footprint_lookup(), on_select_refs=lambda refs: None,
            on_select_net=lambda net: None,
        )
        window.refresh(doc, doc)
        if wiring:
            window.wiring_box.setCurrentIndex(window.wiring_box.findData(wiring))
            window._on_wiring_chosen()
        window.resize(1160, 740)
        window.show()
        window.timer.stop()
        QApplication.processEvents()
        made.append(window)
        return window

    yield make
    for window in made:
        window.close()
        window.deleteLater()


def run(window: SimulationWindow, seconds: float) -> None:
    for _ in range(round(seconds * 20)):
        window.tick(0.05)


def centre(window: SimulationWindow, ref: str) -> QPointF:
    sheet = window.sheet
    symbol = next(s for s in sheet.drawing.symbols if s.ref == ref)
    return sheet._transform().map(sheet._box(symbol).center())


def mouse(window: SimulationWindow, kind: QEvent.Type, at: QPointF) -> None:
    down = kind is QEvent.Type.MouseButtonPress
    button = Qt.MouseButton.NoButton if kind is QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    held = Qt.MouseButton.LeftButton if down else Qt.MouseButton.NoButton
    sheet = window.sheet
    QApplication.sendEvent(sheet, QMouseEvent(
        kind, at, QPointF(sheet.mapToGlobal(at.toPoint())), button, held,
        Qt.KeyboardModifier.NoModifier,
    ))


def test_a_circuit_that_is_on_no_board_yet_runs_on_its_drawing(opened) -> None:
    """The first example Home offers. Half the window was empty, and under it was a line about
    pointing at holes."""
    window = opened(example("ne555-blinker/ne555-blinker"))
    assert window.shown_in.currentWidget() is window.sheet
    assert "hole" not in window.probe_label.text()
    lit = set()
    for _ in range(40):
        run(window, 0.05)
        lit.add(window.sheet._lamps["LED1"][0] > 0.1)
    assert lit == {True, False}, "the LED blinks"
    live = window.sheet.live_lines
    assert live is not None and live.highest == pytest.approx(9.0, abs=0.1)
    assert len({colour.name() for colour in live._colours if colour is not None}) >= 3
    assert any(abs(amps) > 1e-3 for amps in live._amps)


def test_the_live_wires_are_in_the_picture_and_go_with_the_tick(opened) -> None:
    window = opened(example("ne555-blinker/ne555-blinker"))
    run(window, 0.1)

    def picture() -> QImage:
        return window.sheet.grab().toImage()

    live = picture()
    window.flow_tick.setChecked(False)
    assert window.sheet.live_lines is None
    assert picture() != live


def test_a_wire_and_a_part_are_read_and_clicked(opened) -> None:
    window = opened(example("ne555-blinker/ne555-blinker"))
    run(window, 0.2)
    window._showing = window._chosen = []
    window._fill_nets()
    net = next(n for n in window._system.nets if n.name == "LED_A")
    a, b = next(path for net_id, path in window.sheet._wires if net_id == net.id)[:2]
    at = window.sheet._transform().map((a + b) / 2)
    mouse(window, QEvent.Type.MouseMove, at)
    assert window.probe_label.text().startswith("LED_A: ")
    mouse(window, QEvent.Type.MouseButtonPress, at)
    mouse(window, QEvent.Type.MouseButtonRelease, at)
    assert [lane.name for lane in window.scope.lanes] == ["LED_A"]
    mouse(window, QEvent.Type.MouseMove, centre(window, "R2"))
    assert window.probe_label.text().startswith("R2 · 470")
    mouse(window, QEvent.Type.MouseButtonPress, centre(window, "R2"))
    assert window.tabs.currentWidget() is window.part_table


def test_a_button_on_the_drawing_is_pressed(opened) -> None:
    window = opened(example("arduino-io-shield"), "circuit")
    ref = next(iter(sorted(window.sheet.live)))
    control = next(c for c in window.simulation.controls if c.ref == ref)
    before = control.value
    mouse(window, QEvent.Type.MouseButtonPress, centre(window, ref))
    assert control.value != before
    mouse(window, QEvent.Type.MouseButtonRelease, centre(window, ref))
    assert control.value == before


def test_the_wheel_goes_closer_to_what_is_under_the_pointer(opened) -> None:
    window = opened(example("atmega328-relay"), "circuit")
    sheet = window.sheet
    at = centre(window, "U1")
    under = sheet._on_sheet(at)

    def turn(steps: int) -> None:
        QApplication.sendEvent(sheet, QWheelEvent(
            at, QPointF(sheet.mapToGlobal(at.toPoint())), QPoint(), QPoint(0, steps * 120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False,
        ))

    fitted = sheet._transform()
    turn(3)
    assert sheet._transform().m11() > fitted.m11() * 1.5
    assert (sheet._on_sheet(at) - under).manhattanLength() < 0.5
    turn(-20)
    assert sheet._transform() == fitted


def test_moving_the_sheet_works_out_its_names_once_and_the_wheel_sharpens_when_it_rests(
    opened, monkeypatch
) -> None:
    """Every step of a drag worked the names' places out again, at 60 ms a frame."""
    window = opened(example("atmega328-relay"), "circuit")
    sheet = window.sheet
    worked: list[int] = []
    real = viewsch.label_places
    monkeypatch.setattr(
        viewsch, "label_places", lambda *a, **k: (worked.append(1), real(*a, **k))[1]
    )
    at = centre(window, "U1")
    QApplication.sendEvent(sheet, QWheelEvent(
        at, QPointF(sheet.mapToGlobal(at.toPoint())), QPoint(), QPoint(0, 1200),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    ))
    turning = sheet.grab().toImage()
    assert not worked and sheet._moving.isActive(), "stretched while the wheel turns"
    sheet._moving.stop()
    settled = sheet.grab().toImage()
    assert worked and settled != turning
    worked.clear()
    drawn: list[int] = []
    paint = viewsch.SheetItem.paint
    monkeypatch.setattr(
        viewsch.SheetItem, "paint", lambda *a: (drawn.append(1), paint(*a))[1]
    )
    start = QPointF(8, 8)
    assert sheet._read_at(start) == ("", "")
    mouse(window, QEvent.Type.MouseButtonPress, start)
    last = settled
    for step in range(1, 24):
        mouse(window, QEvent.Type.MouseMove, start + QPointF(10 * step, 0))
        now = sheet.grab().toImage()
        assert now != last, step
        last = now
    assert not worked
    assert len(drawn) == 230 // livesheet.SPARE_PX, "only when the picture's edge is reached"
    # What was brought in from outside the widget is what a fresh drawing has there.
    sheet._moving.stop()
    fresh = sheet.grab().toImage()
    ratio = fresh.devicePixelRatio()
    assert len(drawn) == 230 // livesheet.SPARE_PX + 1
    apart = sum(
        abs(fresh.pixelColor(x, y).lightness() - last.pixelColor(x, y).lightness()) > 60
        for x in range(0, round(90 * ratio), 2) for y in range(0, fresh.height(), 3)
    )
    assert apart < 0.01 * 45 * ratio * fresh.height() / 3


def test_an_empty_document_is_told_what_to_draw(opened) -> None:
    doc = example("ne555-astable")
    window = opened(replace(
        doc, parts=(), components=(), nets=(), conductors=(), sheet=(), sheet_wires=()
    ))
    assert window.shown_in.currentIndex() == 2
    assert window.note.isHidden() and window.flow_tick.isHidden()
    assert window.probe_label.text() == ""
    window._on_wiring_chosen()
    assert window.shown_in.currentIndex() == 2


def test_a_line_that_stands_still_gives_its_lane_to_one_that_moves(opened) -> None:
    """The 555's CTRL stood at 6 V in the place of the capacitor's rise and fall."""
    window = opened(example("ne555-blinker/ne555-blinker"))
    assert window._showing == ["OUT", "CTRL", "DISCH"]
    run(window, 0.6)
    assert [lane.name for lane in window.scope.lanes] == ["OUT", "THRESH", "DISCH"]
    ticked = {
        window.net_table.item(row, 0).text()
        for row in range(window.net_table.rowCount())
        if window.net_table.item(row, 0).checkState() is Qt.CheckState.Checked
    }
    assert ticked == {"OUT", "THRESH", "DISCH"}


def test_lanes_somebody_chose_are_left_as_they_are(opened) -> None:
    window = opened(example("ne555-blinker/ne555-blinker"))
    cell = window.net_table.findItems("LED_A", Qt.MatchFlag.MatchExactly)[0]
    cell.setCheckState(Qt.CheckState.Checked)
    run(window, 1.0)
    assert window._showing == ["OUT", "CTRL", "DISCH", "LED_A"]


def test_numbered_lines_open_in_the_order_they_count_in(opened) -> None:
    window = opened(example("led-heart"), "circuit")
    assert window._showing == ["DRV1", "DRV2", "DRV3"]


@pytest.mark.parametrize("circuit", ["door-opener", "motor-speed", "eight-leds"])
@pytest.mark.parametrize("size", [(431, 434), (700, 500)])
def test_no_name_runs_off_the_sheet(opened, circuit: str, size: tuple[int, int]) -> None:
    """Names keep their size on a sheet drawn small, and the value of the last part went past the
    side of the window."""
    sheet = opened(example("led-heart")).sheet
    sheet.resize(*size)
    sheet.show_sheet(build_schematic(given(circuit).document, footprint_lookup()))
    names = QPicture()
    painter = QPainter(names)
    painter.setFont(sheet.font())
    painter.setTransform(sheet._transform())
    sheet._sheet_item()._labels(painter)
    painter.end()
    said = names.boundingRect()
    assert not said.isEmpty()
    assert said.left() >= 0 and said.right() <= sheet.width()
    assert said.top() >= 0 and said.bottom() <= sheet.height() - livesheet.BAND_PX


def test_the_window_starts_a_clock_at_the_time_it_is(opened) -> None:
    before = datetime.now().replace(microsecond=0)
    simulation = opened(given("desk-clock").document).simulation
    clocks = [m.bus.device for m in simulation.models.values() if m.bus and m.bus.device.address == 0x68]
    assert len(clocks) == 1 and before <= clocks[0]._from <= datetime.now()


def phone(window: SimulationWindow) -> dict[str, QPushButton]:
    """The buttons that send what the phone would, by what they say."""
    return {b.text(): b for b in window._knobs.findChildren(QPushButton)
            if not b.isHidden() and b.toolTip().startswith("Sends ")}


def test_a_robot_is_driven_by_the_buttons_of_its_phone(opened) -> None:
    window = opened(given("phone-robot").document)
    assert not phone(window), "nothing listens before its program runs"
    chip = window.simulation.programmable[0].ref
    window.run_job(chip)
    window.timer.stop()
    keys = phone(window)
    assert set(keys) == {"Forwards", "Turn Left", "Stop", "Turn Right", "Backwards"}
    QApplication.processEvents()
    # As the arrows of a car's remote: ahead above the others, back below them.
    assert keys["Forwards"].y() < keys["Stop"].y() < keys["Backwards"].y()
    assert keys["Turn Left"].x() < keys["Stop"].x() < keys["Turn Right"].x()
    run(window, 0.5)

    def goes() -> bool:
        return window.simulation.reading("M1").state == "turning"

    assert not goes()
    keys["Forwards"].pressed.emit()
    run(window, 2.5)
    assert goes(), "it stops a second after the last letter, and the button is still held"
    keys["Forwards"].released.emit()
    run(window, 1.6)
    assert not goes()
    said = window._papers[chip].split("\n")
    assert [line for line in said if line] == ["forwards", "stopped"]
    # The line was low until the program began, which is not a letter: the far end has heard none,
    # and it is the program whose words are shown.
    assert window._papers["J1"] == "" and window.serial_box.currentData() == chip


def test_a_button_of_the_phone_that_went_while_it_was_held_sends_no_more(opened) -> None:
    window = opened(given("phone-lamp").document)
    window.run_job("U1")
    window.timer.stop()
    keys = phone(window)
    assert set(keys) == {"Switch On", "Switch Off"}
    run(window, 0.5)
    keys["Switch On"].pressed.emit()
    run(window, 0.2)
    assert window.simulation.reading("J2").state == "energised"
    window.restart()
    window.timer.stop()
    assert window._holding is None
    run(window, 1.0)
    assert window.simulation.reading("J2").state == "released"


def test_a_control_says_which_of_its_parts_it_is_only_where_its_words_do_not(opened) -> None:
    window = opened(given("oven-thermometer").document)
    said = [label.text() for label in window._knobs.findChildren(QLabel)]
    assert said.count("J1 · MAX6675") == 2 and not any(name.startswith("J1 TC") for name in said)


def test_a_board_of_relays_says_on_itself_which_are_pulled_in(opened) -> None:
    pins = pins_of("relay-module-4ch")
    window = opened(circuit([stock("J1", "relay-module-4ch")], P5V=f"J1.{pins['VCC']}",
                            GND=f"J1.{pins['GND']} J1.{pins['IN1']} J1.{pins['IN4']}"))
    run(window, 0.3)
    assert window.simulation is not None
    assert window._doing(window.simulation) == {"J1": "pulled in · 1, 4"}


def test_a_button_that_turns_a_relay_over_does_it_once_however_long_it_is_held(opened) -> None:
    window = opened(given("phone-relays").document)
    window.run_job("U1")
    window.timer.stop()
    keys = phone(window)
    QApplication.processEvents()
    # A row of relays and no car's remote, with what turns all of them off below.
    row = [keys[f"Relay {n}"] for n in (1, 2, 3, 4)]
    assert len({key.y() for key in row}) == 1 and sorted(row, key=lambda key: key.x()) == row
    assert keys["All Off"].y() > row[0].y()
    run(window, 0.5)
    row[1].pressed.emit()
    run(window, 1.5)
    row[1].released.emit()
    assert window._doing(window.simulation) == {"J2": "pulled in · 2"}
    assert [line for line in window._papers["U1"].split("\n") if line] == ["relay 2 on"]


def jobs(window: SimulationWindow) -> dict[str, QPushButton]:
    """What can be pressed to run what a circuit is for, by the hint it has."""
    QApplication.processEvents()
    ready = window._ready_jobs(window.simulation.programmable[0])
    hints = {simpanel.jobwords.said(job)[1] for job, _ in ready}
    return {b.text(): b for b in window._knobs.findChildren(QPushButton)
            if b.isVisibleTo(window) and b.toolTip() in hints}


def test_each_circuit_of_a_board_has_its_own_program_to_run(opened) -> None:
    """The second circuit put on a controller had none: only the first was offered."""
    bus = given("doorbell")
    put(bus, "power-meter")
    window = opened(bus.document)
    chip = window.simulation.programmable[0].ref
    assert set(jobs(window)) == {"Run the doorbell", "Run the power meter"}
    jobs(window)["Run the doorbell"].click()
    window.timer.stop()
    assert window._programs[chip].program.name == "job-doorbell"
    assert set(jobs(window)) == {"Run the power meter"}, "the one that runs is not offered again"
    # Something is changed on the board: it goes on with the one that was picked, the second.
    bus.dispatch("meta.set", {"name": "Hall"})
    window.refresh(bus.document, bus.document)
    window.timer.stop()
    assert window._programs[chip].program.name == "job-doorbell"
    jobs(window)["Run the power meter"].click()
    window.timer.stop()
    assert window._programs[chip].program.name == "job-power-meter"
    assert set(jobs(window)) == {"Run the doorbell"}


def test_the_program_that_was_picked_is_kept_when_its_circuit_changes(opened) -> None:
    bus = given("doorbell")
    put(bus, "power-meter")
    window = opened(bus.document)
    chip = window.simulation.programmable[0].ref
    jobs(window)["Run the doorbell"].click()
    window.timer.stop()
    button = next(part.id for part in bus.document.parts if part.ref == "SW1")
    assert bus.dispatch("part.update", UpdatePartPayload(id=button, ref="SW9")).ok
    window.refresh(bus.document, bus.document)
    window.timer.stop()
    kept = window._programs[chip]
    assert kept.job is not None and kept.job.id == "doorbell" and "SW9" in kept.job.says()


def test_two_circuits_of_one_kind_are_told_apart_by_a_part(opened) -> None:
    bus = given("button-lamp")
    put(bus, "button-lamp")
    window = opened(bus.document)
    chip = window.simulation.programmable[0].ref
    assert len(jobs(window)) == 2 and all(name.endswith((" · SW1", " · SW2")) for name in jobs(window))
    next(button for name, button in jobs(window).items() if name.endswith("SW2")).click()
    window.timer.stop()
    kept = window._programs[chip].job
    assert kept is not None and "SW2" in kept.says()
    assert [name[-3:] for name in jobs(window)] == ["SW1"]
    window.refresh(bus.document, bus.document)
    window.timer.stop()
    assert window._programs[chip].job == kept
