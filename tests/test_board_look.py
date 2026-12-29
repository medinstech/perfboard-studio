"""The board's look on screen, and the 1:1 print that must not take it.

Chosen on 2026-10-28 from rendered looks: bodies standing on the board with a contact shadow
and lit from the top left, a DIP's value on its top, references outlined instead of plated,
far-face copper quieter. The shadow and the light are for the eye on a screen. The 1:1 PDF
is taped to the board in someone's hand, so it shows every part flat -- which is what most
of these hold. Pads nothing landed in were drawn quieter on screen too, until the user chose
the board as it is in the hand (2026-11-03): every pad is tin on both.
"""

from __future__ import annotations

import dataclasses
import os
from itertools import pairwise
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTransform
from PySide6.QtWidgets import QApplication

from perfboard_studio import persist
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import HoleCoord, PerfDocument
from perfboard_studio.ui import view2d
from perfboard_studio.ui.export_pdf import export_pdf

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
LOOKUP = footprint_lookup()


@pytest.fixture(scope="module", autouse=True)
def qapp():  # type: ignore[no-untyped-def]
    return QApplication.instance() or QApplication(["perfboard-studio-tests"])


def _example(name: str) -> PerfDocument:
    return persist.parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))


def _on_screen(scene: view2d.BoardScene) -> None:
    rect = scene.sceneRect()
    image = QImage(round(rect.width() * 8), round(rect.height() * 8), QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    scene.render(painter, QRectF(0, 0, image.width(), image.height()), rect)
    painter.end()


def _on_paper(doc: PerfDocument, scene: view2d.BoardScene, tmp_path: Path) -> None:
    export_pdf(doc.board, scene, tmp_path / "board.pdf")


def _counting(paint, drawn: list[int]):  # type: ignore[no-untyped-def]
    """``PadGridItem.paint`` that records which pad image each hole was drawn with."""

    def wrapped(item, painter, option, widget=None):  # type: ignore[no-untyped-def]
        real = painter.drawPixmap

        class Recording:
            def __getattr__(self, name):  # type: ignore[no-untyped-def]
                return getattr(painter, name)

            def drawPixmap(self, target, pixmap, source):  # type: ignore[no-untyped-def]
                drawn.append(pixmap.cacheKey())
                return real(target, pixmap, source)

        return paint(item, Recording(), option, widget)

    return wrapped


def test_every_pad_is_drawn_alike_on_screen_and_on_paper(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A real board's pads are all tin, used or not, and so are these: one pad image for every
    hole, on screen as on the 1:1 print."""
    drawn: list[int] = []
    doc = _example("ne555-astable")
    for render in (
        lambda: _on_screen(view2d.BoardScene(doc, LOOKUP, side="top")),
        lambda: _on_paper(doc, view2d.BoardScene(doc, LOOKUP, side="top"), tmp_path),
    ):
        drawn.clear()
        monkeypatch.setattr(view2d.PadGridItem, "paint", _counting(view2d.PadGridItem.paint, drawn))
        render()
        monkeypatch.undo()
        assert drawn, "no pads were drawn"
        assert len(set(drawn)) == 1, "two kinds of pad on one board"


def test_shadows_and_light_are_for_the_screen_only(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    calls: list[str] = []
    monkeypatch.setattr(view2d, "_paint_contact_shadow", lambda *a: calls.append("shadow"))
    monkeypatch.setattr(view2d, "_paint_body_light", lambda *a: calls.append("light"))
    doc = _example("ne555-astable")

    _on_screen(view2d.BoardScene(doc, LOOKUP, side="top"))
    assert "shadow" in calls and "light" in calls

    calls.clear()
    _on_paper(doc, view2d.BoardScene(doc, LOOKUP, side="top"), tmp_path)
    assert not calls, "the 1:1 print shaded a part"


def test_far_face_copper_is_quieter_on_screen_only(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    seen: list[tuple[bool, float]] = []
    real = view2d.ConductorItem._paint_conductor

    def record(item, painter):  # type: ignore[no-untyped-def]
        seen.append((item.is_far_side(), painter.opacity()))
        real(item, painter)

    monkeypatch.setattr(view2d.ConductorItem, "_paint_conductor", record)
    doc = _example("atmega328-relay")

    _on_screen(view2d.BoardScene(doc, LOOKUP, side="top"))
    far = {round(opacity, 2) for is_far, opacity in seen if is_far}
    near = {round(opacity, 2) for is_far, opacity in seen if not is_far}
    assert far == {view2d.FAR_SIDE_OPACITY}
    assert not near or near == {1.0}

    seen.clear()
    _on_paper(doc, view2d.BoardScene(doc, LOOKUP, side="top"), tmp_path)
    assert seen and {round(opacity, 2) for _far, opacity in seen} == {1.0}


def test_a_dip_says_its_value_on_its_top(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    marked: list[str] = []
    real = view2d._paint_top_marking

    def record(painter, footprint, placement, comp, *rest):  # type: ignore[no-untyped-def]
        if footprint.body.archetype == "dip":
            marked.append(comp.ref)
        real(painter, footprint, placement, comp, *rest)

    monkeypatch.setattr(view2d, "_paint_top_marking", record)
    doc = _example("atmega328-relay")
    _on_screen(view2d.BoardScene(doc, LOOKUP, side="top"))
    dips = {
        c.ref for c in doc.components
        if (fp := LOOKUP(c.footprint_id)) is not None and fp.body.archetype == "dip"
    }
    assert dips and set(marked) == dips


def test_a_relay_a_crystal_and_a_pot_carry_their_value_and_a_transistor_does_not(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Chosen 2026-11-23 from rendered candidates: what a part's top really carries is
    printed on it. A TO-92's and a TO-220's print is on their front face, which a view from
    above does not see, so they stay blank. The case is the document's, but a DIP's."""
    printed: list[str] = []
    real = view2d.draw_physical_label
    real_marking = view2d._paint_top_marking
    # A DIP's number is lasered into the moulding (``_paint_laser_text``), the rest printed.
    real_laser = view2d._paint_laser_text

    def marking(painter, footprint, placement, comp, *rest):  # type: ignore[no-untyped-def]
        def record(painter, centre, text, height_mm, *args, **kwargs):  # type: ignore[no-untyped-def]
            printed.append(text)
            return real(painter, centre, text, height_mm, *args, **kwargs)

        def laser(painter, text, *args):  # type: ignore[no-untyped-def]
            printed.append(text)
            return real_laser(painter, text, *args)

        monkeypatch.setattr(view2d, "draw_physical_label", record)
        monkeypatch.setattr(view2d, "_paint_laser_text", laser)
        try:
            real_marking(painter, footprint, placement, comp, *rest)
        finally:
            monkeypatch.setattr(view2d, "draw_physical_label", real)
            monkeypatch.setattr(view2d, "_paint_laser_text", real_laser)

    monkeypatch.setattr(view2d, "_paint_top_marking", marking)
    _on_screen(view2d.BoardScene(_example("atmega328-relay"), LOOKUP, side="top"))

    assert "SRD-05VDC-SL-C" in printed, "K1, the relay"
    assert "16MHz" in printed, "Y1, the crystal, in its own case"
    assert "10k" in printed, "RV1, the pot"
    assert "ATMEGA328P-PU" in printed, "U1 still, in capitals"
    assert "BC547" not in printed and "L7805" not in printed


def test_a_chip_on_the_first_row_prints_its_names_on_itself_not_over_the_letters() -> None:
    """Chosen 2026-11-23 from rendered candidates. atmega328-relay's U1 stands on the first
    row, and its names ran across the column letters printed above it, H to T. A name now
    stops short of the band the legend is printed in, and a DIP's that finds no room there
    is printed on the chip, running in from its pin -- none is left off -- while the chip's
    own print moves into the half of it they leave free."""
    scene = view2d.BoardScene(_example("atmega328-relay"), LOOKUP, side="top")
    u1 = next(item for item in scene.component_items.values() if item.comp.ref == "U1")
    assert scene.legend_item is not None
    letters = scene.legend_item.label_rects()
    names = [u1.mapRectToScene(rect) for rect in u1.pin_name_rects()]
    assert names and not [name for name in names if any(name.intersects(r) for r in letters)]
    # The short names, whatever the font: how wide XTAL1 is printed depends on one, and
    # Qt's offscreen plugin on Windows has none (see test_ui's skipif guards).
    on_top = {label.name for label in u1.pin_names if label.on_body}
    assert {"PB0", "PD7", "PD6", "PD5", "GND", "VCC", "PD4", "TXD", "RXD"} <= on_top
    placement = view2d.placement_for(u1.fp, scene.document.board.pitch)
    strip = view2d._marking_gap(view2d._body_rect(placement), u1.pin_names)
    assert strip is not None, "ATMEGA328P-PU is still printed"
    assert strip.height() >= view2d.TOP_MARKING_MM * 1.2 or strip.width() >= view2d.TOP_MARKING_MM * 1.2


def test_an_address_a_part_stands_on_is_said_again_outside_the_board() -> None:
    """J2 stands on the row numbers beside it and RV1 on the ones across the board: each
    hidden address is drawn where the ruler would draw it, and only those -- the rest the
    board says itself. Outside the outline, so never on the 1:1 print."""
    doc = _example("atmega328-relay")
    scene = view2d.BoardScene(doc, LOOKUP, side="top")
    assert scene.legend_echo is not None
    hidden = scene.legend_echo.hidden()
    rows = [text for _centre, text, rotation in hidden if rotation]
    assert {"05", "06", "07", "08"} <= set(rows), rows
    assert "A" not in {text for _centre, text, rotation in hidden if not rotation}
    assert scene.legend_item is not None
    assert len(hidden) < len(scene.legend_item.label_rects()) / 4, "only what is hidden"
    _on_screen(scene)

    # A board printing no addresses has the ruler instead, and nothing to say again.
    bare = dataclasses.replace(doc, board=dataclasses.replace(doc.board, labels=None))
    assert view2d.BoardScene(bare, LOOKUP, side="top").legend_echo is None


def test_echoed_legend_and_ruler_labels_stay_outside_the_board_at_low_zoom() -> None:
    """#10: draw_label aligns inside a box centred on the anchor, so LegendEchoItem and
    HoleRulerItem must use AlignLeft/AlignRight/AlignTop/AlignBottom in draw_label's terms
    with a device-pixel gap (RULER_GAP_PX). Verified on the pixels at 6 px/mm."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    doc = _example("atmega328-relay")
    outline = view2d._outline_rect(doc.board)
    px_per_mm = 6.0
    pad_mm = 10.0
    src = outline.adjusted(-pad_mm, -pad_mm, pad_mm, pad_mm)
    width = round(src.width() * px_per_mm)
    height = round(src.height() * px_per_mm)
    left_edge = round((outline.left() - src.left()) * px_per_mm)
    right_edge = round((outline.right() - src.left()) * px_per_mm)
    top_edge = round((outline.top() - src.top()) * px_per_mm)
    bottom_edge = round((outline.bottom() - src.top()) * px_per_mm)

    def render_only(scene: view2d.BoardScene, target: object) -> QImage:
        scene.setBackgroundBrush(QColor(255, 255, 255))
        for item in scene.items():
            item.setVisible(item is target)
        img = QImage(width, height, QImage.Format.Format_ARGB32)
        img.fill(QColor(255, 255, 255))
        painter = QPainter(img)
        scene.render(painter, QRectF(0, 0, width, height), src)
        painter.end()
        return img

    # 1. LegendEchoItem: left and right echoed row numbers stay strictly outside the outline.
    scene = view2d.BoardScene(doc, LOOKUP, side="top")
    assert scene.legend_echo is not None
    # Pre-populate shown() while all components are visible, then render only LegendEchoItem.
    scene.legend_echo._shown = (
        px_per_mm,
        scene.legend_echo.shown(QTransform.fromScale(px_per_mm, px_per_mm)),
    )
    echo_img = render_only(scene, scene.legend_echo)
    ink = [
        (x, y)
        for y in range(height)
        for x in range(width)
        if echo_img.pixelColor(x, y).red() < 240
    ]
    assert ink, "LegendEchoItem drew no pixels"
    inside = [
        (x, y)
        for x, y in ink
        if left_edge - 2 <= x <= right_edge + 2 and top_edge - 2 <= y <= bottom_edge + 2
    ]
    assert inside == [], f"echoed legend ink overlapped board edge/interior: {inside[:10]}"
    left_xs = [x for x, _y in ink if x < left_edge]
    assert left_xs and max(left_xs) <= left_edge - 4, (max(left_xs) if left_xs else None, left_edge)

    # 2. HoleRulerItem on an unlabelled board: column/row labels stay strictly outside.
    bare = dataclasses.replace(doc, board=dataclasses.replace(doc.board, labels=None))
    bare_scene = view2d.BoardScene(bare, LOOKUP, side="top")
    ruler = next(i for i in bare_scene.items() if isinstance(i, view2d.HoleRulerItem))
    ruler_img = render_only(bare_scene, ruler)
    ruler_ink = [
        (x, y)
        for y in range(height)
        for x in range(width)
        if ruler_img.pixelColor(x, y).red() < 240
    ]
    assert ruler_ink, "HoleRulerItem drew no pixels"
    ruler_inside = [
        (x, y)
        for x, y in ruler_ink
        if left_edge - 2 <= x <= right_edge + 2 and top_edge - 2 <= y <= bottom_edge + 2
    ]
    assert ruler_inside == [], f"ruler ink overlapped board edge/interior: {ruler_inside[:10]}"


#: The small board panel beside the 3D view and the guide (docs/images/guide-and-3d.png),
#: and a board being edited, in pixels per millimetre.
PANEL_ZOOM, EDITING_ZOOM = 3.4, 11.6


def test_an_echo_gives_way_to_a_reference_in_the_small_board_panel(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Chosen 2026-11-27 from rendered candidates. In the small panel nano-relay's C1 and J1
    print their references just above the board, where the letters their bodies hide are
    said again -- J and O touched C1 and J1. A reference is the part's only name and a
    letter one of a run, so the letter gives way, as the printed one under a reference does
    (``covered_labels``); the echoes that meet nothing stay.

    Which letters meet which reference depends on how wide the font draws them, and Qt's
    offscreen plugin on Windows has none (see test_ui's skipif guards), so the rule is held
    on whatever plates there are, and the giving way on a plate put over one echo."""
    scene = view2d.BoardScene(_example("nano-relay"), LOOKUP, side="top")
    echo, legend = scene.legend_echo, scene.legend_item
    assert echo is not None and legend is not None

    def plate(transform: QTransform, anchor, text, alignment, offset) -> QRectF:  # type: ignore[no-untyped-def]
        return view2d.label_plate_rect(
            transform.map(anchor), text, view2d.RULER_LABEL_PX, alignment, bold=True, offset=offset
        )

    panel = QTransform.fromScale(PANEL_ZOOM, PANEL_ZOOM)
    plates = legend.reference_plates(panel)
    assert plates, "the references are printed at this zoom"
    shown = echo.shown(panel)
    assert shown, "an echo that meets nothing stays"
    met = [echo[1] for echo in shown if any(plate(panel, *echo).intersects(p) for p in plates)]
    assert met == [], met

    # A reference over one echo: that one gives way, with any neighbour its plate reaches,
    # and nothing else does.
    first = shown[0]
    over = plate(panel, *first)
    monkeypatch.setattr(view2d.BoardLegendItem, "reference_plates", lambda _self, _t: [*plates, over])
    after = echo.shown(panel)
    assert first not in after
    clear = [kept for kept in shown if not plate(panel, *kept).intersects(over)]
    # With the one left of the pair on that edge, which by itself would say nothing.
    assert set(kept[1:3] for kept in clear) - set(kept[1:3] for kept in after) <= {
        kept[1:3] for kept in shown if kept[2] == first[2]
    }
    assert all(kept in clear for kept in after)
    # Below the zoom the references are printed at there is nothing to give way to.
    monkeypatch.undo()
    assert legend.reference_plates(QTransform.fromScale(2.0, 2.0)) == []


def test_thinned_ruler_labels_never_stand_side_by_side() -> None:
    """A 60-column board read "ACADAE" and "AMANAO" along its top: the long mark is always
    said, and a thinned ruler said the columns on both sides of it as well."""
    for step in (2, 5):
        said = [index for index in range(60) if not view2d.ruler_skips(index, step)]
        assert set(range(4, 60, 5)) <= set(said), "every long mark"
        assert said[0] == 0, "and the first"
        gaps = [after - before for before, after in pairwise(said)]
        assert min(gaps) >= min(step, 4), (step, said)
    assert not any(view2d.ruler_skips(index, 1) for index in range(60)), "close up, every hole"


def test_an_echo_thins_as_the_ruler_does_and_an_editing_zoom_keeps_them_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The echo stands in for the ruler, so it thins by the ruler's step: in the small panel
    (under 11 px a hole) one column or row in five and the long marks, where every hidden
    letter was said and ran together. At an editing zoom the ruler labels every hole, so
    every hidden address clear of a reference is said there, but for the one or two in a row
    that are read from their neighbours.

    The panel is asked with no reference plates: how wide a font draws them decides which
    letters give way, and in the Linux runner's every column left had."""
    doc = _example("nano-relay")
    scene = view2d.BoardScene(doc, LOOKUP, side="top")
    echo = scene.legend_echo
    assert echo is not None
    pitch = doc.board.pitch
    panel = QTransform.fromScale(PANEL_ZOOM, PANEL_ZOOM)
    step = view2d.ruler_label_step(pitch, PANEL_ZOOM)
    assert step == 5
    assert scene.legend_item is not None
    with monkeypatch.context() as bare:
        bare.setattr(scene.legend_item, "reference_plates", lambda _t: [])
        shown = echo.shown(panel)
        hidden = {text for _centre, text, _rotation in echo.hidden()}
    rows = [
        int(text) - 1 for _a, text, alignment, _o in shown if not alignment & Qt.AlignmentFlag.AlignHCenter
    ]
    assert rows and not [row for row in rows if view2d.ruler_skips(row, step)], rows
    assert {"N", "Q", "R"} <= hidden, "hidden under J2, and thinned out"
    assert not {"N", "Q", "R"} & {text for _a, text, _al, _o in shown}

    editing = QTransform.fromScale(EDITING_ZOOM, EDITING_ZOOM)
    assert view2d.ruler_label_step(pitch, EDITING_ZOOM) == 1
    assert {"N", "Q", "R"} <= {text for _a, text, _al, _o in echo.shown(editing)}
    monkeypatch.setattr(scene.legend_item, "reference_plates", lambda _t: [])
    echo._shown = None
    assert sorted(text for _a, text, _al, _o in echo.shown(editing)) == sorted(
        text for _c, text, _r in echo.hidden()
    )


def test_a_name_with_nowhere_else_to_go_still_crosses_the_legend() -> None:
    """Only a DIP has a top to print a name on. A terminal on the first column has its names
    behind it, where the row numbers are: kept off the legend they were lost, so they cross
    it after all, and the numbers they hide are said outside. nano-relay's J1 stood there
    until its netlist was corrected, and is stood there again here, by itself."""
    example = _example("nano-relay")
    doc = dataclasses.replace(
        example,
        components=tuple(
            dataclasses.replace(c, anchor=HoleCoord(0, 15), rotation=90)
            for c in example.components
            if c.ref == "J1"
        ),
        conductors=(),
    )
    scene = view2d.BoardScene(doc, LOOKUP, side="top")
    j1 = next(item for item in scene.component_items.values() if item.comp.ref == "J1")
    assert {label.name for label in j1.pin_names} == {"+12V", "GND"}
    assert scene.legend_echo is not None
    rows = {text for _centre, text, rotation in scene.legend_echo.hidden() if rotation}
    assert {"16", "18"} <= rows, rows


@pytest.mark.parametrize("zoom", [3.0, 4.4, 6.2, 9.5, 12.0])
def test_one_or_two_hidden_addresses_are_read_from_their_neighbours(zoom: float) -> None:
    """A lone "A" stood over led-heart-555 and "07" beside room-thermometer, loose on the
    canvas: what is said outside the board is part of three or more hidden in a row."""
    for name in ("led-heart-555", "room-thermometer", "parking-sensor", "night-light"):
        scene = view2d.BoardScene(_example(name), LOOKUP, side="top", show_off_board=True)
        echo = scene.legend_echo
        assert echo is not None
        hidden = {text for _centre, text, _rotation in echo.hidden()}
        edges: dict[object, list[str]] = {}
        for _anchor, text, alignment, _offset in echo.shown(QTransform.fromScale(zoom, zoom)):
            edges.setdefault(alignment, []).append(text)
        for texts in edges.values():
            assert len(texts) > 1, (name, texts)
            assert set(texts) <= hidden, (name, texts)
    led_heart = view2d.BoardScene(_example("led-heart-555"), LOOKUP, side="top")
    assert led_heart.legend_echo is not None
    assert led_heart.legend_echo.shown(QTransform.fromScale(zoom, zoom)) == []


def test_no_address_is_said_where_a_wire_leaves_the_board(monkeypatch: pytest.MonkeyPatch) -> None:
    """The battery's wires leave room-thermometer over rows 06 and 08, and "07" was left
    standing between them."""
    scene = view2d.BoardScene(_example("room-thermometer"), LOOKUP, side="top", show_off_board=True)
    echo = scene.legend_echo
    assert echo is not None
    rows = {text for _centre, text, rotation in echo.hidden() if rotation}
    assert {"06", "07", "08"} <= rows
    editing = QTransform.fromScale(EDITING_ZOOM, EDITING_ZOOM)
    assert not rows & {text for _a, text, _al, _o in echo.shown(editing)}
    # It is the wires: with none leaving there, the three are said.
    monkeypatch.setattr(view2d.ComponentItem, "_lead_markers", lambda _self: [])
    assert {"06", "07", "08"} <= {text for _a, text, _al, _o in echo.shown(editing)}


def test_a_part_drawn_beside_the_board_gives_its_place_on_it_to_the_others() -> None:
    """The battery's name is under the battery. On room-thermometer it was one name too many
    on the board as well, printed across R2's and on the Nano: it is printed there only where
    it meets no other name and no part."""
    for name in ("room-thermometer", "led-heart-555", "two-led-flasher", "parking-sensor"):
        scene = view2d.BoardScene(_example(name), LOOKUP, side="top", show_off_board=True)
        items = scene.component_items
        for scale in (3.0, 3.3, 3.8, 4.4, 5.2, 6.2, 7.5):
            zoom = QTransform.fromScale(scale, scale)
            plates = {
                comp_id: items[comp_id].reference_rect(zoom.map(where[0]), where[1])
                for comp_id, where in scene.reference_placements(zoom).items()
                if where is not None
            }
            for comp_id in scene.off_board_items.keys() & plates.keys():
                others = [plate for other, plate in plates.items() if other != comp_id]
                met = [plate for plate in others if plate.intersects(plates[comp_id])]
                assert met == [], (name, scale, items[comp_id].comp.ref)


def test_a_name_is_not_printed_on_the_part_beside_it_where_it_has_another_place() -> None:
    """A resistor right over a capacitor: the capacitor's name, over its body, was on the
    resistor, and read as the resistor's."""
    example = _example("ne555-astable")
    r1 = next(c for c in example.components if c.ref == "R1")
    c1 = next(c for c in example.components if c.ref == "C1")
    doc = dataclasses.replace(
        example,
        components=(
            dataclasses.replace(r1, anchor=HoleCoord(6, 6), rotation=0),
            dataclasses.replace(c1, anchor=HoleCoord(7, 7), rotation=0),
        ),
        conductors=(),
        board_notes=(),
    )
    scene = view2d.BoardScene(doc, LOOKUP, side="top")
    zoom = QTransform.fromScale(5.0, 5.0)
    for own, other in ((c1, r1), (r1, c1)):
        item, beside = scene.component_items[own.id], scene.component_items[other.id]
        where = scene.reference_placements(zoom)[own.id]
        assert where is not None
        plate = item.reference_rect(zoom.map(where[0]), where[1])
        body = zoom.mapRect(beside.mapRectToScene(beside._local_body_rect()))
        shared = plate.intersected(body) if plate.intersects(body) else QRectF()
        assert shared.width() * shared.height() <= 0.3 * plate.width() * plate.height(), own.ref


def test_a_relay_is_a_case_with_square_shoulders() -> None:
    from perfboard_studio.ui.bodies import placement_for

    relay = LOOKUP("relay-spdt")
    assert relay is not None
    assert placement_for(relay, 2.54).silhouette == "rect"


def test_references_are_outlined_on_screen_and_plated_on_paper(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    outlined: list[str] = []
    printed: list[str] = []
    real_outlined = view2d.draw_outlined_reference
    real_printed = view2d.draw_printed_reference

    def record_outlined(painter, anchor, reference, value, px, **kwargs):  # type: ignore[no-untyped-def]
        outlined.append(reference)
        real_outlined(painter, anchor, reference, value, px, **kwargs)

    def record_printed(painter, anchor, reference, *args, **kwargs):  # type: ignore[no-untyped-def]
        printed.append(reference)
        real_printed(painter, anchor, reference, *args, **kwargs)

    monkeypatch.setattr(view2d, "draw_outlined_reference", record_outlined)
    monkeypatch.setattr(view2d, "draw_printed_reference", record_printed)
    doc = _example("ne555-astable")
    refs = {c.ref for c in doc.components}

    _on_screen(view2d.BoardScene(doc, LOOKUP, side="top"))
    assert set(outlined) == refs and not printed

    outlined.clear()
    _on_paper(doc, view2d.BoardScene(doc, LOOKUP, side="top"), tmp_path)
    assert set(printed) == refs and not outlined


# ------------------------------------------------------------------ solder and wire, lit
#
# Chosen on 2026-11-11 from rendered candidates, on both faces ("lit ridge"): a run is a
# ridge with a domed joint on every pad, a wire is a tinned round or a sleeve over one. All
# of it is for the eye, so the print keeps the flat copper it always had.


def _with_conductors(name: str, conductors) -> PerfDocument:  # type: ignore[no-untyped-def]
    import dataclasses

    return dataclasses.replace(_example(name), conductors=tuple(conductors))


def _run(cid: str, row: int, **fields):  # type: ignore[no-untyped-def]
    from perfboard_studio.model import HoleCoord, SolderTraceConductor

    path = tuple(HoleCoord(col=c, row=row) for c in range(2, 8))
    return SolderTraceConductor(id=cid, path=path, **fields)


def test_lit_copper_is_for_the_screen_only(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    calls: list[str] = []
    real = view2d.ConductorItem._paint_lit

    def record(item, *args):  # type: ignore[no-untyped-def]
        calls.append(item.conductor.id)
        real(item, *args)

    monkeypatch.setattr(view2d.ConductorItem, "_paint_lit", record)
    doc = _with_conductors("ne555-astable", [_run("a", 1, side="bottom")])

    _on_screen(view2d.BoardScene(doc, LOOKUP, side="bottom"))
    assert calls == ["a"]

    calls.clear()
    _on_screen(view2d.BoardScene(doc, LOOKUP, side="top"))
    assert not calls, "copper on the far face is a band, not a ridge"

    _on_paper(doc, view2d.BoardScene(doc, LOOKUP, side="bottom"), tmp_path)
    assert not calls, "the 1:1 print drew a ridge"


def test_a_runs_width_follows_its_buildup_on_screen(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    widths: dict[str, float] = {}
    real = view2d._stroke_pen
    current: list[str] = []
    real_paint = view2d.ConductorItem._paint_lit

    def paint(item, *args):  # type: ignore[no-untyped-def]
        current[:] = [item.conductor.id]
        real_paint(item, *args)

    def pen(colour, width):  # type: ignore[no-untyped-def]
        if colour == view2d.RUN_SCREEN_COLOUR:
            widths[current[0]] = width
        return real(colour, width)

    monkeypatch.setattr(view2d.ConductorItem, "_paint_lit", paint)
    monkeypatch.setattr(view2d, "_stroke_pen", pen)
    doc = _with_conductors(
        "ne555-astable",
        [
            _run("light", 1, side="bottom", buildup="light"),
            _run("normal", 3, side="bottom", buildup="normal"),
            _run("heavy", 5, side="bottom", buildup="heavy"),
        ],
    )
    _on_screen(view2d.BoardScene(doc, LOOKUP, side="bottom"))
    base = view2d.CONDUCTOR_STYLE["solder-trace"][1]
    assert widths["light"] < widths["normal"] < widths["heavy"]
    assert widths["normal"] == pytest.approx(base)
    assert widths["heavy"] == pytest.approx(base * view2d.RUN_BUILDUP_WIDTH["heavy"])


def test_a_wired_run_shows_its_spine_through_the_solder_on_screen() -> None:
    from perfboard_studio.model import SpineSpec

    plain = _run("p", 1, side="bottom")
    wired = _run(
        "w", 1, side="bottom", kind="solder-trace-wired", spine=SpineSpec(material="tinned-copper", gauge=0.6)
    )
    spine = view2d.SPINE_CORE
    middle = {}
    for name, conductor in (("plain", plain), ("wired", wired)):
        doc = _with_conductors("ne555-astable", [conductor])
        scene = view2d.BoardScene(doc, LOOKUP, side="bottom", show_ratsnest=False, show_rulers=False)
        item = next(i for i in scene.items() if isinstance(i, view2d.ConductorItem))
        pts = item._points()
        rect = scene.sceneRect()
        scale = 20
        image = QImage(round(rect.width() * scale), round(rect.height() * scale), QImage.Format.Format_ARGB32)
        painter = QPainter(image)
        scene.render(painter, QRectF(0, 0, image.width(), image.height()), rect)
        painter.end()
        # halfway between two pads, where only the run itself is under the pixel
        a, b = pts[2], pts[3]
        x = (a.x() + b.x()) / 2 - rect.x()
        y = (a.y() + b.y()) / 2 - rect.y()
        middle[name] = image.pixelColor(round(x * scale), round(y * scale))

    def distance(c) -> int:  # type: ignore[no-untyped-def]
        return abs(c.red() - spine.red()) + abs(c.green() - spine.green()) + abs(c.blue() - spine.blue())

    assert distance(middle["wired"]) < 40
    assert distance(middle["plain"]) > 120


def test_a_sleeve_is_stripped_back_at_both_ends() -> None:
    from PySide6.QtCore import QPointF

    line = [QPointF(0, 0), QPointF(5, 0), QPointF(5, 4)]
    sleeve = view2d._trimmed(line, 0.9)
    assert sleeve[0] == QPointF(0.9, 0)
    assert sleeve[-1] == QPointF(5, 3.1)
    assert view2d._trimmed([QPointF(0, 0), QPointF(1.5, 0)], 0.9) == [], "no sleeve left"


def _paint_at(scene: view2d.BoardScene, px_per_mm: float) -> None:
    rect = scene.sceneRect()
    image = QImage(round(rect.width() * 6), round(rect.height() * 6), QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    painter.scale(px_per_mm / 6, px_per_mm / 6)
    scene.render(painter, QRectF(0, 0, image.width(), image.height()), rect)
    painter.end()


def test_a_modules_art_is_cached_per_zoom_and_stretched_while_the_zoom_moves() -> None:
    """Chosen 2026-11-26: the illustrated art costs a few hundred gradients a part, so a
    module is rasterised once per zoom (``ArtCache``). A new zoom is first served from the
    image already held, stretched, and the scene is asked to paint again once it settles,
    when the second sight of that zoom fills the image afresh."""
    scene = view2d.BoardScene(_example("nano-relay"), LOOKUP, side="top")
    module = next(
        item for item in scene.component_items.values()
        if item.fp.body.archetype == "module-board" and item.art
    )
    cache = module.art_cache
    _paint_at(scene, 6)
    assert cache._image is None, "a scale seen once is painted directly"
    _paint_at(scene, 6)
    held = cache._image
    assert held is not None and not cache.stale
    _paint_at(scene, 6.6)
    assert cache.stale and cache._image is held, "a new zoom is the held image, stretched"
    assert scene.art_refresh.isActive(), "and the scene paints again when the zoom settles"
    _paint_at(scene, 6.6)
    assert cache._image is not held and not cache.stale


def _art_box(ratio: float, cached: bool) -> tuple[float, float, float, float]:
    """Where the Nano's blue board lands, in logical pixels, painted at ``ratio`` device
    pixels to one: the scene rendered into an image of that ratio, as a window is grabbed on
    a 125 % or 200 % screen. Painted twice, so the second is served from ``ArtCache``."""
    scene = view2d.BoardScene(_example("nano-relay"), LOOKUP, side="top", show_rulers=False)
    rect = scene.sceneRect()
    width, height = round(rect.width() * 8), round(rect.height() * 8)
    image = QImage(round(width * ratio), round(height * ratio), QImage.Format.Format_ARGB32)
    image.setDevicePixelRatio(ratio)
    for _ in range(2 if cached else 1):
        image.fill(0)
        painter = QPainter(image)
        scene.render(painter, QRectF(0, 0, width, height), rect)
        painter.end()
    module = next(item for item in scene.component_items.values() if item.art)
    assert (module.art_cache._image is not None) is cached
    blue = QColor(module.board_colour or view2d.BODY_STYLES["module-board"].fill)
    xs, ys = [], []
    for y in range(0, image.height(), 2):
        for x in range(0, image.width(), 2):
            colour = image.pixelColor(x, y)
            if abs(colour.red() - blue.red()) + abs(colour.green() - blue.green()) + abs(colour.blue() - blue.blue()) < 40:
                xs.append(x / ratio)
                ys.append(y / ratio)
    assert xs, "the module's board is drawn"
    return min(xs), min(ys), max(xs), max(ys)


@pytest.mark.parametrize("ratio", [1.25, 2.0])
def test_a_modules_cached_art_lands_where_it_does_on_any_screen(ratio: float) -> None:
    """At a 125 % Windows scale the cached art was drawn a quarter too big and off down to
    the right, half off its board, while the pins stayed in their holes: the ratio was
    applied to a transform that already held it. Measured on the board's own blue."""
    plain = _art_box(1.0, cached=False)
    for cached in (False, True):
        box = _art_box(ratio, cached)
        assert all(abs(a - b) <= 3 for a, b in zip(box, plain, strict=True)), (ratio, cached, box, plain)


def _window_at(window, ratio: float) -> QImage:  # type: ignore[no-untyped-def]
    """The whole window painted at ``ratio`` device pixels to one, as it is on a screen of
    that scale: every widget into one image, each at its place in the window."""
    image = QImage(round(window.width() * ratio), round(window.height() * ratio),
                   QImage.Format.Format_ARGB32)
    image.setDevicePixelRatio(ratio)
    image.fill(0)
    window.render(image)
    return image


@pytest.mark.parametrize("ratio", [1.0, 1.25, 2.0])
def test_a_modules_cached_art_lands_on_its_board_in_the_window(
    ratio: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The board view is not in the window's top-left corner -- the Library and the step
    bar are -- and the window paints every widget into one image at the widget's place.
    The painter's device transform holds that place, and the cached image was drawn there
    over again: the Nano's art left its board, on a 100 % screen as on any other, while the
    test above, painting the scene alone into an image, saw nothing. Painted from the cache,
    the window must be the window painted without it."""
    from perfboard_studio.ui.main import MainWindow

    window = MainWindow(_example("nano-relay"))
    try:
        window.setFixedSize(1600, 1000)
        window.show()
        QApplication.processEvents()
        window.view.fit_board()
        QApplication.processEvents()
        assert window.view.mapTo(window, window.view.rect().topLeft()).x() > 100
        module = next(item for item in window.scene.component_items.values() if item.art)
        for _ in range(3):
            cached = _window_at(window, ratio)
        assert module.art_cache._image is not None
        monkeypatch.setattr(view2d.ArtCache, "paint", lambda *_args: False)
        direct = _window_at(window, ratio)
        region = window.view.viewport()
        corner = region.mapTo(window, region.rect().topLeft())
        x0, y0 = round(corner.x() * ratio), round(corner.y() * ratio)
        x1, y1 = x0 + round(region.width() * ratio), y0 + round(region.height() * ratio)
        differ = total = 0
        for y in range(y0, y1, 2):
            for x in range(x0, x1, 2):
                a, b = cached.pixelColor(x, y), direct.pixelColor(x, y)
                total += 1
                if abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue()) > 90:
                    differ += 1
        assert differ / total < 0.005, (ratio, differ, total)
    finally:
        window._saved_document = window.bus.system_document
        window.close()


def test_a_modules_art_is_never_cached_on_paper(tmp_path: Path) -> None:
    """The 1:1 sheet is vectors as it always was: no raster of a module reaches it."""
    doc = _example("nano-relay")
    scene = view2d.BoardScene(doc, LOOKUP, side="top")
    export_pdf(doc.board, scene, tmp_path / "board.pdf")
    export_pdf(doc.board, scene, tmp_path / "board.pdf")
    assert all(item.art_cache._image is None for item in scene.component_items.values())


def test_every_parts_cached_art_is_whole() -> None:
    """The other drawn parts come out of the same cache as a module: a third of a frame on a
    full board went to painting resistors and chips that had not changed. Nothing a part
    draws reaches the edge of its image, or it would be cut there."""
    kinds: set[str] = set()
    for name in ("nano-relay", "atmega328-relay", "lm317-supply", "led-heart-555"):
        scene = view2d.BoardScene(_example(name), LOOKUP, side="top")
        _paint_at(scene, 6)
        _paint_at(scene, 6)
        for item in scene.component_items.values():
            archetype = item.fp.body.archetype
            if archetype not in view2d.BESPOKE_ARCHETYPES:
                continue
            kinds.add(archetype)
            image = item.art_cache._image
            assert image is not None, (name, item.comp.ref)
            wide, tall = image.width(), image.height()
            border = [(x, y) for x in range(wide) for y in (0, tall - 1)]
            border += [(x, y) for y in range(tall) for x in (0, wide - 1)]
            assert max(image.pixelColor(x, y).alpha() for x, y in border) == 0, (name, item.comp.ref)
    assert len(kinds) >= 9, kinds


def test_a_selected_parts_art_is_not_the_unselected_one() -> None:
    scene = view2d.BoardScene(_example("nano-relay"), LOOKUP, side="top")
    part = next(
        item for item in scene.component_items.values()
        if item.fp.body.archetype == "axial-cylinder"
    )
    _paint_at(scene, 6)
    _paint_at(scene, 6)
    plain = part.art_cache._image
    part.setSelected(True)
    _paint_at(scene, 6)
    assert not part.art_cache.stale, "another look is painted, not stretched from the old one"
    _paint_at(scene, 6)
    assert part.art_cache._image is not plain


def test_a_frame_works_out_the_references_places_a_few_times_not_once_a_part(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = view2d.BoardScene(_example("atmega328-relay"), LOOKUP, side="top")
    asked = []
    real = view2d.BoardScene.reference_placements

    def counted(self: view2d.BoardScene, transform: object) -> object:
        asked.append(1)
        return real(self, transform)  # type: ignore[arg-type]

    monkeypatch.setattr(view2d.BoardScene, "reference_placements", counted)
    _paint_at(scene, 6)
    assert 0 < len(asked) <= 6


def test_net_flags_keep_clear_of_references_and_nearby_duplicates() -> None:
    """Net flags on the solder side must never collide with component references (such as
    GND printing over R3) and must not repeat the same net name right beside itself."""
    import math

    doc = _example("ne555-astable")
    scene = view2d.BoardScene(doc, LOOKUP, side="bottom", show_net_names=True)
    assert scene.net_name_layer is not None
    transform = QTransform.fromScale(14.0, 14.0)
    ref_places = scene.reference_placements(transform)
    ref_rects = [
        item.reference_rect(transform.map(placement[0]), placement[1])
        for item in scene.component_items.values()
        if item.show_reference
        and item.isVisible()
        and (placement := ref_places.get(item.comp.id)) is not None
    ]
    placed = scene.net_name_layer.placed(transform)
    assert placed, "expected at least one net flag on the solder side"
    for run, box in placed:
        assert not any(box.intersects(r) for r in ref_rects), (
            f"net flag {run.text!r} collided with a component reference"
        )
    by_net: dict[str, list[tuple[float, float]]] = {}
    for run, box in placed:
        c = box.center()
        by_net.setdefault(run.net_id, []).append((c.x(), c.y()))
    for net_id, centres in by_net.items():
        for i, (x0, y0) in enumerate(centres):
            for x1, y1 in centres[i + 1 :]:
                dist = math.hypot(x1 - x0, y1 - y0)
                assert dist >= view2d.NET_NAME_SAME_NET_GAP_PX - 1e-6, (net_id, dist)
