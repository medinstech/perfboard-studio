"""One spelling of a value wherever the window shows one (``ui/valuestyle.py``). What becomes
of each value is ``tests/test_valueform.py``."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
from collections.abc import Iterator

import pytest
from PySide6.QtWidgets import QApplication

from perfboard_studio.footprints import footprint_lookup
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
