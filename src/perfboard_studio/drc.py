"""Design Rule Checker (PLAN.md §5.2).

Ported from packages/core/src/drc.ts. This is where Perfboard Studio earns its keep: a
general PCB tool has no idea what "dragging solder along a trace" means, so it
cannot warn about the failure modes that actually sink a perfboard build. The
rules here fall into two groups:

 - ERRORS: things that are simply wrong regardless of board type -- overlapping
   bodies, off-board placement, two pins in one hole, accidental crossings, and a
   solder-trace path that breaks the orthogonal-chain invariant (geometry.py).
 - WARNINGS: perfboard-specific physical risk, straight out of PLAN.md §4.6 -- the
   ~0.6 mm neighbour-pad bridging risk (§5.2 R5', the single most valuable rule in
   this file), phenolic pad-lifting, solder-trace feasibility, current capacity
   with an actual resistance/voltage-drop estimate (and, for a wire, its gauge),
   a wire too thick to go through the board's holes, mains creepage, lead-bend
   reliability, and a minimal "pin touches nothing" connectivity check (full LVS
   is lvs.py's job, not this module's).

The last three rules are the ones a top-down view cannot see, and they are why the
3D view is a checking tool rather than a picture (PLAN.md §8.4): a part too tall for
its case, a jumper trapped under a body, and a part cooking its neighbour all look
perfectly fine from directly above.

Pure and deterministic: no I/O, no clock, no randomness. `run_drc` sorts its
output so two calls on the same document always return the same list, in the
same order -- see `_violation_sort_key`.

This module does not reimplement hole maths or connectivity: adjacency, path
validation and placement transforms come from geometry.py, and "what's actually
electrically connected" comes from connectivity.py's union-find. Duplicating
either here would be exactly the kind of drift the TypeScript-to-Python port is
supposed to eliminate, not reintroduce.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .breadboard import (
    RAIL_CLASS,
    has_breadboard_pattern,
    has_hole,
    is_breadboard,
    rail_of,
    rail_takes,
)
from .connectivity import FootprintLookup, PhysicalNet, PhysicalPinRef, extract_physical_nets
from .footprints import (
    SUPERSEDED_FOOTPRINTS,
    WIRE_ENTRY_CLEARANCE_MM,
    RaisedBoard,
    body_is_round,
    edge_box,
    entry_corridor,
    plug_room,
    raised_board,
    replacement_moves_pins,
    wire_entry,
)
from .geometry import (
    BODY_OVERHANG_TOLERANCE_MM,
    PLAIN_SOLDER_SPAN_MM,
    TOUCHING_MM,
    FingerCell,
    all_pin_holes,
    board_outline_mm,
    bodies_clash,
    body_gap_mm,
    box_centre_distance_mm,
    bridge_gap_mm,
    consumed_holes,
    convex_polygons_overlap,
    copper_gap_mm,
    edge_connector_holes,
    edge_overhangs_mm,
    entry_blocked_by,
    entry_faces_away,
    entry_side,
    finger_cells,
    finger_holds,
    fits_under_raised_board,
    format_hole,
    hangs_over_edge,
    hole_key,
    hole_to_mm,
    holeless_positions,
    holes_under_line,
    is_axis_aligned_box,
    is_inside_board,
    manhattan,
    mounting_bore_consumes,
    mounting_bore_crosses_run,
    mounting_head_covers_box,
    mounting_head_covers_run,
    mounting_hole_centre_mm,
    neighbors4,
    neighbour_axis,
    on_edge_reach_mm,
    path_length_mm,
    paths_cross,
    pin_hole,
    point_under_body,
    stands_under_raised_board,
    substrate_edges_mm,
    transform_offset,
    turned_box,
    undrilled_holes,
    validate_orthogonal_chain,
)
from .model import (
    HEAT_CLEARANCE_MM,
    HEAT_SOURCE_ARCHETYPES,
    SEATED_ARCHETYPES,
    Board,
    BoardMaterial,
    BoardSide,
    ComponentId,
    ComponentInstance,
    ConductorId,
    Footprint,
    HoleCoord,
    LeadBendConductor,
    Net,
    NetClass,
    NetId,
    PerfDocument,
    Point2,
    SolderBuildup,
    SolderTraceConductor,
    WireConductor,
    contacts_every_path_hole,
    has_component_side_copper,
    is_crossing_blocked,
    is_heat_pair,
    is_solder_trace,
)
from .occupancy import build_occupancy, pins_under_own_body
from .occupancy import placed_body_box as placed_body_box
from .stripboard import cut_holes, is_stripboard
from .wiregauge import (
    HEAVIEST_AWG,
    WIRE_CURRENT_DENSITY_A_PER_MM2,
    awg_area_mm2,
    awg_diameter_mm,
    cut_gauge_awg,
    fits_hole,
    minimum_awg_for_current,
    wire_capacity_a,
)

# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------

type DrcSeverity = Literal["error", "warning"]


@dataclass(frozen=True, slots=True)
class DrcViolation:
    """One design-rule violation.

    ``component_ids``/``conductor_ids`` default to an empty tuple rather than
    ``None`` -- unlike the TypeScript source (where the fields are optional and
    simply omitted), there is no meaningful difference here between "not
    supplied" and "supplied empty": no rule ever emits an empty-but-present id
    list, and the golden fixtures serialise an absent field as ``[]`` anyway
    (see tools/diffcheck/generate.mjs), so a plain empty-tuple default matches
    both the TS semantics and the wire format with less machinery.
    """

    #: Stable, kebab-case rule id, e.g. 'solder-trace-proximity'. Never renamed.
    rule: str
    severity: DrcSeverity
    #: Human-readable. Names holes via format_hole ("C7"), the language the
    #: soldering guide speaks.
    message: str
    holes: tuple[HoleCoord, ...]
    component_ids: tuple[ComponentId, ...] = ()
    conductor_ids: tuple[ConductorId, ...] = ()


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DrcOptions:
    """Tunable DRC thresholds.

    Every field is a physically-reasoned default, not an arbitrary number --
    the comment above each one is the reasoning, carried over from
    packages/core/src/drc.ts's DEFAULT_DRC_OPTIONS. There the type is a
    ``Partial<DrcOptions>``-accepting merge over defaults; the Python port skips
    reimplementing a partial-merge protocol and instead expects callers who want
    an override to build a full ``DrcOptions`` via
    ``dataclasses.replace(DEFAULT_DRC_OPTIONS, ...)``, which is the idiomatic
    equivalent and needs no extra code here.
    """

    #: Pure `solder-trace` pad count above which R5'' (pad-lifting risk) fires,
    #: but only on FR-2/FR-1 phenolic board (PLAN.md §5.2 R5''). Default 6:
    #: PLAN's own worked example table stops at 10 pads, and field reports of
    #: pad lift on cheap phenolic cluster around sustained iron dwell needed to
    #: bridge more than half a dozen joints in one continuous pour.
    pad_lifting_max_solder_trace_pads: int

    #: Pure `solder-trace` pad count above which R5''' (feasibility) fires,
    #: regardless of board material -- even FR-4 pads eventually fail
    #: mechanically on a pure-solder run. Default 6, matching PLAN.md §5.2 R5'''
    #: ("5-6 pad" guidance).
    solder_trace_feasibility_max_pads: int

    #: Estimated solder cross-section per buildup level, in mm². PLAN.md §4.6:
    #: "light / normal / heavy -> roughly 0.15 / 0.3 / 0.6 mm² of solder." These
    #: are rough fillet-volume estimates, not a measured standard -- hence a
    #: documented, overridable default rather than a hard-coded constant.
    solder_buildup_area_mm2: dict[SolderBuildup, float]

    #: Solder resistivity in µΩ·cm. Default 15 (Sn63Pb37, per PLAN.md §4.6) --
    #: about 8-9x copper's 1.68 µΩ·cm, which is exactly why a spine matters.
    solder_resistivity_u_ohm_cm: float

    #: Copper resistivity in µΩ·cm. Default 1.68, the standard textbook value.
    copper_resistivity_u_ohm_cm: float

    #: Current-capacity rule of thumb, in A/mm², applied to the estimated
    #: cross-section. Default 5: below the ~6-10 A/mm² commonly quoted for
    #: copper hookup wire in free air, derated because solder melts at ~183 degC
    #: (vs copper's ~1085 degC) and a perfboard has no copper pour to act as a
    #: heatsink -- deliberately conservative so the warning fires before a joint
    #: gets uncomfortably hot, not after.
    max_current_density_a_per_mm2: float

    #: The same rule for a WIRE, in A/mm² of copper. Default 10: the argument, and why it
    #: is twice the solder figure above, is at wiregauge.WIRE_CURRENT_DENSITY_A_PER_MM2 --
    #: the router and the build guide choose a gauge from that same number, so a wire
    #: either of them names is one this rule accepts. Overriding it here moves the guide
    #: too (it passes these options through) but not the router, which has no options to
    #: be handed; a gauge the router wrote is measured against whatever this says.
    max_wire_current_density_a_per_mm2: float

    #: Net voltage (V) above which R7 (creepage) starts checking adjacency to
    #: other nets. Default 300: PLAN.md §5.2 R7 and §4.6 both cite 2.54 mm hole
    #: spacing as "around the practical limit" for mains-level work.
    creepage_voltage_threshold_v: float

    #: Lead-bend length (Manhattan distance between its two contact holes, in
    #: hole pitches) above which R10 fires. Default 4: a bent lead longer than
    #: that has enough unsupported span to fatigue or short against a
    #: neighbouring part under handling.
    max_lead_bend_holes: int

    #: Body-centre spacing (mm) below which rule 13 reports a heat source sitting
    #: next to a heat-sensitive part. Defaults to model.HEAT_CLEARANCE_MM, which
    #: is the same number placer.py prices into the arrangement it searches for:
    #: two numbers here would mean the optimiser separating parts to a standard
    #: this file then declines to confirm, or clearing a warning it then reports.
    heat_clearance_mm: float


DEFAULT_DRC_OPTIONS: DrcOptions = DrcOptions(
    pad_lifting_max_solder_trace_pads=6,
    solder_trace_feasibility_max_pads=6,
    solder_buildup_area_mm2={"light": 0.15, "normal": 0.3, "heavy": 0.6},
    solder_resistivity_u_ohm_cm=15.0,
    copper_resistivity_u_ohm_cm=1.68,
    max_current_density_a_per_mm2=5.0,
    max_wire_current_density_a_per_mm2=WIRE_CURRENT_DENSITY_A_PER_MM2,
    creepage_voltage_threshold_v=300.0,
    max_lead_bend_holes=4,
    heat_clearance_mm=HEAT_CLEARANCE_MM,
)

# ---------------------------------------------------------------------------
# Small local helpers
# ---------------------------------------------------------------------------

#: Alias kept for parity with drc.ts's `safeHoleRef`: every message in this file
#: names holes via format_hole, which degrades gracefully (rather than raising)
#: on the negative/off-board coordinates several of these rules exist to report.
_safe_hole = format_hole

#: How a substrate is SPELLED in prose. ``Board.material`` is an enum value ("FR2"), and
#: printing it raw put "FR2" in a DRC message four lines from the word "FR-4" in the same
#: sentence. The build guide's own prose (guide.py's IRON_BY_MATERIAL notes) writes the
#: hyphenated form, so that is the one every message uses; guide_export.py's header reads
#: this table rather than keeping a second copy of it.
MATERIAL_LABELS: dict[BoardMaterial, str] = {"FR4": "FR-4", "FR2": "FR-2", "FR1": "FR-1"}


def _conductor_ends(path: Sequence[HoleCoord], *, board: Board | None) -> str:
    """``"(C7 to H7)"`` -- how a conductor is named in a message.

    Every other DRC message names what it is about by its ADDRESS. A bare conductor id
    ("cond-7") is a document-internal handle that nothing at the bench can look up, so the
    rules that had only the id now carry the ends as well.
    """
    if not path:
        return "(no path)"
    return f"({_safe_hole(path[0], board)} to {_safe_hole(path[-1], board)})"


def _node_side_key(hole: HoleCoord, side: BoardSide) -> str:
    """String key for a (hole, side) node -- the same identity connectivity.py unions on."""
    return f"{hole_key(hole)}@{side}"


def _build_node_net_index(nets: Sequence[PhysicalNet]) -> dict[str, PhysicalNet]:
    """Index from (hole, side) to the PhysicalNet occupying it, built once and reused."""
    index: dict[str, PhysicalNet] = {}
    for net in nets:
        for node in net.nodes:
            index[_node_side_key(node.hole, node.side)] = net
    return index


def _build_conductor_net_index(nets: Sequence[PhysicalNet]) -> dict[ConductorId, str]:
    """Index from conductor id to the id of the PhysicalNet it participates in."""
    index: dict[ConductorId, str] = {}
    for net in nets:
        for conductor_id in net.conductor_ids:
            index[conductor_id] = net.id
    return index


def _physical_net_for_pin(
    nets: Sequence[PhysicalNet], pin: PhysicalPinRef
) -> PhysicalNet | None:
    for net in nets:
        if any(p.component_ref == pin.component_ref and p.pin == pin.pin for p in net.pins):
            return net
    return None


@dataclass(frozen=True, slots=True)
class TraceElectrical:
    """A solder trace's estimated electrical behaviour.

    Public because the build guide quotes these numbers back to the user as a measurable
    expectation ("this rail should read about 1.4 mOhm end to end"), and a guide that
    computed them its own way would eventually disagree with the DRC warning printed two
    lines above it.
    """

    length_mm: float
    #: Solder fillet plus any spine copper. Sizes the ampacity estimate.
    cross_section_mm2: float
    capacity_a: float
    resistance_ohm: float
    #: Only when the net declares a current.
    drop_v: float | None
    loss_w: float | None


def trace_electrical(
    conductor: SolderTraceConductor,
    board: Board,
    current_a: float | None = None,
    options: DrcOptions = DEFAULT_DRC_OPTIONS,
) -> TraceElectrical:
    """Length, cross-section, capacity and resistance of one solder trace.

    Extracted from rule 9 so that rule and the build guide share one model. The wired case
    is two resistors in parallel -- the solder fillet and the copper spine are bonded over
    the same length and both carry current -- which is the physically correct treatment and
    is slightly more optimistic than PLAN.md Sec 4.6's own worked example, which
    approximates it by the spine alone (~1.3 mOhm here against the plan's quoted ~1.5).
    """
    length_mm = path_length_mm(conductor.path, board)
    buildup_area = options.solder_buildup_area_mm2[conductor.buildup]
    spine = conductor.spine
    spine_area_mm2 = math.pi * (spine.gauge / 2) ** 2 if spine is not None else 0.0
    cross_section_mm2 = buildup_area + spine_area_mm2

    solder_r = _resistance_ohm(options.solder_resistivity_u_ohm_cm, length_mm, buildup_area)
    total_r = solder_r
    if spine is not None:
        copper_r = _resistance_ohm(
            options.copper_resistivity_u_ohm_cm, length_mm, spine_area_mm2
        )
        total_r = (solder_r * copper_r) / (solder_r + copper_r)

    drop_v = current_a * total_r if current_a is not None else None
    loss_w = current_a * drop_v if current_a is not None and drop_v is not None else None
    return TraceElectrical(
        length_mm=length_mm,
        cross_section_mm2=cross_section_mm2,
        capacity_a=cross_section_mm2 * options.max_current_density_a_per_mm2,
        resistance_ohm=total_r,
        drop_v=drop_v,
        loss_w=loss_w,
    )


def _resistance_ohm(resistivity_u_ohm_cm: float, length_mm: float, area_mm2: float) -> float:
    """R = resistivity * length / area, in Ohms. resistivity given in µOhm*cm.

    ρ[µΩ·cm] -> ρ[Ω·mm]: R[Ω] = ρ[Ω·cm] * L[cm] / A[cm²]
      = (ρ_uOhmCm * 1e-6) * (L_mm / 10) / (A_mm2 / 100) = ρ_uOhmCm * 1e-5 * L_mm / A_mm2
    Verified against PLAN.md §4.6's worked example: 15 µΩ·cm, 25.4 mm, 0.3 mm² -> 12.7 mΩ
    (≈13 mΩ quoted).
    """
    if area_mm2 <= 0:
        return math.inf
    resistivity_ohm_mm = resistivity_u_ohm_cm * 1e-5
    return (resistivity_ohm_mm * length_mm) / area_mm2


# ---------------------------------------------------------------------------
# Rule 1 -- component body overlap (error)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Aabb:
    min_x: float
    max_x: float
    min_y: float
    max_y: float


def _component_courtyard(
    component: ComponentInstance, footprint: Footprint, board: Board
) -> tuple[Point2, ...]:
    """A component's courtyard outline placed on the board, in board-space mm.

    The COURTYARD, not the body: `footprints.py` pads it by `COURTYARD_MARGIN_MM` on
    every side, so two of these touching means the parts still have their clearance.
    """
    anchor_mm = hole_to_mm(component.anchor, board)
    placed: list[Point2] = []
    for p in footprint.body_outline:
        tx, ty = transform_offset(p.x, p.y, component.rotation, component.mirrored)
        placed.append(Point2(anchor_mm.x + tx, anchor_mm.y + ty))
    return tuple(placed)


def _aabb_of(points: Sequence[Point2]) -> _Aabb:
    xs = [p.x for p in points]
    ys = [p.y for p in points]
    return _Aabb(min(xs), max(xs), min(ys), max(ys))


def _component_aabb(
    component: ComponentInstance, footprint: Footprint, board: Board
) -> _Aabb | None:
    """The courtyard's bounding box, for the two rules that want a box and not a shape.

    `heat-proximity` measures between box CENTRES -- and must keep doing exactly that,
    because `placer` measures the same pair the same way and the two are not allowed to
    disagree -- and `mounting-hole-clearance` asks for the nearest point of a part to a
    screw. Neither is asking whether two shapes intersect, which is the question
    :func:`_courtyards_overlap` had to get exact.
    """
    if len(footprint.body_outline) == 0:
        return None
    return _aabb_of(_component_courtyard(component, footprint, board))


def courtyard_box(
    component: ComponentInstance, footprint: Footprint, board: Board
) -> tuple[float, float, float, float] | None:
    """A placed part's courtyard box as (min x, min y, max x, max y), board mm: what body
    overlap measures a rectangle by, for a caller looking for room rather than judging it
    (a paste). Exact for the 53 rectangles and generous for the 8 round courtyards."""
    box = _component_aabb(component, footprint, board)
    return None if box is None else (box.min_x, box.min_y, box.max_x, box.max_y)


def _aabb_overlap(a: _Aabb, b: _Aabb) -> bool:
    return (min(a.max_x, b.max_x) - max(a.min_x, b.min_x) > TOUCHING_MM
            and min(a.max_y, b.max_y) - max(a.min_y, b.min_y) > TOUCHING_MM)


@dataclass(frozen=True, slots=True)
class _Courtyard:
    """One placed courtyard, with the two facts the overlap test needs about it."""

    points: tuple[Point2, ...]
    box: _Aabb
    #: Whether the box IS the polygon, in which case the cheap test is the exact one.
    is_box: bool


def _courtyards_overlap(a: _Courtyard, b: _Courtyard) -> bool:
    """Whether two placed courtyards share any area. Strict: touching is not overlapping.

    THREE PATHS, and which one a pair takes is the whole story of this rule.

    The bounding boxes are tried first because they reject most pairs on a real board for
    four comparisons. Then: a part turns only by a multiple of 90 degrees, so a
    RECTANGULAR courtyard is never rotated out of axis alignment -- for two of those the
    box is not an approximation of the polygon, it IS the polygon, and the answer is
    already exact. That covers 53 of the 61 generated footprints, and it is deliberately
    the same arithmetic as before rather than the general test applied to a special case:
    the separating-axis projections multiply by an edge length, and scaling can collapse
    two floats that differed, which would move the verdict on a pair overlapping by one
    ULP. `placer` prices exactly this predicate and packs parts until their courtyards
    meet, so that pair is not hypothetical.

    Only the circular courtyards -- the electrolytics and the LEDs, a 24-gon from
    `footprints._circle_outline` -- reach the exact test, and only they ever needed it: a
    box is 29% more area than the circle inside it, all of it in the corners, so a
    rectangle clipping the corner of a circle was reported as an overlap where the parts
    genuinely clear each other. Measured across the 15 golden fixtures: 41 hits, 39 of
    them real. The other two (`random-02`, X3 against X6, and a pair on `random-03` that
    meets edge to edge, see ``geometry.TOUCHING_MM``) are deliberate, recorded divergences
    from the TypeScript engine this one is a port of -- `DIVERGES_FROM_TYPESCRIPT` in
    `tests/test_drc.py` names them rather than letting them slip past the differential
    proof unremarked.
    """
    if not _aabb_overlap(a.box, b.box):
        return False
    if a.is_box and b.is_box:
        return True
    return convex_polygons_overlap(a.points, b.points)


def _check_component_body_overlap(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    if doc.body_clearance_mm is not None:
        return _check_body_clearance(doc, lookup, doc.body_clearance_mm)
    courtyards: list[tuple[ComponentInstance, Footprint, _Courtyard]] = []
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None or len(footprint.body_outline) == 0:
            continue
        points = _component_courtyard(component, footprint, doc.board)
        courtyards.append(
            (
                component,
                footprint,
                _Courtyard(
                    points=points, box=_aabb_of(points), is_box=is_axis_aligned_box(points)
                ),
            )
        )

    violations: list[DrcViolation] = []
    for (a_component, a_footprint, a_yard), (b_component, b_footprint, b_yard) in (
        itertools.combinations(courtyards, 2)
    ):
        if a_component.side != b_component.side:
            # The board is between them. What one on the solder side does to the joints
            # and the copper on that face is ``copper-under-body``'s.
            continue
        if not _courtyards_overlap(a_yard, b_yard):
            continue
        if fits_under(a_component, a_footprint, b_component, b_footprint, doc.board) or (
            fits_under(b_component, b_footprint, a_component, a_footprint, doc.board)
        ):
            # In the air over the other, not in its way; ``under-module`` names a part the
            # board covers.
            continue
        violations.append(
            DrcViolation(
                rule="component-body-overlap",
                severity="error",
                message=(
                    f"Component {a_component.ref} (anchored at {_safe_hole(a_component.anchor, doc.board)}) and "
                    f"{b_component.ref} (anchored at {_safe_hole(b_component.anchor, doc.board)}) have overlapping "
                    f"body outlines."
                ),
                holes=(a_component.anchor, b_component.anchor),
                component_ids=(a_component.id, b_component.id),
            )
        )
    return violations


@dataclass(frozen=True, slots=True)
class _PlacedBody:
    """One part as a body clearance judges it: its real body on the board, whether that is
    round, and where its pins are -- all board-space mm, in the frame of the holes."""

    component: ComponentInstance
    footprint: Footprint
    box: tuple[float, float, float, float]
    round: bool
    pins: tuple[tuple[float, float], ...]


def _placed_body(component: ComponentInstance, footprint: Footprint, board: Board) -> _PlacedBody:
    return _PlacedBody(
        component=component,
        footprint=footprint,
        box=placed_body_box(component, footprint, board),
        round=body_is_round(footprint),
        pins=tuple(
            (point.x, point.y)
            for point in (hole_to_mm(at, board) for _pin, at in all_pin_holes(component, footprint))
        ),
    )


def _check_body_clearance(
    doc: PerfDocument, lookup: FootprintLookup, clearance: float
) -> list[DrcViolation]:
    """Rule 1 on a document that asks for a body clearance (#12).

    The same rule, the same id and the same pairs -- every two parts with an outline, a
    part that fits under a module let go (:func:`fits_under`) -- judged by
    ``geometry.bodies_clash`` instead of their courtyards: bodies closer than the clearance,
    or a pin under the other's body. The placer prices exactly this predicate
    (``placer._Scorer._pair_terms_bodies``). The message says which of the three it is,
    because "move it 0.2 mm" and "a lead is under the IC" are different fixes.
    """
    bodies = [
        _placed_body(component, footprint, doc.board)
        for component in doc.components
        if (footprint := lookup(component.footprint_id)) is not None and footprint.body_outline
    ]
    violations: list[DrcViolation] = []
    for a, b in itertools.combinations(bodies, 2):
        if a.component.side != b.component.side:
            continue
        if not bodies_clash(a.box, a.round, a.pins, b.box, b.round, b.pins, clearance):
            continue
        if fits_under(a.component, a.footprint, b.component, b.footprint, doc.board) or (
            fits_under(b.component, b.footprint, a.component, a.footprint, doc.board)
        ):
            continue
        gap = body_gap_mm(a.box, a.round, b.box, b.round)
        if gap < 0:
            first, second, says = a, b, "have overlapping bodies."
        elif gap < clearance:
            first, second, says = a, b, (
                f"are {gap:.2f} mm apart, closer than the {clearance:g} mm body clearance "
                f"this design asks for."
            )
        else:
            # Not the bodies, so a pin: name the part whose lead is under the other one.
            first, second = (
                (a, b)
                if any(point_under_body(x, y, b.box, b.round) for x, y in a.pins)
                else (b, a)
            )
            says = ""
        where_first = _safe_hole(first.component.anchor, doc.board)
        where_second = _safe_hole(second.component.anchor, doc.board)
        message = (
            f"Component {first.component.ref} (anchored at {where_first}) has a pin under the "
            f"body of {second.component.ref} (anchored at {where_second})."
            if not says
            else f"Component {first.component.ref} (anchored at {where_first}) and "
            f"{second.component.ref} (anchored at {where_second}) {says}"
        )
        violations.append(
            DrcViolation(
                rule="component-body-overlap",
                severity="error",
                message=message,
                holes=(first.component.anchor, second.component.anchor),
                component_ids=(first.component.id, second.component.id),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 1b -- a part under a module's raised board (warning) -- Python only
# ---------------------------------------------------------------------------


def placed_raised_board(
    component: ComponentInstance, footprint: Footprint, board: Board
) -> RaisedBoard | None:
    """``footprints.raised_board`` placed on the board: the same fields, with the boxes in
    the millimetre frame of the holes and turned with the part, as its body is."""
    raised = raised_board(footprint, board.pitch)
    if raised is None:
        return None
    anchor = hole_to_mm(component.anchor, board)

    def placed(box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        min_x, max_x, min_y, max_y = turned_box(box, component.rotation, component.mirrored)
        return anchor.x + min_x, anchor.x + max_x, anchor.y + min_y, anchor.y + max_y

    return RaisedBoard(
        seat=raised.seat,
        headroom=raised.headroom,
        board=placed(raised.board),
        headers=tuple(placed(header) for header in raised.headers),
    )


def fits_under(
    part: ComponentInstance,
    footprint: Footprint,
    module: ComponentInstance,
    module_footprint: Footprint,
    board: Board,
) -> bool:
    """Whether ``part`` fits under ``module``'s raised board, the two on one face.

    The pair rule 1 lets go: a module's board is in the air, so a part low enough for the
    room under it and clear of its header mouldings is not in its way, though the two
    courtyards overlap (``geometry.fits_under_raised_board``). A part on the other face is
    the other side of the board from it, and left to rule 1 as it always was. The placer
    asks the same of the same pairs (``placer._Scorer`` in ``_pair_terms``).
    """
    if part.side != module.side:
        return False
    raised = placed_raised_board(module, module_footprint, board)
    if raised is None:
        return False
    return fits_under_raised_board(
        placed_body_box(part, footprint, board),
        footprint.body_height,
        raised.headroom,
        raised.headers,
    )


def _check_under_module(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """A part standing under a module's raised board.

    Not an overlap -- rule 1 lets the pair go (:func:`fits_under`) -- but not nothing
    either: once the module is on, the part under it cannot be seen, reached or reworked
    without lifting it, so it has to be fitted, and checked, first. A part that only stands
    inside the module's courtyard margin, beside its board, has nothing over it and is not
    named. The placer counts the same pairs by the same predicate (``under_pair``), and the
    build guide says it at the part's own step.
    """
    placed = [
        (component, footprint)
        for component in doc.components
        if (footprint := lookup(component.footprint_id)) is not None
    ]
    modules = [
        (component, raised)
        for component, footprint in placed
        if (raised := placed_raised_board(component, footprint, doc.board)) is not None
    ]
    violations: list[DrcViolation] = []
    for module, raised in modules:
        for part, footprint in placed:
            if part.id == module.id or part.side != module.side:
                continue
            if not stands_under_raised_board(
                placed_body_box(part, footprint, doc.board),
                footprint.body_height,
                raised.board,
                raised.headroom,
                raised.headers,
            ):
                continue
            violations.append(
                DrcViolation(
                    rule="under-module",
                    severity="warning",
                    message=(
                        f"{part.ref} ({footprint.body_height:g} mm tall) sits under "
                        f"{module.ref}, whose board is {raised.seat:g} mm up: fit it first; it "
                        f"cannot be reached afterwards without lifting the module."
                    ),
                    holes=(part.anchor, module.anchor),
                    component_ids=(part.id, module.id),
                )
            )
    return violations


# ---------------------------------------------------------------------------
# Rule 2 -- component partly/wholly off board (error)
# ---------------------------------------------------------------------------


def _check_components_off_board(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    violations: list[DrcViolation] = []
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue

        pin_holes = [h for _pin, h in all_pin_holes(component, footprint)]
        check_holes = pin_holes if pin_holes else [component.anchor]
        off_board = [h for h in check_holes if not is_inside_board(h, doc.board)]
        if not off_board:
            continue

        first = off_board[0]
        whole = len(off_board) == len(check_holes)
        violations.append(
            DrcViolation(
                rule="component-off-board",
                severity="error",
                message=(
                    f"Component {component.ref} is {'entirely' if whole else 'partly'} off the board: "
                    f"{len(off_board)} of its {len(check_holes)} pin hole(s) fall outside the "
                    f"{doc.board.cols}x{doc.board.rows} grid (e.g. {_safe_hole(first, doc.board)})."
                ),
                holes=tuple(off_board),
                component_ids=(component.id,),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 2b -- conductor partly/wholly off board (error) -- Python only
# ---------------------------------------------------------------------------


def _check_conductors_off_board(doc: PerfDocument) -> list[DrcViolation]:
    """Copper that runs off the edge of the board, the conductor twin of rule 2.

    A command refuses to lay one, so this only ever fires on a document edited by hand or
    written by an older tool -- which is exactly the file that must still OPEN and be told
    what is wrong with it, rather than being refused at the door (the same position
    ``validate_orthogonal_chain`` takes). Reported like the component rule: what it is,
    how much of it is outside, and one address to look at.
    """
    violations: list[DrcViolation] = []
    cells: dict[str, FingerCell] | None = None
    for conductor in doc.conductors:
        path = conductor.path
        if not path:
            continue
        off_board = [h for h in path if not is_inside_board(h, doc.board)]
        if not off_board:
            continue
        # Solder on an outside finger is a rail, not copper off the board -- on a face the
        # finger has copper on. A wire there is still off the board: it needs a hole.
        if cells is None:
            cells = finger_cells(doc)
        off_board = [
            h
            for h in off_board
            if (cell := cells.get(hole_key(h))) is None
            or not finger_holds(cell, conductor.kind, conductor.side)
        ]
        if not off_board:
            continue

        whole = len(off_board) == len(path)
        violations.append(
            DrcViolation(
                rule="conductor-off-board",
                severity="error",
                message=(
                    f"Conductor {conductor.id} {_conductor_ends(path, board=doc.board)} is "
                    f"{'entirely' if whole else 'partly'} off the board: {len(off_board)} "
                    f"of its {len(path)} hole(s) fall outside the "
                    f"{doc.board.cols}x{doc.board.rows} grid "
                    f"(e.g. {_safe_hole(off_board[0], doc.board)})."
                ),
                holes=tuple(off_board),
                conductor_ids=(conductor.id,),
            )
        )
    return violations


def _check_copper_on_padless_face(doc: PerfDocument) -> list[DrcViolation]:
    """Solder laid on the component side of a board with no pads there (Python only).

    ``conductor.add`` refuses it (``model.has_component_side_copper``), so this fires only
    on a file written by hand or by another tool, or on a board made single-sided after
    the copper was laid: the file still opens, and is told what is wrong, as a conductor
    off the board is. Solder only: a wire on such a face is soldered where its ends come
    through, which is what a top jumper is.
    """
    if has_component_side_copper(doc.board):
        return []
    return [
        DrcViolation(
            rule="no-copper-on-face",
            severity="error",
            message=(
                f"{_conductor_words(conductor.kind)} {conductor.id} "
                f"{_conductor_ends(conductor.path, board=doc.board)} is on the component side, "
                f"where this board has no pads to solder to. Lay it on the solder side."
            ),
            holes=tuple(conductor.path[:1]),
            conductor_ids=(conductor.id,),
        )
        for conductor in doc.conductors
        if is_solder_trace(conductor) and conductor.side == "top" and conductor.path
    ]


# ---------------------------------------------------------------------------
# Rails on the outside fingers (warnings) -- Python only
# ---------------------------------------------------------------------------


def _check_rails(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """Solder on a stock board's outside fingers (``geometry.finger_cells``) that does no
    good: a rail no bridge joins to a hole of the board carries nothing
    (``rail-without-bridge``), and plain solder laid across a gap wider than solder spans --
    every finger-to-pad bridge on a stock board -- is a blob that cracks
    (``solder-gap-needs-spine``). Warnings: the document is a document either way, and the
    builder may know their finger better than the table does."""
    cells = finger_cells(doc)
    if not cells:
        return []
    on_fingers = [
        c
        for c in doc.conductors
        if is_solder_trace(c) and any(hole_key(h) in cells for h in c.path)
    ]
    if not on_fingers:
        return []
    board = doc.board
    violations: list[DrcViolation] = []
    for net in extract_physical_nets(doc, lookup):
        fingers = sorted(
            (n.hole for n in net.nodes if hole_key(n.hole) in cells),
            key=lambda h: (h.col, h.row),
        )
        if not fingers or any(is_inside_board(n.hole, board) for n in net.nodes):
            continue
        violations.append(
            DrcViolation(
                rule="rail-without-bridge",
                severity="warning",
                message=(
                    f"The solder on the fingers {format_hole(fingers[0], board)} to "
                    f"{format_hole(fingers[-1], board)} is joined to no hole of the board, so it "
                    f"carries nothing. Bridge a finger to the hole beside it."
                ),
                holes=tuple(fingers),
                conductor_ids=tuple(sorted(net.conductor_ids)),
            )
        )
    for conductor in on_fingers:
        if conductor.kind != "solder-trace":
            continue
        for a, b in itertools.pairwise(conductor.path):
            gap = _finger_step_gap_mm(a, b, cells, board)
            if gap is None or gap <= PLAIN_SOLDER_SPAN_MM:
                continue
            violations.append(
                DrcViolation(
                    rule="solder-gap-needs-spine",
                    severity="warning",
                    message=(
                        f"Solder trace {conductor.id} crosses {gap:.1f} mm of bare board between "
                        f"{format_hole(a, board)} and {format_hole(b, board)}, wider than solder "
                        f"spans ({PLAIN_SOLDER_SPAN_MM:g} mm). Lay it over a wire spine "
                        f"('solder-trace-wired')."
                    ),
                    holes=(a, b),
                    conductor_ids=(conductor.id,),
                )
            )
            break
    return violations


def _finger_step_gap_mm(
    a: HoleCoord, b: HoleCoord, cells: Mapping[str, FingerCell], board: Board
) -> float | None:
    """The bare board a solder step touching a finger is laid across: finger to the pad
    beside it, or finger to the next finger. None for a step between two grid holes."""
    fa, fb = cells.get(hole_key(a)), cells.get(hole_key(b))
    if fa is not None and fb is not None:
        return board.pitch - (fa.connector.finger_width + fb.connector.finger_width) / 2
    cell = fa if fa is not None else fb
    if cell is None:
        return None
    return bridge_gap_mm(cell, board)


# ---------------------------------------------------------------------------
# Rule 2c -- footprint the library cannot resolve (error) -- Python only
# ---------------------------------------------------------------------------


def _check_unknown_footprints(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """A part whose footprint nothing can produce, said once and out loud.

    Every rule that needs footprint data skips such a component silently, and so do
    connectivity, occupancy, the router and the guide -- which is right for each of them
    individually and adds up to a part that is on the board, in the file, and invisible
    to every check. The id is quoted because it is what has to be corrected, and because
    ``footprints.GENERATED_ID_GRAMMAR`` may well be able to build it with one character
    changed.
    """
    return [
        DrcViolation(
            rule="unknown-footprint",
            severity="error",
            message=(
                f"{component.ref} uses footprint \"{component.footprint_id}\", which is "
                f"not in the library and cannot be generated, so it cannot be drawn or "
                f"built."
            ),
            holes=(component.anchor,),
            component_ids=(component.id,),
        )
        for component in doc.components
        if lookup(component.footprint_id) is None
    ]


def _check_superseded_footprints(doc: PerfDocument) -> list[DrcViolation]:
    """A part on a footprint the catalog has replaced (``footprints.SUPERSEDED_FOOTPRINTS``),
    with what is wrong with it and the one step that fixes it.

    A warning rather than a refusal or a quiet migration: the document is still a
    document, and its pins are where the builder put them. Said here, it stays in the
    Problems drawer until the part is chosen again, where a notice at load is gone after one
    look.
    """
    found = []
    for component in doc.components:
        entry = SUPERSEDED_FOOTPRINTS.get(component.footprint_id)
        if entry is None:
            continue
        replacement, why = entry
        found.append(
            DrcViolation(
                rule="superseded-footprint",
                severity="warning",
                message=(
                    f"{component.ref}'s package \"{component.footprint_id}\" {why}. Put "
                    f"it on \"{replacement}\" with Use the Current Package in Properties, then draw "
                    f"its wires again: it stays in the same holes, but each pin is in another one."
                ) if replacement_moves_pins(component.footprint_id) else (
                    f"{component.ref}'s package \"{component.footprint_id}\" {why}. Choose "
                    f"the part again under Properties' Change… -- one step, its pins stay "
                    f"where they are -- or from the Library: it is \"{replacement}\" now."
                ),
                holes=(component.anchor,),
                component_ids=(component.id,),
            )
        )
    return found


# ---------------------------------------------------------------------------
# Rule 2d -- a body hanging past the edge of the board (warning) -- Python only
# ---------------------------------------------------------------------------

#: The four edges in the order ``geometry.edge_overhangs_mm`` reports them.
_EDGE_NAMES: tuple[str, str, str, str] = ("left", "right", "top", "bottom")


def _check_body_overhang(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """Rule 2's blind spot: every pin in a hole, and the body over nothing.

    Rule 2 asks only about PIN holes, which is the question it exists for -- a pin off the
    grid is a part that cannot be fitted. It cannot see a TO-220 on row 1 whose pins are
    all in holes and whose body stands a millimetre past the substrate, and neither could
    the placer, which put one there on the first real board anybody laid out with it and
    called the placement legal. A body over the edge is the first thing to meet an
    enclosure wall, a card guide or the bench the board is put down on.

    Measured on the BODY, not the courtyard. The courtyard is padded by half a pitch, so
    every resistor on the outermost row would reach a full millimetre past the board by
    that measure -- a rule that fires on every edge-row resistor is a rule nobody reads.
    The body is ``footprints.body_extent``, the same rectangle both renderers draw, turned
    by the component's own transform; and the edge is ``geometry.substrate_edges_mm``,
    the substrate including any printed border rather than the hole grid, for the reason
    CLAUDE.md gives about ``board_size_mm`` against ``hole_span_mm``.

    A WARNING, because a part can be meant to overhang -- a TO-220 reaching a heatsink off
    the edge is a real layout -- and the board is still a board. What decides "hangs over"
    is ``geometry.hangs_over_edge``, which ``placer`` prices by too, so the optimiser does
    not leave a part over the edge that this rule then names.

    A part rule 2 already reports is skipped: its body is off the board because its pins
    are, and one finding at the louder severity says everything this one would.
    """
    violations: list[DrcViolation] = []
    board = doc.board
    edges = substrate_edges_mm(board)
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        pin_holes = [h for _pin, h in all_pin_holes(component, footprint)]
        if not all(is_inside_board(h, board) for h in (pin_holes or [component.anchor])):
            continue

        # The body, less the side a right-angle header reaches off the board on purpose.
        min_x, max_x, min_y, max_y = turned_box(
            edge_box(footprint, board.pitch), component.rotation, component.mirrored
        )
        anchor = hole_to_mm(component.anchor, board)
        reach = edge_overhangs_mm(
            anchor.x + min_x, anchor.x + max_x, anchor.y + min_y, anchor.y + max_y, edges
        )
        over = [
            (name, amount)
            for name, amount in zip(_EDGE_NAMES, reach, strict=True)
            if hangs_over_edge(amount)
        ]
        if not over:
            continue

        worst = max(amount for _name, amount in over)
        names = {name for name, _amount in over}
        edge_words = (
            f"{over[0][0]} edge" if len(over) == 1
            else " and ".join(name for name, _amount in over) + " edges"
        )
        if {"left", "right"} <= names or {"top", "bottom"} <= names:
            # Past two opposite edges at once: the part is bigger than the board, and no
            # number of holes in either direction is an answer.
            advice = "The part is larger than the board in that direction."
        else:
            holes_in = math.ceil((worst - BODY_OVERHANG_TOLERANCE_MM) / board.pitch)
            advice = (
                f"Moving it {holes_in} hole(s) in from the {edge_words} clears it; a part "
                f"overhanging on purpose -- a TO-220 reaching a heatsink off the edge -- can "
                f"stay."
            )
        violations.append(
            DrcViolation(
                rule="component-overhangs-edge",
                severity="warning",
                message=(
                    f"Component {component.ref} (anchored at {_safe_hole(component.anchor, board)}) "
                    f"hangs {worst:.1f} mm past the {edge_words} of the board: its pins are "
                    f"in holes but part of its body is over nothing. {advice}"
                ),
                holes=(component.anchor,),
                component_ids=(component.id,),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 2e -- a wire entry with something standing in front of it (warning) -- Python only
# ---------------------------------------------------------------------------


def placed_entry(
    component: ComponentInstance, footprint: Footprint, board: Board
) -> tuple[tuple[float, float, float, float], tuple[float, float]] | None:
    """A terminal's wire-entry corridor as a board-space box, and the direction it faces.

    ``None`` for a part with no wire entry. The corridor is turned by the component's own
    transform, exactly as its body is, so a terminal mirrored onto the solder side or turned
    a quarter keeps its mouth where the package has it.
    """
    corridor = entry_corridor(footprint, board.pitch)
    direction = wire_entry(footprint)
    if corridor is None or direction is None:
        return None
    min_x, max_x, min_y, max_y = turned_box(corridor, component.rotation, component.mirrored)
    anchor = hole_to_mm(component.anchor, board)
    facing = transform_offset(direction[0], direction[1], component.rotation, component.mirrored)
    return (anchor.x + min_x, anchor.x + max_x, anchor.y + min_y, anchor.y + max_y), facing


def _check_wire_entries(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """A screw terminal whose mouth has a part standing in front of it.

    A terminal's wire goes in through one long face (``footprints.wire_entry``), and the
    stripped end has to go in STRAIGHT: the insulated wire behind it needs a straight run
    before it can bend, and a fingertip has to push it. So the rule asks whether any other
    part's BODY stands in the corridor ``footprints.entry_corridor`` puts in front of the
    face -- as wide as the terminal, ``WIRE_ENTRY_CLEARANCE_MM`` deep. Bodies, not
    courtyards, for the reason ``component-overhangs-edge`` gives: the courtyard's
    half-pitch padding would put a neighbour one hole away "in front" of every terminal.

    What it deliberately does NOT report is a mouth facing into the board over clear space.
    A cable can cross a board, a terminal in the middle of one can be wired from above, and
    nothing here knows where the cable is going -- a finding on every terminal not facing an
    edge is a finding nobody would read. That is a PREFERENCE, and the placer holds it
    (``PlacementWeights.entry``); this is the case where the wire physically cannot go in.

    A WARNING: the board is still a board, and a part can be fitted after the wiring. One
    finding per terminal, naming every part in the way, so the obstacles named here and the
    placer's count of (terminal, obstacle) pairs are the same list. A terminal rule 2
    already reports is skipped, as ``_check_body_overhang`` skips it, and so is a part that
    could only be in the way because its own pins are off the board.
    """
    violations: list[DrcViolation] = []
    board = doc.board
    placed: list[tuple[ComponentInstance, Footprint]] = []
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        pin_holes = [h for _pin, h in all_pin_holes(component, footprint)]
        if all(is_inside_board(h, board) for h in (pin_holes or [component.anchor])):
            placed.append((component, footprint))

    bodies = {
        component.id: placed_body_box(component, footprint, board)
        for component, footprint in placed
    }
    for component, footprint in placed:
        entry = placed_entry(component, footprint, board)
        if entry is None:
            continue
        corridor, facing = entry
        side = entry_side(facing)
        # On an edge and facing away from it: the wires come from outside and have to
        # double back over the board. Its own finding, independent of the one below --
        # a mouth can be clear and still face the wrong way, or face the right way and
        # have a part in front of it -- and counted exactly as ``placer`` counts it.
        away_from = entry_faces_away(
            bodies[component.id], facing, substrate_edges_mm(board), on_edge_reach_mm(board.pitch)
        )
        if away_from:
            on = " and ".join(away_from)
            violations.append(
                DrcViolation(
                    rule="terminal-entry-faces-in",
                    severity="warning",
                    message=(
                        f"Screw terminal {component.ref} (anchored at "
                        f"{_safe_hole(component.anchor, board)}) stands on the {on} "
                        f"edge{'s' if len(away_from) > 1 else ''} of the board but takes "
                        f"its wires in from the {side}: every wire has to come in from "
                        f"outside and double back over the board to reach it. Turn "
                        f"{component.ref} so its entries face the {away_from[0]} edge."
                    ),
                    holes=(component.anchor,),
                    component_ids=(component.id,),
                )
            )
        in_the_way = sorted(
            (
                other
                for other, _footprint in placed
                if other.id != component.id
                and other.side == component.side
                and entry_blocked_by(corridor, bodies[other.id])
            ),
            key=lambda other: other.ref,
        )
        if not in_the_way:
            continue

        def gap_to(other: ComponentInstance, side: str = side, corridor: tuple[float, float, float, float] = corridor) -> float:
            body = bodies[other.id]
            if side == "right":
                return body[0] - corridor[0]
            if side == "left":
                return corridor[1] - body[1]
            if side == "bottom":
                return body[2] - corridor[2]
            return corridor[3] - body[3]

        nearest = min(in_the_way, key=lambda other: (gap_to(other), other.ref))
        names = ", ".join(other.ref for other in in_the_way)
        verb = "stands" if len(in_the_way) == 1 else "stand"
        violations.append(
            DrcViolation(
                rule="terminal-entry-blocked",
                severity="warning",
                message=(
                    f"Screw terminal {component.ref} (anchored at "
                    f"{_safe_hole(component.anchor, board)}) takes its wires in from the {side}, and "
                    f"{names} {verb} in front of the entries ({nearest.ref} "
                    f"{max(0.0, gap_to(nearest)):.1f} mm from them; a wire needs "
                    f"{WIRE_ENTRY_CLEARANCE_MM:g} mm clear to go in straight). Turn "
                    f"{component.ref} to face a clear side -- a board edge is best -- or move "
                    f"what is in the way."
                ),
                holes=(component.anchor,),
                component_ids=(component.id, *(other.id for other in in_the_way)),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 2f -- a module's USB socket with something tall in front of it (warning) -- Python only
# ---------------------------------------------------------------------------


def _check_usb_sockets(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """A part too tall for a USB cable to pass over, in front of a module's socket.

    A module stands on headers, so its plug goes in well above the board and passes over a
    resistor; a relay or an electrolytic there means the module comes out of its header every
    time it is programmed. ``footprints.plug_room`` says how much room that is. As with a
    screw terminal, a socket facing into the board over low parts is not a finding: a cable
    can cross a board.

    One finding per part in the way, which is what the placer counts (``plug_pair``).
    """
    board = doc.board
    placed: list[tuple[ComponentInstance, Footprint]] = []
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        if all(is_inside_board(hole, board) for _pin, hole in all_pin_holes(component, footprint)):
            placed.append((component, footprint))
    violations: list[DrcViolation] = []
    for module, footprint in placed:
        room = plug_room(footprint, board.pitch)
        if room is None:
            continue
        min_x, max_x, min_y, max_y = turned_box(room.box, module.rotation, module.mirrored)
        anchor = hole_to_mm(module.anchor, board)
        needed = (anchor.x + min_x, anchor.x + max_x, anchor.y + min_y, anchor.y + max_y)
        body = placed_body_box(module, footprint, board)
        side = entry_side(
            (needed[0] + needed[1] - body[0] - body[1], needed[2] + needed[3] - body[2] - body[3])
        )
        for part, other in placed:
            if (
                part.id == module.id
                or part.side != module.side
                or other.body_height <= room.clear
                or not entry_blocked_by(needed, placed_body_box(part, other, board))
            ):
                continue
            violations.append(
                DrcViolation(
                    rule="usb-socket-blocked",
                    severity="warning",
                    message=(
                        f"{part.ref} ({other.body_height:g} mm tall) stands in front of the USB "
                        f"socket of {module.ref}, which faces the {side}: a cable passes only over "
                        f"what is lower than {room.clear:g} mm there. Turn {module.ref} so that its "
                        f"socket faces a board edge, or move {part.ref}."
                    ),
                    holes=(part.anchor, module.anchor),
                    component_ids=(part.id, module.id),
                )
            )
    return violations


# ---------------------------------------------------------------------------
# Rule 3 -- two component pins in the same hole (error)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _PinHoleEntry:
    component: ComponentInstance
    pin_number: str
    hole: HoleCoord


def _check_duplicate_pin_holes(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    by_hole: dict[str, list[_PinHoleEntry]] = {}

    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        for pin, hole in all_pin_holes(component, footprint):
            by_hole.setdefault(hole_key(hole), []).append(
                _PinHoleEntry(component=component, pin_number=pin.number, hole=hole)
            )

    violations: list[DrcViolation] = []
    for entries in by_hole.values():
        if len(entries) < 2:
            continue
        first = entries[0]

        component_ids = tuple(sorted({e.component.id for e in entries}))
        names = ", ".join(f"{e.component.ref}.{e.pin_number}" for e in entries)
        violations.append(
            DrcViolation(
                rule="duplicate-pin-hole",
                severity="error",
                message=(
                    f"Hole {_safe_hole(first.hole, doc.board)} has more than one component pin landing on it: "
                    f"{names}."
                ),
                holes=(first.hole,),
                component_ids=component_ids,
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 4 -- crossing conductors (error)
# ---------------------------------------------------------------------------


def _check_crossing_conductors(
    doc: PerfDocument,
    conductor_net_index: Mapping[ConductorId, str],
) -> list[DrcViolation]:
    """Two crossing-blocked conductors that share a hole in their paths but are not
    part of the same physical net there are a physical short.

    Subtlety: for 'solder-trace'/'solder-trace-wired'/'strip', connectivity.py
    unions EVERY hole along the path, so if two such conductors genuinely share a
    hole they are automatically the same physical net -- this rule correctly never
    fires for that case (a shared pad between two solder traces is a deliberate
    junction, not a short). It fires precisely where it should:
    'bare-wire'/'lead-bend' conductors that cross at a hole that is NOT one of
    their endpoints, since connectivity.py does not treat that hole as a contact
    point for them (model.py rule c) -- so two bare wires resting across each
    other away from either one's endpoint are correctly flagged as an accidental
    short, even if a netId happens to have been assigned to both.
    """
    violations: list[DrcViolation] = []
    # Filtering first (rather than nested index loops with per-element skips)
    # preserves the same i<j pairing over the qualifying conductors as the
    # original index-based loop, with less bookkeeping.
    blocked = [c for c in doc.conductors if is_crossing_blocked(c)]

    for a, b in itertools.combinations(blocked, 2):
        if a.side != b.side:
            continue

        net_a = conductor_net_index.get(a.id)
        net_b = conductor_net_index.get(b.id)
        if net_a is not None and net_a == net_b:
            continue  # same physical net: legitimate junction

        b_holes = {hole_key(h) for h in b.path}
        for h in a.path:
            if hole_key(h) not in b_holes:
                continue
            violations.append(
                DrcViolation(
                    rule="crossing-conductors",
                    severity="error",
                    message=(
                        f"Conductor {a.id} ({a.kind}) and conductor {b.id} ({b.kind}) both occupy hole "
                        f"{_safe_hole(h, doc.board)} on the {a.side} side without being part of the same electrical "
                        f"net — this is a physical short. Reroute one of them, or replace it with an "
                        f"insulated conductor that can safely cross."
                    ),
                    holes=(h,),
                    conductor_ids=tuple(sorted((a.id, b.id))),
                )
            )
    return violations


# ---------------------------------------------------------------------------
# Rule 4' -- conductors that physically cross between holes (error)
# ---------------------------------------------------------------------------


def _check_conductor_geometry_crossings(
    doc: PerfDocument,
    conductor_net_index: Mapping[ConductorId, str],
) -> list[DrcViolation]:
    """Two conductors that cannot cross, and geometrically do.

    Rule 4 above compares HOLE LISTS, which only catches a crossing that happens to land on a
    shared hole. Two wires running diagonally cross in the middle of a cell and share no hole
    at all -- the ordinary case for point-to-point wiring -- so a board could be routed with
    bare wires lying across each other and reported perfectly clean. That is the failure this
    rule exists for, and it is a hard error: on the solder side there is nothing between the
    two conductors but air, and they will short as soon as either is pressed down.

    PORT NOTE. The TypeScript engine had only the shared-hole check, so this rule reports
    violations its golden fixtures do not contain (two of the fifteen). The fixtures are the
    proof that the port REPRODUCES the original, which cannot also mean the port may never
    improve on it -- see PYTHON_ONLY_RULES in tests/test_drc.py, where the divergence is
    recorded rather than hidden, and pinned by its own test.
    """
    violations: list[DrcViolation] = []
    blocked = [c for c in doc.conductors if is_crossing_blocked(c)]

    for a, b in itertools.combinations(blocked, 2):
        if a.side != b.side:
            continue  # Opposite faces of the board: no contact.

        net_a = conductor_net_index.get(a.id)
        net_b = conductor_net_index.get(b.id)
        if net_a is not None and net_a == net_b:
            continue  # Same physical net: touching is harmless.

        # A shared hole is rule 4's business, and reporting both would name one defect twice.
        if {hole_key(h) for h in a.path} & {hole_key(h) for h in b.path}:
            continue

        at = paths_cross(a.path, b.path)
        if at is None:
            continue
        violations.append(
            DrcViolation(
                rule="conductor-crossing",
                severity="error",
                message=(
                    f"Conductor {a.id} ({a.kind}) and conductor {b.id} ({b.kind}) cross each "
                    f"other near {_safe_hole(at, doc.board)} on the {a.side} side, between holes rather "
                    f"than at one. Neither kind can cross: on perfboard they would touch and "
                    f"short. Reroute one of them, or make it an insulated wire — which may "
                    f"cross — or let the router lay an insulated hop just over the crossing."
                ),
                holes=(at,),
                conductor_ids=tuple(sorted((a.id, b.id))),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 4'' -- bare copper lying across another net's solder joint (error)
# ---------------------------------------------------------------------------


def _check_wire_over_joint(
    doc: PerfDocument,
    lookup: FootprintLookup,
    node_index: Mapping[str, PhysicalNet],
    conductor_net_index: Mapping[ConductorId, str],
) -> list[DrcViolation]:
    """A bare wire or a bent lead lying across a hole where something else is soldered.

    Connectivity joins a wire at its two ends only (``model.contacts_every_path_hole``),
    which is right for the netlist and is exactly why nothing else sees this: bare copper
    resting on a solder joint on the way to somewhere else is a short at the bench while the
    netlist, and therefore LVS, says nothing is joined. Rules 4 and 4' compare conductors
    with conductors; this compares one with the JOINTS it passes over -- a part's pin, or
    the soldered end of an insulated wire or a top jumper, the two kinds those rules skip.

    The router refuses to lay such a wire (``router._straight_wire_candidate`` asks the same
    ``holes_under_line``), so a routed board never contains one. Drawing one by hand, or
    moving a part under an existing wire, does.

    A joint on the wire's own physical net is left alone: touching it joins nothing that
    was not already joined.
    """
    lying = [
        c
        for c in doc.conductors
        if c.kind in ("bare-wire", "lead-bend") and c.side == "bottom" and len(c.path) >= 2
    ]
    if not lying:
        return []

    #: Hole key -> what is soldered there, in the words the message uses.
    joints: dict[str, str] = {}
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        for pin, hole in all_pin_holes(component, footprint):
            joints.setdefault(hole_key(hole), f"{component.ref} pin {pin.number}")
    for conductor in doc.conductors:
        if is_crossing_blocked(conductor) or len(conductor.path) < 2:
            continue
        label = f"the end of {conductor.kind.replace('-', ' ')} {conductor.id}"
        for end in (conductor.path[0], conductor.path[-1]):
            joints.setdefault(hole_key(end), label)

    violations: list[DrcViolation] = []
    for conductor in lying:
        path = conductor.path
        ends = {hole_key(path[0]), hole_key(path[-1])}
        own_net = conductor_net_index.get(conductor.id)
        reported: set[str] = set()
        for from_, to in itertools.pairwise(path):
            for hole in holes_under_line(from_, to):
                key = hole_key(hole)
                if key in ends or key in reported:
                    continue
                soldered = joints.get(key)
                if soldered is None:
                    continue
                there = node_index.get(_node_side_key(hole, "bottom"))
                if there is not None and own_net is not None and there.id == own_net:
                    continue
                reported.add(key)
                kind = "Bent lead" if conductor.kind == "lead-bend" else "Bare wire"
                violations.append(
                    DrcViolation(
                        rule="wire-over-joint",
                        severity="error",
                        message=(
                            f"{kind} {conductor.id} {_conductor_ends(path, board=doc.board)} lies across "
                            f"{_safe_hole(hole, doc.board)}, where {soldered} is soldered on another "
                            f"net. The netlist joins a wire only at its ends, but bare copper "
                            f"resting on a solder joint is a short at the bench. Route it "
                            f"clear of {_safe_hole(hole, doc.board)}, or use insulated wire, which may "
                            f"pass over."
                        ),
                        holes=(hole,),
                        conductor_ids=(conductor.id,),
                    )
                )
    return violations


# ---------------------------------------------------------------------------
# Rule 5 -- solder-trace orthogonal-chain invariant (error)
# ---------------------------------------------------------------------------


def _check_solder_trace_paths(doc: PerfDocument) -> list[DrcViolation]:
    violations: list[DrcViolation] = []
    for conductor in doc.conductors:
        if not is_solder_trace(conductor):
            continue
        result = validate_orthogonal_chain(conductor.path)
        if result.ok:
            continue

        path = conductor.path
        offending = path[result.index] if 0 <= result.index < len(path) else None
        prev = path[result.index - 1] if result.index > 0 else None
        holes = tuple(h for h in (prev, offending) if h is not None)

        violations.append(
            DrcViolation(
                rule="solder-trace-invalid-path",
                severity="error",
                message=(
                    f"Solder trace {conductor.id} {_conductor_ends(path, board=doc.board)} has an invalid "
                    f"path: {result.reason}"
                ),
                holes=holes if holes else tuple(path),
                conductor_ids=(conductor.id,),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 6 -- solder-trace proximity risk (warning) -- PLAN.md §5.2 R5'
# ---------------------------------------------------------------------------


def _check_solder_trace_proximity(
    doc: PerfDocument,
    lookup: FootprintLookup,
    node_index: Mapping[str, PhysicalNet],
) -> list[DrcViolation]:
    """The single most valuable rule in this file. At 2.54 mm pitch with ~1.9 mm
    pads the orthogonal-neighbour pad-edge gap is only ~0.6 mm (PLAN.md §4.6):
    easy to bridge by accident while dragging solder along a trace. For every
    hole a solder trace touches, every orthogonal neighbour that carries a
    DIFFERENT physical net ON A PART'S PIN is a measurable physical risk point,
    worth naming in the build guide.

    A neighbour with no physical net at all (an empty, unused pad) is not a risk
    -- there is nothing there to bridge to. A neighbour that is part of the SAME
    physical net as the trace is a non-issue by definition: solder already
    legitimately joins them.

    TWO SOLDER RUNS SIDE BY SIDE ARE NOT REPORTED, and that is a judgement about
    attention rather than about millimetres -- the gap is the same 0.6 mm. A run
    beside another run is one you are laying yourself, on the face you are looking
    at, in the same phase, with both ends of the risk in front of you; running
    parallel returns is how dense perfboard is built, and calling it out is the
    tool objecting to ordinary practice. A run passing a PIN is the other thing
    entirely: that pad belongs to a part soldered three phases ago, it has a lead
    through it, solder wicks up the lead, and nobody is looking at it while they
    drag the iron. Measured on the NE555 fixture routed with the solder-first
    style -- the style a perfboard builder picks -- the rule fired 51 times on a
    board the tool had just routed itself, and 30 of those were runs beside runs.
    The router still PRICES the proximity (``RouterCosts.proximity_risk``) so it
    steers around it where it can; it just no longer complains afterwards about
    the arrangement the chosen style asked for.

    ONE PHYSICAL PAIR IS ONE FINDING. Two pads either side of a 0.6 mm gap are one
    risk, and this used to walk each conductor separately -- so a pair visible from
    two runs was named twice, which is 20 of the 51 above.

    Assumes the board actually has copper at every hole (true of 'pad-per-hole',
    the v1 target board type -- see model.py BoardType).

    THE GAP IS NOT ONE NUMBER PER BOARD. It is measured per pair, by
    ``geometry.copper_gap_mm``, because three things move it: the board's pitch and
    pad size (a round-pad board gives the familiar ~0.6 mm), the PAD SHAPE (an
    oblong pad nearly touches its neighbour along its long axis while staying
    comfortably clear across it, so the same trace is risky running one way and
    safe running the other), and whether either hole has been widened into an
    edge-connector finger. Quoting one board-wide figure would understate the risk
    on exactly the boards where it is worst.
    """
    violations: list[DrcViolation] = []

    # Which holes have a component's pin standing in them. A pin is what makes the
    # neighbour worth naming: bare copper carrying a run of your own is the case above.
    # Not per side -- a lead goes through the board, so it is on both.
    pin_holes: set[str] = set()
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        pin_holes.update(hole_key(hole) for _pin, hole in all_pin_holes(component, footprint))

    #: Unordered, so the pair is named once however many runs can see it.
    seen_pairs: set[tuple[str, str]] = set()
    for conductor in doc.conductors:
        if not is_solder_trace(conductor):
            continue
        path = conductor.path
        if len(path) == 0:
            continue
        first_hole = path[0]
        own_net = node_index.get(_node_side_key(first_hole, conductor.side))

        for hole in path:
            for neighbor in neighbors4(hole, doc.board):
                neighbor_net = node_index.get(_node_side_key(neighbor, conductor.side))
                if neighbor_net is None:
                    continue  # empty pad: nothing to bridge to
                if own_net is not None and neighbor_net.id == own_net.id:
                    continue  # same net: legitimate
                if hole_key(neighbor) not in pin_holes:
                    continue  # another run of yours, in front of you: see the docstring

                here, there = hole_key(hole), hole_key(neighbor)
                pair_key = (here, there) if here <= there else (there, here)
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)

                gap_mm = copper_gap_mm(doc, hole, neighbor)
                axis = neighbour_axis(hole, neighbor)
                direction = "along the row" if axis == "horizontal" else "down the column"
                # Message names both holes explicitly: they become isolation/
                # measurement steps in the build guide, not just a description.
                violations.append(
                    DrcViolation(
                        rule="solder-trace-proximity",
                        severity="warning",
                        message=(
                            f"Solder trace {conductor.id} passes through {_safe_hole(hole, doc.board)}, whose "
                            f"orthogonal neighbour {_safe_hole(neighbor, doc.board)} belongs to a different net "
                            f"(~{gap_mm:.2f} mm of copper-to-copper gap {direction} on this board). "
                            f"Dragging solder along the trace risks bridging the two nets — the most "
                            f"common way a perfboard build fails. Verify clearance between "
                            f"{_safe_hole(hole, doc.board)} and {_safe_hole(neighbor, doc.board)} before soldering."
                        ),
                        holes=(hole, neighbor),
                        conductor_ids=(conductor.id,),
                    )
                )
    return violations


# ---------------------------------------------------------------------------
# Rule 6b -- mounting holes: no copper, and no room under the screw head
# ---------------------------------------------------------------------------


def _check_mounting_hole_conflicts(
    doc: PerfDocument, lookup: FootprintLookup
) -> list[DrcViolation]:
    """Pins and conductors that land where a mounting bore has removed the copper.

    An error rather than a warning, and the distinction is not fussy: every other
    rule in this file describes a board that will probably fail, while this one
    describes a board that CANNOT work. There is no pad there to solder to. A
    screw hole is also the one feature that silently takes out pads it was not
    drilled on -- an M3 bore eats its four orthogonal neighbours as well -- so it
    is exactly the kind of thing a person does not notice until the iron is hot.
    """
    violations: list[DrcViolation] = []
    if not doc.mounting_holes:
        return violations

    consumed = consumed_holes(doc)
    by_hole = {
        hole_key(hole): mount
        for mount in doc.mounting_holes
        for hole in (mount.at,)
    }

    def blame(hole: HoleCoord) -> str:
        """Which mounting hole took this pad out, named for the message."""
        exact = by_hole.get(hole_key(hole))
        if exact is not None:
            return exact.id
        nearest = min(
            doc.mounting_holes,
            key=lambda m: (m.at.col - hole.col) ** 2 + (m.at.row - hole.row) ** 2,
        )
        return nearest.id

    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        for pin, hole in all_pin_holes(component, footprint):
            if hole_key(hole) not in consumed:
                continue
            violations.append(
                DrcViolation(
                    rule="mounting-hole-conflict",
                    severity="error",
                    message=(
                        f"{component.ref} pin {pin.number} sits at {_safe_hole(hole, doc.board)}, where "
                        f"mounting hole {blame(hole)} has removed the pad. There is nothing there "
                        f"to solder to — "
                        f"move the part, or move the mounting hole."
                    ),
                    holes=(hole,),
                    component_ids=(component.id,),
                )
            )

    for conductor in doc.conductors:
        # Every hole on the path, not just the ends: a solder trace is soldered down
        # at each pad it crosses, and a missing pad part-way along breaks the run.
        # A wire only touches its ends, but a bore under one of them is just as fatal.
        contacts = (
            conductor.path
            if contacts_every_path_hole(conductor)
            else conductor.path[:1] + conductor.path[-1:]
        )
        for hole in contacts:
            if hole_key(hole) not in consumed:
                continue
            violations.append(
                DrcViolation(
                    rule="mounting-hole-conflict",
                    severity="error",
                    message=(
                        f"Conductor {conductor.id} is soldered at {_safe_hole(hole, doc.board)}, where "
                        f"mounting hole {blame(hole)} has removed the pad."
                    ),
                    holes=(hole,),
                    conductor_ids=(conductor.id,),
                )
            )
    return violations


def _check_edge_connector_conflicts(
    doc: PerfDocument, lookup: FootprintLookup
) -> list[DrcViolation]:
    """Pins and conductors landing on an edge-connector finger, which has no bore at all.

    The third member of the family with ``mounting-hole-conflict`` and
    ``cut-track-conflict``, and the most absolute of the three. A mounting bore destroys
    the pad and leaves a hole; a cut destroys the pad and leaves a hole. A finger is a
    SOLID contact -- it replaces the grid pad and is never drilled (see
    ``geometry.undrilled_holes``), so a through-hole lead cannot be fitted there at all.
    You solder to a finger from the surface, which is not what a footprint's pin means.

    It was the one hole in this family that nothing checked, so a part dropped on the
    finger strip was accepted in silence -- and the finger strip is along the board edge,
    which is exactly where a connector or a terminal block gets placed.
    """
    fingers = undrilled_holes(doc)
    if not fingers:
        return []

    def blame(hole: HoleCoord) -> str:
        """Which connector owns this position, named so the message can be acted on."""
        for connector in doc.edge_connectors:
            if any(hole_key(h) == hole_key(hole) for h in edge_connector_holes(connector, doc.board)):
                return connector.id
        return doc.edge_connectors[0].id

    violations: list[DrcViolation] = []
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        for pin, hole in all_pin_holes(component, footprint):
            if hole_key(hole) not in fingers:
                continue
            violations.append(
                DrcViolation(
                    rule="edge-connector-conflict",
                    severity="error",
                    message=(
                        f"{component.ref} pin {pin.number} sits at {_safe_hole(hole, doc.board)}, which is "
                        f"part of edge connector {blame(hole)}. A finger is solid copper with no "
                        f"hole through it, so the lead cannot be fitted there — move the part, or "
                        f"shorten the connector."
                    ),
                    holes=(hole,),
                    component_ids=(component.id,),
                )
            )

    for conductor in doc.conductors:
        # The same contact rule the mounting-hole check uses: a solder trace is soldered
        # down at every pad it crosses, a wire only at its ends.
        contacts = (
            conductor.path
            if contacts_every_path_hole(conductor)
            else conductor.path[:1] + conductor.path[-1:]
        )
        for hole in contacts:
            if hole_key(hole) not in fingers:
                continue
            violations.append(
                DrcViolation(
                    rule="edge-connector-conflict",
                    severity="error",
                    message=(
                        f"Conductor {conductor.id} is soldered at {_safe_hole(hole, doc.board)}, which is "
                        f"part of edge connector {blame(hole)} and has no hole through it."
                    ),
                    holes=(hole,),
                    conductor_ids=(conductor.id,),
                )
            )
    return violations


def _check_holeless_positions(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """Pins and wire ends where a breadboard has no hole at all.

    The plainest member of the "nothing to fit it into" family: the channel down the middle
    of a breadboard, the strip beside each rail and the column a rail skips every six are
    plastic. A lead put there does not go in. ``geometry.holeless_positions`` is the one
    answer to where they are, and the placer and the router read the same set through
    ``unusable_holes``.
    """
    holeless = holeless_positions(doc.board)
    if not holeless:
        return []
    violations: list[DrcViolation] = []
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        for pin, hole in all_pin_holes(component, footprint):
            if hole_key(hole) not in holeless:
                continue
            violations.append(
                DrcViolation(
                    rule="no-hole",
                    severity="error",
                    message=(
                        f"{component.ref} pin {pin.number} is at {_safe_hole(hole, doc.board)}, where the "
                        f"breadboard has no hole — move the part onto the holes."
                    ),
                    holes=(hole,),
                    component_ids=(component.id,),
                )
            )
    for conductor in doc.conductors:
        for hole in dict.fromkeys(conductor.path[:1] + conductor.path[-1:]):
            if hole_key(hole) not in holeless:
                continue
            violations.append(
                DrcViolation(
                    rule="no-hole",
                    severity="error",
                    message=(
                        f"Conductor {conductor.id} ends at {_safe_hole(hole, doc.board)}, where the "
                        f"breadboard has no hole."
                    ),
                    holes=(hole,),
                    conductor_ids=(conductor.id,),
                )
            )
    return violations


#: What can be fitted to a solderless breadboard: a wire pushed into two holes from above.
#: Solder, a lead bent along the underside and bare wire on the solder side all need a
#: face this board does not have.
BREADBOARD_CONDUCTOR_KINDS: frozenset[str] = frozenset({"insulated-wire", "top-jumper"})


def _check_breadboard_conductors(doc: PerfDocument) -> list[DrcViolation]:
    """Copper a solderless breadboard cannot have: anything soldered, or under the board.

    An error rather than a refusal, for ``mounting-hole-conflict``'s reason: a board
    changed to a breadboard keeps the copper it had, and the obvious order of work is to
    change the board and then see what no longer fits -- which this lists.
    """
    if not is_breadboard(doc.board):
        return []
    violations: list[DrcViolation] = []
    for conductor in doc.conductors:
        if conductor.kind in BREADBOARD_CONDUCTOR_KINDS and conductor.side == "top":
            continue
        violations.append(
            DrcViolation(
                rule="not-on-breadboard",
                severity="error",
                message=(
                    f"Conductor {conductor.id} is a {conductor.kind} on the {conductor.side} "
                    f"side; on a solderless breadboard nothing is soldered and nothing runs "
                    f"underneath — use a jumper wire."
                ),
                holes=tuple(dict.fromkeys(conductor.path[:1] + conductor.path[-1:])),
                conductor_ids=(conductor.id,),
            )
        )
    return violations


def _check_wrong_rails(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """A pin standing in a breadboard rail its net is not for (``breadboard.rail_takes``).

    A warning, because it works: a rail is only a long clip, and a signal down one is
    joined exactly as well as a supply. What it is not is readable -- the line beside a rail
    says + or -, and everybody who looks at the board, the builder included, reads it as
    the supply and the ground. The placer counts it with the pairs nothing can separate,
    and the planner reports it, so neither proposes one.
    """
    if not has_breadboard_pattern(doc.board):
        return []
    class_of: dict[tuple[str, str], NetClass] = {
        (node.component_ref, node.pin): net.net_class for net in doc.nets for node in net.nodes
    }
    violations: list[DrcViolation] = []
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        for pin, hole in all_pin_holes(component, footprint):
            rail = rail_of(doc.board, hole.row) if has_hole(doc.board, hole) else None
            net_class = class_of.get((component.ref, pin.number))
            if rail is None or rail_takes(rail, net_class):
                continue
            what = "no net" if net_class is None else f"a {net_class} net"
            violations.append(
                DrcViolation(
                    rule="wrong-rail",
                    severity="warning",
                    message=(
                        f"{component.ref} pin {pin.number} is in the {rail[:-1]} {rail[-1]} rail at "
                        f"{_safe_hole(hole, doc.board)}, which is for {RAIL_CLASS[rail]}, and it is "
                        f"on {what}. It works, but the board then says {rail[-1]} over it — move "
                        f"the part off the rail."
                    ),
                    holes=(hole,),
                    component_ids=(component.id,),
                )
            )
    return violations


def _check_cut_track_conflicts(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """Pins and conductors soldered where a track cut has taken the copper away.

    The stripboard twin of ``mounting-hole-conflict``, an error for the same reason: a
    cut is drilled THROUGH a hole and takes its pad with it, so there is nothing there to
    solder to. It is the easiest mistake to make on stripboard, because a cut is made
    early and looks like nothing afterwards -- and because moving a part by one hole is
    exactly the fix that leaves a pin standing in yesterday's cut.
    """
    if not is_stripboard(doc.board):
        return []
    cuts = cut_holes(doc)
    if not cuts:
        return []

    violations: list[DrcViolation] = []
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        for pin, hole in all_pin_holes(component, footprint):
            if hole_key(hole) not in cuts:
                continue
            violations.append(
                DrcViolation(
                    rule="cut-track-conflict",
                    severity="error",
                    message=(
                        f"{component.ref} pin {pin.number} sits at {_safe_hole(hole, doc.board)}, where the "
                        f"track has been cut. The cut took the pad with it, so there is nothing "
                        f"there to solder to — move the part, or move the cut."
                    ),
                    holes=(hole,),
                    component_ids=(component.id,),
                )
            )

    for conductor in doc.conductors:
        contacts = (
            conductor.path
            if contacts_every_path_hole(conductor)
            else conductor.path[:1] + conductor.path[-1:]
        )
        for hole in contacts:
            if hole_key(hole) not in cuts:
                continue
            violations.append(
                DrcViolation(
                    rule="cut-track-conflict",
                    severity="error",
                    message=(
                        f"Conductor {conductor.id} is soldered at {_safe_hole(hole, doc.board)}, where the "
                        f"track has been cut and the pad is gone."
                    ),
                    holes=(hole,),
                    conductor_ids=(conductor.id,),
                )
            )
    return violations


def _check_mounting_hole_clearance(
    doc: PerfDocument, lookup: FootprintLookup
) -> list[DrcViolation]:
    """Component bodies, and wires, under a screw head.

    A warning, not an error: the board is buildable, the screw just cannot be
    fitted afterwards without pressing on a part -- or the part has to come off to
    get at the screw. Worth saying while the layout can still change, which is
    before anybody has cut a standoff to length.
    """
    violations: list[DrcViolation] = []
    if not doc.mounting_holes:
        return violations

    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        box = _component_aabb(component, footprint, doc.board)
        if box is None:
            continue
        for mount in doc.mounting_holes:
            # Nearest point of the body box to the screw centre. Cheaper and no less
            # honest than a polygon test, given the box is already an approximation
            # (see _component_aabb) -- and the one predicate placer.py keeps parts clear by.
            if not mounting_head_covers_box(
                mount, (box.min_x, box.max_x, box.min_y, box.max_y), doc.board
            ):
                continue
            violations.append(
                DrcViolation(
                    rule="mounting-hole-clearance",
                    severity="warning",
                    message=(
                        f"{component.ref} extends under the {mount.head_diameter} mm screw head of "
                        f"mounting hole {mount.id} at {_safe_hole(mount.at, doc.board)}. The screw cannot be "
                        f"fitted without pressing on the part."
                    ),
                    holes=(mount.at, component.anchor),
                    component_ids=(component.id,),
                )
            )

    # A wire is in the screw's way as a part is: on the component side under its head, on the
    # solder side under the nut or the standoff, which is as wide.
    for conductor in doc.conductors:
        if conductor.kind in ("solder-trace", "solder-trace-wired") or len(conductor.path) < 2:
            continue
        ends = (conductor.path[0], conductor.path[-1])
        for mount in doc.mounting_holes:
            # Soldered where the bore took the pad: mounting-hole-conflict has said so.
            if any(mounting_bore_consumes(mount, end, doc.board) for end in ends) or not mounting_head_covers_run(
                mount, conductor.path, doc.board
            ):
                continue
            named = f"Conductor {conductor.id} {_conductor_ends(conductor.path, board=doc.board)}"
            where = f"mounting hole {mount.id} at {_safe_hole(mount.at, doc.board)}"
            violations.append(
                DrcViolation(
                    rule="mounting-hole-clearance",
                    severity="warning",
                    message=(
                        f"{named} lies across {where}, where the screw goes through. Lay it round the screw."
                        if mounting_bore_crosses_run(mount, conductor.path, doc.board)
                        else f"{named} lies under the {mount.head_diameter} mm screw head or nut of {where}. "
                        f"The screw cannot be fitted without pressing on the wire. Lay it round the screw."
                    ),
                    holes=(mount.at,),
                    conductor_ids=(conductor.id,),
                )
            )
    return violations


def _check_mounting_hole_edges(doc: PerfDocument) -> list[DrcViolation]:
    """A mounting hole whose bore runs out through the edge of the board: a notch."""
    violations: list[DrcViolation] = []
    outline = board_outline_mm(doc.board)
    for mount in doc.mounting_holes:
        centre = mounting_hole_centre_mm(mount, doc.board)
        web = min(centre.x - outline.x, outline.x + outline.width - centre.x,
                  centre.y - outline.y, outline.y + outline.height - centre.y)
        past = mount.diameter / 2 - web
        if past < 0.005:  # said to a hundredth of a millimetre
            continue
        violations.append(
            DrcViolation(
                rule="mounting-hole-breaks-edge",
                severity="warning",
                message=(
                    f"Mounting hole {mount.id} at {_safe_hole(mount.at, doc.board)} breaks out through the "
                    f"edge of the board, {past:.2f} mm past it: it is a notch and not a hole, and does not "
                    f"hold a screw. Move it in from the edge."
                ),
                holes=(mount.at,),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 7 -- pad-lifting risk on phenolic board (warning) -- PLAN.md §5.2 R5''
# ---------------------------------------------------------------------------


def _check_pad_lifting_risk(doc: PerfDocument, options: DrcOptions) -> list[DrcViolation]:
    violations: list[DrcViolation] = []
    if doc.board.material not in ("FR2", "FR1"):
        return violations

    for conductor in doc.conductors:
        if conductor.kind != "solder-trace":  # pure trace only, not -wired
            continue
        if len(conductor.path) <= options.pad_lifting_max_solder_trace_pads:
            continue

        violations.append(
            DrcViolation(
                rule="pad-lifting-risk",
                severity="warning",
                message=(
                    f"Pure solder trace {conductor.id} {_conductor_ends(conductor.path, board=doc.board)} "
                    f"spans {len(conductor.path)} pads on "
                    f"{MATERIAL_LABELS[doc.board.material]} (phenolic) board — beyond the "
                    f"{options.pad_lifting_max_solder_trace_pads}-pad threshold. Phenolic pads lift "
                    f"under sustained soldering heat far more readily than FR-4; add a wire spine "
                    f"('solder-trace-wired') or split the run."
                ),
                holes=tuple(conductor.path),
                conductor_ids=(conductor.id,),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 8 -- solder-trace feasibility (warning) -- PLAN.md §5.2 R5'''
# ---------------------------------------------------------------------------


def _check_solder_trace_feasibility(doc: PerfDocument, options: DrcOptions) -> list[DrcViolation]:
    violations: list[DrcViolation] = []
    for conductor in doc.conductors:
        if conductor.kind != "solder-trace":
            continue
        if len(conductor.path) <= options.solder_trace_feasibility_max_pads:
            continue

        violations.append(
            DrcViolation(
                rule="solder-trace-too-long",
                severity="warning",
                message=(
                    f"Pure solder trace {conductor.id} {_conductor_ends(conductor.path, board=doc.board)} "
                    f"spans {len(conductor.path)} pads, beyond the "
                    f"{options.solder_trace_feasibility_max_pads}-pad feasibility threshold. Long "
                    f"pure-solder runs are mechanically unreliable and hard to reflow evenly; consider "
                    f"a wire spine ('solder-trace-wired')."
                ),
                holes=tuple(conductor.path),
                conductor_ids=(conductor.id,),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 9 -- current capacity (warning) -- PLAN.md §5.2 rules 6/6'
# ---------------------------------------------------------------------------


def _check_current_capacity(doc: PerfDocument, options: DrcOptions) -> list[DrcViolation]:
    violations: list[DrcViolation] = []
    nets_by_id: dict[NetId, Net] = {n.id: n for n in doc.nets}

    for conductor in doc.conductors:
        if isinstance(conductor, WireConductor):
            # PLAN.md Sec 5.2 rule 6 was always "net current against the WIRE's cross-section
            # or the solder trace's", and the TypeScript original measured only the second.
            # No golden fixture declares a current, so this half cannot move a single
            # recorded finding -- it is new behaviour under an existing id, not a divergence
            # any fixture can see (CLAUDE.md, "The differential proof").
            wire_violation = _wire_current_violation(conductor, nets_by_id, doc.board, options)
            if wire_violation is not None:
                violations.append(wire_violation)
            continue
        # isinstance(), not is_solder_trace(): buildup/spine only exist on
        # SolderTraceConductor, and only isinstance() gives mypy the narrowing
        # needed to read them. The two checks are equivalent here --
        # SolderTraceConductor.kind is exactly Literal["solder-trace",
        # "solder-trace-wired"], the same pair is_solder_trace() (model.py) tests.
        if not isinstance(conductor, SolderTraceConductor):
            continue
        net_id = conductor.net_id
        if net_id is None:
            continue
        net = nets_by_id.get(net_id)
        if net is None or net.current_a is None:
            continue
        current_a = net.current_a

        # One model, shared with the build guide: see trace_electrical above.
        electrical = trace_electrical(conductor, doc.board, current_a, options)
        cross_section_mm2 = electrical.cross_section_mm2
        capacity_a = electrical.capacity_a
        if current_a <= capacity_a:
            continue

        length_mm = electrical.length_mm
        total_r = electrical.resistance_ohm
        drop_v = electrical.drop_v if electrical.drop_v is not None else 0.0
        spine = conductor.spine
        spine_note = f" + {spine.gauge} mm {spine.material} spine" if spine is not None else ""
        recommendation = (
            ""
            if spine is not None
            else " Adding a wire spine typically cuts this resistance by roughly an order of magnitude."
        )

        violations.append(
            DrcViolation(
                rule="current-capacity",
                severity="warning",
                message=(
                    f"Net '{net.name}' declares {current_a} A but solder trace {conductor.id} "
                    f"{_conductor_ends(conductor.path, board=doc.board)} "
                    f"({conductor.buildup} buildup{spine_note}) has an estimated cross-section of "
                    f"{cross_section_mm2:.3f} mm² (~{capacity_a:.2f} A capacity at "
                    f"{options.max_current_density_a_per_mm2} A/mm²) — inadequate. Estimated resistance "
                    f"~{total_r * 1000:.2f} mΩ over {length_mm:.1f} mm, giving a ~{drop_v * 1000:.1f} "
                    f"mV drop at rated current.{recommendation}"
                ),
                holes=tuple(conductor.path),
                conductor_ids=(conductor.id,),
            )
        )
    return violations


def _wire_kind_label(conductor: WireConductor) -> str:
    """"insulated wire", "bare wire", "top jumper" -- the words the build guide uses."""
    return conductor.kind.replace("-", " ")


def _wire_current_violation(
    conductor: WireConductor,
    nets_by_id: Mapping[NetId, Net],
    board: Board,
    options: DrcOptions,
) -> DrcViolation | None:
    """Rule 9 for a wire: the gauge it will be cut in against the current its net declares.

    "The gauge it will be cut in" is ``wiregauge.cut_gauge_awg`` -- the one the document
    names, or, where it names none, the one the build guide would print -- so this rule and
    the cut list measure the same wire. That makes a wire with no stored gauge almost always
    fine by construction, and that is correct rather than vacuous: the guide chooses its
    gauge FROM the current, heavier where the current needs it. What remains to report is a
    gauge somebody or something stored that the net has since outgrown -- a 0.9 A rail
    routed in AWG 24 and later declared 14 A -- and a current no stocked gauge carries.
    """
    net_id = conductor.net_id
    if net_id is None:
        return None
    net = nets_by_id.get(net_id)
    if net is None or net.current_a is None:
        return None
    current_a = net.current_a
    density = options.max_wire_current_density_a_per_mm2
    awg = cut_gauge_awg(conductor.gauge_awg, current_a, density)
    capacity_a = wire_capacity_a(awg, density)
    if current_a <= capacity_a:
        return None

    stated = (
        f"is AWG {awg},"
        if conductor.gauge_awg is not None
        else f"would be cut in AWG {awg}, the heaviest gauge this tool names,"
    )
    minimum = minimum_awg_for_current(current_a, density)
    if minimum is None:
        advice = (
            f" No hookup wire up to AWG {HEAVIEST_AWG} carries that: split it across "
            "parallel runs, or bring this current onto the board on a terminal rated for it."
        )
    else:
        advice = f" Use AWG {minimum} or heavier."
        if not fits_hole(minimum, board.drill_diameter):
            advice += (
                f" AWG {minimum} is {awg_diameter_mm(minimum):.2f} mm of copper and will not "
                f"go through this board's {board.drill_diameter:g} mm holes, so it has to be "
                "lap-soldered onto the pads or the current brought in on a terminal."
            )
    return DrcViolation(
        rule="current-capacity",
        severity="warning",
        message=(
            f"Net '{net.name}' declares {current_a} A but {_wire_kind_label(conductor)} "
            f"{conductor.id} {_conductor_ends(conductor.path, board=board)} {stated} "
            f"{awg_area_mm2(awg):.3f} mm² (~{capacity_a:.2f} A capacity at {density:g} "
            f"A/mm²) — inadequate.{advice}"
        ),
        holes=tuple(conductor.path),
        conductor_ids=(conductor.id,),
    )


# ---------------------------------------------------------------------------
# Rule 9b -- a wire too thick for the board's holes (warning) -- Python only
# ---------------------------------------------------------------------------


def _check_wire_hole_fit(doc: PerfDocument, options: DrcOptions) -> list[DrcViolation]:
    """A wire whose conductor is wider than the holes it is meant to go through.

    The other half of letting the current choose the gauge: 14 A wants AWG 14, which is
    1.63 mm of copper, and a perfboard is usually drilled 1.0 mm. Nothing about that is
    visible from above, the router lays the wire hole to hole like any other, and the cut
    list prints a gauge the builder then cannot push through the board. AWG 18 (1.02 mm) is
    already too wide for a 1.0 mm hole, and the guide has printed it for every net
    declaring 5 A or more since it first printed a gauge.

    Measured at ``cut_gauge_awg`` for the same reason rule 9 is: this is the wire the cut
    list will name. A warning, not an error -- lap-soldering a heavy lead onto the pad face
    is a real technique, just a different step from the one the guide describes.
    """
    violations: list[DrcViolation] = []
    nets_by_id: dict[NetId, Net] = {n.id: n for n in doc.nets}
    drill = doc.board.drill_diameter
    density = options.max_wire_current_density_a_per_mm2
    for conductor in doc.conductors:
        if not isinstance(conductor, WireConductor):
            continue
        net = nets_by_id.get(conductor.net_id) if conductor.net_id is not None else None
        current_a = net.current_a if net is not None else None
        awg = cut_gauge_awg(conductor.gauge_awg, current_a, density)
        if fits_hole(awg, drill):
            continue
        why = (
            ""
            if conductor.gauge_awg is not None or current_a is None
            else f" (the gauge the cut list names for {current_a} A)"
        )
        violations.append(
            DrcViolation(
                rule="wire-too-thick-for-hole",
                severity="warning",
                message=(
                    f"{_wire_kind_label(conductor).capitalize()} {conductor.id} "
                    f"{_conductor_ends(conductor.path, board=doc.board)} is AWG {awg}{why}, "
                    f"{awg_diameter_mm(awg):.2f} mm of copper, and this board's holes are "
                    f"drilled {drill:g} mm: its ends will not go through them. Lap-solder it "
                    "onto the pad faces instead, or bring this current onto the board on a "
                    "terminal rated for it."
                ),
                holes=(conductor.path[0], conductor.path[-1]) if conductor.path else (),
                conductor_ids=(conductor.id,),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 10 -- creepage (warning) -- PLAN.md §5.2 rule 7
# ---------------------------------------------------------------------------


def _check_creepage(
    doc: PerfDocument,
    options: DrcOptions,
    node_index: Mapping[str, PhysicalNet],
) -> list[DrcViolation]:
    violations: list[DrcViolation] = []
    nets_by_id: dict[NetId, Net] = {n.id: n for n in doc.nets}
    seen_pairs: set[str] = set()

    for conductor in doc.conductors:
        net_id = conductor.net_id
        if net_id is None:
            continue
        net = nets_by_id.get(net_id)
        if net is None or net.voltage_v is None:
            continue
        voltage_v = net.voltage_v
        if voltage_v <= options.creepage_voltage_threshold_v:
            continue

        path = conductor.path
        if len(path) == 0:
            continue
        first_hole = path[0]
        own_net = node_index.get(_node_side_key(first_hole, conductor.side))

        for hole in path:
            for neighbor in neighbors4(hole, doc.board):
                neighbor_net = node_index.get(_node_side_key(neighbor, conductor.side))
                if neighbor_net is None:
                    continue
                if own_net is not None and neighbor_net.id == own_net.id:
                    continue

                pair_key = f"{conductor.id}|{hole_key(hole)}|{hole_key(neighbor)}"
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)

                violations.append(
                    DrcViolation(
                        rule="creepage-clearance",
                        severity="warning",
                        message=(
                            f"High voltage: net '{net.name}' ({voltage_v} V) conductor {conductor.id} "
                            f"runs through {_safe_hole(hole, doc.board)}, directly next to {_safe_hole(neighbor, doc.board)} on "
                            f"a different net. 2.54 mm hole spacing is near the practical creepage limit "
                            f"above {options.creepage_voltage_threshold_v} V — increase clearance (skip a "
                            f"row/column) or reroute before building."
                        ),
                        holes=(hole, neighbor),
                        conductor_ids=(conductor.id,),
                    )
                )
    return violations


# ---------------------------------------------------------------------------
# Rule 11 -- excessive lead-bend length (warning)
# ---------------------------------------------------------------------------


def _check_lead_bend_length(doc: PerfDocument, options: DrcOptions) -> list[DrcViolation]:
    violations: list[DrcViolation] = []
    for conductor in doc.conductors:
        if not isinstance(conductor, LeadBendConductor):
            continue
        if len(conductor.path) == 0:
            continue
        first = conductor.path[0]
        last = conductor.path[-1]

        length = manhattan(first, last)
        if length <= options.max_lead_bend_holes:
            continue

        violations.append(
            DrcViolation(
                rule="lead-bend-too-long",
                severity="warning",
                message=(
                    f"Lead bend on {conductor.component_id} pin {conductor.pin_number} spans {length} "
                    f"holes ({_safe_hole(first, doc.board)} to {_safe_hole(last, doc.board)}), beyond the "
                    f"{options.max_lead_bend_holes}-hole reliability threshold. A long bent lead is "
                    f"mechanically fragile — use a wire instead."
                ),
                holes=(first, last),
                component_ids=(conductor.component_id,),
                conductor_ids=(conductor.id,),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 12 -- pin not connected to anything (warning)
# ---------------------------------------------------------------------------


def _check_unconnected_pins(
    doc: PerfDocument,
    lookup: FootprintLookup,
    physical_nets: Sequence[PhysicalNet],
) -> list[DrcViolation]:
    """Minimal connectivity check: a schematic pin whose physical net contains no
    conductor and no other pin is definitely floating. This deliberately stops
    short of full OPEN/SHORT/FLOATING classification against the schematic
    (PLAN.md §5.1) -- that is lvs.py's job. A pin with a conductor attached that
    goes nowhere useful is an "open", not caught here; only total isolation is.
    """
    violations: list[DrcViolation] = []
    components_by_ref: dict[str, ComponentInstance] = {c.ref: c for c in doc.components}
    seen: set[str] = set()

    for net in doc.nets:
        for node in net.nodes:
            key = f"{node.component_ref}.{node.pin}"
            if key in seen:
                continue
            seen.add(key)

            phys_net = _physical_net_for_pin(
                physical_nets, PhysicalPinRef(component_ref=node.component_ref, pin=node.pin)
            )
            if phys_net is None:
                continue  # unresolvable pin: not this rule's concern
            if len(phys_net.pins) > 1 or len(phys_net.conductor_ids) > 0:
                continue  # touches something

            component = components_by_ref.get(node.component_ref)
            footprint = lookup(component.footprint_id) if component is not None else None
            hole = (
                pin_hole(component, footprint, node.pin)
                if component is not None and footprint is not None
                else None
            )

            violations.append(
                DrcViolation(
                    rule="pin-not-connected",
                    severity="warning",
                    message=(
                        f"Pin {node.pin} of {node.component_ref} (net '{net.name}') is not connected to "
                        f"anything: no conductor touches it and it shares no hole with another pin."
                    ),
                    holes=(hole,) if hole is not None else (),
                    component_ids=(component.id,) if component is not None else (),
                )
            )
    return violations


# ---------------------------------------------------------------------------
# Rule 13 -- heat proximity (warning) -- PLAN.md §5.2 rule 9
# ---------------------------------------------------------------------------


def _check_heat_proximity(
    doc: PerfDocument, lookup: FootprintLookup, options: DrcOptions
) -> list[DrcViolation]:
    """A part that runs hot sitting too close to one that minds.

    Measured between BODY CENTRES, not anchors. An anchor is pin 1, which on a TO-220 is
    at one end of a 10 mm tab and on a DIP is a corner: measuring from it reports a
    distance that changes when the part is merely rotated. placer.py uses the same
    measure and the same clearance, so a board it hands back as clear does not come
    straight back here as a warning.
    """
    violations: list[DrcViolation] = []

    boxes: list[tuple[ComponentInstance, Footprint, _Aabb]] = []
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        box = _component_aabb(component, footprint, doc.board)
        if box is not None:
            boxes.append((component, footprint, box))

    for (a_component, a_footprint, a_box), (b_component, b_footprint, b_box) in (
        itertools.combinations(boxes, 2)
    ):
        a_archetype = a_footprint.body.archetype
        b_archetype = b_footprint.body.archetype
        if not is_heat_pair(a_archetype, b_archetype):
            continue

        # Name the hot part first regardless of document order, so the message reads the
        # same way every time and the sort key does not depend on which was placed first.
        if a_archetype in HEAT_SOURCE_ARCHETYPES:
            source, source_box, source_archetype = a_component, a_box, a_archetype
            victim, victim_box, victim_archetype = b_component, b_box, b_archetype
        else:
            source, source_box, source_archetype = b_component, b_box, b_archetype
            victim, victim_box, victim_archetype = a_component, a_box, a_archetype

        distance = box_centre_distance_mm(
            (source_box.min_x, source_box.max_x, source_box.min_y, source_box.max_y),
            (victim_box.min_x, victim_box.max_x, victim_box.min_y, victim_box.max_y),
        )
        if distance >= options.heat_clearance_mm:
            continue

        violations.append(
            DrcViolation(
                rule="heat-proximity",
                severity="warning",
                message=(
                    f"{victim.ref} ({victim_archetype}, at {_safe_hole(victim.anchor, doc.board)}) sits "
                    f"{distance:.1f} mm from {source.ref} ({source_archetype}, at "
                    f"{_safe_hole(source.anchor, doc.board)}), inside the "
                    f"{options.heat_clearance_mm:g} mm heat clearance. An electrolytic loses "
                    f"roughly half its rated life for every 10 °C it runs hotter — move it, "
                    f"turn the tab away, or expect to replace it."
                ),
                holes=(source.anchor, victim.anchor),
                component_ids=(source.id, victim.id),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 14 -- part taller than the build allows (warning) -- PLAN.md §5.2 rule 8
# ---------------------------------------------------------------------------


def _check_component_height(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """Parts standing taller than the clear height the document declares.

    Silent until ``doc.height_limit_mm`` is set, which is the honest default: with no
    case chosen there is no height to be too tall for, and inventing one would mean
    warning about a board that is fine.

    This is the rule PLAN.md §8.4 gives as 3D's first functional justification. From
    directly above — which is every view a 2D editor can offer — a 20 mm TO-220 and a
    2.3 mm resistor look identical, and the part that does not fit the box is found when
    the lid does not close.
    """
    limit = doc.height_limit_mm
    if limit is None:
        return []

    violations: list[DrcViolation] = []
    for component in doc.components:
        if component.side != "top":
            # The limit is the case's clear height above the board; below it, a part has
            # the stand-offs, which no board says the height of yet.
            continue
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        if footprint.body_height <= limit:
            continue

        violations.append(
            DrcViolation(
                rule="component-too-tall",
                severity="warning",
                message=(
                    f"{component.ref} ({footprint.name}, at {_safe_hole(component.anchor, doc.board)}) stands "
                    f"{footprint.body_height:g} mm above the board, over the {limit:g} mm of clear "
                    f"height this build declares. Lay it down, choose a lower-profile part, or "
                    f"raise the limit if the case turned out to be deeper."
                ),
                holes=(component.anchor,),
                component_ids=(component.id,),
            )
        )
    return violations


# ---------------------------------------------------------------------------
# Rule 15 -- top jumper trapped under a body (warning) -- PLAN.md §5.2 rule 8
# ---------------------------------------------------------------------------


def _check_jumper_under_body(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """A component-side jumper that has to run underneath a part.

    The perfboard router refuses to lay one (see router.py's top-jumper branch, which asks
    ``occupancy.body_covers`` exactly as this does), and the stripboard and breadboard
    planners lay one only where no pair of free holes keeps it out
    (``striproute.UNDER_BODY_COST``), so a routed board holds one only where nothing
    else would join its islands. Two things still produce them and neither said a word
    before this rule existed:
    drawing a jumper by hand, and — the common one — MOVING A PART ON TOP OF AN EXISTING
    JUMPER, where the copper was legal when it was laid and is not any more.

    A warning rather than an error, because it IS buildable: a wire threaded under a DIP
    socket is ordinary perfboard practice. What it is not is buildable in any order —
    the jumper has to go down before the part does, which is what the guide's phase 1
    already assumes. So this reports a constraint on the build, not a defect in it.

    Only holes STRICTLY BETWEEN the jumper's ends count. A jumper terminating on a pin is
    soldered into that hole, and for most footprints — a DIP, an electrolytic, a TO-92 —
    the body's bounding box covers its own pin holes, so counting the ends would flag
    every jumper that lands on a part. That makes this rule a strict subset of the
    router's guard, which is the right direction: DRC never objects to copper the router
    was willing to lay.

    A part mounted off the board is not over anything: what stands on its pads is the ends
    of its wires, and a jumper between two of them goes in whenever the builder likes. A
    battery and a motor on a stripboard were two warnings to solder a link before "fitting"
    parts that are never on the board.
    """
    jumpers = [c for c in doc.conductors if c.kind == "top-jumper" and len(c.path) >= 2]
    if not jumpers:
        return []

    occupancy = build_occupancy(doc, lookup)
    components_by_id: dict[ComponentId, ComponentInstance] = {c.id: c for c in doc.components}
    heights: dict[ComponentId, float] = {}
    off_board: set[ComponentId] = set()
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is not None:
            heights[component.id] = footprint.body_height
            if footprint.body.archetype == "flying-leads":
                off_board.add(component.id)

    violations: list[DrcViolation] = []
    for conductor in jumpers:
        path = conductor.path
        ends = {hole_key(path[0]), hole_key(path[-1])}

        # First hole under each part, in path order: one violation per part crossed,
        # not one per hole, so running the length of a DIP is a single message.
        first_hole: dict[ComponentId, HoleCoord] = {}
        for from_, to in itertools.pairwise(path):
            for hole in holes_under_line(from_, to):
                if hole_key(hole) in ends:
                    continue
                component_id = occupancy.body_covers(hole, "top")
                if component_id is None or component_id in off_board:
                    continue
                first_hole.setdefault(component_id, hole)

        for component_id, hole in first_hole.items():
            crossed_part = components_by_id.get(component_id)
            if crossed_part is None:
                continue
            height = heights.get(component_id)
            height_note = f"{height:g} mm tall" if height is not None else "a part"
            # Nothing is soldered on a breadboard: its jumpers are pushed in.
            fit = "Push in" if is_breadboard(doc.board) else "Solder"
            violations.append(
                DrcViolation(
                    rule="jumper-under-body",
                    severity="warning",
                    message=(
                        f"Top jumper {conductor.id} ({_safe_hole(path[0], doc.board)} to "
                        f"{_safe_hole(path[-1], doc.board)}) passes under {crossed_part.ref}, which is "
                        f"{height_note} and covers {_safe_hole(hole, doc.board)} [axis-aligned "
                        f"bounding-box check]. {fit} the jumper before fitting "
                        f"{crossed_part.ref}, or the part has to come off to reach it."
                    ),
                    holes=(hole, crossed_part.anchor),
                    component_ids=(crossed_part.id,),
                    conductor_ids=(conductor.id,),
                )
            )
    return violations


# ---------------------------------------------------------------------------
# A part on the solder side (docs/ARCHITECTURE.md, "A part on the solder side is turned
# over, not reflected")
# ---------------------------------------------------------------------------

#: How long to leave the leads of a part on the solder side of a single-sided board, so
#: the iron reaches the pad past its body: the joint is made on the same face as the body.
SOLDER_SIDE_LEAD_MM = 5


def joint_face(component: ComponentInstance, board: Board) -> BoardSide:
    """The face a part's leads are soldered on. A part on the component side comes through
    to the solder side, as always; one on the solder side comes through to the component
    side -- unless the board is single-sided, with no copper there, and then its joints
    are on its own face, beside its own body."""
    if component.side == "top" or board.single_sided:
        return "bottom"
    return "top"


def _check_copper_under_body(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """Copper on a face, under a body on that face that is not its own.

    ``jumper-under-body`` turned over. A part on the solder side stands on whatever is on
    that face under it: a solder trace, a bare or insulated wire, a lead bend, another
    part's joint. The guide lays the copper first, so the board can be built; once the part
    is fitted it is hidden, and has to come off to rework it. And a part put in from
    underneath on a double-sided board is soldered on the COMPONENT side, so a body there
    over its joint is the same thing from above.

    Conductors are measured as ``jumper-under-body`` measures a jumper: on the holes
    strictly between their ends, so copper that ENDS at a part's pin is not named -- the
    body's box covers its own pin holes. The router lays none of it (its trace search and
    its wires keep from under a solder-side body), so this names copper drawn by hand or a
    part moved over copper already laid. A warning, one per (copper, part) pair. A
    stripboard's strips are not counted: they are the board, there before any part is, and
    a part on the solder side of a stripboard stands on them by definition.
    """
    if not any(component.side == "bottom" for component in doc.components) and not any(
        is_solder_trace(c) and c.side == "top" for c in doc.conductors
    ):
        return []
    occupancy = build_occupancy(doc, lookup)
    by_id = {component.id: component for component in doc.components}
    violations: list[DrcViolation] = []

    for conductor in doc.conductors:
        if conductor.kind == "strip" or len(conductor.path) < 2:
            continue
        # The component side holds solder only since 0.25. A wire there is a top jumper,
        # whose body rule is jumper-under-body; a trace there is laid among the fitted
        # parts, after them (the guide's phase 7), so under one it cannot be laid at all.
        if conductor.side == "top" and not is_solder_trace(conductor):
            continue
        face: BoardSide = conductor.side
        ends = {hole_key(conductor.path[0]), hole_key(conductor.path[-1])}
        holes = (
            list(conductor.path)
            if contacts_every_path_hole(conductor)
            else [h for p, q in itertools.pairwise(conductor.path) for h in holes_under_line(p, q)]
        )
        first: dict[ComponentId, HoleCoord] = {}
        for hole in holes:
            if hole_key(hole) in ends:
                continue
            under = occupancy.body_covers(hole, face)
            if under is not None and under not in first:
                first[under] = hole
        for component_id, hole in first.items():
            part = by_id[component_id]
            what = (
                f"{_conductor_words(conductor.kind)} {conductor.id} "
                f"({_safe_hole(conductor.path[0], doc.board)} to "
                f"{_safe_hole(conductor.path[-1], doc.board)})"
            )
            violations.append(
                DrcViolation(
                    rule="copper-under-body",
                    severity="warning",
                    message=(
                        f"{what} runs under {part.ref}, which is on the solder side and "
                        f"covers {_safe_hole(hole, doc.board)}. Lay it before fitting "
                        f"{part.ref}, or the part has to come off to reach it."
                        if face == "bottom"
                        else f"{what} runs under {part.ref} on the component side and covers "
                        f"{_safe_hole(hole, doc.board)}. Copper on the component side is laid "
                        f"after the parts, so it cannot be laid there once {part.ref} is "
                        f"fitted: route it clear of {part.ref}."
                    ),
                    holes=(hole, part.anchor),
                    component_ids=(part.id,),
                    conductor_ids=(conductor.id,),
                )
            )

    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        face = joint_face(component, doc.board)
        named: set[ComponentId] = set()
        for _pin, hole in all_pin_holes(component, footprint):
            under = occupancy.body_covers(hole, face)
            if under is None or under == component.id or under in named:
                continue
            body = by_id[under]
            if body.side != "bottom" and component.side != "bottom":
                continue
            named.add(under)
            violations.append(
                DrcViolation(
                    rule="copper-under-body",
                    severity="warning",
                    message=(
                        f"{component.ref}'s joint at {_safe_hole(hole, doc.board)} is under "
                        f"{body.ref}, on the {_face_words(face)} side. Solder {component.ref} "
                        f"before fitting {body.ref}, or the joint cannot be reached or "
                        f"reworked."
                    ),
                    holes=(hole, body.anchor),
                    component_ids=(component.id, body.id),
                )
            )
    return violations


def _check_joint_under_body(doc: PerfDocument, lookup: FootprintLookup) -> list[DrcViolation]:
    """A part on the solder side of a single-sided board, its joints under its own body.

    Its leads come out on the component side, where a single-sided board has no copper, so
    each joint is made on the solder side, on the body's own face. Where the body covers
    its own pins the iron has to reach under it. A body SEATED on the board
    (``model.SEATED_ARCHETYPES``: a chip, a relay, a header's plastic) leaves no way at all,
    and that is an error. A part standing on its leads -- the LED or the sensor the issue
    asking for this was about -- is built with its leads left long, and that is a warning
    saying so. A part off the board (``flying-leads``) has no body here.
    """
    if not doc.board.single_sided:
        return []
    violations: list[DrcViolation] = []
    for component in doc.components:
        if component.side != "bottom":
            continue
        footprint = lookup(component.footprint_id)
        if footprint is None or not footprint.body_outline:
            continue
        if footprint.body.archetype == "flying-leads":
            continue
        under = list(pins_under_own_body(component, footprint, doc.board))
        if not under:
            continue
        seated = footprint.body.archetype in SEATED_ARCHETYPES
        where = ", ".join(_safe_hole(hole, doc.board) for hole in under)
        violations.append(
            DrcViolation(
                rule="joint-under-body",
                severity="error" if seated else "warning",
                message=(
                    f"{component.ref} is on the solder side of a single-sided board, so its "
                    f"leads are soldered on the solder side, and its body sits on the board "
                    f"over its joints ({where}): the iron cannot reach them. Put it on the "
                    f"component side, or use a double-sided board."
                    if seated
                    else f"{component.ref} is on the solder side of a single-sided board, so "
                    f"its leads are soldered on the solder side, under its own body "
                    f"({where}). Leave the leads about {SOLDER_SIDE_LEAD_MM} mm long so the "
                    f"iron reaches the pads, or use a double-sided board."
                ),
                holes=tuple(under),
                component_ids=(component.id,),
            )
        )
    return violations


def _check_copper_at_covered_pins(
    doc: PerfDocument, lookup: FootprintLookup
) -> list[DrcViolation]:
    """Copper on a face at a pin its own part's body covers on that face
    (``OccupancyIndex.covered_pin``): a trace that touches the pad, or a wire that ends on
    it. On the component side that is a part fitted the usual way; on the solder side, a part
    turned over onto it, whose joints are made on the component side. A seated body -- a
    header's plastic, a chip, a terminal block -- sits on the board over the pad, so the
    joint cannot be made, and that is an error; a part standing on its leads clears it with
    the leads left long, and that is a warning saying so. The router lays none of it; this
    names copper drawn by hand, or a part fitted over copper already laid. On a board with no
    component-side copper a part on the solder side is named by ``joint-under-body`` instead."""
    occupancy = build_occupancy(doc, lookup)
    refs = {component.id: component.ref for component in doc.components}
    violations: list[DrcViolation] = []
    for conductor in doc.conductors:
        if not conductor.path:
            continue
        face = conductor.side
        other = _face_words("top" if face == "bottom" else "bottom")
        ends = (conductor.path[0], conductor.path[-1])
        touched = conductor.path if contacts_every_path_hole(conductor) else ends
        for hole in dict.fromkeys(touched):
            covered = occupancy.covered_pin(hole, face)
            if covered is None:
                continue
            component_id, seated = covered
            ref = refs.get(component_id, component_id)
            where = _safe_hole(hole, doc.board)
            said = f"{_conductor_words(conductor.kind)} {conductor.id} is soldered at {where}"
            violations.append(
                DrcViolation(
                    rule="copper-at-covered-pin",
                    severity="error" if seated else "warning",
                    message=(
                        f"{said}, {ref}'s pin, on the {_face_words(face)} side, where {ref}'s "
                        f"body sits on the board over the pad: the joint cannot be made. Lay it "
                        f"on the {other} side."
                        if seated
                        else f"{said}, {ref}'s pin, on the {_face_words(face)} side, under "
                        f"{ref}'s body. Fit {ref} with its leads left about "
                        f"{SOLDER_SIDE_LEAD_MM} mm long so the iron reaches the pad, or lay it "
                        f"on the {other} side."
                    ),
                    holes=(hole,),
                    conductor_ids=(conductor.id,),
                    component_ids=(component_id,),
                )
            )
    return violations


def _face_words(face: BoardSide) -> str:
    return "solder" if face == "bottom" else "component"


def _conductor_words(kind: str) -> str:
    return {
        "solder-trace": "Solder trace",
        "solder-trace-wired": "Solder trace",
        "bare-wire": "Bare wire",
        "insulated-wire": "Insulated wire",
        "lead-bend": "Bent lead",
        "top-jumper": "Top jumper",
    }.get(kind, "Conductor")


# ---------------------------------------------------------------------------
# Aggregation and deterministic ordering
# ---------------------------------------------------------------------------


def _violation_sort_key(
    v: DrcViolation,
) -> tuple[str, str, tuple[tuple[int, int], ...], str]:
    """Total order over violations: by rule id, then severity, then the holes they
    name, then the message as a final tiebreaker. This is what makes `run_drc`'s
    output reproducible and diffable regardless of the (irrelevant) order rules
    happened to run in internally.

    The holes component is a tuple of (col, row) pairs rather than a hand-rolled
    comparator: Python's tuple ordering already compares element-by-element and
    treats a shorter tuple that is a prefix of a longer one as "less", which is
    exactly drc.ts's `compareHoleArrays` behaviour -- reusing it here needs no
    separate comparison function.
    """
    return (
        v.rule,
        v.severity,
        tuple((h.col, h.row) for h in v.holes),
        v.message,
    )


def run_drc(
    doc: PerfDocument,
    lookup: FootprintLookup,
    options: DrcOptions = DEFAULT_DRC_OPTIONS,
) -> list[DrcViolation]:
    """Runs every DRC rule over `doc` and returns all violations, sorted
    deterministically (see `_violation_sort_key`). `lookup` resolves footprints
    exactly as connectivity.py's FootprintLookup does; components with an unknown
    footprint are silently skipped by whichever rules need footprint data,
    matching connectivity.py's own behaviour.
    """
    physical_nets = extract_physical_nets(doc, lookup)
    node_index = _build_node_net_index(physical_nets)
    conductor_net_index = _build_conductor_net_index(physical_nets)

    violations: list[DrcViolation] = [
        *_check_component_body_overlap(doc, lookup),
        *_check_under_module(doc, lookup),
        *_check_components_off_board(doc, lookup),
        *_check_conductors_off_board(doc),
        *_check_unknown_footprints(doc, lookup),
        *_check_superseded_footprints(doc),
        *_check_body_overhang(doc, lookup),
        *_check_wire_entries(doc, lookup),
        *_check_usb_sockets(doc, lookup),
        *_check_duplicate_pin_holes(doc, lookup),
        *_check_crossing_conductors(doc, conductor_net_index),
        *_check_conductor_geometry_crossings(doc, conductor_net_index),
        *_check_wire_over_joint(doc, lookup, node_index, conductor_net_index),
        *_check_solder_trace_paths(doc),
        *_check_solder_trace_proximity(doc, lookup, node_index),
        *_check_mounting_hole_conflicts(doc, lookup),
        *_check_edge_connector_conflicts(doc, lookup),
        *_check_mounting_hole_clearance(doc, lookup),
        *_check_mounting_hole_edges(doc),
        *_check_cut_track_conflicts(doc, lookup),
        *_check_holeless_positions(doc, lookup),
        *_check_breadboard_conductors(doc),
        *_check_wrong_rails(doc, lookup),
        *_check_pad_lifting_risk(doc, options),
        *_check_solder_trace_feasibility(doc, options),
        *_check_current_capacity(doc, options),
        *_check_wire_hole_fit(doc, options),
        *_check_creepage(doc, options, node_index),
        *_check_lead_bend_length(doc, options),
        *_check_unconnected_pins(doc, lookup, physical_nets),
        *_check_heat_proximity(doc, lookup, options),
        *_check_component_height(doc, lookup),
        *_check_jumper_under_body(doc, lookup),
        *_check_copper_under_body(doc, lookup),
        *_check_copper_on_padless_face(doc),
        *_check_rails(doc, lookup),
        *_check_copper_at_covered_pins(doc, lookup),
        *_check_joint_under_body(doc, lookup),
    ]

    violations.sort(key=_violation_sort_key)
    return violations
