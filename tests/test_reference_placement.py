"""Where a part's reference is printed on screen, and how a round LED's leads show.

A reference is held at a pixel size and a board note is written in millimetres, so zoomed
out a reference outgrows the gap between them: on nano-relay J2's landed on the "LOAD"
written over it and read "LOJ2D". ``ComponentItem.reference_placement`` puts it over the
body, under it where over it is a note, and nowhere where both are -- the note is the
builder's own. Every example is held to it at every zoom the references are printed at.

The board's printed legend -- its column letters and row numbers -- is kept off where a place
clear of it exists: a part on the first row printed its reference over the letters above it,
and on ne555-astable LED1's hid the "F". Where none does the reference still prints and the
letter under it gives way at that zoom, since a letter is one of a run and U1 is the only
name the board's chip has -- so a reference never yields to the legend, and every letter left
out is one under a printed reference.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QTransform
from PySide6.QtWidgets import QApplication

from perfboard_studio import persist
from perfboard_studio.footprints import footprint_lookup

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "examples").glob("*.perf"))
#: The zooms a board is looked at between the references first being printed and close up.
ZOOMS = (3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 14.0, 20.0, 30.0, 40.0)


@pytest.fixture(scope="module", autouse=True)
def qapp() -> QApplication:
    return QApplication.instance() or QApplication(["perfboard-studio-tests"])  # type: ignore[return-value]


def _scene(path: Path):  # type: ignore[no-untyped-def]
    from perfboard_studio.ui.view2d import BoardScene

    doc = persist.deserialize_document(path.read_text(encoding="utf-8")).document
    return BoardScene(doc, footprint_lookup(), side="top", show_ratsnest=False, show_rulers=False)


def test_an_example_has_board_notes_to_be_held_against() -> None:
    assert any(_scene(path).board_note_items for path in EXAMPLES)


def test_an_example_prints_a_legend_to_be_held_against() -> None:
    scenes = [_scene(path) for path in EXAMPLES]
    assert any(scene.legend_item is not None and scene.legend_item.label_rects() for scene in scenes)


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_no_reference_prints_on_a_board_note(path: Path) -> None:
    scene = _scene(path)
    for scale in ZOOMS:
        transform = QTransform.fromScale(scale, scale)
        for item in scene.component_items.values():
            notes = item._note_rects(transform)
            placement = item.reference_placement(transform)
            if placement is None:
                # Yielding is only for a reference with a note where it belongs.
                assert notes, (path.stem, item.comp.ref, scale)
                continue
            anchor, offset = placement
            plate = item.reference_rect(transform.map(anchor), offset)
            for note in notes:
                assert not plate.intersects(note), (path.stem, item.comp.ref, scale)
            if anchor != item.reference_anchor():
                # Moved under its part, it moved onto no pin name either.
                for name in item._pin_name_rects_on_screen(transform):
                    assert not plate.intersects(name), (path.stem, item.comp.ref, scale)


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_no_reference_yields_to_the_legend(path: Path) -> None:
    """A reference that yields at some zoom yields with the legend gone too: only a note,
    or a pin name under it, ever hides one."""
    scene = _scene(path)
    if scene.legend_item is None:
        return
    for scale in ZOOMS:
        transform = QTransform.fromScale(scale, scale)
        for item in scene.component_items.values():
            if item.reference_placement(transform) is not None:
                continue
            scene.legend_item.setVisible(False)
            try:
                assert item.reference_placement(transform) is None, (path.stem, item.comp.ref, scale)
            finally:
                scene.legend_item.setVisible(True)


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_a_legend_letter_is_left_out_only_under_a_printed_reference(path: Path) -> None:
    """Every letter the legend leaves out lies under a reference that is printed, and no
    letter it prints does."""
    scene = _scene(path)
    legend = scene.legend_item
    if legend is None:
        return
    for scale in ZOOMS:
        transform = QTransform.fromScale(scale, scale)
        plates = []
        for item in scene.component_items.values():
            placement = item.reference_placement(transform)
            if placement is not None:
                plates.append(item.reference_rect(transform.map(placement[0]), placement[1]))
        covered = legend.covered_labels(transform)
        for index, rect in enumerate(legend.label_rects()):
            under = any(transform.mapRect(rect).intersects(plate) for plate in plates)
            assert under == (index in covered), (path.stem, index, scale)


def test_a_legend_letter_gives_way_to_a_reference_that_has_nowhere_else() -> None:
    """atmega328-relay opens at a zoom where U1's reference meets the legend over its chip
    and under it: it prints all the same, and the letters under it are left out there."""
    scene = _scene(ROOT / "examples" / "atmega328-relay.perf")
    u1 = next(item for item in scene.component_items.values() if item.comp.ref == "U1")
    transform = QTransform.fromScale(5.0, 5.0)
    assert u1.reference_placement(transform) is not None
    assert scene.legend_item is not None and scene.legend_item.covered_labels(transform)


def test_nano_relays_j2_never_prints_on_its_load_note() -> None:
    """Close up J2's reference is over its terminal block, where it always was. At the zoom
    the guide's picture has the board at it would print on the "LOAD" over it, and under the
    block on K1's "NO": it yields there, and is in Properties."""
    from dataclasses import replace

    from perfboard_studio.model import BoardNote, HoleCoord
    from perfboard_studio.ui.view2d import BoardScene

    doc = persist.deserialize_document(
        (ROOT / "examples" / "nano-relay.perf").read_text(encoding="utf-8")
    ).document
    j2_comp = replace(
        next(c for c in doc.components if c.ref == "J2"),
        anchor=HoleCoord(2, 11),
        rotation=270,
    )
    k1_comp = replace(
        next(c for c in doc.components if c.ref == "K1"),
        anchor=HoleCoord(8, 17),
        rotation=180,
    )
    load = BoardNote(
        id="label-2", text="LOAD", at=HoleCoord(2, 4), offset_x_mm=-0.74, offset_y_mm=1.01
    )
    pinned = replace(doc, components=(j2_comp, k1_comp), conductors=(), board_notes=(load,))
    scene = BoardScene(pinned, footprint_lookup(), side="top", show_ratsnest=False, show_rulers=False)
    j2 = next(item for item in scene.component_items.values() if item.comp.ref == "J2")
    near = j2.reference_placement(QTransform.fromScale(40.0, 40.0))
    assert near is not None and near[0] == j2.reference_anchor()
    assert j2.reference_placement(QTransform.fromScale(5.0, 5.0)) is None


def test_a_round_leds_leads_are_quiet_and_its_plus_is_the_bright_one() -> None:
    """Under a 5 mm LED's dome its two leads were full-size rings with the die between them,
    and the three read as an "8". They are small marks now, the + (pin 1) still white and
    the other the dome's own colour, darker -- not the light grey ring of a pin elsewhere."""
    from perfboard_studio.geometry import all_pin_holes
    from perfboard_studio.ui.view2d import LED_LEAD_MARK_MM, PIN_MARKER, PIN_ONE, hole_to_screen

    scene = _scene(ROOT / "examples" / "nano-relay.perf")
    led = next(item for item in scene.component_items.values() if item.comp.ref == "D2")
    assert led.fp.body.archetype == "led-round"
    scale = 40.0
    rect = led.sceneBoundingRect().adjusted(-1, -1, 1, 1)
    image = QImage(int(rect.width() * scale), int(rect.height() * scale), QImage.Format.Format_ARGB32)
    image.fill(QColor("#000000"))
    painter = QPainter(image)
    scene.render(painter, QRectF(0, 0, image.width(), image.height()), rect)
    painter.end()

    def colour_at(point: QPointF) -> QColor:
        return image.pixelColor(int((point.x() - rect.left()) * scale), int((point.y() - rect.top()) * scale))

    holes = {pin.number: hole_to_screen(at, led.board, "top") for pin, at in all_pin_holes(led.comp, led.fp)}
    plus, other = colour_at(holes["1"]), colour_at(holes["2"])
    assert plus.lightness() > 200 and abs(plus.lightness() - PIN_ONE.lightness()) < 25
    assert other.lightness() < plus.lightness() - 100
    assert abs(other.lightness() - PIN_MARKER.lightness()) > 40
    # A mark, not a ring: just off the lead's middle by more than the mark is the dome.
    beside = colour_at(holes["1"] + QPointF(LED_LEAD_MARK_MM + 0.15, 0.0))
    assert beside.lightness() < plus.lightness() - 60
