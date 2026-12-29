"""One spelling of a value wherever the window shows one (``ui/valuestyle.py``). What becomes
of each value is ``tests/test_valueform.py``."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from perfboard_studio.commands import UpdateComponentPayload, create_empty_document
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import ComponentInstance, DocumentMeta, HoleCoord
from perfboard_studio.persist import parse_document_or_throw, serialize_document
from perfboard_studio.ui import i18n, valuestyle
from perfboard_studio.ui.main import MainWindow
from perfboard_studio.ui.view3d import _world_body

EXAMPLES = pathlib.Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def window() -> Iterator[MainWindow]:
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    i18n.set_language("en")
    document = parse_document_or_throw((EXAMPLES / "ne555-astable.perf").read_text(encoding="utf-8"))
    shown = MainWindow(document)
    shown.resize(1366, 768)
    shown.show()
    yield shown
    valuestyle.set_value_style("as-written")
    shown.hide()
    shown.deleteLater()


def _sheet_values(window: MainWindow) -> set[str]:
    window.show_schematic()
    QApplication.processEvents()
    return {symbol.value for symbol in window.schematic_view.item.drawing.symbols}


def _listed_values(window: MainWindow) -> set[str]:
    window.dock_part_list.show()
    window.dock_part_list.raise_()
    QApplication.processEvents()
    return {word for row in window.part_list.rows() for word in row}


def test_every_place_a_value_is_shown_says_it_in_the_letter_code(window) -> None:
    saved = serialize_document(window.bus.system_document)
    window.act_values.setChecked(True)
    window.on_bom_summary()
    assert "10k" in _sheet_values(window) and "0.01uF" in _listed_values(window)

    window.act_value_style["letter"].trigger()
    assert window.act_value_style["letter"].isChecked()
    assert not window.act_value_style["as-written"].isChecked()
    ids = {c.ref: c.id for c in window.bus.document.components}
    assert {"10K", "100K", "330R", "10n", "10u", "NE555"} <= _sheet_values(window)
    assert window.scene.component_items[ids["R3"]].shown_value() == "330R"
    assert "330R" in window.scene.component_items[ids["R3"]].toolTip()
    assert "10n" in _listed_values(window)
    bom = window._bom_dialog.bom_table
    assert {"10n", "330R"} <= {bom.item(row, 1).text() for row in range(bom.rowCount())}
    assert "330R" in {line.value for line in window.current_guide().bom}

    # What was typed is what is edited, saved and undone.
    window.scene.select_components([ids["R3"]])
    QApplication.processEvents()
    assert window.inspector.shown.value.text() == "330"
    assert serialize_document(window.bus.system_document) == saved and not window.bus.can_undo()

    window.act_value_style["as-written"].trigger()
    assert "10k" in _sheet_values(window) and "0.01uF" in _listed_values(window)
    window._bom_dialog.close()


def test_the_choice_is_there_at_the_next_start(window) -> None:
    window.act_value_style["letter"].trigger()
    window._save_session()
    valuestyle.set_value_style("as-written")
    again = MainWindow(window.bus.system_document)
    again._restore_session()
    assert again.act_value_style["letter"].isChecked() and valuestyle.value_style() == "letter"
    again.deleteLater()


def test_a_document_shown_as_typed_is_the_same_document(window) -> None:
    lookup = footprint_lookup()
    assert valuestyle.as_shown(window.bus.document, lookup) is window.bus.document
    assert valuestyle.set_value_style("no such style") == "as-written"


def test_a_part_is_painted_the_same_and_only_its_print_changes() -> None:
    """The bands are the resistance, however it is spelt; a potentiometer carries its value on
    its cover, so there it changes with the board's own labels."""
    document = parse_document_or_throw((EXAMPLES / "lm317-supply.perf").read_text(encoding="utf-8"))
    lookup = footprint_lookup()

    def built() -> list[tuple[object, str]]:
        bodies = []
        for part in document.components:
            body = _world_body(lookup, part, document.board)
            if body is not None:
                bodies.append((body.bands, body.marking))
        return bodies

    typed = built()
    try:
        valuestyle.set_value_style("letter")
        letters = built()
    finally:
        valuestyle.set_value_style("as-written")
    assert [bands for bands, _ in typed] == [bands for bands, _ in letters]
    assert any(bands for bands, _ in typed)
    assert "5k" in {marking for _, marking in typed} and "5K" in {marking for _, marking in letters}


def _four_k_seven(window: MainWindow) -> None:
    """R1 is made a 4.7k, typed as 4.7k."""
    r1 = next(c for c in window.bus.document.components if c.ref == "R1")
    assert window.bus.dispatch("component.update", UpdateComponentPayload(id=r1.id, value="4.7k")).ok
    QApplication.processEvents()


@pytest.mark.parametrize("typed", ["4.7k", "4K7", "4k7"])
@pytest.mark.parametrize("style", ["as-written", "letter"])
def test_a_value_is_found_however_it_is_typed(window, style: str, typed: str) -> None:
    """The list showed 4K7 and found nothing for the 4.7k its own user had typed."""
    _four_k_seven(window)
    window.act_value_style[style].trigger()

    window.dock_part_list.show()
    window.dock_part_list.raise_()
    QApplication.processEvents()
    window.part_list.filter.setText(typed)
    tree = window.part_list.tree
    rows = [tree.topLevelItem(index) for index in range(tree.topLevelItemCount())]
    assert [row.text(0) for row in rows if not row.isHidden()] == ["R1"]

    window.on_bom_summary()
    QApplication.processEvents()
    summary = window._bom_dialog
    assert summary is not None
    summary.search.setText(typed)
    table = summary.bom_table
    found = [table.item(row, 0).data(0x0100) for row in range(table.rowCount()) if not table.isRowHidden(row)]
    assert [tuple(refs) for refs in found] == [("R1",)]

    entry = next(e for e in window._palette_entries() if e.kind == "part" and e.label.startswith("R1 "))
    assert typed.casefold() in f"{entry.label} {entry.also}".casefold()


def test_an_open_simulation_changes_its_words_and_goes_on_running(window) -> None:
    _four_k_seven(window)
    window.on_simulate()
    QApplication.processEvents()
    panel = window._simulation_window
    running = panel.simulation
    assert running is not None

    def listed() -> dict[str, str]:
        table = panel.part_table
        return {table.item(row, 0).text(): table.item(row, 1).text() for row in range(table.rowCount())}

    assert listed()["R1"] == "4.7k"
    window.act_value_style["letter"].trigger()
    QApplication.processEvents()
    assert listed()["R1"] == "4K7"
    assert panel.simulation is running  # the same run, not one begun again
    window.act_value_style["as-written"].trigger()
    assert listed()["R1"] == "4.7k"


def test_the_drawer_and_what_is_to_buy_say_values_as_the_list_does() -> None:
    from perfboard_studio.stock import StockItem
    from perfboard_studio.ui.stockpanel import by_reference, compared, on_hand, to_buy_csv

    document = parse_document_or_throw((EXAMPLES / "ne555-astable.perf").read_text(encoding="utf-8"))
    from dataclasses import replace

    document = replace(document, components=tuple(
        replace(c, value="4.7k") if c.ref == "R1" else c for c in document.components))
    lookup = footprint_lookup()
    report = compared(document, lookup, (StockItem("330"),))
    assert report is not None
    assert "4.7k" in to_buy_csv(report.lines, lookup)
    try:
        valuestyle.set_value_style("letter")
        assert "4K7" in to_buy_csv(report.lines, lookup) and "4.7k" not in to_buy_csv(report.lines, lookup)
        assert on_hand(("R1",), by_reference(report), str).missing == 1
    finally:
        valuestyle.set_value_style("as-written")


def test_a_part_off_the_board_is_named_as_the_rest_are() -> None:
    from dataclasses import replace

    from perfboard_studio.ui import offboard

    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    lookup = footprint_lookup()
    pot = ComponentInstance(id="rv", ref="RV1", value="4.7k", footprint_id="wire-3",
                            anchor=HoleCoord(5, 0), symbol="potentiometer")
    document = replace(create_empty_document(DocumentMeta(name="pot", created="", modified="")), components=(pot,))
    try:
        valuestyle.set_value_style("letter")
        (item,) = offboard.things_for(document, lookup, lambda *_: QColor("red"), {}, QRectF(0, 0, 60, 40))
    finally:
        valuestyle.set_value_style("as-written")
    said = " ".join(offboard.tag_lines(item.comp, item._body.width()))
    assert said.split() == ["RV1", "4K7"] == item.toolTip().split()
