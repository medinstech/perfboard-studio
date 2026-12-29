"""The window as 0.36 draws it: what stands where, and what each part of it says.

``tests/test_theme.py`` has the colours; this has the places and the words that go with them.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from perfboard_studio.commands import create_starter_document
from perfboard_studio.model import DocumentMeta, PerfDocument
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui import inspector, theme, viewsch, workflow
from perfboard_studio.ui.main import MainWindow

EXAMPLES = pathlib.Path(__file__).resolve().parent.parent / "examples"
STAMP = "2026-01-01T00:00:00.000Z"


def settle() -> None:
    for _ in range(30):
        QApplication.processEvents()


def _example(name: str) -> PerfDocument:
    return parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> Iterator[object]:
    """Opens a window on a document, and closes it."""
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    monkeypatch.setattr(MainWindow, "_create_3d_widget", lambda self: QWidget())
    monkeypatch.setattr(MainWindow, "_offer_to_save", lambda self, *a, **k: True)
    windows: list[MainWindow] = []

    def make(document: PerfDocument, width: int = 1600, height: int = 1000) -> MainWindow:
        window = MainWindow(document)
        windows.append(window)
        window.resize(width, height)
        window.show()
        settle()
        return window

    yield make
    for window in windows:
        window.close()
        window.deleteLater()


def _blank() -> PerfDocument:
    return create_starter_document(DocumentMeta(name="t", created=STAMP, modified=STAMP))


# -- the words on an empty board -----------------------------------------------------------------


def _board_on_screen(window: MainWindow) -> QRect:
    from perfboard_studio.ui.view2d import _outline_rect

    return window.view.mapFromScene(_outline_rect(window.bus.document.board)).boundingRect()


def test_the_words_on_an_empty_board_stand_off_its_holes(opened) -> None:
    """They were a box in the middle of the board, over the holes they ask for a part in."""
    window = opened(_blank())
    hint = window.view.empty_hint
    window.view.scale(0.5, 0.5)
    window.view._place_empty_hint()
    settle()
    assert not hint.isHidden()
    assert not hint.geometry().intersects(_board_on_screen(window))
    assert window.view.viewport().rect().contains(hint.geometry())
    assert not hint.property("over"), "beside the board they are plain words"


def test_the_words_on_an_empty_board_are_never_cut(opened) -> None:
    """Beside the board they had the height of another width, and the last line was gone."""
    window = opened(_blank(), 1280, 720)
    hint = window.view.empty_hint
    for factor in (1.0, 0.8, 0.8, 0.8):
        window.view.scale(factor, factor)
        window.view._place_empty_hint()
        assert hint.height() >= hint.heightForWidth(hint.width())


def test_the_words_keep_their_box_where_the_board_fills_the_view(opened) -> None:
    window = opened(_blank())
    window.view.scale(6, 6)
    window.view._place_empty_hint()
    hint = window.view.empty_hint
    assert hint.property("over") and window.view.viewport().rect().contains(hint.geometry())


# -- what is in front ----------------------------------------------------------------------------


def test_what_is_in_front_is_asked_again_after_the_panels_are_laid_out(opened, monkeypatch) -> None:
    """While Qt lays its docks out the 3D panel behind the board reads as beside it, and a
    start had Split 2D + 3D lit over the board alone."""
    window = opened(_example("nano-relay"))
    asked: list[str] = []
    monkeypatch.setattr(window, "_sync_split_2d_3d_action", lambda: asked.append("split"))
    monkeypatch.setattr(window, "_refresh_workflow", lambda: asked.append("step"))
    window._on_3d_visibility_changed(False)
    del asked[:]
    settle()
    assert asked[-2:] == ["split", "step"]


# -- the keys at the bottom ----------------------------------------------------------------------


def test_the_status_bar_says_the_keys_that_work_now(opened) -> None:
    window = opened(_example("nano-relay"))
    window.dock_board.raise_()
    settle()
    window.scene.clearSelection()
    window._refresh_keys()
    looking = window.label_keys.text()
    window.scene.select_components([window.bus.document.components[0].id])
    window._refresh_keys()
    picked = window.label_keys.text()
    assert picked != looking
    for action in (window.act_rotate_cw, window.act_mirror, window.act_edit_delete):
        assert f"<b>{action.shortcut().toString()}</b>" in picked
    # A key that is changed is said changed: the line reads it off the action.
    window.act_mirror.setShortcut("Ctrl+Shift+Y")
    window._refresh_keys()
    assert "Ctrl+Shift+Y" in window.label_keys.text()


def test_a_heading_in_capitals_is_in_the_languages_own(monkeypatch) -> None:
    from perfboard_studio.ui import i18n

    monkeypatch.setattr(i18n, "_language", "tr")
    assert [i18n.capitals(word) for word in ("Git", "ışık", "Paneller")] == ["GİT", "IŞIK", "PANELLER"]
    monkeypatch.setattr(i18n, "_language", "en")
    assert i18n.capitals("Edit") == "EDIT"


# -- the steps ----------------------------------------------------------------------------------


def test_no_dash_between_the_steps_touches_the_pill(opened) -> None:
    bar = opened(_example("ne555-astable")).workflow_bar
    pill = bar.pill_rect
    assert not pill.isEmpty()
    for connector in bar._connectors:
        start, end = connector.dash()
        assert 0 <= start < end <= connector.width()
        left, right = connector.x() + start, connector.x() + end
        assert right <= pill.left() - 4 or left >= pill.right() + 4, (left, right, pill)


def test_the_step_bar_drops_the_dashes_before_the_names(opened) -> None:
    bar = opened(_example("nano-relay")).workflow_bar
    order = workflow.FIT_MODES
    assert order.index("names") < order.index("current") < order.index("tiny")
    needs = {}
    for mode in order:
        bar._write_labels(mode)
        needs[mode] = bar.layout().sizeHint().width()
    assert needs["names"] < needs["compact"]
    bar.setFixedWidth(needs["names"])
    bar._fit()
    assert bar._mode == "names"


# -- Properties ----------------------------------------------------------------------------------


def test_the_three_columns_cards_start_on_one_line(opened) -> None:
    """Properties has no tabs over it, and its card began level with the others' tabs."""
    window = opened(_example("ne555-astable"))
    for width in (1600, 1280):
        window.resize(width, 900)
        settle()
        tops = {
            dock.widget().mapTo(window, QPoint(0, 0)).y()
            for dock in (window.dock_library, window.dock_board, window.dock_properties)
        }
        assert len(tops) == 1, tops
    assert window.properties.caption.label.text() == "Properties"


@pytest.mark.parametrize("height", [1000, 720])
def test_a_chips_pins_are_whole_where_there_is_room_and_never_push_delete_away(opened, height) -> None:
    window = opened(_example("ne555-astable"), 1280, height)
    chip = next(c for c in window.bus.document.components if c.ref == "U1")
    window.scene.select_components([chip.id])
    settle()
    table = window.inspector.shown.pinout.table
    scroller = window.properties.scroller
    assert scroller.verticalScrollBar().maximum() == 0, "the whole editor is in the panel"
    if height == 1000:
        assert table.verticalScrollBar().maximum() == 0
    assert table.LEAST_ROWS <= table.asked <= table.WANTED_ROWS


def test_the_pin_list_comes_to_rest_at_every_height(opened, monkeypatch) -> None:
    """Between 750 and 860 px the list grew and shrank for as long as the chip was selected,
    each answer read before the last one had reached the panel's layout, and at some of those
    heights the turns nested until the stack ran out and took the application down."""
    from perfboard_studio.ui.partfields import PinTable

    turns: list[int] = []
    fit = PinTable.fit_the_panel
    monkeypatch.setattr(PinTable, "fit_the_panel", lambda self: (turns.append(self.asked), fit(self))[1])
    window = opened(_example("ne555-astable"), 1536, 700)
    window.setMinimumSize(0, 0)
    window._bom_select_refs(["U1"])
    asked = []
    for height in range(700, 960, 10):
        turns.clear()
        window.resize(1536, height)
        settle()
        table = window.inspector.shown.pinout.table
        asked.append(table.asked)
        assert len(turns) < 60, f"{len(turns)} turns to settle at {height} px"
        turns.clear()
        for _ in range(30):
            QApplication.processEvents()
        assert not turns, f"still turning at {height} px"
        assert table.height() == table.sizeHint().height()
    assert asked == sorted(asked), "a taller window never shows fewer pins"


def test_a_package_is_not_named_twice() -> None:
    assert inspector._package_id("dip-8", "DIP-8") == "DIP-8"
    assert inspector._package_id("to92", "TO-92") == "TO-92"
    assert inspector._package_id("r-axial-10", "Axial, 10 mm").replace("\u200b", "") == "r-axial-10"


def test_a_main_button_with_nothing_to_do_does_not_keep_the_accent(opened) -> None:
    opened(_example("ne555-astable"))
    button = QPushButton("Run")
    theme.variant(button, "primary")
    button.resize(120, 34)
    accent = QColor(theme.ACTIVE.accent)
    assert button.grab().toImage().pixelColor(12, 17) == accent
    button.setEnabled(False)
    assert button.grab().toImage().pixelColor(12, 17) != accent


# -- tools and the sheet -------------------------------------------------------------------------


def test_a_pins_name_in_a_body_is_the_sheets_ink_on_the_body(opened) -> None:
    view = opened(_example("ne555-astable")).schematic_view
    said = {view.item.drawing.labels[index].text for index in view.item._in_bodies()}
    assert {"TRIG", "OUT", "RESET", "VCC", "GND"} <= said
    assert "8" not in said, "a pin's number stands beside its lead, outside"


def test_pin_text_gets_smaller_before_it_goes() -> None:
    """A sheet fitted into a 1280 px window had chips that were empty boxes."""
    full = viewsch.PIN_PX
    assert viewsch.pin_text_px(9.0, full) == full
    sizes = [viewsch.pin_text_px(zoom / 10, full) for zoom in range(90, 5, -1)]
    assert sizes == sorted(sizes, reverse=True) and sizes[-1] == 0
    assert {size for size in sizes if size} == set(range(viewsch.EDGE_NAME_PX, full + 1))


@pytest.mark.parametrize("name", ["arduino-io-shield", "parking-sensor", "atmega328-relay", "nano-relay"])
def test_no_value_is_printed_on_another_part(name: str) -> None:
    """Zoomed out, "330" stood across a 1k's own box, and was read as its value."""
    from PySide6.QtGui import QPolygonF, QTransform

    from perfboard_studio.footprints import footprint_lookup
    from perfboard_studio.schematic import build_schematic
    from perfboard_studio.ui.scenetext import label_plate_rect

    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    drawing = build_schematic(_example(name), footprint_lookup())
    for zoom in (1.8, 2.0, 2.3, 2.7, 3.7):
        transform = QTransform.fromScale(zoom, zoom)
        sizes = viewsch.label_sizes(transform)
        boxes = [
            transform.mapRect(outline.boundingRect())
            for path in viewsch.body_lines(drawing) if path[0] == path[-1]
            if viewsch._is_body(outline := QPolygonF([QPointF(p.x, p.y) for p in path]))
        ]
        for index, (device, alignment) in viewsch.SheetItem(drawing).places(transform).items():
            label = drawing.labels[index]
            if label.kind != "value":
                continue
            text = label_plate_rect(device, label.text, sizes["value"], alignment).adjusted(3, 1, -3, -1)
            home = transform.map(QPointF(label.at.x, label.at.y))
            assert not [b for b in boxes if b.intersects(text) and not b.contains(home)], (label.text, zoom)


def test_a_new_sheet_opens_at_its_own_size(opened) -> None:
    window = opened(_blank())
    assert round(window.schematic_view.zoom_percent()) == 100


# -- commands that did nothing -------------------------------------------------------------------


def test_a_label_added_with_the_board_out_of_view_lands_on_the_board(opened) -> None:
    window = opened(_example("nano-relay"))
    at = window._nearest_on_board(QPointF(-500, 9999))
    assert window.add_board_label("5 V", at).ok
    inside = QPointF(3, 4)
    assert window._nearest_on_board(inside) == inside


def test_the_line_about_a_wire_goes_when_a_net_is_picked(opened) -> None:
    window = opened(_example("nano-relay"))
    window._wire_said = "Wire: GND"
    window.statusBar().showMessage(window._wire_said)
    window._putting_board_selection_down = True
    window._on_selection_nets_changed([])
    window._putting_board_selection_down = False
    assert window.statusBar().currentMessage() == ""


# -- the other windows ---------------------------------------------------------------------------


def test_the_two_planners_keep_their_pictures_when_they_grey(opened) -> None:
    """On a new board the header said "Auto-Place" and "Auto-Wire" in words, and pushed the
    steps aside: the pictures were the buttons' own, and an action that changes takes a
    button's picture back to the action's."""
    window = opened(_blank())
    for action, button in (
        (window.act_quick_autoplace, window.header.autoplace_button),
        (window.act_quick_autoroute, window.header.autoroute_button),
    ):
        for on in (True, False):
            action.setEnabled(on)
            assert not button.icon().isNull()


def test_an_empty_guide_offers_no_next_step(opened) -> None:
    window = opened(_blank())
    window.dock_guide.raise_()
    settle()
    assert window.guide_overview.isVisible() and not window.guide_tools.isVisible()
    window = opened(_example("nano-relay"))
    window.dock_guide.raise_()
    settle()
    window._show_guide_overview()
    assert window.guide_tools.isVisible()


def test_every_dialogs_answers_stand_in_the_platforms_order() -> None:
    from PySide6.QtWidgets import QDialogButtonBox, QPushButton

    from perfboard_studio.ui.forms import answers

    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    use, cancel = QPushButton("Use"), QPushButton("Cancel")
    ours = answers(use, cancel)
    asked = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    for box in (ours, asked):
        box.resize(400, 40)
        box.layout().activate()
    ok = asked.button(QDialogButtonBox.StandardButton.Ok)
    no = asked.button(QDialogButtonBox.StandardButton.Cancel)
    assert (use.x() < cancel.x()) == (ok.x() < no.x())


def test_the_case_opens_on_its_first_hole() -> None:
    from perfboard_studio.footprints import footprint_lookup
    from perfboard_studio.ui.drilltemplate import DrillTemplateDialog

    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    dialog = DrillTemplateDialog(_example("ne555-astable"), footprint_lookup(), "en", None)
    assert dialog.enclosure.holes
    assert dialog.hole.isEnabled() and dialog.diameter.value() == dialog.enclosure.holes[0].diameter


def test_picking_a_net_does_not_widen_properties(opened) -> None:
    """A net's face said in the menu's own words was wider than the panel, so the panel grew
    and the board beside it moved each time a net was picked after a part."""
    from PySide6.QtGui import QFontDatabase

    window = opened(_example("nano-relay"))
    if not QFontDatabase.families():
        pytest.skip("no fonts to measure the words with")
    window._bom_select_refs([window.bus.document.components[0].ref])
    settle()
    wide = window.properties.scroller.width()
    for net in window.bus.document.nets[:3]:
        window.scene.clearSelection()
        window._select_net(net.id)
        settle()
        assert window.properties.scroller.minimumWidth() <= wide


def test_a_low_window_keeps_its_tools_when_problems_open(opened) -> None:
    """At 720 px the drawer's taller height came off Measure, the last tool beside the board."""
    window = opened(_example("ne555-astable"), 1280, 720)
    window.set_problems_open(True)
    settle()
    assert window.dock_drc.height() <= window.LAYOUT_DRC_LEAST + 2
    window.resize(1280, 900)
    window._give_the_drawer_its_height(slid=True)
    settle()
    assert window.dock_drc.height() >= window.LAYOUT_DRC_HEIGHT - 2


def test_a_wire_on_a_net_with_a_long_name_keeps_the_panel_its_width(opened) -> None:
    from dataclasses import replace

    document = _example("ne555-astable")
    wire = next(c for c in document.conductors if c.net_id)
    name = "SENSOR_INPUT_FILTERED_AND_BUFFERED"
    document = replace(
        document, nets=tuple(replace(n, name=name) if n.id == wire.net_id else n for n in document.nets)
    )
    window = opened(document, 1280, 720)
    before = window.properties.scroller.width()
    window._bom_select_conductors((wire.id,))
    settle()
    shown = window.inspector.shown
    assert isinstance(shown, inspector._ConductorEditor)
    if QFontDatabase.families():
        assert window.properties.scroller.width() == before
    # It may break after an underscore, and is copied without what lets it.
    shown.net.setSelection(0, len(shown.net.text()))
    shown.net._copy()
    assert QApplication.clipboard().text() == name
