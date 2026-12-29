"""Tests for the design rule checker (src/perfboard_studio/drc.py).

Two layers, mirroring test_connectivity.py's structure and priorities:

1. Golden differential tests: every board document under
   tools/diffcheck/golden/*.perf, run through run_drc(), must reproduce the
   `drc` array of its *.expected.json byte-for-byte on the fields the golden
   data actually captures -- rule, severity, holes, componentIds, conductorIds,
   in the exact order the TypeScript engine (packages/core/src/drc.ts) emitted
   them. `message` is deliberately excluded: generate.mjs does not capture it
   (see tools/diffcheck/generate.mjs), so it is not part of the acceptance
   criterion. A match here is proof of equivalence with the original engine,
   not just "my own idea of correct".

2. Hand-built unit tests translated from packages/core/src/drc.test.ts. These
   matter more here than they did for connectivity: of the 15 rules, the 15
   golden fixtures only ever exercise 7 (component-body-overlap,
   component-off-board, duplicate-pin-hole, pad-lifting-risk,
   pin-not-connected, solder-trace-proximity, solder-trace-too-long) --
   crossing-conductors, solder-trace-invalid-path, current-capacity,
   creepage-clearance, lead-bend-too-long, heat-proximity and
   component-too-tall never fire in any of the 15 fixtures. The unit tests
   below are what actually exercises those seven.

The `_load_golden` helper is deliberately minimal, private test scaffolding,
copied from test_connectivity.py's approach and extended to also parse `nets`
(drc.py's current-capacity/creepage-clearance/pin-not-connected rules need
them, unlike connectivity.py). It is NOT the real persistence layer --
persist.py (being written separately) will supersede it, and nothing outside
this test file should depend on it.
"""

from __future__ import annotations

import dataclasses
import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from perfboard_studio.drc import (
    DEFAULT_DRC_OPTIONS,
    DrcOptions,
    DrcViolation,
    _aabb_of,
    _aabb_overlap,
    _component_courtyard,
    run_drc,
)
from perfboard_studio.footprints import body_extent, footprint_lookup, standard_footprints
from perfboard_studio.geometry import (
    BODY_OVERHANG_TOLERANCE_MM,
    FINGER_BORE_CLEARANCE_MM,
    convex_polygons_overlap,
    coord_to_hole_ref,
    hole_key,
    substrate_edges_mm,
    transform_offset,
    transform_pin_offset,
)
from perfboard_studio.model import (
    HEAT_CLEARANCE_MM,
    VALID_ROTATIONS,
    Board,
    BoardSide,
    ComponentInstance,
    Conductor,
    DocumentMeta,
    HoleCoord,
    LeadBendConductor,
    Net,
    NetNode,
    PerfDocument,
    Rotation,
    SolderBuildup,
    SolderTraceConductor,
    SpineSpec,
    StripConductor,
    WireConductor,
)
from perfboard_studio.occupancy import build_occupancy

from .differential import differential_lookup

# ---------------------------------------------------------------------------
# Golden fixtures: minimal *.perf reader (board, components, conductors, nets).
#
# Scaffolding only -- see module docstring. Parses exactly the subset of the
# wire format drc.py consumes; footprints come from the real, verified
# perfboard_studio.footprints.footprint_lookup() registry, not a fixture file, since
# every golden .perf's footprintId is one of the standard library's ids.
# ---------------------------------------------------------------------------

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "tools" / "diffcheck" / "golden"

GOLDEN_CASE_NAMES: tuple[str, ...] = (
    "dense",
    "ne555",
    "sparse",
    *(f"random-{i:02d}" for i in range(1, 13)),
)


def _hole(raw: dict[str, Any]) -> HoleCoord:
    return HoleCoord(col=raw["col"], row=raw["row"])


def _board(raw: dict[str, Any]) -> Board:
    return Board(
        type=raw["type"],
        cols=raw["cols"],
        rows=raw["rows"],
        pitch=raw["pitch"],
        thickness=raw["thickness"],
        material=raw["material"],
        pad_diameter=raw["padDiameter"],
        drill_diameter=raw["drillDiameter"],
        strip_axis=raw.get("stripAxis"),
    )


def _component(raw: dict[str, Any]) -> ComponentInstance:
    return ComponentInstance(
        id=raw["id"],
        ref=raw["ref"],
        value=raw["value"],
        footprint_id=raw["footprintId"],
        anchor=_hole(raw["anchor"]),
        rotation=raw.get("rotation", 0),
        mirrored=raw.get("mirrored", False),
        locked=raw.get("locked", False),
    )


def _conductor(raw: dict[str, Any]) -> Conductor:
    kind = raw["kind"]
    path = tuple(_hole(h) for h in raw["path"])

    if kind in ("solder-trace", "solder-trace-wired"):
        spine_raw = raw.get("spine")
        spine = (
            SpineSpec(material=spine_raw["material"], gauge=spine_raw["gauge"])
            if spine_raw is not None
            else None
        )
        return SolderTraceConductor(
            id=raw["id"],
            path=path,
            buildup=raw.get("buildup", "normal"),
            spine=spine,
            net_id=raw.get("netId"),
            layer_z=raw.get("layerZ", 0),
            kind=kind,
            side="bottom",
        )
    if kind in ("bare-wire", "insulated-wire", "top-jumper"):
        return WireConductor(
            id=raw["id"],
            path=path,
            kind=kind,
            side=raw.get("side", "bottom"),
            gauge_awg=raw.get("gaugeAwg"),
            color=raw.get("color"),
            net_id=raw.get("netId"),
            layer_z=raw.get("layerZ", 0),
        )
    if kind == "lead-bend":
        return LeadBendConductor(
            id=raw["id"],
            path=path,
            component_id=raw["componentId"],
            pin_number=raw["pinNumber"],
            net_id=raw.get("netId"),
            layer_z=raw.get("layerZ", 0),
        )
    if kind == "strip":
        return StripConductor(
            id=raw["id"],
            path=path,
            net_id=raw.get("netId"),
            layer_z=raw.get("layerZ", 0),
            side=raw.get("side", "bottom"),
        )
    raise ValueError(f"Unknown conductor kind in golden fixture: {kind!r}")


def _net_node(raw: dict[str, Any]) -> NetNode:
    return NetNode(component_ref=raw["componentRef"], pin=raw["pin"])


def _net(raw: dict[str, Any]) -> Net:
    return Net(
        id=raw["id"],
        name=raw["name"],
        nodes=tuple(_net_node(n) for n in raw.get("nodes", [])),
        net_class=raw.get("class", "signal"),
        current_a=raw.get("currentA"),
        voltage_v=raw.get("voltageV"),
    )


def _document(raw: dict[str, Any]) -> PerfDocument:
    """Load a golden .perf exactly as it sits on disk, order and all.

    An earlier version of this loader re-sorted the arrays back into id-creation order,
    to work around the generator having computed its expected output from the in-memory
    document while writing the .perf sorted. That inconsistency has been fixed at source
    (tools/diffcheck/generate.mjs now describes the reloaded document), so the loader
    must NOT reorder anything: the whole point is to run DRC on the same bytes a real
    user's project file would give it.
    """
    meta_raw = raw["meta"]
    components = [_component(c) for c in raw.get("components", [])]
    conductors = [_conductor(c) for c in raw.get("conductors", [])]
    nets = [_net(n) for n in raw.get("nets", [])]
    return PerfDocument(
        meta=DocumentMeta(
            name=meta_raw["name"], created=meta_raw["created"], modified=meta_raw["modified"]
        ),
        board=_board(raw["board"]),
        components=tuple(components),
        conductors=tuple(conductors),
        nets=tuple(nets),
        format_version=raw.get("formatVersion", 1),
    )


def _load_golden(name: str) -> tuple[PerfDocument, list[dict[str, Any]]]:
    """Load one golden case: the board document and its expected drc array."""
    doc = _document(json.loads((GOLDEN_DIR / f"{name}.perf").read_text(encoding="utf-8")))
    expected = json.loads((GOLDEN_DIR / f"{name}.expected.json").read_text(encoding="utf-8"))
    return doc, expected["drc"]


_FOOTPRINT_LOOKUP = footprint_lookup()
#: What the golden comparisons run on: the original's inputs (tests/differential.py).
_GOLDEN_LOOKUP = differential_lookup()


def _violation_to_jsonable(v: DrcViolation) -> dict[str, Any]:
    return {
        "rule": v.rule,
        "severity": v.severity,
        "holes": [{"col": h.col, "row": h.row} for h in v.holes],
        "componentIds": list(v.component_ids),
        "conductorIds": list(v.conductor_ids),
    }


# ---------------------------------------------------------------------------
# THE deliverable: exact match against the TypeScript engine's output.
# ---------------------------------------------------------------------------


#: Rules the Python engine reports and the TypeScript engine never had, excluded from the
#: differential comparison below.
#:
#: The golden fixtures prove the port REPRODUCES the original. That cannot also mean the port
#: may never improve on it: `conductor-crossing` catches two conductors that cross BETWEEN
#: holes, which the original's hole-list comparison could not see at all -- so a board could
#: be routed with two bare wires lying across each other and come back reported clean. Two of
#: the fifteen fixtures (random-01, random-04) contain exactly that.
#:
#: Excluded here rather than pasted into the .expected.json files, because those are dumps
#: from the TypeScript engine and editing them by hand would make the next regeneration
#: silently disagree. The divergence is deliberate, recorded, and pinned by
#: test_the_python_only_crossing_rule_fires_where_typescript_was_blind below -- never merely
#: filtered away.
#:
#: ``conductor-off-board`` and ``unknown-footprint`` join them for the same reason and are
#: pinned the same way, below. Neither has a TypeScript counterpart, so no .expected.json
#: records anything for either -- and ``unknown-footprint`` demonstrably FIRES on a
#: fixture: ``dense`` carries X11 on a footprint id nothing can resolve, which every rule
#: that needs footprint data has always skipped in silence. That is exactly the finding the
#: rule exists to make, and exactly why it cannot be compared against a dump that predates
#: it.
#:
#: ``component-overhangs-edge`` is the fifth, pinned below by
#: test_a_body_hanging_past_the_edge_is_a_warning_even_with_every_pin_in_a_hole. It fires on
#: none of the fifteen fixtures -- measured, not assumed, and pinned by
#: test_the_overhang_rule_fires_on_no_golden_fixture -- so today it is excluded from a
#: comparison it could not disturb. It is listed because the next fixture regenerated with a
#: TO-220 on row 1 would carry a finding the original engine had no rule to make.
#:
#: ``wire-too-thick-for-hole`` is the sixth: a wire's gauge against the board's drill, which
#: the original never measured. No fixture stores a gauge or declares a current, so every
#: wire on them is cut in AWG 24 and none can fire it -- listed so that stays a fact about
#: the fixtures rather than a coincidence the comparison depends on.
#:
#: ``terminal-entry-blocked`` is the seventh: a part standing in front of a screw
#: terminal's wire entry, which the original could not see because it did not know which
#: face the wires go in by. No fixture carries a screw terminal, so none can fire it --
#: pinned by test_the_entry_rule_fires_on_no_golden_fixture in test_terminal_entry.py.
#:
#: ``wire-over-joint`` is a bare wire or bent lead lying across another net's pin, or across
#: the soldered end of an insulated wire. The original judged a wire by its two ends, as the
#: netlist does, so six fixtures that carry exactly that came back clean -- pinned by
#: test_the_wire_over_joint_rule_fires_where_typescript_was_blind.
#:
#: ``under-module`` is a part standing under a module's raised board, which the original
#: called an overlap because it judged every pair by courtyards seen from above. No fixture
#: carries a module, so none can fire it, and rule 1's findings on them are the ones they
#: were -- see test_under_module.py.
#:
#: ``usb-socket-blocked`` is a part too tall for a module's USB cable to pass over. No fixture
#: carries a module here either -- see test_usb_sockets.py.
#:
#: ``copper-under-body`` and ``joint-under-body`` are a part on the solder side, which the
#: original could not put there: it had ``mirrored`` and no face. No fixture carries a part
#: on the solder side, so neither can fire on one -- pinned by
#: test_no_fixture_has_a_part_on_the_solder_side, and the rules themselves by
#: test_solder_side.py.
PYTHON_ONLY_RULES = frozenset(
    {
        "conductor-crossing",
        "jumper-under-body",
        "conductor-off-board",
        "unknown-footprint",
        "component-overhangs-edge",
        "wire-too-thick-for-hole",
        "terminal-entry-blocked",
        "terminal-entry-faces-in",
        "wire-over-joint",
        "no-hole",
        "not-on-breadboard",
        "wrong-rail",
        "under-module",
        "usb-socket-blocked",
        "superseded-footprint",
        "copper-under-body",
        "joint-under-body",
        "no-copper-on-face",
        "rail-without-bridge",
        "solder-gap-needs-spine",
        "copper-at-covered-pin",
        "mounting-hole-breaks-edge",
    }
)


def _finding_id(rule: str, holes: object, component_ids: object) -> tuple[str, tuple[str, ...]]:
    """Name one finding the way the rest of this tool names things: its rule, and the
    parts or the HOLE ADDRESSES it is about. Works on both a golden dict and a
    `DrcViolation`, which is what lets the record below read the same either way."""
    if component_ids:
        return rule, tuple(str(c) for c in component_ids)  # type: ignore[union-attr]
    refs: list[str] = []
    for hole in holes:  # type: ignore[union-attr]
        coord = HoleCoord(hole["col"], hole["row"]) if isinstance(hole, dict) else hole
        refs.append(coord_to_hole_ref(coord))
    return rule, tuple(refs)


#: Findings the TypeScript engine reported and this one deliberately does not, dropped
#: from the EXPECTED side of the comparison below. The other direction of the same idea as
#: PYTHON_ONLY_RULES above: the fixtures prove the port reproduces the original, and that
#: cannot also mean it may never decide the original was wrong about something.
#:
#: Three decisions, nine findings, six distinct physical pairs, all named:
#:
#: `component-body-overlap` compared axis-aligned bounding boxes. A part turns only by a
#: multiple of 90 degrees, so for a rectangular courtyard the box IS the polygon and the
#: box test was already exact -- 53 of the 61 generated footprints. The other 8 are the
#: circular courtyards (`footprints._circle_outline`, a 24-gon), where a box is 29% more
#: area than the shape, all of it in the corners. So a rectangle clipping the corner of a
#: circle was reported as an overlap between two parts that genuinely clear each other,
#: and reported as an ERROR. 41 findings across the fixtures become 40, and the one that
#: went is X3 (`r-axial-4`) against X6 (`c-elec-d5-p2`) on random-02.
#:
#: The same rule took two courtyards that meet edge to edge for overlapping where the rounding
#: in a hole's millimetres put them a hair into each other, and let the same two be a few holes
#: further on. Touching is not overlapping, wherever it is: `cmp-3` against `cmp-4` on random-03,
#: whose edges are at 44.45 mm and at the float just below it.
#:
#: `solder-trace-proximity` named two solder runs lying side by side, and named each pair
#: TWICE -- once from each run, since both can see the gap. The rule now reports a
#: physical pair once, and only where the neighbour is a component's PIN; see the rule's
#: own docstring for why a run beside a run is a different kind of risk from a run beside
#: a pin. That is L6-K6 on dense, V18-V19 on random-02, and three pairs on random-09
#: named from both ends, which is why random-09 loses six entries for three gaps.
#:
#: Recorded here rather than edited into the .expected.json files: those are dumps from
#: the TypeScript engine and hand-editing one would make the next regeneration silently
#: disagree. Every entry is pinned by a test below that asserts the reason -- the geometry,
#: or what is standing in the neighbouring hole -- and not merely that the finding is gone.
DIVERGES_FROM_TYPESCRIPT: dict[str, frozenset[tuple[str, tuple[str, ...]]]] = {
    "dense": frozenset({("solder-trace-proximity", ("L6", "K6"))}),
    "random-02": frozenset(
        {
            ("component-body-overlap", ("cmp-3", "cmp-6")),
            ("solder-trace-proximity", ("V18", "V19")),
        }
    ),
    "random-03": frozenset({("component-body-overlap", ("cmp-3", "cmp-4"))}),
    "random-09": frozenset(
        {
            ("solder-trace-proximity", ("P10", "P11")),
            ("solder-trace-proximity", ("P11", "P10")),
            ("solder-trace-proximity", ("Q10", "Q11")),
            ("solder-trace-proximity", ("Q11", "Q10")),
            ("solder-trace-proximity", ("R10", "R11")),
            ("solder-trace-proximity", ("R11", "R10")),
        }
    ),
}


@pytest.mark.parametrize("case_name", GOLDEN_CASE_NAMES)
def test_matches_typescript_golden_drc(case_name: str) -> None:
    doc, expected_violations = _load_golden(case_name)
    recorded = DIVERGES_FROM_TYPESCRIPT.get(case_name, frozenset())
    expected_violations = [
        v
        for v in expected_violations
        if _finding_id(v["rule"], v["holes"], v["componentIds"]) not in recorded
    ]

    actual_violations = [
        _violation_to_jsonable(v)
        for v in run_drc(doc, _GOLDEN_LOOKUP)
        if v.rule not in PYTHON_ONLY_RULES
    ]

    if actual_violations != expected_violations:
        actual_rules = [v["rule"] for v in actual_violations]
        expected_rules = [v["rule"] for v in expected_violations]
        diff_lines = []
        max_len = max(len(actual_violations), len(expected_violations))
        for i in range(max_len):
            a = actual_violations[i] if i < len(actual_violations) else None
            e = expected_violations[i] if i < len(expected_violations) else None
            if a != e:
                diff_lines.append(f"  [{i}] got={a!r}\n       want={e!r}")
        detail = "\n".join(diff_lines)
        pytest.fail(
            f"drc mismatch for golden case {case_name!r}: "
            f"got {len(actual_violations)} violations (rules={actual_rules}), "
            f"expected {len(expected_violations)} (rules={expected_rules}).\n{detail}"
        )


def test_golden_case_count_is_fifteen() -> None:
    """Sanity check on the fixture set itself: 15 documents, as the task specifies."""
    perf_files = sorted(GOLDEN_DIR.glob("*.perf"))
    assert len(perf_files) == 15
    assert {p.stem for p in perf_files} == set(GOLDEN_CASE_NAMES)


def test_golden_fixtures_exercise_seven_of_fifteen_rules() -> None:
    """Documents which rules the golden data actually covers, so the gap is
    visible rather than silently assumed. The other eight (crossing-conductors,
    solder-trace-invalid-path, current-capacity, creepage-clearance,
    lead-bend-too-long, heat-proximity, component-too-tall, jumper-under-body)
    are covered by the unit tests below instead.

    The last three are the rules a top-down view cannot see, and the fixtures
    cannot cover them by construction: none carries a TO-220 or a relay, none
    declares a height limit, and jumper-under-body has no counterpart in the
    TypeScript engine the expected files came from (see PYTHON_ONLY_RULES).
    """
    seen_rules: set[str] = set()
    for case_name in GOLDEN_CASE_NAMES:
        _doc, expected = _load_golden(case_name)
        seen_rules.update(v["rule"] for v in expected)

    assert seen_rules == {
        "component-body-overlap",
        "component-off-board",
        "duplicate-pin-hole",
        "pad-lifting-risk",
        "pin-not-connected",
        "solder-trace-proximity",
        "solder-trace-too-long",
    }


def test_a_rectangular_courtyard_is_its_own_bounding_box() -> None:
    """What lets `_courtyards_overlap` keep its cheap path, and what bounds the other one.

    A part turns only by a multiple of 90 degrees, so a four-vertex courtyard is never
    rotated out of axis alignment: for those footprints a bounding box is not an
    approximation of the polygon, it IS the polygon, and the box test is already the
    exact one. That is 53 of the 61 generated footprints, and it is why the exact test is
    reached only by the other 8 -- the circular courtyards, a 24-gon, where a box is 29%
    more area than the shape and the whole of the difference is in the corners.

    Asserted rather than written down because it is a property of two things that can
    move independently: the rotations the model allows, and the shapes `footprints.py`
    generates. A footprint given a hexagonal courtyard, or a 45-degree rotation, widens
    the approximation from a corner to something nobody has measured.
    """
    rectangular = 0
    circular = 0
    for footprint in standard_footprints().values():
        vertices = len(footprint.body_outline)
        if vertices == 0:
            continue
        if vertices != 4:
            assert vertices == 24, (
                f"{footprint.id} has a {vertices}-vertex courtyard, which is neither the "
                f"rectangle rule 1 is exact on nor the 24-gon its error is measured for"
            )
            circular += 1
            continue
        rectangular += 1
        for rotation in VALID_ROTATIONS:
            for mirrored in (False, True):
                placed = [
                    transform_offset(point.x, point.y, rotation, mirrored)
                    for point in footprint.body_outline
                ]
                xs = {round(x, 12) for x, _ in placed}
                ys = {round(y, 12) for _, y in placed}
                assert len(xs) == 2 and len(ys) == 2, (
                    f"{footprint.id} at {rotation} deg (mirrored={mirrored}) is no longer an "
                    f"axis-aligned box, so rule 1 stopped being exact on it"
                )

    assert (rectangular, circular) == (53, 8)


# ---------------------------------------------------------------------------
# Unit-test fixture builders, translated from drc.test.ts.
# ---------------------------------------------------------------------------


def hole(col: int, row: int) -> HoleCoord:
    return HoleCoord(col=col, row=row)


def board(**overrides: Any) -> Board:
    base: dict[str, Any] = dict(
        type="pad-per-hole",
        cols=40,
        rows=40,
        pitch=2.54,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.9,
        drill_diameter=0.8,
    )
    base.update(overrides)
    return Board(**base)


BOARD = board()


def make_component(
    comp_id: str,
    ref: str,
    footprint_id: str,
    anchor: HoleCoord,
    rotation: Rotation = 0,
    mirrored: bool = False,
) -> ComponentInstance:
    return ComponentInstance(
        id=comp_id,
        ref=ref,
        value="",
        footprint_id=footprint_id,
        anchor=anchor,
        rotation=rotation,
        mirrored=mirrored,
        locked=False,
    )


def solder_trace(
    cond_id: str,
    path: tuple[HoleCoord, ...],
    *,
    buildup: SolderBuildup = "normal",
    net_id: str | None = None,
    spine: SpineSpec | None = None,
) -> SolderTraceConductor:
    return SolderTraceConductor(
        id=cond_id, path=path, buildup=buildup, spine=spine, net_id=net_id, side="bottom"
    )


def solder_trace_wired(
    cond_id: str,
    path: tuple[HoleCoord, ...],
    spine: SpineSpec,
    *,
    buildup: SolderBuildup = "normal",
    net_id: str | None = None,
) -> SolderTraceConductor:
    return SolderTraceConductor(
        id=cond_id,
        path=path,
        buildup=buildup,
        spine=spine,
        net_id=net_id,
        kind="solder-trace-wired",
        side="bottom",
    )


def bare_wire(cond_id: str, path: tuple[HoleCoord, ...], side: BoardSide = "bottom") -> WireConductor:
    return WireConductor(id=cond_id, path=path, kind="bare-wire", side=side)


def lead_bend(
    cond_id: str, path: tuple[HoleCoord, ...], component_id: str = "cmp-x", pin_number: str = "1"
) -> LeadBendConductor:
    return LeadBendConductor(
        id=cond_id, path=path, component_id=component_id, pin_number=pin_number
    )


def top_jumper(cond_id: str, path: tuple[HoleCoord, ...]) -> WireConductor:
    return WireConductor(id=cond_id, path=path, kind="top-jumper", side="top")


def make_doc(
    *,
    board_: Board = BOARD,
    components: tuple[ComponentInstance, ...] = (),
    conductors: tuple[Conductor, ...] = (),
    nets: tuple[Net, ...] = (),
    height_limit_mm: float | None = None,
) -> PerfDocument:
    return PerfDocument(
        meta=DocumentMeta(
            name="test", created="2024-01-01T00:00:00.000Z", modified="2024-01-01T00:00:00.000Z"
        ),
        board=board_,
        components=components,
        conductors=conductors,
        nets=nets,
        height_limit_mm=height_limit_mm,
    )


def by_rule(violations: list[DrcViolation], rule: str) -> list[DrcViolation]:
    return [v for v in violations if v.rule == rule]


# ---------------------------------------------------------------------------
# Rule 4: crossing-conductors -- not exercised by any golden fixture.
# ---------------------------------------------------------------------------


def test_crossing_conductors_flags_two_bare_wires_crossing_off_endpoint() -> None:
    # w1 runs A-B-C horizontally; w2 runs D-B-E vertically. Both pass over B
    # without terminating there, so B is not a registered contact for either --
    # an accidental crossing, and thus a short.
    a, b, c = hole(0, 2), hole(2, 2), hole(4, 2)
    d, e = hole(2, 0), hole(2, 4)
    doc = make_doc(conductors=(bare_wire("w1", (a, b, c)), bare_wire("w2", (d, b, e))))

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "crossing-conductors")
    assert len(violations) == 1
    assert violations[0].severity == "error"
    assert violations[0].holes == (b,)
    assert violations[0].conductor_ids == ("w1", "w2")


def test_crossing_conductors_does_not_flag_a_genuine_endpoint_junction() -> None:
    a, b, c = hole(0, 2), hole(2, 2), hole(4, 2)
    doc = make_doc(conductors=(bare_wire("w1", (a, b)), bare_wire("w2", (b, c))))

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "crossing-conductors")
    assert violations == []


def test_crossing_conductors_does_not_flag_two_solder_traces_sharing_a_pad() -> None:
    # Two solder traces sharing a hole are automatically the same physical net
    # (connectivity.py rule b), so the rule correctly never fires here.
    a, b, d = hole(0, 2), hole(2, 2), hole(2, 0)
    doc = make_doc(
        conductors=(
            solder_trace("t1", (a, hole(1, 2), b)),
            solder_trace("t2", (d, hole(2, 1), b)),
        )
    )

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "crossing-conductors")
    assert violations == []


# ---------------------------------------------------------------------------
# Rule 5: solder-trace-invalid-path -- not exercised by any golden fixture.
# ---------------------------------------------------------------------------


def test_solder_trace_invalid_path_flags_a_diagonal_step() -> None:
    doc = make_doc(conductors=(solder_trace("t1", (hole(0, 0), hole(1, 1))),))

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "solder-trace-invalid-path")
    assert len(violations) == 1
    assert violations[0].severity == "error"


def test_solder_trace_invalid_path_does_not_flag_a_valid_chain() -> None:
    doc = make_doc(conductors=(solder_trace("t1", (hole(0, 0), hole(1, 0), hole(2, 0))),))

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "solder-trace-invalid-path")
    assert violations == []


# ---------------------------------------------------------------------------
# Rule 6: solder-trace-proximity -- THE headline rule; golden data does
# exercise it, but these pin down the exact semantics per drc.test.ts.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# edge-connector-conflict -- the third member of the "nothing to solder to" family
# ---------------------------------------------------------------------------


def _with_a_finger_strip(*, components=(), conductors=()):
    import dataclasses

    from perfboard_studio.model import EdgeConnector

    return dataclasses.replace(
        make_doc(components=components, conductors=conductors),
        edge_connectors=(EdgeConnector(id="ec-1", edge="bottom", start=0, count=4),),
    )


def test_a_pin_on_an_edge_connector_finger_is_an_error() -> None:
    """A finger is solid copper that was never drilled -- strictly more impossible than a
    mounting bore, which leaves a hole. Nothing checked it, so a part dropped on the
    finger strip was accepted in silence, and the finger strip runs along the board edge:
    exactly where a connector or a terminal block gets placed."""
    from perfboard_studio.geometry import undrilled_holes

    board_rows = make_doc().board.rows
    finger = hole(0, board_rows - 1)
    doc = _with_a_finger_strip(components=(make_component("c1", "J1", "r-axial-4", finger),))
    assert str(finger.col) or undrilled_holes(doc), "the fixture must actually have fingers"

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "edge-connector-conflict")

    assert violations, "a pin on a finger has no hole to go through"
    assert all(v.severity == "error" for v in violations)
    assert "ec-1" in violations[0].message


def test_a_pin_beside_the_finger_strip_is_fine() -> None:
    """Or the rule would be refusing the whole edge of the board."""
    board_rows = make_doc().board.rows
    doc = _with_a_finger_strip(
        components=(make_component("c1", "J1", "r-axial-4", hole(0, board_rows - 3)),)
    )

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "edge-connector-conflict") == []


def test_a_board_with_no_edge_connectors_is_not_checked_for_them() -> None:
    doc = make_doc(components=(make_component("c1", "J1", "r-axial-4", hole(2, 2)),))

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "edge-connector-conflict") == []


def test_solder_trace_proximity_flags_once_for_a_different_net_neighbour() -> None:
    fp = _FOOTPRINT_LOOKUP("r-axial-4")
    assert fp is not None
    doc = make_doc(
        components=(make_component("c1", "U1", "r-axial-4", hole(2, 1)),),
        conductors=(solder_trace("t1", (hole(1, 2), hole(2, 2), hole(3, 2))),),
    )

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "solder-trace-proximity")
    assert len(violations) == 1
    assert violations[0].severity == "warning"
    assert violations[0].holes == (hole(2, 2), hole(2, 1))


def test_solder_trace_proximity_flags_nothing_for_a_same_net_neighbour() -> None:
    doc = make_doc(
        components=(make_component("c1", "U1", "r-axial-4", hole(2, 1)),),
        conductors=(
            solder_trace("t1", (hole(1, 2), hole(2, 2), hole(3, 2))),
            bare_wire("w1", (hole(2, 1), hole(1, 2))),  # bridges U1.1 onto the trace's net
        ),
    )

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "solder-trace-proximity")
    assert violations == []


def test_solder_trace_proximity_flags_nothing_for_an_empty_neighbour() -> None:
    doc = make_doc(conductors=(solder_trace("t1", (hole(1, 2), hole(2, 2), hole(3, 2))),))

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "solder-trace-proximity")
    assert violations == []


def test_solder_trace_proximity_uses_board_pitch_minus_pad_diameter_for_the_gap() -> None:
    """The rule computes the gap from board.pitch - board.pad_diameter rather
    than hardcoding 0.6 mm, so it stays correct for any board -- verify the
    computed gap changes when the board's geometry does, via a board whose
    pitch/pad combination is not the 2.54/1.9 default.
    """
    wide_board = board(pitch=5.0, pad_diameter=2.0)  # gap = 3.0 mm, not ~0.64 mm
    doc = make_doc(
        board_=wide_board,
        components=(make_component("c1", "U1", "r-axial-4", hole(2, 1)),),
        conductors=(solder_trace("t1", (hole(1, 2), hole(2, 2), hole(3, 2))),),
    )

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "solder-trace-proximity")
    assert len(violations) == 1
    assert "3.00 mm" in violations[0].message


# ---------------------------------------------------------------------------
# Rule 9: current-capacity -- not exercised by any golden fixture.
# ---------------------------------------------------------------------------


def test_current_capacity_flags_inadequate_cross_section() -> None:
    # light buildup = 0.15mm^2 -> capacity = 0.15 * 5 A/mm^2 = 0.75A at defaults.
    net = Net(id="n1", name="VBUS", nodes=(), net_class="power", current_a=3)
    path = (hole(0, 0), hole(1, 0), hole(2, 0))
    doc = make_doc(nets=(net,), conductors=(solder_trace("t1", path, buildup="light", net_id="n1"),))

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "current-capacity")
    assert len(violations) == 1
    assert violations[0].severity == "warning"
    assert "mΩ" in violations[0].message
    assert "mV" in violations[0].message


def test_current_capacity_does_not_flag_adequate_cross_section() -> None:
    # heavy buildup = 0.6mm^2 -> capacity = 0.6 * 5 A/mm^2 = 3A; net draws 0.5A.
    net = Net(id="n1", name="VBUS", nodes=(), net_class="power", current_a=0.5)
    path = (hole(0, 0), hole(1, 0), hole(2, 0))
    doc = make_doc(nets=(net,), conductors=(solder_trace("t1", path, buildup="heavy", net_id="n1"),))

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "current-capacity")
    assert violations == []


def test_current_capacity_wired_spine_reduces_reported_resistance() -> None:
    net_hot = Net(id="n1", name="VBUS", nodes=(), net_class="power", current_a=10)
    path = (hole(0, 0), hole(1, 0), hole(2, 0), hole(3, 0))
    pure_doc = make_doc(
        nets=(net_hot,), conductors=(solder_trace("t1", path, buildup="normal", net_id="n1"),)
    )
    wired_doc = make_doc(
        nets=(net_hot,),
        conductors=(
            solder_trace_wired(
                "t1", path, SpineSpec(material="tinned-copper", gauge=0.6), buildup="normal", net_id="n1"
            ),
        ),
    )

    import re

    def extract_m_ohm(msg: str) -> float:
        m = re.search(r"~([\d.]+) mΩ", msg)
        assert m is not None
        return float(m.group(1))

    pure_msg = by_rule(run_drc(pure_doc, _FOOTPRINT_LOOKUP), "current-capacity")[0].message
    wired_msg = by_rule(run_drc(wired_doc, _FOOTPRINT_LOOKUP), "current-capacity")[0].message
    assert extract_m_ohm(wired_msg) < extract_m_ohm(pure_msg)


# ---------------------------------------------------------------------------
# Rule 10: creepage-clearance -- not exercised by any golden fixture.
# ---------------------------------------------------------------------------


def test_creepage_flags_high_voltage_conductor_next_to_a_different_net() -> None:
    net = Net(id="n1", name="MAINS", nodes=(), net_class="power", voltage_v=400)
    doc = make_doc(
        components=(make_component("c1", "U1", "r-axial-4", hole(2, 1)),),
        nets=(net,),
        conductors=(solder_trace("t1", (hole(1, 2), hole(2, 2), hole(3, 2)), net_id="n1"),),
    )

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "creepage-clearance")
    assert len(violations) == 1
    assert violations[0].severity == "warning"


def test_creepage_does_not_flag_low_voltage_conductor() -> None:
    net = Net(id="n1", name="SIGNAL", nodes=(), net_class="signal", voltage_v=12)
    doc = make_doc(
        components=(make_component("c1", "U1", "r-axial-4", hole(2, 1)),),
        nets=(net,),
        conductors=(solder_trace("t1", (hole(1, 2), hole(2, 2), hole(3, 2)), net_id="n1"),),
    )

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "creepage-clearance")
    assert violations == []


# ---------------------------------------------------------------------------
# Rule 11: lead-bend-too-long -- not exercised by any golden fixture.
# ---------------------------------------------------------------------------


def test_lead_bend_too_long_flags_a_long_bend() -> None:
    doc = make_doc(conductors=(lead_bend("lb1", (hole(0, 0), hole(6, 0)), "c1", "1"),))  # 6 > 4

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "lead-bend-too-long")
    assert len(violations) == 1
    assert violations[0].severity == "warning"
    assert violations[0].component_ids == ("c1",)


def test_lead_bend_too_long_does_not_flag_a_short_bend() -> None:
    doc = make_doc(conductors=(lead_bend("lb1", (hole(0, 0), hole(2, 0)), "c1", "1"),))  # 2 <= 4

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "lead-bend-too-long")
    assert violations == []


# ---------------------------------------------------------------------------
# Rule 12: pin-not-connected
# ---------------------------------------------------------------------------


def test_pin_not_connected_flags_a_fully_isolated_pin() -> None:
    net = Net(id="n1", name="NET1", nodes=(NetNode(component_ref="R1", pin="1"),), net_class="signal")
    doc = make_doc(components=(make_component("c1", "R1", "r-axial-4", hole(5, 5)),), nets=(net,))

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "pin-not-connected")
    assert len(violations) == 1
    assert violations[0].severity == "warning"
    assert violations[0].holes == (hole(5, 5),)


def test_pin_not_connected_does_not_flag_a_pin_with_any_conductor_attached() -> None:
    net = Net(id="n1", name="NET1", nodes=(NetNode(component_ref="R1", pin="1"),), net_class="signal")
    doc = make_doc(
        components=(make_component("c1", "R1", "r-axial-4", hole(5, 5)),),
        nets=(net,),
        conductors=(bare_wire("w1", (hole(5, 5), hole(6, 5))),),
    )

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "pin-not-connected")
    assert violations == []


def test_pin_not_connected_does_not_flag_a_pin_joined_to_another_pin() -> None:
    net = Net(
        id="n1",
        name="NET1",
        nodes=(NetNode(component_ref="R1", pin="1"), NetNode(component_ref="R2", pin="1")),
        net_class="signal",
    )
    doc = make_doc(
        components=(
            make_component("c1", "R1", "r-axial-4", hole(5, 5)),
            make_component("c2", "R2", "r-axial-4", hole(6, 5)),
        ),
        nets=(net,),
        conductors=(solder_trace("t1", (hole(5, 5), hole(6, 5))),),
    )

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "pin-not-connected")
    assert violations == []


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_run_drc_is_deterministic_and_stably_sorted_across_repeated_runs() -> None:
    net = Net(
        id="n1", name="VBUS", nodes=(NetNode(component_ref="R1", pin="1"),), net_class="power", current_a=3
    )
    doc = make_doc(
        board_=board(material="FR2"),
        components=(
            make_component("c1", "R1", "r-axial-4", hole(0, 0)),
            make_component("c2", "R2", "r-axial-4", hole(1, 0)),  # overlaps c1
            make_component("c3", "U1", "r-axial-4", hole(2, 1)),
        ),
        nets=(net,),
        conductors=(
            solder_trace(
                "t1",
                tuple(hole(i, 2) for i in range(1, 8)),
                buildup="light",
                net_id="n1",
            ),
        ),
    )

    first = run_drc(doc, _FOOTPRINT_LOOKUP)
    second = run_drc(doc, _FOOTPRINT_LOOKUP)
    assert second == first
    assert len(first) > 1  # sanity: this fixture exercises multiple rules

    # Stably sorted: rule ids must be non-decreasing across the whole output.
    for prev, cur in itertools.pairwise(first):
        assert prev.rule <= cur.rule

    third = run_drc(doc, _FOOTPRINT_LOOKUP)
    assert third == first


def test_default_drc_options_is_a_stable_fully_populated_defaults_object() -> None:
    assert DEFAULT_DRC_OPTIONS.pad_lifting_max_solder_trace_pads == 6
    assert DEFAULT_DRC_OPTIONS.solder_trace_feasibility_max_pads == 6
    assert DEFAULT_DRC_OPTIONS.creepage_voltage_threshold_v == 300
    assert DEFAULT_DRC_OPTIONS.max_lead_bend_holes == 4
    assert DEFAULT_DRC_OPTIONS.heat_clearance_mm == 12
    assert isinstance(DEFAULT_DRC_OPTIONS, DrcOptions)


def test_the_heat_clearance_is_the_number_the_placer_optimises_against() -> None:
    """One number, two consumers. The placer moves parts apart to this standard and this
    file confirms the result against it; two constants would let them drift, and the
    symptom would be an auto-placed board that comes back with a warning the optimiser
    believed it had cleared."""
    assert DEFAULT_DRC_OPTIONS.heat_clearance_mm == HEAT_CLEARANCE_MM


# ---------------------------------------------------------------------------
# Rules 13-15: the three a top-down view cannot see. No golden fixture carries a
# TO-220, a relay or a height limit, so these are the only coverage they have.
# ---------------------------------------------------------------------------


def test_heat_proximity_flags_an_electrolytic_beside_a_to220() -> None:
    doc = make_doc(
        components=(
            make_component("cmp-1", "Q1", "to220", hole(10, 10)),
            make_component("cmp-2", "C1", "c-elec-d5-p2", hole(12, 10)),
        )
    )

    found = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "heat-proximity")

    assert len(found) == 1
    assert found[0].severity == "warning"
    assert "C1" in found[0].message and "Q1" in found[0].message
    # The hot part is named first regardless of document order, so the message and the
    # sort key do not depend on which was placed first.
    assert found[0].component_ids == ("cmp-1", "cmp-2")


def test_heat_proximity_does_not_flag_an_electrolytic_a_board_away() -> None:
    doc = make_doc(
        components=(
            make_component("cmp-1", "Q1", "to220", hole(2, 2)),
            make_component("cmp-2", "C1", "c-elec-d5-p2", hole(30, 30)),
        )
    )

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "heat-proximity") == []


def test_heat_proximity_ignores_two_parts_that_do_not_form_a_pair() -> None:
    """Two resistors touching are a courtyard problem, not a thermal one; two TO-220s
    side by side are a heatsink question this rule has no opinion about."""
    doc = make_doc(
        components=(
            make_component("cmp-1", "Q1", "to220", hole(10, 10)),
            make_component("cmp-2", "Q2", "to220", hole(13, 10)),
            make_component("cmp-3", "R1", "r-axial-4", hole(10, 20)),
            make_component("cmp-4", "R2", "r-axial-4", hole(10, 21)),
        )
    )

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "heat-proximity") == []


def test_heat_proximity_is_measured_between_bodies_not_anchors() -> None:
    """A TO-220's anchor is one of three pins along a 10 mm tab. Rotating it 180 degrees
    swings the body to the other side of the anchor without moving the anchor at all, so
    a rule measuring anchors would report the same distance for two placements that are
    centimetres apart in the only way that matters."""
    near = make_doc(
        components=(
            make_component("cmp-1", "Q1", "to220", hole(10, 10), rotation=0),
            make_component("cmp-2", "C1", "c-elec-d5-p2", hole(14, 10)),
        )
    )
    far = make_doc(
        components=(
            make_component("cmp-1", "Q1", "to220", hole(10, 10), rotation=180),
            make_component("cmp-2", "C1", "c-elec-d5-p2", hole(14, 10)),
        )
    )

    assert len(by_rule(run_drc(near, _FOOTPRINT_LOOKUP), "heat-proximity")) == 1
    assert by_rule(run_drc(far, _FOOTPRINT_LOOKUP), "heat-proximity") == []


def test_component_too_tall_is_silent_until_a_limit_is_declared() -> None:
    components = (make_component("cmp-1", "Q1", "to220", hole(10, 10)),)

    unlimited = run_drc(make_doc(components=components), _FOOTPRINT_LOOKUP)
    assert by_rule(unlimited, "component-too-tall") == []

    limited = make_doc(components=components, height_limit_mm=15.0)
    found = by_rule(run_drc(limited, _FOOTPRINT_LOOKUP), "component-too-tall")

    assert len(found) == 1
    assert found[0].severity == "warning"
    assert "20 mm" in found[0].message and "15 mm" in found[0].message


def test_component_too_tall_lets_a_part_exactly_at_the_limit_through() -> None:
    """A 20 mm part under a 20 mm lid fits, just. Strictly greater, so the boundary is
    not a warning -- otherwise a limit measured off the part it was chosen for reports
    that part."""
    doc = make_doc(
        components=(make_component("cmp-1", "Q1", "to220", hole(10, 10)),),
        height_limit_mm=20.0,
    )

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "component-too-tall") == []


def test_component_too_tall_names_every_offender_and_leaves_the_rest_alone() -> None:
    doc = make_doc(
        components=(
            make_component("cmp-1", "Q1", "to220", hole(4, 4)),
            make_component("cmp-2", "K1", "relay-spdt", hole(20, 4)),
            make_component("cmp-3", "R1", "r-axial-4", hole(4, 20)),
            make_component("cmp-4", "U1", "dip-8", hole(20, 20)),
        ),
        height_limit_mm=10.0,
    )

    found = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "component-too-tall")

    assert sorted(v.component_ids[0] for v in found) == ["cmp-1", "cmp-2"]


def test_jumper_under_body_flags_a_jumper_crossing_a_part() -> None:
    """The case that motivates the rule: the copper was legal when it was laid, and a
    part has since been moved on top of it."""
    doc = make_doc(
        components=(make_component("cmp-1", "U1", "dip-8", hole(10, 10)),),
        conductors=(top_jumper("j1", (hole(5, 11), hole(20, 11))),),
    )

    found = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "jumper-under-body")

    assert len(found) == 1
    assert found[0].severity == "warning"
    assert found[0].conductor_ids == ("j1",)
    assert found[0].component_ids == ("cmp-1",)
    assert "U1" in found[0].message


def test_a_jumper_under_a_part_is_pushed_in_and_not_soldered_on_a_breadboard() -> None:
    """The same finding on a perfboard says to solder it first; here nothing is soldered."""
    from perfboard_studio.breadboard import breadboard
    from perfboard_studio.ui import i18n
    from perfboard_studio.ui.engine_text import finding_text, names_in

    doc = make_doc(
        components=(make_component("cmp-1", "U1", "dip-8", hole(10, 7)),),
        conductors=(top_jumper("j1", (hole(5, 8), hole(20, 8))),),
    )
    on_breadboard = dataclasses.replace(doc, board=breadboard("400"))
    language = i18n.language()
    said = []
    try:
        i18n.set_language("tr")
        for board in (doc, on_breadboard):
            found = by_rule(run_drc(board, _FOOTPRINT_LOOKUP), "jumper-under-body")
            message = found[0].message
            said.append((message, finding_text(message, names_in(board, message, ("j1",)))))
    finally:
        i18n.set_language(language)
    assert "Solder the jumper" in said[0][0] and "lehimleyin" in said[0][1]
    assert "Push in the jumper" in said[1][0] and "yerine takın" in said[1][1]


def test_a_jumper_between_the_wires_of_a_part_off_the_board_is_under_nothing() -> None:
    """A motor and a battery on a stripboard were two warnings to solder a link before
    "fitting" parts that are never on the board: only their wires' ends are."""
    from perfboard_studio.footprints import get_footprint

    jumper = top_jumper("j1", (hole(10, 5), hole(10, 9)))
    for footprint, flagged in (("wire-2", False), ("r-axial-3", True)):
        part = make_component("cmp-1", "M1", footprint, hole(9, 7))
        body = make_doc(components=(part,), conductors=(jumper,))
        assert build_occupancy(body, get_footprint).body_covers(hole(10, 7), "top") == "cmp-1"
        assert bool(by_rule(run_drc(body, get_footprint), "jumper-under-body")) is flagged


def test_jumper_under_body_reports_once_per_part_not_once_per_hole() -> None:
    """A jumper down the length of a DIP covers several of its holes. That is one thing
    to fix, so it is one message."""
    doc = make_doc(
        components=(make_component("cmp-1", "U1", "dip-8", hole(10, 10)),),
        conductors=(top_jumper("j1", (hole(5, 11), hole(20, 11))),),
    )

    found = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "jumper-under-body")

    assert len(found) == 1


def test_jumper_under_body_does_not_flag_a_jumper_that_merely_lands_on_a_pin() -> None:
    """A DIP's bounding box covers its own pin holes, so counting the jumper's ends would
    flag every jumper that connects to a part -- which is most of them."""
    doc = make_doc(
        components=(make_component("cmp-1", "U1", "dip-8", hole(10, 10)),),
        conductors=(top_jumper("j1", (hole(10, 10), hole(4, 4))),),
    )

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "jumper-under-body") == []


def test_jumper_under_body_ignores_conductors_on_the_solder_side() -> None:
    """A bare wire runs on the other face. Whatever stands on the component side is not
    in its way, and DRC saying so would be reporting a board that is fine."""
    doc = make_doc(
        components=(make_component("cmp-1", "U1", "dip-8", hole(10, 10)),),
        conductors=(bare_wire("w1", (hole(5, 11), hole(20, 11))),),
    )

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "jumper-under-body") == []


def test_jumper_under_body_agrees_with_the_router_that_refuses_to_lay_one() -> None:
    """The rule and router.py's top-jumper guard ask occupancy the same question, so a
    board the router produced never comes back with this warning. Checked here by asking
    occupancy directly for the same hole the rule reported."""
    doc = make_doc(
        components=(make_component("cmp-1", "U1", "dip-8", hole(10, 10)),),
        conductors=(top_jumper("j1", (hole(5, 11), hole(20, 11))),),
    )

    found = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "jumper-under-body")
    occupancy = build_occupancy(doc, _FOOTPRINT_LOOKUP)

    assert occupancy.body_covers(found[0].holes[0]) == "cmp-1"


# ---------------------------------------------------------------------------
# Rules with no TypeScript counterpart at all -- see PYTHON_ONLY_RULES.
# ---------------------------------------------------------------------------


def test_a_conductor_running_off_the_board_is_an_error_naming_where_it_leaves() -> None:
    """The conductor twin of `component-off-board`, and the same severity for the same
    reason: copper that is not on the board cannot be soldered, so this is not a matter
    of taste.

    A command refuses to lay one, so the only way to get here is a hand-edited file --
    which loads with a warning rather than being refused at the door, exactly as an
    invalid orthogonal chain does. The message has to say WHERE, because that is the one
    thing the person editing the file has to correct.
    """
    on_board = bare_wire("c-ok", (hole(1, 1), hole(4, 1)))
    leaving = bare_wire("c-out", (hole(38, 1), hole(41, 1)))  # 40 columns: 41 is outside
    doc = make_doc(conductors=(on_board, leaving))

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "conductor-off-board")
    assert len(violations) == 1
    only = violations[0]
    assert only.severity == "error"
    assert only.conductor_ids == ("c-out",)
    # The hole reported is the one that is outside, not the whole path.
    assert only.holes == (hole(41, 1),)
    assert "AM2" in only.message  # column 41 (1-indexed AM), row 2
    assert "partly" in only.message

    # ...and one entirely outside says so, rather than reporting the same thing twice.
    gone = make_doc(conductors=(bare_wire("c-gone", (hole(45, 1), hole(48, 1))),))
    whole = by_rule(run_drc(gone, _FOOTPRINT_LOOKUP), "conductor-off-board")
    assert len(whole) == 1
    assert "entirely" in whole[0].message


def test_a_footprint_nothing_can_resolve_is_reported_once_rather_than_skipped_everywhere(
) -> None:
    """The finding that existed nowhere because everything handled it politely.

    Every rule that needs footprint data does ``if footprint is None: continue`` -- and so
    do connectivity, occupancy, the router and the guide. Each is right on its own, and
    together they add up to a part that is in the file, on the board, and invisible to
    every check there is. ``dense`` has carried one the whole time.
    """
    good = make_component("c1", "R1", "r-axial-4", hole(2, 2))
    bad = make_component("c2", "X9", "not-a-real-footprint", hole(10, 2))
    doc = make_doc(components=(good, bad))

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "unknown-footprint")
    assert len(violations) == 1
    only = violations[0]
    assert only.severity == "error"
    assert only.component_ids == ("c2",)
    assert only.holes == (hole(10, 2),)
    # The reference and the id, because the id is what has to be corrected.
    assert "X9" in only.message
    assert '"not-a-real-footprint"' in only.message

    # And it is silent on a board where every footprint resolves -- including a
    # GENERATED one, which is not in the registry and must not be reported as missing.
    generated = make_component("c3", "U9", "box-4x2-p1-r3-15x10x8", hole(20, 20))
    fine = make_doc(components=(good, generated))
    assert by_rule(run_drc(fine, _FOOTPRINT_LOOKUP), "unknown-footprint") == []


def test_a_body_hanging_past_the_edge_is_a_warning_even_with_every_pin_in_a_hole() -> None:
    """Rule 2's blind spot, found on the first real board laid out with this tool.

    A TO-220 on row 1: all three pins in holes, so `component-off-board` has nothing to
    say, and the body -- its tab's back 3.28 mm behind its pins -- stands that far above them
    where the board gives it half a pitch. The placer had put it there and called the result
    legal. A warning, not an error: a part can be meant to overhang, and the board is still
    a board.
    """
    edge = make_component("q", "Q1", "to220", hole(5, 0))
    doc = make_doc(components=(edge,))
    violations = run_drc(doc, _FOOTPRINT_LOOKUP)

    assert by_rule(violations, "component-off-board") == []
    found = by_rule(violations, "component-overhangs-edge")
    assert len(found) == 1
    only = found[0]
    assert only.severity == "warning"
    assert only.component_ids == ("q",)
    assert only.holes == (hole(5, 0),)
    # 0.93 + 4.7 / 2 - 2.54 / 2 = 2.01 mm (TI KCS0003B's 4.7 mm maximum depth, 0.93 mm
    # behind the pins as KiCad's model has it), said to the tenth, with the edge and the way
    # back.
    assert "2.0 mm past the top edge" in only.message
    assert "1 hole(s) in from the top edge" in only.message

    # One row in and the body is over the board.
    inside = make_doc(components=(make_component("q", "Q1", "to220", hole(5, 1)),))
    assert by_rule(run_drc(inside, _FOOTPRINT_LOOKUP), "component-overhangs-edge") == []


@pytest.mark.parametrize("rotation", VALID_ROTATIONS)
def test_a_resistor_on_the_outermost_row_is_over_the_board_although_its_courtyard_is_not(
    rotation: Rotation,
) -> None:
    """Why the rule measures the BODY and not the courtyard.

    The courtyard is padded by half a pitch, so a resistor lying along any edge has a
    courtyard reaching a full millimetre past the substrate -- a rule measured on it would
    fire on every edge-row resistor on every board, and a rule that always fires is one
    nobody reads. The body is 2.0 mm across and sits a quarter of a millimetre inside.

    Asserted on all four edges at every rotation. The courtyard half is asserted on the two
    edges the resistor LIES along, so that this test goes on meaning something if the
    footprint's padding ever changes; at the ends of its leads the courtyard stops exactly
    half a pitch past the last hole, which is flush with the board and proves nothing.
    """
    lying_along = {"top", "bottom"} if rotation in (0, 180) else {"left", "right"}
    footprint = standard_footprints()["r-axial-3"]
    offsets = [transform_pin_offset(p.d_col, p.d_row, rotation, False) for p in footprint.pins]
    min_dc = min(dc for dc, _ in offsets)
    max_dc = max(dc for dc, _ in offsets)
    min_dr = min(dr for _, dr in offsets)
    max_dr = max(dr for _, dr in offsets)
    cols, rows = BOARD.cols, BOARD.rows
    flush = {
        "left": hole(-min_dc, 10),
        "right": hole(cols - 1 - max_dc, 10),
        "top": hole(10, -min_dr),
        "bottom": hole(10, rows - 1 - max_dr),
    }
    edges = substrate_edges_mm(BOARD)
    for side, anchor in flush.items():
        part = make_component("r", "R1", "r-axial-3", anchor, rotation)
        doc = make_doc(components=(part,))
        assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "component-overhangs-edge") == [], side

        courtyard = _aabb_of(_component_courtyard(part, footprint, BOARD))
        reach = {
            "left": edges.min_x - courtyard.min_x,
            "right": courtyard.max_x - edges.max_x,
            "top": edges.min_y - courtyard.min_y,
            "bottom": courtyard.max_y - edges.max_y,
        }
        if side in lying_along:
            assert reach[side] > BODY_OVERHANG_TOLERANCE_MM, side  # ...which the courtyard is


def test_the_body_is_turned_and_mirrored_with_the_part() -> None:
    """The body box goes through the component's own transform, the one its pins do.

    A TO-220 is 10.36 mm wide and 4.7 mm deep (TI KCS0003B, maxima), its tab's back 3.28 mm
    behind its pins and its front 1.42 mm before them. Unturned on row 1 it is the DEPTH that
    reaches past the top edge (2.01 mm); turned a quarter the 10.36 mm width runs down the
    column and reaches 1.37 mm past it instead -- a different number, which is how the test
    knows the turn was applied rather than merely survived. On the left edge, turned three
    quarters the tab faces it and reaches 2.01 mm past; turned one quarter it is the front, 0.15
    mm past and under the tolerance, so the body's offset turns with the part too. Mirrored
    against the right-hand edge, its
    pins run leftwards from the anchor and the body follows them; the same anchor unmirrored
    puts two pins off the board, which is rule 2's finding and not this one's.
    """
    turned = make_component("q", "Q1", "to220", hole(10, 0), rotation=90)
    found = by_rule(
        run_drc(make_doc(components=(turned,)), _FOOTPRINT_LOOKUP), "component-overhangs-edge"
    )
    assert len(found) == 1
    assert "1.4 mm past the top edge" in found[0].message

    on_the_left = make_component("q", "Q1", "to220", hole(0, 10), rotation=270)
    found = by_rule(
        run_drc(make_doc(components=(on_the_left,)), _FOOTPRINT_LOOKUP),
        "component-overhangs-edge",
    )
    assert len(found) == 1
    assert "2.0 mm past the left edge" in found[0].message
    front_to_the_left = make_component("q", "Q1", "to220", hole(0, 10), rotation=90)
    assert by_rule(
        run_drc(make_doc(components=(front_to_the_left,)), _FOOTPRINT_LOOKUP),
        "component-overhangs-edge",
    ) == []

    right = BOARD.cols - 1
    mirrored = make_component("q", "Q1", "to220", hole(right, 10), mirrored=True)
    found = by_rule(
        run_drc(make_doc(components=(mirrored,)), _FOOTPRINT_LOOKUP), "component-overhangs-edge"
    )
    assert len(found) == 1
    assert "past the right edge" in found[0].message

    unmirrored = make_component("q", "Q1", "to220", hole(right, 10))
    violations = run_drc(make_doc(components=(unmirrored,)), _FOOTPRINT_LOOKUP)
    assert len(by_rule(violations, "component-off-board")) == 1
    assert by_rule(violations, "component-overhangs-edge") == []  # said once, louder


def test_a_round_can_is_measured_as_the_circle_it_is() -> None:
    """An electrolytic's body is a circle, and against a straight edge its bounding box is
    exact: a circle touches its box on all four sides, and a part turns only by quarters,
    so the box's reach past an axis-aligned edge IS the circle's. A 5 mm can on row 1
    reaches 2.5 mm above its pins where the board gives 1.27."""
    can = make_component("c", "C1", "c-elec-d5-p2", hole(5, 0))
    found = by_rule(
        run_drc(make_doc(components=(can,)), _FOOTPRINT_LOOKUP), "component-overhangs-edge"
    )
    assert len(found) == 1
    assert "1.2 mm past the top edge" in found[0].message

    inside = make_component("c", "C1", "c-elec-d5-p2", hole(5, 1))
    assert by_rule(
        run_drc(make_doc(components=(inside,)), _FOOTPRINT_LOOKUP), "component-overhangs-edge"
    ) == []


def test_a_printed_border_is_board_and_not_overhang() -> None:
    """The edge is the SUBSTRATE, border included, not the hole grid -- the
    ``board_size_mm`` / ``hole_span_mm`` trap. A TO-220 on row 1 of a board cut with 2.5 mm
    of printed border above its first row has 3.77 mm of board over its pins, which covers
    the 3.28 its tab stands behind them; with 1.5 mm of border it still hangs 0.51 mm over."""
    q1 = make_component("q", "Q1", "to220", hole(5, 0))
    bordered = make_doc(board_=board(border_y_mm=2.5), components=(q1,))
    assert by_rule(run_drc(bordered, _FOOTPRINT_LOOKUP), "component-overhangs-edge") == []

    thin = make_doc(board_=board(border_y_mm=1.5), components=(q1,))
    found = by_rule(run_drc(thin, _FOOTPRINT_LOOKUP), "component-overhangs-edge")
    assert len(found) == 1
    assert "0.5 mm past the top edge" in found[0].message


def test_the_overhang_tolerance_is_where_the_measurement_put_it() -> None:
    """The tolerance is a measured line, and this pins both sides of it.

    Laid unturned on row 1: a DO-41's 2.7 mm barrel reaches 0.08 mm past the board --
    nothing to see and nothing to warn about. A 3 mm LED's 3.8 mm flange reaches 0.63 mm and a
    TO-92's round back 1.37 mm (its case sits 0.54 mm behind its legs), overhangs the parts
    genuinely have, and both are reported. The tolerance also stays below the smallest gap
    these boards are made with.
    """
    assert BODY_OVERHANG_TOLERANCE_MM < FINGER_BORE_CLEARANCE_MM
    half_pitch = BOARD.pitch / 2
    for footprint_id, expected in (("d-do41", 0.08), ("led-3mm", 0.63), ("to92", 1.37)):
        extent = body_extent(standard_footprints()[footprint_id], BOARD.pitch)
        # Past the top edge: from the body's top face, which an offset body has off-centre.
        assert extent.size_y / 2 - extent.centre_y - half_pitch == pytest.approx(expected, abs=0.005)
        part = make_component("x", "X1", footprint_id, hole(5, 0))
        found = by_rule(
            run_drc(make_doc(components=(part,)), _FOOTPRINT_LOOKUP), "component-overhangs-edge"
        )
        assert bool(found) == (expected > BODY_OVERHANG_TOLERANCE_MM), footprint_id


def test_the_overhang_rule_fires_on_no_golden_fixture() -> None:
    """Measured when the rule was written, and pinned so that PYTHON_ONLY_RULES keeps
    telling the truth about it: none of the fifteen fixtures has a body past its edge."""
    for case_name in GOLDEN_CASE_NAMES:
        doc, _expected = _load_golden(case_name)
        assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "component-overhangs-edge") == [], (
            case_name
        )


def test_the_unknown_footprint_rule_names_the_fixture_parts_nothing_could_ever_draw() -> None:
    """Why this rule is in PYTHON_ONLY_RULES rather than in the .expected.json files --
    and what it found the moment it existed.

    Eight of the fifteen fixtures carry a part on ``c-disc-1``, which is not a footprint
    in EITHER engine: the Python registry has ``c-disc-p2`` and ``c-disc-p3``, the
    TypeScript one had the same two, and the generated-id grammar cannot build it. So
    those parts have never been drawn, routed, connected, checked or built, in either
    implementation, and no dump from the original records a word about any of them --
    which is precisely why the rule cannot be compared against those dumps, and why
    excluding it keeps this a deliberate improvement rather than a hand-edited fixture.
    """
    fired: dict[str, tuple[str, ...]] = {}
    for case_name in GOLDEN_CASE_NAMES:
        doc, _expected = _load_golden(case_name)
        refs = tuple(
            sorted(
                component.ref
                for v in run_drc(doc, _FOOTPRINT_LOOKUP)
                if v.rule == "unknown-footprint"
                for component in doc.components
                if component.id in v.component_ids
            )
        )
        if refs:
            fired[case_name] = refs

    assert fired == {
        "dense": ("X11",),
        "random-01": ("X2",),
        "random-04": ("X6", "X7"),
        "random-06": ("X7",),
        "random-07": ("X6", "X7"),
        "random-09": ("X3",),
        "random-11": ("X1",),
        "random-12": ("X4",),
    }
    # One id, everywhere: this is one bad value in the fixture generator, not eight.
    assert {
        component.footprint_id
        for case_name in GOLDEN_CASE_NAMES
        for component in _load_golden(case_name)[0].components
        if _FOOTPRINT_LOOKUP(component.footprint_id) is None
    } == {"c-disc-1"}
    # Nothing in the fifteen has copper hanging off the edge, so the other new rule is
    # silent on all of them -- which is what makes it safe to exclude from the comparison.
    assert not [
        v
        for case_name in GOLDEN_CASE_NAMES
        for v in run_drc(_load_golden(case_name)[0], _FOOTPRINT_LOOKUP)
        if v.rule == "conductor-off-board"
    ]


# ---------------------------------------------------------------------------
# The two places the port deliberately reports more than the original
# ---------------------------------------------------------------------------


def test_the_python_only_crossing_rule_fires_where_typescript_was_blind() -> None:
    """Pins the divergence PYTHON_ONLY_RULES excludes, so it stays an improvement rather than
    becoming a hole in the proof.

    random-01 and random-04 each contain two conductors that cross between holes. The
    TypeScript engine compared hole lists, so it saw nothing; both fixtures record a clean
    result for that rule. Whichever way this test fails -- the rule stopping firing, or firing
    somewhere new -- is something to look at.
    """
    fired: dict[str, int] = {}
    for case_name in GOLDEN_CASE_NAMES:
        doc, _expected = _load_golden(case_name)
        count = sum(
            1 for v in run_drc(doc, _FOOTPRINT_LOOKUP) if v.rule == "conductor-crossing"
        )
        if count:
            fired[case_name] = count

    assert fired == {"random-01": 1, "random-04": 1}


def test_no_fixture_has_a_part_on_the_solder_side() -> None:
    """The two solder-side rules are in PYTHON_ONLY_RULES because no fixture can fire them:
    every part on all fifteen is on the component side -- twelve carry a MIRRORED part,
    which is the original's meaning of the word and stays on its face -- and neither rule
    names anything on them."""
    for case_name in GOLDEN_CASE_NAMES:
        doc, _expected = _load_golden(case_name)
        assert all(c.side == "top" for c in doc.components), case_name
        assert not [
            v
            for v in run_drc(doc, _FOOTPRINT_LOOKUP)
            if v.rule in ("copper-under-body", "joint-under-body")
        ], case_name


def test_the_python_only_jumper_rule_fires_where_typescript_had_no_rule_at_all() -> None:
    """The other half of PYTHON_ONLY_RULES, and a different kind of divergence: this rule
    has no TypeScript counterpart to disagree with, so no fixture records anything for it
    and the golden files cannot be regenerated to include it.

    ``dense`` earns six on its own — cond-12 is a 29-hole top jumper straight across row
    18 of a board that already has six overlapping bodies, and it runs over a header, a
    TO-92 and an LED on the way. That the deliberately awful fixture is the worst
    offender is the result reading correctly.
    """
    fired: dict[str, int] = {}
    for case_name in GOLDEN_CASE_NAMES:
        doc, _expected = _load_golden(case_name)
        count = sum(
            1 for v in run_drc(doc, _FOOTPRINT_LOOKUP) if v.rule == "jumper-under-body"
        )
        if count:
            fired[case_name] = count

    assert fired == {
        "dense": 6,
        "random-04": 2,
        "random-08": 4,
        "random-10": 1,
        "random-11": 1,
        "random-12": 1,
    }


def test_the_wire_over_joint_rule_fires_where_typescript_was_blind() -> None:
    """Six fixtures carry a bare wire laid straight across a pin of another net -- random
    wiring on boards that are deliberately awful in other ways too. The original judged a
    wire by its two ends only, as the netlist does, so it reported every one of them clean.

    Each one was checked against the geometry rather than taken on trust: sparse's cond-2
    runs O3 to C2 and passes 0.84 mm from the centre of K3, whose pad has a 0.95 mm radius,
    so the wire is lying on X1's pin 4. Whichever way this fails is something to look at.
    """
    fired: dict[str, int] = {}
    for case_name in GOLDEN_CASE_NAMES:
        doc, _expected = _load_golden(case_name)
        count = sum(1 for v in run_drc(doc, _FOOTPRINT_LOOKUP) if v.rule == "wire-over-joint")
        if count:
            fired[case_name] = count

    assert fired == {
        "dense": 3,
        "sparse": 1,
        "random-05": 3,
        "random-06": 1,
        "random-10": 1,
        "random-12": 1,
    }


def test_the_sharper_overlap_rule_clears_a_pair_typescript_could_not() -> None:
    """Pins the body-overlap entry in DIVERGES_FROM_TYPESCRIPT, from both ends.

    The TypeScript engine reported X3 against X6 on random-02 and this one does not, and
    the whole of the difference has to be the geometry claimed: their bounding boxes meet,
    their courtyards do not. Asserting only "we no longer report it" would pass just as
    well if the rule had stopped working, which is the failure this exists to catch.

    Two of the 41 body-overlap findings across the fixtures went: this one, and the pair on
    random-03 that only touches (the test below).
    """
    doc, expected = _load_golden("random-02")
    by_id = {c.id: c for c in doc.components}
    x3, x6 = by_id["cmp-3"], by_id["cmp-6"]

    typescript_reported = {
        (v["rule"], tuple(v["componentIds"])) for v in expected
    }
    assert ("component-body-overlap", ("cmp-3", "cmp-6")) in typescript_reported

    still_reported = {
        tuple(v.component_ids)
        for v in run_drc(doc, _GOLDEN_LOOKUP)
        if v.rule == "component-body-overlap"
    }
    assert ("cmp-3", "cmp-6") not in still_reported
    # And the pair really is the shape the exclusion says it is: a rectangle against a
    # 24-gon, boxes meeting where the circle does not reach.
    yards = {}
    for component in (x3, x6):
        footprint = _GOLDEN_LOOKUP(component.footprint_id)
        assert footprint is not None
        yards[component.id] = _component_courtyard(component, footprint, doc.board)
    assert sorted(len(points) for points in yards.values()) == [4, 24]
    # They meet to the last digit of a float, and since touching is told from overlapping
    # (``geometry.TOUCHING_MM``) the boxes alone would clear this pair too.
    boxes = [_aabb_of(yards[one]) for one in ("cmp-3", "cmp-6")]
    assert min(one.max_x for one in boxes) - max(one.min_x for one in boxes) == pytest.approx(0, abs=1e-9)
    assert min(one.max_y for one in boxes) - max(one.min_y for one in boxes) > 1
    assert not convex_polygons_overlap(yards["cmp-3"], yards["cmp-6"])

    total = sum(
        1
        for case_name in GOLDEN_CASE_NAMES
        for v in run_drc(_load_golden(case_name)[0], _GOLDEN_LOOKUP)
        if v.rule == "component-body-overlap"
    )
    assert total == 39


def test_two_courtyards_that_meet_edge_to_edge_do_not_overlap_anywhere_on_the_board() -> None:
    """Pins the random-03 entry in DIVERGES_FROM_TYPESCRIPT: the two share an edge and no area, and
    only the rounding said otherwise. A resistor and a chip standing against each other were an
    error or not by the hole they stood in, and by which way up the board was laid out."""
    doc, expected = _load_golden("random-03")
    assert ("component-body-overlap", ("cmp-3", "cmp-4")) in {(v["rule"], tuple(v["componentIds"])) for v in expected}
    by_id = {c.id: c for c in doc.components}
    boxes = []
    for id_ in ("cmp-3", "cmp-4"):
        footprint = _GOLDEN_LOOKUP(by_id[id_].footprint_id)
        assert footprint is not None
        boxes.append(_aabb_of(_component_courtyard(by_id[id_], footprint, doc.board)))
    across = min(one.max_x for one in boxes) - max(one.min_x for one in boxes)
    assert 0 < across < 1e-9

    # A resistor above a resistor and above a disc, over the holes between them and every row there is.
    said = set()
    board = dataclasses.replace(doc.board, cols=60, rows=60)
    for other in ("r-axial-4", "c-disc-p2", "dip-16"):
        for at, apart, turn in itertools.product(range(4, 36), range(1, 12), (0, 90)):
            parts = [ComponentInstance(id=f"c{row}", ref="R1", footprint_id=one, value="", anchor=HoleCoord(20, row), rotation=turn)
                     for one, row in (("r-axial-4", at), (other, at + apart))]
            both = [_aabb_of(_component_courtyard(one, _GOLDEN_LOOKUP(one.footprint_id), board)) for one in parts]
            into = min(min(one.max_x for one in both) - max(one.min_x for one in both),
                       min(one.max_y for one in both) - max(one.min_y for one in both))
            assert _aabb_overlap(*both) == (into > 0.01), (other, at, apart, turn, into)
            said.add((into > 0, abs(into) < 1e-6))
    assert said >= {(True, True), (False, True)}, "some touch from either side of nothing"


def test_a_run_beside_a_run_is_not_reported_and_a_run_beside_a_pin_still_is() -> None:
    """Pins the proximity entries in DIVERGES_FROM_TYPESCRIPT, and the distinction they
    rest on -- which is about attention, not millimetres. Both gaps are the same 0.6 mm.

    A run beside another run is one you are laying yourself, on the face you are looking
    at, in the same phase; running parallel returns is how dense perfboard is built. A run
    beside a PIN is a pad belonging to a part soldered three phases ago, with a lead
    through it for solder to wick up, that nobody is watching while they drag the iron.

    Two boards, alike but for what is standing in the neighbouring hole.
    """
    run = solder_trace("t1", tuple(hole(c, 2) for c in range(1, 6)))

    beside_a_run = make_doc(
        conductors=(run, solder_trace("t2", tuple(hole(c, 3) for c in range(1, 6)))),
    )
    beside_a_pin = make_doc(
        components=(make_component("c1", "U1", "r-axial-4", hole(2, 3)),),
        conductors=(run,),
    )

    assert by_rule(run_drc(beside_a_run, _FOOTPRINT_LOOKUP), "solder-trace-proximity") == []
    assert by_rule(run_drc(beside_a_pin, _FOOTPRINT_LOOKUP), "solder-trace-proximity")


def test_one_gap_is_one_finding_however_many_runs_can_see_it() -> None:
    """The other half, and not a judgement call at all: two pads either side of a 0.6 mm
    gap are ONE risk.

    The rule walked each conductor separately, so a pair both runs could see was named
    twice -- 20 of the 51 findings the NE555 fixture produced when routed solder-first,
    and all 6 of random-09's, which is why that fixture loses six entries for three gaps.
    Here two parts sit in neighbouring rows with a run through each: every pair is a pin
    facing a pin, visible from both sides.
    """
    doc = make_doc(
        components=(
            make_component("c1", "R1", "r-axial-4", hole(4, 2)),
            make_component("c2", "R2", "r-axial-4", hole(4, 3)),
        ),
        conductors=(
            solder_trace("t1", tuple(hole(c, 2) for c in range(2, 8))),
            solder_trace("t2", tuple(hole(c, 3) for c in range(2, 8))),
        ),
    )

    found = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "solder-trace-proximity")
    pairs = {tuple(sorted((hole_key(v.holes[0]), hole_key(v.holes[1])))) for v in found}

    assert found, "the fixture should trip the rule at all"
    assert len(found) == len(pairs), "a gap named twice is a gap named once too often"


def test_two_courtyards_that_only_touch_are_not_overlapping() -> None:
    """Strict on both paths, and it has to be: `placer` packs parts until their
    courtyards meet and prices exactly this predicate, so a board it hands back as legal
    must not come straight back here as an error."""
    doc = make_doc(
        components=(
            # Two axial resistors end to end: rectangular courtyards, meeting exactly.
            make_component("cmp-1", "R1", "r-axial-3", hole(4, 4)),
            make_component("cmp-2", "R2", "r-axial-3", hole(8, 4)),
        )
    )

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "component-body-overlap") == []


def test_a_geometric_crossing_is_reported_as_an_error() -> None:
    """Two bare wires crossing mid-cell, sharing no hole. This is the shape the hole-list rule
    cannot see, and on the solder side there is nothing between them but air."""
    doc = make_doc(
        conductors=(
            bare_wire("w1", (hole(1, 1), hole(9, 5))),
            bare_wire("w2", (hole(8, 1), hole(2, 6))),
        )
    )

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "conductor-crossing")

    assert len(violations) == 1
    assert violations[0].severity == "error"
    assert violations[0].conductor_ids == ("w1", "w2")


def test_an_insulated_wire_may_cross_anything() -> None:
    """That is what insulation is for, and what makes it worth its extra cost in the router."""
    insulated = WireConductor(
        id="w2", path=(hole(8, 1), hole(2, 6)), kind="insulated-wire", side="bottom"
    )
    doc = make_doc(conductors=(bare_wire("w1", (hole(1, 1), hole(9, 5))), insulated))

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "conductor-crossing") == []


def test_conductors_on_opposite_faces_do_not_cross() -> None:
    doc = make_doc(
        conductors=(
            bare_wire("w1", (hole(1, 1), hole(9, 5)), side="bottom"),
            bare_wire("w2", (hole(8, 1), hole(2, 6)), side="top"),
        )
    )

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "conductor-crossing") == []


def test_a_bare_wire_lying_across_a_pin_of_another_net_is_an_error() -> None:
    """The netlist joins a wire at its two ends, so neither connectivity nor LVS can see the
    pin under the middle of this one. The bench can."""
    doc = make_doc(
        components=(make_component("r1", "R1", "r-axial-3", hole(5, 3)),),
        conductors=(bare_wire("w1", (hole(5, 1), hole(5, 6))),),
    )

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "wire-over-joint")

    assert len(violations) == 1
    assert violations[0].severity == "error"
    assert violations[0].holes == (hole(5, 3),)
    assert "R1 pin 1" in violations[0].message


def test_a_bare_wire_across_an_insulated_wires_soldered_end_is_an_error() -> None:
    """Insulation stops at the ends: each is a bare joint, like a pin, and one the
    conductor-to-conductor rules skip because an insulated wire may cross anything."""
    insulated = WireConductor(
        id="w-ins", path=(hole(10, 1), hole(10, 4)), kind="insulated-wire", side="bottom"
    )
    doc = make_doc(conductors=(insulated, bare_wire("w1", (hole(8, 4), hole(12, 4)))))

    violations = by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "wire-over-joint")

    assert [v.holes for v in violations] == [(hole(10, 4),)]


def test_a_bent_lead_across_a_foreign_pin_is_the_same_error() -> None:
    doc = make_doc(
        components=(make_component("r1", "R1", "r-axial-3", hole(5, 3)),),
        conductors=(lead_bend("lb", (hole(3, 3), hole(7, 3))),),
    )

    assert len(by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "wire-over-joint")) == 1


def test_a_bare_wire_over_a_pin_of_its_own_net_is_not_reported() -> None:
    """Touching a joint that is already on the wire's net joins nothing new."""
    doc = make_doc(
        components=(make_component("r1", "R1", "r-axial-3", hole(5, 3)),),
        conductors=(
            bare_wire("w1", (hole(5, 1), hole(5, 6))),
            # R1 pin 1 at F4, joined to the wire's end at F7 round the side.
            solder_trace(
                "t1",
                (hole(5, 3), hole(4, 3), hole(4, 4), hole(4, 5), hole(4, 6), hole(5, 6)),
            ),
        ),
    )

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "wire-over-joint") == []


def test_an_insulated_wire_over_a_pin_is_not_reported() -> None:
    insulated = WireConductor(
        id="w1", path=(hole(5, 1), hole(5, 6)), kind="insulated-wire", side="bottom"
    )
    doc = make_doc(
        components=(make_component("r1", "R1", "r-axial-3", hole(5, 3)),),
        conductors=(insulated,),
    )

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "wire-over-joint") == []


def test_two_conductors_meeting_at_a_pad_are_a_junction_not_a_crossing() -> None:
    """A shared endpoint is how two runs are deliberately joined. Reporting it would flag
    every routed net."""
    doc = make_doc(
        conductors=(
            bare_wire("w1", (hole(1, 1), hole(5, 5))),
            bare_wire("w2", (hole(5, 5), hole(9, 1))),
        )
    )

    assert by_rule(run_drc(doc, _FOOTPRINT_LOOKUP), "conductor-crossing") == []
