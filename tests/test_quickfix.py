"""Unit tests for deterministic DRC/LVS/ERC quick fixes and net.swapPins."""

from __future__ import annotations

from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    AddConductorPayload,
    AddNetPayload,
    AddPartPayload,
    NewSolderTraceConductor,
    NewWireConductor,
    PlaceComponentPayload,
    SwapPinsPayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import DocumentMeta, HoleCoord, NetNode
from perfboard_studio.quickfix import suggest_quick_fixes

LOOKUP = footprint_lookup()


def _make_bus():
    doc = create_empty_document(DocumentMeta(name="QF", created="2026-01-01", modified="2026-01-01"))
    return CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))


def test_reinforce_trace_and_insulate_wire_quick_fixes() -> None:
    bus = _make_bus()
    bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewSolderTraceConductor(
                path=(HoleCoord(1, 1), HoleCoord(1, 2), HoleCoord(1, 3), HoleCoord(1, 4))
            )
        ),
    )
    trace_id = bus.document.conductors[0].id
    fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="drc", rule="solder-trace-too-long", conductor_ids=(trace_id,)
    )
    assert len(fixes) == 1
    assert fixes[0].label_key == "Reinforce with Wire Spine"
    res = bus.dispatch(fixes[0].command_type, fixes[0].payload)
    assert res.ok
    assert bus.document.conductors[0].kind == "solder-trace-wired"

    bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewWireConductor(path=(HoleCoord(2, 2), HoleCoord(5, 2)), kind="bare-wire")
        ),
    )
    wire_id = bus.document.conductors[-1].id
    wfixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="drc", rule="conductor-crossing", conductor_ids=(wire_id,)
    )
    assert len(wfixes) == 1
    assert wfixes[0].label_key == "Convert to Insulated Wire"
    wres = bus.dispatch(wfixes[0].command_type, wfixes[0].payload)
    assert wres.ok
    assert bus.document.conductors[-1].kind == "insulated-wire"


def test_erc_and_lvs_quick_fixes_and_swap_pins() -> None:
    bus = _make_bus()
    # Floating conductor
    bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewWireConductor(path=(HoleCoord(1, 1), HoleCoord(3, 1)), kind="insulated-wire")
        ),
    )
    cid = bus.document.conductors[0].id
    lvs_fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="lvs", rule="floating-conductor", conductor_ids=(cid,)
    )
    assert lvs_fixes and lvs_fixes[0].label_key == "Delete Floating Copper"
    assert bus.dispatch(lvs_fixes[0].command_type, lvs_fixes[0].payload).ok
    assert not bus.document.conductors

    # Polarity reversed on LED -> net.swapPins
    bus.dispatch("part.add", AddPartPayload(ref="D1", footprint_id="led-5mm", value="Red", pin_names=(("1", "A"), ("2", "K"))))
    bus.dispatch("net.add", AddNetPayload(name="GND", net_class="ground", nodes=(NetNode("D1", "1"),)))
    bus.dispatch("net.add", AddNetPayload(name="+5V", net_class="power", nodes=(NetNode("D1", "2"),)))
    pol_fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="erc", rule="polarity-reversed", refs=("D1",)
    )
    assert pol_fixes and pol_fixes[0].command_type == "net.swapPins"
    assert isinstance(pol_fixes[0].payload, SwapPinsPayload)
    assert bus.dispatch(pol_fixes[0].command_type, pol_fixes[0].payload).ok
    gnd = next(n for n in bus.document.nets if n.name == "GND")
    v5 = next(n for n in bus.document.nets if n.name == "+5V")
    assert gnd.nodes == (NetNode("D1", "2"),)
    assert v5.nodes == (NetNode("D1", "1"),)

    # Single-pin net deletion
    bus.dispatch("net.add", AddNetPayload(name="DANGLING", nodes=(NetNode("D1", "1"),)))
    dangling_id = bus.document.nets[-1].id
    sn_fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="erc", rule="single-pin-net", net_id=dangling_id
    )
    assert sn_fixes and bus.dispatch(sn_fixes[0].command_type, sn_fixes[0].payload).ok
    assert all(n.id != dangling_id for n in bus.document.nets)

    # Unconnected placed component removal
    bus.dispatch(
        "component.place",
        PlaceComponentPayload(ref="R9", footprint_id="r-axial-4", value="10k", anchor=HoleCoord(4, 4)),
    )
    un_fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="erc", rule="part-unconnected", refs=("R9",)
    )
    assert un_fixes and bus.dispatch(un_fixes[0].command_type, un_fixes[0].payload).ok
    assert all(c.ref != "R9" for c in bus.document.components)


def test_wire_too_thick_quick_fix() -> None:
    bus = _make_bus()
    bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewWireConductor(
                path=(HoleCoord(1, 1), HoleCoord(4, 1)),
                kind="insulated-wire",
                gauge_awg=12,
            )
        ),
    )
    wid = bus.document.conductors[0].id
    fixes = suggest_quick_fixes(
        bus.document, LOOKUP, group="drc", rule="wire-too-thick-for-hole", conductor_ids=(wid,)
    )
    assert fixes and fixes[0].label_key == "Fit Wire to Hole Size"
    assert bus.dispatch(fixes[0].command_type, fixes[0].payload).ok
    cond = bus.document.conductors[0]
    assert cond.gauge_awg is not None and cond.gauge_awg > 12
