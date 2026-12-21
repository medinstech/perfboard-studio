"""Unit tests for board analytics and design-health scoring."""

from __future__ import annotations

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
