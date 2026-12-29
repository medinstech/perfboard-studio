"""The simulation's window (``ui/simpanel.py``): what it says, what it turns, and when it runs.

The circuit's own behaviour is ``test_simulation.py``'s. These drive ``tick`` with a wall clock
of their own rather than waiting for the timer, so they say the same thing on a slow machine.
"""

from __future__ import annotations

import itertools
import os
import pathlib
import string
import sys
import time
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QPushButton

from perfboard_studio.boardtester import job_program
from perfboard_studio.commands import DeleteConductorPayload
from perfboard_studio.firmware import detect_mcus
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.jobs import find_job
from perfboard_studio.model import HoleCoord, PerfDocument
from perfboard_studio.persist import parse_document_or_throw, serialize_document
from perfboard_studio.simcards import CARDS
from perfboard_studio.simparts import STATES, Reading
from perfboard_studio.simulation import (
    DRIVE_KINDS,
    GUITAR,
    MESSAGES,
    SimFinding,
    Simulation,
    message_fields,
)
from perfboard_studio.snippets import BUILTIN_SNIPPETS, plan_insert_snippet
from perfboard_studio.ui import i18n, simlive, simpanel
from perfboard_studio.ui.simpanel import SimulationWindow, amount, scale_of

from .test_attiny import tiny_lamp
from .test_jobs import given, put
from .test_simulation import R, _bridged, circuit, part, pins_of, stock
from .test_snippets import _make_bus

EXAMPLES = pathlib.Path(__file__).resolve().parent.parent / "examples"


def _app() -> QApplication:
    app = QApplication.instance()
    return app if isinstance(app, QApplication) else QApplication(["perfboard-studio-tests"])


def example(name: str) -> PerfDocument:
    return parse_document_or_throw((EXAMPLES / name).read_text(encoding="utf-8"))


@pytest.fixture
def opened(monkeypatch):
    """A window on an example, with the timer never started: the test is its clock. The engine
    gets all the time it asks for, so that a busy machine cannot change an answer."""
    _app()
    monkeypatch.setattr(simpanel, "SLICE_S", 60.0)
    monkeypatch.setattr(simpanel, "FIRST_INSTANT_S", 60.0)
    made = []

    def make(board: str | PerfDocument, **changes) -> SimulationWindow:
        doc = replace(example(board) if isinstance(board, str) else board, **changes)
        window = SimulationWindow(
            None, footprint_lookup(),
            on_select_refs=lambda refs: window.picked.append(refs),
            on_select_net=lambda net: window.picked.append(net),
        )
        window.picked = []
        window.refresh(doc, doc)
        made.append(window)
        return window

    yield make
    for window in made:
        window.close()
        window.deleteLater()


def run(window: SimulationWindow, seconds: float) -> None:
    for _ in range(round(seconds * 20)):
        window.tick(0.05)


def voltage(window: SimulationWindow, name: str) -> float:
    assert window.simulation is not None
    node = window.simulation.node_named(name)
    assert node is not None
    return window.simulation.volts[node.index]


# -- every word the engine can hand over -----------------------------------


@pytest.mark.parametrize("language", ["en", "tr", "zh"])
def test_the_window_has_a_sentence_for_everything_the_engine_can_say(language: str) -> None:
    before = i18n.language()
    try:
        i18n.set_language(language)
        said = simpanel.messages()
        assert set(said) == set(MESSAGES)
        assert set(simpanel.states()) == set(STATES)
        assert set(simpanel.drive_kinds()) == set(DRIVE_KINDS)
        for code, template in MESSAGES.items():
            if language == "en":
                assert said[code] == template
            else:
                assert said[code] != template, code
            fields = {name for _, name, _, _ in string.Formatter().parse(template) if name}
            shown = {name for _, name, _, _ in string.Formatter().parse(said[code]) if name}
            assert shown == fields, code
        words = simpanel.states()
        assert len(set(words.values())) == len(words)
    finally:
        i18n.set_language(before)


@pytest.mark.parametrize(
    ("value", "unit", "said"),
    [(4.999, "V", "5.00 V"), (0.0123, "A", "12.3 mA"), (0.99999, "A", "1.00 A"),
     (-0.6644, "V", "-664 mV"), (4.6e-8, "V", "0 V"), (0, "W", "0 W"), (1440, "Hz", "1.44 kHz"),
     (99.97, "V", "100 V")],
)
def test_an_amount_is_said_as_a_meter_says_it(value: float, unit: str, said: str) -> None:
    assert amount(value, unit) == said


def test_a_lanes_scale_holds_its_trace_and_nought() -> None:
    for values in ([0.0, 4.98], [-9.0, 9.0], [-3.2, 0.0], [0.0], [], [11.9, 12.1], [1e-7, 0.0]):
        low, high = scale_of(values)
        assert low <= min(values, default=0.0) and max(values, default=0.0) <= high
        assert low <= 0 <= high and high > low


def test_a_pulse_too_short_for_the_trace_stays_in_its_lane(opened, monkeypatch) -> None:
    """A power-on pulse no sample of the trace kept was drawn on a scale of 0.06 V, eight volts
    tall, over the lane above it."""
    window = opened("led-heart-555.perf")
    run(window, 3.0)
    q0 = next(lane.node for lane in window.scope.lanes if lane.name == "Q0")
    reach = max(high[q0] for _, _, high in window.simulation.folds)
    assert reach > 1 > 10 * max(v[q0] for _, v in window.simulation.trace)
    held = []

    def watched(values):
        held.append(scale_of(values))
        return held[-1]

    monkeypatch.setattr(simpanel, "scale_of", watched)
    window.scope.grab()
    assert held[[lane.name for lane in window.scope.lanes].index("Q0")][1] >= reach


def test_what_has_left_the_window_is_not_drawn_at_its_edge() -> None:
    trace = [(k / 10, (float(k),)) for k in range(10)]
    assert [at for at, _ in simpanel.shown_from(0.45, trace)] == [0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
    assert simpanel.shown_from(0.0, trace) == trace
    assert simpanel.shown_from(5.0, trace) == trace[-1:]
    assert simpanel.shown_from(0.0, []) == []


# -- the run ---------------------------------------------------------------


def test_the_run_keeps_the_wall_clocks_time(opened) -> None:
    """A step ends a little past the mark, and thirty of those a second ran a five-second
    window a fifth too fast."""
    window = opened("led-heart-555.perf")
    began = window.simulation.time
    run(window, 4.0)
    assert window.simulation.time - began == pytest.approx(4.0, abs=0.03)
    window.window_box.setCurrentIndex(window.window_box.findData(0.1))
    began = window.simulation.time
    run(window, 4.0)
    assert window.simulation.time - began == pytest.approx(4.0 / 50, abs=0.001)


def test_a_leds_glow_on_the_board_follows_the_counter(opened) -> None:
    window = opened("led-heart-555.perf")
    lit = set()
    for _ in range(12):
        run(window, 0.5)
        lit |= {ref for ref, glow in window.picture.glows.items()
                if glow.isVisible() and glow.opacity() > 0.3}
    assert len(lit) == 10


def test_a_supply_turned_down_and_off_is_the_runs_alone(opened) -> None:
    window = opened("ne555-astable.perf")
    before = serialize_document(window._system)
    supply = window.simulation.supplies[0]
    from perfboard_studio.ui.numberbox import NumberBox

    box = window._knobs.findChildren(NumberBox)[0]
    box.setValue(7.0)
    run(window, 0.2)
    assert voltage(window, "VCC") == pytest.approx(7.0, abs=0.05)
    next(c for c in window._knobs.findChildren(QCheckBox) if c.text() == supply.label).click()
    run(window, 0.5)
    assert window.simulation.supply_amps(supply.id) == pytest.approx(0.0, abs=1e-6)
    assert serialize_document(window._system) == before


def test_pressing_a_button_on_the_board_presses_it_in_the_circuit(opened) -> None:
    window = opened("atmega328-relay.perf")
    window.resize(1160, 740)
    window.show()
    window.timer.stop()
    picture = window.picture
    item = next(i for i in picture.board_scene.component_items.values() if i.comp.ref == "SW1")
    at = picture.mapFromScene(item.mapToScene(item._local_outline()).boundingRect().center())

    def mouse(kind: QEvent.Type) -> None:
        held = Qt.MouseButton.LeftButton
        QApplication.sendEvent(picture.viewport(), QMouseEvent(
            kind, QPointF(at), QPointF(picture.viewport().mapToGlobal(at)), held, held,
            Qt.KeyboardModifier.NoModifier))

    def pressed() -> float:
        return next(c.value for c in window.simulation.controls if c.ref == "SW1")

    mouse(QEvent.Type.MouseButtonPress)
    assert pressed() == 1.0
    mouse(QEvent.Type.MouseButtonRelease)
    assert pressed() == 0.0
    # Nor is one left held down in a window that was closed on it.
    mouse(QEvent.Type.MouseButtonPress)
    window.close()
    assert pressed() == 0.0
    assert not window.timer.isActive()


def test_a_slide_switch_moves_on_from_the_board(opened) -> None:
    window = opened("led-heart-555.perf")
    window._on_part_pressed("SW1")
    assert next(c.value for c in window.simulation.controls if c.ref == "SW1") == 1.0
    choice = window._control_widgets["SW1"]
    assert isinstance(choice, QComboBox) and choice.currentIndex() == 1


# -- what it admits to -----------------------------------------------------


def test_what_is_not_simulated_is_named_where_nobody_can_miss_it(opened) -> None:
    window = opened("atmega328-relay.perf")
    assert "U1" in window.note.text() and "Y1" in window.note.text()
    left_out = [s.ref for s in window.simulation.skipped]
    listed = [window.limits_table.item(row, 0).text() for row in range(len(left_out))]
    assert listed == left_out
    marked = [window.net_table.item(row, 0).text() for row in range(window.net_table.rowCount())]
    assert sum(name.endswith(" ?") for name in marked) == sum(
        node.uncertain for node in window.simulation.nodes) > 0
    assert opened("ne555-astable.perf").note.isHidden()


def test_a_warning_is_listed_in_words_and_leads_to_its_part(opened) -> None:
    window = opened("led-heart-555.perf")
    supply = window.simulation.supplies[0]
    window.simulation.set_supply(supply.id, 40.0)
    run(window, 1.0)
    findings = window.simulation.findings
    assert findings and window.warning_table.rowCount() == len(findings)
    for row, finding in enumerate(findings):
        template = simpanel.messages()[finding.code]
        assert window.warning_table.item(row, 1).text() == template.format(
            **message_fields(finding))
    row = next(k for k, finding in enumerate(findings) if finding.ref)
    window.warning_table.selectRow(row)
    assert window.picked[-1] == (findings[row].ref,)


def test_a_circuit_too_fast_for_the_time_shown_says_so(opened, monkeypatch) -> None:
    window = opened("ne555-astable.perf")
    monkeypatch.setattr(simpanel, "SLICE_S", 0.0)
    monkeypatch.setattr(simpanel, "LONGEST_SLICE_S", 0.0)
    for _ in range(4):
        window.tick(0.5)
    assert simpanel.t("{time} · too fast for this time: choose a shorter one").split("·")[
        1] in window.time_label.text()


def test_the_engine_has_what_drawing_leaves_of_a_tick(opened, monkeypatch) -> None:
    window = opened("ne555-astable.perf")
    monkeypatch.setattr(simpanel, "SLICE_S", 0.016)
    window.picture.paint_seconds = window.scope.paint_seconds = window._telling = 0.0
    assert window._slice() == simpanel.LONGEST_SLICE_S
    window.picture.paint_seconds, window.scope.paint_seconds = 0.006, 0.003
    assert window._slice() == pytest.approx(0.020)
    window.picture.paint_seconds = 0.5  # a frame that drew the board afresh
    assert window._slice() == 0.016


# -- nets, lanes and a document that changes -------------------------------


def test_the_scope_shows_what_is_ticked_and_no_more_than_fits(opened) -> None:
    window = opened("led-heart-555.perf")
    chosen = {lane.name for lane in window.scope.lanes}
    assert 0 < len(chosen) < simpanel.MOST_LANES
    for row in range(8):
        window.net_table.item(row, 0).setCheckState(Qt.CheckState.Checked)
    ticked = [window.net_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
              for row in range(window.net_table.rowCount())
              if window.net_table.item(row, 0).checkState() == Qt.CheckState.Checked]
    assert len(ticked) == simpanel.MOST_LANES
    assert {lane.name for lane in window.scope.lanes} == set(ticked)


def test_a_555_whose_capacitor_is_not_joined_does_not_hold_the_window(opened, monkeypatch) -> None:
    """It runs at megahertz, and all of its first instant took 13 seconds of a window that did
    not answer: on opening one, and on turning C1 round while the board ran."""
    window = opened("ne555-astable.perf")
    monkeypatch.setattr(simpanel, "FIRST_INSTANT_S", 0.05)
    doc = window._system
    away = tuple(
        replace(c, anchor=HoleCoord(c.anchor.col, c.anchor.row + 1)) if c.ref == "C1" else c
        for c in doc.components
    )
    began = time.perf_counter()
    loose = replace(doc, components=away)
    window.refresh(loose, loose)
    assert time.perf_counter() - began < 5.0
    assert not window.simulation.lost
    assert 0.0 < window.simulation.time < window.simulation.window / 1000
    # And it goes on from there, a slice at a time.
    was = window.simulation.time
    monkeypatch.setattr(simpanel, "SLICE_S", 0.02)
    window.tick(0.05)
    assert window.simulation.time > was


def test_an_edited_board_is_run_anew_with_everything_set_kept(opened) -> None:
    window = opened("led-heart-555.perf")
    window.net_table.item(0, 0).setCheckState(Qt.CheckState.Checked)
    lanes = [lane.name for lane in window.scope.lanes]
    supply = window.simulation.supplies[0]
    window.simulation.set_supply(supply.id, 6.0)
    run(window, 1.0)
    was = window.simulation
    doc = window._system
    window.refresh(doc, doc)
    assert window.simulation is was
    cut = replace(doc, conductors=doc.conductors[1:])
    window.refresh(cut, cut)
    assert window.simulation is not was
    assert window.simulation.time < 0.1
    assert window.simulation.supplies[0].volts == 6.0
    assert [lane.name for lane in window.scope.lanes] == lanes


def test_a_board_with_no_wire_on_it_yet_is_run_as_drawn(opened) -> None:
    window = opened("ne555-astable.perf", conductors=())
    assert window.wiring_box.currentData() == "circuit"
    run(window, 0.5)
    assert voltage(window, "VCC") == pytest.approx(5.0, abs=0.05)
    # A person's own answer stands, whatever the board becomes.
    window.wiring_box.setCurrentIndex(window.wiring_box.findData("board"))
    window._on_wiring_chosen()
    assert window.simulation.reading("U1").state == "unpowered"


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.perf")), ids=lambda p: p.stem)
def test_every_shipped_board_opens_and_paints(opened, path: pathlib.Path) -> None:
    window = opened(path.name)
    run(window, 0.5)
    assert not window.grab().isNull()
    assert isinstance(window.simulation, Simulation) and not window.simulation.lost


# -- a program -------------------------------------------------------------

PROGRAMS = pathlib.Path(__file__).resolve().parent / "avr_programs"


def shown_tabs(window: SimulationWindow) -> set[str]:
    tabs = window.tabs
    return {tabs.tabText(k) for k in range(tabs.count()) if tabs.isTabVisible(k)}


def knob_texts(window: SimulationWindow) -> list[str]:
    window._knobs.grab()
    return [label.text() for label in window._knobs.findChildren(QLabel) if not label.isHidden()]


def test_a_program_loaded_runs_in_the_board_and_speaks(opened) -> None:
    window = opened("nano-relay.perf")
    before = serialize_document(window._system)
    assert "A1" in window.note.text() and "Serial" not in shown_tabs(window)
    window.load_program("A1", PROGRAMS / "blink.hex")
    assert window.note.isHidden() and "Serial" in shown_tabs(window)
    assert "blink.hex" in knob_texts(window)
    run(window, 1.05)
    assert window.serial_text.toPlainText() == "0123456789"
    assert "% of real time" in window.time_label.text()
    # It is the window's: a changed board runs it anew, and the document never holds it.
    doc = replace(window._system, meta=replace(window._system.meta, name="again"))
    window.refresh(doc, doc)
    run(window, 0.25)
    assert window.serial_text.toPlainText() == "01"
    assert serialize_document(replace(doc, meta=example("nano-relay.perf").meta)) == before
    window._take_out("A1")
    assert "A1" in window.note.text() and window.simulation.drive_pins


def test_what_is_typed_goes_to_the_program(opened) -> None:
    window = opened("nano-relay.perf")
    window.load_program("A1", PROGRAMS / "knob.hex")
    window.serial_line.setText("HAL")
    window._on_serial_sent()
    assert window.serial_line.text() == ""
    run(window, 0.1)
    assert window.serial_text.toPlainText().startswith("IBM")


def test_the_far_end_of_a_bluetooth_module_is_read_and_answered(opened) -> None:
    """The phone's side of an HC-05 has a page of its own in the Serial tab, which comes to the
    front when it is the first to have something to show."""
    nano, legs = pins_of("arduino-nano"), pins_of("hc-05")
    window = opened(circuit(
        [stock("A1", "arduino-nano"), stock("J1", "hc-05")],
        P5V=f"A1.{nano['+5V']} J1.{legs['VCC']}", GND=f"A1.{nano['GND']} J1.{legs['GND']}",
        OUT=f"A1.{nano['D1/TX']} J1.{legs['RXD']}", IN=f"A1.{nano['D0/RX']} J1.{legs['TXD']}"))
    window.load_program("A1", PROGRAMS / "echo.hex")
    box = window.serial_box
    assert not box.isHidden() and [box.itemData(k) for k in range(box.count())] == ["A1", "J1"]
    run(window, 0.1)
    assert window.serial_text.toPlainText() == "hi\n" and box.currentData() == "A1"
    box.setCurrentIndex(1)
    assert box.currentText() == "J1, the far end" and window.serial_text.toPlainText() == "hi\n"
    window.serial_line.setText("on")
    window._on_serial_sent()
    run(window, 0.1)
    assert window.serial_text.toPlainText() == "hi\nON\n" and window.serial_line.text() == ""
    box.setCurrentIndex(0)
    assert window.serial_text.toPlainText() == "hi\nON\n"


def test_what_a_program_writes_on_a_card_is_shown_and_saved(opened, tmp_path, monkeypatch) -> None:
    from .test_simsd import wired

    window = opened("nano-relay.perf")
    assert "Memory Card" not in shown_tabs(window)
    window = opened(wired()._doc)
    assert "Memory Card" in shown_tabs(window) and not window.file_button.isEnabled()
    window.load_program("A1", PROGRAMS / "card.hex")
    run(window, 0.1)
    window._show_tables()
    table = window.file_table
    assert [table.item(0, k).text() for k in (0, 1)] == ["HELLO.TXT", "5 bytes"]
    assert table.rowCount() == 1 and window.file_text.toPlainText() == "hello"
    offered = []
    monkeypatch.setattr(simpanel.QFileDialog, "getSaveFileName",
                        lambda _parent, _title, at: (offered.append(at), (str(tmp_path / "x"), ""))[1])
    window.file_button.click()
    assert offered[0].endswith("HELLO.TXT") and (tmp_path / "x").read_bytes() == b"hello"
    window.restart()
    assert table.rowCount() == 0 and window.file_text.toPlainText() == ""


@pytest.mark.parametrize(
    ("text", "said"),
    [("not a program", "line 1 cannot be read"), (":0100000001FF\n", "checksum of line 1"),
     (":048000000102030472\n", "bigger chip"), (":020010003412A8\n", "cut short"), (":00000001FF\n", "no program in it")],
)
def test_a_wrong_file_is_refused_in_words_and_the_run_goes_on(
    opened, tmp_path, text: str, said: str
) -> None:
    window = opened("nano-relay.perf")
    window.load_program("A1", PROGRAMS / "blink.hex")
    was = window.simulation
    (tmp_path / "x.hex").write_text(text)
    window.load_program("A1", tmp_path / "x.hex")
    assert any(said in shown for shown in knob_texts(window))
    window.load_program("A1", tmp_path / "gone.hex")
    assert any("gone.hex could not be read" in shown for shown in knob_texts(window))
    assert window.simulation is was


def fake_compiler(tmp_path, script: str) -> pathlib.Path:
    """A program that takes ``arduino-cli``'s place: it is told the same and answers as said."""
    body = tmp_path / "compiler.py"
    body.write_text("import pathlib, sys, time\nargs = sys.argv[1:]\n" + script)
    return body


@pytest.fixture
def compiling(monkeypatch, tmp_path):
    """The window's compiler replaced by a script, run by this Python."""
    from perfboard_studio.ui import sketch

    def use(script: str) -> None:
        body = fake_compiler(tmp_path, script)
        real = sketch.arguments
        monkeypatch.setattr(simpanel, "find_compiler", lambda: pathlib.Path(sys.executable))
        monkeypatch.setattr(sketch, "arguments",
                            lambda *given: [str(body), *real(*given)])

    return use


def wait_for_build(window: SimulationWindow) -> None:
    stop = time.monotonic() + 30
    while window._building is not None and time.monotonic() < stop:
        QApplication.processEvents()
        time.sleep(0.005)
    assert window._building is None


def test_a_sketch_is_compiled_and_run(opened, compiling, tmp_path) -> None:
    """The name is one an unquoted command line would fall apart on."""
    compiling(
        "out = pathlib.Path(args[args.index('--output-dir') + 1])\n"
        "sketch = pathlib.Path(args[-1])\n"
        "assert args[args.index('-b') + 1] == 'arduino:avr:nano' and args[-2] == '--'\n"
        f"(out / (sketch.name + '.hex')).write_text(pathlib.Path({str(PROGRAMS / 'blink.hex')!r})"
        ".read_text())\n"
    )
    window = opened("nano-relay.perf")
    path = tmp_path / "my sketch & more.ino"
    path.write_text("")
    window.load_program("A1", path)
    assert "Compiling the sketch…" in knob_texts(window)
    wait_for_build(window)
    assert window._programs["A1"].path == path
    run(window, 0.35)
    assert window.serial_text.toPlainText() == "012"
    assert "Compiler" not in shown_tabs(window)


def test_the_compiler_is_told_of_the_libraries_the_ide_comes_with(
    opened, compiling, tmp_path, monkeypatch
) -> None:
    """Without them a sketch with ``#include <Servo.h>`` compiles in the IDE and not here."""
    from perfboard_studio.ui import sketch

    home = tmp_path / "home"
    libraries = {"win32": home / "local" / "Arduino15", "darwin": home / "Library" / "Arduino15"}.get(
        sys.platform, home / ".arduino15") / "libraries"
    monkeypatch.setattr(pathlib.Path, "home", lambda: home)
    monkeypatch.setenv("LOCALAPPDATA", str(home / "local"))
    monkeypatch.delenv("ARDUINO_DIRECTORIES_BUILTIN_LIBRARIES", raising=False)
    assert sketch.bundled_libraries() is None
    libraries.mkdir(parents=True)
    compiling("import os\nprint(os.environ['ARDUINO_DIRECTORIES_BUILTIN_LIBRARIES']); sys.exit(1)")
    window = opened("nano-relay.perf")
    window.load_program("A1", tmp_path / "x.ino")
    wait_for_build(window)
    assert window.compiler_text.toPlainText() == str(libraries)
    # Somebody who has said where they are, or has moved them, is believed.
    settings = home / ".arduinoIDE" / "arduino-cli.yaml"
    settings.parent.mkdir()
    moved = tmp_path / "moved"
    (moved / "libraries").mkdir(parents=True)
    settings.write_text(f"directories:\n    data: {moved}\n    user: elsewhere\n", encoding="utf-8")
    assert sketch.bundled_libraries() == moved / "libraries"
    settings.write_text("directories:\n    builtin:\n        libraries: there\n", encoding="utf-8")
    assert sketch.bundled_libraries() is None


def test_a_sketch_that_does_not_compile_shows_what_the_compiler_said(
    opened, compiling, tmp_path
) -> None:
    compiling("print('x.ino:3: expected a semicolon'); sys.exit(1)")
    window = opened("nano-relay.perf")
    window.load_program("A1", tmp_path / "x.ino")
    wait_for_build(window)
    assert window.compiler_text.toPlainText() == "x.ino:3: expected a semicolon"
    assert window.tabs.currentWidget() is window.compiler_text
    assert any("did not compile" in shown for shown in knob_texts(window))


def test_a_compiler_that_hangs_can_be_stopped(opened, compiling, tmp_path) -> None:
    compiling("time.sleep(60)")
    window = opened("nano-relay.perf")
    window.load_program("A1", tmp_path / "x.ino")
    process = window._building[1].process
    assert process.waitForStarted(10000)
    window._stop_building()
    wait_for_build(window)
    assert not window._programs


def test_with_no_arduino_ide_the_way_round_is_said(opened, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(simpanel, "find_compiler", lambda: None)
    window = opened("nano-relay.perf")
    window.load_program("A1", tmp_path / "x.ino")
    assert any("Export Compiled Binary" in shown for shown in knob_texts(window))


def test_the_track_a_player_is_at_is_said_beside_its_state(opened) -> None:
    from tests.test_simplayer import playing

    run = playing()
    window = opened(run._doc)
    run.advance(0.8)
    window.simulation = run
    window._show_tables()
    row = list(run.models).index("U1")
    assert window.part_table.item(row, 2).text() == (
        f"{i18n.t('playing')} · {i18n.t('track {number}').format(number=3)}")


def test_a_card_is_picked_by_its_number_and_held_to_the_reader(opened) -> None:
    from tests.test_simcards import reading

    window = opened(reading()._doc)
    choice = window._control_widgets["J1"]
    assert [choice.itemText(k) for k in range(3)] == [
        i18n.t("No card"), *(i18n.t("Card {number}").format(number=n) for n in CARDS)]
    choice.setCurrentIndex(2)
    assert window.simulation.controls[0].value == 2.0


def test_an_attiny85_with_no_core_to_compile_for_it_is_told_where_it_is(
    opened, compiling, tmp_path
) -> None:
    compiling(
        "assert args[args.index('-b') + 1] == 'ATTinyCore:avr:attinyx5:chip=85'\n"
        "assert 'build.f_cpu=8000000L' in args\n"
        "print(\"Error during build: Platform 'ATTinyCore:avr' not found: platform not installed\")\n"
        "sys.exit(1)\n"
    )
    window = opened(tiny_lamp())
    (path := tmp_path / "small.ino").write_text("")
    window.load_program("U1", path)
    wait_for_build(window)
    assert any("drazzy.com" in shown for shown in knob_texts(window))


#: A compiler that gives ``blink.hex`` for a sketch with no "oops" in it.
BLINKS = (
    "out = pathlib.Path(args[args.index('--output-dir') + 1])\n"
    "sketch = pathlib.Path(args[-1])\n"
    "if 'oops' in sketch.read_text():\n"
    "    print('expected a semicolon'); sys.exit(1)\n"
    f"(out / (sketch.name + '.hex')).write_text(pathlib.Path({str(PROGRAMS / 'blink.hex')!r})"
    ".read_text())\n"
)


def save(path: pathlib.Path, text: str) -> None:
    """Saved, and later than before whatever the clock of the disk is worth."""
    before = path.stat().st_mtime_ns
    path.write_text(text)
    os.utime(path, ns=(before + 10**9, before + 10**9))


def test_a_program_of_ones_own_starts_from_the_board_and_runs_each_time_it_is_saved(
    opened, compiling, monkeypatch, tmp_path,
) -> None:
    compiling(BLINKS)
    shown: list[pathlib.Path] = []
    monkeypatch.setattr(simpanel, "open_in_editor", shown.append)
    window = opened("nano-relay.perf")
    window._own_file = lambda: tmp_path / "my relay.perf"
    buttons = {b.text(): b for b in window._knobs.findChildren(QPushButton)}
    buttons["Write Your Own…"].click()
    sketch = tmp_path / "my_relay" / "my_relay.ino"
    assert shown == [sketch] and "PIN_" in sketch.read_text(encoding="utf-8")
    wait_for_build(window)
    first = window._programs["A1"]
    assert first.path == sketch
    assert "Runs again each time the file is saved." in knob_texts(window)
    window._look_for_saved()
    assert window._building is None

    # Half a word, saved by an editor that saves by itself: the program that ran runs on.
    save(sketch, "oops")
    window._look_for_saved()
    assert window._building is None, "saved this moment, and maybe not finished"
    window._look_for_saved()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert window._building is not None and "Compiling the sketch…" not in knob_texts(window)
    tab = window.tabs.currentIndex()
    wait_for_build(window)
    assert window._programs["A1"] is first and window.tabs.currentIndex() == tab
    assert any("does not compile as it is saved now" in said for said in knob_texts(window))
    window._look_for_saved()
    assert window._building is None, "one answer to one saving"

    save(sketch, "right")
    window._look_for_saved()
    window._look_for_saved()
    wait_for_build(window)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert window._programs["A1"] is not first and "Compiler" not in shown_tabs(window)
    assert not any("does not compile" in said for said in knob_texts(window))

    # The second time, here or after the board is opened again, it is the same sketch, and what
    # was written in it stays.
    window._take_out("A1")
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    buttons = {b.text(): b for b in window._knobs.findChildren(QPushButton)}
    assert "Write Your Own…" not in buttons
    buttons["Open Your Program"].click()
    wait_for_build(window)
    assert sketch.read_text() == "right" and shown == [sketch, sketch]


def test_a_build_nobody_waits_for_puts_nothing_in(opened, compiling, tmp_path) -> None:
    compiling(BLINKS)
    window = opened("nano-relay.perf")
    sketch = tmp_path / "x.ino"
    sketch.write_text("")
    window.load_program("A1", sketch, again=True)
    build = window._building[1]
    window._take_out("A1")
    assert window._building is None and not window._read
    assert build.process.waitForFinished(10000)
    QApplication.processEvents()
    assert not window._programs and "Compiler" not in shown_tabs(window)


def test_with_no_ide_the_sketch_is_written_all_the_same(opened, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(simpanel, "find_compiler", lambda: None)
    monkeypatch.setattr(simpanel, "open_in_editor", lambda path: None)
    folders = iter(["", str(tmp_path)])
    monkeypatch.setattr(simpanel.QFileDialog, "getExistingDirectory",
                        lambda *asked: next(folders))
    window = opened("nano-relay.perf")
    window.write_program("A1")
    assert not list(tmp_path.iterdir()), "a board with no file of its own asks where"
    window.write_program("A1")
    [sketch] = tmp_path.rglob("*.ino")
    assert sketch.parent.name == sketch.stem
    assert any(str(sketch) in said and "Export Compiled" in said for said in knob_texts(window))


def test_the_compiler_is_told_the_board_and_its_clock() -> None:
    from perfboard_studio.simchip import ChipPins
    from perfboard_studio.simulation import Programmable
    from perfboard_studio.ui.sketch import arguments

    def said(kind, hz: int) -> str:
        return " ".join(arguments(
            pathlib.Path("a.ino"), Programmable("U1", "", hz, ChipPins(kind)), pathlib.Path("out")
        ))

    assert "-b arduino:avr:nano " in said("nano", 16_000_000)
    assert "-b arduino:avr:pro:cpu=8MHzatmega328 " in said("pro-mini", 8_000_000)
    assert "f_cpu" not in said("uno", 16_000_000)
    assert "-b arduino:avr:uno " in said("chip", 8_000_000)
    assert "build.f_cpu=8000000L" in said("chip", 8_000_000)


# -- measuring -------------------------------------------------------------


def test_a_hole_pointed_at_says_its_voltage_and_clicked_is_traced(opened) -> None:
    window = opened("ne555-astable.perf")
    run(window, 0.2)
    window.resize(1160, 740)
    window.show()
    window.timer.stop()
    picture = window.picture
    node = window.simulation.node_named("VCC")
    from perfboard_studio.ui.view2d import hole_to_screen

    board = window._shown.board
    assert not picture.live
    hole = next(HoleCoord(*at) for at, n in window._holes.items() if n == node.index)
    at = QPointF(picture.mapFromScene(hole_to_screen(hole, board, "top")))

    def mouse(kind: QEvent.Type, button: Qt.MouseButton) -> None:
        QApplication.sendEvent(picture.viewport(), QMouseEvent(
            kind, at, picture.viewport().mapToGlobal(at), button, button,
            Qt.KeyboardModifier.NoModifier))

    mouse(QEvent.Type.MouseMove, Qt.MouseButton.NoButton)
    assert window.probe_label.text().endswith("VCC: 5.00 V")
    assert "VCC" not in [lane.name for lane in window.scope.lanes]
    mouse(QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton)
    assert "VCC" in [lane.name for lane in window.scope.lanes]
    empty = next(HoleCoord(c, r) for c in range(board.cols) for r in range(board.rows)
                 if (c, r) not in window._holes)
    window._on_hole_probed(empty)
    assert "nothing is connected" in window.probe_label.text()


def test_a_pin_the_program_drives_into_nothing_can_be_traced(opened) -> None:
    nets = tuple(net for net in example("nano-relay.perf").nets if net.name != "LED_ON")
    window = opened("nano-relay.perf", nets=nets, conductors=())
    window.load_program("A1", PROGRAMS / "blink.hex")
    index = next(node for (ref, pin), node in window.simulation._node_of.items()
                 if ref == "A1" and window.simulation._seats[0].pins.said[pin] == "D13")
    hole = next(HoleCoord(*at) for at, node in window._holes.items() if node == index)
    window._on_hole_probed(hole)
    assert "A1.D13" in [lane.name for lane in window.scope.lanes]
    run(window, 0.5)
    seen = {round(v[index]) for _, v in window.simulation.trace}
    assert seen == {0, 5}


def test_two_cursors_measure_between_them(opened) -> None:
    window = opened("ne555-astable.perf")
    run(window, 1.0)
    scope = window.scope
    scope.resize(600, 280)
    scope.grab()

    def click(share: float) -> None:
        at = QPointF(scope._plot.left() + share * scope._plot.width(), 40)
        scope.mousePressEvent(QMouseEvent(
            QEvent.Type.MouseButtonPress, at, at, Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

    click(0.05)
    click(0.15)
    window_s = window.simulation.window
    assert scope.cursors == pytest.approx([0.05 * window_s, 0.15 * window_s])
    assert not scope.grab().isNull()
    assert len(scope.cursors) == 2
    click(0.1)
    assert scope.cursors == []


@pytest.mark.parametrize(("country", "between", "mark"), [("en_US", ",", "."), ("tr_TR", ";", ",")])
def test_the_traces_are_saved_as_the_scope_shows_them(
    opened, tmp_path, monkeypatch, country, between, mark
) -> None:
    from PySide6.QtCore import QLocale

    from perfboard_studio.ui import spreadsheet

    monkeypatch.setattr(spreadsheet.QLocale, "system", staticmethod(lambda: QLocale(country)))
    window = opened("ne555-astable.perf")
    run(window, 0.5)
    window.save_traces(tmp_path / "t.csv")
    head, *rows = (tmp_path / "t.csv").read_text(encoding="utf-8-sig").splitlines()
    # Every cell a number this computer reads: a small one was "1.2e-05", which is a word there.
    cells = [cell for row in rows for cell in row.split(between)]
    assert all(set(cell) <= set("-0123456789" + mark) for cell in cells)
    assert head == between.join(["time (s)", *(f"{lane.name} (V)" for lane in window.scope.lanes)])
    assert len(rows) == len(window.simulation.trace)
    window.save_traces(tmp_path / "no such folder" / "t.csv")
    assert "t.csv could not be written" in window.note.text()


def test_f9_in_the_main_window_runs_the_board_in_front() -> None:
    _app()
    from perfboard_studio.ui.main import MainWindow

    doc = example("ne555-astable.perf")
    window = MainWindow(doc)
    assert window.act_simulate.shortcut().toString() == "F9"
    window.act_simulate.trigger()
    panel = window._simulation_window
    assert panel is not None and panel.isVisible() and panel.timer.isActive()
    assert panel.simulation is not None
    was = panel.simulation
    wire = doc.conductors[0].id
    assert window.bus.dispatch("conductor.delete", DeleteConductorPayload(wire)).ok
    window.flush_pending_checks()
    assert panel.simulation is not was
    # The planner's thread and a tick of Python do not run side by side.
    time = panel.simulation.time
    window._planner_running = True
    panel._on_timer()
    assert panel.simulation.time == time
    window._planner_running = False
    panel._on_timer()
    assert panel.simulation.time > time
    panel.close()
    assert not panel.timer.isActive()
    window._saved_document = window.bus.system_document
    window.close()


def test_a_narrow_window_keeps_its_width_and_every_button_whole(opened) -> None:
    """The speed appearing in the corner widened the window by itself, and the button that
    takes a program out was cut in half."""
    window = opened("nano-relay.perf")
    window.show()
    ref = window.simulation.programmable[0].ref
    window._programs[ref] = simpanel.LoadedProgram(pathlib.Path("Chaser.ino"), None)
    window._fill_knobs()
    window.resize(window.minimumSizeHint())
    QApplication.processEvents()
    width = window.width()
    window.time_label.setText("12.345 s \N{MIDDLE DOT} 63% of real time, and more than fits")
    window.probe_label.setText("A" * 200)
    QApplication.processEvents()
    assert window.width() == width
    port = window._knob_scroll.viewport()
    buttons = [b for b in window._knobs.findChildren(QPushButton) if b.isVisible()]
    assert len(buttons) >= 3
    for button in buttons:
        right = button.mapTo(port, button.rect().topRight()).x()
        assert right < port.width(), button.text()


# -- the live board --------------------------------------------------------


def test_the_copper_is_live_on_the_board_and_the_wires_on_the_drawing(opened) -> None:
    window = opened("ne555-astable.perf")
    run(window, 0.5)
    live = window.picture.live_copper
    assert live is not None and live.highest == pytest.approx(5.0, abs=0.01)
    assert window.picture.scale_ends[1].startswith("5")
    assert any(abs(amps) > 1e-3 for amps in live._amps)
    window.flow_tick.setChecked(False)
    assert window.picture.live_copper is None
    window.flow_tick.setChecked(True)
    assert window.picture.live_copper is not None
    window.wiring_box.setCurrentIndex(window.wiring_box.findData("circuit"))
    window._on_wiring_chosen()
    assert window.picture.live_copper is None and window.sheet.live_lines is not None
    assert window.shown_in.currentWidget() is window.sheet
    assert window.flow_tick.parent() is window.sheet and not window.flow_tick.isHidden()
    window.wiring_box.setCurrentIndex(window.wiring_box.findData("board"))
    window._on_wiring_chosen()
    assert window.shown_in.currentWidget() is window.picture
    assert window.picture.live_copper is not None and window.sheet.live_lines is None
    assert window.flow_tick.parent() is window.picture and not window.flow_tick.isHidden()


def test_the_dots_go_the_way_the_current_does(opened) -> None:
    window = opened("ne555-astable.perf")
    run(window, 0.5)
    live = window.picture.live_copper
    k = max(range(len(live._amps)), key=lambda n: abs(live._amps[n]))
    for amps in (2e-3, -2e-3):
        live._amps[k], live._phase[k] = amps, 1.0
        live.move(0.01)
        assert (live._phase[k] - 1.0) * amps > 0
    live._amps[k], live._phase[k] = 0.0, 1.0
    live.move(0.5)
    assert live._phase[k] == 1.0
    assert simlive.speed_of(-1e-2) == -simlive.speed_of(1e-2)
    assert simlive.speed_of(1.0) > simlive.speed_of(1e-2) > simlive.speed_of(1e-4) > 0


def test_a_higher_voltage_is_a_lighter_colour() -> None:
    lights = [simlive.colour_of(v, 12.0).lightnessF() for v in (0, 3, 6, 9, 12)]
    assert lights == sorted(lights)
    assert simlive.colour_of(-5.0, 12.0) != simlive.colour_of(0.0, 12.0)
    assert simlive.colour_of(3.0, 0.0) == simlive.colour_of(0.0, 5.0)


def test_the_board_drawn_once_is_the_board_the_scene_draws(opened, monkeypatch) -> None:
    """The picture is kept in two halves and laid together again: nothing of the board may be
    lost between them."""
    window = opened("nano-relay.perf")
    window.flow_tick.setChecked(False)
    window.show()
    window.timer.stop()
    QApplication.processEvents()
    port = window.picture.viewport()
    ours = port.grab().toImage()
    monkeypatch.delattr(simpanel.BoardPicture, "paintEvent")
    theirs = port.grab().toImage()
    apart = 0
    for y in range(0, ours.height(), 3):
        for x in range(0, ours.width(), 3):
            a, b = ours.pixelColor(x, y), theirs.pixelColor(x, y)
            apart += max(abs(a.red() - b.red()), abs(a.green() - b.green()),
                         abs(a.blue() - b.blue())) > 24
    assert apart < ours.width() * ours.height() / 9 * 0.005


def _pointer(window: SimulationWindow, kind: QEvent.Type, at: QPointF) -> None:
    port = window.picture.viewport()
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    QApplication.sendEvent(port, QMouseEvent(
        kind, at, QPointF(port.mapToGlobal(at)), button, button, Qt.KeyboardModifier.NoModifier))


def _middle_of(window: SimulationWindow, ref: str) -> QPointF:
    picture = window.picture
    item = next(i for i in picture.board_scene.component_items.values() if i.comp.ref == ref)
    return QPointF(
        picture.mapFromScene(item.mapToScene(item._local_outline()).boundingRect().center())
    )


def test_a_part_under_the_pointer_says_what_it_does(opened) -> None:
    from perfboard_studio.ui.view2d import hole_to_screen

    window = opened("ne555-astable.perf")
    window.resize(1160, 740)
    window.show()
    window.timer.stop()
    run(window, 0.4)
    _pointer(window, QEvent.Type.MouseMove, _middle_of(window, "R3"))
    said = window.probe_label.text()
    assert said.startswith("R3 · ") and " V, " in said and "A, " in said
    assert said.endswith("W on average")
    # The end of its lead is a hole, and there the voltage is meant.
    picture = window.picture
    board = window._shown.board
    part = next(c for c in window._shown.components if c.ref == "R3")
    at = QPointF(picture.mapFromScene(hole_to_screen(part.anchor, board, "top")))
    _pointer(window, QEvent.Type.MouseMove, at)
    assert not window.probe_label.text().startswith("R3") and "V" in window.probe_label.text()
    _pointer(window, QEvent.Type.MouseButtonPress, _middle_of(window, "R3"))
    assert window.tabs.currentWidget() is window.part_table
    assert window.picked == [("R3",)]


def test_a_part_in_trouble_is_marked_on_the_board(opened) -> None:
    window = opened("ne555-astable.perf")
    run(window, 0.2)
    assert window.picture.marks == {}
    supply = window.simulation.supplies[0]
    window.simulation.set_supply(supply.id, 30.0)
    run(window, 2.0)
    assert window.picture.marks["LED1"] == "!"
    window._on_part_pointed("LED1")
    finding = next(f for f in window.simulation.findings if f.ref == "LED1")
    assert window.say(finding) in window.probe_label.text() == window.picture.toolTip()
    window._on_part_picked("LED1")
    assert window.tabs.currentWidget() is window.warning_table
    window.restart()
    assert window.picture.marks == {}


def test_a_part_left_out_is_marked_and_says_so(opened) -> None:
    window = opened("atmega328-relay.perf")
    assert window.picture.marks["U1"] == "?"
    window._on_part_pointed("U1")
    assert "not simulated" in window.probe_label.text()
    window.refresh_theme()
    assert window.picture.marks["U1"] == "?"
    window._on_part_picked("U1")
    assert window.tabs.currentWidget() is window.limits_table


def test_a_part_that_does_something_says_so_on_itself(opened) -> None:
    window = opened("relay-and-supply.perf")
    window.run_job("A1")
    window.timer.stop()
    for wiring, view in (("board", window.picture), ("circuit", window.sheet)):
        window.wiring_box.setCurrentIndex(window.wiring_box.findData(wiring))
        window._on_wiring_chosen()
        run(window, 0.3)
        assert window.shown_in.currentWidget() is view
        assert view.doing == {}, "a lit LED and a transistor say it themselves"
        window._turn("SW1", 1.0)
        run(window, 0.5)
        assert view.doing == {"K1": "pulled in"}
        said = view.grab().toImage()
        view.set_doing({})
        assert view.grab().toImage() != said
        for down in (0.0, 1.0, 0.0):  # the program switches it over with every press
            window._turn("SW1", down)
            run(window, 0.3)
        assert view.doing == {}


def test_the_words_of_two_parts_do_not_cover_each_other() -> None:
    _app()
    from perfboard_studio.ui.simlive import paint_doing

    image = QImage(200, 120, QImage.Format.Format_ARGB32)
    painter, port = QPainter(image), QRectF(0, 0, 200, 120)
    taken: list[QRectF] = []
    for left in (40.0, 60.0, 80.0):
        paint_doing(painter, "turning", QRectF(left, 50, 30, 30), port, painter.font(), taken)
    assert len(taken) == 3 and all(port.contains(one) for one in taken)
    assert not any(a.intersects(b) for a, b in itertools.combinations(taken, 2))
    # With no room left it is drawn over the others rather than looked for for ever.
    for _ in range(12):
        paint_doing(painter, "turning", QRectF(40, 50, 30, 30), port, painter.font(), taken)
    assert all(port.contains(one) for one in taken)
    painter.end()


def test_a_motor_says_how_fast_it_turns(opened) -> None:
    window = opened(circuit(
        [stock("J1", "power-header-2", "3V"), stock("M1", "dc-motor-130")],
        P3V="J1.1 M1.1", GND="J1.2 M1.2"))
    run(window, 2.0)
    assert window.sheet.doing == {"M1": "12200 rpm"}, "a little under 3 V reaches it"
    assert window.part_table.item(0, 2).text() == "turning · 12200 rpm"
    window._turn("M1", 1.0)
    run(window, 2.0)
    assert window.sheet.doing == {}


@pytest.mark.parametrize(("catalog_id", "says", "closed"), [
    ("door-contact", "The door is shut", False), ("float-switch", "The water lifts it", False),
    ("reed-switch-glass", "Magnet beside it", False), ("sw-520d", "It stands upright", True),
])
def test_a_contact_is_said_by_what_works_it(opened, catalog_id: str, says: str, closed: bool) -> None:
    window = opened(circuit(
        [stock("J1", "power-header-2", "5V"), stock("SW1", catalog_id), part("R1", "1k", R)],
        P5V="J1.1 SW1.1", OUT="SW1.2 R1.1", GND="J1.2 R1.2"))
    [tick] = [box for box in window._knobs.findChildren(QCheckBox) if box.text() == says]
    assert tick.isChecked() is closed
    tick.setChecked(not closed)
    run(window, 0.1)
    node = window.simulation.node_named("OUT")
    assert (window.simulation.volts[node.index] > 4.9) is not closed


def test_a_limit_switch_says_when_it_is_pushed(opened) -> None:
    pins = pins_of("limit-switch")
    window = opened(circuit(
        [stock("J1", "power-header-2", "5V"), stock("SW1", "limit-switch"), part("R1", "1k", R)],
        P5V=f"J1.1 SW1.{pins['COM']}", OUT=f"SW1.{pins['NO']} R1.1", GND="J1.2 R1.2"))
    [choice] = [box for box in window._knobs.findChildren(QComboBox)]
    assert [choice.itemText(k) for k in range(2)] == ["Let go: joined to NC", "Pushed: joined to NO"]
    node = window.simulation.node_named("OUT")
    choice.setCurrentIndex(1)
    run(window, 0.1)
    assert window.simulation.volts[node.index] > 4.9


def test_a_doorbell_says_its_two_notes() -> None:
    """Over five seconds, where the trace keeps too few points to count either."""
    document = given("doorbell").document
    [report] = detect_mcus(document, footprint_lookup())
    job = find_job(document, report)
    assert job is not None
    program = job_program(job, report)
    assert program is not None
    simulation = Simulation(document, footprint_lookup(), window=5.0, programs={report.ref: program})
    bell, button = dict(job.fields)["bell"], dict(job.fields)["button"]
    simulation.advance(0.3)
    assert simulation.reading(bell).hz is None
    simulation.set_control(button, 1.0)
    heard = []
    for at in range(1, 60):
        simulation.advance(0.3 + at * 0.02)
        if (hz := simulation.reading(bell).hz) is not None:
            heard.append(round(hz))
    assert heard[0] == pytest.approx(660, rel=0.03) and heard[-1] == pytest.approx(523, rel=0.03), heard


def test_a_beep_is_said_for_long_enough_to_read(opened, monkeypatch) -> None:
    window = opened(given("distance-alarm").document)
    [chip] = window.simulation.programmable
    window.run_job(chip.ref)
    window.timer.stop()
    clock = [0.0]
    monkeypatch.setattr(simpanel, "perf_counter", lambda: clock[0])
    window._turn("U1", 0.03)
    now, said = window.simulation, []
    for _ in range(60):
        clock[0] += 0.033
        now.advance(now.time + 0.033, lambda: True)
        window._show()
        said.append((now.reading("BZ1").state == "sounding", bool(window.sheet.doing)))
    beeps = [k for k, (sounds, _) in enumerate(said) if sounds]
    assert 3 < len(beeps) < 30, "a beep, and then nothing for longer than it was"
    assert all(shown for _, shown in said[beeps[0]:])
    monkeypatch.setattr(now, "reading", lambda _ref: Reading(0.0, 0.0, "silent"))
    clock[0] += 1.0
    window._show()
    assert window.sheet.doing == {}


def test_an_ac_supply_says_that_it_is_one(opened) -> None:
    from perfboard_studio.ui.numberbox import NumberBox

    window = opened(_bridged("9V AC", "1k"))
    [box] = window._knobs.findChildren(NumberBox)
    assert box.suffix() == " V AC" and box.minimum() == 0.0
    box.setValue(12.0)
    assert window.simulation.supplies[0].hz == 50.0


def test_every_state_said_on_a_part_has_words() -> None:
    assert set(simpanel.states()) >= simpanel.DOES


def test_the_colours_come_down_with_the_supply(opened) -> None:
    from perfboard_studio.ui.numberbox import NumberBox

    window = opened("ne555-astable.perf")
    box = window._knobs.findChildren(NumberBox)[0]
    for volts in (15.0, 5.0):
        box.setValue(volts)
        run(window, 0.3)
        assert window.picture.live_copper.highest == pytest.approx(volts, abs=0.6)


def test_simulate_is_on_the_board_and_on_the_sheet(monkeypatch) -> None:
    """It was in one menu and on one key. On either canvas its button is the menu's own
    action, with its word while the pill has room and its picture always."""
    from perfboard_studio.ui.main import MainWindow

    _app()
    monkeypatch.setattr(MainWindow, "_create_3d_widget", lambda self: None)
    window = MainWindow(example("ne555-astable.perf"))
    try:
        for button, bar in (
            (window.board_simulate_button, window.board_view_tools),
            (window.sheet_simulate_button, window.sheet_view_tools),
        ):
            assert button.defaultAction() is window.act_simulate and button in bar.buttons
            assert button.text() == "Simulate"
        for width, style in (
            (260, Qt.ToolButtonStyle.ToolButtonIconOnly),
            (2000, Qt.ToolButtonStyle.ToolButtonTextBesideIcon),
        ):
            window.view.resize(width, 600)
            window.board_view_tools.place()
            assert window.board_simulate_button.toolButtonStyle() == style
            assert window.board_simulate_button.isVisibleTo(window.board_view_tools)
    finally:
        window._saved_document = window.bus.document
        window.close()
        window.deleteLater()


def test_copper_that_touches_no_pin_is_not_shown_as_ground(opened) -> None:
    from perfboard_studio.model import HoleCoord, SolderTraceConductor

    doc = example("ne555-astable.perf")
    used = {(h.col, h.row) for c in doc.conductors for h in c.path}
    row = doc.board.rows - 1
    free = next(col for col in range(doc.board.cols - 1)
                if (col, row) not in used and (col + 1, row) not in used)
    loose = SolderTraceConductor(
        id="loose", path=(HoleCoord(free, row), HoleCoord(free + 1, row)))
    window = opened("ne555-astable.perf", conductors=(*doc.conductors, loose))
    run(window, 0.2)
    live = window.picture.live_copper
    runs = [r.conductor_id for r in window._flow.runs]
    assert live._colours[runs.index("loose")] is None
    assert sum(colour is None for colour in live._colours) == 1


def test_a_line_is_drawn_through_its_corners_only() -> None:
    corners = simpanel.corners_of
    assert corners([], 0.1) == [] and corners([3.0], 0.1) == [0]
    assert corners([0.0] * 5, 0.1) == [0, 4]
    assert corners([0, 0, 0, 5, 5, 5, 0, 0], 0.1) == [0, 2, 3, 5, 6, 7]
    ramp = [k / 10 for k in range(6)]
    assert corners(ramp, 0.01) == list(range(6))
    # Under a tenth of a pixel is level.
    assert corners([1.0, 1.0001, 0.9999, 1.0], 0.1) == [0, 3]


def test_every_part_is_tried_on_a_board_that_has_no_program(opened) -> None:
    window = opened("nano-relay.perf")
    buttons = {b.text(): b for b in window._knobs.findChildren(QPushButton)}
    assert "Blink Test" not in buttons
    buttons["Try Every Part"].click()
    assert window.running and window.simulation.chips["A1"].state == "running"
    assert window.tabs.currentWidget() is window.serial_tab
    states = set()
    for _ in range(30):
        run(window, 0.1)
        states.add(window.simulation.reading("K1").state)
    assert states == {"energised", "released"}
    window._hear()
    assert "K1" in window.serial_text.toPlainText()
    assert "Trying every part" in knob_texts(window)
    window._take_out("A1")
    assert window.simulation.chips == {}


def test_the_blink_test_runs_a_board_the_ready_program_is_not_for(opened, monkeypatch) -> None:
    monkeypatch.setattr(simpanel, "TESTER_HZ", 1)
    window = opened("nano-relay.perf")
    buttons = {b.text(): b for b in window._knobs.findChildren(QPushButton)}
    buttons["Blink Test"].click()
    assert window.running and window.simulation.chips["A1"].state == "running"
    states = set()
    for _ in range(12):
        run(window, 0.1)
        states.add(window.simulation.reading("K1").state)
    assert states == {"energised", "released"}
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    said = {b.text() for b in window._knobs.findChildren(QPushButton)}
    assert "Take Out" in said and not {"Blink Test", "Load Again"} & said
    window._take_out("A1")
    assert window.simulation.chips == {}


def test_what_a_circuit_is_for_runs_at_one_press(opened) -> None:
    window = opened(given("traffic-light").document)
    chip = window.simulation.programmable[0].ref
    # Its USB socket will feed it, so a battery is not what is missing.
    assert f"{chip} feeds the circuit from its USB socket" in window.note.text()
    assert window.battery_button.isHidden()
    buttons = {b.text(): b for b in window._knobs.findChildren(QPushButton)}
    assert "Try Every Part" in buttons
    buttons["Run the traffic light"].click()
    run(window, 0.5)
    said = knob_texts(window)
    assert "Ready program" in said and "Hold SW1 while it is green: it turns red sooner." in said
    levels = {lamp.ref: lamp.level for lamp in window.simulation.lamps()}
    assert levels["D1"] > 0.1 and max(levels["D2"], levels["D3"]) < 0.01
    # Without its button it is still a traffic light, and without two of its lamps none at all.
    doc = window._system
    window.wiring_box.setCurrentIndex(window.wiring_box.findData("circuit"))
    was = window._programs[chip].program
    fewer = replace(doc, nets=tuple(n for n in doc.nets if n.name != "BUTTON"), conductors=())
    window.refresh(fewer, fewer)
    assert window._programs[chip].program.name == was.name == "job-traffic-light"
    assert window._programs[chip].program != was
    bare = replace(doc, conductors=(), nets=tuple(
        n for n in doc.nets if n.name not in ("BUTTON", "YELLOW", "GREEN")))
    window.refresh(bare, bare)
    assert window._programs[chip].program.name == "test"


def test_ones_own_program_starts_as_what_the_circuit_is_for(opened, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(simpanel, "find_compiler", lambda: None)
    monkeypatch.setattr(simpanel, "open_in_editor", lambda path: None)
    monkeypatch.setattr(simpanel.QFileDialog, "getExistingDirectory", lambda *asked: str(tmp_path))
    window = opened(given("traffic-light").document)
    window.write_program(window.simulation.programmable[0].ref)
    [sketch] = tmp_path.rglob("*.ino")
    text = sketch.read_text(encoding="utf-8")
    assert "it starts as a program that does what the circuit is for" in text
    assert "trafficLight(" in text.split("void loop()")[1]


def test_ones_own_program_starts_as_the_one_that_was_picked(opened, monkeypatch, tmp_path) -> None:
    """With two circuits and neither picked it asks every part, and leaves neither out."""
    monkeypatch.setattr(simpanel, "find_compiler", lambda: None)
    monkeypatch.setattr(simpanel, "open_in_editor", lambda path: None)
    monkeypatch.setattr(simpanel.QFileDialog, "getExistingDirectory", lambda *asked: str(tmp_path))
    bus = given("doorbell")
    put(bus, "power-meter")
    window = opened(bus.document)
    chip = window.simulation.programmable[0].ref

    def written() -> str:
        window.write_program(chip)
        [sketch] = tmp_path.rglob("*.ino")
        text = sketch.read_text(encoding="utf-8")
        sketch.unlink()
        return text

    assert "it starts as the test that tries every part" in written()
    doorbell = next(job for job, _ in window._ready_jobs(window.simulation.programmable[0]) if job.id == "doorbell")
    window.run_job(chip, doorbell)
    window.timer.stop()
    assert "doorbell(" in written().split("void loop()")[1]


def test_the_ready_test_follows_the_circuit(opened) -> None:
    """What it tries is asked for again when the circuit changes, and with nothing left to try
    there is none."""
    window = opened("nano-relay.perf")
    window.run_test("A1")
    was = window._programs["A1"].program
    doc = window._system
    fewer = replace(doc, nets=tuple(n for n in doc.nets if n.name != "LED_ON"), conductors=())
    window.wiring_box.setCurrentIndex(window.wiring_box.findData("circuit"))
    window.refresh(fewer, fewer)
    assert window._programs["A1"].path is None and window._programs["A1"].program != was
    bare = replace(doc, nets=(), conductors=())
    window.refresh(bare, bare)
    assert "A1" not in window._programs


def test_a_slider_says_what_it_changes(opened) -> None:
    """R2 and RV1 both said 50 % and nothing else: which of them is the light?"""
    window = opened("night-light.perf")
    said = [label.text() for label in window.findChildren(QLabel)]
    # How much of the name there is room for depends on the font.
    after = {name.split(" ")[0]: said[k + 1] for k, name in enumerate(said) if " · " in name}
    assert after["R2"] == "Light on it" and after["RV1"] == "Its knob"


def a_board_with(tmp_path, program: str | None) -> tuple[PerfDocument, pathlib.Path]:
    """A board with a Nano on it, saved, with a program beside it under the board's name."""
    doc = example("nano-relay.perf")
    path = tmp_path / "blinker.perf"
    path.write_text("a board", encoding="utf-8")
    if program is not None:
        path.with_suffix(".hex").write_bytes((PROGRAMS / program).read_bytes())
    return doc, path


def test_the_program_beside_the_board_is_loaded_by_itself(opened, tmp_path) -> None:
    window = opened("ne555-astable.perf")
    doc, path = a_board_with(tmp_path, "blink.hex")
    window.start_over(path)
    window.refresh(doc, doc, path)
    assert "blinker.hex, found beside the board" in knob_texts(window)
    run(window, 0.3)
    assert window.simulation.chips["A1"].program.name == "blinker.hex"
    # Taken out it stays out, though the board changes; the same file read again keeps that.
    window._take_out("A1")
    changed = replace(doc, meta=replace(doc.meta, name="again"))
    window.refresh(changed, changed, path)
    window.start_over(path)
    window.refresh(doc, doc, path)
    assert not window._programs


def test_another_board_does_not_run_the_last_ones_program(opened, tmp_path) -> None:
    window = opened("ne555-astable.perf")
    doc, path = a_board_with(tmp_path, None)
    window.start_over(path)
    window.refresh(doc, doc, path)
    assert not window._programs
    window.load_program("A1", PROGRAMS / "blink.hex")
    assert "blink.hex" in knob_texts(window)
    window.start_over(tmp_path / "other.perf")
    window.refresh(doc, doc, tmp_path / "other.perf")
    assert not window._programs and "No program loaded" in knob_texts(window)


def test_a_keypad_is_sixteen_keys_to_press(opened) -> None:
    pins = pins_of("keypad-4x4")
    doc = circuit(
        [stock("J1", "keypad-4x4"), part("R1", "1k", R)],
        P5V=f"J1.{pins['R2']}", GND="R1.2", OUT=f"R1.1 J1.{pins['C3']}",
    )
    window = opened(doc)
    push = window._control_widgets["J1 6"]
    assert isinstance(push, QPushButton) and push.text() == "6"
    push.pressed.emit()
    run(window, 0.05)
    assert voltage(window, "OUT") > 4.5
    push.released.emit()
    run(window, 0.05)
    assert voltage(window, "OUT") < 0.1


def test_an_mpr121_has_a_pad_for_each_of_its_twelve(opened) -> None:
    pins = pins_of("adafruit-mpr121")
    window = opened(circuit(
        [stock("U1", "adafruit-mpr121"), stock("J1", "power-header-2", "5V")],
        P5V=f"J1.1 U1.{pins['VIN']}", GND=f"J1.2 U1.{pins['GND']}",
    ))
    pads = [window._control_widgets[f"U1 {k}"] for k in range(12)]
    assert [pad.text() for pad in pads] == [str(k) for k in range(12)]
    assert len({pad.parentWidget() for pad in pads}) == 1
    # Four to a row, in the order they are counted.
    grid = pads[0].parentWidget().layout()
    assert grid.getItemPosition(grid.indexOf(pads[11]))[:2] == (2, 3)


def test_a_controller_whose_program_does_not_run_here_can_blink_its_outputs(opened) -> None:
    pins = pins_of("esp32-devkitc")
    window = opened(circuit(
        [stock("U1", "esp32-devkitc"), stock("D1", "led-5mm"), part("R1", "330", R),
         stock("SW1", "tact-6x6"), stock("J1", "power-header-2", "3.3V")],
        P3V3=f"J1.1 U1.{pins['3V3']}", GND=f"J1.2 U1.{pins['GND']} D1.2 SW1.1",
        LED=f"U1.{pins['IO14']} R1.1", A="R1.2 D1.1", PRESS=f"U1.{pins['IO13']} SW1.2",
    ))
    window.timer.stop()
    window._show_probe()
    assert window.probe_label.text().startswith("U1's program does not run here")

    def blink() -> QPushButton:
        window._fill_knobs()
        found = [b for b in window.findChildren(QPushButton) if "Blink" in b.text() and not b.isHidden()]
        return found[-1]

    simulation = window.simulation
    assert blink().text() == "Blink Test"
    blink().click()
    assert blink().text() == "Stop Blinking"
    assert {p.name: simulation.drive(p.id).kind for p in simulation.drive_pins} == {
        "IO14": "square", "IO13": "open"}
    simulation.advance(0.3)
    assert simulation.reading("D1").state == "lit"
    simulation.advance(0.8)
    assert simulation.reading("D1").state == "dark"
    window._show_probe()
    assert "does not run" not in window.probe_label.text()
    blink().click()
    assert all(simulation.drive(p.id).kind == "open" for p in simulation.drive_pins)


def test_what_there_is_to_touch_is_said_until_something_has_been(opened) -> None:
    window = opened("night-light.perf")
    window._show_probe()
    assert "Move a slider" in window.probe_label.text()
    window._control_widgets["R2"].setValue(10)
    window._show_probe()
    assert window.probe_label.text().startswith("Point at a hole")
    switched = opened("led-heart.perf")
    switched._show_probe()
    assert "SW1" in switched.probe_label.text()
    # Nothing to touch, nothing said of it.
    still = opened("ne555-astable.perf")
    still._show_probe()
    assert still.probe_label.text().startswith("Point at a hole")


def test_a_control_is_named_by_what_is_written_on_its_part(opened) -> None:
    said = knob_texts(opened("room-thermometer.perf"))
    assert len([name for name in said if name.startswith("U1 · ")]) == 2 and "U1 RH" not in said


def test_the_window_opens_inside_a_small_screen(opened, monkeypatch) -> None:
    class Laptop:
        def availableGeometry(self) -> QRect:
            return QRect(0, 0, 1366, 728)

    monkeypatch.setattr(SimulationWindow, "screen", lambda self: Laptop())
    window = opened("led-heart.perf")
    assert (window.width(), window.height()) == (1160, 668)


def test_a_finding_said_in_turkish_has_a_comma_in_its_numbers_and_a_name_keeps_its_point() -> None:
    finding = SimFinding("pin-overvoltage", "U1", "3.3V", {"volts": 4.83, "limit": 3.8})
    before = i18n.language()
    try:
        i18n.set_language("tr")
        said = simpanel.messages()[finding.code].format(**simpanel.said_fields(finding))
        assert "4,8 V" in said and "3,8 V" in said and "3.3V" in said
        i18n.set_language("en")
        assert simpanel.said_fields(finding) == message_fields(finding)
        assert "4.8 V" in simpanel.messages()[finding.code].format(**simpanel.said_fields(finding))
    finally:
        i18n.set_language(before)


def test_a_guitar_is_plugged_into_the_input_jack(opened) -> None:
    """A jack takes a note a guitar could give, and neither five volts nor one turn a second."""
    window = opened(circuit(
        [stock("J1", "dc-jack-pedal"), stock("J2", "jack-6m35-mono"), part("R1", "1M", R), part("R2", "1k", R)],
        P9V="J1.2 R2.1", GND="J1.1 J2.2 R1.2 R2.2", IN="J2.1 R1.1"))
    assert "guitar" in window._what_to_try()
    (pin,) = window.simulation.drive_pins
    name, kind, rate = window._drive_row(pin)
    assert (name.text(), [kind.itemData(k) for k in range(kind.count())]) == ("J2 T", ["open", "sine"])
    assert window._showing[0] == "IN" and window.window_box.currentData() == 5.0
    kind.setCurrentIndex(1)
    # Five seconds of a note are a solid band.
    assert window.window_box.currentData() == 0.01 == window.simulation.window
    assert window.simulation.drive(pin.id) == GUITAR and rate.value() == GUITAR.hz
    assert not window._what_to_try()
    # What was set is still set when the panel is filled again, at the pitch it was given.
    window.window_box.setCurrentIndex(window.window_box.findData(0.1))
    rate.setValue(110)
    assert window._drive_row(pin)[2].value() == 110 and window.window_box.currentData() == 0.1


def test_the_scope_begins_with_what_goes_in_and_out_of_a_pedal(opened) -> None:
    bus = _make_bus()
    block = next(block for block in BUILTIN_SNIPPETS if block.id == "guitar-booster")
    assert bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, block)).ok
    window = opened(bus.document)
    assert set(window._showing[:2]) == {"IN", "OUT"}
    # Nobody plays, so both are still, and they stay all the same.
    run(window, 1.0)
    assert set(window._showing[:2]) == {"IN", "OUT"}


def heard(window) -> list:
    """What the window plays from now on, in place of playing it."""
    import io
    import wave

    sounds: list[int] = []

    def speaker(data: bytes) -> bool:
        with wave.open(io.BytesIO(data)) as file:
            sounds.append(file.getnframes())
        return True

    window.sound.speaker = speaker
    return sounds


def test_a_pedal_is_heard_before_it_is_soldered(opened, monkeypatch) -> None:
    from perfboard_studio.simsound import guitar
    from perfboard_studio.ui import hearit

    bus = _make_bus()
    block = next(block for block in BUILTIN_SNIPPETS if block.id == "guitar-booster")
    assert bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, block)).ok
    window = opened(bus.document)
    short = guitar()[:2000]
    monkeypatch.setattr(hearit, "guitar", lambda: short)
    sounds, row = heard(window), window.sound
    assert "into J2 and heard at J3" in row.note.text()
    row.dry.click()
    assert sounds == [2000] and row.note.text() == "This is the guitar by itself."
    # The footswitch is up: the guitar goes past the circuit. Pressed, it goes through.
    at = window.simulation.time
    row.wet.click()
    assert row.note.text() == "The guitar comes out unchanged. Turn SW1 the other way and play it again."
    window._turn("SW1", 1.0)
    window._turn("RV2", 1.0)
    assert "as they are now" in row.note.text()
    row.wet.click()
    assert sounds == [2000] * 3 and "times louder than the guitar" in row.note.text()
    # A copy was played: the run in the window is where it was, and so is what drives it.
    assert window.simulation.time == at and window.simulation.drive("J2.1").kind == "open"
    # Next to nothing with the volume shut, and it is not made loud to be heard.
    window._turn("RV2", 0.0)
    row.wet.click()
    assert row.note.text() == "Hardly anything comes out of J3." and len(sounds) == 3
    # The jack a note is played on is the one the guitar goes into.
    out = next(pin for pin in window.simulation.drive_pins if pin.ref == "J3")
    window._drive_row(out)[1].setCurrentIndex(1)
    assert "into J3 and heard at J2" in window.sound.note.text()


def test_the_wait_for_a_sound_can_be_stopped(opened, monkeypatch) -> None:
    from perfboard_studio.ui import hearit

    bus = _make_bus()
    block = next(block for block in BUILTIN_SNIPPETS if block.id == "guitar-booster")
    assert bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, block)).ok
    window = opened(bus.document)
    sounds, row = heard(window), window.sound
    said = row.note.text()
    shown = []

    class Card(hearit.PlannerCard):
        def setValue(self, value: int) -> None:
            shown.append(value)
            super().setValue(value)
            self.cancel()

    monkeypatch.setattr(hearit, "PlannerCard", Card)
    row.wet.click()
    assert shown and shown[0] < 100 and not sounds and row.note.text() == said


def test_a_circuit_with_one_jack_offers_no_sound(opened) -> None:
    jack = pins_of("jack-6m35-mono")
    window = opened(circuit(
        [stock("J1", "dc-jack-pedal"), stock("J2", "jack-6m35-mono"), part("R1", "1M", R)],
        P9V="J1.2", GND=f"J1.1 J2.{jack['S']} R1.2", IN=f"J2.{jack['T']} R1.1"))
    assert window.sound is None


@pytest.mark.parametrize(("ratio", "said"), [
    (1.0, "as loud as"), (17.7, "18 times louder"), (1.5, "1.5 times louder"), (0.25, "4.0 times quieter")])
def test_how_much_louder_is_said_in_a_round_number(ratio: float, said: str) -> None:
    from perfboard_studio.ui.hearit import times

    assert said in times(ratio)


def test_with_nothing_to_run_there_is_nothing_to_press(opened) -> None:
    """A blank board's simulation had a scope with no lanes, knobs for nothing and a Run
    button: the words that say what is missing are all it has."""
    from perfboard_studio.commands import create_starter_document
    from perfboard_studio.model import DocumentMeta

    stamp = "2026-01-01T00:00:00.000Z"
    window = opened(create_starter_document(DocumentMeta(name="t", created=stamp, modified=stamp)))
    assert window._scope_side.isHidden() and window._knob_scroll.isHidden()
    assert not window.restart_button.isEnabled() and not window.window_box.isEnabled()
    circuit = example("ne555-astable.perf")
    window.refresh(circuit, circuit)
    assert not window._scope_side.isHidden() and not window._knob_scroll.isHidden()
    assert window.restart_button.isEnabled() and window.window_box.isEnabled()
