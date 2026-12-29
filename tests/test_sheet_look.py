"""How the sheet is drawn in the window: net names on flags, text outlined in the paper's
colour, bodies filled, and a pin's text only where it fits.

Chosen on 2026-10-28 from sheets rendered in both themes. Rendering only: where every symbol,
wire and label IS is the layout's (``schematic.py``), and the exported SVG and PDF, held by
the schematic goldens, are drawn from that and not from this.
"""

from __future__ import annotations

import dataclasses
import itertools
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QPainter,
    QPolygonF,
    QTransform,
)
from PySide6.QtWidgets import QApplication, QGraphicsScene

from perfboard_studio import persist
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import Point2
from perfboard_studio.schematic import PIN_PITCH_MM, Label, SchematicDrawing, build_schematic
from perfboard_studio.ui import viewsch
from perfboard_studio.ui.scenetext import label_plate_rect

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture(scope="module", autouse=True)
def qapp():  # type: ignore[no-untyped-def]
    return QApplication.instance() or QApplication(["perfboard-studio-tests"])


def _drawing(name: str) -> SchematicDrawing:
    doc = persist.parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))
    return build_schematic(doc, footprint_lookup())


def _paint(drawing: SchematicDrawing, px_per_mm: float) -> QImage:
    scene = QGraphicsScene()
    item = viewsch.SheetItem(drawing)
    scene.addItem(item)
    source = QRectF(0, 0, drawing.width, drawing.height)
    image = QImage(round(drawing.width * px_per_mm), round(drawing.height * px_per_mm), QImage.Format.Format_ARGB32)
    image.fill(QColor(viewsch.SHEET))
    painter = QPainter(image)
    scene.render(painter, QRectF(0, 0, image.width(), image.height()), source)
    painter.end()
    return image


def test_pin_text_is_drawn_only_where_it_fits() -> None:
    """Zoomed out on atmega328-relay the 28 pins of U1 are closer together than a line of
    text is tall, and every name and number over-printed the next into a grey bar."""
    height_px = 1 + viewsch.PIN_PX
    assert not viewsch.pin_text_fits(height_px / PIN_PITCH_MM / 2, viewsch.PIN_PX)
    assert viewsch.pin_text_fits(9.0, viewsch.PIN_PX)


@pytest.mark.parametrize("px_per_mm, expect_pins", [(1.5, False), (9.0, True)])
def test_the_sheet_says_each_label_its_own_way(monkeypatch, px_per_mm, expect_pins) -> None:  # type: ignore[no-untyped-def]
    flagged: list[str] = []
    outlined: list[str] = []
    monkeypatch.setattr(viewsch, "draw_flag_label", lambda painter, at, text, *a, **k: flagged.append(text))
    monkeypatch.setattr(viewsch, "draw_outlined_label", lambda painter, at, text, *a, **k: outlined.append(text))
    drawing = _drawing("atmega328-relay")
    _paint(drawing, px_per_mm)

    nets = [label.text for label in drawing.labels if label.kind == "net"]
    pins = [label.text for label in drawing.labels if label.kind == "pin"]
    others = [label.text for label in drawing.labels if label.kind in ("ref", "value", "rail")]
    assert nets and pins and others
    # Every name drawn is on a flag and nothing else is; zoomed out, a name with no room
    # waits for a closer zoom (``visible_labels``), close up every one is there.
    assert set(flagged) <= set(nets)
    assert not set(flagged) & set(outlined) - set(nets)
    if expect_pins:
        assert sorted(flagged) == sorted(nets)
    refs = [label.text for label in drawing.labels if label.kind == "ref"]
    assert all(text in outlined for text in refs)
    drawn_pins = [text for text in outlined if text in pins and text not in others]
    assert bool(drawn_pins) is expect_pins


def test_a_symbol_body_is_filled_and_an_arrowhead_is_not() -> None:
    drawing = _drawing("ne555-astable")
    chip = next(symbol for symbol in drawing.symbols if symbol.ref == "U1")
    body = max(
        (s for s in chip.shapes if s.kind == "polygon" and not s.filled),
        key=lambda s: QPolygonF([QPointF(p.x, p.y) for p in s.points]).boundingRect().width(),
    )
    box = QPolygonF([QPointF(p.x, p.y) for p in body.points]).boundingRect()
    px = 8.0
    image = _paint(drawing, px)
    # The middle of the 555's box, between its two columns of pin names: the body's tint.
    centre = image.pixelColor(
        round((chip.at.x + box.center().x()) * px), round((chip.at.y + box.center().y()) * px)
    )
    assert centre.name() == QColor(viewsch.BODY_FILL).name()

    arrowhead = QPolygonF([QPointF(0, 0), QPointF(1.0, 0.4), QPointF(0, 0.8), QPointF(0, 0)])
    rectangle = QPolygonF([QPointF(0, 0), QPointF(6, 0), QPointF(6, 3), QPointF(0, 3), QPointF(0, 0)])
    assert not viewsch._is_body(arrowhead)
    assert viewsch._is_body(rectangle)


def _sizes(px_per_mm: float) -> dict[str, int]:
    return {
        "ref": viewsch.label_px(viewsch.REF_LABEL_MM, viewsch.REF_PX, px_per_mm),
        "value": viewsch.label_px(viewsch.VALUE_LABEL_MM, viewsch.VALUE_PX, px_per_mm),
        "net": viewsch.label_px(viewsch.NET_LABEL_MM, viewsch.NET_PX, px_per_mm),
        "pin": viewsch.label_px(viewsch.PIN_LABEL_MM, viewsch.PIN_PX, px_per_mm),
    }


def _rects(
    drawing: SchematicDrawing, places: dict[int, tuple[QPointF, Qt.AlignmentFlag]], px_per_mm: float
) -> list[QRectF]:
    """The plate of each label where it is drawn, which is not always where it was laid out."""
    sizes = _sizes(px_per_mm)
    rects = []
    for index, (device, alignment) in sorted(places.items()):
        label = drawing.labels[index]
        size = sizes["net"] if label.kind in ("net", "rail") else sizes[label.kind]
        rects.append(
            label_plate_rect(
                device, label.text, size, alignment, bold=label.kind in ("ref", "net"),
            )
        )
    return rects


@pytest.mark.parametrize("name", ["atmega328-relay", "ne555-astable", "nano-relay"])
def test_zoomed_out_no_label_prints_over_another(name: str) -> None:
    """The layout never overlaps two labels at their size on the sheet; zoomed out, text is
    held at a readable size two or three times that, and "VCC" landed on "VCC". The panel
    leaves out what would land on something already drawn."""
    drawing = _drawing(name)
    px = 2.5
    places = viewsch.label_places(drawing.labels, QTransform.fromScale(px, px), _sizes(px))
    kept = sorted(places)
    rects = _rects(drawing, places, px)
    for first in range(len(rects)):
        for second in range(first + 1, len(rects)):
            assert not rects[first].intersects(rects[second]), (
                drawing.labels[kept[first]].text, drawing.labels[kept[second]].text
            )
    # Every part keeps its name: references go first.
    refs = {i for i, label in enumerate(drawing.labels) if label.kind == "ref"}
    assert refs <= set(kept)


@pytest.mark.parametrize("name", ["atmega328-relay", "ne555-astable", "nano-relay"])
def test_close_enough_every_label_comes_back(name: str) -> None:
    drawing = _drawing(name)
    px = 30.0
    kept = viewsch.visible_labels(drawing.labels, QTransform.fromScale(px, px), _sizes(px))
    named = [i for i, label in enumerate(drawing.labels) if label.kind != "pin"]
    assert sorted(kept) == named


def _arranged(path: Path) -> SchematicDrawing:
    doc = persist.parse_document_or_throw(path.read_text(encoding="utf-8"))
    return build_schematic(dataclasses.replace(doc, sheet=(), sheet_wires=()), footprint_lookup())


#: The zooms the examples' arranged sheets open at, fitted in a 1280 x 720 window (2.0 for
#: atmega328-relay up to 4.1 for the NE555), and two closer in.
FITTED_ZOOMS = (2.0, 2.7, 3.7, 4.1, 6.0, 10.0)

#: The sheet panel the label counts in ``docs/ARCHITECTURE.md`` are measured in.
PANEL_PX = (820, 710)


def _opens_at(drawing: SchematicDrawing) -> float:
    """The zoom an arranged sheet opens at in ``PANEL_PX``: fitted whole, as
    ``SchematicView.fit`` fits it."""
    return min(PANEL_PX[0] / drawing.width, PANEL_PX[1] / drawing.height)


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.perf")), ids=lambda path: path.stem)
def test_zoomed_out_a_supply_name_moves_off_a_wire_rather_than_vanish(path: Path) -> None:
    """The layout keeps a power rail's name in the band over its bar, short of the next
    lane; held at a readable size zoomed out it reached into that lane, and the NE555
    arranged had a VCC printed across the wire running there.

    So at every zoom an example opens at, and a little closer: no supply name the panel
    draws meets a wire or another label, wherever it was moved to -- and every supply on
    the sheet is still named somewhere, because on a board with two rails (nano-relay's
    +12V and +5V) the name is all that tells them apart. Leaving every name out that met a
    wire showed none of the NE555's at the zoom it opens at.

    That every supply is named is asked from the zoom the sheet OPENS at (``_opens_at``)
    inward, not at every zoom on the list: the list runs out to the ATmega board's, and a
    smaller sheet is never drawn that far out unless somebody zooms out past the fit. How
    far out a name still fits is a question about the font's widths. With Windows' fonts
    arduino-io-shield's +5V still found a place at 2.0 px/mm; on CI's Linux and macOS it
    found none. Measured with DejaVu Sans, Linux's, the plate is 32 px wide against 27 for
    "+5V", and the nearest clear spot is four grid steps from any of its three bars, too far
    to name one. At 3.6 px/mm, where it opens, it is named with either font.

    And a Qt with no font database at all (the offscreen plugin on Windows) measures every
    name at one stand-in width, half again as wide as "+5V" is: with rails upright at their
    pins none of arduino-io-shield's or the NE555's fits at the widest zoom there. So that
    half is asked only where there are fonts; that nothing meets a wire is asked at every
    zoom on the list, everywhere."""
    drawing = _arranged(path)
    supplies = {label.text for label in drawing.labels if label.kind == "rail"}
    measured = bool(QFontDatabase.families())
    opens_at = _opens_at(drawing)
    for px in sorted({*FITTED_ZOOMS, opens_at}):
        transform = QTransform.fromScale(px, px)
        sizes = _sizes(px)
        lines = viewsch.label_lines(drawing)
        places = viewsch.label_places(
            drawing.labels, transform, sizes, wires=lines, rails=drawing.rails,
            bounds=QRectF(0, 0, drawing.width, drawing.height),
        )
        runs = [
            transform.mapRect(QRectF(viewsch._point(p), viewsch._point(q)).normalized())
            .adjusted(-0.5, -0.5, 0.5, 0.5)
            for line in lines
            for p, q in itertools.pairwise(line)
        ]
        plates = {}
        for index, (device, alignment) in places.items():
            label = drawing.labels[index]
            size = sizes["net"] if label.kind in ("net", "rail") else sizes[label.kind]
            plates[index] = label_plate_rect(
                device, label.text, size, alignment, bold=label.kind in ("ref", "net")
            )
        for index, plate in plates.items():
            if drawing.labels[index].kind != "rail":
                continue
            assert not any(plate.intersects(run) for run in runs), (drawing.labels[index].text, px)
            others = [other for key, other in plates.items() if key != index]
            assert not any(plate.intersects(other) for other in others), (
                drawing.labels[index].text, px
            )
        named = {drawing.labels[index].text for index in places if drawing.labels[index].kind == "rail"}
        if px >= opens_at:
            assert named == supplies or not measured, (px, supplies - named)


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.perf")), ids=lambda path: path.stem)
def test_zoomed_out_no_name_covers_a_rail_or_leaves_the_sheet(path: Path) -> None:
    """A supply stands at its pin, one pin from the next pin's name, and that name held at a
    readable size grew up over the glyph: U1's GND under XTAL1's flag on the ATmega board
    at the zoom it opens at. And a name by a pin at the sheet's edge ran off it, printed as
    "ELAY_DRIVE". At every zoom an example opens at, on both kinds of sheet: no net's name
    the panel draws meets a rail's stub or bars, and no label is drawn past the sheet."""
    doc = persist.parse_document_or_throw(path.read_text(encoding="utf-8"))
    for drawing in (build_schematic(doc, footprint_lookup()), _arranged(path)):
        sheet = QRectF(0, 0, drawing.width, drawing.height)
        for px in FITTED_ZOOMS:
            transform = QTransform.fromScale(px, px)
            sizes = _sizes(px)
            places = viewsch.label_places(
                drawing.labels, transform, sizes, wires=viewsch.label_lines(drawing),
                rails=drawing.rails, bounds=sheet,
            )
            glyphs = [
                transform.mapRect(QRectF(viewsch._point(p), viewsch._point(q)).normalized())
                .adjusted(-0.5, -0.5, 0.5, 0.5)
                for rail in drawing.rails
                for line in (rail.path, *viewsch.rail_glyph_bars(rail))
                for p, q in itertools.pairwise(line)
            ]
            edge = transform.mapRect(sheet)
            for index, (device, alignment) in places.items():
                label = drawing.labels[index]
                size = sizes["net"] if label.kind in ("net", "rail") else sizes[label.kind]
                plate = label_plate_rect(
                    device, label.text, size, alignment, bold=label.kind in ("ref", "net")
                )
                assert edge.contains(plate), (label.text, px)
                if label.kind == "net":
                    assert not any(plate.intersects(glyph) for glyph in glyphs), (label.text, px)


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.perf")), ids=lambda path: path.stem)
def test_zoomed_out_no_nets_flag_hides_a_part(path: Path) -> None:
    """J2 of the ATmega board was a flag that said RELAY_NO in a window of 1280, which opens it at
    a little over one pixel to the millimetre."""
    doc = persist.parse_document_or_throw(path.read_text(encoding="utf-8"))
    for drawing in (build_schematic(doc, footprint_lookup()), _arranged(path)):
        bodies = viewsch.body_lines(drawing)
        for px in (0.9, 1.1, 1.3, *FITTED_ZOOMS):
            transform = QTransform.fromScale(px, px)
            sizes = _sizes(px)
            places = viewsch.label_places(
                drawing.labels, transform, sizes, wires=viewsch.label_lines(drawing), rails=drawing.rails,
                bounds=QRectF(0, 0, drawing.width, drawing.height), bodies=bodies,
            )
            boxes = [
                transform.mapRect(outline.boundingRect()) for body in bodies
                if body[0] == body[-1]
                and viewsch._is_body(outline := QPolygonF([viewsch._point(p) for p in body]))
            ]
            for index, (device, alignment) in places.items():
                label = drawing.labels[index]
                if label.kind == "net":
                    plate = label_plate_rect(device, label.text, sizes["net"], alignment, bold=True)
                    for box in boxes:
                        shared = plate.intersected(box)
                        assert shared.width() * shared.height() < box.width() * box.height() / 2, (label.text, px)


def _part_text(drawing: SchematicDrawing, px: float) -> dict[int, QRectF]:
    """Each reference and value the panel draws at ``px``, as the box its text fills."""
    transform = QTransform.fromScale(px, px)
    sizes = viewsch.label_sizes(transform)
    return {
        index: label_plate_rect(
            device, drawing.labels[index].text, sizes[drawing.labels[index].kind], alignment,
            bold=drawing.labels[index].kind == "ref",
        ).adjusted(3, 1, -3, -1)
        for index, (device, alignment) in viewsch.SheetItem(drawing).places(transform).items()
        if drawing.labels[index].kind in ("ref", "value")
    }


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.perf")), ids=lambda path: path.stem)
def test_at_the_zoom_a_sheet_opens_at_no_part_s_name_or_value_stands_on_a_line(path: Path) -> None:
    """ "L7805" was printed over its own ground glyph, "Arduino Nano" over two of them, and
    the coil's wire ran through "K1" -- each clear on paper, each over a line at the size the
    panel holds text at. The one left is a value longer than the room between two wires."""
    if not QFontDatabase.families():
        pytest.skip("no fonts to measure the text with")
    drawing = _arranged(path)
    px = min(1090 / drawing.width, 900 / drawing.height)
    transform = QTransform.fromScale(px, px)
    lines = [
        transform.mapRect(QRectF(viewsch._point(p), viewsch._point(q)).normalized())
        .adjusted(-0.5, -0.5, 0.5, 0.5)
        for line in (
            *viewsch.label_lines(drawing), *viewsch.body_lines(drawing),
            *(rail.path for rail in drawing.rails),
            *(bar for rail in drawing.rails for bar in viewsch.rail_glyph_bars(rail)),
        )
        for p, q in itertools.pairwise(line)
    ]
    on_a_line = [
        drawing.labels[index].text for index, text in _part_text(drawing, px).items()
        if any(text.intersects(line) for line in lines)
    ]
    assert len(on_a_line) <= 1, on_a_line


def test_a_part_s_name_moves_off_a_wire_and_no_further_than_it_may() -> None:
    plate = QRectF(100, 100, 40, 16)
    above = QRectF(80, 103, 100, 2)
    assert viewsch._aside(plate, [], [], None) == QPointF()
    moved = viewsch._aside(plate, [above], [], None)
    assert moved.x() == 0 and 0 < moved.y() <= viewsch.PART_TEXT_NUDGE_PX
    # Not onto another label, nor off the sheet, nor where nothing near is clear.
    below = QRectF(80, 117, 100, 20)
    up = viewsch._aside(plate, [above], [below], None)
    assert up.y() < 0
    assert viewsch._aside(plate, [above], [below], QRectF(0, 98, 500, 500)) == QPointF()
    assert viewsch._aside(plate, [QRectF(0, 0, 500, 500)], [], None) == QPointF()
    # Under another label and among a symbol's own lines wherever it goes: on one of them
    # rather than nowhere, or the part has no name (SW1 on the relay board).
    everywhere = [QRectF(0, 0, 500, 500)]
    other = QRectF(100, 113, 40, 16)
    beside = viewsch._aside(plate, everywhere, [other], None, from_labels=True, drawn=everywhere)
    assert beside != QPointF() and not plate.translated(beside).intersects(other)


def test_a_part_s_name_makes_way_for_another_part_s_and_is_not_dropped() -> None:
    """The distortion pedal opened with a resistor nobody could name: "D4" stood where "R8"
    would have been printed, though there was room a few pixels up."""
    plate = QRectF(100, 100, 40, 16)
    other = QRectF(130, 108, 40, 16)
    assert viewsch._aside(plate, [], [other], None) == QPointF()  # A value waits.
    moved = viewsch._aside(plate, [], [other], None, from_labels=True)
    assert moved != QPointF() and not plate.translated(moved).intersects(other)
    labels = [
        Label(text=text, at=at, kind="ref", anchor="left")
        for text, at in (("D4", Point2(x=10.0, y=10.0)), ("R8", Point2(x=9.0, y=11.5)))
    ]
    transform = QTransform.fromScale(4, 4)
    assert viewsch.visible_labels(labels, transform, _sizes(4)) == [0, 1]


def test_a_click_finds_a_label_where_it_is_drawn() -> None:
    """The text is held larger than the layout's and moves off a wire, so a press on what is
    on screen has to be measured there (``part_label_at``)."""
    view = viewsch.SchematicView()
    view.resize(1090, 900)
    view.set_drawing(_drawing("nano-relay"))
    view.fit()
    assert view.item is not None
    transform = view.viewportTransform()
    sizes = viewsch.label_sizes(transform)
    back = transform.inverted()[0]
    found = 0
    for index, (device, alignment) in view.item.places(transform).items():
        label = view.item.drawing.labels[index]
        if label.kind != "ref":
            continue
        centre = label_plate_rect(device, label.text, sizes["ref"], alignment, bold=True).center()
        hit = view.part_label_at(back.map(centre))
        assert hit is not None and hit[2] is label
        found += 1
    assert found > 5


def test_a_pan_slides_the_labels_and_a_zoom_places_them_again() -> None:
    item = viewsch.SheetItem(_drawing("nano-relay"))
    still = item.places(QTransform.fromScale(3.0, 3.0))
    panned = item.places(QTransform(3.0, 0, 0, 3.0, 40, -25))
    assert {i: place[0] - QPointF(40, -25) for i, place in panned.items()} == {
        i: place[0] for i, place in still.items()
    }
    closer = item.places(QTransform.fromScale(30.0, 30.0))
    assert closer == viewsch.SheetItem(item.drawing).places(QTransform.fromScale(30.0, 30.0))
    assert len(closer) > len(still)


def _nano() -> SchematicDrawing:
    from perfboard_studio.catalog import catalog_part
    from perfboard_studio.model import SchematicPart

    doc = persist.parse_document_or_throw((EXAMPLES / "ne555-astable.perf").read_text(encoding="utf-8"))
    made = catalog_part("arduino-nano")
    assert made is not None
    part = SchematicPart(
        id="u9", ref="U9", value=made.value, footprint_id=made.footprint_id,
        pin_names=made.pin_names, pin_roles=made.pin_roles,
    )
    alone = dataclasses.replace(doc, parts=(part,), components=(), conductors=(), nets=())
    return build_schematic(alone, footprint_lookup())


def test_the_names_on_a_symbols_edge_do_not_run_into_one_another() -> None:
    """Where a sheet opens, an Arduino Nano's supplies read "VIN+5V3V3" and its grounds
    "GNDGND": the names were held at a readable size on leads closer than that."""
    if not QFontDatabase.families():
        pytest.skip("no fonts to measure the text with")
    drawing = _nano()
    # Along the top and the bottom; what faces across the body is the next test's.
    names = {
        i: label.text for i, label in enumerate(drawing.labels)
        if label.kind == "pin" and label.anchor == "centre"
    }
    scale = 3.4
    crowded = viewsch.edge_names(drawing, scale, viewsch.PIN_PX)
    shown = {i: where for i, where in crowded.items() if i in names}
    assert sorted(names[i] for i, (at, _size) in shown.items() if at is None) == ["GND"]
    top = sorted(
        (at.x() * scale, names[i], size)
        for i, (at, size) in shown.items()
        if at is not None and names[i] != "GND"
    )
    assert {name for _x, name, _size in top} == {"VIN", "+5V", "3V3"}
    for (x, name, size), (after, following, _size) in itertools.pairwise(top):
        assert viewsch.EDGE_NAME_PX <= size <= viewsch.PIN_PX
        metrics = QFontMetricsF(viewsch.label_font(size))
        assert x + metrics.horizontalAdvance(name) / 2 < after - metrics.horizontalAdvance(following) / 2


def test_the_names_of_two_facing_pins_do_not_meet_in_the_middle() -> None:
    """A 555 in a small window read "TRIGOUT" and "RESETDIS": the names were held at a
    readable size in a body too narrow for both. The chip's side names go down together."""
    if not QFontDatabase.families():
        pytest.skip("no fonts to measure the text with")
    drawing = _drawing("ne555-astable")
    scale = 3.4
    shown = viewsch.edge_names(drawing, scale, viewsch.PIN_PX)
    names = {
        drawing.labels[i].text: (at.x() * scale, size)
        for i, (at, size) in shown.items() if at is not None
    }
    assert {"TRIG", "OUT", "RESET", "DIS"} <= set(names), names
    assert len({size for _x, size in names.values()}) == 1
    for left, right in (("TRIG", "OUT"), ("RESET", "DIS")):
        metrics = QFontMetricsF(viewsch.label_font(names[left][1]))
        ends = names[left][0] + metrics.horizontalAdvance(left)
        assert ends < names[right][0] - metrics.horizontalAdvance(right)


def test_names_that_have_room_are_left_as_they_were() -> None:
    assert viewsch.edge_names(_nano(), 9.0, viewsch.PIN_PX) == {}
    assert viewsch.edge_names(_drawing("ne555-astable"), 12.0, viewsch.PIN_PX) == {}
