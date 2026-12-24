"""Unit tests for board analytics and design-health scoring."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest

from perfboard_studio import persist
from perfboard_studio.analytics import analytics_to_markdown, analyze_board
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    AddConductorPayload,
    AddNetPayload,
    NewSolderTraceConductor,
    NewWireConductor,
    PlaceComponentPayload,
    SetHeightLimitPayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import DocumentMeta, HoleCoord, NetNode
from perfboard_studio.system import board_document, board_ids

LOOKUP = footprint_lookup()


def _make_bus():
    doc = create_empty_document(DocumentMeta(name="Test", created="2026-01-01", modified="2026-01-01"))
    return CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))


def test_analyze_board_utilization_conductors_and_electrical() -> None:
    bus = _make_bus()
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(ref="R1", footprint_id="r-axial-4", value="10k", anchor=HoleCoord(2, 2)),
    )
    bus.dispatch(
        "net.add",
        AddNetPayload(
            name="VCC",
            net_class="power",
            current_a=2.0,
            nodes=(NetNode("R1", "1"),),
        ),
    )
    net_id = bus.document.nets[0].id
    bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewSolderTraceConductor(
                path=(HoleCoord(2, 2), HoleCoord(2, 3), HoleCoord(2, 4), HoleCoord(2, 5)),
                net_id=net_id,
            )
        ),
    )
    bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewWireConductor(
                path=(HoleCoord(2, 5), HoleCoord(6, 5)),
                kind="insulated-wire",
                net_id=net_id,
                gauge_awg=26,
            )
        ),
    )
    res = bus.dispatch("height-limit.set", SetHeightLimitPayload(height_limit_mm=1.0))
    assert res.ok

    stats = analyze_board(bus.document, LOOKUP)
    assert stats.placed_parts == 1
    assert stats.occupied_holes > 0
    assert 0.0 < stats.utilization_pct <= 100.0
    assert stats.height_exceeded is True
    assert stats.tallest_ref == "R1"
    assert stats.total_solder_mm > 0
    assert stats.total_wire_mm > 0
    assert {b.kind for b in stats.breakdown} == {"solder-trace", "insulated-wire"}
    assert len(stats.electrical_rows) == 1
    vcc_row = stats.electrical_rows[0]
    assert vcc_row.net_name == "VCC"
    assert vcc_row.resistance_mohm > 0
    assert vcc_row.voltage_drop_mv > 0
    assert vcc_row.power_loss_mw > 0
    assert 0 <= stats.health_score <= 100

    md = analytics_to_markdown(stats, "Test")
    assert "# Test — Design Summary" in md
    assert "VCC" in md
    assert "Health Score" in md


@pytest.mark.parametrize("which", [0, 1])
def test_one_board_of_two_is_not_marked_down_for_the_parts_on_the_other(which: int) -> None:
    path = Path(__file__).parents[1] / "examples" / "relay-and-supply.perf"
    system = persist.parse_document_or_throw(path.read_text(encoding="utf-8"))
    board = board_document(system, board_ids(system)[which])

    seen = analyze_board(board, LOOKUP, system=system)
    assert (seen.erc_errors, seen.erc_warnings) == (0, 0)
    assert (seen.lvs_opens, seen.lvs_shorts) == (0, 0)
    assert seen.health_score >= 85
    # What the board's own view answers, which is why the system is asked.
    assert analyze_board(board, LOOKUP).erc_warnings > 0


def test_the_summary_shows_every_net_and_lets_the_page_scroll() -> None:
    from PySide6.QtWidgets import QApplication

    from perfboard_studio.ui.analyticsdialog import AnalyticsPanel

    app = QApplication.instance() or QApplication(["perfboard-studio-tests"])
    path = Path(__file__).parents[1] / "examples" / "nano-relay.perf"
    panel = AnalyticsPanel(LOOKUP, on_select_net=lambda _net: None, on_status=lambda _text: None)
    panel.resize(800, 480)
    panel.show()
    panel.refresh(persist.parse_document_or_throw(path.read_text(encoding="utf-8")))
    app.processEvents()
    assert panel.elec_table.rowCount() == 12
    for table in (panel.elec_table, panel.breakdown_table):
        assert table.verticalScrollBar().maximum() == 0
    assert panel.scroller.verticalScrollBar().maximum() > 0
    panel.hide()
