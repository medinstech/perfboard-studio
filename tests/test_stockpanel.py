"""Parts on Hand (``ui/stockpanel.py``): the list somebody keeps, and the word it puts beside
each part of the bill of materials. What the list is READ as is ``tests/test_stock.py``."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.stock import StockItem
from perfboard_studio.ui import i18n, stockpanel
from perfboard_studio.ui.bomsummary import TABS, BomSummaryDialog
from perfboard_studio.ui.stockpanel import (
    by_reference,
    compared,
    load_stock,
    on_hand,
    read_text,
    store_stock,
    together,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
ON_HAND = 4


def _example(name: str):
    return parse_document_or_throw((ROOT / "examples" / f"{name}.perf").read_text(encoding="utf-8"))


@pytest.fixture
def settings(tmp_path: pathlib.Path) -> QSettings:
    return QSettings(str(tmp_path / "stock.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def dialog(settings: QSettings) -> Iterator[BomSummaryDialog]:
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    i18n.set_language("en")
    said: list[str] = []
    window = BomSummaryDialog(
        None, footprint_lookup(),
        on_select_refs=lambda _refs: None, on_select_conductors=lambda _ids: None,
        on_straighten=lambda _ids: 0, on_export_csv=lambda kind, text: said.append(f"{kind}\n{text}"),
        on_status=said.append, settings=lambda: settings,
    )
    window.said = said
    window.refresh(_example("ne555-astable"))
    yield window
    window.deleteLater()


def _beside(dialog: BomSummaryDialog) -> dict[str, str]:
    table = dialog.bom_table
    return {table.item(row, 3).text(): table.item(row, ON_HAND).text() for row in range(table.rowCount())}


def test_the_list_is_kept_and_an_empty_one_leaves_nothing(settings: QSettings) -> None:
    items = (StockItem("10k", "", 5, "green box"), StockItem("NE555", "DIP-8", 1))
    store_stock(settings, items)
    assert load_stock(settings) == items
    store_stock(settings, (StockItem("", "", 3),))
    assert load_stock(settings) == () and not settings.contains(stockpanel.STOCK_KEY)


def test_with_nothing_on_the_list_the_bill_of_materials_is_as_it_was(dialog) -> None:
    assert dialog.bom_table.isColumnHidden(ON_HAND)
    assert dialog.btn_copy_missing.isHidden()
    assert "buy" not in dialog.summary_label.text()


def test_pasted_rows_say_beside_each_part_whether_it_is_there(dialog) -> None:
    dialog.stock_panel.add_text("Qty\tValue\tPackage\n1\tNE555\tDIP-8\n10\t10k\t\n1\t330\t\n")
    beside = _beside(dialog)
    assert not dialog.bom_table.isColumnHidden(ON_HAND)
    assert beside["U1"] == "yes" and beside["R1"].startswith("yes") and beside["R2"] == "none"
    assert "5 parts to buy" in dialog.summary_label.text()
    dialog._on_copy_missing()
    bought = QApplication.clipboard().text()
    assert "R2" in bought and "NE555" not in bought


def test_what_to_buy_is_for_every_board_and_says_so(dialog) -> None:
    """One drawer for the whole design: a part given to the first board is not there twice."""
    from perfboard_studio.system import board_document

    system = _example("relay-and-supply")
    dialog.refresh(board_document(system), system)
    dialog.stock_panel.add_text("Qty,Value\n1,NE555\n")
    needed = dialog._report.missing
    assert needed > dialog.bom_table.rowCount()
    assert f"{needed} parts to buy for all the boards" in dialog.summary_label.text()


def test_pasting_the_same_part_again_adds_to_its_row(dialog) -> None:
    panel = dialog.stock_panel
    panel.add_text("Qty,Value\n10,10k\n")
    panel.add_text("Qty,Value\n5,10k\n2,1k\n")
    assert [(item.value, item.quantity) for item in panel.items] == [("10k", 15), ("1k", 2)]
    panel.undo()
    assert [(item.value, item.quantity) for item in panel.items] == [("10k", 10)]


def test_the_row_at_the_foot_is_the_next_part(dialog, settings: QSettings) -> None:
    panel = dialog.stock_panel
    assert panel.table.rowCount() == 1
    panel.table.item(0, 1).setText("NE555")
    assert load_stock(settings) == (StockItem("NE555", "", 1),)
    assert panel.table.rowCount() == 2 and panel.table.item(0, 0).text() == "1"
    panel.table.item(0, 0).setText("many")
    assert panel.table.item(0, 0).text() == "1" and not panel.problems.isHidden()
    panel.table.item(0, 0).setText("7")
    assert panel.items == (StockItem("NE555", "", 7),) and panel.problems.isHidden()


def test_a_package_nobody_knows_is_said_with_the_row_it_is_in(dialog) -> None:
    panel = dialog.stock_panel
    panel.add_text("Qty,Value\n10,10k\n")
    panel.table.item(1, 1).setText("NE555")
    panel.table.item(1, 2).setText("a big one")
    assert "Row 2" in panel.problems.text() and "a big one" in panel.problems.text()


def test_a_built_design_leaves_the_list_and_comes_back_with_undo(dialog) -> None:
    panel = dialog.stock_panel
    panel.add_text("Qty,Value,Package\n1,NE555,DIP-8\n10,10k,\n")
    before = panel.items
    assert panel.build_button.isEnabled()
    panel.take_out()
    assert [item.quantity for item in panel.items] == [0, 9]
    assert _beside(dialog)["U1"] == "none"
    panel.undo()
    assert panel.items == before and _beside(dialog)["U1"] == "yes"


def test_removing_a_row_removes_that_row(dialog) -> None:
    panel = dialog.stock_panel
    panel.add_text("Qty,Value\n1,10k\n2,1k\n3,330\n")
    panel.table.selectRow(1)
    assert panel.remove_button.isEnabled()
    panel.remove_selected()
    assert [item.value for item in panel.items] == ["10k", "330"]


def test_one_value_on_two_spans_is_given_out_once() -> None:
    """The report counts every 10k together; the bill of materials has a row for each span."""
    from dataclasses import replace

    document = _example("ne555-astable")
    parts = tuple(replace(c, value="10k") if c.ref in ("R2", "R3") else c for c in document.components)
    report = compared(replace(document, components=parts), footprint_lookup(), (StockItem("10k", "", 2),))
    assert report is not None
    where = by_reference(report)
    assert [where[ref] is not None for ref in ("R1", "R2", "R3")] == [True, True, False]
    assert on_hand(("R2", "R3"), where).missing == 1


def test_putting_together_keeps_a_part_with_another_note_apart() -> None:
    drawer = (StockItem("10k", "", 5, "green box"),)
    assert together(drawer, (StockItem("10k", "", 1, "red box"),)) == (*drawer, StockItem("10k", "", 1, "red box"))


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1254"])
def test_a_file_excel_wrote_is_read_whatever_it_is_written_in(tmp_path: pathlib.Path, encoding: str) -> None:
    path = tmp_path / "liste.csv"
    path.write_bytes("Adet;Değer\n2;Kırmızı LED\n".encode(encoding))
    assert "Kırmızı LED" in read_text(path)


def test_each_tab_is_asked_for_by_its_name(dialog) -> None:
    for name in TABS:
        dialog.open_tab(name)
        assert dialog.tabs.currentIndex() == TABS.index(name)
    dialog.open_tab("stock")
    assert dialog.tabs.currentWidget() is dialog.stock_panel and dialog.search.isHidden()


def test_the_tabs_stay_put_and_close_is_beside_each_tabs_buttons(dialog) -> None:
    dialog.resize(900, 620)
    dialog.show()
    tops, rows = set(), set()
    for name in TABS:
        dialog.open_tab(name)
        QApplication.processEvents()
        tops.add(dialog.tabs.mapTo(dialog, dialog.tabs.rect().topLeft()).y())
        rows.add(dialog.button_rows.currentIndex())
        close = dialog.btn_close.geometry()
        assert dialog.button_rows.geometry().center().y() == pytest.approx(close.center().y(), abs=2)
        assert dialog.button_rows.geometry().right() < close.left()
    assert len(tops) == 1 and rows == {0, 1, 2, 3}


def test_a_wires_colour_is_said_as_the_guide_says_it(dialog, monkeypatch) -> None:
    from perfboard_studio.ui import bomsummary

    monkeypatch.setattr(bomsummary, "language", lambda: "tr")
    dialog.refresh(_example("ne555-astable"))
    said = {dialog.wire_table.item(row, 5).text() for row in range(dialog.wire_table.rowCount())}
    assert "kalaylı bakır" in said and not said & {"tinned copper", "red", "yellow"}
