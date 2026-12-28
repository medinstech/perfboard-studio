"""A display that is lit is seen to say what it says (src/perfboard_studio/ui/displays.py)."""

from __future__ import annotations

import os
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStyleOptionGraphicsItem

from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.model import ComponentInstance, HoleCoord, PerfDocument, WireConductor
from perfboard_studio.simbus import ColourScreen, DotScreen, Lights
from perfboard_studio.simlcd import LcdScreen
from perfboard_studio.ui import simpanel
from perfboard_studio.ui.displays import (
    Colours,
    Digits,
    Dots,
    Glass,
    Lamps,
    face,
    paint_digits,
    shape,
)
from perfboard_studio.ui.offboard import OffBoardItem
from perfboard_studio.ui.simpanel import LoadedProgram, SimulationWindow

from . import test_simpixels, test_simserial, test_simsolenoid
from .test_simchip import on, program
from .test_simulation import LOOKUP, R, circuit, display, part, pins_of, stock


@pytest.fixture(scope="module", autouse=True)
def _app() -> QApplication:
    return QApplication.instance() or QApplication([])  # type: ignore[return-value]


def seven() -> PerfDocument:
    """An SC56-11 saying 7 off five volts, one resistor to a segment."""
    pins = pins_of("sc56-11")
    parts = [stock("J1", "power-header-2", "5V"), stock("U1", "sc56-11")]
    nets = {"V": "J1.1", "GND": f"J1.2 U1.{pins['CC']}"}
    for k, segment in enumerate("abc"):
        parts.append(part(f"R{k + 1}", "330", R))
        nets["V"] += f" R{k + 1}.1"
        nets[f"S{k}"] = f"R{k + 1}.2 U1.{pins[segment]}"
    return circuit(parts, **nets)


def soldered(doc: PerfDocument, rotation: int) -> PerfDocument:
    """``doc`` on its board, the display turned, a wire from each pin of a net to the next."""
    spots = {"J1": (1, 1), "U1": (15, 15), "R1": (1, 20), "R2": (1, 22), "R3": (1, 24)}
    comps = tuple(
        ComponentInstance(
            id=f"c-{p.ref}", ref=p.ref, footprint_id=p.footprint_id, value=p.value,
            pin_names=p.pin_names, anchor=HoleCoord(*spots[p.ref]),
            rotation=rotation if p.ref == "U1" else 0,  # type: ignore[arg-type]
        )
        for p in doc.parts
    )
    at = {}
    for comp in comps:
        footprint = LOOKUP(comp.footprint_id)
        assert footprint is not None
        at |= {(comp.ref, pin.number): hole for pin, hole in all_pin_holes(comp, footprint)}
    wires = []
    for net in doc.nets:
        holes = [at[(node.component_ref, node.pin)] for node in net.nodes]
        wires += [
            WireConductor(id=f"w-{net.id}-{k}", kind="insulated-wire", side="bottom",
                          path=(one, two))
            for k, (one, two) in enumerate(pairwise(holes))
        ]
    return replace(doc, parts=(), components=comps, conductors=tuple(wires))


def shown(doc: PerfDocument) -> SimulationWindow:
    window = SimulationWindow(
        None, LOOKUP, on_select_refs=lambda refs: None, on_select_net=lambda net: None
    )
    window.refresh(doc, doc)
    assert window.simulation is not None
    window.simulation.advance(0.2)
    window._show()
    window._show_tables()
    return window


def test_a_display_on_the_sheet_says_its_number_under_it_and_in_the_list_too() -> None:
    window = shown(seven())
    try:
        assert window.display_strip._shown["U1"].text == "7"
        assert not window.display_strip.isHidden()
        # And no glow over it, which would hide what it says.
        assert "U1" not in window.sheet._lamps
        said = [window.part_table.item(row, 2).text() for row in range(window.part_table.rowCount())]
        assert any(state.endswith("· 7") for state in said)
        assert not window.sheet.grab().isNull()
    finally:
        window.close()


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_the_digits_lie_on_the_part_the_way_its_pins_say(rotation: int) -> None:
    doc = soldered(seven(), rotation)
    window = shown(doc)
    try:
        assert window.picture.displays["U1"].display.text == "7"
        # It is seen on the board, so not under it as well.
        assert window.display_strip.isHidden()
        item = window.picture.displays["U1"]
        scene = window.picture.board_scene
        assert scene is not None
        [part_item] = [i for i in scene.component_items.values() if i.comp.ref == "U1"]
        body = part_item.mapToScene(part_item._local_outline()).boundingRect()
        assert body.adjusted(-0.01, -0.01, 0.01, 0.01).contains(item.sceneBoundingRect())
        # Pin 1 is at the bottom left of the digit, and pin 6 at its top right.
        footprint = LOOKUP(part_item.comp.footprint_id)
        assert footprint is not None
        holes = {p.number: h for p, h in all_pin_holes(part_item.comp, footprint)}
        pitch = doc.board.pitch
        first, sixth = (
            item.mapFromScene(holes[n].col * pitch, holes[n].row * pitch) for n in ("1", "6")
        )
        assert first.x() < 0 < first.y()
        assert sixth.y() < 0 < sixth.x()
        assert not window.picture.grab().isNull()
    finally:
        window.close()


def test_digits_lit_in_turn_are_seen_standing_still() -> None:
    digits = Digits(2)
    for k in range(20):
        lit = "12"[k % 2]
        digits.take({f"{n}{s}": 0.4 if n == lit else 0.0 for n in "12" for s in "BC"})
    assert digits.text == "11"
    for _ in range(20):
        digits.take({f"{n}{s}": 0.0 for n in "12" for s in "BC"})
    assert digits.text == ""


def test_a_lit_segment_is_drawn_red_and_only_that_one() -> None:
    digits = Digits(1, {"A": 1.0})
    image = QImage(120, 180, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    paint_digits(painter, digits, face(1, QRectF(image.rect())))
    painter.end()
    top, bottom = image.pixelColor(62, 20), image.pixelColor(50, 160)
    assert top.red() > 200 > 100 > top.green()
    assert bottom.red() < 100


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_glass_lies_on_its_display_with_the_pins_along_its_top(rotation: int) -> None:
    window = shown(soldered(display(), rotation))
    try:
        item = window.picture.displays["U1"]
        assert isinstance(item.display, Glass)
        assert item.display.lit and item.display.screen is not None and item.display.screen.blocks
        scene = window.picture.board_scene
        assert scene is not None
        [part_item] = [i for i in scene.component_items.values() if i.comp.ref == "U1"]
        body = part_item.mapToScene(part_item._local_outline()).boundingRect()
        assert body.contains(item.sceneBoundingRect())
        footprint = LOOKUP(part_item.comp.footprint_id)
        assert footprint is not None
        holes = {p.number: h for p, h in all_pin_holes(part_item.comp, footprint)}
        first, last = (
            item.mapFromScene(holes[n].col * 2.54, holes[n].row * 2.54) for n in ("1", "16")
        )
        assert first.x() < last.x()
        assert first.y() < item.boundingRect().top() and last.y() < item.boundingRect().top()
        assert not window.picture.grab().isNull()
    finally:
        window.close()


def on_a_cable() -> PerfDocument:
    pins, oled = pins_of("lcd-1602-i2c"), pins_of("ssd1306-i2c-gnd-vcc")
    parts = [stock("J1", "power-header-2", "5V"), stock("U1", "lcd-1602-i2c"),
             stock("R1", "ssd1306-i2c-gnd-vcc")]
    return circuit(parts, V=f"J1.1 U1.{pins['VCC']} R1.{oled['VCC']}",
                   GND=f"J1.2 U1.{pins['GND']} R1.{oled['GND']}")


def test_a_display_at_the_end_of_a_cable_is_shown_large_under_the_sheet() -> None:
    window = shown(soldered(on_a_cable(), 0))
    try:
        assert set(window.picture.displays) == {"R1", "U1"}
        assert window.display_strip.isHidden()
        window.shown_in.setCurrentWidget(window.sheet)
        window._show()
        assert isinstance(window.picture.displays["R1"].display, Dots)
        strip = window.display_strip
        assert set(strip._shown) == {"R1", "U1"} and not strip.isHidden()
        assert not strip.grab().isNull()
        picked: list[str] = []
        strip.picked.connect(picked.append)
        [box] = [box for ref, box in strip._cards if ref == "U1"]
        QTest.mouseClick(strip, Qt.MouseButton.LeftButton, pos=box.center().toPoint())
        assert picked == ["U1"]
    finally:
        window.close()


def test_a_graphic_display_is_drawn_dot_for_dot() -> None:
    dots = Dots()
    pages = bytearray(1024)
    pages[0], pages[128 * 7 + 127] = 0x01, 0x80
    dots.take(DotScreen(128, 64, bytes(pages), 1.0))
    lit = [(x, y) for x in range(128) for y in range(64)
           if dots._image.pixelColor(x, y).lightness() > 128]
    assert lit == [(0, 0), (127, 63)]
    dots.take(DotScreen(128, 64, bytes(1024), 0.0))
    assert dots._image.pixelColor(0, 0).lightness() < 20


def test_a_glass_shows_its_letters_as_dots() -> None:
    glass = Glass()
    glass.take(LcdScreen((b"-     ",), bytes(64), 1.0), 1.0)
    assert glass.text == "-"
    image = glass._image
    dash, below = image.pixelColor(4 * 5 + 11, 4 * 5 + 16), image.pixelColor(4 * 5 + 11, 4 * 5 + 31)
    assert dash.lightness() < 60 < below.lightness()
    before = image.cacheKey()
    glass.take(LcdScreen((b"-     ",), bytes(64), 1.0), 0.9)
    assert glass._image.cacheKey() == before
    # Without its light it is darker, and still read.
    glass.take(LcdScreen((b"-     ",), bytes(64), 1.0), 0.0)
    assert glass._image.pixelColor(2, 2).lightness() < image.pixelColor(2, 2).lightness()
    # One of the ROM's own that is no dots here is a letter all the same.
    glass.take(LcdScreen((bytes([0xB1, 0, 0xFF]),), bytes(64), 1.0), 1.0)
    assert glass.text == "ｱ▪█"


def test_a_clock_display_has_its_colon_in_the_middle() -> None:
    digits = Digits(4, {"1B": 1.0, "2B": 1.0, "2DP": 1.0, "3B": 1.0, "4B": 1.0}, colon=True)
    assert digits.text.count(":") == 1 and "." not in digits.text
    image = QImage(480, 180, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    paint_digits(painter, digits, face(4, QRectF(image.rect())))
    painter.end()
    # Two red dots one over the other between the second digit and the third, and no point.
    red = [y for y in range(180) if any(image.pixelColor(x, y).red() > 200 for x in range(232, 244))]
    assert red and min(red) < 90 < max(red) and 90 not in red
    assert not any(image.pixelColor(x, 160).red() > 200 for x in range(200, 260))


def test_a_matrix_of_leds_is_round_dots_and_square() -> None:
    dots = Dots()
    dots.take(DotScreen(8, 8, bytes([0x01, 0, 0, 0, 0, 0, 0, 0x80]), 1.0, red=True))
    pitch = dots._image.width() // 8
    lit = [(x, y) for x in range(8) for y in range(8)
           if dots._image.pixelColor(x * pitch + pitch // 2, y * pitch + pitch // 2).red() > 200]
    assert lit == [(0, 0), (7, 7)]
    assert dots._image.pixelColor(1, 1).red() < 60
    wide, tall = shape(dots)
    assert wide == tall


def test_a_strip_is_a_row_of_its_colours_and_wraps() -> None:
    strip = Lamps()
    strip.take(Lights(((255, 0, 0), (0, 0, 0), (0, 0, 255), *((0, 255, 0),) * 17)))
    wide, tall = shape(strip)
    assert (strip.rows, wide) == (2, 8 * tall)
    image = QImage(320, 40, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    strip.paint(painter, QRectF(image.rect()))
    painter.end()
    red, dark, blue, next_row = (image.pixelColor(x, y) for x, y in
                                 ((10, 10), (30, 10), (50, 10), (70, 30)))
    assert red.red() > 200 > 100 > red.green()
    assert max(dark.red(), dark.green(), dark.blue()) < 60
    assert blue.blue() > 200 > 100 > blue.red()
    assert next_row.green() > 200


# ---------------------------------------------------------------------------
# Beside the board
# ---------------------------------------------------------------------------


def beside(doc: PerfDocument, sketch: str = "") -> SimulationWindow:
    """``doc`` soldered, its parts one under another, and run with ``sketch`` in its Nano."""
    comps = tuple(
        ComponentInstance(
            id=f"c-{p.ref}", ref=p.ref, footprint_id=p.footprint_id, value=p.value,
            pin_names=p.pin_names, rotation=0, symbol=p.symbol,
            anchor=HoleCoord(3, 3) if p.ref == "A1" else HoleCoord(14, 2 + 4 * k),
        )
        for k, p in enumerate(doc.parts)
    )
    at = {}
    for comp in comps:
        footprint = LOOKUP(comp.footprint_id)
        assert footprint is not None
        at |= {(comp.ref, pin.number): hole for pin, hole in all_pin_holes(comp, footprint)}
    wires = [
        WireConductor(id=f"w-{net.id}-{k}", kind="insulated-wire", side="bottom", path=ends)
        for net in doc.nets
        for k, ends in enumerate(pairwise([at[(n.component_ref, n.pin)] for n in net.nodes]))
    ]
    doc = replace(doc, parts=(), components=comps, conductors=tuple(wires))
    window = SimulationWindow(
        None, LOOKUP, on_select_refs=lambda refs: None, on_select_net=lambda net: None
    )
    if sketch:
        window._programs["A1"] = LoadedProgram(Path(f"{sketch}.hex"), program(sketch))
    window.refresh(doc, doc)
    assert window.simulation is not None
    window.simulation.advance(0.1)
    window._show()
    return window


def things(window: SimulationWindow) -> dict[str, OffBoardItem]:
    scene = window.picture.board_scene
    assert scene is not None
    return {thing.comp.ref: thing for thing in scene.off_board_items.values()}


def test_a_display_on_a_cable_lights_up_where_it_stands() -> None:
    window = beside(test_simserial.board(), "clocked")
    try:
        found = things(window)
        assert set(found) == set(window.picture.displays) == {"J1", "J2"}
        for ref, thing in found.items():
            over = window.picture.displays[ref].sceneBoundingRect()
            assert thing.mapToScene(thing.shape().boundingRect()).boundingRect().contains(over)
        # Seen there, so not under it as well.
        assert window.display_strip.isHidden()
        assert not window.picture.grab().isNull()
    finally:
        window.close()


@pytest.mark.parametrize(("value", "whole"), [("WS2812B x8", True), ("WS2812B x30", False)])
def test_a_strip_lights_up_led_by_led_and_a_long_one_under_the_board_too(
    value: str, whole: bool
) -> None:
    window = beside(test_simpixels.board(value), "pixels")
    try:
        assert window.picture.displays["J1"].whole is whole
        assert window.display_strip.isHidden() is whole
        item = window.picture.displays["J1"]
        image = QImage(int(item._box.width() * 4), int(item._box.height() * 4),
                       QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        painter.scale(4, 4)
        painter.translate(-item._box.topLeft())
        item.paint(painter, QStyleOptionGraphicsItem())
        painter.end()
        first, second = (image.pixelColor(int((k + 0.5) * 28), image.height() // 2) for k in (0, 1))
        assert first.red() > 200 > 100 > first.green()
        assert second.green() > 200 > 100 > second.red()
    finally:
        window.close()


def test_a_servo_turns_its_arm_beside_the_board() -> None:
    pins, knob = pins_of("servo-header"), pins_of("rv09-pot")
    doc = circuit([stock("A1", "arduino-nano"), stock("J1", "servo-header"), stock("RV1", "rv09-pot")],
                  P5V=f"{on('+5V')} J1.{pins['+']} RV1.{knob['1']}",
                  GND=f"{on('GND')} J1.{pins['-']} RV1.{knob['3']}",
                  PWM=f"{on('D9')} J1.{pins['PWM']}", WIPER=f"{on('A0')} RV1.{knob['W']}")
    window = beside(doc)
    try:
        window.run_job("A1")
        window.timer.stop()
        assert set(things(window)) == {"J1"}
        window.picture.resize(700, 500)
        window.picture._fit()
        seen = []
        for k, value in enumerate((0.05, 0.95), start=1):
            assert window.simulation is not None
            window.simulation.set_control("RV1", value)
            window.simulation.advance(1.2 * k)
            window._show()
            seen.append(window.picture.grab().toImage())
            assert things(window)["J1"]._degrees == round(window.simulation.reading("J1").turned)
        box = window.picture.mapFromScene(things(window)["J1"].sceneBoundingRect()).boundingRect()
        assert seen[0].copy(box) != seen[1].copy(box), "drawn once and kept, its arm stands still"
    finally:
        window.close()


def test_a_locks_bolt_goes_in_beside_the_board() -> None:
    window = beside(test_simsolenoid.switched("Solenoid lock 12V"))
    try:
        assert set(things(window)) == {"SOL1"}
        window.picture.resize(700, 500)
        window.picture._fit()
        seen = []
        for pressed in (0, 1):
            assert window.simulation is not None
            window.simulation.set_control("SW1", pressed)
            window.simulation.advance(window.simulation.time + 0.2)
            window._show()
            assert things(window)["SOL1"]._degrees == pressed
            seen.append(window.picture.grab().toImage())
        box = window.picture.mapFromScene(things(window)["SOL1"].sceneBoundingRect()).boundingRect()
        assert seen[0].copy(box) != seen[1].copy(box)
    finally:
        window.close()


def test_only_what_does_something_stands_beside_the_board() -> None:
    """A switch on its wires is there to be pressed; the battery would only take the room."""
    pins = pins_of("toggle-panel")
    doc = circuit(
        [stock("BT1", "battery-9v-clip"), stock("SW1", "toggle-panel"), part("R1", "1k", R)],
        V=f"BT1.1 SW1.{pins['COM']}", OUT=f"SW1.{pins['A']} R1.1", GND="BT1.2 R1.2",
    )
    window = beside(doc)
    try:
        found = things(window)
        assert set(found) == {"SW1"}
        picture = window.picture
        picture.resize(500, 400)
        picture._fit()
        pressed: list[str] = []
        picture.pressed.connect(pressed.append)
        QTest.mousePress(picture.viewport(), Qt.MouseButton.LeftButton,
                         pos=picture.mapFromScene(found["SW1"].scenePos()))
        assert pressed == ["SW1"]
    finally:
        window.close()


def in_colour(turned: int, wide: int = 4, high: int = 8, level: float = 1.0) -> ColourScreen:
    """A black display with its first dot red."""
    return ColourScreen(wide, high, b"\x00\xf8" + bytes(2 * wide * high - 2), level, turned)


@pytest.mark.parametrize(("turned", "corner"), [(0, (0, 0)), (1, (0, 1)), (2, (1, 1)), (3, (1, 0))])
def test_a_colour_display_is_shown_the_way_up_the_program_draws(
    turned: int, corner: tuple[int, int]
) -> None:
    display = Colours()
    display.take(in_colour(turned))
    wide, high = shape(display)
    assert (wide > high) == bool(turned % 2)
    image = QImage(int(wide * 10), int(high * 10), QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    display.paint(painter, QRectF(0, 0, wide * 10, high * 10))
    painter.end()
    reds = {
        (x, y) for x in (0, 1) for y in (0, 1)
        if image.pixelColor(5 + x * (image.width() - 10), 5 + y * (image.height() - 10)).red() > 200
    }
    assert reds == {corner}


def test_a_colour_display_gets_darker_with_its_light() -> None:
    reds = []
    for level in (1.0, 0.5, 0.0):
        display = Colours()
        display.take(in_colour(0, level=level))
        reds.append(display._image.pixelColor(0, 0).red())
    assert reds[0] > 240 and reds[0] > reds[1] > reds[2] and reds[2] < 20


def test_a_5110_is_dark_dots_on_a_lit_glass() -> None:
    shades = []
    for shade, glass in ((0.0, 1.0), (1.0, 1.0), (0.0, 0.0)):
        display = Dots()
        display.take(DotScreen(84, 48, b"\x01" + bytes(503), 1.0, glass=glass, shade=shade))
        shades.append((display._image.pixelColor(1, 1).green(), display._image.pixelColor(1, 6).green()))
    assert all(dark < 60 for dark, _ in shades)
    assert shades[0][1] > shades[2][1] > 100 and shades[1][1] < 60


def test_a_colour_display_stands_on_its_module_the_right_way_up() -> None:
    names = pins_of("adafruit-tft-1-14")
    wires = {"D13": "SCK", "D11": "MOSI", "D10": "TFTCS", "D8": "DC", "D9": "RST"}
    window = beside(circuit(
        [stock("A1", "arduino-nano"), stock("J1", "adafruit-tft-1-14")],
        P5V=f"{on('+5V')} J1.{names['VIN']}", GND=f"{on('GND')} J1.{names['GND']}",
        **{pin: f"{on(pin)} J1.{names[name]}" for pin, name in wires.items()},
    ), "draw")
    try:
        item = window.picture.displays["J1"]
        assert isinstance(item.display, Colours) and item.sceneTransform().determinant() > 0
        # Its pins are along the bottom, the first of them on the left.
        scene = window.picture.board_scene
        assert scene is not None
        [part_item] = [i for i in scene.component_items.values() if i.comp.ref == "J1"]
        holes = {p.number: h for p, h in all_pin_holes(part_item.comp, part_item.fp)}
        first, last = (item.mapFromScene(holes[n].col * 2.54, holes[n].row * 2.54) for n in ("1", "11"))
        assert first.x() < last.x() and first.y() > item.boundingRect().bottom()
        assert not window.picture.grab().isNull()
    finally:
        window.close()


@pytest.mark.parametrize("module", ["nokia-5110", "st7735-tft-18", "adafruit-ili9341-tft"])
def test_a_graphic_display_on_a_cable_lights_up_on_its_own_glass(module: str) -> None:
    names = pins_of(module)
    plus = names.get("VCC") or names["Vin"]
    window = beside(circuit(
        [stock("J2", "power-header-2", "3.3V"), stock("J1", module)],
        V=f"J2.1 J1.{plus}", GND=f"J2.2 J1.{names['GND']}",
    ))
    try:
        over = window.picture.displays["J1"].sceneBoundingRect()
        thing = things(window)["J1"]
        assert thing.mapToScene(thing.shape().boundingRect()).boundingRect().contains(over)
        assert window.display_strip.isHidden() and not window.picture.grab().isNull()
    finally:
        window.close()


def test_a_picture_drawn_small_loses_no_row_of_dots() -> None:
    display = Dots()
    # Every row of its dots is dark, one after the other, in a column of its own.
    pages = bytearray(504)
    for row in range(48):
        for x in range(row, row + 30):
            pages[row // 8 * 84 + x] |= 1 << row % 8
    display.take(DotScreen(84, 48, bytes(pages), 1.0, glass=1.0))
    image = QImage(84, 48, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    display.paint(painter, QRectF(0, 0, 84, 48))
    painter.end()
    assert all(image.pixelColor(row + 15, row).green() < 130 for row in range(48))


@pytest.mark.parametrize(("width", "size"), [(8, (96, 96)), (32, (384, 96)), (64, (400, 50))])
def test_a_row_of_matrices_is_drawn_as_large_as_one(width: int, size: tuple[int, int]) -> None:
    """Four were given the square of one, and their words were too small to read."""
    row = Dots()
    row.take(DotScreen(width, 8, bytes(width), 0.0, red=True))
    assert shape(row) == size


def test_a_fans_blades_go_round_beside_the_board_while_it_runs(monkeypatch) -> None:
    doc = circuit([stock("J1", "power-header-2", "5V"), stock("M1", "fan-5v")], P5V="J1.1 M1.1", GND="J1.2 M1.2")
    window = beside(doc)
    try:
        [fan] = [thing for thing in things(window).values() if thing.comp.ref == "M1"]
        simulation = window.simulation
        assert simulation is not None
        simulation.advance(1.0)
        window._show()
        assert fan._degrees is None, "somebody who wants no motion sees it as it is drawn"
        monkeypatch.setattr(simpanel.motion, "enabled", lambda: True)
        window._show()
        was = fan._degrees
        simulation.advance(1.1)
        window._show()
        assert was is not None and fan._degrees is not None
        assert (fan._degrees - was) % 360 == pytest.approx(72, abs=2)
        simulation.set_supply(simulation.supplies[0].id, 0.0, True)
        simulation.advance(6.0)
        window._show()
        stood = fan._degrees
        simulation.advance(6.3)
        window._show()
        assert simulation.reading("M1").state == "still" and fan._degrees == stood is not None
    finally:
        window.close()


@pytest.mark.parametrize(("module", "wired"), [
    ("irf520-module", {"SIG": "1", "GND": "2"}), ("ky-016-rgb-led", {"R": "1", "GND": "2"}),
])
def test_a_module_beside_the_board_shines_there_and_not_at_its_pins(module: str, wired: dict[str, str]) -> None:
    pins = pins_of(module)
    window = beside(circuit(
        [stock("J1", "power-header-2", "5V"), stock("J2", module)],
        **{f"N{end}": f"J1.{end} J2.{pins[name]}" for name, end in wired.items()}))
    try:
        assert window.simulation is not None and window.simulation.advance(0.1)
        window._show()
        glow, thing = window.picture.glows["J2"], things(window)["J2"]
        assert glow.isVisible()
        middle = glow.sceneBoundingRect().center()
        assert thing.mapToScene(thing.shape().boundingRect()).boundingRect().contains(middle)
        if thing.art.lamp is not None:
            assert middle - thing.pos() == QPointF(*thing.art.lamp[:2])
    finally:
        window.close()


def test_the_led_beside_a_relay_is_lit_while_that_one_is_pulled_in() -> None:
    pins = pins_of("relay-module-2ch")
    window = beside(circuit(
        [stock("J1", "power-header-2", "5V"), stock("J2", "relay-module-2ch")],
        V=f"J1.1 J2.{pins['VCC']} J2.{pins['IN1']}", GND=f"J1.2 J2.{pins['GND']} J2.{pins['IN2']}"))
    try:
        assert window.simulation is not None and window.simulation.advance(0.1)
        window._show()
        thing = things(window)["J2"]
        lit = {key: glow for key, glow in window.picture.glows.items() if key.startswith("J2")}
        assert {key: glow.isVisible() for key, glow in lit.items()} == {"J2 1": False, "J2 2": True}
        assert lit["J2 2"].sceneBoundingRect().center() - thing.pos() == QPointF(*thing.art.lamps["2"][:2])
    finally:
        window.close()
