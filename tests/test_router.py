"""Tests for the connection router (src/perfboard_studio/router.py).

Two layers, in order of importance:

1. Golden differential tests: every board document under tools/diffcheck/golden/*.perf
   carries a `routes` array of three routing requests -- {from, to, ok, strategy, cost,
   path, riskHoles, alternatives} -- with the result the original TypeScript router
   (packages/core/src/router.ts) produced for that exact request. Reproducing all 45
   (15 cases x 3 requests) is the acceptance criterion for this port: it is proof of
   equivalence, not just "my own idea of correct".

2. Hand-built unit tests translated from packages/core/src/router.test.ts, isolating
   the specific behaviours (strategy selection, the solder/wire cost crossover, the R5'
   proximity risk being priced into the search rather than reported afterwards, foreign
   pins blocking a trace, determinism, alternative ordering) that the golden tests would
   otherwise only exercise incidentally.

The golden-fixture loader below is deliberately minimal, private test scaffolding, the
same shape as tests/test_connectivity.py's `_load_golden`: it reads a *.perf JSON file
straight into the model dataclasses using only what router.py actually reads (board,
components, conductors). It is NOT the real persistence layer -- persist.py (being
written separately) will supersede it, and nothing outside this test file should depend
on it.
"""

from __future__ import annotations

import dataclasses
import itertools
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from perfboard_studio.commands import DEFAULT_BOARD, create_empty_document
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import (
    coord_to_hole_ref,
    hole_key,
    hole_ref_to_coord,
    holes_under_line,
    mounting_head_covers_run,
    segments_touch,
    validate_orthogonal_chain,
)
from perfboard_studio.model import (
    Board,
    BodySpec,
    ComponentInstance,
    Conductor,
    DocumentMeta,
    Footprint,
    FootprintPin,
    HoleCoord,
    LeadBendConductor,
    MountingHole,
    PerfDocument,
    Point2,
    SolderTraceConductor,
    SpineSpec,
    StripConductor,
    WireConductor,
)
from perfboard_studio.occupancy import build_occupancy, stacking_loops
from perfboard_studio.router import (
    DEFAULT_ROUTER_COSTS,
    RouteRequest,
    RouterOptions,
    WirePath,
    _dead_hole_keys,
    _fold_end_steps,
    _grid_path_cost,
    _loop_holes,
    _route_context,
    _Step,
    costs_for_style,
    relay_grid_wire,
    route_connection,
)

from .differential import differential_lookup

# ---------------------------------------------------------------------------
# Golden fixtures: minimal *.perf / *.expected.json["routes"] readers.
#
# Scaffolding only -- see module docstring. Parses exactly the subset of the wire
# format router.py consumes (board, components, conductors); nets/cuts/meta beyond
# what PerfDocument requires are not needed and are left at their dataclass defaults.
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


def _golden_component(raw: dict[str, Any]) -> ComponentInstance:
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


def _golden_conductor(raw: dict[str, Any]) -> Conductor:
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


def _golden_document(raw: dict[str, Any]) -> PerfDocument:
    meta_raw = raw["meta"]
    return PerfDocument(
        meta=DocumentMeta(
            name=meta_raw["name"], created=meta_raw["created"], modified=meta_raw["modified"]
        ),
        board=_board(raw["board"]),
        components=tuple(_golden_component(c) for c in raw.get("components", [])),
        conductors=tuple(_golden_conductor(c) for c in raw.get("conductors", [])),
        format_version=raw.get("formatVersion", 1),
    )


def _load_golden_routes(name: str) -> tuple[PerfDocument, list[dict[str, Any]]]:
    """Load one golden case: the board document and its expected `routes` array."""
    doc = _golden_document(json.loads((GOLDEN_DIR / f"{name}.perf").read_text(encoding="utf-8")))
    expected = json.loads((GOLDEN_DIR / f"{name}.expected.json").read_text(encoding="utf-8"))
    return doc, expected["routes"]


_FOOTPRINT_LOOKUP = footprint_lookup()
#: What the golden comparisons run on: the original's inputs (tests/differential.py).
_GOLDEN_LOOKUP = differential_lookup()


# ---------------------------------------------------------------------------
# THE deliverable: exact match against the TypeScript engine's output.
# ---------------------------------------------------------------------------

#: Strategies the Python router can offer and the TypeScript engine could not, filtered out of
#: the `alternatives` comparison below so a new option does not read as a changed answer.
#:
#: `solder-trace-hopped` is solder trace with short insulated jumpers where it has to cross
#: something -- the way a board is actually built when two connections meet, which the original
#: had no way to express. Pinned by test_a_hopped_route_is_offered_over_an_obstacle.
PYTHON_ONLY_STRATEGIES = frozenset({"solder-trace-hopped"})


@dataclass(frozen=True)
class _Divergence:
    """One golden route the Python router deliberately answers differently.

    The new answer is stated in full rather than as a delta, so reading this table tells you
    what the router does now, and any drift from it fails.
    """

    #: New best strategy, or None when only the alternatives changed.
    strategy: str | None
    #: The whole new alternatives list, with PYTHON_ONLY_STRATEGIES already excluded.
    alternatives: tuple[str, ...]
    why: str


#: The three golden routes where this router no longer agrees with the TypeScript engine, each
#: recorded with its reason and asserted individually. Listed rather than filtered: the proof
#: stays strict everywhere else, and a divergence appearing anywhere NOT in this table fails.
#:
#: All three come from one fix. The original engine indexed a wire by its two END holes, so it
#: could not see that the wire lies across everything between them -- and would route a solder
#: trace straight through the middle of one, or offer a bare wire lying on top of one. Those
#: boards cannot be built: on the solder side there is nothing between the two conductors but
#: air. DRC's conductor-crossing rule reports exactly this, and a router must not produce what
#: the checker rejects.
INTENTIONAL_ROUTE_DIVERGENCES: dict[tuple[str, str, str], _Divergence] = {
    ("sparse", "B2", "F2"): _Divergence(
        strategy="solder-trace-hopped",
        alternatives=("insulated-wire", "solder-trace-wired"),
        why=(
            "A bare wire crosses the direct path. The original could only answer with an "
            "insulated wire for the whole run (cost 20.03); this lays solder trace with one "
            "short jumper over the wire (12.03) -- less wire, less work, and what a person "
            "building it would do."
        ),
    ),
    ("random-05", "A1", "AD20"): _Divergence(
        strategy=None,
        alternatives=("insulated-wire",),
        why=(
            "The trace the original also offered ran through holes an existing bare wire lies "
            "across, so it is no longer offered. The chosen route is unchanged."
        ),
    ),
    ("random-06", "C5", "J9"): _Divergence(
        strategy="insulated-wire",
        alternatives=("insulated-wire", "solder-trace-wired"),
        why=(
            "The original's winning 16-hole trace passed straight through the bare wire from "
            "(8,5) to (27,2) -- a short. A legal trace still exists and is still offered, but "
            "it has to detour, so an insulated wire is now the cheapest option."
        ),
    ),
}


@pytest.mark.parametrize("case_name", GOLDEN_CASE_NAMES)
def test_matches_typescript_golden_routes(case_name: str) -> None:
    doc, expected_routes = _load_golden_routes(case_name)

    for expected in expected_routes:
        from_hole = _hole(expected["from"])
        to_hole = _hole(expected["to"])
        request = RouteRequest(from_=from_hole, to=to_hole)
        result = route_connection(doc, _GOLDEN_LOOKUP, request)

        from_ref = coord_to_hole_ref(from_hole)
        to_ref = coord_to_hole_ref(to_hole)
        where = f"{case_name}: {from_ref} -> {to_ref}"
        divergence = INTENTIONAL_ROUTE_DIVERGENCES.get((case_name, from_ref, to_ref))

        assert result.ok == expected["ok"], f"{where}: ok mismatch"
        if not expected["ok"]:
            assert result.alternatives == (), f"{where}: expected no alternatives on failure"
            continue

        assert result.best is not None, f"{where}: expected a best candidate"
        want_strategy = (
            divergence.strategy
            if divergence is not None and divergence.strategy is not None
            else expected["strategy"]
        )
        assert result.best.strategy == want_strategy, (
            f"{where}: strategy mismatch: got {result.best.strategy!r}, "
            f"expected {want_strategy!r}"
            + (f"\n  intentional divergence: {divergence.why}" if divergence else "")
        )

        # Cost, path and risk holes describe the ORIGINAL's chosen route, so they are only
        # comparable where that route is still the one chosen.
        if want_strategy == expected["strategy"]:
            assert round(result.best.cost, 6) == expected["cost"], (
                f"{where}: cost mismatch: got {result.best.cost!r} (rounded "
                f"{round(result.best.cost, 6)!r}), expected {expected['cost']!r}"
            )
            path = result.best.conductors[0].path
            actual_path = [{"col": p.col, "row": p.row} for p in path]
            assert actual_path == expected["path"], f"{where}: path mismatch"

            actual_risk_holes = [{"col": p.col, "row": p.row} for p in result.best.risk_holes]
            assert actual_risk_holes == expected["riskHoles"], f"{where}: riskHoles mismatch"

        actual_alternatives = [
            a.strategy for a in result.alternatives if a.strategy not in PYTHON_ONLY_STRATEGIES
        ]
        want_alternatives = (
            list(divergence.alternatives) if divergence is not None else expected["alternatives"]
        )
        assert actual_alternatives == want_alternatives, (
            f"{where}: alternatives mismatch: got {actual_alternatives}, "
            f"expected {want_alternatives}"
            + (f"\n  intentional divergence: {divergence.why}" if divergence else "")
        )


def test_every_recorded_divergence_still_happens() -> None:
    """A divergence that stopped happening means the table is stale and the proof has quietly
    loosened. Each entry has to still be earning its exemption."""
    for (case_name, from_ref, to_ref), divergence in INTENTIONAL_ROUTE_DIVERGENCES.items():
        doc, _routes = _load_golden_routes(case_name)
        result = route_connection(
            doc,
            _FOOTPRINT_LOOKUP,
            RouteRequest(from_=hole_ref_to_coord(from_ref), to=hole_ref_to_coord(to_ref)),
        )
        assert result.ok, f"{case_name} {from_ref}->{to_ref} no longer routes at all"
        assert result.best is not None
        if divergence.strategy is not None:
            assert result.best.strategy == divergence.strategy, (
                f"{case_name} {from_ref}->{to_ref} no longer diverges; remove it from "
                "INTENTIONAL_ROUTE_DIVERGENCES"
            )
        offered = [
            a.strategy for a in result.alternatives if a.strategy not in PYTHON_ONLY_STRATEGIES
        ]
        assert offered == list(divergence.alternatives)


def test_golden_case_count_is_fifteen() -> None:
    """Sanity check on the fixture set itself: 15 documents, as the task specifies."""
    perf_files = sorted(GOLDEN_DIR.glob("*.perf"))
    assert len(perf_files) == 15
    assert {p.stem for p in perf_files} == set(GOLDEN_CASE_NAMES)


def test_golden_route_total_is_forty_five() -> None:
    """15 cases x 3 requests each = 45 golden route results."""
    total = 0
    for case_name in GOLDEN_CASE_NAMES:
        _doc, routes = _load_golden_routes(case_name)
        total += len(routes)
    assert total == 45


# ---------------------------------------------------------------------------
# Unit-test fixture builders, translated from router.test.ts.
# ---------------------------------------------------------------------------

_META = DocumentMeta(
    name="t", created="2026-01-01T00:00:00.000Z", modified="2026-01-01T00:00:00.000Z"
)

_ONE_PIN_FOOTPRINT = Footprint(
    id="pad1",
    name="pad",
    pins=(FootprintPin(number="1", d_col=0, d_row=0),),
    body_outline=(
        Point2(-1, -1),
        Point2(1, -1),
        Point2(1, 1),
        Point2(-1, 1),
    ),
    body_height=1,
    body=BodySpec(archetype="generic-box", dims={}),
    lead_diameter=0.6,
    polarized=False,
)


def _lookup(footprint_id: str) -> Footprint | None:
    return _ONE_PIN_FOOTPRINT if footprint_id == "pad1" else None


def h(col: int, row: int) -> HoleCoord:
    return HoleCoord(col=col, row=row)


def comp(id_: str, ref: str, anchor: HoleCoord) -> ComponentInstance:
    return ComponentInstance(
        id=id_,
        ref=ref,
        value="x",
        footprint_id="pad1",
        anchor=anchor,
        rotation=0,
        mirrored=False,
        locked=False,
    )


def trace(id_: str, path: tuple[HoleCoord, ...]) -> SolderTraceConductor:
    return SolderTraceConductor(id=id_, path=path, buildup="normal", side="bottom")


def wire(id_: str, path: tuple[HoleCoord, ...]) -> WireConductor:
    return WireConductor(id=id_, path=path, kind="bare-wire", side="bottom")


def crossing_wire(id_: str, col: int) -> WireConductor:
    """A bare wire straight down a column, spanning the board: another connection in the way.

    This, not a rail of solder, is what a crossing is made of. A solder-trace obstacle would
    also charge the hop R5' proximity risk on both sides -- correct, and it would mask whether
    the hop itself works.
    """
    return wire(id_, (h(col, 0), h(col, DEFAULT_BOARD.rows - 1)))


def doc(
    components: tuple[ComponentInstance, ...], conductors: tuple[Conductor, ...] = ()
) -> PerfDocument:
    base = create_empty_document(_META, DEFAULT_BOARD)
    return dataclasses.replace(base, components=components, conductors=conductors)


# ---------------------------------------------------------------------------
# occupancy (shared fixtures with the router tests in router.test.ts)
# ---------------------------------------------------------------------------


def test_a_wire_occupies_every_hole_it_crosses_even_though_it_only_contacts_its_ends() -> None:
    # This is the whole reason occupancy exists separately from connectivity: the
    # middle hole is not electrically joined, but the board is physically full there.
    d = doc((), (wire("w1", (h(2, 2), h(3, 2), h(4, 2))),))
    occ = build_occupancy(d, _lookup)
    assert occ.conductors_at(h(3, 2), "bottom") == ("w1",)
    assert occ.is_copper_blocked(h(3, 2), "bottom") is True
    assert occ.conductors_at(h(3, 2), "top") == ()


def test_a_pin_occupies_its_hole_and_is_reported_with_its_ref() -> None:
    d = doc((comp("c1", "R1", h(5, 5)),))
    occ = build_occupancy(d, _lookup)
    pin = occ.pin_at(h(5, 5))
    assert pin is not None
    assert pin.component_ref == "R1"
    assert occ.pin_at(h(6, 5)) is None


# ---------------------------------------------------------------------------
# routeConnection
# ---------------------------------------------------------------------------


def test_prefers_a_solder_trace_on_an_empty_board() -> None:
    d = doc((comp("c1", "A", h(2, 2)), comp("c2", "B", h(5, 2))))
    r = route_connection(d, _lookup, RouteRequest(from_=h(2, 2), to=h(5, 2)))
    assert r.ok is True
    assert r.best is not None
    assert r.best.strategy == "solder-trace"
    path = r.best.conductors[0].path
    assert len(path) == 4
    assert path[0] == h(2, 2)
    assert path[-1] == h(5, 2)


def test_every_consecutive_pair_of_a_returned_trace_is_orthogonally_adjacent() -> None:
    d = doc((comp("c1", "A", h(1, 1)), comp("c2", "B", h(3, 2))))
    r = route_connection(d, _lookup, RouteRequest(from_=h(1, 1), to=h(3, 2)))
    assert r.best is not None
    assert r.best.strategy.startswith("solder-trace")
    path = r.best.conductors[0].path
    for i in range(1, len(path)):
        a, b = path[i - 1], path[i]
        assert abs(a.col - b.col) + abs(a.row - b.row) == 1


def test_picks_a_solder_trace_for_a_short_hop_and_a_wire_for_a_long_one() -> None:
    """The economics deliberately cross over: dragging solder is cheapest for short
    hops, but nobody drags it twenty pads -- they lay a wire. The crossover sits at
    the pure-solder pad limit, which is what a person would do by hand, and pinning
    it here means a cost-table edit cannot quietly move it.
    """
    short = doc((comp("a", "A", h(2, 2)), comp("b", "B", h(5, 2))))
    short_result = route_connection(short, _lookup, RouteRequest(from_=h(2, 2), to=h(5, 2)))
    assert short_result.best is not None
    assert short_result.best.strategy == "solder-trace"

    long = doc((comp("a", "A", h(1, 1)), comp("b", "B", h(20, 1))))
    long_result = route_connection(long, _lookup, RouteRequest(from_=h(1, 1), to=h(20, 1)))
    assert long_result.best is not None
    assert long_result.best.strategy == "bare-wire"


def test_proposes_a_spine_when_a_long_run_must_stay_on_copper_because_a_wire_is_blocked() -> None:
    # A pin on the straight line rules out a bare wire, so the long trace wins -- and a
    # trace that long has to be reinforced rather than built from solder alone.
    d = doc(
        (
            comp("a", "A", h(1, 1)),
            comp("b", "B", h(12, 1)),
            comp("x", "X", h(6, 1)),  # sits on the straight line between them
        )
    )
    r = route_connection(d, _lookup, RouteRequest(from_=h(1, 1), to=h(12, 1)))
    assert r.best is not None
    assert r.best.strategy == "solder-trace-wired"
    assert r.best.conductors[0].kind == "solder-trace-wired"
    assert "spine" in r.best.explanation.lower()


def test_falls_back_to_a_wire_when_copper_blocks_the_whole_corridor() -> None:
    # A wall of foreign trace across the board, with only the endpoints free.
    wall = tuple(h(4, row) for row in range(DEFAULT_BOARD.rows))
    d = doc(
        (comp("c1", "A", h(2, 2)), comp("c2", "B", h(6, 2))),
        (trace("t-wall", wall),),
    )

    r = route_connection(d, _lookup, RouteRequest(from_=h(2, 2), to=h(6, 2)))
    assert r.ok is True
    assert r.best is not None
    assert r.best.strategy == "insulated-wire"
    # Bare wire must NOT be offered: it would cross the wall's copper.
    assert "bare-wire" not in {a.strategy for a in r.alternatives}


def test_reports_failure_honestly_instead_of_returning_a_broken_route() -> None:
    d = doc(())
    r = route_connection(d, _lookup, RouteRequest(from_=h(3, 3), to=h(3, 3)))
    assert r.ok is False
    assert r.reason


def test_refuses_endpoints_outside_the_board() -> None:
    d = doc(())
    r = route_connection(d, _lookup, RouteRequest(from_=h(0, 0), to=h(DEFAULT_BOARD.cols, 0)))
    assert r.ok is False
    assert r.reason is not None
    assert "outside" in r.reason.lower()


def test_is_deterministic_the_same_request_routes_the_same_way_every_time() -> None:
    d = doc((comp("c1", "A", h(2, 7)), comp("c2", "B", h(9, 3))))
    a = route_connection(d, _lookup, RouteRequest(from_=h(2, 7), to=h(9, 3)))
    b = route_connection(d, _lookup, RouteRequest(from_=h(2, 7), to=h(9, 3)))
    assert b == a


def test_offers_alternatives_ordered_cheapest_first_so_the_ui_can_suggest_a_swap() -> None:
    d = doc((comp("c1", "A", h(2, 2)), comp("c2", "B", h(5, 2))))
    r = route_connection(d, _lookup, RouteRequest(from_=h(2, 2), to=h(5, 2)))
    assert len(r.alternatives) > 1
    for i in range(1, len(r.alternatives)):
        assert r.alternatives[i].cost >= r.alternatives[i - 1].cost


# ---------------------------------------------------------------------------
# R5 proximity risk is priced into the search, not just reported afterwards
# ---------------------------------------------------------------------------
#
# A short corridor of foreign pads along row 2. Routing A(1,3) to B(5,3) straight
# along row 3 keeps a different net one hole above for the whole run. The router
# should pay a couple of extra steps to drop into a clear row instead. This is the
# behaviour that separates "a legal route" from "a route someone can actually solder".
#
# The run is kept short on purpose so a solder trace is the winning strategy at all --
# over longer distances a wire wins on cost and there is no trace to steer.


def _risk_board() -> PerfDocument:
    foreign = tuple(comp(f"f{col}", f"F{col}", h(col, 2)) for col in range(2, 5))
    return doc((comp("a", "A", h(1, 3)), comp("b", "B", h(5, 3)), *foreign))


def _hug_count(path: tuple[HoleCoord, ...]) -> int:
    return sum(1 for p in path if p.row == 3 and 2 <= p.col <= 4)


def _trace_path(d: PerfDocument, proximity_risk: float) -> tuple[HoleCoord, ...]:
    """Inspect the SOLDER-TRACE candidate rather than the overall winner. Which
    strategy wins is a separate question of economics -- over this distance a plain
    wire is cheaper, and rightly so. What is under test here is the path the trace
    search chooses when it does run, so the assertion has to look at that candidate
    directly.
    """
    options = RouterOptions(costs=dataclasses.replace(DEFAULT_ROUTER_COSTS, proximity_risk=proximity_risk))
    r = route_connection(d, _lookup, RouteRequest(from_=h(1, 3), to=h(5, 3)), options)
    candidate = next((a for a in r.alternatives if a.strategy.startswith("solder-trace")), None)
    assert candidate is not None
    return candidate.conductors[0].path


def test_steers_the_trace_off_the_foreign_row_when_risk_is_priced() -> None:
    assert _hug_count(_trace_path(_risk_board(), DEFAULT_ROUTER_COSTS.proximity_risk)) < 3


def test_hugs_the_foreign_row_once_the_risk_price_is_set_to_zero() -> None:
    # Free risk means the shortest path wins: straight along row 3, past all three pads.
    assert _hug_count(_trace_path(_risk_board(), 0)) == 3


def test_a_priced_route_is_longer_than_a_free_one_the_detour_is_real_not_cosmetic() -> None:
    priced = _trace_path(_risk_board(), DEFAULT_ROUTER_COSTS.proximity_risk)
    free = _trace_path(_risk_board(), 0)
    assert len(priced) > len(free)


def test_names_the_risky_pads_so_they_can_become_measurement_steps_in_the_guide() -> None:
    d = doc((comp("a", "A", h(1, 3)), comp("b", "B", h(3, 3)), comp("f", "F", h(2, 2))))
    r = route_connection(d, _lookup, RouteRequest(from_=h(1, 3), to=h(3, 3)))
    assert r.ok is True
    assert r.best is not None
    if r.best.risk_holes:
        assert "different net" in r.best.explanation.lower()
        for hole in r.best.risk_holes:
            assert coord_to_hole_ref(hole) in r.best.explanation


# ---------------------------------------------------------------------------
# routes do not pass through foreign pins
# ---------------------------------------------------------------------------


def test_steps_around_a_pin_sitting_in_the_direct_path() -> None:
    d = doc((comp("a", "A", h(2, 4)), comp("b", "B", h(6, 4)), comp("x", "X", h(4, 4))))
    r = route_connection(d, _lookup, RouteRequest(from_=h(2, 4), to=h(6, 4)))
    assert r.ok is True
    if r.best is not None and r.best.strategy.startswith("solder-trace"):
        keys = {hole_key(p) for p in r.best.conductors[0].path}
        assert hole_key(h(4, 4)) not in keys


# ---------------------------------------------------------------------------
# Crossings: the router must not make a board that cannot exist
# ---------------------------------------------------------------------------


def test_a_bare_wire_is_refused_when_it_would_lie_across_another() -> None:
    """The hole checks alone missed this. Two runs at an angle cross BETWEEN holes, sharing
    none, so the router used to produce boards with bare wires resting on each other -- a
    short, and exactly what DRC's conductor-crossing rule reports."""
    existing = wire("w-existing", (h(2, 8), h(12, 2)))
    board = doc((comp("c1", "A", h(2, 2)), comp("c2", "B", h(12, 8))), (existing,))

    result = route_connection(board, _FOOTPRINT_LOOKUP, RouteRequest(from_=h(2, 2), to=h(12, 8)))

    assert result.ok
    assert "bare-wire" not in [a.strategy for a in result.alternatives]


def test_a_bare_wire_is_still_offered_when_it_crosses_nothing() -> None:
    board = doc((comp("c1", "A", h(2, 2)), comp("c2", "B", h(12, 8))))

    result = route_connection(board, _FOOTPRINT_LOOKUP, RouteRequest(from_=h(2, 2), to=h(12, 8)))

    assert "bare-wire" in [a.strategy for a in result.alternatives]


def _board_with_a_wire_joint_on_the_direct_row() -> PerfDocument:
    """A and B on row 4, and an insulated wire from another net soldered down at D4, the hole
    exactly between them. Nothing else marks D4: it is not a pin, and an insulated wire does
    not block the copper plane, so only its being a JOINT says anything is there."""
    joint = WireConductor(
        id="w-other", path=(h(4, 1), h(4, 4)), kind="insulated-wire", side="bottom"
    )
    return doc((comp("a", "A", h(2, 4)), comp("b", "B", h(6, 4))), (joint,))


def test_a_solder_trace_does_not_run_through_another_wires_soldered_end() -> None:
    """How the solder style shorted +5V into XTAL1 on atmega328-relay: two insulated hops met
    on an empty pad, and the next net's trace went straight through it. LVS saw the short;
    DRC, judging by physical net, could not.

    With R5' priced the search happens to detour round D4 anyway, which is exactly why the
    solder style (R5' at 2) found the hole and the default never did. Priced at nothing, the
    straight row is the shortest path, and only knowing D4 is a joint keeps the trace off it.
    """
    board = _board_with_a_wire_joint_on_the_direct_row()
    unpriced = RouterOptions(costs=dataclasses.replace(DEFAULT_ROUTER_COSTS, proximity_risk=0))

    result = route_connection(
        board, _lookup, RouteRequest(from_=h(2, 4), to=h(6, 4)), unpriced
    )

    traces = [a for a in result.alternatives if a.strategy.startswith("solder-trace")]
    assert traces, [a.strategy for a in result.alternatives]
    for candidate in traces:
        for conductor in candidate.conductors:
            if conductor.kind.startswith("solder-trace"):
                assert h(4, 4) not in conductor.path, candidate.explanation


def test_a_bare_wire_is_refused_over_another_wires_soldered_end() -> None:
    board = _board_with_a_wire_joint_on_the_direct_row()

    result = route_connection(board, _lookup, RouteRequest(from_=h(2, 4), to=h(6, 4)))

    assert "bare-wire" not in [a.strategy for a in result.alternatives]
    # Insulation is what lets a wire pass over a joint, so that one is still offered.
    assert "insulated-wire" in [a.strategy for a in result.alternatives]


def test_a_hopped_route_is_offered_over_an_obstacle() -> None:
    """A wall of foreign copper across the direct path, with clear board either side. A solder
    trace cannot pass through it and a whole insulated wire is more wire than the job needs;
    the hop is trace up to the obstacle, a jumper over it, trace onwards."""
    wall = crossing_wire("t-wall", 6)
    board = doc((comp("c1", "A", h(2, 4)), comp("c2", "B", h(10, 4))), (wall,))

    result = route_connection(board, _FOOTPRINT_LOOKUP, RouteRequest(from_=h(2, 4), to=h(10, 4)))

    hopped = next((a for a in result.alternatives if a.strategy == "solder-trace-hopped"), None)
    assert hopped is not None
    kinds = [c.kind for c in hopped.conductors]
    assert "insulated-wire" in kinds, kinds
    assert any(k.startswith("solder-trace") for k in kinds), kinds
    # The jumper is short: it steps over the wall, it does not span the connection.
    jumper = next(c for c in hopped.conductors if c.kind == "insulated-wire")
    assert len(jumper.path) == 2
    assert abs(jumper.path[0].col - jumper.path[1].col) <= 4


def test_the_hop_beats_a_whole_wire_on_a_short_run() -> None:
    """Mostly solder with one jumper has to actually win sometimes, or the router would never
    choose the thing a builder would.

    Short runs, specifically. A solder trace costs about 0.39 per mm against insulated wire's
    0.20, so past roughly ten holes one clean wire really is less work than a long trace plus a
    jumper -- and the router says so. CrossingPolicy is there for anyone who disagrees.
    """
    wall = crossing_wire("t-wall", 6)
    board = doc((comp("c1", "A", h(2, 4)), comp("c2", "B", h(10, 4))), (wall,))

    result = route_connection(board, _FOOTPRINT_LOOKUP, RouteRequest(from_=h(2, 4), to=h(10, 4)))

    assert result.best is not None
    assert result.best.strategy == "solder-trace-hopped"
    # Cheaper than running wire the whole way, which is the claim.
    whole_wire = next(a for a in result.alternatives if a.strategy == "insulated-wire")
    assert result.best.cost < whole_wire.cost


def test_a_hop_beside_a_pin_goes_on_into_it() -> None:
    """A wall one hole short of the far pin. The search lands the hop beside the pin and
    solders the last hole -- a jumper and a one-hole trace, two conductors where one wire
    does, which is what split the tour board's +9V link. The hop now goes on into the pin."""
    wall = crossing_wire("t-wall", 8)
    board = doc((comp("c1", "A", h(2, 4)), comp("c2", "B", h(10, 4))), (wall,))

    result = route_connection(board, _FOOTPRINT_LOOKUP, RouteRequest(from_=h(2, 4), to=h(10, 4)))

    hopped = next(a for a in result.alternatives if a.strategy == "solder-trace-hopped")
    assert [c.kind for c in hopped.conductors] == ["solder-trace", "insulated-wire"]
    assert hopped.conductors[-1].path == (h(7, 4), h(10, 4))


def test_a_link_found_as_one_hop_says_one_hop() -> None:
    """A link the search finds as a single hop on its own, end to end over a wall, is still
    offered as a hopped candidate (the differential proof records it), and its explanation
    counts the hop in words: "one insulated hop", never "1 insulated hops"."""
    wall = crossing_wire("t-wall", 3)
    board = doc((comp("c1", "A", h(2, 4)), comp("c2", "B", h(4, 4))), (wall,))
    result = route_connection(board, _FOOTPRINT_LOOKUP, RouteRequest(from_=h(2, 4), to=h(4, 4)))
    hopped = next(a for a in result.alternatives if a.strategy == "solder-trace-hopped")
    assert [c.path for c in hopped.conductors] == [(h(2, 4), h(4, 4))]
    assert hopped.explanation.startswith("Hopped solder trace: one insulated hop from "), (
        hopped.explanation
    )
    assert "1 insulated hops" not in hopped.explanation


def test_a_link_that_folds_into_one_hop_is_the_insulated_wire_at_its_price() -> None:
    """A wall one hole past the near pin and the far pin just beyond it: the step and the
    hop fold into one jumper from pin to pin, with no solder left in the link. That is the
    insulated-wire candidate -- the same piece of wire in the same holes -- so it is offered
    once, as that, at the wire's price. It used to be offered a second time as a "hopped
    solder trace" at the hop's (11.52 against 19.52), and filed as solder."""
    wall = crossing_wire("t-wall", 4)
    board = doc((comp("c1", "A", h(2, 4)), comp("c2", "B", h(5, 4))), (wall,))

    result = route_connection(board, _FOOTPRINT_LOOKUP, RouteRequest(from_=h(2, 4), to=h(5, 4)))

    strategies = [a.strategy for a in result.alternatives]
    assert "solder-trace-hopped" not in strategies, strategies
    wire = next(a for a in result.alternatives if a.strategy == "insulated-wire")
    assert [c.path for c in wire.conductors] == [(h(2, 4), h(5, 4))]
    costs = DEFAULT_ROUTER_COSTS
    assert wire.cost == pytest.approx(costs.insulated_wire_fixed + 3 * 2.54 * costs.insulated_wire_per_mm)
    assert result.best is not None and result.best.strategy == "insulated-wire"


def test_a_hop_is_carried_on_only_in_line_and_only_as_far_as_a_hop_goes() -> None:
    """A step and a hop to the far end fold into one hop end to end -- the tour board's
    +9V link, a jumper over a wire beside the pin. A hop that would fly over more than
    ``max_hop_holes`` is not carried on, and neither is one that turns a corner on its way
    in."""
    step_then_hop = [_Step(h(2, 4), False), _Step(h(3, 4), False), _Step(h(5, 4), True)]
    assert _fold_end_steps(step_then_hop, 3) == [_Step(h(2, 4), False), _Step(h(5, 4), True)]

    long_hop = [_Step(h(0, 4), False), _Step(h(1, 4), False), _Step(h(5, 4), True), _Step(h(6, 4), False)]
    assert _fold_end_steps(long_hop, 3) == long_hop
    assert _fold_end_steps(long_hop, 4)[-1] == _Step(h(6, 4), True)

    corner = [
        _Step(h(0, 4), False), _Step(h(1, 4), False), _Step(h(2, 4), False),
        _Step(h(4, 4), True), _Step(h(4, 5), False),
    ]
    assert _fold_end_steps(corner, 3) == corner

    # Stepping out and hopping back past the start hole is in line, not continuing forward;
    # folding it would collapse into a one-hole "hop" between adjacent pads.
    backtrack = [_Step(h(11, 0), False), _Step(h(12, 0), False), _Step(h(10, 0), True)]
    assert _fold_end_steps(backtrack, 3) == backtrack


# ---------------------------------------------------------------------------
# Wires laid along the grid (RouterOptions.wire_path "grid")
# ---------------------------------------------------------------------------

GRID = RouterOptions(wire_path="grid")


def _wire(result: Any, kind: str) -> WireConductor:
    candidate = next(a for a in result.alternatives if a.strategy == kind)
    (conductor,) = candidate.conductors
    return conductor


def _square(path: tuple[HoleCoord, ...]) -> bool:
    return all(a.col == b.col or a.row == b.row for a, b in itertools.pairwise(path))


def test_a_wire_on_the_grid_turns_once_between_two_holes_that_share_no_row() -> None:
    """The ordinary case, on an empty board: an L. Its path is the ends and the corner."""
    board = doc((comp("a", "A", h(2, 2)), comp("b", "B", h(8, 6))))

    result = route_connection(board, _lookup, RouteRequest(from_=h(2, 2), to=h(8, 6)), GRID)

    for kind in ("bare-wire", "insulated-wire"):
        wire = _wire(result, kind)
        assert len(wire.path) == 3, wire.path
        assert _square(wire.path)
        assert (wire.path[0], wire.path[-1]) == (h(2, 2), h(8, 6))


def test_the_default_is_still_one_straight_run() -> None:
    """Every golden route is a straight wire, so the engine's default must stay one."""
    board = doc((comp("a", "A", h(2, 2)), comp("b", "B", h(8, 6))))

    result = route_connection(board, _lookup, RouteRequest(from_=h(2, 2), to=h(8, 6)))

    assert _wire(result, "bare-wire").path == (h(2, 2), h(8, 6))


def test_l_bend_mode_never_exceeds_one_bend_even_around_obstacles() -> None:
    """wire_path='l-bend' produces at most one 90-degree corner — never multi-bend zigzags."""
    l_bend = RouterOptions(wire_path="l-bend")
    # Put foreign copper on BOTH L-corners (8, 2) and (2, 6): grid mode zigzags around them,
    # whereas l-bend declines bare-wire and keeps insulated-wire at <= 1 bend.
    board = doc(
        (comp("a", "A", h(2, 2)), comp("b", "B", h(8, 6))),
        conductors=(
            trace("t1", (h(8, 1), h(8, 2), h(8, 3))),
            trace("t2", (h(1, 6), h(2, 6), h(3, 6))),
        ),
    )

    result = route_connection(board, _lookup, RouteRequest(from_=h(2, 2), to=h(8, 6)), l_bend)

    # Bare wire cannot cross foreign copper on either L-corner and must not zigzag.
    assert not any(a.strategy == "bare-wire" for a in result.alternatives)
    insulated = _wire(result, "insulated-wire")
    assert len(insulated.path) <= 3, insulated.path
    assert (insulated.path[0], insulated.path[-1]) == (h(2, 2), h(8, 6))

    # Aligned endpoints stay straight (0 bends).
    aligned = route_connection(
        doc((comp("a", "A", h(2, 2)), comp("b", "B", h(8, 2)))),
        _lookup,
        RouteRequest(from_=h(2, 2), to=h(8, 2)),
        l_bend,
    )
    assert _wire(aligned, "insulated-wire").path == (h(2, 2), h(8, 2))


@pytest.mark.parametrize("wire_path", ["straight", "l-bend", "grid"])
def test_no_wire_is_laid_under_a_screw_head_while_there_is_a_way_round(wire_path: WirePath) -> None:
    """A straight wire was laid right across the bore, and an L-bent one fell back to it."""
    board = dataclasses.replace(
        doc((comp("a", "A", h(2, 4)), comp("b", "B", h(10, 4)))),
        mounting_holes=(MountingHole(id="m", at=h(6, 4)),),
    )
    options = RouterOptions(wire_path=wire_path, costs=costs_for_style("wire"), prefer="wire")
    wire = route_connection(board, _lookup, RouteRequest(from_=h(2, 4), to=h(10, 4)), options).best
    assert wire is not None
    for conductor in wire.conductors:
        assert not mounting_head_covers_run(board.mounting_holes[0], conductor.path, board.board)

    # A pin that is itself under a wide washer is wired all the same.
    wide = dataclasses.replace(board, mounting_holes=(MountingHole(id="m", at=h(4, 4), head_diameter=12.0),))
    assert route_connection(wide, _lookup, RouteRequest(from_=h(2, 4), to=h(10, 4)), options).best is not None


def test_a_bare_wire_on_the_grid_goes_round_a_foreign_pin() -> None:
    """X sits on the row between A and B. A straight bare wire is refused outright; one on the
    grid steps round it, and never lies on the pin."""
    board = doc((comp("a", "A", h(2, 4)), comp("b", "B", h(8, 4)), comp("x", "X", h(5, 4))))

    straight = route_connection(board, _lookup, RouteRequest(from_=h(2, 4), to=h(8, 4)))
    grid = route_connection(board, _lookup, RouteRequest(from_=h(2, 4), to=h(8, 4)), GRID)

    assert "bare-wire" not in [a.strategy for a in straight.alternatives]
    wire = _wire(grid, "bare-wire")
    assert _square(wire.path)
    assert h(5, 4) not in {
        hole for a, b in itertools.pairwise(wire.path) for hole in holes_under_line(a, b)
    }


def test_a_bare_wire_on_the_grid_never_lies_on_another_wires_soldered_end() -> None:
    board = _board_with_a_wire_joint_on_the_direct_row()

    result = route_connection(board, _lookup, RouteRequest(from_=h(2, 4), to=h(6, 4)), GRID)

    wire = _wire(result, "bare-wire")
    lies_on = {
        hole for a, b in itertools.pairwise(wire.path) for hole in holes_under_line(a, b)
    }
    assert h(4, 4) not in lies_on


def test_a_bare_wire_on_the_grid_does_not_cross_a_diagonal_one_between_holes() -> None:
    """An existing diagonal bare wire across the way, at a slope that takes it midway between
    two holes of every odd column. The grid wire goes round it and never across, judged by
    segments_touch -- the definition DRC's conductor-crossing uses. (holes_under_line counts
    both holes either side of such a gap, so the holes alone already wall it off; the step
    test is there so the router and the checker ask the one question.)"""
    existing = wire("w-existing", (h(0, 3), h(8, 7)))
    board = doc((comp("a", "A", h(3, 1)), comp("b", "B", h(3, 9))), (existing,))

    result = route_connection(board, _lookup, RouteRequest(from_=h(3, 1), to=h(3, 9)), GRID)

    (new,) = next(a for a in result.alternatives if a.strategy == "bare-wire").conductors
    for a, b in itertools.pairwise(new.path):
        assert not segments_touch(a, b, *existing.path), new.path


def test_an_insulated_wire_on_the_grid_may_pass_over_a_pin() -> None:
    """That is what insulation is for, so the direct row is taken."""
    board = doc((comp("a", "A", h(2, 4)), comp("b", "B", h(8, 4)), comp("x", "X", h(5, 4))))

    result = route_connection(board, _lookup, RouteRequest(from_=h(2, 4), to=h(8, 4)), GRID)

    assert _wire(result, "insulated-wire").path == (h(2, 4), h(8, 4))


def test_an_insulated_wire_on_the_grid_goes_round_a_row_of_joints() -> None:
    """Three pins on the direct row: each comes down to its pad with a trimmed stub below it,
    so a wire lying across them is stacked above all three. A free row costs two bends."""
    board = doc(
        (
            comp("a", "A", h(2, 4)),
            comp("b", "B", h(8, 4)),
            *(comp(f"x{col}", f"X{col}", h(col, 4)) for col in (4, 5, 6)),
        )
    )

    result = route_connection(board, _lookup, RouteRequest(from_=h(2, 4), to=h(8, 4)), GRID)

    wire_ = _wire(result, "insulated-wire")
    lies_on = {
        hole for a, b in itertools.pairwise(wire_.path) for hole in holes_under_line(a, b)
    }
    assert not lies_on & {h(4, 4), h(5, 4), h(6, 4)}, wire_.path


@pytest.mark.parametrize("pin", [h(4, 2), h(2, 4)], ids=["on-the-row-first", "on-the-column-first"])
def test_of_two_wires_that_cost_the_same_the_one_over_fewer_joints_is_laid(pin: HoleCoord) -> None:
    """A to B is an L either way round, the same length and one bend each. X's pin is on one
    of them, and lying across it is priced at nothing here, so the two cost exactly the same:
    the wire still takes the other. X is put on each L in turn, so whichever the search
    happens to push first is not what passes this."""
    board = doc((comp("a", "A", h(2, 2)), comp("b", "B", h(6, 4)), comp("x", "X", pin)))
    free_of_price = dataclasses.replace(
        GRID, costs=dataclasses.replace(GRID.costs, wire_over_joint=0, wire_over_stack=0)
    )
    request = RouteRequest(from_=h(2, 2), to=h(6, 4))
    ctx = _route_context(board, _lookup, request, free_of_price, _dead_hole_keys(board))
    per_mm = DEFAULT_ROUTER_COSTS.insulated_wire_per_mm
    row_first = (h(2, 2), h(6, 2), h(6, 4))
    column_first = (h(2, 2), h(2, 4), h(6, 4))
    assert _grid_path_cost(ctx, row_first, bare=False, per_mm=per_mm) == pytest.approx(
        _grid_path_cost(ctx, column_first, bare=False, per_mm=per_mm)
    )

    result = route_connection(board, _lookup, request, free_of_price)

    wire_ = _wire(result, "insulated-wire")
    lies_on = {hole for a, b in itertools.pairwise(wire_.path) for hole in holes_under_line(a, b)}
    assert pin not in lies_on, wire_.path


def test_a_wire_on_the_grid_does_not_lie_across_the_end_of_one_lying_across_its_own() -> None:
    """W lies across A, where the new wire starts, so W has to be stacked above it. W comes
    round and ends at (5, 7), straight down the new wire's way: lying across that would put
    the new wire above W as well -- a loop nobody can solder in either order. Priced at
    nothing, the straight column is taken and the two make a loop; the wire goes round."""
    lying = WireConductor(
        id="w-lying",
        path=(h(3, 4), h(7, 4), h(7, 7), h(5, 7)),
        kind="insulated-wire",
        side="bottom",
    )
    board = doc((comp("a", "A", h(5, 4)), comp("b", "B", h(5, 9))), (lying,))

    result = route_connection(board, _lookup, RouteRequest(from_=h(5, 4), to=h(5, 9)), GRID)

    new = _wire(result, "insulated-wire")
    lies_on = {hole for a, b in itertools.pairwise(new.path) for hole in holes_under_line(a, b)}
    assert h(5, 7) not in lies_on - {new.path[0], new.path[-1]}, new.path
    placed = WireConductor(id="w-new", path=new.path, kind=new.kind, side="bottom")
    assert stacking_loops(dataclasses.replace(board, conductors=(lying, placed))) == ()


def test_the_wires_that_must_lie_above_a_new_one_are_followed_through() -> None:
    """W1 lies across the new wire's end, so it is above; W2 lies across W1's end, so it is
    above W1 and therefore above the new wire too. Both their ends are loop holes."""
    w1 = WireConductor(id="w1", path=(h(3, 2), h(3, 6)), kind="insulated-wire", side="bottom")
    w2 = WireConductor(id="w2", path=(h(1, 6), h(5, 6)), kind="insulated-wire", side="bottom")
    far = WireConductor(id="w3", path=(h(8, 1), h(8, 9)), kind="insulated-wire", side="bottom")
    board = doc((), (w1, w2, far))

    holes = _loop_holes(board, h(3, 4), h(9, 4))

    assert holes == frozenset({(3, 2), (3, 6), (1, 6), (5, 6)})


def _busy_grid_boards() -> list[tuple[PerfDocument, HoleCoord, HoleCoord]]:
    """Boards where every term of a grid wire's price is in play: pins on the way, a wire
    already lying across it and along it, a wire's end, a loop to keep out of."""
    joints = doc(
        (
            comp("a", "A", h(2, 4)),
            comp("b", "B", h(8, 4)),
            *(comp(f"x{col}", f"X{col}", h(col, 4)) for col in (4, 5, 6)),
        )
    )
    lying = WireConductor(
        id="w-lying", path=(h(3, 4), h(7, 4), h(7, 7), h(5, 7)), kind="insulated-wire", side="bottom"
    )
    loop = doc((comp("a", "A", h(5, 4)), comp("b", "B", h(5, 9))), (lying,))
    along = WireConductor(id="w-along", path=(h(1, 4), h(9, 4)), kind="insulated-wire", side="bottom")
    crossing = WireConductor(id="w-cross", path=(h(5, 1), h(5, 9)), kind="bare-wire", side="bottom")
    covered = doc((comp("a", "A", h(2, 5)), comp("b", "B", h(8, 3))), (along, crossing))
    return [
        (joints, h(2, 4), h(8, 4)),
        (loop, h(5, 4), h(5, 9)),
        (covered, h(2, 5), h(8, 3)),
        (_board_with_a_wire_joint_on_the_direct_row(), h(2, 4), h(6, 4)),
    ]


def test_a_grid_paths_price_is_what_the_search_paid_for_it() -> None:
    """``_grid_path_cost`` prices a path the way ``_find_grid_wire_path`` does, term for term:
    re-laying a wire compares the two, and a price that disagreed with the search would move
    wires for nothing, or keep the worse one."""
    for board, a, b in _busy_grid_boards():
        request = RouteRequest(from_=a, to=b)
        result = route_connection(board, _lookup, request, GRID)
        ctx = _route_context(board, _lookup, request, GRID, _dead_hole_keys(board))
        for kind, fixed, per_mm in (
            ("bare-wire", DEFAULT_ROUTER_COSTS.bare_wire_fixed, DEFAULT_ROUTER_COSTS.bare_wire_per_mm),
            (
                "insulated-wire",
                DEFAULT_ROUTER_COSTS.insulated_wire_fixed,
                DEFAULT_ROUTER_COSTS.insulated_wire_per_mm,
            ),
        ):
            candidate = next((c for c in result.alternatives if c.strategy == kind), None)
            if candidate is None:
                continue
            (conductor,) = candidate.conductors
            priced = _grid_path_cost(
                ctx, conductor.path, bare=kind == "bare-wire", per_mm=per_mm
            )
            assert fixed + priced == pytest.approx(candidate.cost), (kind, conductor.path)


def test_a_path_the_search_could_not_lay_is_priced_as_impossible() -> None:
    """A bare wire across a foreign pin, and a path that is not square to the grid."""
    board = doc((comp("a", "A", h(2, 4)), comp("b", "B", h(8, 4)), comp("x", "X", h(5, 4))))
    request = RouteRequest(from_=h(2, 4), to=h(8, 4))
    ctx = _route_context(board, _lookup, request, GRID, _dead_hole_keys(board))
    per_mm = DEFAULT_ROUTER_COSTS.bare_wire_per_mm

    assert _grid_path_cost(ctx, (h(2, 4), h(8, 4)), bare=True, per_mm=per_mm) == math.inf
    assert _grid_path_cost(ctx, (h(2, 4), h(8, 6)), bare=False, per_mm=per_mm) == math.inf


def test_a_wire_is_laid_again_only_where_that_is_cheaper() -> None:
    """The path the search would lay itself is left where it is -- a tie never moves a wire
    -- and a dog-leg the direct row beats is laid again straight."""
    board = doc((comp("a", "A", h(2, 4)), comp("b", "B", h(8, 4))))
    request = RouteRequest(from_=h(2, 4), to=h(8, 4))
    straight = (h(2, 4), h(8, 4))
    dog_leg = (h(2, 4), h(2, 6), h(8, 6), h(8, 4))

    assert relay_grid_wire(board, _lookup, request, "insulated-wire", straight, GRID) is None
    relaid = relay_grid_wire(board, _lookup, request, "insulated-wire", dog_leg, GRID)
    assert relaid is not None
    assert relaid.conductors[0].path == straight


def test_a_bend_is_priced() -> None:
    """Two runs of equal length, one straight and one with a bend: the bend costs extra."""
    straight = route_connection(
        doc((comp("a", "A", h(2, 2)), comp("b", "B", h(8, 2)))),
        _lookup, RouteRequest(from_=h(2, 2), to=h(8, 2)), GRID,
    )
    bent = route_connection(
        doc((comp("a", "A", h(2, 2)), comp("b", "B", h(5, 5)))),
        _lookup, RouteRequest(from_=h(2, 2), to=h(5, 5)), GRID,
    )

    straight_cost = next(a.cost for a in straight.alternatives if a.strategy == "bare-wire")
    bent_cost = next(a.cost for a in bent.alternatives if a.strategy == "bare-wire")
    assert bent_cost == pytest.approx(straight_cost + DEFAULT_ROUTER_COSTS.wire_bend)


def test_a_wire_on_the_grid_does_not_lie_along_another_where_a_free_row_will_do() -> None:
    """Two wires stacked down one row are legal and hide each other from above. An insulated
    wire along row 4 is already there; the second takes the next row rather than its top."""
    lying = WireConductor(
        id="w-lying", path=(h(1, 4), h(9, 4)), kind="insulated-wire", side="bottom"
    )
    board = doc((comp("a", "A", h(2, 5)), comp("b", "B", h(8, 5))), (lying,))

    result = route_connection(board, _lookup, RouteRequest(from_=h(2, 5), to=h(8, 5)), GRID)

    wire = _wire(result, "insulated-wire")
    assert all(hole.row != 4 for hole in wire.path)


def test_a_top_jumper_stays_straight_on_the_grid() -> None:
    """A component-side link is a straight piece of wire between two holes by definition.
    Between two empty holes, because the router refuses a jumper ending under a part's body."""
    board = doc(())
    options = RouterOptions(wire_path="grid", allow_top_jumper=True)

    result = route_connection(board, _lookup, RouteRequest(from_=h(2, 2), to=h(8, 6)), options)

    assert _wire(result, "top-jumper").path == (h(2, 2), h(8, 6))


def test_the_wire_policy_offers_no_hop() -> None:
    """For a builder who would rather run one clean wire than solder up to a jumper."""
    wall = crossing_wire("t-wall", 6)
    board = doc((comp("c1", "A", h(2, 4)), comp("c2", "B", h(10, 4))), (wall,))

    result = route_connection(
        board,
        _FOOTPRINT_LOOKUP,
        RouteRequest(from_=h(2, 4), to=h(10, 4)),
        RouterOptions(crossing_policy="wire"),
    )

    assert "solder-trace-hopped" not in [a.strategy for a in result.alternatives]
    assert result.best is not None
    assert result.best.strategy == "insulated-wire"


def test_the_refuse_policy_uses_no_wire_at_all_and_says_so() -> None:
    """"I don't want wire on my board" has to be answerable. An unroutable connection is
    reported, never quietly made with wire the user declined."""
    wall = crossing_wire("t-wall", 6)
    board = doc((comp("c1", "A", h(2, 4)), comp("c2", "B", h(10, 4))), (wall,))

    result = route_connection(
        board,
        _FOOTPRINT_LOOKUP,
        RouteRequest(from_=h(2, 4), to=h(10, 4)),
        RouterOptions(crossing_policy="refuse"),
    )

    assert result.ok is False
    assert result.reason is not None
    assert "policy" in result.reason


def test_the_refuse_policy_still_routes_what_solder_can_reach() -> None:
    board = doc((comp("c1", "A", h(2, 4)), comp("c2", "B", h(6, 4))))

    result = route_connection(
        board,
        _FOOTPRINT_LOOKUP,
        RouteRequest(from_=h(2, 4), to=h(6, 4)),
        RouterOptions(crossing_policy="refuse"),
    )

    assert result.ok
    assert result.best is not None
    assert result.best.strategy == "solder-trace"


def test_a_hopped_route_does_not_itself_cross_anything() -> None:
    """The whole point. Every solder-trace run it lays must be clear of the obstacle, only the
    insulated jumpers may pass over it, and each trace must still be a legal adjacent chain.

    That last one is not decoration: an earlier version placed the hop one step too early, so
    the trace after it inherited the jump and came out with a hole missing from its chain -- a
    "solder trace" that solder could not actually follow.
    """
    wall = crossing_wire("t-wall", 6)
    board = doc((comp("c1", "A", h(2, 4)), comp("c2", "B", h(14, 4))), (wall,))
    result = route_connection(board, _FOOTPRINT_LOOKUP, RouteRequest(from_=h(2, 4), to=h(14, 4)))
    hopped = next(a for a in result.alternatives if a.strategy == "solder-trace-hopped")

    wall_segments = [(wall.path[i], wall.path[i + 1]) for i in range(len(wall.path) - 1)]
    for conductor in hopped.conductors:
        if conductor.kind == "insulated-wire":
            continue  # Insulation is what lets it cross.
        assert validate_orthogonal_chain(conductor.path).ok, (
            f"{conductor.kind} path is not an adjacent chain: {conductor.path}"
        )
        for i in range(len(conductor.path) - 1):
            a, b = conductor.path[i], conductor.path[i + 1]
            assert not any(segments_touch(a, b, s, e) for s, e in wall_segments), (
                f"{conductor.kind} run {a} -> {b} crosses the wall"
            )


# ---------------------------------------------------------------------------
# What the search asks twice
#
# Not a timing test -- a timing assertion is a flaky test wearing a useful hat. These
# pin the two properties the 33% came from, both of which are silent if they regress:
# the answers that cannot change during a search are computed once, and this module
# keys its own sets on tuples rather than on formatted strings.
# ---------------------------------------------------------------------------


def test_the_proximity_answer_is_worked_out_once_per_hole() -> None:
    """R5' priced into the search is the most expensive thing the router does: a million
    calls on a 100 x 60 board, for about two thousand distinct questions per route. The
    answer depends only on the hole, the endpoints and the net index, none of which move
    while a search runs."""
    from perfboard_studio.router import _has_foreign_neighbour, _RouteContext

    board = doc((comp("c1", "A", h(2, 2)), comp("c2", "B", h(8, 2))), ())
    asked: list[HoleCoord] = []

    def counting_net_at(hole: HoleCoord) -> str | None:
        asked.append(hole)
        return None

    ctx = _RouteContext(
        doc=board,
        occupancy=build_occupancy(board, _FOOTPRINT_LOOKUP),
        net_at=counting_net_at,
        opts=RouterOptions(),
        own_net_id=None,
    )

    first = _has_foreign_neighbour(ctx, h(5, 2), h(2, 2), h(8, 2))
    calls_after_first = len(asked)
    second = _has_foreign_neighbour(ctx, h(5, 2), h(2, 2), h(8, 2))

    assert second == first
    assert len(asked) == calls_after_first, "the second call asked the net index again"


def test_every_candidate_explanation_starts_with_a_capital() -> None:
    """These lines are read side by side -- ``candidates`` returns all of them at once and
    the 2D view lists them under one another. "Solder trace: ..." above "bare wire: ..."
    reads as two different kinds of sentence rather than two entries in one list.

    A route wide enough to produce every strategy at once, so the check is over what the
    router actually says rather than over one lucky candidate.
    """
    d = doc((comp("c1", "A", h(2, 2)), comp("c2", "B", h(6, 2))))
    result = route_connection(d, _lookup, RouteRequest(from_=h(2, 2), to=h(6, 2)))

    assert result.best is not None
    candidates = (result.best, *result.alternatives)
    for candidate in candidates:
        first = candidate.explanation[0]
        assert first.isupper(), f"{candidate.strategy}: {candidate.explanation}"
    # Every strategy the router can reach on this board, not just the winner: the
    # alternatives are what the UI offers as "use a wire instead", so they are read
    # alongside the one that won.
    assert {"solder-trace", "bare-wire", "insulated-wire"} <= {
        c.strategy for c in candidates
    }

    # And the fourth, which only appears with lead bends turned on and a pin to bend.
    bent = route_connection(
        d,
        _lookup,
        RouteRequest(from_=h(2, 2), to=h(3, 2), from_pin=("c1", "1")),
        RouterOptions(allow_lead_bend=True),
    )
    assert bent.best is not None
    bends = [
        c
        for c in (bent.best, *bent.alternatives)
        if c.strategy == "lead-bend"
    ]
    assert bends
    assert bends[0].explanation.startswith("Lead bend: ")


def test_this_module_keys_its_own_sets_on_coordinates_not_strings() -> None:
    """15.8 million ``f"{col},{row}"`` calls on one board, more than the A* loop itself
    cost. ``geometry.hole_key`` stays the one encoding for everything that crosses a
    module boundary -- occupancy, connectivity, DRC, all of which have golden output --
    and this module, whose sets never leave it, uses a plain tuple."""
    from perfboard_studio.router import _key

    assert _key(h(37, 12)) == (37, 12)
    source = (
        Path(__file__).resolve().parents[1] / "src" / "perfboard_studio" / "router.py"
    ).read_text(encoding="utf-8")
    # The CALL, not the word: the comments in there discuss hole_key at some length, and
    # a test that failed on a mention would be a test people delete.
    assert "hole_key(" not in source, "router.py is building hole-key strings again"


# ---------------------------------------------------------------------------
# Holes nothing can be soldered into
# ---------------------------------------------------------------------------
#
# A finger is solid copper with no bore, and a mounting bore has taken the pad. DRC calls a
# run on either an ERROR -- physical impossibility rather than likely failure -- so a router
# that lays one is a router producing what the checker rejects. It did, and it showed the
# moment the shipped examples were moved onto the boards suppliers actually sell.


def _stock_document():
    """A 6 x 8 cm double-sided board with its corner screws and its strips laid ON the
    outermost holes. The stock boards' strips stand outside the grid and replace no hole,
    so the holes nothing can be soldered into are put back here on purpose: they are what
    these tests are about, and any board with a strip on its holes has them."""
    from perfboard_studio.boardfamily import (
        STANDARD_PRESETS,
        board_from_preset,
        preset_edge_connectors,
        preset_mounting_holes,
    )

    preset = next(p for p in STANDARD_PRESETS if p.name == "6 x 8 cm" and not p.single_sided)
    board = board_from_preset(preset, DEFAULT_BOARD)
    base = create_empty_document(_META, board)
    return dataclasses.replace(
        base,
        edge_connectors=tuple(
            dataclasses.replace(c, outside=False, finger_length=None, shape="rounded")
            for c in preset_edge_connectors(preset, board)
        ),
        mounting_holes=preset_mounting_holes(preset, board),
    )


def _dead_keys(document) -> frozenset[str]:
    from perfboard_studio.geometry import unusable_holes

    return unusable_holes(document)


def test_a_stock_board_has_holes_nothing_can_be_soldered_into() -> None:
    """The fact itself, before anything acts on it."""
    assert _dead_keys(_stock_document())


def test_an_endpoint_with_no_pad_is_refused_rather_than_routed_to() -> None:
    """There is nothing to route TO. The answer is to move the part, which is placement,
    so the router says so instead of searching for a path that cannot end."""
    document = _stock_document()
    dead = sorted(_dead_keys(document))[0]
    col, _, row = dead.partition(",")

    result = route_connection(
        document, _lookup, RouteRequest(from_=h(int(col), int(row)), to=h(8, 10))
    )

    assert not result.ok
    assert "no pad" in (result.reason or "")


def test_a_trace_is_not_run_through_a_finger() -> None:
    """The search itself has to treat them as walls: refusing the endpoints is not enough,
    because a solder trace is soldered down at every pad it crosses."""
    document = _stock_document()
    dead = _dead_keys(document)
    # The strips run down the short edges, the left and right of a landscape board; the
    # path runs beside the left one, where a detour along the strip would be shortest.
    strip_col = min(int(key.split(",")[0]) for key in dead)

    result = route_connection(
        document, _lookup, RouteRequest(from_=h(strip_col + 1, 6), to=h(strip_col + 3, 6))
    )
    assert result.ok, result.reason

    for candidate in result.alternatives:
        for conductor in candidate.conductors:
            for at in conductor.path:
                assert f"{at.col},{at.row}" not in dead, (
                    f"{candidate.strategy} was routed through a finger at {at}"
                )


# ---------------------------------------------------------------------------
# A bend in a solder trace has a price
# ---------------------------------------------------------------------------


def _one_hole_steps(path: tuple[HoleCoord, ...]) -> int:
    """Runs of a single hole between two bends: the treads of a staircase."""
    runs: list[list[Any]] = []
    for a, b in itertools.pairwise(path):
        heading = (b.col - a.col, b.row - a.row)
        if runs and runs[-1][0] == heading:
            runs[-1][1] += 1
        else:
            runs.append([heading, 1])
    return sum(1 for run in runs[1:-1] if run[1] == 1)


def test_a_priced_bend_takes_the_staircases_out_of_a_solder_first_board() -> None:
    """Around obstacles and risky pads many paths cost the same length, and a search that
    charges only length took whichever its tie-breaking found first -- on the NE555 routed
    solder-first, twenty one-hole steps of staircase. Charged a bend, two are left."""
    from perfboard_studio.autoroute import AutorouteOptions, plan_autoroute
    from perfboard_studio.persist import deserialize_document
    from perfboard_studio.router import options_for_style

    board = dataclasses.replace(
        deserialize_document((GOLDEN_DIR / "ne555.perf").read_text(encoding="utf-8")).document,
        conductors=(),
    )
    lookup = footprint_lookup()
    solder = options_for_style("solder")
    free = dataclasses.replace(
        solder, costs=dataclasses.replace(solder.costs, trace_bend=0, insulated_hop_fixed=10)
    )

    def staircase(options: RouterOptions) -> int:
        plan = plan_autoroute(board, lookup, AutorouteOptions(router=options))
        assert plan.summary.links_unrouted == 0
        return sum(
            _one_hole_steps(c.path) for c in plan.conductors if c.kind.startswith("solder")
        )

    assert staircase(free) >= 10, "the fixture no longer shows the staircases"
    assert staircase(solder) <= 2


def test_bends_cost_nothing_where_the_golden_routes_were_made() -> None:
    """The balanced table is what every golden route records, and the original search is
    what reproduces them: the price lives in the two styles that lay long traces."""
    from perfboard_studio.router import options_for_style

    assert DEFAULT_ROUTER_COSTS.trace_bend == 0
    assert options_for_style("balanced").costs.trace_bend == 0
    assert options_for_style("wire").costs.trace_bend == 0
    assert options_for_style("solder").costs.trace_bend > 0
    assert options_for_style("lead-bend").costs.trace_bend > 0


def test_a_builder_bending_legs_is_given_solder_before_wire() -> None:
    """The style always said "then solder, then wire" and ranked the two alike, leaving it
    to the cost table -- which a winding trace with a hop in it could lose to a bare wire."""
    from perfboard_studio.router import _preference_rank

    ranks = {
        strategy: _preference_rank(strategy, "lead-bend")
        for strategy in ("lead-bend", "solder-trace", "solder-trace-hopped", "bare-wire",
                         "insulated-wire", "top-jumper")
    }
    assert ranks["lead-bend"] < ranks["solder-trace"] == ranks["solder-trace-hopped"]
    assert ranks["solder-trace"] < ranks["bare-wire"] == ranks["insulated-wire"] == ranks["top-jumper"]
    # And the other two commitments are what they were: theirs first, everything else after.
    assert _preference_rank("bare-wire", "solder") == _preference_rank("lead-bend", "solder") == 1
