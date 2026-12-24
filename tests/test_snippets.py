"""Unit tests for reusable circuit snippets and snippet.insert."""

from __future__ import annotations

from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.erc import run_erc
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import DocumentMeta
from perfboard_studio.snippets import (
    BUILTIN_SNIPPETS,
    extract_snippet,
    plan_insert_snippet,
    snippet_from_json,
    snippet_to_json,
)

LOOKUP = footprint_lookup()


def _make_bus():
    doc = create_empty_document(DocumentMeta(name="Snip", created="2026-01-01", modified="2026-01-01"))
    return CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))


def test_all_builtin_snippets_have_valid_footprints_and_zero_erc_errors() -> None:
    for snippet in BUILTIN_SNIPPETS:
        for part in snippet.parts:
            assert LOOKUP(part.footprint_id) is not None, (snippet.id, part.footprint_id)
        bus = _make_bus()
        payload = plan_insert_snippet(bus.document, snippet)
        result = bus.dispatch("snippet.insert", payload)
        assert result.ok, (snippet.id, result.message)
        errors = [f for f in run_erc(bus.document, LOOKUP) if f.severity == "error"]
        assert errors == [], (snippet.id, errors)


def test_the_relay_block_carries_a_relay_somebody_can_buy() -> None:
    """It used to place ``relay-spdt``, a grid of no particular relay with unnamed pins: the
    blue SRD in every kit does not go into those holes. Its two coil legs are the driven ones."""
    block = next(s for s in BUILTIN_SNIPPETS if s.id == "npn-relay-driver")
    relay = next(part for part in block.parts if part.local_ref == "K1")
    assert relay.footprint_id == "relay-srd"
    names = dict(relay.pin_names)
    wired = [pin for net in block.nets for ref, pin in net.nodes if ref == "K1"]
    assert sorted(wired) == sorted(pin for pin, name in names.items() if name == "COIL")


def test_inserting_snippet_twice_renumbers_refs_merges_rails_and_undoes_in_one_step() -> None:
    snippet = next(s for s in BUILTIN_SNIPPETS if s.id == "reg-7805")
    bus = _make_bus()
    r1 = bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, snippet))
    assert r1.ok
    assert len(bus.document.parts) == 4
    gnd_before = next(n for n in bus.document.nets if n.name == "GND")

    r2 = bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, snippet))
    assert r2.ok
    assert len(bus.document.parts) == 8
    refs = {p.ref for p in bus.document.parts}
    assert len(refs) == 8
    gnd_after = next(n for n in bus.document.nets if n.name == "GND")
    assert len(gnd_after.nodes) == len(gnd_before.nodes) * 2

    # One undo removes the entire second block.
    bus.undo()
    assert len(bus.document.parts) == 4


def test_snippet_json_round_trip_and_extract() -> None:
    snippet = next(s for s in BUILTIN_SNIPPETS if s.id == "led-indicator")
    raw = snippet_to_json(snippet)
    restored = snippet_from_json(raw)
    assert restored == snippet

    bus = _make_bus()
    bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, snippet))
    extracted = extract_snippet(
        bus.document,
        ["R1", "D1"],
        name="My LED",
        summary="Test",
        tags=("Indicator", " 5v ", "indicator"),
    )
    assert len(extracted.parts) == 2
    assert any(n.name == "LED_A" for n in extracted.nets)
    assert extracted.user is True
    assert extracted.tags == ("indicator", "5v")
    assert snippet_from_json(snippet_to_json(extracted)) == extracted
