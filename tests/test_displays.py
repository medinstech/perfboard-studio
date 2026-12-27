"""A display that is lit is seen to say what it says (src/perfboard_studio/ui/displays.py)."""

from __future__ import annotations

import os
from dataclasses import replace
from itertools import pairwise

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.model import ComponentInstance, HoleCoord, PerfDocument, WireConductor
from perfboard_studio.simlcd import LcdScreen
from perfboard_studio.ui.displays import Digits, Glass, face, paint_digits
from perfboard_studio.ui.simpanel import SimulationWindow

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


def test_a_display_on_the_sheet_says_its_number_in_the_list_too() -> None:
    window = shown(seven())
    try:
        assert window.sheet._displays["U1"].text == "7"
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
