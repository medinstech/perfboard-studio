"""Tests for the placement optimiser (src/perfboard_studio/placer.py).

Four things have to hold, and they are what this file is organised around:

1. DETERMINISM (PLAN.md Sec 6.3, non-negotiable). Same document, same seed, same
   placement. Without it a user cannot tell an improvement from noise, and the whole
   golden-fixture approach the rest of this engine rests on stops working here.

2. THE RESULT IS LEGAL. Everything the annealer proposes is on the board, no two pins
   share a hole, and no courtyards overlap -- checked against DRC itself rather than
   against the placer's own opinion of what those words mean, because a placer that
   agrees only with itself is how you ship a layout that will not build.

3. THE DELTA ARITHMETIC IS EXACT. The annealer evaluates moves incrementally, which is
   what makes it affordable; an error there is invisible (it just produces a slightly
   wrong answer, quietly, forever). test_local_delta_matches_a_full_recompute is the
   guard, and it is the load-bearing test in this file.

4. IT ACTUALLY HELPS. The point of the module is fewer insulated wires, so the last
   section routes real fixtures before and after and compares. This is PLAN.md Sec 6.3's
   whole justification made into an assertion.

Most tests here run a deliberately tiny anneal (few iterations, one restart), because
they are testing behaviour rather than quality. The three that measure quality say so
and pay for the full default run.
"""

from __future__ import annotations

import dataclasses
import math
import random
from itertools import pairwise
from pathlib import Path

import pytest

from perfboard_studio import persist
from perfboard_studio.autoroute import plan_autoroute
from perfboard_studio.boardfamily import (
    STANDARD_PRESETS,
    board_from_preset,
    preset_edge_connectors,
    preset_mounting_holes,
)
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    ComponentPlacement,
    MoveComponentsPayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.connectivity import FootprintLookup
from perfboard_studio.drc import (
    DEFAULT_DRC_OPTIONS,
    DrcViolation,
    _check_heat_proximity,
    _check_mounting_hole_clearance,
    run_drc,
)
from perfboard_studio.footprints import footprint_lookup, standard_footprints
from perfboard_studio.geometry import (
    FLYING_LEAD_LANE_MM,
    all_pin_holes,
    convex_polygons_overlap,
    flying_lead_routes,
    is_inside_board,
)
from perfboard_studio.model import (
    HEAT_SOURCE_ARCHETYPES,
    Board,
    BodyArchetype,
    BodySpec,
    ComponentInstance,
    DocumentMeta,
    Footprint,
    FootprintPin,
    HoleCoord,
    MountingHole,
    Net,
    NetClass,
    NetNode,
    PerfDocument,
    Point2,
    SchematicPart,
    TrackCut,
)
from perfboard_studio.occupancy import placed_body_box
from perfboard_studio.placer import (
    DEFAULT_PLACEMENT_OPTIONS,
    PHYSICAL_WARNING_RULES,
    WIRE_OVER,
    PlacementCost,
    PlacementOptions,
    PlacementWeights,
    _adjacency,
    _anneal,
    _build_cost,
    _build_nets,
    _build_parts,
    _build_strips,
    _conflicts_on_strip,
    _dead_hole_keys,
    _global_counts,
    _global_delta,
    _initial_state,
    _make_scorer,
    _propose,
    _settle_edges,
    _settle_rotations,
    arrange_design,
    arrange_document,
    describe,
    design_entries,
    place_design,
    placement_inputs,
    plan_placement,
    recommended_board,
    suggest_boards,
    summarize_changes,
)
from perfboard_studio.router import DEFAULT_ROUTER_COSTS
from perfboard_studio.snippets import BUILTIN_SNIPPETS, plan_insert_snippet
from perfboard_studio.striproute import plan_stripboard

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "tools" / "diffcheck" / "golden"


def golden_document(name: str) -> PerfDocument:
    """A golden fixture as it sits on disk. Used here as a realistic board, not as a
    differential reference -- nothing in this file compares against frozen output."""
    result = persist.deserialize_document((GOLDEN_DIR / f"{name}.perf").read_text(encoding="utf-8"))
    assert result.ok, result.message
    return result.document

BOARD = Board(
    type="pad-per-hole",
    cols=24,
    rows=16,
    pitch=2.54,
    thickness=1.6,
    material="FR4",
    pad_diameter=1.9,
    drill_diameter=0.8,
)

#: Small and fast: these tests check behaviour, not annealing quality.
QUICK = PlacementOptions(iterations=400, restarts=1, score_with_router=False)


def hole(col: int, row: int) -> HoleCoord:
    return HoleCoord(col=col, row=row)


def footprint(
    fp_id: str,
    offsets: tuple[tuple[int, int], ...],
    archetype: BodyArchetype = "generic-box",
    body_mm: float = 0.0,
) -> Footprint:
    """A footprint with one pin per offset and an optional square courtyard.

    ``body_mm`` of 0 means no outline at all, which is what most tests want: it takes
    the overlap term out of the picture so the test is about the thing it names.
    """
    outline: tuple[Point2, ...] = ()
    if body_mm > 0:
        half = body_mm / 2
        outline = (
            Point2(-half, -half),
            Point2(half, -half),
            Point2(half, half),
            Point2(-half, half),
        )
    return Footprint(
        id=fp_id,
        name=fp_id,
        pins=tuple(
            FootprintPin(number=str(index + 1), d_col=d_col, d_row=d_row)
            for index, (d_col, d_row) in enumerate(offsets)
        ),
        body_outline=outline,
        body_height=0,
        body=BodySpec(archetype=archetype),
        lead_diameter=0.5,
        polarized=False,
    )


ONE_PIN = footprint("fp1", ((0, 0),))
TWO_PIN = footprint("fp2", ((0, 0), (2, 0)))
BOXED = footprint("boxed", ((0, 0), (2, 0)), body_mm=6.0)
TERMINAL = footprint("term", ((0, 0), (1, 0)), archetype="screw-terminal")
HOT = footprint("hot", ((0, 0),), archetype="to220")
DELICATE = footprint("delicate", ((0, 0),), archetype="radial-electrolytic")
#: Three pins in a row on the pitch, the shape of a TO-92, a regulator or a 3-pin header.
#: Ordinary on a pad-per-hole board and the shape stripboard cares about most -- see
#: section 5.
INLINE_3 = footprint("inline3", ((0, 0), (1, 0), (2, 0)))

LOOKUP: FootprintLookup = {
    f.id: f for f in (ONE_PIN, TWO_PIN, BOXED, TERMINAL, HOT, DELICATE, INLINE_3)
}.get


def component(
    ref: str, footprint_id: str, anchor: HoleCoord, *, locked: bool = False, rotation: int = 0
) -> ComponentInstance:
    return ComponentInstance(
        id=f"cmp-{ref}",
        ref=ref,
        value="",
        footprint_id=footprint_id,
        anchor=anchor,
        rotation=rotation,  # type: ignore[arg-type]
        locked=locked,
    )


def net(net_id: str, name: str, net_class: NetClass, pins: tuple[tuple[str, str], ...]) -> Net:
    return Net(
        id=net_id,
        name=name,
        nodes=tuple(NetNode(component_ref=ref, pin=pin) for ref, pin in pins),
        net_class=net_class,
    )


def make_doc(
    components: tuple[ComponentInstance, ...] = (),
    nets: tuple[Net, ...] = (),
    board: Board = BOARD,
) -> PerfDocument:
    return PerfDocument(
        meta=DocumentMeta(
            name="test", created="2024-01-01T00:00:00.000Z", modified="2024-01-01T00:00:00.000Z"
        ),
        board=board,
        components=components,
        nets=nets,
    )


def anchors(doc: PerfDocument) -> dict[str, tuple[HoleCoord, int]]:
    return {c.ref: (c.anchor, int(c.rotation)) for c in doc.components}


def commit(doc: PerfDocument, payload: object) -> PerfDocument:
    """Dispatch a plan through a real bus, the way a host does."""
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    result = bus.dispatch("component.moveMany", payload)
    assert result.ok, result.message
    return bus.document


# ---------------------------------------------------------------------------
# 1. Determinism
# ---------------------------------------------------------------------------


def test_the_same_seed_gives_the_same_placement() -> None:
    doc = make_doc(
        components=tuple(component(f"R{i}", "fp2", hole(2 + i * 3, 2)) for i in range(6)),
        nets=(net("n1", "SIG", "signal", tuple((f"R{i}", "1") for i in range(6))),),
    )

    first = plan_placement(doc, LOOKUP, QUICK)
    second = plan_placement(doc, LOOKUP, QUICK)

    assert first.changes == second.changes
    assert first.after == second.after


def test_a_different_seed_explores_differently() -> None:
    """Not a correctness requirement -- a demonstration that the seed is the only thing
    driving the search, which is what makes restarts worth anything."""
    doc = make_doc(
        components=tuple(component(f"R{i}", "fp2", hole(2 + i * 3, 2)) for i in range(8)),
        nets=(net("n1", "SIG", "signal", tuple((f"R{i}", "1") for i in range(8))),),
    )

    results = {
        tuple(
            (c.ref, c.to_anchor, c.to_rotation)
            for c in plan_placement(doc, LOOKUP, dataclasses.replace(QUICK, seed=seed)).changes
        )
        for seed in range(4)
    }
    assert len(results) > 1


def test_restarts_do_not_change_a_run_of_one() -> None:
    """The winning restart's seed is reported, and replaying it alone reproduces the plan.

    This is what makes a result reportable: "Perfboard Studio 0.4.0, seed 2" is enough for
    someone else to get the same board.
    """
    doc = make_doc(
        components=tuple(component(f"R{i}", "fp2", hole(2 + i * 3, 2 + i)) for i in range(5)),
        nets=(net("n1", "SIG", "signal", tuple((f"R{i}", "1") for i in range(5))),),
    )

    many = plan_placement(
        doc, LOOKUP, PlacementOptions(iterations=300, restarts=3, score_with_router=False)
    )
    assert many.seed is not None
    replay = plan_placement(
        doc,
        LOOKUP,
        PlacementOptions(iterations=300, restarts=1, score_with_router=False, seed=many.seed),
    )
    assert replay.changes == many.changes


# ---------------------------------------------------------------------------
# 2. The result is legal
# ---------------------------------------------------------------------------


def test_every_pin_stays_on_the_board() -> None:
    doc = make_doc(
        components=tuple(component(f"R{i}", "fp2", hole(2 + i * 3, 2)) for i in range(6)),
        nets=(net("n1", "SIG", "signal", tuple((f"R{i}", "1") for i in range(6))),),
    )

    plan = plan_placement(doc, LOOKUP, QUICK)

    for placed in plan.document.components:
        fp = LOOKUP(placed.footprint_id)
        assert fp is not None
        for _pin, at in all_pin_holes(placed, fp):
            assert is_inside_board(at, plan.document.board), f"{placed.ref} pin at {at}"


def test_locked_components_never_move() -> None:
    doc = make_doc(
        components=(
            component("J1", "fp2", hole(10, 8), locked=True),
            component("R1", "fp2", hole(2, 2)),
            component("R2", "fp2", hole(20, 12)),
        ),
        nets=(net("n1", "SIG", "signal", (("J1", "1"), ("R1", "1"), ("R2", "1"))),),
    )

    plan = plan_placement(doc, LOOKUP, QUICK)

    assert plan.locked == 1
    assert all(change.ref != "J1" for change in plan.changes)
    after = {c.ref: c.anchor for c in plan.document.components}
    assert after["J1"] == hole(10, 8)


def test_a_board_of_locked_parts_produces_no_plan() -> None:
    doc = make_doc(
        components=(
            component("J1", "fp2", hole(4, 4), locked=True),
            component("J2", "fp2", hole(12, 4), locked=True),
        )
    )

    plan = plan_placement(doc, LOOKUP, QUICK)

    assert plan.is_empty
    assert plan.movable == 0
    assert plan.document is doc
    assert "no change" in describe(plan) or plan.iterations == 0


def test_it_separates_overlapping_bodies() -> None:
    doc = make_doc(
        components=(
            component("U1", "boxed", hole(6, 6)),
            component("U2", "boxed", hole(6, 6)),
        )
    )

    assert plan_placement(doc, LOOKUP, QUICK).before.overlap_pairs == 1
    plan = plan_placement(doc, LOOKUP, PlacementOptions(restarts=2, score_with_router=False))

    assert plan.after.overlap_pairs == 0
    assert plan.after.is_legal


def test_overlap_is_counted_by_exactly_the_predicate_drc_uses() -> None:
    """The reason ``overlap_pairs`` exists next to ``overlap_mm2``.

    An annealer minimising area alone packs parts until their courtyards overlap by a
    floating-point residue -- 7e-14 mm^2, which the area term prices at nothing and DRC
    calls an error. The two must agree, so this pins them together on real footprints.
    """
    registry = footprint_lookup()
    doc = golden_document("dense")
    plan = plan_placement(
        doc, registry, PlacementOptions(iterations=3000, restarts=2, score_with_router=False)
    )

    overlaps = [v for v in run_drc(plan.document, registry) if v.rule == "component-body-overlap"]
    assert len(overlaps) == plan.after.overlap_pairs


def test_a_rectangle_clipping_the_corner_of_a_circle_is_nobodys_overlap() -> None:
    """The other half of the same agreement, on the pair that separates the two paths.

    A courtyard is a rectangle for 53 of the 61 generated footprints and a 24-gon for the
    other 8 -- the electrolytics and the LEDs -- and a box round a 24-gon is 29% more
    area, all of it in the corners. So a resistor can sit diagonally off an electrolytic
    with their BOXES overlapping and their courtyards clear of each other. This is the
    exact placement `random-02` puts X3 and X6 in, and it is the one finding
    `SHARPER_THAN_TYPESCRIPT` in test_drc.py records.

    Scoring it as an overlap would have the annealer move parts apart to satisfy a rule
    that never fires, which is worse than either module being wrong on its own: the user
    sees a board rearranged for no reason they can find in the findings panel.
    """
    registry = footprint_lookup()
    doc = make_doc(
        components=(
            dataclasses.replace(
                component("X3", "r-axial-4", hole(11, 12)), rotation=180, mirrored=True
            ),
            component("X6", "c-elec-d5-p2", hole(16, 14)),
        ),
        board=dataclasses.replace(BOARD, cols=30, rows=20),
    )
    state, scorer = _scorer_for(doc, registry, PlacementWeights())
    part_a, part_b = state.parts

    # Not vacuous: the two boxes really do overlap, which is what used to be reported.
    box_a = part_a.rel_box[state.rot[0]]
    box_b = part_b.rel_box[state.rot[1]]
    assert box_a is not None and box_b is not None
    ax, ay = state.col[0] * doc.board.pitch, state.row[0] * doc.board.pitch
    bx, by = state.col[1] * doc.board.pitch, state.row[1] * doc.board.pitch
    assert min(box_a.max_x + ax, box_b.max_x + bx) > max(box_a.min_x + ax, box_b.min_x + bx)
    assert min(box_a.max_y + ay, box_b.max_y + by) > max(box_a.min_y + ay, box_b.min_y + by)

    cost = scorer.full(state)
    assert cost.overlap_pairs == 0
    assert cost.overlap_mm2 == 0.0
    assert [v for v in run_drc(doc, registry) if v.rule == "component-body-overlap"] == []


#: DRC errors a placer can create and clear, which is what "responsible for" means below.
#: `unknown-footprint` is deliberately not among them: `dense` carries X11 on `c-disc-1`,
#: which is not a footprint in either engine, and no arrangement of parts makes it one.
PLACEMENT_ERRORS = frozenset(
    {"component-body-overlap", "component-off-board", "duplicate-pin-hole"}
)


def test_it_clears_the_drc_errors_it_is_responsible_for() -> None:
    """The dense fixture starts with seven overlapping pairs. A placer that cannot fix
    that is not doing the job the user pressed the button for.

    Seven on the real packages' bodies, where the original's footprints make six: X9's 5 mm
    LED is 6.15 mm across its flange (Kingbright WP7113ID), and that reaches X16's header."""
    registry = footprint_lookup()
    doc = golden_document("dense")

    def placement_errors(document: PerfDocument) -> list[DrcViolation]:
        return [
            v
            for v in run_drc(document, registry)
            if v.severity == "error" and v.rule in PLACEMENT_ERRORS
        ]

    before = placement_errors(doc)
    plan = plan_placement(doc, registry)
    after = placement_errors(plan.document)

    assert len(before) == 7
    assert after == []


# ---------------------------------------------------------------------------
# 3. The delta arithmetic is exact
# ---------------------------------------------------------------------------


def _scorer_for(doc: PerfDocument, lookup: FootprintLookup, weights: PlacementWeights):
    parts = _build_parts(doc, lookup)
    nets, nets_of, pin_nets = _build_nets(doc, parts)
    strips = _build_strips(doc, parts, pin_nets)
    state = _initial_state(doc, parts, strips)
    # The dead holes come from the DOCUMENT (its mounting holes and edge connectors),
    # not from the board, which is why _make_scorer is handed both.
    scorer = _make_scorer(
        doc.board, weights, nets, nets_of, strips, _dead_hole_keys(doc), doc.mounting_holes
    )
    return state, scorer


def test_local_delta_matches_a_full_recompute() -> None:
    """THE load-bearing test here.

    The annealer never recomputes the whole cost: it scores only the terms involving the
    parts a move touches and adds the difference. That is what makes 40000 moves
    affordable in Python, and it is also completely silent when wrong -- a mis-scoped
    local term does not crash, it just quietly optimises the wrong function forever. So
    every move type is played against a full recompute, on a board with courtyards, nets,
    a heat pair and an edge-seeking part, so every term is live.
    """
    weights = PlacementWeights()
    doc = make_doc(
        components=(
            component("U1", "boxed", hole(4, 4)),
            component("U2", "boxed", hole(10, 4)),
            component("Q1", "hot", hole(6, 9)),
            component("C1", "delicate", hole(8, 9)),
            component("J1", "term", hole(14, 6)),
            component("R1", "fp2", hole(18, 10)),
        ),
        nets=(
            net("n1", "GND", "ground", (("U1", "1"), ("C1", "1"), ("R1", "1"), ("J1", "1"))),
            net("n2", "SIG", "signal", (("U2", "2"), ("Q1", "1"), ("R1", "2"))),
        ),
    )
    state, scorer = _scorer_for(doc, LOOKUP, weights)
    movable = list(range(len(state.parts)))
    rng = random.Random(4242)

    checked = 0
    for _ in range(400):
        proposal = _propose(rng, state, movable, 5, DEFAULT_PLACEMENT_OPTIONS)
        if proposal is None:
            continue
        positions, placements = proposal

        full_before = scorer.full(state).total(weights)
        local_before = scorer.local(state, positions)
        global_before = _global_counts(state)
        snapshot = tuple((state.col[p], state.row[p], state.rot[p]) for p in positions)

        for position, (col, row, rot) in zip(positions, placements, strict=True):
            state.set_placement(position, col, row, rot)

        tracked = (scorer.local(state, positions) - local_before) + _global_delta(
            state, global_before, weights
        )
        actual = scorer.full(state).total(weights) - full_before
        assert tracked == pytest.approx(actual, abs=1e-9), (
            f"incremental delta {tracked} disagrees with a full recompute {actual}"
        )

        for position, (col, row, rot) in zip(positions, snapshot, strict=True):
            state.set_placement(position, col, row, rot)
        checked += 1

    assert checked > 200, "the move generator refused too many proposals to prove anything"


def test_collision_bookkeeping_survives_a_move_and_its_undo() -> None:
    """The one term that is not local is tracked on the state, so it has to be exactly
    reversible -- a leak here would drift over tens of thousands of moves."""
    doc = make_doc(
        components=(
            component("R1", "fp2", hole(4, 4)),
            component("R2", "fp2", hole(9, 9)),
        )
    )
    state, _scorer = _scorer_for(doc, LOOKUP, PlacementWeights())
    assert state.collisions == 0

    state.set_placement(1, 4, 4, 0)  # Directly on top of R1: both pins collide.
    assert state.collisions == 2

    state.set_placement(1, 9, 9, 0)
    assert state.collisions == 0
    assert all(count == 1 for count in state.hole_count.values())


def test_the_cost_never_gets_worse() -> None:
    """Every restart keeps the best state it saw, so no plan can be worse than the input.

    A placer that can hand back a worse board than it was given is one nobody will press
    twice.
    """
    registry = footprint_lookup()
    doc = golden_document("sparse")

    plan = plan_placement(doc, registry, PlacementOptions(iterations=800, restarts=2))

    assert plan.after.total(plan.weights) <= plan.before.total(plan.weights) + 1e-9


# ---------------------------------------------------------------------------
# Cost terms, individually
# ---------------------------------------------------------------------------


def test_a_connector_is_pulled_towards_an_edge() -> None:
    doc = make_doc(components=(component("J1", "term", hole(12, 8)),))

    plan = plan_placement(doc, LOOKUP, PlacementOptions(iterations=2000, restarts=1,
                                                        score_with_router=False))

    after = plan.document.components[0].anchor
    to_edge = min(after.col, BOARD.cols - 1 - after.col, after.row, BOARD.rows - 1 - after.row)
    assert to_edge == 0, f"a screw terminal should reach the board edge, landed at {after}"


def test_an_electrolytic_moves_away_from_a_to220() -> None:
    doc = make_doc(
        components=(
            component("Q1", "hot", hole(12, 8), locked=True),
            component("C1", "delicate", hole(13, 8)),
        )
    )

    plan = plan_placement(doc, LOOKUP, PlacementOptions(iterations=2000, restarts=1,
                                                        score_with_router=False))

    assert plan.before.heat_mm > 0
    assert plan.after.heat_mm == 0


# ---------------------------------------------------------------------------
# A body past the edge of the board
# ---------------------------------------------------------------------------

#: The real library, for the tests below: the body a part stands on comes from its
#: ``dims``, which the hand-built footprints above do not carry.
REGISTRY: FootprintLookup = footprint_lookup()


def _overhang_findings(doc: PerfDocument) -> list[DrcViolation]:
    return [v for v in run_drc(doc, REGISTRY) if v.rule == "component-overhangs-edge"]


def test_a_to220_is_not_left_hanging_over_the_edge() -> None:
    """The board that found this: the placer put a TO-220 on row 1, its body standing past
    the top edge, and called the placement legal. It now prices exactly the predicate DRC
    reports, so it brings the part back over the board -- and says so."""
    doc = make_doc(
        components=(
            component("Q1", "to220", hole(8, 0)),
            component("R1", "r-axial-3", hole(8, 4)),
            component("R2", "r-axial-3", hole(8, 7)),
        ),
        nets=(
            net("n1", "G", "signal", (("Q1", "1"), ("R1", "1"))),
            net("n2", "S", "signal", (("Q1", "3"), ("R2", "2"))),
        ),
    )
    assert len(_overhang_findings(doc)) == 1

    plan = plan_placement(doc, REGISTRY, PlacementOptions(iterations=2000, restarts=1,
                                                          score_with_router=False))

    assert plan.before.overhanging_parts == 1
    assert plan.after.overhanging_parts == 0
    assert plan.after.overhang_mm == 0.0
    assert _overhang_findings(plan.document) == []
    assert "1 part brought back over the board" in describe(plan)


@pytest.mark.parametrize("mirrored", (False, True))
def test_the_placer_and_drc_agree_on_every_body_at_every_edge(mirrored: bool) -> None:
    """One fact, two consumers, measured over the whole library.

    Every one of the 61 registry footprints, at every rotation, flush against each of the
    four edges and then one hole in from it: the placer's count of parts over the edge must
    be DRC's count of findings, every time. The two read the same body
    (``footprints.body_extent``), the same edges (``geometry.substrate_edges_mm``) and the
    same verdict (``geometry.hangs_over_edge``), and this is what would notice one of them
    growing a second opinion. Mirrored as well, because a mirrored part's pins run the other
    way from its anchor and its body has to follow them.
    """
    board = dataclasses.replace(BOARD, cols=40, rows=40)
    checked = over = 0
    for footprint_id, fp in sorted(standard_footprints().items()):
        for rotation in (0, 90, 180, 270):
            probe = dataclasses.replace(
                component("X1", footprint_id, hole(0, 0), rotation=rotation), mirrored=mirrored
            )
            pins = [h for _pin, h in all_pin_holes(probe, fp)]
            min_c = min(h.col for h in pins)
            max_c = max(h.col for h in pins)
            min_r = min(h.row for h in pins)
            max_r = max(h.row for h in pins)
            middle = 20
            anchors_to_try = []
            for inset in (0, 1):
                anchors_to_try += [
                    hole(inset - min_c, middle),
                    hole(board.cols - 1 - inset - max_c, middle),
                    hole(middle, inset - min_r),
                    hole(middle, board.rows - 1 - inset - max_r),
                ]
            for anchor in anchors_to_try:
                part = dataclasses.replace(probe, anchor=anchor)
                doc = make_doc(components=(part,), board=board)
                state, scorer = _scorer_for(doc, REGISTRY, PlacementWeights())
                placer_count = scorer.full(state).overhanging_parts
                drc_count = len(_overhang_findings(doc))
                assert placer_count == drc_count, (footprint_id, rotation, anchor)
                checked += 1
                over += drc_count
    # Not vacuous in either direction: plenty of bodies hang over, plenty do not.
    assert checked == 61 * 4 * 8
    assert 0 < over < checked


def test_local_delta_matches_a_full_recompute_with_bodies_over_the_edge() -> None:
    """The load-bearing test above, on a board where the overhang term is LIVE.

    The hand-built footprints carry no ``dims``, so their bodies are the 1.2 mm floor and
    never reach past an edge -- the overhang term is zero throughout that test and would be
    zero there even if it were mis-scoped. Real parts pressed against the edges make it
    move with nearly every proposal.
    """
    weights = PlacementWeights()
    doc = make_doc(
        components=(
            component("Q1", "to220", hole(3, 0)),
            component("C1", "c-elec-d8-p3", hole(0, 6), rotation=90),
            component("J1", "screw-terminal-2", hole(22, 8)),
            component("R1", "r-axial-3", hole(10, 15)),
            component("U1", "dip-8", hole(12, 5)),
        ),
        nets=(
            net("n1", "GND", "ground", (("Q1", "2"), ("C1", "2"), ("J1", "2"), ("U1", "4"))),
            net("n2", "SIG", "signal", (("Q1", "1"), ("R1", "1"), ("U1", "3"))),
        ),
    )
    state, scorer = _scorer_for(doc, REGISTRY, weights)
    assert scorer.full(state).overhanging_parts >= 2  # the term starts out live
    movable = list(range(len(state.parts)))
    rng = random.Random(4242)

    checked = 0
    for _ in range(400):
        proposal = _propose(rng, state, movable, 3, DEFAULT_PLACEMENT_OPTIONS)
        if proposal is None:
            continue
        positions, placements = proposal

        full_before = scorer.full(state).total(weights)
        local_before = scorer.local(state, positions)
        global_before = _global_counts(state)
        snapshot = tuple((state.col[p], state.row[p], state.rot[p]) for p in positions)

        for position, (col, row, rot) in zip(positions, placements, strict=True):
            state.set_placement(position, col, row, rot)

        tracked = (scorer.local(state, positions) - local_before) + _global_delta(
            state, global_before, weights
        )
        actual = scorer.full(state).total(weights) - full_before
        assert tracked == pytest.approx(actual, abs=1e-9)

        for position, (col, row, rot) in zip(positions, snapshot, strict=True):
            state.set_placement(position, col, row, rot)
        checked += 1

    assert checked > 200


# ---------------------------------------------------------------------------
# Screw heads and hot pairs: what DRC warns about, counted by DRC's own measure
# ---------------------------------------------------------------------------

#: One screw on its grid position and one moved off it, both with a head wide enough to
#: reach a part standing a few holes away. The offset one is what holds the placer to the
#: centre DRC measures from (``geometry.mounting_head_nearest``), not the grid hole.
_SCREWS = (
    MountingHole(id="mh-1", at=hole(12, 20), head_diameter=8.0),
    MountingHole(id="mh-2", at=hole(28, 20), offset_x_mm=1.3, offset_y_mm=-0.9, head_diameter=8.0),
)


@pytest.mark.parametrize("mirrored", (False, True))
def test_the_placer_and_drc_agree_on_every_body_under_every_screw_head(mirrored: bool) -> None:
    """One fact, two consumers, measured over the whole library -- the screw-head twin of
    the edge test above.

    Every one of the 61 registry footprints, at every rotation, walked towards each screw
    along a row and along a column, two holes at a time, from outside the head to right on
    top of it: the placer's count of (part, screw) pairs under a head must be the number of
    ``mounting-hole-clearance`` findings, every time. Both read the courtyard box and ask
    ``geometry.mounting_head_covers_box``, and this is what would notice one of them growing
    a second opinion.
    """
    board = dataclasses.replace(BOARD, cols=40, rows=40)
    checked = covered = 0
    for footprint_id, _fp in sorted(standard_footprints().items()):
        for rotation in (0, 90, 180, 270):
            probe = dataclasses.replace(
                component("X1", footprint_id, hole(0, 0), rotation=rotation), mirrored=mirrored
            )
            for screw in _SCREWS:
                for step in (-4, -2, 0, 2, 4):
                    for anchor in (
                        hole(screw.at.col + step, screw.at.row),
                        hole(screw.at.col, screw.at.row + step),
                    ):
                        doc = dataclasses.replace(
                            make_doc(components=(dataclasses.replace(probe, anchor=anchor),), board=board),
                            mounting_holes=_SCREWS,
                        )
                        state, scorer = _scorer_for(doc, REGISTRY, PlacementWeights())
                        placer_count = scorer.full(state).mount_covered
                        drc_count = len(_check_mounting_hole_clearance(doc, REGISTRY))
                        assert placer_count == drc_count, (footprint_id, rotation, anchor)
                        checked += 1
                        covered += drc_count
    # Not vacuous in either direction: plenty of parts are under a head, plenty are clear.
    assert checked == 61 * 4 * len(_SCREWS) * 10
    assert 0 < covered < checked


def test_the_placer_counts_the_heat_pairs_drc_names() -> None:
    """The heat twin: random boards of regulators, relays and electrolytics, turned and
    mirrored at random, and the placer's count of hot pairs held to DRC's
    ``heat-proximity`` findings on every one. The distance is DRC's own arithmetic
    (``geometry.box_centre_distance_mm``), and a count on a threshold is where the last
    place of a float decides the answer."""
    rng = random.Random(1234)
    board = dataclasses.replace(BOARD, cols=30, rows=30)
    sources = ("to220", "relay-spdt")
    minders = ("c-elec-d5-p2", "c-elec-d6.3-p2", "c-elec-d8-p3", "c-elec-d10-p3")
    total = 0
    for trial in range(300):
        parts = []
        for index in range(rng.randint(2, 4)):
            footprint_id = rng.choice(sources if index == 0 else sources + minders)
            parts.append(
                dataclasses.replace(
                    component(
                        f"X{index}",
                        footprint_id,
                        hole(rng.randint(4, 24), rng.randint(4, 24)),
                        rotation=rng.choice((0, 90, 180, 270)),
                    ),
                    mirrored=rng.random() < 0.5,
                )
            )
        doc = make_doc(components=tuple(parts), board=board)
        state, scorer = _scorer_for(doc, REGISTRY, PlacementWeights())
        drc_count = len(_check_heat_proximity(doc, REGISTRY, DEFAULT_DRC_OPTIONS))
        assert scorer.full(state).heat_pairs == drc_count, trial
        total += drc_count
    assert total > 0


def _screws_on_the_corners(preset, board):
    """The preset's corner screws, on the corner positions themselves rather than in the
    border: where they are on a board whose border is too thin to hold them, and the only
    place a screw head reaches over the grid. A 5 x 7's own screws sit in its border, clear
    of every pad, which is right and leaves these terms nothing to price."""
    return tuple(
        dataclasses.replace(mount, offset_x_mm=0.0, offset_y_mm=0.0)
        for mount in preset_mounting_holes(preset, board)
    )


def test_local_delta_matches_a_full_recompute_under_the_screw_heads() -> None:
    """The load-bearing delta test, on a stock board whose four corner screws are LIVE:
    parts start under two of them and every proposal can move one in or out."""
    weights = PlacementWeights()
    preset = next(p for p in STANDARD_PRESETS if p.name == "5 x 7 cm" and not p.single_sided)
    board = board_from_preset(preset, BOARD)
    doc = dataclasses.replace(
        make_doc(
            components=(
                component("U1", "dip-8", hole(1, 1)),
                component("C1", "c-elec-d8-p3", hole(board.cols - 3, board.rows - 3)),
                component("Q1", "to220", hole(6, 10)),
                component("R1", "r-axial-3", hole(8, 4)),
            ),
            nets=(net("n1", "N1", "signal", (("U1", "1"), ("C1", "1"), ("Q1", "2"), ("R1", "1"))),),
            board=board,
        ),
        mounting_holes=_screws_on_the_corners(preset, board),
    )
    state, scorer = _scorer_for(doc, REGISTRY, weights)
    assert scorer.full(state).mount_covered >= 2  # the term starts out live
    movable = list(range(len(state.parts)))
    rng = random.Random(77)
    checked = 0
    for _ in range(400):
        proposal = _propose(rng, state, movable, 4, DEFAULT_PLACEMENT_OPTIONS)
        if proposal is None:
            continue
        positions, placements = proposal
        full_before = scorer.full(state).total(weights)
        local_before = scorer.local(state, positions)
        global_before = _global_counts(state)
        snapshot = tuple((state.col[p], state.row[p], state.rot[p]) for p in positions)
        for position, (col, row, rot) in zip(positions, placements, strict=True):
            state.set_placement(position, col, row, rot)
        tracked = (scorer.local(state, positions) - local_before) + _global_delta(
            state, global_before, weights
        )
        actual = scorer.full(state).total(weights) - full_before
        assert tracked == pytest.approx(actual, abs=1e-9)
        for position, (col, row, rot) in zip(positions, snapshot, strict=True):
            state.set_placement(position, col, row, rot)
        checked += 1
    assert checked > 200


def test_the_placer_moves_parts_out_from_under_the_screws_and_hot_parts_apart() -> None:
    """What the two counts are FOR: a stock board with a DIP on a corner screw and a
    regulator hard against an electrolytic comes back with neither, and DRC agrees, and the
    summary says so. Nothing priced a screw head before this, and on a small board the
    corners are where the room runs out first."""
    preset = next(p for p in STANDARD_PRESETS if p.name == "5 x 7 cm" and not p.single_sided)
    board = board_from_preset(preset, BOARD)
    doc = dataclasses.replace(
        make_doc(
            components=(
                component("U1", "dip-8", hole(1, 1)),
                component("Q1", "to220", hole(8, 12)),
                component("C1", "c-elec-d8-p3", hole(8, 14)),
                component("R1", "r-axial-3", hole(4, 18)),
            ),
            nets=(
                net("n1", "VIN", "signal", (("Q1", "1"), ("C1", "1"), ("U1", "8"))),
                net("n2", "SIG", "signal", (("U1", "3"), ("R1", "1"))),
            ),
            board=board,
        ),
        mounting_holes=_screws_on_the_corners(preset, board),
        edge_connectors=preset_edge_connectors(preset, board),
    )
    plan = plan_placement(doc, REGISTRY, PlacementOptions(seed=0, restarts=2))
    assert plan.before.mount_covered >= 1 and plan.before.heat_pairs >= 1
    assert plan.after.mount_covered == 0 and plan.after.heat_pairs == 0
    findings = {v.rule for v in run_drc(plan.document, REGISTRY)}
    assert not findings & {"mounting-hole-clearance", "heat-proximity"}
    summary = describe(plan)
    assert "moved out from under a screw head" in summary
    assert "moved apart" in summary and "hot pair" in summary


def test_physical_warnings_are_the_warnings_drc_gives_a_placement() -> None:
    """ONE table says which of the placer's counts is which DRC warning, and three things
    read it: the ranking in ``_pick_best``, these agreement tests, and ``boardfit`` judging a
    smaller board. Each count is one warning, every rule named is a warning DRC really
    raises, and no count is left out of ``physical_warnings``."""
    import inspect
    import re

    from perfboard_studio import drc as drc_module

    source = inspect.getsource(drc_module)
    fields = {f.name for f in dataclasses.fields(PlacementCost)}
    for field_name, rule in PHYSICAL_WARNING_RULES:
        assert field_name in fields
        raised = re.findall(rf'rule="{re.escape(rule)}",\s*severity="(\w+)"', source)
        # In two places for a screw's head: over a part, which is the placer's to count, and over
        # a wire, which is the router's to lay round it.
        assert set(raised) == {"warning"}, f"{rule} is raised as {raised}"
        one = dataclasses.replace(_zero_cost(), **{field_name: 1})
        assert one.physical_warnings == 1
        assert one.warning_count(rule) == 1
    assert len({rule for _, rule in PHYSICAL_WARNING_RULES}) == len(PHYSICAL_WARNING_RULES)


def _zero_cost() -> PlacementCost:
    return PlacementCost(
        hpwl_mm=0.0,
        alignment_mm=0.0,
        lane_mm=0.0,
        overlap_pairs=0,
        overlap_mm2=0.0,
        collisions=0,
        off_board_pins=0,
        dead_pins=0,
        edge_mm=0.0,
        heat_mm=0.0,
    )


def test_no_golden_fixture_gives_the_screw_or_the_heat_count_anything_to_count() -> None:
    """Why no golden placement moved when the placer learned to rank these two warnings
    ahead of the routed cost: none of the fifteen fixtures has a mounting hole, and none
    has a part that runs hot. If a fixture ever gains either, the byte-for-byte placement
    comparison has to be run again rather than assumed."""
    for path in sorted(GOLDEN_DIR.glob("*.perf")):
        doc = golden_document(path.stem)
        assert doc.mounting_holes == (), path.name
        archetypes = {
            fp.body.archetype
            for c in doc.components
            if (fp := REGISTRY(c.footprint_id)) is not None
        }
        assert not archetypes & HEAT_SOURCE_ARCHETYPES, path.name


def test_alignment_rewards_pins_that_share_a_row() -> None:
    """PLAN.md Sec 6.2: a net whose pins share one row can be picked up by a single
    solder-trace rail. HPWL alone cannot see the difference, which is the whole reason
    this term exists."""
    weights = PlacementWeights()
    spread = make_doc(
        components=(
            component("R1", "fp1", hole(4, 2)),
            component("R2", "fp1", hole(8, 6)),
            component("R3", "fp1", hole(12, 10)),
        ),
        nets=(net("n1", "GND", "ground", (("R1", "1"), ("R2", "1"), ("R3", "1"))),),
    )
    in_a_row = make_doc(
        components=(
            component("R1", "fp1", hole(4, 6)),
            component("R2", "fp1", hole(8, 6)),
            component("R3", "fp1", hole(12, 6)),
        ),
        nets=(net("n1", "GND", "ground", (("R1", "1"), ("R2", "1"), ("R3", "1"))),),
    )

    spread_state, spread_scorer = _scorer_for(spread, LOOKUP, weights)
    row_state, row_scorer = _scorer_for(in_a_row, LOOKUP, weights)

    assert row_scorer.full(row_state).alignment_mm == 0.0
    assert spread_scorer.full(spread_state).alignment_mm > 0.0


@pytest.mark.parametrize("fixture", ["dense", "random-11"])
def test_the_placer_stops_turning_parts_for_nothing(fixture: str, monkeypatch) -> None:
    """The annealer accepts any move whose delta is <= 0, and a rotation's delta is
    exactly zero for every part the cost cannot tell apart turned -- one on no net, or
    one whose courtyard is square. So it turned parts for no reason: on the dense fixture
    it turned 11, and 5 of those cost 0.00 to turn back.

    That is not free to whoever is holding the iron. Every rotation is an orientation to
    get right at the bench and a polarity line in the build guide, so when the tool has no
    preference, the user's own orientation is the one to keep.

    Measured against the same search with the tidy-up disabled, because that is the claim:
    fewer parts turned, and the router no worse off for it.

    OVER SEVERAL SEEDS, not one, and that is not the test being lenient. Whether a
    rotation is gratuitous depends on the board the annealer happened to land on, and
    since the lane term arrived it depends on it more -- a rotation moves the row a part
    starts on, so far fewer of them cost exactly zero than used to. On dense the three
    seeds give 10 -> 8, 12 -> 12 and 11 -> 4. A single seed asserting a strict drop is
    asserting something about that seed, and the claim is about the pass.
    """
    from perfboard_studio import placer as placer_module

    registry = footprint_lookup()
    doc = dataclasses.replace(golden_document(fixture), conductors=())

    churned_total = settled_total = 0
    for seed in range(3):
        options = PlacementOptions(seed=seed)
        monkeypatch.setattr(placer_module, "_settle_rotations", lambda *args, **kwargs: None)
        churned = plan_placement(doc, registry, options)
        monkeypatch.undo()
        settled = plan_placement(doc, registry, options)

        turned = sum(1 for c in settled.changes if c.rotated)
        turned_before = sum(1 for c in churned.changes if c.rotated)
        assert turned <= turned_before, f"seed {seed}: {turned} turned, was {turned_before}"
        churned_total += turned_before
        settled_total += turned

        # ...and it bought that with nothing. The router is the arbiter that chose this
        # board, so it is the one that has to agree the tidy-up was free.
        assert plan_autoroute(settled.document, registry).summary.total_cost <= (
            plan_autoroute(churned.document, registry).summary.total_cost
        )

    assert settled_total < churned_total, f"{settled_total} turned in all, was {churned_total}"


def test_settling_a_rotation_never_makes_the_placement_worse() -> None:
    """It only ever hands an orientation back, and only when the total does not go up --
    so it is a tidy-up, not a second optimiser with an opinion of its own."""
    registry = footprint_lookup()
    doc = dataclasses.replace(golden_document("dense"), conductors=())
    options = PlacementOptions(seed=0, iterations=3000, restarts=1, score_with_router=False)

    parts = _build_parts(doc, registry)
    state = _initial_state(doc, parts)
    nets, nets_of, _pin_nets = _build_nets(doc, parts)
    scorer = _make_scorer(doc.board, options.weights, nets, nets_of, None)
    movable = [position for position, part in enumerate(state.parts) if part.movable]
    original = tuple(state.rot)
    _anneal(state, scorer, movable, doc, options, options.iterations or 0, options.seed)
    before = scorer.full(state).total(options.weights)
    turned_before = sum(1 for p in movable if state.rot[p] != original[p])

    _settle_rotations(state, scorer, movable, original, options)

    after = scorer.full(state).total(options.weights)
    turned_after = sum(1 for p in movable if state.rot[p] != original[p])
    assert after <= before
    assert turned_after <= turned_before


def test_a_net_reaching_fewer_than_two_placed_pins_is_ignored() -> None:
    """A net naming a part that is not on the board constrains nothing about placement.
    LVS is what reports it; the placer must not crash on it or invent a position."""
    doc = make_doc(
        components=(component("R1", "fp2", hole(4, 4)),),
        nets=(
            net("n1", "SIG", "signal", (("R1", "1"), ("MISSING", "3"))),
            net("n2", "NC", "signal", (("R1", "9"),)),
        ),
    )

    plan = plan_placement(doc, LOOKUP, QUICK)

    assert plan.before.hpwl_mm == 0.0
    assert plan.after.is_legal


def test_a_component_with_an_unknown_footprint_is_left_alone() -> None:
    """Skipped exactly as connectivity, DRC and LVS skip it: moving a part whose size and
    pins are unknown would be moving it blind."""
    doc = make_doc(
        components=(
            component("R1", "fp2", hole(4, 4)),
            component("X9", "no-such-footprint", hole(9, 9)),
        ),
        nets=(net("n1", "SIG", "signal", (("R1", "1"), ("R1", "2"))),),
    )

    plan = plan_placement(doc, LOOKUP, QUICK)

    assert all(change.ref != "X9" for change in plan.changes)
    assert {c.ref: c.anchor for c in plan.document.components}["X9"] == hole(9, 9)


def test_an_empty_document_is_handled() -> None:
    plan = plan_placement(make_doc(), LOOKUP, QUICK)
    assert plan.is_empty
    assert plan.movable == 0


# ---------------------------------------------------------------------------
# It is a proposal, and it commits as one step
# ---------------------------------------------------------------------------


def test_planning_does_not_touch_the_input_document() -> None:
    doc = make_doc(
        components=tuple(component(f"R{i}", "fp2", hole(2 + i * 3, 2)) for i in range(5)),
        nets=(net("n1", "SIG", "signal", tuple((f"R{i}", "1") for i in range(5))),),
    )
    before = anchors(doc)

    plan = plan_placement(doc, LOOKUP, QUICK)

    assert anchors(doc) == before
    assert plan.document is not doc


def test_the_payload_reproduces_the_preview_exactly() -> None:
    """The preview is what DRC, LVS and the 2D view are shown; committing has to produce
    that document and not a similar one."""
    doc = make_doc(
        components=tuple(component(f"R{i}", "fp2", hole(2 + i * 3, 2)) for i in range(5)),
        nets=(net("n1", "SIG", "signal", tuple((f"R{i}", "1") for i in range(5))),),
    )

    plan = plan_placement(doc, LOOKUP, QUICK)
    committed = commit(doc, plan.payload())

    assert committed.components == plan.document.components


def test_the_whole_placement_is_one_undo_step() -> None:
    doc = make_doc(
        components=tuple(component(f"R{i}", "fp2", hole(2 + i * 3, 2)) for i in range(5)),
        nets=(net("n1", "SIG", "signal", tuple((f"R{i}", "1") for i in range(5))),),
    )
    plan = plan_placement(doc, LOOKUP, QUICK)
    assert not plan.is_empty

    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    assert bus.dispatch("component.moveMany", plan.payload()).ok
    assert bus.document.components != doc.components

    bus.undo()

    assert bus.document.components == doc.components


def test_the_undo_entry_says_what_it_did() -> None:
    # Scattered down the board on four different rows, so there is certainly something
    # for the placer to do: four parts of one net standing in one tidy row is a layout
    # it is now right to leave exactly where it is.
    doc = make_doc(
        components=tuple(component(f"R{i}", "fp2", hole(2 + i * 5, 2 + i * 3)) for i in range(4)),
        nets=(net("n1", "SIG", "signal", tuple((f"R{i}", "1") for i in range(4))),),
    )
    plan = plan_placement(doc, LOOKUP, QUICK)

    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    bus.dispatch("component.moveMany", plan.payload())

    assert "Auto-place" in bus.history()[-1]


def test_summarize_changes_speaks_hole_addresses() -> None:
    doc = make_doc(
        components=(component("R1", "fp2", hole(2, 2)), component("R2", "fp2", hole(18, 12))),
        nets=(net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),),
    )
    plan = plan_placement(doc, LOOKUP, QUICK)

    lines = summarize_changes(plan)
    assert lines
    assert all("->" in line for line in lines)
    assert not any("HoleCoord" in line for line in lines)


# ---------------------------------------------------------------------------
# 4. It actually helps -- the reason the module exists
# ---------------------------------------------------------------------------


def _routing(doc: PerfDocument, lookup: FootprintLookup) -> tuple[int, float, int]:
    """(insulated wires, total cost, unrouted) for a dry-run autoroute."""
    plan = plan_autoroute(doc, lookup)
    insulated = sum(
        1 for outcome in plan.nets for link in outcome.routed if link.strategy == "insulated-wire"
    )
    return insulated, plan.summary.total_cost, plan.summary.links_unrouted


@pytest.mark.parametrize("fixture", ["ne555", "sparse"])
def test_placement_makes_the_board_cheaper_to_route(fixture: str) -> None:
    """The claim PLAN.md Sec 6.3 is written to justify, measured rather than asserted.

    Conductors are stripped first: the question is what the board would cost to route
    from scratch at each placement, and leaving the fixture's own routing in would have
    the two runs answering different questions.
    """
    registry = footprint_lookup()
    doc = dataclasses.replace(golden_document(fixture), conductors=())

    plan = plan_placement(doc, registry)

    before_insulated, before_cost, _ = _routing(doc, registry)
    after_insulated, after_cost, after_unrouted = _routing(plan.document, registry)

    assert after_cost < before_cost
    assert after_insulated <= before_insulated
    assert after_unrouted == 0


def test_it_recovers_a_grid_import_which_is_the_case_it_exists_for() -> None:
    """A netlist import drops parts in a grid, because it has nowhere better to put them.

    That grid is the worst realistic starting point and the one every user of the import
    path actually gets: on NE555 it needs 7 insulated wires and leaves 2 connections the
    router cannot make at all. This is the measurement that says the button is worth
    pressing.
    """
    registry = footprint_lookup()
    doc = dataclasses.replace(golden_document("ne555"), conductors=())
    gridded = dataclasses.replace(
        doc,
        components=tuple(
            dataclasses.replace(c, anchor=hole(2 + (i // 6) * 6, 2 + (i % 6) * 4), rotation=0)
            for i, c in enumerate(doc.components)
        ),
    )

    before_insulated, before_cost, before_unrouted = _routing(gridded, registry)
    plan = plan_placement(gridded, registry)
    after_insulated, after_cost, after_unrouted = _routing(plan.document, registry)

    assert before_unrouted > 0 and after_unrouted == 0
    assert after_insulated < before_insulated
    assert after_cost < before_cost
    assert plan.after.is_legal


def test_describe_leads_with_what_the_user_gets() -> None:
    registry = footprint_lookup()
    doc = dataclasses.replace(golden_document("sparse"), conductors=())

    line = describe(plan_placement(doc, registry, PlacementOptions(iterations=800, restarts=1)))

    assert " placed" in line
    assert "mm less connection length" in line


def test_a_longer_estimate_is_said_to_be_longer() -> None:
    """The winner is chosen on what it costs to build, not on straight-line length, so the
    estimate can come out longer -- atmega328-relay went 704 -> 767 mm -- and the line read
    "~-64 mm less connection length"."""
    from perfboard_studio.placer import _connection_length_change

    assert _connection_length_change(-63.6) == "~64 mm more connection length"
    assert _connection_length_change(12.2) == "~12 mm less connection length"
    assert _connection_length_change(0.3) == "about the same connection length"
    assert "-" not in _connection_length_change(-0.4)


# ---------------------------------------------------------------------------
# 5. Stripboard: the board where placement IS the wiring
# ---------------------------------------------------------------------------
#
# On a pad-per-hole board a bad placement is an expensive board. On stripboard it can be
# an IMPOSSIBLE one: two pins of different nets in neighbouring holes are joined by the
# board's own copper, and there is no hole between them to put a drill in, so no amount
# of routing separates them. striproute reports exactly that and says "move one of the
# parts" -- and this module is what moves parts. The tests below are mostly about the two
# of them agreeing, because an optimiser that packs a board its own planner then refuses
# to wire is worse than no optimiser at all.


STRIPBOARD = dataclasses.replace(BOARD, type="stripboard", strip_axis="horizontal")
VERTICAL_STRIPS = dataclasses.replace(STRIPBOARD, strip_axis="vertical")

#: Two nets, each with a second pin the board does not have. Deliberate: it is the case
#: where the placer's own net list and striproute's disagree about what a net is, and the
#: pins still sit on one strip with the board shorting them together.
LOOSE_NETS = (
    net("n1", "IN", "signal", (("R1", "1"), ("OFF1", "1"))),
    net("n2", "OUT", "signal", (("R2", "1"), ("OFF2", "1"))),
)


def strip_doc(
    components: tuple[ComponentInstance, ...] = (),
    nets: tuple[Net, ...] = (),
    board: Board = STRIPBOARD,
    cuts: tuple[TrackCut, ...] = (),
) -> PerfDocument:
    return dataclasses.replace(make_doc(components, nets, board), cuts=cuts)


def conflicts_in(doc: PerfDocument) -> int:
    state, scorer = _scorer_for(doc, LOOKUP, PlacementWeights())
    return scorer.full(state).strip_conflicts


def recount_conflicts(state) -> int:
    """The conflict count from scratch, for checking the incremental one against.

    Goes through ``_conflicts_on_strip`` -- the function the tests above pin against
    striproute -- but rebuilds every strip's pins from the placement rather than from the
    running bookkeeping, which is the half that can drift.
    """
    strips = state.strips
    entries: dict[int, list[tuple[int, int]]] = {}
    for index in range(len(state.parts)):
        for (col, row), pin_net in zip(state.pins(index), strips.pin_nets[index], strict=True):
            on = strips.strip_of(col, row)
            if on is None:
                continue
            entries.setdefault(on[0], []).append((on[1], pin_net))
    return sum(
        _conflicts_on_strip(pins, strips.cuts.get(strip, frozenset()))
        for strip, pins in entries.items()
    )


def test_a_pad_per_hole_board_has_no_strips_and_pays_nothing_for_them() -> None:
    """The switch that keeps every board that is not stripboard scoring exactly as it did
    before any of this existed."""
    doc = make_doc(components=(component("R1", "fp2", hole(4, 4)),))
    parts = _build_parts(doc, LOOKUP)
    _nets, _nets_of, pin_nets = _build_nets(doc, parts)

    assert _build_strips(doc, parts, pin_nets) is None
    assert conflicts_in(doc) == 0


def test_two_nets_in_neighbouring_holes_are_a_conflict() -> None:
    doc = strip_doc(
        components=(component("R1", "fp1", hole(1, 2)), component("R2", "fp1", hole(2, 2))),
        nets=LOOSE_NETS,
    )

    assert conflicts_in(doc) == 1


def test_one_free_hole_between_them_is_enough() -> None:
    """MIN_SEPARABLE_GAP, from stripboard.py, and the reason it is 2: a cut destroys the
    copper AT a hole, so there has to be a hole to destroy."""
    doc = strip_doc(
        components=(component("R1", "fp1", hole(1, 2)), component("R2", "fp1", hole(3, 2))),
        nets=LOOSE_NETS,
    )

    assert conflicts_in(doc) == 0


def test_two_pins_of_one_net_may_sit_as_close_as_they_like() -> None:
    """Nothing needs separating: that is the strip doing the wiring, which is the whole
    point of the board."""
    doc = strip_doc(
        components=(component("R1", "fp1", hole(1, 2)), component("R2", "fp1", hole(2, 2))),
        nets=(net("n1", "IN", "signal", (("R1", "1"), ("R2", "1"))),),
    )

    assert conflicts_in(doc) == 0


def test_neighbouring_pins_on_different_strips_are_not_a_pair_at_all() -> None:
    doc = strip_doc(
        components=(component("R1", "fp1", hole(1, 2)), component("R2", "fp1", hole(2, 3))),
        nets=LOOSE_NETS,
    )

    assert conflicts_in(doc) == 0


def test_which_pins_are_neighbours_depends_on_which_way_the_strips_run() -> None:
    """The same two parts in the same two holes: a conflict on one board and not on the
    other, because the copper runs the other way."""
    components = (component("R1", "fp1", hole(1, 2)), component("R2", "fp1", hole(1, 3)))

    assert conflicts_in(strip_doc(components, LOOSE_NETS)) == 0
    assert conflicts_in(strip_doc(components, LOOSE_NETS, board=VERTICAL_STRIPS)) == 1


def test_a_pin_nobody_declared_a_net_for_still_blocks_the_drill() -> None:
    """It is a party to no pair -- an undeclared pin is a gap in the schematic and the
    tool does not cut a board over a guess -- but it is still standing in the only hole
    the cut could have gone in. striproute counts it the same way."""
    doc = strip_doc(
        components=(
            component("R1", "fp1", hole(1, 2)),
            component("R9", "fp1", hole(2, 2)),  # in no net at all
            component("R2", "fp1", hole(3, 2)),
        ),
        nets=LOOSE_NETS,
    )

    assert conflicts_in(doc) == 1


def test_a_cut_already_there_has_already_separated_them() -> None:
    doc = strip_doc(
        components=(component("R1", "fp1", hole(1, 2)), component("R2", "fp1", hole(3, 2))),
        nets=LOOSE_NETS,
        cuts=(TrackCut(id="cut-1", at=hole(2, 2)),),
    )

    assert conflicts_in(doc) == 0


def test_the_placer_and_the_planner_count_the_same_boards() -> None:
    """THE test in this section. One set of facts, two consumers -- the same shape as
    heat-proximity and the placer reading one clearance out of model.py.

    Every spacing from touching to comfortable, with and without a third pin standing in
    the gap, and for each the number of pairs the placer prices must equal the number
    striproute refuses. A disagreement either way is a bug: price conflicts the planner
    would happily cut and the placer scatters a board for nothing; miss ones it refuses
    and the placer hands over a board that cannot be built.
    """
    for gap in range(1, 5):
        for spare in (None, 1, 2, 3):
            components = [
                component("R1", "fp1", hole(1, 2)),
                component("R2", "fp1", hole(1 + gap, 2)),
            ]
            if spare is not None and spare < gap:
                components.append(component("R9", "fp1", hole(1 + spare, 2)))
            doc = strip_doc(components=tuple(components), nets=LOOSE_NETS)

            refused = sum(
                1 for p in plan_stripboard(doc, LOOKUP).problems if p.code == "cannot-separate"
            )

            assert conflicts_in(doc) == refused, f"gap {gap}, spare pin at {spare}"


def test_the_delta_arithmetic_is_exact_on_a_stripboard_too() -> None:
    """Section 3's load-bearing test again, plus the bookkeeping underneath it.

    The conflict count is the second term the annealer tracks on the state rather than
    recomputing, and it is the harder of the two to keep exact: a collision is a property
    of one hole, but whether two pins are NEIGHBOURS on a strip changes when a third part
    moves out from between them. So every move is checked twice -- the delta against a
    full rescore, and the running count against one rebuilt from the placement.
    """
    weights = PlacementWeights()
    doc = strip_doc(
        components=(
            component("U1", "fp2", hole(2, 2)),
            component("U2", "fp2", hole(6, 2)),
            component("R1", "fp2", hole(10, 2)),
            component("R2", "fp2", hole(2, 5)),
            component("R3", "fp1", hole(7, 5)),
            component("R4", "fp1", hole(9, 5)),
        ),
        nets=(
            net("n1", "GND", "ground", (("U1", "1"), ("R2", "1"), ("R4", "1"))),
            net("n2", "SIG", "signal", (("U2", "1"), ("R1", "2"), ("R3", "1"))),
            net("n3", "V+", "power", (("U1", "2"), ("U2", "2"), ("R1", "1"))),
        ),
    )
    state, scorer = _scorer_for(doc, LOOKUP, weights)
    movable = list(range(len(state.parts)))
    rng = random.Random(99)

    checked = 0
    seen = 0
    for _ in range(400):
        proposal = _propose(rng, state, movable, 4, DEFAULT_PLACEMENT_OPTIONS)
        if proposal is None:
            continue
        positions, placements = proposal

        full_before = scorer.full(state).total(weights)
        local_before = scorer.local(state, positions)
        global_before = _global_counts(state)
        snapshot = tuple((state.col[p], state.row[p], state.rot[p]) for p in positions)

        for position, (col, row, rot) in zip(positions, placements, strict=True):
            state.set_placement(position, col, row, rot)

        tracked = (scorer.local(state, positions) - local_before) + _global_delta(
            state, global_before, weights
        )
        actual = scorer.full(state).total(weights) - full_before
        assert tracked == pytest.approx(actual, abs=1e-9), (
            f"incremental delta {tracked} disagrees with a full recompute {actual}"
        )
        assert state.strip_conflicts == recount_conflicts(state)
        seen += state.strip_conflicts

        for position, (col, row, rot) in zip(positions, snapshot, strict=True):
            state.set_placement(position, col, row, rot)
        assert state.strip_conflicts == recount_conflicts(state)
        checked += 1

    assert checked > 200, "the move generator refused too many proposals to prove anything"
    assert seen > 0, "no move ever produced a conflict, so this proved nothing"


def test_the_bookkeeping_comes_back_to_where_it_started() -> None:
    """A move and its undo, the way the annealer plays every rejected proposal. A leak
    here drifts silently over tens of thousands of moves."""
    doc = strip_doc(
        components=(component("R1", "fp1", hole(1, 2)), component("R2", "fp1", hole(5, 2))),
        nets=LOOSE_NETS,
    )
    state, _scorer = _scorer_for(doc, LOOKUP, PlacementWeights())
    assert state.strip_conflicts == 0

    state.set_placement(1, 2, 2, 0)  # Straight up against R1.
    assert state.strip_conflicts == 1

    state.set_placement(1, 5, 2, 0)
    assert state.strip_conflicts == 0
    assert state.strip_conflict_of == {}
    assert sum(len(entries) for entries in state.strip_entries.values()) == 2


def test_a_net_across_the_strips_costs_where_a_net_along_one_does_not() -> None:
    """On a pad-per-hole board the alignment term takes the cheaper of rows and columns,
    because a rail can be run either way. On stripboard there is no choice: the copper
    runs the way it runs, and pins sharing a column are joined by nothing at all."""
    along = strip_doc(
        components=(component("R1", "fp1", hole(1, 2)), component("R2", "fp1", hole(6, 2))),
        nets=(net("n1", "IN", "signal", (("R1", "1"), ("R2", "1"))),),
    )
    across = strip_doc(
        components=(component("R1", "fp1", hole(1, 2)), component("R2", "fp1", hole(1, 5))),
        nets=(net("n1", "IN", "signal", (("R1", "1"), ("R2", "1"))),),
    )

    state_along, scorer_along = _scorer_for(along, LOOKUP, PlacementWeights())
    state_across, scorer_across = _scorer_for(across, LOOKUP, PlacementWeights())
    assert scorer_along.full(state_along).alignment_mm == 0.0
    assert scorer_across.full(state_across).alignment_mm > 0.0

    # The same two parts on a board with no strips: free either way, because either way
    # could be the one rail.
    flat = dataclasses.replace(across, board=BOARD)
    state_flat, scorer_flat = _scorer_for(flat, LOOKUP, PlacementWeights())
    assert scorer_flat.full(state_flat).alignment_mm == 0.0


def test_a_part_lying_along_the_strips_is_turned_across_them() -> None:
    """The one the whole section is for, and the one nothing else in the cost function
    can see.

    A three-pin inline part -- a TO-92, a regulator, a 3-pin header -- laid along the
    strips puts three different nets in three neighbouring holes of one piece of copper,
    and there is nowhere to drill. Turned a quarter, its pins land one per strip and the
    board is trivially separable. HPWL cannot tell the two orientations apart (it is the
    same three pins over the same span), the overlap and heat terms have nothing to say,
    and the router is not consulted on a stripboard at all. Turn the strip term off and
    the part stays exactly where it was.
    """
    doc = strip_doc(
        components=(component("U1", "inline3", hole(6, 4)),),
        nets=(
            net("n1", "A", "signal", (("U1", "1"), ("OFF1", "1"))),
            net("n2", "B", "signal", (("U1", "2"), ("OFF2", "1"))),
            net("n3", "C", "signal", (("U1", "3"), ("OFF3", "1"))),
        ),
    )
    assert conflicts_in(doc) == 2
    options = PlacementOptions(seed=3, iterations=2000, restarts=2)

    turned = plan_placement(doc, LOOKUP, options)
    left_alone = plan_placement(
        doc, LOOKUP, dataclasses.replace(options, weights=PlacementWeights(strip_conflict=0.0))
    )

    assert [c.to_rotation for c in turned.changes] == [270]
    assert turned.after.strip_conflicts == 0
    assert not [p for p in plan_stripboard(turned.document, LOOKUP).problems
                if p.code == "cannot-separate"]
    assert left_alone.changes == ()
    assert left_alone.after.strip_conflicts == 2


def test_it_moves_parts_off_a_run_it_cannot_separate() -> None:
    """And the same thing by translation: three nets in three neighbouring holes, with
    nothing else in the cost function pulling in any direction at all."""
    doc = strip_doc(
        components=(
            component("R1", "fp1", hole(4, 4)),
            component("R2", "fp1", hole(5, 4)),
            component("R3", "fp1", hole(6, 4)),
        ),
        nets=(
            net("n1", "A", "signal", (("R1", "1"), ("OFF1", "1"))),
            net("n2", "B", "signal", (("R2", "1"), ("OFF2", "1"))),
            net("n3", "C", "signal", (("R3", "1"), ("OFF3", "1"))),
        ),
    )
    assert [p.code for p in plan_stripboard(doc, LOOKUP).problems].count("cannot-separate") == 2

    plan = plan_placement(doc, LOOKUP, PlacementOptions(seed=1, iterations=2000, restarts=2))

    assert plan.after.strip_conflicts == 0
    assert not [p for p in plan_stripboard(plan.document, LOOKUP).problems
                if p.code == "cannot-separate"]


def test_what_a_placement_costs_to_build_ignores_the_copper_already_on_it() -> None:
    """EVERY ARRANGEMENT HAS TO BE ASKED THE SAME QUESTION, and the question is "what would
    it cost to BUILD this" -- which is only an answer if they all start from a bare board.

    They did not. The baseline is the user's own document, whose copper still fits its own
    parts, so the router found nothing left to do; every candidate has moved those parts, so
    its copper is stale and the router priced the whole board again. On ``atmega328-relay``
    with one part shoved into a corner the baseline scored 119 against 936-959 for four
    arrangements that beat it on every other measure, and the result was that **autoplace
    could never move anything on a board that had been routed** -- which is every board
    anybody would think to ask about.
    """
    doc = golden_document("dense")
    assert doc.conductors, "this fixture has to carry copper for the test to mean anything"
    # The registry, not this file's handful of stand-ins: the point is a realistic board
    # whose nets the router has real work to do on.
    registry = footprint_lookup()

    routed = _build_cost(doc, registry)
    bare = _build_cost(dataclasses.replace(doc, conductors=()), registry)

    assert routed == bare
    assert routed[1] > 0, "a board with connections to make cannot cost nothing to build"


def test_an_unchanged_placement_says_what_it_compared() -> None:
    """Ten seconds of work reported as "unchanged" is indistinguishable from a broken
    button. The same ten seconds with the two numbers beside each other is an answer, and
    one somebody can disagree with by asking for another arrangement."""
    doc = golden_document("dense")

    plan = plan_placement(
        doc, footprint_lookup(), PlacementOptions(seed=3, iterations=200, restarts=2)
    )

    if plan.is_empty and plan.route_runner_up is not None:
        assert "cheaper to build than the board you have" in describe(plan)
        assert f"{plan.route_cost:.0f}" in describe(plan)


def test_a_stripboard_candidate_is_judged_by_the_planner_that_suits_it() -> None:
    """A stripboard is not routed by autoroute.py at all: its copper is subtracted, and a
    wire on its solder side shorts every strip it crosses. Scoring one with the
    pad-per-hole router ranks candidates by a build nobody is going to follow."""
    doc = strip_doc(
        components=(component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(9, 6))),
        nets=(net("n1", "A", "signal", (("R1", "1"), ("R2", "1"))),),
    )

    unfinished, cost = _build_cost(doc, LOOKUP)

    # One link over the component side, and no cut: the two strips are already apart. The
    # link runs straight across them between free holes, four rows, not from pin to pin.
    assert unfinished == 0
    assert cost == pytest.approx(
        DEFAULT_ROUTER_COSTS.top_jumper_fixed
        + DEFAULT_ROUTER_COSTS.top_jumper_per_mm * 4 * STRIPBOARD.pitch
    )


# ---------------------------------------------------------------------------
# Lanes: the body half of alignment
# ---------------------------------------------------------------------------


def test_two_parts_starting_on_one_row_are_one_lane() -> None:
    """The measure, spelled out on the smallest board that can show it."""
    doc = make_doc(
        components=(component("R1", "fp2", hole(2, 4)), component("R2", "fp2", hole(9, 4)))
    )
    state, _ = _scorer_for(doc, LOOKUP, PlacementWeights())
    assert state.lane_mm() == pytest.approx(0.0)

    state.set_placement(1, 9, 7, 0)  # R2 down three rows: two lanes now, one of them extra.
    assert state.lane_mm() == pytest.approx(doc.board.pitch)


def test_a_lane_stops_existing_only_when_the_last_part_leaves_it() -> None:
    """The bookkeeping is a COUNT per lane, not a set of lanes.

    Three parts in one row, one of them moved away, still leaves two parts on that row --
    and a set would have deleted the lane on the first departure and quietly told the
    annealer the board got tidier.
    """
    doc = make_doc(
        components=(
            component("R1", "fp2", hole(2, 4)),
            component("R2", "fp2", hole(9, 4)),
            component("R3", "fp2", hole(16, 4)),
        )
    )
    state, _ = _scorer_for(doc, LOOKUP, PlacementWeights())
    assert state.lane_rows == {4: 3}

    state.set_placement(2, 16, 9, 0)
    assert state.lane_rows == {4: 2, 9: 1}

    state.set_placement(2, 16, 4, 0)
    assert state.lane_rows == {4: 3}
    assert state.lane_mm() == pytest.approx(0.0)


def test_the_lane_a_part_is_on_is_its_pins_and_not_its_anchor() -> None:
    """An anchor is pin 1, which on a part turned 180 degrees is its far corner.

    Two identical parts lying in one row, one of them turned end for end, are on ONE lane
    -- they occupy the same rows of the board. Keyed on the anchor they would be two, and
    the annealer would be paying to line up a difference nobody can see.
    """
    doc = make_doc(
        components=(
            component("R1", "fp2", hole(2, 4)),
            component("R2", "fp2", hole(12, 4), rotation=180),
        )
    )
    state, _ = _scorer_for(doc, LOOKUP, PlacementWeights())
    assert state.lane_mm() == pytest.approx(0.0)


def test_the_lane_term_lines_scattered_parts_up() -> None:
    """The claim the term exists for, measured end to end."""
    registry = footprint_lookup()
    doc = dataclasses.replace(golden_document("dense"), conductors=())

    def lanes(document) -> int:
        rows, cols = set(), set()
        for c in document.components:
            footprint = registry(c.footprint_id)
            if footprint is None:
                continue
            holes = [at for _pin, at in all_pin_holes(c, footprint)]
            rows.add(min(at.row for at in holes))
            cols.add(min(at.col for at in holes))
        return min(len(rows), len(cols))

    tidy = plan_placement(doc, registry, PlacementOptions(seed=0))
    scattered = plan_placement(
        doc, registry, PlacementOptions(seed=0, weights=PlacementWeights(lanes=0.0))
    )
    assert lanes(tidy.document) < lanes(scattered.document)


# ---------------------------------------------------------------------------
# The edge, measured from the body
# ---------------------------------------------------------------------------


def test_the_edge_term_measures_the_body_and_not_the_anchor() -> None:
    """A connector turned about pin 1 has its BODY somewhere else, and the term has to see
    that.

    The anchor does not move here, so the old term -- which measured the anchor hole -- gave
    both orientations the same answer: a connector lying towards the edge of the board and
    the same connector lying away from it scored identically, which is how the NE555's
    header came out of a full run seven holes inside the board. ``pair_terms`` already
    refuses to measure heat from an anchor for exactly this reason.
    """
    registry = footprint_lookup()
    doc = make_doc(components=(component("J1", "hdr-1x4", hole(5, 8)),))
    state, scorer = _scorer_for(doc, registry, PlacementWeights())

    _off, _dead, pins_right = scorer.part_terms(state, 0)  # Body lies to the RIGHT of pin 1.
    state.set_placement(0, 5, 8, 2)  # Turned end for end about the very same hole.
    _off, _dead, pins_left = scorer.part_terms(state, 0)

    assert pins_right != pytest.approx(pins_left)
    # Turned, the body lies towards the near edge, so there is less board outside it.
    assert pins_left < pins_right


def test_the_edge_term_counts_the_printed_border_as_board() -> None:
    """A connector on the outermost hole of a board cut with a border is not at the edge
    of the board -- there are millimetres of substrate outside it, which is where the row
    numbers are printed and what a plug has to clear."""
    bordered = dataclasses.replace(BOARD, border_x_mm=3.0, border_y_mm=3.0)
    doc = dataclasses.replace(
        make_doc(components=(component("J1", "term", hole(0, 8)),)), board=bordered
    )
    state, scorer = _scorer_for(doc, LOOKUP, PlacementWeights())
    _off, _dead, gap = scorer.part_terms(state, 0)
    assert gap > 3.0

    flush = dataclasses.replace(
        make_doc(components=(component("J1", "term", hole(0, 8)),)), board=BOARD
    )
    flush_state, flush_scorer = _scorer_for(flush, LOOKUP, PlacementWeights())
    _off, _dead, flush_gap = flush_scorer.part_terms(flush_state, 0)
    assert flush_gap < gap


def test_a_connector_ends_up_against_the_edge_of_a_real_board() -> None:
    """The whole point, on the fixture that showed the old term failing: the NE555's
    four-pin header used to come out of a full run seven holes inside the board."""
    registry = footprint_lookup()
    doc = dataclasses.replace(golden_document("ne555"), conductors=())

    plan = plan_placement(doc, registry, PlacementOptions(seed=0))

    header = next(c for c in plan.document.components if c.ref == "J1")
    board = plan.document.board
    footprint = registry(header.footprint_id)
    assert footprint is not None
    # By its nearest pin, not its anchor: turned a quarter, a header's pins run from its
    # anchor INTO the board, and the end against the edge may be the last pin, not the first.
    holes_in = min(
        min(at.col, board.cols - 1 - at.col, at.row, board.rows - 1 - at.row)
        for _pin, at in all_pin_holes(header, footprint)
    )
    assert holes_in <= 1, f"J1 came out {holes_in} holes inside the board"


def test_settling_the_edge_never_makes_the_placement_worse() -> None:
    """It only ever pushes a connector outward, and only when the total does not go up --
    a tidy-up, not a second optimiser with an opinion of its own."""
    registry = footprint_lookup()
    doc = dataclasses.replace(golden_document("ne555"), conductors=())
    options = PlacementOptions(seed=0, iterations=3000, restarts=1, score_with_router=False)

    parts = _build_parts(doc, registry)
    state = _initial_state(doc, parts)
    nets, nets_of, _pin_nets = _build_nets(doc, parts)
    scorer = _make_scorer(doc.board, options.weights, nets, nets_of, None)
    movable = [position for position, part in enumerate(state.parts) if part.movable]
    _anneal(state, scorer, movable, doc, options, options.iterations or 0, options.seed)
    before = scorer.full(state).total(options.weights)

    _settle_edges(state, scorer, movable, options)

    assert scorer.full(state).total(options.weights) <= before + 1e-9


# ---------------------------------------------------------------------------
# The constructive arrangement
# ---------------------------------------------------------------------------


def arrangement_of(doc: PerfDocument, lookup: FootprintLookup = None):
    return arrange_document(doc, lookup or LOOKUP)


def test_an_arrangement_places_everything_it_is_given() -> None:
    doc = make_doc(
        components=(
            component("U1", "boxed", hole(0, 0)),
            component("R1", "fp2", hole(0, 0)),
            component("C1", "delicate", hole(0, 0)),
        ),
        nets=(net("n1", "SIG", "signal", (("U1", "1"), ("R1", "1"))),),
    )
    result = arrangement_of(doc)
    assert result.fits
    assert {p.ref for p in result.placements} == {"U1", "R1", "C1"}


def test_an_arrangement_leaves_no_two_parts_overlapping() -> None:
    """Every part in its own hole cells, with a hole of board between them -- which is
    what makes the arrangement a legal document rather than a suggestion."""
    registry = footprint_lookup()
    for name in ("ne555", "dense", "random-05"):
        doc = dataclasses.replace(golden_document(name), conductors=())
        placed = arrange_document(doc, registry)
        moved = commit(
            doc,
            MoveComponentsPayload(
                placements=tuple(
                    ComponentPlacement(id=p.id, anchor=p.anchor, rotation=p.rotation)
                    for p in placed.placements
                ),
                label="arranged",
            ),
        )
        errors = [
            v for v in run_drc(moved, registry) if v.severity == "error" and v.rule in PLACEMENT_ERRORS
        ]
        assert errors == [], f"{name}: {[v.message for v in errors]}"


def test_an_arrangement_is_the_same_every_time() -> None:
    registry = footprint_lookup()
    doc = dataclasses.replace(golden_document("dense"), conductors=())
    assert arrange_document(doc, registry) == arrange_document(doc, registry)


def test_an_arrangement_puts_the_connectors_on_the_edge() -> None:
    registry = footprint_lookup()
    doc = dataclasses.replace(golden_document("ne555"), conductors=())
    placed = arrange_document(doc, registry)

    header = next(p for p in placed.placements if p.ref == "J1")
    board = doc.board
    assert min(header.anchor.col, board.cols - 1 - header.anchor.col) == 0 or min(
        header.anchor.row, board.rows - 1 - header.anchor.row
    ) == 0


def test_an_arrangement_leaves_a_locked_part_where_it_is() -> None:
    doc = make_doc(
        components=(
            component("U1", "boxed", hole(9, 9), locked=True),
            component("R1", "fp2", hole(2, 2)),
        )
    )
    placed = arrangement_of(doc)
    assert {p.ref for p in placed.placements} == {"R1"}
    # ...and nothing is arranged on top of it.
    resistor = next(p for p in placed.placements if p.ref == "R1")
    assert not (9 <= resistor.anchor.col <= 12 and 9 <= resistor.anchor.row <= 12)


def test_a_ground_net_does_not_make_every_part_a_neighbour() -> None:
    """A rail touching everything says nothing about who wants to sit next to whom.

    Without the exclusion the ordering degenerates: every part is bonded to every other
    with the same weight, the tie-break takes over, and the arrangement is alphabetical
    again -- which is exactly what it exists to stop being.
    """
    refs = ["C1", "R1", "R2", "U1"]
    rail = net("n1", "GND", "ground", tuple((ref, "1") for ref in refs))
    signal = net("n2", "OUT", "signal", (("R2", "2"), ("U1", "2")))

    bonds = _adjacency((rail, signal), frozenset(refs))
    assert bonds["C1"] == {}
    assert bonds["R2"] == {"U1": 1}


def test_a_two_pin_power_net_is_still_a_bond() -> None:
    """The exclusion is about rails that reach everything, not about the word "power"."""
    bonds = _adjacency(
        (net("n1", "+5V", "power", (("U1", "8"), ("C1", "1"))),), frozenset({"U1", "C1"})
    )
    assert bonds["U1"] == {"C1": 1}


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Seeded 504.4 against unseeded 471.5 at these two seeds (ne555 184.4 / 154.1, dense "
        "30.8 / 29.1, random-09 26.7 / 25.9 at seed 0; every other pair ties). Over eight seeds "
        "it is a wash with a wide spread: these fixtures 2019.5 / 2080.7, Auto-place on the six "
        "examples 16279.9 / 16054.5 with the parts where they are and 16832.5 / 16725.7 with the "
        "biggest shoved into a corner, and one run anywhere from 19% better to 37% worse for "
        "the seed. Too close to drop the seeded restarts on, so they stay. Packing the lanes by "
        "body instead of courtyard was tried and is worse on every path (docs/ARCHITECTURE.md, "
        "'Placement is arranged first'). Strict, so the day these two seeds agree, this turns "
        "red and asks to be unmarked."
    ),
)
def test_the_constructive_seed_reaches_boards_the_annealer_does_not() -> None:
    """The case the constructive seed exists for.

    Every restart used to begin from the document's own placement, so the search only
    sampled basins around wherever the parts already were -- and on a board that is already
    a decent local minimum it can spend its whole budget without leaving one. The
    arrangement is a different basin entirely, and ``_pick_best`` routes both and keeps
    whichever actually builds cheaper.

    Measured over the fixtures in total rather than fixture by fixture, because on any one
    board the two starts can tie: what is being claimed is that having the second start
    available does not cost anything and sometimes wins.
    """
    registry = footprint_lookup()
    seeded_cost = unseeded_cost = 0.0
    for name in ("ne555", "dense", "random-05", "random-09"):
        doc = dataclasses.replace(golden_document(name), conductors=())
        for seed in (0, 1):
            seeded = plan_placement(doc, registry, PlacementOptions(seed=seed))
            unseeded = plan_placement(
                doc, registry, PlacementOptions(seed=seed, seed_from_arrangement=False)
            )
            seeded_cost += plan_autoroute(seeded.document, registry).summary.total_cost
            unseeded_cost += plan_autoroute(unseeded.document, registry).summary.total_cost

    assert seeded_cost <= unseeded_cost, f"{seeded_cost:.1f} seeded, {unseeded_cost:.1f} not"


def test_the_plan_is_never_worse_than_leaving_the_board_alone() -> None:
    """The promise a constructive seed would otherwise break.

    A seeded candidate is not descended from the user's board, so nothing stops it being
    worse than one -- which is why doing nothing is a candidate in its own right, routed
    alongside the rest.
    """
    registry = footprint_lookup()
    for name in ("ne555", "sparse", "random-05"):
        doc = dataclasses.replace(golden_document(name), conductors=())
        plan = plan_placement(doc, registry, PlacementOptions(seed=0))
        if plan.route_cost is None:
            continue
        assert plan.route_cost <= plan_autoroute(doc, registry).summary.total_cost + 1e-9


# ---------------------------------------------------------------------------
# Putting the design on the board
# ---------------------------------------------------------------------------

#: Tiny and quick: these tests are about which parts land and how, not about how good the
#: arrangement is.
_QUICK = PlacementOptions(seed=0, restarts=1, iterations=3000, score_with_router=False)


def _placement_errors(document: PerfDocument) -> list[DrcViolation]:
    return [
        v
        for v in run_drc(document, REGISTRY)
        if v.severity == "error" and v.rule in PLACEMENT_ERRORS
    ]


def _design(board: Board, resistors: int, dips: int) -> PerfDocument:
    parts = tuple(
        SchematicPart(id=f"p-R{i}", ref=f"R{i}", value="1k", footprint_id="r-axial-3")
        for i in range(1, resistors + 1)
    ) + tuple(
        SchematicPart(id=f"p-U{i}", ref=f"U{i}", value="x", footprint_id="dip-8")
        for i in range(1, dips + 1)
    )
    nets = (
        Net(
            id="n1",
            name="A",
            net_class="signal",
            nodes=tuple(NetNode(component_ref=part.ref, pin="1") for part in parts),
        ),
    )
    return dataclasses.replace(make_doc(board=board), parts=parts, nets=nets)


def test_placing_a_design_is_one_part_place() -> None:
    """What the window dispatches IS what was worked out: the payload through the bus
    gives exactly ``document``, and one undo takes the whole design back off the board."""
    doc = _design(dataclasses.replace(BOARD, cols=16, rows=10), resistors=3, dips=1)
    placed = place_design(doc, REGISTRY, _QUICK)
    assert placed.unplaced == ()
    bus = CommandBus(doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc)))
    result = bus.dispatch("part.place", placed.payload())
    assert result.ok, result.message
    assert bus.document == placed.document
    assert len(bus.document.components) == 4 and bus.document.parts == ()
    bus.undo()
    assert bus.document == doc


def test_what_the_arrangement_has_no_room_for_is_crowded_on_for_the_annealer() -> None:
    """THE reason ``place_design`` exists. The lanes ``arrange`` packs keep a hole between
    parts and a row between lanes, so on a small board they run out long before the board
    does -- here three of seven parts. They used to stay in the design with a count in the
    status bar, and a board the annealer lays out comfortably looked too small. Now they
    are put down where they overlap least and the annealer walks them clear."""
    doc = _design(dataclasses.replace(BOARD, cols=12, rows=8), resistors=6, dips=1)
    assert set(arrange_design(doc, REGISTRY).unplaced) == {"R5", "R6", "U1"}

    placed = place_design(doc, REGISTRY, _QUICK)

    assert placed.unplaced == ()
    assert placed.crowded == ("R5", "R6", "U1")
    assert placed.document.parts == ()
    assert _placement_errors(placed.document) == []


def test_a_part_the_annealer_cannot_legalise_is_left_in_the_design() -> None:
    """Nothing illegal is ever proposed. When the board really is too small, the parts in
    the most trouble go back to the design one at a time until what is left is legal --
    and they are named, because a board that leaves any behind is too small for it."""
    doc = _design(dataclasses.replace(BOARD, cols=12, rows=8), resistors=14, dips=3)

    placed = place_design(doc, REGISTRY, _QUICK)

    assert placed.unplaced
    assert {part.ref for part in placed.document.parts} == set(placed.unplaced)
    assert _placement_errors(placed.document) == []


def test_a_footprint_wider_than_the_board_is_left_in_the_design() -> None:
    """A DIP-40 is twenty holes long at every rotation. No crowding helps that."""
    doc = dataclasses.replace(
        make_doc(board=dataclasses.replace(BOARD, cols=10, rows=10)),
        parts=(SchematicPart(id="p-U1", ref="U1", value="x", footprint_id="dip-40"),),
    )
    placed = place_design(doc, REGISTRY, _QUICK)
    assert placed.unplaced == ("U1",) and placed.crowded == () and placed.placements == ()
    assert placed.document == doc


def test_placing_a_design_leaves_the_components_already_placed_alone() -> None:
    """Putting a design on the board is not rearranging it -- that is auto-place, with its
    own undo step. What is already down is locked for the anneal and stays where it was."""
    board = dataclasses.replace(BOARD, cols=16, rows=10)
    already = component("R9", "r-axial-3", hole(2, 2))
    doc = dataclasses.replace(_design(board, resistors=3, dips=1), components=(already,))
    placed = place_design(doc, REGISTRY, _QUICK)
    assert placed.unplaced == ()
    kept = next(c for c in placed.document.components if c.ref == "R9")
    assert kept == already


def test_placing_a_design_is_deterministic() -> None:
    doc = _design(dataclasses.replace(BOARD, cols=12, rows=8), resistors=6, dips=1)
    assert place_design(doc, REGISTRY, _QUICK) == place_design(doc, REGISTRY, _QUICK)


def test_placement_inputs_ignore_the_drawing_and_the_name() -> None:
    """The key a placement worked out earlier is reused by: blind to the sheet and to what
    a save changes, and to nothing else -- a net, the board or a part is a different
    question with a different answer."""
    from perfboard_studio.model import SymbolPlacement

    doc = _design(dataclasses.replace(BOARD, cols=12, rows=8), resistors=2, dips=1)
    key = placement_inputs(doc)
    assert placement_inputs(
        dataclasses.replace(
            doc,
            meta=DocumentMeta(name="renamed", created="x", modified="y"),
            sheet=(SymbolPlacement(id="p-R1", at=Point2(10.0, 10.0)),),
        )
    ) == key
    assert placement_inputs(dataclasses.replace(doc, nets=())) != key
    assert placement_inputs(dataclasses.replace(doc, board=dataclasses.replace(doc.board, cols=13))) != key
    assert placement_inputs(dataclasses.replace(doc, parts=doc.parts[:-1])) != key


# ---------------------------------------------------------------------------
# Which board to buy
# ---------------------------------------------------------------------------


def test_a_small_circuit_is_offered_a_small_board() -> None:
    doc = make_doc(
        components=(),
        nets=(net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),),
    )
    doc = dataclasses.replace(
        doc,
        parts=(
            SchematicPart(id="p1", ref="R1", value="10k", footprint_id="r-axial-3"),
            SchematicPart(id="p2", ref="R2", value="10k", footprint_id="r-axial-3"),
        ),
    )
    registry = footprint_lookup()
    suggestions = suggest_boards(doc.board, design_entries(doc), doc.nets, registry)
    best = recommended_board(suggestions)

    assert best is not None
    assert best.preset is min(
        (s.preset for s in suggestions if s.roomy),
        key=lambda p: p.width_mm * p.height_mm,
    )


def test_the_suggestions_only_offer_the_family_the_user_is_already_on() -> None:
    """A phenolic board and a plated double-sided one are different products. A size
    suggestion is not the place to change which one somebody bought."""
    registry = footprint_lookup()
    phenolic = dataclasses.replace(BOARD, single_sided=True, material="FR2")
    for board in (BOARD, phenolic):
        suggestions = suggest_boards(board, (), (), registry)
        assert suggestions
        assert all(s.board.single_sided == board.single_sided for s in suggestions)


def test_a_board_too_small_for_the_circuit_is_not_offered() -> None:
    """Twelve DIP-14s do not go on a 2 x 8 cm board, and saying they do would send
    somebody to buy the wrong thing."""
    registry = footprint_lookup()
    parts = tuple(
        SchematicPart(id=f"p{i}", ref=f"U{i}", value="", footprint_id="dip-14")
        for i in range(12)
    )
    doc = dataclasses.replace(make_doc(components=()), parts=parts)
    suggestions = suggest_boards(doc.board, design_entries(doc), doc.nets, registry)

    smallest = suggestions[0]
    assert not smallest.fits
    best = recommended_board(suggestions)
    assert best is not None and best.fits


def test_a_recommendation_leaves_room_to_wire_the_board() -> None:
    """The smallest board a circuit FITS on is not the smallest board worth buying: a
    board packed to its last hole has nowhere to run a solder trace."""
    registry = footprint_lookup()
    parts = tuple(
        SchematicPart(id=f"p{i}", ref=f"U{i}", value="", footprint_id="dip-8")
        for i in range(8)
    )
    doc = dataclasses.replace(make_doc(components=()), parts=parts)
    suggestions = suggest_boards(doc.board, design_entries(doc), doc.nets, registry)
    best = recommended_board(suggestions)

    assert best is not None and best.roomy
    tighter = [s for s in suggestions if s.fits and s.preset is not best.preset
               and s.preset.width_mm * s.preset.height_mm
               < best.preset.width_mm * best.preset.height_mm]
    assert all(not s.roomy for s in tighter)


# ---------------------------------------------------------------------------
# Holes nothing can be soldered into
# ---------------------------------------------------------------------------
#
# A finger is solid copper with no bore and a mounting bore has taken the pad. DRC calls a
# pin on either an ERROR, so a placement holding one is one this module should never have
# proposed -- and this is the one pair of terms in the cost function that pull against each
# other, because a finger strip runs along the board edge and the edge term is what pulls
# connectors towards it.


def stock_document(preset_name: str = "6 x 8 cm") -> PerfDocument:
    """A real product's grid and corner screws, with its strips laid ON the outermost holes.

    The stock boards' strips stand outside the grid and replace no hole, so the holes
    nothing can be soldered into are put back on purpose: they are what these tests are
    about, and any board with a strip on its holes has them. Taken from the preset as it
    is, every test here would pass with nothing to keep off."""
    from perfboard_studio.boardfamily import (
        STANDARD_PRESETS,
        board_from_preset,
        preset_edge_connectors,
        preset_mounting_holes,
    )

    preset = next(p for p in STANDARD_PRESETS if p.name == preset_name and not p.single_sided)
    board = board_from_preset(preset, BOARD)
    document = dataclasses.replace(
        make_doc(board=board),
        edge_connectors=tuple(
            dataclasses.replace(c, outside=False, finger_length=None, shape="rounded")
            for c in preset_edge_connectors(preset, board)
        ),
        mounting_holes=preset_mounting_holes(preset, board),
    )
    assert dead_keys(document), "these tests need holes nothing can be soldered into"
    return document


def dead_keys(document: PerfDocument) -> frozenset[str]:
    from perfboard_studio.geometry import unusable_holes

    return unusable_holes(document)


def pins_of(document: PerfDocument, lookup: FootprintLookup) -> set[str]:
    holes: set[str] = set()
    for placed in document.components:
        footprint = lookup(placed.footprint_id)
        if footprint is None:
            continue
        for _pin, at in all_pin_holes(placed, footprint):
            holes.add(f"{at.col},{at.row}")
    return holes


def test_a_pin_with_no_pad_under_it_makes_the_placement_illegal() -> None:
    """``is_legal`` has to agree with DRC about what an error is, or the annealer hands
    back boards the checker refuses."""
    registry = footprint_lookup()
    document = stock_document()
    dead = sorted(dead_keys(document))[0]
    col, _, row = dead.partition(",")
    document = dataclasses.replace(
        document,
        components=(
            ComponentInstance(
                id="c-j1", ref="J1", value="", footprint_id="hdr-1x1",
                anchor=hole(int(col), int(row)),
            ),
        ),
    )
    state, scorer = _scorer_for(document, registry, PlacementWeights())

    cost = scorer.full(state)
    assert cost.dead_pins == 1
    assert not cost.is_legal


def test_the_placer_keeps_the_connector_off_the_finger_strip() -> None:
    """The case the term exists for, end to end, on a board a supplier sells."""
    registry = footprint_lookup()
    document = dataclasses.replace(
        stock_document(),
        components=(
            ComponentInstance(id="c-j1", ref="J1", value="", footprint_id="hdr-1x4",
                              anchor=hole(2, 1)),
            ComponentInstance(id="c-r1", ref="R1", value="", footprint_id="r-axial-3",
                              anchor=hole(4, 6)),
            ComponentInstance(id="c-r2", ref="R2", value="", footprint_id="r-axial-3",
                              anchor=hole(10, 6)),
        ),
        nets=(net("n1", "SIG", "signal", (("J1", "1"), ("R1", "1"), ("R2", "1"))),),
    )
    dead = dead_keys(document)

    plan = plan_placement(document, registry, PlacementOptions(seed=0))

    assert plan.after.dead_pins == 0
    assert not (pins_of(plan.document, registry) & dead)


def test_the_arrangement_keeps_off_them_before_the_annealer_runs() -> None:
    """The constructive placer reserves them like any other occupied cell, so the board it
    lays out is already legal."""
    registry = footprint_lookup()
    document = dataclasses.replace(
        stock_document(),
        parts=(
            SchematicPart(id="p1", ref="J1", value="", footprint_id="screw-terminal-2"),
            SchematicPart(id="p2", ref="J2", value="", footprint_id="hdr-1x4"),
            SchematicPart(id="p3", ref="U1", value="", footprint_id="dip-8"),
        ),
    )
    dead = dead_keys(document)

    placed = arrange_design(document, registry)
    assert placed.fits

    footprints = {part.id: part.footprint_id for part in document.parts}
    on_board = dataclasses.replace(
        document,
        components=tuple(
            ComponentInstance(
                id=entry.id, ref=entry.ref, value="",
                footprint_id=footprints[entry.id],
                anchor=entry.anchor, rotation=entry.rotation,
            )
            for entry in placed.placements
        ),
    )
    assert not (pins_of(on_board, registry) & dead)


# ---------------------------------------------------------------------------
# The fast paths score exactly what the slow ones did
# ---------------------------------------------------------------------------

EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples"


def _every_pair_local(scorer, state, positions) -> float:
    """``_Scorer.local`` as it was before it skipped the pairs nowhere near each other: the
    same sum, asking EVERY pair. The reference the fast path is held to."""
    moved = set(positions)
    weights = scorer.weights
    total = 0.0
    seen_nets: set[int] = set()
    for position in positions:
        for net_id in scorer.nets_of[position]:
            if net_id in seen_nets:
                continue
            seen_nets.add(net_id)
            net_hpwl, net_align = scorer.net_terms(state, net_id)
            total += weights.hpwl * net_hpwl + weights.alignment * net_align
    for position in positions:
        off, dead, edge = scorer.part_terms(state, position)
        total += weights.off_board * off + weights.dead_hole * dead + weights.edge * edge
        over, overhang = scorer.overhang_terms(state, position)
        if over:
            total += weights.overhang_part * over + weights.overhang * overhang
        run = scorer.entry_run(state, position)
        if run:
            total += weights.entry * run
        if scorer.entry_inward(state, position):
            total += weights.entry_faces_in
        plug = scorer.plug_run(state, position)
        if plug:
            total += weights.plug * plug
        covered, reach = scorer.mount_terms(state, position)
        if covered:
            total += weights.mount_part * covered + weights.mount * reach
    for a in positions:
        for b in range(len(state.parts)):
            if b == a or (b in moved and b < a):
                continue
            touching, overlap, heat = scorer.pair_terms(state, a, b)
            total += (
                weights.overlap_pair * touching
                + weights.overlap_area * overlap
                + weights.heat * heat
            )
            blocked = scorer.entry_pair(state, a, b)
            if blocked:
                total += weights.entry_blocked * blocked
    # A module's term after every other pair term, as ``local`` adds it, and of every pair.
    for a in positions:
        for b in range(len(state.parts)):
            if b == a or (b in moved and b < a):
                continue
            under = scorer.under_pair(state, a, b)
            if under:
                total += weights.under_module * under
            plugs = scorer.plug_pair(state, a, b)
            if plugs:
                total += weights.usb_blocked * plugs
    # And the wires of the parts off the board after those.
    for a in positions:
        for b in range(len(state.parts)):
            if b == a or (b in moved and b < a):
                continue
            wires = scorer.wires_pair(state, a, b)
            if wires and weights.wire_over:
                total += weights.wire_over * wires
    return total


@pytest.mark.parametrize("name", ["atmega328-relay", "nano-relay", "lm317-supply", "led-heart-555"])
def test_a_move_is_scored_exactly_as_asking_every_pair_would_score_it(name: str) -> None:
    """``local`` does not ask about a pair whose courtyards are apart, that is no heat pair
    and that has no wire entry, because every term of such a pair is exactly zero -- and
    skipping a zero leaves the sum bit for bit where it was, which is what keeps every
    placement the placer has ever produced where it was. Held to the float, on boards with
    terminals, a regulator beside capacitors and round courtyards, over moves that overlap
    parts as often as they separate them."""
    doc = persist.deserialize_document(
        (EXAMPLES_DIR / f"{name}.perf").read_text(encoding="utf-8")
    ).document
    lookup = footprint_lookup()
    parts = _build_parts(doc, lookup)
    nets, nets_of, pin_nets = _build_nets(doc, parts)
    strips = _build_strips(doc, parts, pin_nets)
    state = _initial_state(doc, parts, strips)
    scorer = _make_scorer(
        doc.board,
        dataclasses.replace(DEFAULT_PLACEMENT_OPTIONS.weights, wire_over=WIRE_OVER),
        nets,
        nets_of,
        strips,
        _dead_hole_keys(doc),
        doc.mounting_holes,
    )
    movable = [position for position, part in enumerate(state.parts) if part.movable]
    rng = random.Random(7)
    checked = 0
    # Six hundred tries for three hundred moves: on a small stock board a good share of
    # proposals has nowhere to go and is not a move at all.
    for _ in range(600):
        proposal = _propose(rng, state, movable, 6, DEFAULT_PLACEMENT_OPTIONS)
        if proposal is None:
            continue
        positions, placements = proposal
        assert scorer.local(state, positions) == _every_pair_local(scorer, state, positions)
        for position, (col, row, rot) in zip(positions, placements, strict=True):
            state.set_placement(position, col, row, rot)
        assert scorer.local(state, positions) == _every_pair_local(scorer, state, positions)
        checked += 1
    assert checked > 300


def _wires_over_parts(doc: PerfDocument) -> int:
    """The (wire, part) pairs where a wire to a part off the board lies over another part,
    counted on the wires both views draw."""
    lookup = footprint_lookup()
    bodies = []
    for comp in doc.components:
        footprint = lookup(comp.footprint_id)
        assert footprint is not None
        if footprint.body.archetype != "flying-leads":
            bodies.append(placed_body_box(comp, footprint, doc.board))
    over = 0
    for comp in doc.components:
        footprint = lookup(comp.footprint_id)
        assert footprint is not None
        if footprint.body.archetype != "flying-leads":
            continue
        for _pin, points in flying_lead_routes(comp, footprint, doc.board, 6.0):
            bands = []
            for start, end in pairwise(points[:-1]):
                run = math.hypot(end.x - start.x, end.y - start.y)
                aside = FLYING_LEAD_LANE_MM / 2 / run
                off_x, off_y = (end.y - start.y) * aside, (start.x - end.x) * aside
                bands.append([
                    Point2(start.x + off_x, start.y + off_y), Point2(end.x + off_x, end.y + off_y),
                    Point2(end.x - off_x, end.y - off_y), Point2(start.x - off_x, start.y - off_y),
                ])
            for x0, x1, y0, y1 in bodies:
                body = [Point2(x0, y0), Point2(x1, y0), Point2(x1, y1), Point2(x0, y1)]
                over += any(convex_polygons_overlap(band, body, 0.0) for band in bands)
    return over


def _ready_circuit(circuit: str, cols: int, rows: int) -> PerfDocument:
    doc = create_empty_document(DocumentMeta(name="Pedal", created="", modified=""))
    doc = dataclasses.replace(doc, board=dataclasses.replace(doc.board, cols=cols, rows=rows))
    bus = CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))
    snippet = next(s for s in BUILTIN_SNIPPETS if s.id == circuit)
    assert bus.dispatch("snippet.insert", plan_insert_snippet(doc, snippet)).ok
    return bus.document


def test_the_wires_counted_over_parts_are_the_ones_drawn() -> None:
    """Over moves of the booster's parts and turns of its jacks, whose wires step aside for
    one another where a row of pads points at its edge."""
    lookup = footprint_lookup()
    doc = place_design(
        _ready_circuit("guitar-booster", 24, 18), lookup,
        dataclasses.replace(DEFAULT_PLACEMENT_OPTIONS, iterations=300, restarts=1),
    ).document
    parts = _build_parts(doc, lookup)
    nets, nets_of, _pins = _build_nets(doc, parts)
    scorer = _make_scorer(doc.board, DEFAULT_PLACEMENT_OPTIONS.weights, nets, nets_of, None)
    state = _initial_state(doc, parts)
    movable = [position for position, part in enumerate(state.parts) if part.movable]
    rng = random.Random(3)
    seen = set()
    for _ in range(150):
        proposal = _propose(rng, state, movable, 8, DEFAULT_PLACEMENT_OPTIONS)
        if proposal is None:
            continue
        for position, (col, row, rot) in zip(*proposal, strict=True):
            state.set_placement(position, col, row, rot)
        stood = dataclasses.replace(doc, components=tuple(
            dataclasses.replace(
                doc.components[part.doc_index], anchor=HoleCoord(state.col[k], state.row[k]), rotation=state.rot[k] * 90
            )
            for k, part in enumerate(state.parts)
        ))
        counted = scorer.full(state).wires_over
        assert counted == _wires_over_parts(stood)
        seen.add(counted)
    assert len(seen) > 5, seen


def test_the_wires_of_a_ready_pedal_lie_over_none_of_its_parts() -> None:
    """The footswitch's five wires ran over the distortion's LED and hid it. Nothing else
    about a board says so: it routed as cheaply as the one without."""
    lookup = footprint_lookup()
    design = _ready_circuit("guitar-booster", 20, 14)
    # Without the second try, five wires of this one lie over a part.
    placed = place_design(design, lookup, dataclasses.replace(DEFAULT_PLACEMENT_OPTIONS, seed=3))
    assert not placed.unplaced and placed.plan is not None
    assert placed.plan.after.wires_over == 0 == _wires_over_parts(placed.document)


def test_a_parts_pins_follow_it_when_it_moves() -> None:
    """The pin holes are remembered between moves, so the one thing that moves a part has
    to forget them -- a stale answer here is a collision counted in the wrong hole."""
    doc = golden_document("ne555")
    parts = _build_parts(doc, footprint_lookup())
    state = _initial_state(doc, parts)
    before = state.pins(0)
    col, row, rot = state.col[0], state.row[0], state.rot[0]
    state.set_placement(0, col + 2, row + 1, rot)
    assert state.pins(0) == tuple((c + 2, r + 1) for c, r in before)
    state.set_placement(0, col, row, rot)
    assert state.pins(0) == before
