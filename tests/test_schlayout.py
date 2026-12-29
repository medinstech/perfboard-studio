"""Tests for P6 schematic auto-layout (src/perfboard_studio/schlayout.py), the
``sheet.arrange`` command, and the schematic scoreboard ceilings."""

from __future__ import annotations

import dataclasses
import importlib.util
import itertools
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from perfboard_studio import persist
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    ArrangeSheetPayload,
    MoveSymbolsPayload,
    command_scope,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import DocumentMeta, PerfDocument, Point2, SheetNote, SymbolPlacement
from perfboard_studio.schematic import (
    _net_name_box,
    _part_label_box,
    build_schematic,
    snap_to_grid,
)
from perfboard_studio.schlayout import arrange_sheet, arranged, printed_names
from perfboard_studio.snippets import BUILTIN_SNIPPETS, plan_insert_snippet

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = ROOT / "examples"
EXAMPLES = sorted(EXAMPLES_DIR.glob("*.perf"))
REGISTRY = footprint_lookup()
TOOL = ROOT / "tools" / "schematic_scoreboard.py"


def _load(path: Path) -> PerfDocument:
    result = persist.deserialize_document(path.read_text(encoding="utf-8"))
    assert result.ok, result.message
    return result.document


def _tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("schematic_scoreboard", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("schematic_scoreboard", module)
    spec.loader.exec_module(module)
    return module


#: Per example, the most each scoreboard column may be. ``ov`` stays 0 everywhere; the rest
#: are pinned to today's P6 numbers and move down with any layout improvement.
#:
#: Three moved UP, on purpose, when the chips started being drawn by what their pins do
#: (``PinSpec.role``) and the column loop kept room for a rail's label: the NE555 drawn as
#: its function puts CTRL and DIS where the R2/C1 line and OUT pass, so ne555-astable
#: crosses 4 where it crossed 3, and atmega328-relay's +5V and 1N4148 no longer touch,
#: which costs it one bend (47) and 40 mm of wire (1360). The totals went the other way:
#: crossings 12 -> 11, bends 179 -> 176, area 4139 -> 4032.
#:
#: And one when lm317-supply's diode was turned the right way round, which is another circuit:
#: it crosses 3 where it crossed 2, with 26 bends for 31 and 587 mm of wire for 648.
CEILINGS: dict[str, dict[str, float]] = {
    "arduino-io-shield": {"names": 4, "cross": 0, "bends": 19, "length": 405.0, "area": 330.0, "ov": 0},
    "atmega328-relay": {"names": 13, "cross": 4, "bends": 47, "length": 1365.0, "area": 990.0, "ov": 0},
    "lm317-supply": {"names": 2, "cross": 3, "bends": 26, "length": 590.0, "area": 290.0, "ov": 0},
    "lpb1-booster": {"names": 2, "cross": 1, "bends": 16, "length": 360.0, "area": 295.0, "ov": 0},
    "nano-relay": {"names": 3, "cross": 1, "bends": 17, "length": 400.0, "area": 770.0, "ov": 0},
    "ne555-astable": {"names": 0, "cross": 4, "bends": 16, "length": 335.0, "area": 245.0, "ov": 0},
    "relay-and-supply": {"names": 4, "cross": 1, "bends": 34, "length": 650.0, "area": 1260.0, "ov": 0},
}


@pytest.fixture(scope="module")
def scoreboard_rows() -> dict[str, dict[str, Any]]:
    tool = _tool()
    found = tool.score()
    return {Path(row["file"]).stem: row for row in found}


@pytest.mark.parametrize("board", sorted(CEILINGS))
def test_schematic_scoreboard_does_no_worse_than_its_ceiling(
    scoreboard_rows: dict[str, dict[str, Any]], board: str
) -> None:
    row = scoreboard_rows[board]
    over = {
        column: f"{row[column]} > {ceiling}"
        for column, ceiling in CEILINGS[board].items()
        if row[column] > ceiling
    }
    assert not over, f"{board}: {over} (see {TOOL.name})"


def test_every_scoreboard_ceiling_names_a_real_column() -> None:
    columns = set(_tool().COLUMNS)
    assert {c for ceiling in CEILINGS.values() for c in ceiling} <= columns


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_arrange_sheet_is_deterministic_and_snapped_to_grid(path: Path) -> None:
    """Running ``arrange_sheet`` twice produces identical grid-snapped placements and wires."""
    doc = _load(path)
    first = arrange_sheet(doc, REGISTRY)
    second = arrange_sheet(doc, REGISTRY)
    assert first == second
    for placement in first.placements:
        assert snap_to_grid(placement.at) == placement.at


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_arranged_sheet_has_no_overlapping_symbols_or_labels(path: Path) -> None:
    """No two symbols overlap, no two non-pin labels overlap, and no ref/value hits a body."""
    drawing = build_schematic(arranged(_load(path), REGISTRY), REGISTRY)
    for idx, first in enumerate(drawing.symbols):
        for second in drawing.symbols[idx + 1 :]:
            overlap = (
                first.at.x < second.at.x + second.width - 1e-9
                and second.at.x < first.at.x + first.width - 1e-9
                and first.at.y < second.at.y + second.height - 1e-9
                and second.at.y < first.at.y + first.height - 1e-9
            )
            assert not overlap, f"{path.stem}: {first.ref} overlaps {second.ref}"

    texts = []
    for label in drawing.labels:
        if label.kind == "pin":
            continue
        box = _net_name_box(label) if label.kind in ("net", "rail") else _part_label_box(label)
        assert box is not None
        texts.append((box, label))
    for idx, (box, label) in enumerate(texts):
        for other_box, other_label in texts[idx + 1 :]:
            overlap = (
                box[0] < other_box[2]
                and other_box[0] < box[2]
                and box[1] < other_box[3]
                and other_box[1] < box[3]
            )
            assert not overlap, (
                f"{path.stem}: {label.kind} {label.text} overlaps "
                f"{other_label.kind} {other_label.text}"
            )
        if label.kind in ("ref", "value"):
            for sym in drawing.symbols:
                hits_body = (
                    sym.at.x < box[2]
                    and box[0] < sym.at.x + sym.width
                    and sym.at.y < box[3]
                    and box[1] < sym.at.y + sym.height
                )
                assert not hits_body, (
                    f"{path.stem}: {label.kind} {label.text} overlaps body of {sym.ref}"
                )


def test_atmega328_relay_j4_runs_straight_and_c3_c4_clear() -> None:
    """On atmega328-relay, J4 aligns straight with U1's PB1..PB5 pins, C3/C4 labels stay
    clear of each other, and printed net names stay at 13."""
    doc = _load(EXAMPLES_DIR / "atmega328-relay.perf")
    after = build_schematic(arranged(doc, REGISTRY), REGISTRY)
    assert printed_names(after) <= 13

    for net in ("PB1", "PB2", "PB3", "PB4", "PB5"):
        wires = [w for w in after.wires if w.net_name == net]
        assert len(wires) == 1, f"{net} should be a single direct wire"
        path = wires[0].path
        assert all(abs(pt.y - path[0].y) < 1e-6 for pt in path), (
            f"{net} should run straight horizontally to J4, got {path}"
        )


def test_ne555_astable_j1_on_left_edge_and_zero_printed_net_names() -> None:
    """On ne555-astable, J1 sits on the left edge facing inward beside the circuit rather
    than floating alone at top-left, and every signal net is wired with zero printed names."""
    doc = _load(EXAMPLES_DIR / "ne555-astable.perf")
    after = build_schematic(arranged(doc, REGISTRY), REGISTRY)
    assert printed_names(after) == 0

    j1 = next(s for s in after.symbols if s.ref == "J1")
    u1 = next(s for s in after.symbols if s.ref == "U1")
    r1 = next(s for s in after.symbols if s.ref == "R1")
    assert all(pin.side == "right" for pin in j1.pins)
    assert j1.at.x == min(s.at.x for s in after.symbols)
    assert r1.at.y <= j1.at.y <= u1.at.y + u1.height


def test_sheet_arrange_command_whole_sheet_and_undo() -> None:
    """``sheet.arrange`` is a design command that populates editable placements, wires and
    ports in one undo step, preserves notes and nets, and round-trips cleanly on undo."""
    assert command_scope("sheet.arrange") == "design"
    note = SheetNote(
        id="note-1", kind="text", at=Point2(x=10.16, y=10.16), to=Point2(x=10.16, y=10.16), text="Keep"
    )
    doc = dataclasses.replace(_load(EXAMPLES_DIR / "ne555-astable.perf"), sheet_notes=(note,))
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )

    result = bus.dispatch("sheet.arrange", ArrangeSheetPayload())
    assert result.ok, result.message
    assert result.description == "Arrange the sheet"
    assert bus.document.sheet
    assert bus.document.sheet_wires
    assert bus.document.sheet_ports
    assert bus.document.nets == doc.nets
    assert bus.document.sheet_notes == (note,)

    undone = bus.undo()
    assert undone is not None
    assert bus.document == doc


def test_sheet_arrange_command_subset_keeps_unselected_symbols() -> None:
    """Arranging a selected subset of symbols on a hand-drawn sheet leaves every unselected
    symbol where it was and undoes in one step."""
    doc = _load(EXAMPLES_DIR / "ne555-astable.perf")
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    assert bus.dispatch("sheet.arrange", ArrangeSheetPayload()).ok
    # Move R1 and R2 far out of place while leaving U1, R3, LED1, J1, C1, C2 fixed.
    ids = {c.ref: c.id for c in doc.components}
    scrambled = (
        SymbolPlacement(id=ids["R1"], at=Point2(x=254.0, y=254.0)),
        SymbolPlacement(id=ids["R2"], at=Point2(x=304.8, y=254.0)),
    )
    assert bus.dispatch("symbol.move", MoveSymbolsPayload(placements=scrambled)).ok
    before_subset = bus.document
    unselected_ids = {cid for ref, cid in ids.items() if ref not in {"R1", "R2"}}
    before_unselected = {p.id: p for p in before_subset.sheet if p.id in unselected_ids}

    res = bus.dispatch("sheet.arrange", ArrangeSheetPayload(refs=("R1", "R2")))
    assert res.ok, res.message
    assert res.description == "Arrange 2 symbols on the sheet"
    after_unselected = {p.id: p for p in bus.document.sheet if p.id in unselected_ids}
    assert after_unselected == before_unselected
    assert bus.document.nets == doc.nets

    assert bus.undo() is not None
    assert bus.document == before_subset


def test_sheet_arrange_command_refuses_empty_sheet_or_unknown_ref() -> None:
    doc = _load(EXAMPLES_DIR / "ne555-astable.perf")
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    bad = bus.dispatch("sheet.arrange", ArrangeSheetPayload(refs=("NO_SUCH_PART",)))
    assert not bad.ok and bad.code == "unknown-ref"

    empty = PerfDocument(
        meta=DocumentMeta(name="empty", created="", modified=""),
        board=doc.board,
        components=(),
        nets=(),
    )
    empty_bus = CommandBus(
        empty, create_standard_registry(), CommandContext(next_id=create_document_id_generator(empty))
    )
    nothing = empty_bus.dispatch("sheet.arrange", ArrangeSheetPayload())
    assert not nothing.ok and nothing.code == "nothing-to-do"


def test_arranging_a_net_with_a_blank_name_leaves_a_file_that_opens() -> None:
    """A port says its net's name, and the loader refuses one that says nothing: a netlist
    with an unnamed supply, arranged and saved, was a file that would not open again."""
    doc = _load(EXAMPLES_DIR / "ne555-astable.perf")
    supply = next(net for net in doc.nets if net.net_class == "power")
    blank = dataclasses.replace(supply, name="")
    doc = dataclasses.replace(doc, nets=tuple(blank if net is supply else net for net in doc.nets))
    after = arranged(doc, REGISTRY)
    assert after.sheet_ports, "the ground's ports are still there"
    assert all(port.name for port in after.sheet_ports)
    assert persist.deserialize_document(persist.serialize_document(after)).ok


def test_parts_nothing_joins_yet_make_a_block_that_stays_as_it_grows() -> None:
    """36 parts added from the Library went in one row across the top and one column down the
    side, and the sheet had to be shown at 17%. They are laid in rows, and in the order they
    were added: by name, every part added moved the ones already there."""
    from perfboard_studio.commands import AddPartPayload, create_starter_document

    blank = create_starter_document(DocumentMeta(name="blank", created="", modified=""))
    bus = CommandBus(
        blank,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(blank)),
    )
    kinds = ("r-axial-4", "dip-28", "led-5mm", "hdr-1x6", "to92", "wire-2")
    before: dict[str, Point2] = {}
    moved = 0
    for number in range(36):
        payload = AddPartPayload(ref=f"X{40 - number}", footprint_id=kinds[number % len(kinds)])
        assert bus.dispatch("part.add", payload).ok
        drawing = build_schematic(bus.document, footprint_lookup())
        now = {symbol.ref: symbol.at for symbol in drawing.symbols}
        moved += any(now[ref] != at for ref, at in before.items())
        before = now
    assert 1.0 <= drawing.width / drawing.height <= 2.5
    # Only where the rows had to get wider.
    assert moved <= 4
    boxes = [(s.at.x, s.at.y, s.at.x + s.width, s.at.y + s.height) for s in drawing.symbols]
    assert not any(
        a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
        for i, a in enumerate(boxes)
        for b in boxes[:i]
    )


def test_a_sheet_of_many_chips_is_in_rows_and_not_one_strip() -> None:
    """Six chips from a KiCad schematic were laid side by side, a sheet so wide that nothing
    on it could be read when it was fitted into the window. Two chips stay beside each other."""
    from perfboard_studio.commands import (
        AddPartPayload,
        ImportNetlistPayload,
        create_starter_document,
    )
    from perfboard_studio.model import Net, NetNode

    def shape(chips: int) -> tuple[float, list[tuple[float, float, float, float]]]:
        doc = create_starter_document(DocumentMeta(name="t", created="", modified=""))
        bus = CommandBus(
            doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
        )
        nets = []
        for n in range(1, chips + 1):
            assert bus.dispatch("part.add", AddPartPayload(ref=f"U{n}", footprint_id="dip-14")).ok
            for k in range(1, 5):
                ref = f"R{n}{k}"
                assert bus.dispatch("part.add", AddPartPayload(ref=ref, footprint_id="r-axial-4")).ok
                pins = (NetNode(f"U{n}", str(k * 3)), NetNode(ref, "1"))
                nets.append(Net(id=f"n{n}{k}", name=f"S{n}{k}", nodes=pins))
        assert bus.dispatch("netlist.import", ImportNetlistPayload(nets=tuple(nets))).ok
        drawing = build_schematic(arranged(bus.document, REGISTRY), REGISTRY)
        boxes = [(s.at.x, s.at.y, s.at.x + s.width, s.at.y + s.height) for s in drawing.symbols]
        return drawing.width / drawing.height, boxes

    strip, _ = shape(2)
    rows, boxes = shape(6)
    assert strip > 1.0 and 0.6 < rows < 2.4, (strip, rows)
    assert not any(
        a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
        for i, a in enumerate(boxes)
        for b in boxes[:i]
    )


def test_a_wire_nobody_could_follow_is_a_name() -> None:
    """A bus connector and four chips from a KiCad schematic had lines a metre long between
    them, and finding those took 15 seconds with the window standing still."""
    from perfboard_studio.commands import (
        AddPartPayload,
        ImportNetlistPayload,
        create_starter_document,
    )
    from perfboard_studio.model import Net, NetNode
    from perfboard_studio.schlayout import LONGEST_WIRE_MM

    doc = create_starter_document(DocumentMeta(name="t", created="", modified=""))
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    assert bus.dispatch("part.add", AddPartPayload(ref="J1", footprint_id="hdr-2x40")).ok
    nets = []
    for n in range(1, 5):
        assert bus.dispatch("part.add", AddPartPayload(ref=f"U{n}", footprint_id="dip-40")).ok
        for k in range(1, 20):
            pins = (NetNode("J1", str((n - 1) * 20 + k)), NetNode(f"U{n}", str(k)))
            nets.append(Net(id=f"n{n}-{k}", name=f"S{n}_{k}", nodes=pins))
    assert bus.dispatch("netlist.import", ImportNetlistPayload(nets=tuple(nets))).ok
    placed = arranged(bus.document, REGISTRY)
    lengths = [
        sum(abs(q.x - p.x) + abs(q.y - p.y) for p, q in itertools.pairwise(wire.path))
        for wire in placed.sheet_wires
    ]
    assert max(lengths, default=0.0) <= LONGEST_WIRE_MM
    wired = {frozenset((wire.a, wire.b)) for wire in placed.sheet_wires}
    drawing = build_schematic(placed, REGISTRY)
    named = {label.text for label in drawing.labels if label.kind == "net"}
    unwired = [net.name for net in nets if frozenset(net.nodes) not in wired]
    assert unwired and set(unwired) <= named


def test_bus_connectors_stand_beside_each_other() -> None:
    """Three connectors taller than any chip were stacked down the sheet's edge, and the
    sheet was twice as tall as it was wide."""
    from perfboard_studio.commands import (
        AddPartPayload,
        ImportNetlistPayload,
        create_starter_document,
    )
    from perfboard_studio.model import Net, NetNode

    doc = create_starter_document(DocumentMeta(name="t", created="", modified=""))
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    sizes = {"J1": "hdr-2x31", "J2": "hdr-2x25", "J3": "hdr-2x20"}
    for ref, footprint in {**sizes, "U1": "dip-20", "U2": "dip-20", "U3": "dip-20"}.items():
        assert bus.dispatch("part.add", AddPartPayload(ref=ref, footprint_id=footprint)).ok
    nets = tuple(
        Net(id=f"n{k}", name=f"S{k}", nodes=tuple(NetNode(ref, str(k)) for ref in (*sizes, "U1")))
        for k in range(1, 10)
    )
    assert bus.dispatch("netlist.import", ImportNetlistPayload(nets=nets)).ok
    symbols = {
        symbol.ref: symbol
        for symbol in build_schematic(arranged(bus.document, REGISTRY), REGISTRY).symbols
    }
    tall = sorted((symbols[ref] for ref in sizes), key=lambda symbol: symbol.at.x)
    for left, right in itertools.pairwise(tall):
        assert left.at.x + left.width < right.at.x, (left.ref, right.ref)


@pytest.mark.parametrize("ref", ["C1", "U1", "R1"])
def test_a_deleted_part_a_net_still_names_is_kept_no_place(ref: str) -> None:
    """Delete a part from the board, arrange, save: the file opened with a warning about a
    symbol nothing in it has, and the phantom's wires ran across the sheet to its edge."""
    from perfboard_studio.commands import DeleteComponentPayload

    doc = _load(EXAMPLES_DIR / "ne555-astable.perf")
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    (gone,) = (part for part in doc.components if part.ref == ref)
    assert bus.dispatch("component.delete", DeleteComponentPayload(id=gone.id)).ok
    assert bus.dispatch("sheet.arrange", ArrangeSheetPayload()).ok
    arranged_doc = bus.document
    assert {place.id for place in arranged_doc.sheet} == {part.id for part in arranged_doc.components}

    text = persist.serialize_document(arranged_doc)
    again = persist.deserialize_document(text)
    assert again.ok and not again.warnings
    assert persist.serialize_document(again.document) == text

    drawing = build_schematic(arranged_doc, REGISTRY)
    assert ref in {symbol.ref for symbol in drawing.symbols}  # still drawn: a net asks for it
    ends = {end.component_ref for wire in arranged_doc.sheet_wires for end in (wire.a, wire.b)}
    ends |= {link.pin.component_ref for port in arranged_doc.sheet_ports for link in port.links}
    assert ref not in ends
    assert all(port.links for port in arranged_doc.sheet_ports)


def test_the_wires_are_laid_round_the_glyphs_where_they_are_drawn() -> None:
    """A supply under a ground on a connector goes out past it. The layout had it at the
    ground's own place: wires were laid through where it is really drawn, and Arrange, which
    keeps the layout's glyphs, put the two on top of each other."""
    doc = _load(EXAMPLES_DIR / "room-thermometer.perf")
    arrangement = arrange_sheet(doc, REGISTRY)
    drawn = {rail.at: rail.net_name for rail in build_schematic(doc, REGISTRY).rails}
    assert {port.at: port.name for port in arrangement.ports} == drawn
    assert len(drawn) == len(arrangement.ports)


@pytest.mark.parametrize("name", ["+9V", "9V_IN", "BATTERY_IN"])
def test_two_supply_names_between_neighbours_are_read_apart(name: str) -> None:
    """The jack and the diode it feeds say the supply's name towards each other."""
    document = create_empty_document(DocumentMeta(name="t", created="", modified=""))
    bus = CommandBus(document, create_standard_registry(), CommandContext(create_document_id_generator(document)))
    block = next(one for one in BUILTIN_SNIPPETS if one.id == "guitar-booster")
    block = dataclasses.replace(block, nets=tuple(
        dataclasses.replace(net, name=name, merge_by_name=False) if net.name == "9V_IN" else net for net in block.nets))
    assert bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, block)).ok
    drawing = build_schematic(bus.document, REGISTRY)
    boxes = [_net_name_box(label) for label in drawing.labels if label.kind == "rail"]
    assert len(boxes) >= 6
    for a, b in itertools.combinations(boxes, 2):
        assert min(a[2], b[2]) <= max(a[0], b[0]) or min(a[3], b[3]) <= max(a[1], b[1])
