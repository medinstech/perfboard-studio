"""Several LEDs, or several switches, in one body: a bar and a DIP switch, on the sheet, on the board
and in the solver."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel

from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.model import PerfDocument
from perfboard_studio.simulation import Simulation
from perfboard_studio.ui.displays import Bar, Sliders
from perfboard_studio.ui.view2d import hole_to_screen

from .test_displays import shown, soldered
from .test_simulation import LOOKUP, R, circuit, codes, part, pins_of, run, stock, volts


@pytest.fixture(scope="module", autouse=True)
def _app() -> QApplication:
    return QApplication.instance() or QApplication([])  # type: ignore[return-value]


def bar(plus: str, *lit: int, ohms: str = "330", backwards: bool = False) -> PerfDocument:
    """A bar with the segments of ``lit`` between ``plus`` and ground, a resistor to each."""
    pins = pins_of("led-bargraph-10")
    one, other = ("K", "A") if backwards else ("A", "K")
    nets = {"V": "J1.1", "GND": "J1.2"}
    parts = [stock("J1", "power-header-2", plus), stock("U1", "led-bargraph-10")]
    for k, n in enumerate(lit, 1):
        parts.append(part(f"R{k}", ohms, R))
        nets["V"] += f" R{k}.1"
        nets[f"S{k}"] = f"R{k}.2 U1.{pins[f'{one}{n}']}"
        nets["GND"] += f" U1.{pins[f'{other}{n}']}"
    return circuit(parts, **nets)


def switches(ways: int = 4) -> PerfDocument:
    """Each switch of a block between 5 V and a resistor to ground of its own."""
    kind = f"dip-switch-{ways}"
    pins = pins_of(kind)
    parts = [stock("J1", "power-header-2", "5V"), stock("U1", kind)]
    nets = {"V": "J1.1", "GND": "J1.2"}
    for n in range(1, 4):
        parts.append(part(f"R{n}", "10k", R))
        nets["V"] += f" U1.{pins[f'A{n}']}"
        nets[f"OUT{n}"] = f"U1.{pins[f'B{n}']} R{n}.1"
        nets["GND"] += f" R{n}.2"
    return circuit(parts, **nets)


def test_a_bar_lights_the_segments_that_are_fed_and_no_other() -> None:
    simulation = run(bar("5V", 1, 4, 10))
    lit = {lamp.which: lamp.level for lamp in simulation.lamps()}
    assert list(lit) == [f"A{n}" for n in range(1, 11)]
    assert {which for which, level in lit.items() if level > 0.3} == {"A1", "A4", "A10"}
    assert max(level for which, level in lit.items() if which not in ("A1", "A4", "A10")) < 1e-3
    reading = simulation.reading("U1")
    assert reading is not None and reading.state == "lit" and reading.amps == pytest.approx(3 * 0.0091, rel=0.05)
    assert not simulation.findings and not simulation.skipped


def test_a_segment_without_enough_resistance_is_said_to_burn() -> None:
    assert codes(run(bar("5V", 2, ohms="47"))) == {"led-over-current"}


@pytest.mark.parametrize(("plus", "code"), [("5V", "led-backwards"), ("9V", "led-reversed")])
def test_a_bar_the_wrong_way_round_is_told_so(plus: str, code: str) -> None:
    """Which side the anodes are on is what the makers do not agree about."""
    assert codes(run(bar(plus, 1, 2, backwards=True))) == {code}


@pytest.mark.parametrize("ways", [4, 8])
def test_each_switch_of_a_block_closes_by_itself(ways: int) -> None:
    simulation = run(switches(ways), 0.1)
    assert [control.key for control in simulation.controls] == [f"U1 {n}" for n in range(1, ways + 1)]
    assert [volts(simulation, f"OUT{n}") > 2.5 for n in (1, 2, 3)] == [False] * 3
    simulation.set_control("U1 2", 1.0)
    simulation.advance(0.2)
    assert [volts(simulation, f"OUT{n}") > 4.9 for n in (1, 2, 3)] == [False, True, False]
    reading = simulation.reading("U1")
    assert reading is not None and reading.state == "closed" and [n for n, _, _ in reading.channels] == [2]
    simulation.set_control("U1 2", 0.0)
    simulation.advance(0.3)
    assert volts(simulation, "OUT2") < 0.1 and not simulation.findings


@pytest.mark.parametrize("which", [1, 3])
def test_an_input_that_only_a_switch_of_a_block_holds_needs_a_resistor(which: int) -> None:
    """The block's first switch was the only one that was looked at."""
    pins, gate = pins_of("dip-switch-4"), pins_of("74hc04")
    doc = circuit(
        [stock("J1", "power-header-2", "5V"), stock("SW1", "dip-switch-4"), stock("U1", "74hc04")],
        P5V=f"J1.1 U1.{gate['VCC']} SW1.{pins[f'A{which}']}",
        GND="J1.2 U1." + " U1.".join(gate[name] for name in ("GND", "2A", "3A", "4A", "5A", "6A")),
        IN=f"SW1.{pins[f'B{which}']} U1.{gate['1A']}",
    )
    assert codes(Simulation(doc, LOOKUP)) == {"input-needs-pull-down"}


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_bar_lies_on_the_board_with_its_first_segment_at_its_first_pin(rotation: int) -> None:
    window = shown(soldered(bar("5V", 1, 2, 3), rotation))
    try:
        item = window.picture.displays["U1"]
        display = item.display
        assert isinstance(display, Bar) and display.text == "3/10" and window.display_strip.isHidden()
        assert [level > 0.3 for level in display.levels] == [True] * 3 + [False] * 7
        assert window.picture.board_scene is not None
        (on_board,) = [i for i in window.picture.board_scene.component_items.values() if i.comp.ref == "U1"]
        holes = {p.number: hole_to_screen(h, on_board.board, on_board.side)
                 for p, h in all_pin_holes(on_board.comp, on_board.fp)}
        first, tenth, across = (item.mapFromScene(holes[n]) for n in ("1", "10", "20"))
        assert first.x() < 0 < tenth.x() and across.y() < 0 < first.y()
        row = [window.part_table.item(k, 2).text() for k in range(window.part_table.rowCount())]
        assert any(state.endswith("3/10") for state in row)
    finally:
        window.close()


def test_a_bar_draws_its_lit_segments_brighter_than_the_dark_ones() -> None:
    display = Bar(10)
    display.take({"A2": 0.8}, "#c03030")
    image = QImage(200, 44, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.black)
    painter = QPainter(image)
    display.paint(painter, QRectF(0, 0, 200, 44))
    painter.end()
    red = [image.pixelColor(20 * n + 10, 22).red() for n in range(10)]
    assert red[1] > 2.5 * max(red[:1] + red[2:]) and min(red) > 20
    display.take({}, "#c03030")
    assert display.text == "0/10"  # And no tail is left of it.


def pressed_at(window, view, at: QPointF) -> None:  # type: ignore[no-untyped-def]
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        held = Qt.MouseButton.LeftButton if kind is QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton
        QApplication.sendEvent(view, QMouseEvent(
            kind, at, QPointF(view.mapToGlobal(at.toPoint())), Qt.MouseButton.LeftButton, held,
            Qt.KeyboardModifier.NoModifier))


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_press_on_the_board_slides_the_switch_under_it(rotation: int) -> None:
    window = shown(soldered(switches(), rotation))
    try:
        picture = window.picture
        assert picture.board_scene is not None and isinstance(picture.displays["U1"].display, Sliders)
        (item,) = [i for i in picture.board_scene.component_items.values() if i.comp.ref == "U1"]
        holes = {p.number: hole_to_screen(h, item.board, item.side) for p, h in all_pin_holes(item.comp, item.fp)}
        # The third switch, between its two pins and nearer the one, then the other.
        for share, closed in ((0.35, True), (0.65, False), (0.35, True)):
            at = holes["3"] * (1 - share) + holes["6"] * share
            pressed_at(window, picture.viewport(), QPointF(picture.mapFromScene(at)))
            window._show()
            assert [c.value for c in window.simulation.controls] == [0.0, 0.0, float(closed), 0.0]
            assert picture.displays["U1"].display.closed == (frozenset({3}) if closed else frozenset())
        # Its closed lever is towards the first pins.
        lever = picture.displays["U1"]
        assert lever.mapFromScene(holes["3"]).y() > 0
        tick = window._control_widgets["U1 3"]
        assert isinstance(tick, QCheckBox) and tick.isChecked()
    finally:
        window.close()


def test_a_block_is_one_row_of_numbered_switches_and_is_pressed_on_the_drawing_too() -> None:
    window = shown(switches(8))
    try:
        ticks = [window._control_widgets[f"U1 {n}"] for n in range(1, 9)]
        assert [tick.text() for tick in ticks] == [str(n) for n in range(1, 9)]
        assert len({tick.parentWidget() for tick in ticks}) == 1
        assert [label.text() for label in window._knobs.findChildren(QLabel)].count("U1 · DS-08") == 1
        sheet = window.sheet
        assert window.shown_in.currentWidget() is sheet and window.display_strip.isHidden()
        symbol = next(one for one in sheet.drawing.symbols if one.ref == "U1")
        middle = symbol.at.x + symbol.width / 2
        for number in ("7", "10"):  # the pins of the seventh switch, one on either side
            pin = next(one for one in symbol.pins if one.number == number)
            pressed_at(window, sheet, sheet._transform().map(QPointF(
                middle + (0.5 if pin.at.x > symbol.width / 2 else -0.5), symbol.at.y + pin.at.y)))
            assert ticks[6].isChecked() is (number == "7")
        assert not any(tick.isChecked() for tick in ticks)
    finally:
        window.close()
