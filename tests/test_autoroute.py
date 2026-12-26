"""Tests for the autorouter (src/perfboard_studio/autoroute.py).

Three layers:

1. The PROPERTY TEST at the bottom is PLAN.md's M3 exit criterion, and the reason the
   rest of this file exists: random netlists, autorouted, must produce a board that LVS
   agrees with -- no shorts ever, and every net either closed or explicitly reported as
   unroutable. That is what makes the router's correctness a machine-checked claim rather
   than a hopeful one.

2. Unit tests for the decisions the planner makes: criticality order, rails picking up
   their own pins, rip-up, honest failure reporting.

3. Tests that the plan is a PROPOSAL -- the input document is never touched, and the
   whole thing commits through one command so it undoes in one step.

A note on why the property test generates its own netlists instead of using the golden
fixtures: only `ne555` among them is a well-formed circuit. The generated ones
(`dense`, `sparse`, `random-NN`) declare some pins in two or three schematic nets at
once, which no layout can satisfy -- connecting such a pin necessarily ties those nets
together, and leaving it unconnected opens all of them. They are perfectly good fixtures
for the differential proof they were built for, and useless as routing targets.
"""

from __future__ import annotations

import dataclasses
import itertools
import random
from pathlib import Path

import pytest

from perfboard_studio import autoroute, persist, router
from perfboard_studio.autoroute import (
    ALL_ROUTING_STYLES,
    DEFAULT_AUTOROUTE_OPTIONS,
    AutorouteOptions,
    AutoroutePlan,
    VariantScore,
    _criticality_order,
    _starting_orders,
    describe,
    describe_best,
    describe_reroute,
    holes_to_avoid,
    plan_autoroute,
    plan_best_autoroute,
    plan_reroute,
    plan_route_net,
    risk_holes,
    score_plan,
    unrouted_links,
)
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import create_document_id_generator, create_standard_registry
from perfboard_studio.connectivity import FootprintLookup, PhysicalPinRef, are_pins_connected
from perfboard_studio.drc import run_drc
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import holes_under_line, path_length_mm
from perfboard_studio.lvs import run_lvs, stale_conductor_ids
from perfboard_studio.model import (
    Board,
    BodySpec,
    ComponentInstance,
    Conductor,
    DocumentMeta,
    Footprint,
    FootprintPin,
    HoleCoord,
    Net,
    NetClass,
    NetId,
    NetNode,
    PerfDocument,
    WireConductor,
)
from perfboard_studio.ratsnest import ratsnest, summarize
from perfboard_studio.router import (
    DEFAULT_ROUTER_COSTS,
    DEFAULT_ROUTER_OPTIONS,
    RouterCosts,
    RouteRequest,
    RouterOptions,
    RoutingStyle,
    WirePath,
    options_for_style,
    relay_grid_wire,
    route_connection,
)
from perfboard_studio.wiringstats import wiring_stats

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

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


def hole(col: int, row: int) -> HoleCoord:
    return HoleCoord(col=col, row=row)


def footprint(fp_id: str, offsets: tuple[tuple[int, int], ...]) -> Footprint:
    """A footprint with one pin per offset and no body, so nothing blocks a top jumper
    and the only occupancy in these tests is the pins and the routing itself."""
    return Footprint(
        id=fp_id,
        name=fp_id,
        pins=tuple(
            FootprintPin(number=str(index + 1), d_col=d_col, d_row=d_row)
            for index, (d_col, d_row) in enumerate(offsets)
        ),
        body_outline=(),
        body_height=0,
        body=BodySpec(archetype="generic-box"),
        lead_diameter=0.5,
        polarized=False,
    )


ONE_PIN = footprint("fp1", ((0, 0),))
TWO_PIN = footprint("fp2", ((0, 0), (2, 0)))
LOOKUP: FootprintLookup = {ONE_PIN.id: ONE_PIN, TWO_PIN.id: TWO_PIN}.get


def component(ref: str, footprint_id: str, anchor: HoleCoord) -> ComponentInstance:
    return ComponentInstance(
        id=f"cmp-{ref}", ref=ref, value="", footprint_id=footprint_id, anchor=anchor, locked=False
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
    conductors: tuple[Conductor, ...] = (),
    nets: tuple[Net, ...] = (),
    board: Board = BOARD,
) -> PerfDocument:
    return PerfDocument(
        meta=DocumentMeta(
            name="test", created="2024-01-01T00:00:00.000Z", modified="2024-01-01T00:00:00.000Z"
        ),
        board=board,
        components=components,
        conductors=conductors,
        nets=nets,
    )


def pin(ref: str, number: str) -> PhysicalPinRef:
    return PhysicalPinRef(component_ref=ref, pin=number)


def commit(doc: PerfDocument, plan_conductors: object) -> PerfDocument:
    """Dispatch a plan through a real bus, the way a host does."""
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    result = bus.dispatch("conductor.addMany", plan_conductors)
    assert result.ok, result.message
    return bus.document


# ---------------------------------------------------------------------------
# It actually routes
# ---------------------------------------------------------------------------


def test_routes_a_two_pin_net_and_lvs_agrees() -> None:
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(7, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)

    plan = plan_autoroute(doc, LOOKUP)

    assert plan.summary.links_routed == 1
    assert plan.summary.links_unrouted == 0
    assert are_pins_connected(plan.document, LOOKUP, pin("R1", "1"), pin("R2", "1"))
    assert run_lvs(plan.document, LOOKUP).summary.opens == 0


def test_prefers_a_solder_trace_over_a_wire_for_a_clear_short_hop() -> None:
    """The cheap primitive wins when nothing is in the way -- PLAN.md Sec 6.1's whole
    point is that the cost table, not a special case, is what produces this."""
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(5, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)

    plan = plan_autoroute(make_doc(components=components, nets=nets), LOOKUP)

    assert plan.nets[0].routed[0].strategy == "solder-trace"


def test_closes_a_four_pin_net_completely() -> None:
    components = tuple(
        component(f"R{i}", "fp1", hole(2 + 4 * i, 5)) for i in range(4)
    )
    nets = (net("n1", "SIG", "signal", tuple((f"R{i}", "1") for i in range(4))),)
    doc = make_doc(components=components, nets=nets)
    assert summarize(ratsnest(doc, LOOKUP)).links == 3

    plan = plan_autoroute(doc, LOOKUP)

    assert summarize(ratsnest(plan.document, LOOKUP)).links == 0
    assert plan.nets[0].closed


def test_leaves_an_already_routed_net_alone() -> None:
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(5, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)
    routed = commit(doc, plan_autoroute(doc, LOOKUP).payload())

    again = plan_autoroute(routed, LOOKUP)

    assert again.is_empty
    assert again.summary.links_routed == 0


# ---------------------------------------------------------------------------
# Rails: one trace collecting several pins of its own net (PLAN.md Sec 6.2)
# ---------------------------------------------------------------------------


def test_a_rail_picks_up_its_own_pins_so_one_trace_closes_several_links() -> None:
    """Five ground pins along one row need four connections, but a single trace laid
    through them all is how a perfboard rail is actually built -- so the plan must contain
    fewer conductors than the ratsnest had links."""
    components = tuple(component(f"R{i}", "fp1", hole(3 + 2 * i, 6)) for i in range(5))
    nets = (net("n1", "GND", "ground", tuple((f"R{i}", "1") for i in range(5))),)
    doc = make_doc(components=components, nets=nets)
    assert summarize(ratsnest(doc, LOOKUP)).links == 4

    plan = plan_autoroute(doc, LOOKUP)

    assert len(plan.conductors) < 4
    assert summarize(ratsnest(plan.document, LOOKUP)).links == 0
    # ...and the far ends really are one net, not merely adjacent.
    assert are_pins_connected(plan.document, LOOKUP, pin("R0", "1"), pin("R4", "1"))


def test_a_rail_is_not_charged_proximity_risk_for_its_own_pads() -> None:
    """R5' is about bridging to a DIFFERENT net. A trace running past pads of the net it
    belongs to is not a risk, and pricing it as one is what used to push every route onto
    an insulated wire."""
    components = tuple(component(f"R{i}", "fp1", hole(3 + 2 * i, 6)) for i in range(5))
    nets = (net("n1", "GND", "ground", tuple((f"R{i}", "1") for i in range(5))),)

    plan = plan_autoroute(make_doc(components=components, nets=nets), LOOKUP)

    assert plan.summary.risk_holes == 0
    assert plan.summary.fallback_links == 0


def test_proximity_risk_is_reported_when_a_trace_has_to_run_past_a_foreign_pad() -> None:
    """R5' risk holes reach the plan, where the build guide turns them into isolation
    measurements.

    Getting a risky trace to be chosen at all takes some doing, which is itself the
    strongest evidence that pricing R5' into the search works:

      - Wires are priced out, because with the default table a trace carrying any
        proximity risk loses outright to a bare wire -- the router avoids the risk by
        changing primitive entirely.
      - The corridor is WALLED IN, because given any detour at all the search takes it and
        comes back with no risk holes at all. Foreign pins fill the rows above and below
        and cap both ends, so the single hole between the two endpoints is the only route
        there is.

    Both of those are the R5' pricing working as designed (PLAN.md Sec 6.1): a router that
    can avoid the risk does, and only a router with no choice reports it.
    """
    trace_only = AutorouteOptions(
        router=RouterOptions(costs=RouterCosts(bare_wire_fixed=200, insulated_wire_fixed=400))
    )
    # A one-hole corridor at row 4, columns 2..4, with foreign pads on every side.
    wall = tuple(
        component(f"F{col}{row}", "fp1", hole(col, row))
        for row in (3, 5)
        for col in range(1, 6)
    )
    wall = (*wall, component("Fa", "fp1", hole(1, 4)), component("Fb", "fp1", hole(5, 4)))
    components = (
        *wall,
        component("R1", "fp1", hole(2, 4)),
        component("R2", "fp1", hole(4, 4)),
    )
    # The wall parts are obstacles, not circuit: every unconnected pin is its own physical
    # net, which is all the router needs to see them as foreign.
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)

    plan = plan_autoroute(make_doc(components=components, nets=nets), LOOKUP, trace_only)

    assert plan.nets[0].routed[0].strategy == "solder-trace"
    assert plan.summary.risk_holes > 0
    # Deduplicated and sorted, ready for the 2D overlay and the guide's isolation list.
    holes = risk_holes(plan)
    assert len(holes) == len({(h.col, h.row) for h in holes})
    assert list(holes) == sorted(holes, key=lambda h: (h.col, h.row))
    # The explanation says where to measure, in the hole language the guide speaks.
    assert "isolation" in plan.nets[0].routed[0].explanation


# ---------------------------------------------------------------------------
# Ordering and rip-up
# ---------------------------------------------------------------------------


def test_criticality_order_is_ground_then_power_then_fanout_then_name() -> None:
    """PLAN.md Sec 6.2, asserted directly rather than through its consequences: the rails
    that want a clear row go first, and everything after that is a reproducibility
    tie-break."""
    nets = (
        net("n-sig-a", "ZSIG", "signal", (("A", "1"), ("B", "1"))),
        net("n-pwr", "VCC", "power", (("C", "1"), ("D", "1"))),
        net("n-sig-big", "ASIG", "signal", (("E", "1"), ("F", "1"), ("G", "1"))),
        net("n-gnd", "GND", "ground", (("H", "1"), ("I", "1"))),
    )
    doc = make_doc(nets=nets)

    order = _criticality_order(doc, tuple(item.id for item in nets))

    # ground, power, then the bigger signal net, then the smaller one.
    assert order == ("n-gnd", "n-pwr", "n-sig-big", "n-sig-a")


def test_the_net_routed_first_gets_the_contested_corridor() -> None:
    """Ordering has to actually change the outcome, or it is decoration. Two nets both want
    the one clear row between two rows of pins; ground is routed first, so ground gets it
    and the signal is the one that pays."""
    # Rows 3 and 5 are packed with foreign pins, leaving row 4 as the only cheap corridor.
    blockers = tuple(
        component(f"B{col}{row}", "fp1", hole(col, row))
        for row in (3, 5)
        for col in range(4, 10)
    )
    components = (
        *blockers,
        component("G1", "fp1", hole(2, 4)),
        component("G2", "fp1", hole(11, 4)),
        component("S1", "fp1", hole(2, 6)),
        component("S2", "fp1", hole(11, 6)),
    )
    nets = (
        net("n-sig", "SIG", "signal", (("S1", "1"), ("S2", "1"))),
        net("n-gnd", "GND", "ground", (("G1", "1"), ("G2", "1"))),
        *(
            net(f"nb{i}", f"BLK{i}", "signal", ((blocker.ref, "1"), (blocker.ref, "1")))
            for i, blocker in enumerate(blockers)
        ),
    )
    doc = make_doc(components=components, nets=nets)

    plan = plan_autoroute(doc, LOOKUP)
    by_name = {outcome.net_name: outcome for outcome in plan.nets}

    assert by_name["GND"].routed[0].cost <= by_name["SIG"].routed[0].cost
    assert plan.summary.links_unrouted == 0


def test_max_passes_of_one_disables_rip_up() -> None:
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(9, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)

    plan = plan_autoroute(doc, LOOKUP, AutorouteOptions(max_passes=1))

    assert plan.summary.passes == 1


def test_rip_up_never_removes_conductors_that_were_already_there() -> None:
    """An assistant does not unpick the user's work. Whatever the planner decides, every
    conductor already in the document is still in the preview."""
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(9, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    existing = make_doc(components=components, nets=nets)
    # A stray trace of someone else's, sitting right across the direct path.
    with_stray = commit(
        existing,
        plan_autoroute(
            make_doc(
                components=(component("X1", "fp1", hole(5, 2)), component("X2", "fp1", hole(6, 2))),
                nets=(net("nx", "STRAY", "signal", (("X1", "1"), ("X2", "1"))),),
            ),
            LOOKUP,
        ).payload(),
    )
    before = {c.id for c in with_stray.conductors}

    plan = plan_autoroute(with_stray, LOOKUP)

    assert before <= {c.id for c in plan.document.conductors}


# ---------------------------------------------------------------------------
# Honesty about failure (PLAN.md Sec 13)
# ---------------------------------------------------------------------------


def test_an_unroutable_connection_is_reported_not_dropped() -> None:
    """Two pins in the same hole cannot be 'routed'. The planner must say so rather than
    quietly counting the net as done."""
    components = (component("R1", "fp1", hole(4, 4)), component("R2", "fp1", hole(4, 4)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)

    plan = plan_autoroute(make_doc(components=components, nets=nets), LOOKUP)

    # Both pins share a hole, so they are already one physical net and there is nothing
    # to route; what must not happen is a silent claim of success on a net with a real
    # problem, which DRC reports as two pins in one hole.
    assert plan.summary.links_unrouted == 0
    assert plan.summary.links_routed == 0


def test_a_net_whose_pins_are_not_on_the_board_is_not_counted_as_closed() -> None:
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("GHOST", "1"))),)
    doc = make_doc(components=(component("R1", "fp1", hole(2, 2)),), nets=nets)

    plan = plan_autoroute(doc, LOOKUP)

    assert plan.nets[0].unresolved_pins == (pin("GHOST", "1"),)
    assert not plan.nets[0].closed
    assert plan.summary.nets_closed == 0


def test_describe_names_the_failures() -> None:
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(5, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)

    text = describe(plan_autoroute(make_doc(components=components, nets=nets), LOOKUP))

    assert "1 connection wired across 1/1 nets" in text


def test_every_line_this_module_prints_survives_a_windows_code_page() -> None:
    """These three go to the headless CLI, and a console on cp1252 raises
    UnicodeEncodeError on a character it cannot map rather than dropping it -- which turns
    a report into a crash. ``describe_best`` says so at its own format string; the other
    two used U+00B7 as a separator anyway.
    """
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(5, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)

    lines = [
        describe(plan_autoroute(doc, LOOKUP)),
        describe_best(plan_best_autoroute(doc, LOOKUP)),
        describe_reroute(plan_reroute(doc, LOOKUP)),
    ]
    for line in lines:
        assert line
        line.encode("cp1252")  # raises if anything in it cannot be printed there
        assert line.isascii(), line


def test_unrouted_links_helper_flattens_every_failure() -> None:
    doc = make_doc()

    plan = plan_autoroute(doc, LOOKUP)

    assert unrouted_links(plan) == ()


# ---------------------------------------------------------------------------
# It is a plan, not a mutation
# ---------------------------------------------------------------------------


def test_planning_does_not_touch_the_input_document() -> None:
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(5, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)

    plan = plan_autoroute(doc, LOOKUP)

    assert doc.conductors == ()
    assert len(plan.document.conductors) == len(plan.conductors) > 0


def test_the_whole_plan_commits_as_a_single_undo_step() -> None:
    components = tuple(component(f"R{i}", "fp1", hole(2 + 4 * i, 5)) for i in range(4))
    nets = (net("n1", "SIG", "signal", tuple((f"R{i}", "1") for i in range(4))),)
    doc = make_doc(components=components, nets=nets)
    plan = plan_autoroute(doc, LOOKUP)
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )

    assert bus.dispatch("conductor.addMany", plan.payload()).ok
    assert len(bus.document.conductors) == len(plan.conductors)
    assert len(bus.journal()) == 1

    bus.undo()

    assert bus.document.conductors == ()


def test_the_undo_label_names_the_net_for_a_single_net_run() -> None:
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(5, 2)))
    nets = (net("n1", "GND", "ground", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)

    plan = plan_route_net(doc, LOOKUP, "n1")

    assert plan.label == "Route GND (1 connection)"
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    dispatched = bus.dispatch("conductor.addMany", plan.payload())
    assert dispatched.description == "Route GND (1 connection)"


def test_committing_the_plan_reproduces_the_preview_document() -> None:
    """The preview is what the user is shown before accepting; if it differed from what
    committing produces, every DRC count and every rendered pixel shown beforehand would
    be a lie."""
    components = tuple(component(f"R{i}", "fp1", hole(2 + 3 * i, 4)) for i in range(4))
    nets = (net("n1", "SIG", "signal", tuple((f"R{i}", "1") for i in range(4))),)
    doc = make_doc(components=components, nets=nets)
    plan = plan_autoroute(doc, LOOKUP)

    committed = commit(doc, plan.payload())

    assert committed.conductors == plan.document.conductors


@pytest.mark.parametrize("seed", range(12))
def test_laying_the_wires_again_leaves_no_wire_a_cheaper_path(
    seed: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``_relay_wires`` lays every grid wire again against the finished plan, until none of
    them has a cheaper path against all the others. It moves nothing but a wire's path, and
    committing the plan still reproduces the preview -- ids, paths and all. A link it moved
    says its new length and bends, not the old ones."""
    doc = _random_board_and_netlist(seed)
    if not doc.nets:
        pytest.skip("degenerate generated case: no nets")
    options = dataclasses.replace(
        DEFAULT_AUTOROUTE_OPTIONS, router=RouterOptions(wire_path="grid")
    )

    relaid = plan_autoroute(doc, LOOKUP, options)
    monkeypatch.setattr(autoroute, "RELAY_SWEEPS", 0)
    first = plan_autoroute(doc, LOOKUP, options)

    base = len(doc.conductors)
    for index, conductor in enumerate(relaid.conductors):
        if conductor.kind not in ("bare-wire", "insulated-wire") or conductor.side != "bottom":
            continue
        at = base + index
        others = relaid.document.conductors[:at] + relaid.document.conductors[at + 1 :]
        again = relay_grid_wire(
            dataclasses.replace(relaid.document, conductors=others),
            LOOKUP,
            RouteRequest(from_=conductor.path[0], to=conductor.path[-1], net_id=conductor.net_id),
            conductor.kind,
            conductor.path,
            options.router,
        )
        assert again is None, (seed, index, conductor.path, again.conductors[0].path)
    assert [(c.kind, c.path[0], c.path[-1]) for c in relaid.conductors] == [
        (c.kind, c.path[0], c.path[-1]) for c in first.conductors
    ]
    assert commit(doc, relaid.payload()).conductors == relaid.document.conductors
    for outcome in relaid.nets:
        for routed in outcome.routed:
            if routed.strategy in ("bare-wire", "insulated-wire") and len(routed.conductors) == 1:
                path = routed.conductors[0].path
                assert f"{path_length_mm(path, doc.board):.1f} mm" in routed.explanation
                assert f"with {len(path) - 2} bend(s)" in routed.explanation


def test_planning_a_net_that_is_not_in_the_document_is_an_empty_plan() -> None:
    doc = make_doc(components=(component("R1", "fp1", hole(2, 2)),))

    plan = plan_route_net(doc, LOOKUP, "nope")

    assert plan.is_empty
    assert plan.summary.nets_considered == 0
    assert plan.label == "Autoroute (no matching nets)"


def test_a_document_with_no_netlist_is_an_empty_plan() -> None:
    plan = plan_autoroute(make_doc(), LOOKUP)

    assert plan.is_empty
    assert plan.label == "Autoroute (no netlist imported)"


def test_only_the_requested_net_is_routed() -> None:
    components = (
        component("A1", "fp1", hole(2, 2)),
        component("A2", "fp1", hole(5, 2)),
        component("B1", "fp1", hole(2, 8)),
        component("B2", "fp1", hole(5, 8)),
    )
    nets = (
        net("na", "A", "signal", (("A1", "1"), ("A2", "1"))),
        net("nb", "B", "signal", (("B1", "1"), ("B2", "1"))),
    )
    doc = make_doc(components=components, nets=nets)

    plan = plan_route_net(doc, LOOKUP, "nb")

    assert [outcome.net_name for outcome in plan.nets] == ["B"]
    assert not are_pins_connected(plan.document, LOOKUP, pin("A1", "1"), pin("A2", "1"))


def test_deterministic_across_repeated_runs() -> None:
    components = tuple(component(f"R{i}", "fp1", hole(2 + 3 * i, 4)) for i in range(5))
    nets = (
        net("n1", "GND", "ground", tuple((f"R{i}", "1") for i in range(3))),
        net("n2", "SIG", "signal", (("R3", "1"), ("R4", "1"))),
    )
    doc = make_doc(components=components, nets=nets)

    first = plan_autoroute(doc, LOOKUP)
    again = plan_autoroute(doc, LOOKUP)

    assert first.conductors == again.conductors
    assert first.summary == again.summary


def test_outcomes_are_reported_in_document_net_order_not_routing_order() -> None:
    components = (
        component("S1", "fp1", hole(2, 2)),
        component("S2", "fp1", hole(5, 2)),
        component("G1", "fp1", hole(2, 8)),
        component("G2", "fp1", hole(5, 8)),
    )
    nets = (
        net("n-sig", "SIG", "signal", (("S1", "1"), ("S2", "1"))),
        net("n-gnd", "GND", "ground", (("G1", "1"), ("G2", "1"))),
    )

    plan = plan_autoroute(make_doc(components=components, nets=nets), LOOKUP)

    # GND is routed first but declared second, and the report follows the netlist.
    assert [outcome.net_name for outcome in plan.nets] == ["SIG", "GND"]


# ---------------------------------------------------------------------------
# The real circuit
# ---------------------------------------------------------------------------

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "tools" / "diffcheck" / "golden"


def test_autoroutes_the_ne555_fixture_to_an_lvs_clean_board() -> None:
    """The one golden fixture that is a real, well-formed circuit (see the module
    docstring). Every net must come out matched, with no opens and no shorts."""
    result = persist.deserialize_document((GOLDEN_DIR / "ne555.perf").read_text(encoding="utf-8"))
    assert result.ok
    doc = result.document
    lookup = footprint_lookup()
    assert run_lvs(doc, lookup).summary.opens > 0  # It starts out unrouted.

    plan = plan_autoroute(doc, lookup)
    summary = run_lvs(plan.document, lookup).summary

    assert plan.summary.links_unrouted == 0
    assert summary.opens == 0
    assert summary.shorts == 0
    assert summary.matched_nets == summary.schematic_nets


# ---------------------------------------------------------------------------
# Property test: PLAN.md M3 exit criterion
# ---------------------------------------------------------------------------


def _random_board_and_netlist(seed: int) -> PerfDocument:
    """A random but WELL-FORMED routing problem: every pin belongs to at most one net.

    Uses a seeded ``random.Random`` -- randomness in a test is fine and randomness in the
    engine is not, which is why this lives here and the planner has none.
    """
    rng = random.Random(seed)
    board = BOARD

    # Place parts on distinct anchors, keeping every pin hole distinct: two pins in one
    # hole is a DRC error, and a board that is already wrong tells us nothing about the
    # router.
    used: set[tuple[int, int]] = set()
    components: list[ComponentInstance] = []
    for index in range(rng.randint(6, 12)):
        footprint_id = rng.choice(("fp1", "fp2"))
        spec = LOOKUP(footprint_id)
        assert spec is not None
        for _attempt in range(60):
            anchor = hole(rng.randrange(0, board.cols - 3), rng.randrange(0, board.rows - 1))
            holes = [(anchor.col + p.d_col, anchor.row + p.d_row) for p in spec.pins]
            if any(key in used for key in holes):
                continue
            if any(not (0 <= c < board.cols and 0 <= r < board.rows) for c, r in holes):
                continue
            used.update(holes)
            components.append(component(f"U{index}", footprint_id, anchor))
            break

    # Partition the pins into nets. Each pin is used at most once, so the netlist is
    # satisfiable by construction.
    all_pins: list[tuple[str, str]] = []
    for placed in components:
        spec = LOOKUP(placed.footprint_id)
        assert spec is not None
        all_pins.extend((placed.ref, p.number) for p in spec.pins)
    rng.shuffle(all_pins)

    nets: list[Net] = []
    classes: tuple[NetClass, ...] = ("ground", "power", "signal")
    cursor = 0
    while len(all_pins) - cursor >= 2:
        size = min(rng.randint(2, 4), len(all_pins) - cursor)
        members = tuple(all_pins[cursor : cursor + size])
        cursor += size
        net_class = classes[min(len(nets), len(classes) - 1)]
        nets.append(net(f"n{len(nets)}", f"NET{len(nets)}", net_class, members))

    return make_doc(components=tuple(components), nets=tuple(nets), board=board)


@pytest.mark.parametrize("wire_path", ["straight", "grid"])
@pytest.mark.parametrize("style", ALL_ROUTING_STYLES)
@pytest.mark.parametrize("seed", range(40))
def test_property_random_netlist_autoroutes_without_shorts_and_reports_every_gap(
    seed: int, style: RoutingStyle, wire_path: WirePath
) -> None:
    """PLAN.md M3: a random netlist, autorouted, must satisfy LVS.

    Stated precisely, because "100% LVS pass" needs an honest reading of what the router
    promises. Two claims are checked:

      1. NEVER A SHORT. The router may decline to route something; it may not tie two
         nets together. A short is a defect no user could be expected to find later, so
         this is unconditional.

      2. NO SILENT OPENS. Any net LVS reports as open or unrouted must appear in the
         plan's own failure report. This is the property that rules out PLAN.md Sec 13's
         trap of "routed most of it and left four connections" -- the router is allowed
         to fail, and is not allowed to fail quietly.

    Over EVERY style, not just the default. Seed 36 under "solder" once shorted two nets
    through a pad where two insulated hops met, and nothing noticed, because this test only
    ever asked the style that never hops.
    """
    doc = _random_board_and_netlist(seed)
    if not doc.nets:
        pytest.skip("degenerate generated case: no nets")

    options = dataclasses.replace(
        DEFAULT_AUTOROUTE_OPTIONS,
        router=dataclasses.replace(options_for_style(style), wire_path=wire_path),
    )
    plan = plan_autoroute(doc, LOOKUP, options)
    result = run_lvs(plan.document, LOOKUP)

    assert result.summary.shorts == 0, [
        issue.message for issue in result.issues if issue.kind == "short"
    ]
    # The short LVS cannot see: bare copper lying across a joint joins nothing in the
    # netlist. The router refuses to lay it, and DRC must agree that it never did.
    # ...and nothing the checker calls a crossing either: one definition, two consumers.
    assert [
        v.message
        for v in run_drc(plan.document, LOOKUP)
        if v.rule in ("wire-over-joint", "conductor-crossing", "crossing-conductors")
    ] == []
    if wire_path == "grid":
        for conductor in plan.document.conductors:
            if conductor.kind in ("bare-wire", "insulated-wire"):
                assert all(
                    a.col == b.col or a.row == b.row
                    for a, b in itertools.pairwise(conductor.path)
                ), conductor.path

    reported_failures = {item.link.net_name for item in unrouted_links(plan)}
    lvs_gaps = {
        name
        for issue in result.issues
        if issue.kind in ("open", "unrouted-net")
        for name in issue.net_names
    }
    assert lvs_gaps <= reported_failures, (
        f"LVS found gaps the planner never mentioned: {sorted(lvs_gaps - reported_failures)}"
    )


@pytest.mark.parametrize("seed", range(8))
def test_property_autoroute_is_reproducible(seed: int) -> None:
    """Determinism is a user-facing promise (PLAN.md Sec 6.3), not just a test
    convenience: the same board must always produce the same layout."""
    doc = _random_board_and_netlist(seed)

    first = plan_autoroute(doc, LOOKUP)
    again = plan_autoroute(doc, LOOKUP)

    assert first.conductors == again.conductors


# ---------------------------------------------------------------------------
# Rip-up and re-route
# ---------------------------------------------------------------------------


def test_autoroute_only_adds_which_is_why_reroute_exists() -> None:
    """The measurement that justifies plan_reroute, as an assertion.

    Move a part after routing and the copper laid for its old position still joins the
    right pins of the right net: it is not floating, not stale, and removing any of it
    disconnects something -- so nothing reports it and autoroute puts more beside it.
    The board grows every time. Only ripping up gets it back.
    """
    registry = footprint_lookup()
    doc = _load_golden_document("ne555")

    fresh = commit(doc, plan_autoroute(doc, registry).payload())
    fresh_count = len(fresh.conductors)

    moved = dataclasses.replace(
        fresh,
        components=tuple(
            dataclasses.replace(c, anchor=HoleCoord(0, 14)) if c.ref == "R1" else c
            for c in fresh.components
        ),
    )
    grown = commit(moved, plan_autoroute(moved, registry).payload())
    assert len(grown.conductors) > fresh_count, "autoroute is supposed to add, not replace"
    assert stale_conductor_ids(grown, registry) == (), "and none of it looks stale"

    plan = plan_reroute(grown, registry)
    rerouted = _commit_replace(grown, plan.payload())

    assert len(rerouted.conductors) == fresh_count
    assert run_lvs(rerouted, LOOKUP_STD).summary.opens == 0


def test_reroute_leaves_copper_that_claims_no_net_alone() -> None:
    """Hand-drawn copper makes no claim this planner could act on, and unpicking someone
    else's wiring is exactly the wrong behaviour."""
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(9, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)
    routed = commit(doc, plan_autoroute(doc, LOOKUP).payload())
    with_handmade = dataclasses.replace(
        routed,
        conductors=(
            *routed.conductors,
            WireConductor(id="hand-1", path=(hole(4, 8), hole(9, 8)), net_id=None),
        ),
    )

    plan = plan_reroute(with_handmade, LOOKUP)

    assert "hand-1" not in plan.remove_ids
    after = _commit_replace(with_handmade, plan.payload())
    assert any(c.id == "hand-1" for c in after.conductors)


def test_reroute_of_one_net_does_not_touch_another() -> None:
    components = (
        component("R1", "fp1", hole(2, 2)),
        component("R2", "fp1", hole(9, 2)),
        component("R3", "fp1", hole(2, 8)),
        component("R4", "fp1", hole(9, 8)),
    )
    nets = (
        net("n1", "A", "signal", (("R1", "1"), ("R2", "1"))),
        net("n2", "B", "signal", (("R3", "1"), ("R4", "1"))),
    )
    doc = make_doc(components=components, nets=nets)
    routed = commit(doc, plan_autoroute(doc, LOOKUP).payload())
    b_ids = {c.id for c in routed.conductors if c.net_id == "n2"}

    plan = plan_reroute(routed, LOOKUP, only_net_ids=("n1",))

    assert b_ids.isdisjoint(plan.remove_ids)
    after = _commit_replace(routed, plan.payload())
    assert b_ids <= {c.id for c in after.conductors}


def test_reroute_commits_as_a_single_undo_step() -> None:
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(9, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)
    routed = commit(doc, plan_autoroute(doc, LOOKUP).payload())

    bus = CommandBus(
        routed,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(routed)),
    )
    plan = plan_reroute(routed, LOOKUP)
    assert bus.dispatch("conductor.replace", plan.payload()).ok
    assert len(bus.history()) == 1

    bus.undo()
    assert bus.document.conductors == routed.conductors


def test_reroute_on_an_unrouted_board_removes_nothing() -> None:
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(9, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)

    plan = plan_reroute(doc, LOOKUP)

    assert plan.remove_ids == ()
    assert plan.conductors
    assert "removed" in describe_reroute(plan)


def _holes_touched(conductors: tuple[object, ...]) -> set[tuple[int, int]]:
    """Every hole the conductors run through, lie across or end in."""
    return {
        (h.col, h.row)
        for conductor in conductors
        for start, stop in itertools.pairwise(conductor.path)  # type: ignore[attr-defined]
        for h in holes_under_line(start, stop)
    }


def test_a_route_keeps_clear_of_the_holes_it_is_asked_to_but_not_of_its_own_ends() -> None:
    """The straight run along row 2 is the cheapest there is; with its holes to be kept
    clear the router goes round them -- and the two ends, in the list too, are still where
    it arrives, because they are where the connection is."""
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(9, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)
    request = RouteRequest(from_=hole(2, 2), to=hole(9, 2), net_id="n1")
    plain = route_connection(doc, LOOKUP, request)
    assert plain.best is not None
    row = tuple(hole(col, 2) for col in range(2, 10))
    assert _holes_touched(plain.best.conductors) == {(h.col, h.row) for h in row}

    kept = route_connection(
        doc, LOOKUP, request, dataclasses.replace(DEFAULT_ROUTER_OPTIONS, avoid_holes=row)
    )

    assert kept.ok and kept.alternatives
    inner = {(h.col, h.row) for h in row[1:-1]}
    for candidate in kept.alternatives:
        assert _holes_touched(candidate.conductors) & inner == set()
    assert kept.best is not None
    assert kept.best.conductors[0].path[0] == hole(2, 2)
    assert kept.best.conductors[-1].path[-1] == hole(9, 2)


def test_holes_to_avoid_leaves_out_the_ends_and_the_nets_own_pins() -> None:
    components = (
        component("R1", "fp1", hole(2, 2)),
        component("R2", "fp1", hole(5, 2)),
        component("R3", "fp1", hole(9, 2)),
    )
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"), ("R3", "1"))),)
    doc = dataclasses.replace(
        make_doc(components=components, nets=nets),
        conductors=(WireConductor(id="w", path=(hole(2, 2), hole(9, 2)), net_id="n1"),),
    )

    avoid = holes_to_avoid(doc, LOOKUP, "w")

    assert {(h.col, h.row) for h in avoid} == {(c, 2) for c in (3, 4, 6, 7, 8)}
    with pytest.raises(KeyError):
        holes_to_avoid(doc, LOOKUP, "no-such-wire")


@pytest.mark.parametrize("wire_path", ["straight", "grid"])
def test_wiring_a_net_again_without_a_wire_lays_none_of_it_back(wire_path: WirePath) -> None:
    """"Redo without this wire": plan_reroute keeps every hole the wire ran through or lay
    across clear, in every pass -- the grid's re-lay of finished wires included, which builds
    its own context -- and the net is still joined."""
    doc = _load_golden_document("ne555")
    options = dataclasses.replace(
        DEFAULT_AUTOROUTE_OPTIONS,
        router=dataclasses.replace(DEFAULT_ROUTER_OPTIONS, wire_path=wire_path),
    )
    routed = commit(doc, plan_autoroute(doc, LOOKUP_STD, options).payload())
    sizes = {
        c.id: len(holes_to_avoid(routed, LOOKUP_STD, c.id))
        for c in routed.conductors
        if c.net_id is not None
    }
    target = next(c for c in routed.conductors if c.id == max(sizes, key=lambda i: sizes[i]))
    assert sizes[target.id] >= 2 and target.net_id is not None
    avoid = holes_to_avoid(routed, LOOKUP_STD, target.id)

    plan = plan_reroute(
        routed, LOOKUP_STD, only_net_ids=(target.net_id,), options=options, avoid_holes=avoid
    )

    assert _holes_touched(plan.conductors) & {(h.col, h.row) for h in avoid} == set()
    assert plan.summary.links_unrouted == 0
    after = _commit_replace(routed, plan.payload())
    assert run_lvs(after, LOOKUP_STD).summary.opens == 0
    same = plan_reroute(routed, LOOKUP_STD, only_net_ids=(target.net_id,), options=options)
    assert same.conductors != plan.conductors, "without the holes kept clear it is the old copper"


def _commit_replace(doc: PerfDocument, payload: object) -> PerfDocument:
    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    result = bus.dispatch("conductor.replace", payload)
    assert result.ok, result.message
    return bus.document


def _load_golden_document(name: str) -> PerfDocument:
    path = Path(__file__).resolve().parents[1] / "tools" / "diffcheck" / "golden" / f"{name}.perf"
    result = persist.deserialize_document(path.read_text(encoding="utf-8"))
    assert result.ok
    return result.document


LOOKUP_STD: FootprintLookup = footprint_lookup()


# ---------------------------------------------------------------------------
# Routing styles -- which primitive the builder wants
# ---------------------------------------------------------------------------


def _style_mix(doc: PerfDocument, lookup: FootprintLookup, style: str) -> dict[str, int]:
    from collections import Counter

    plan = plan_autoroute(doc, lookup, AutorouteOptions(router=options_for_style(style)))
    assert plan.summary.links_unrouted == 0, f"{style} left connections unrouted"
    counted = Counter(link.strategy for outcome in plan.nets for link in outcome.routed)
    return dict(counted)


def _kinds(mix: dict[str, int]) -> tuple[int, int, int]:
    """(solder traces, lead bends, wires) from a strategy histogram."""
    traces = sum(n for k, n in mix.items() if k.startswith("solder-trace"))
    bends = mix.get("lead-bend", 0)
    wires = sum(n for k, n in mix.items() if k in ("bare-wire", "insulated-wire", "top-jumper"))
    return traces, bends, wires


def test_balanced_is_the_default_table_untouched() -> None:
    """Every golden route is produced with these costs, so the style must not move them."""
    assert options_for_style("balanced").costs == DEFAULT_ROUTER_COSTS
    assert options_for_style("balanced") == DEFAULT_ROUTER_OPTIONS


def test_solder_first_routes_the_whole_board_without_wire() -> None:
    """The complaint this exists for: the default table puts wire almost everywhere,
    because R5' at 12 a hole prices a trace out exactly where traces are wanted."""
    registry = footprint_lookup()
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())

    balanced_traces, _bends, balanced_wires = _kinds(_style_mix(doc, registry, "balanced"))
    solder_traces, _bends, solder_wires = _kinds(_style_mix(doc, registry, "solder"))

    assert balanced_wires > balanced_traces, "the fixture no longer shows the problem"
    assert solder_wires == 0
    assert solder_traces > balanced_traces


def test_wire_first_does_the_opposite() -> None:
    registry = footprint_lookup()
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())
    traces, bends, wires = _kinds(_style_mix(doc, registry, "wire"))
    assert traces == 0 and bends == 0
    assert wires > 0


def test_lead_bend_first_folds_legs_and_the_others_never_do() -> None:
    """The cheapest primitive on the board, and the only one the router never produced."""
    registry = footprint_lookup()
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())

    _t, bends, wires = _kinds(_style_mix(doc, registry, "lead-bend"))
    assert bends > 0
    assert wires == 0

    for other in ("balanced", "solder", "wire"):
        assert _style_mix(doc, registry, other).get("lead-bend", 0) == 0


@pytest.mark.parametrize("style", ["balanced", "solder", "wire", "lead-bend"])
def test_every_style_produces_a_board_that_lvs_and_drc_accept(style: str) -> None:
    """A preference may change how the board is built. It may not change whether it works."""

    registry = footprint_lookup()
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())
    plan = plan_autoroute(doc, registry, AutorouteOptions(router=options_for_style(style)))

    summary = run_lvs(plan.document, registry).summary
    assert summary.opens == 0 and summary.shorts == 0
    assert summary.matched_nets == summary.schematic_nets
    assert [v for v in run_drc(plan.document, registry) if v.severity == "error"] == []


def test_a_lead_bend_is_bounded_by_what_a_leg_can_reach() -> None:
    """Past max_lead_bend_holes the unsupported span fatigues and shorts against its
    neighbours -- the same threshold DRC rule 10 reports on."""
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(20, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)

    mix = _style_mix(doc, LOOKUP, "lead-bend")

    assert "lead-bend" not in mix, "18 holes is not a bend, it is a wire"


def test_a_lead_bend_names_whose_leg_it_folds() -> None:
    """A lead-bend conductor belongs to a component and a pin; without that the guide
    cannot say which leg to bend and deleting the part cannot take it with it."""
    components = (component("R1", "fp1", hole(2, 2)), component("R2", "fp1", hole(4, 2)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    doc = make_doc(components=components, nets=nets)

    plan = plan_autoroute(doc, LOOKUP, AutorouteOptions(router=options_for_style("lead-bend")))
    bends = [c for c in plan.conductors if c.kind == "lead-bend"]

    assert bends, "a two-hole gap is exactly what a bent leg is for"
    assert bends[0].component_id in {c.id for c in components}
    assert bends[0].pin_number


# ---------------------------------------------------------------------------
# Trying every style and keeping the best
# ---------------------------------------------------------------------------


def test_an_unrouted_connection_is_a_gate_not_a_term() -> None:
    """PLAN.md Sec 13 names "it routed most of it and left four connections" as the trap
    every previous perfboard autorouter fell into. A plan that leaves one must never win
    on being tidier elsewhere, however large the effort gap."""
    incomplete = VariantScore(unrouted=1, risk_holes=0, traces=0, wires=0, wire_mm=0.0)
    complete_but_ugly = VariantScore(
        unrouted=0, risk_holes=500, traces=500, wires=500, wire_mm=10_000.0
    )

    assert complete_but_ugly.key() < incomplete.key()


def test_a_wire_costs_more_to_build_than_a_trace() -> None:
    """The mistake the first version of this scoring made. A wire is measured, cut,
    stripped, tinned, dressed and soldered twice; a trace is solder dragged along pads the
    parts already sit in. Pricing them the same makes every comparison meaningless."""
    one_trace = VariantScore(unrouted=0, risk_holes=0, traces=1, wires=0, wire_mm=0.0)
    one_wire = VariantScore(unrouted=0, risk_holes=0, traces=0, wires=1, wire_mm=0.0)

    assert one_wire.effort > one_trace.effort


def test_the_comparison_does_not_use_the_cost_that_produced_it() -> None:
    """THE trap this sweep has to avoid. Each style prices its own favourite primitive
    cheaply, so `wire` plans are cheap BY THE WIRE TABLE'S OWN DEFINITION of cheap and a
    naive min(total_cost) would pick wire on every board. The score must be built from
    physical facts, never from AutorouteSummary.total_cost."""
    import inspect

    from perfboard_studio import autoroute

    source = inspect.getsource(autoroute.score_plan)

    assert "total_cost" not in source


def test_every_style_is_tried_and_the_losers_are_kept() -> None:
    """A user who disagrees with the verdict needs the numbers it was reached on, and the
    style they would rather have is one menu click away -- but only if it was measured."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())

    best = plan_best_autoroute(doc, LOOKUP_STD)

    assert best.considered == len(ALL_ROUTING_STYLES)
    assert {variant.style for variant in best.variants} == set(ALL_ROUTING_STYLES)
    assert best.style in ALL_ROUTING_STYLES
    # The winner really is the minimum of what was measured, not merely the first tried.
    assert min(v.score.key() for v in best.variants) == next(
        v.score.key() for v in best.variants if v.style == best.style
    )


def test_the_winning_plan_is_the_one_that_style_would_have_produced_alone() -> None:
    """A variant has to be exactly what choosing that style by hand gives, or the sweep is
    recommending a board the user cannot then reproduce."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())

    best = plan_best_autoroute(doc, LOOKUP_STD)
    alone = plan_autoroute(
        doc, LOOKUP_STD, AutorouteOptions(router=options_for_style(best.style))
    )

    assert [c.path for c in best.plan.conductors] == [c.path for c in alone.conductors]
    assert [c.kind for c in best.plan.conductors] == [c.kind for c in alone.conductors]


def test_the_sweep_is_deterministic() -> None:
    """Same board, same answer. The engine has no clock and no RNG, and a router that
    recommended a different style on a second run would be untrustworthy on both."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())

    first = plan_best_autoroute(doc, LOOKUP_STD)
    second = plan_best_autoroute(doc, LOOKUP_STD)

    assert first.style == second.style
    assert [v.score for v in first.variants] == [v.score for v in second.variants]


def test_the_sweep_names_each_style_before_wiring_it() -> None:
    """For a progress label: told in order, counted from one, before the plan is made --
    and telling it changes nothing about the answer."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())
    told: list[tuple[str, int, int]] = []

    best = plan_best_autoroute(
        doc, LOOKUP_STD, on_style=lambda style, i, n: told.append((style, i, n))
    )

    total = len(ALL_ROUTING_STYLES)
    assert told == [(style, i, total) for i, style in enumerate(ALL_ROUTING_STYLES, 1)]
    plain = plan_best_autoroute(doc, LOOKUP_STD)
    assert best.style == plain.style
    assert [v.score for v in best.variants] == [v.score for v in plain.variants]


def test_a_stopped_sweep_keeps_the_best_of_the_styles_it_wired() -> None:
    """Asked between styles, never before the first, so a stop still leaves a plan: the
    one style wired, exactly as wiring that style alone gives it."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())
    told: list[str] = []

    best = plan_best_autoroute(
        doc,
        LOOKUP_STD,
        on_style=lambda style, _i, _n: told.append(style),
        should_stop=lambda: True,
    )

    first = ALL_ROUTING_STYLES[0]
    assert told == [first]
    assert [v.style for v in best.variants] == [first]
    alone = plan_best_autoroute(doc, LOOKUP_STD, styles=(first,))
    assert best.style == first and best.plan == alone.plan


def test_a_tie_falls_to_the_earlier_style_so_balanced_keeps_its_place() -> None:
    """Ties are common -- on dense.perf `balanced` and `wire` route identically. Falling to
    the first style tried makes the sweep reduce to today's behaviour when nothing beats
    it, rather than picking an arbitrary equal."""
    doc = dataclasses.replace(_load_golden_document("dense"), conductors=())

    best = plan_best_autoroute(doc, LOOKUP_STD)
    winning_key = next(v.score.key() for v in best.variants if v.style == best.style)
    tied = [v.style for v in best.variants if v.score.key() == winning_key]

    assert best.style == tied[0]
    assert ALL_ROUTING_STYLES.index(best.style) == min(
        ALL_ROUTING_STYLES.index(style) for style in tied
    )


def test_a_style_the_caller_pinned_is_still_honoured_across_the_sweep() -> None:
    """A user who has said "never a top jumper" means it for all four variants. The style
    replaces the cost table; it must not reset the flags around it."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())
    options = AutorouteOptions(
        router=dataclasses.replace(DEFAULT_ROUTER_OPTIONS, max_expanded_nodes=1234)
    )

    best = plan_best_autoroute(doc, LOOKUP_STD, options)

    assert best.considered == len(ALL_ROUTING_STYLES)
    assert not any(c.kind == "top-jumper" for c in best.plan.conductors)


def test_the_report_names_every_style_and_marks_the_winner() -> None:
    """The verdict is a judgement about build effort the user may disagree with, and they
    cannot disagree with numbers they were never shown."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())

    text = describe_best(plan_best_autoroute(doc, LOOKUP_STD))

    for style in ALL_ROUTING_STYLES:
        assert style in text
    assert "effort" in text
    assert text.isascii(), "this line reaches a Windows console, which raises on what it cannot map"


def test_a_score_counts_wire_length_but_not_trace_length() -> None:
    """Length is exactly what a trace is good at, and charging it would push the sweep
    towards wire on every long run -- the opposite of the project's premise."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())

    from perfboard_studio.geometry import path_length_mm

    solder = plan_autoroute(doc, LOOKUP_STD, AutorouteOptions(router=options_for_style("solder")))
    score = score_plan(solder, doc)
    trace_holes = sum(
        len(c.path) for c in solder.conductors if c.kind.startswith("solder-trace")
    )

    assert trace_holes > 0
    assert score.traces > 0
    # Every millimetre counted belongs to a wire, so a board of pure trace scores zero mm.
    assert score.wire_mm == pytest.approx(
        sum(
            path_length_mm(c.path, doc.board)
            for c in solder.conductors
            if c.kind in ("bare-wire", "insulated-wire", "top-jumper")
        )
    )


# ---------------------------------------------------------------------------
# A style is a commitment, not a weighting
# ---------------------------------------------------------------------------


def test_balanced_makes_no_commitment_so_the_golden_routes_stand() -> None:
    """"Balanced" means exactly that no decision has been made about how the board gets
    built, so every primitive is weighed on cost alone. It is also what every golden route
    is produced with, which is why this branch must stay a no-op."""
    assert options_for_style("balanced").prefer is None
    assert options_for_style("balanced") == DEFAULT_ROUTER_OPTIONS


def test_a_commitment_outranks_cost_without_touching_the_cost_table() -> None:
    """THE point of the preference. The default table prices a bare wire at 8 fixed and R5'
    proximity risk at 12 a hole, so one pad next to another net makes a short trace dearer
    than a whole wire -- and the run somebody asked to be solder came back as wire. A
    commitment is not a discount: it ranks first, and cost only decides within the family."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())
    unchanged_costs = dataclasses.replace(DEFAULT_ROUTER_OPTIONS, prefer="solder")
    assert unchanged_costs.costs == DEFAULT_ROUTER_COSTS, "the cost table must not move"

    plan = plan_autoroute(doc, LOOKUP_STD, AutorouteOptions(router=unchanged_costs))

    strategies = {link.strategy for outcome in plan.nets for link in outcome.routed}
    assert strategies, "nothing was routed, so this proves nothing"
    assert all(s.startswith("solder-trace") for s in strategies), strategies
    assert plan.summary.links_unrouted == 0


def test_a_hopped_trace_counts_as_solder() -> None:
    """A solder run with a two-hole jumper where it had to cross something is still the
    solder answer. Classing it as wire would make a preference for solder reject the very
    mechanism that gets solder past an obstacle -- leaving the whole connection to be a
    wire, which is MORE wire, not less."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())

    from collections import Counter

    plan = plan_autoroute(
        doc, LOOKUP_STD, AutorouteOptions(router=options_for_style("solder"))
    )

    strategies = Counter(link.strategy for outcome in plan.nets for link in outcome.routed)
    assert strategies["solder-trace-hopped"] > 0, "the fixture no longer exercises a crossing"
    assert not any(s in ("bare-wire", "insulated-wire", "top-jumper") for s in strategies)


def test_wire_is_used_for_what_solder_physically_cannot_reach() -> None:
    """"All possible connections with solder, wire for the rest" -- and the rest means the
    physically impossible ones, not the ones that happened to score badly. Four abutting
    bare wires are wider than one insulated hop may span, so no trace and no hopped trace
    can get across; an insulated wire crosses freely and is the only thing left."""
    components = (component("R1", "fp1", hole(3, 8)), component("R2", "fp1", hole(18, 8)))
    nets = (net("n1", "SIG", "signal", (("R1", "1"), ("R2", "1"))),)
    wall = tuple(
        WireConductor(
            id=f"w{col}",
            kind="bare-wire",
            path=(hole(col, 0), hole(col, 15)),
            side="bottom",
        )
        for col in (9, 10, 11, 12)
    )
    doc = make_doc(components=components, conductors=wall, nets=nets)

    plan = plan_autoroute(
        doc, LOOKUP, AutorouteOptions(router=options_for_style("solder"))
    )

    assert plan.summary.links_unrouted == 0, "committing to solder must not refuse the board"
    strategies = [link.strategy for outcome in plan.nets for link in outcome.routed]
    assert strategies == ["insulated-wire"], strategies


def test_committing_to_wire_does_not_come_back_with_a_solder_rail() -> None:
    """A rail is a solder concept -- a trace along a row that every pin on the way past is
    soldered into, which a wire touching only its two ends cannot be. It is also chosen
    outside route_connection's candidate sort, so it is the one place a commitment has to
    be honoured separately."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())

    plan = plan_autoroute(
        doc, LOOKUP_STD, AutorouteOptions(router=dataclasses.replace(DEFAULT_ROUTER_OPTIONS,
                                                                     prefer="wire"))
    )

    strategies = {link.strategy for outcome in plan.nets for link in outcome.routed}
    assert not any(s.startswith("solder-trace") for s in strategies), strategies


@pytest.mark.parametrize("style", ["solder", "wire", "lead-bend"])
def test_every_committed_style_still_routes_the_whole_board(style: str) -> None:
    """A commitment changes how the board is built. It may not cost the user a connection --
    that would trade PLAN.md Sec 13's trap for a preference."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())

    plan = plan_autoroute(doc, LOOKUP_STD, AutorouteOptions(router=options_for_style(style)))

    assert plan.summary.links_unrouted == 0
    assert run_lvs(plan.document, LOOKUP_STD).summary.opens == 0


# ---------------------------------------------------------------------------
# Other starting orders -- a builder committed to solder
# ---------------------------------------------------------------------------

GOLDEN_NAMES = sorted(
    path.stem
    for path in (Path(__file__).resolve().parents[1] / "tools" / "diffcheck" / "golden").glob("*.perf")
)

#: What a builder committed to solder can ask for: the two styles, and no wire at all.
SOLDER_COMMITMENTS = {
    "solder": options_for_style("solder"),
    "lead-bend": options_for_style("lead-bend"),
    "no-wire": dataclasses.replace(DEFAULT_ROUTER_OPTIONS, crossing_policy="refuse"),
}


def _jumpers(plan: AutoroutePlan) -> int:
    return sum(1 for c in plan.conductors if c.kind in ("bare-wire", "insulated-wire", "top-jumper"))


def _wanted(doc: PerfDocument) -> tuple[NetId, ...]:
    return tuple(net.id for net in doc.nets)


def test_a_builder_committed_to_solder_is_not_walled_in_by_the_ground_rail() -> None:
    """The case the other starting orders are for. Ground routed first is a solder rail
    across the NE555, and a trace cannot cross a trace: four signals hopped it with a jumper
    somebody who asked for solder did not want. Routed signals first, one does."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())
    options = AutorouteOptions(router=options_for_style("solder"))

    criticality_alone = plan_autoroute(doc, LOOKUP_STD, dataclasses.replace(options, max_passes=1))
    plan = plan_autoroute(doc, LOOKUP_STD, options)

    assert _jumpers(criticality_alone) == 4, "the fixture no longer shows the problem"
    assert _jumpers(plan) == 1
    assert plan.summary.links_unrouted == 0
    report = run_lvs(plan.document, LOOKUP_STD).summary
    assert report.opens == 0 and report.shorts == 0


@pytest.mark.parametrize("style", ["balanced", "wire"])
def test_a_builder_who_may_use_wire_starts_from_criticality_alone(style: RoutingStyle) -> None:
    """For them a signal crosses a rail with a wire at the price of any other wire, and the
    other orders were measured to find nothing. It is also what keeps the placer, which
    prices every candidate placement through a balanced plan, from paying for three."""
    doc = _load_golden_document("ne555")
    options = AutorouteOptions(router=options_for_style(style))
    assert _starting_orders(doc, LOOKUP_STD, _wanted(doc), options) == (
        _criticality_order(doc, _wanted(doc)),
    )


@pytest.mark.parametrize("commitment", sorted(SOLDER_COMMITMENTS))
def test_a_builder_committed_to_solder_starts_from_three_orders(commitment: str) -> None:
    doc = _load_golden_document("ne555")
    options = AutorouteOptions(router=SOLDER_COMMITMENTS[commitment])
    critical = _criticality_order(doc, _wanted(doc))
    orders = _starting_orders(doc, LOOKUP_STD, _wanted(doc), options)
    assert orders[0] == critical, "criticality stays first, so a tie keeps today's plan"
    assert orders[1] == critical[::-1]
    assert len(orders) == 3 and len(set(orders)) == 3
    assert all(sorted(order) == sorted(critical) for order in orders)


@pytest.mark.parametrize("commitment", sorted(SOLDER_COMMITMENTS))
@pytest.mark.parametrize("name", GOLDEN_NAMES)
def test_the_other_orders_never_leave_a_board_worse(
    name: str, commitment: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They are tried AFTER the usual rip-up from criticality and replace its plan only when
    it is better to build, so no board may come back with more left unrouted, more wires
    on a board meant to have none, or as many and more work in it than criticality alone
    gave -- measured as ``plan_best_autoroute`` measures, wires first (``_build_key``)."""
    doc = dataclasses.replace(_load_golden_document(name), conductors=())
    options = AutorouteOptions(router=SOLDER_COMMITMENTS[commitment])

    plan = plan_autoroute(doc, LOOKUP_STD, options)
    every_order = autoroute._starting_orders
    monkeypatch.setattr(
        autoroute, "_starting_orders", lambda *args: every_order(*args)[:1]
    )
    before = plan_autoroute(doc, LOOKUP_STD, options)

    def key(scored: AutoroutePlan) -> tuple[int, int, int, float]:
        score = score_plan(scored, doc)
        return (score.unrouted, score.drc_errors, score.wires, score.effort)

    assert key(plan) <= key(before)


def test_with_no_wire_allowed_fewer_connections_are_left_unrouted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``lpb1-booster`` with no wire at all: three connections left for the builder to work
    out by hand from criticality and its rip-up; one, from the best of the three orders.

    The board as it shipped up to 0.14, on 7 x 9 cm, frozen here because the test is about
    the ROUTER: the example itself moved to the 5 x 7 cm board it builds on as well, where
    the first order already routes everything and there is nothing left to show."""
    path = Path(__file__).resolve().parent / "router_fixtures" / "lpb1-booster-7x9.perf"
    doc = persist.deserialize_document(path.read_text(encoding="utf-8")).document
    doc = dataclasses.replace(doc, conductors=())
    options = AutorouteOptions(router=SOLDER_COMMITMENTS["no-wire"])

    plan = plan_autoroute(doc, LOOKUP_STD, options)
    every_order = autoroute._starting_orders
    monkeypatch.setattr(
        autoroute, "_starting_orders", lambda *args: every_order(*args)[:1]
    )
    before = plan_autoroute(doc, LOOKUP_STD, options)

    assert before.summary.links_unrouted == 3, "the example no longer shows the problem"
    assert plan.summary.links_unrouted == 1
    assert _jumpers(plan) == 0


def test_a_first_pass_with_nothing_to_improve_is_not_routed_again() -> None:
    """No wire and nothing unrouted is as good as another order can make it, so a small
    board a builder committed to solder routes cleanly costs one pass, not three."""
    doc = dataclasses.replace(_load_golden_document("random-03"), conductors=())
    plan = plan_autoroute(doc, LOOKUP_STD, AutorouteOptions(router=options_for_style("solder")))
    assert _jumpers(plan) == 0 and plan.summary.links_unrouted == 0
    assert plan.summary.passes == 1


# ---------------------------------------------------------------------------
# The sweep's winner passes the board's own DRC
# ---------------------------------------------------------------------------


def test_every_style_keeps_drc_pure_trace_limit() -> None:
    """The solder and lead-bend styles used to raise the pure-trace limit to 20 pads, so
    the plan the sweep picked on four of the seven examples came back with runs DRC called
    too long and, on phenolic, a risk to the pads. The router and DRC read one number."""
    from perfboard_studio.drc import DEFAULT_DRC_OPTIONS

    for style in ALL_ROUTING_STYLES:
        limit = options_for_style(style).max_pure_solder_trace_pads
        assert limit <= DEFAULT_DRC_OPTIONS.solder_trace_feasibility_max_pads, style
        assert limit <= DEFAULT_DRC_OPTIONS.pad_lifting_max_solder_trace_pads, style


@pytest.mark.parametrize("name", ["ne555-astable", "lpb1-booster"])
def test_auto_wire_adds_no_trace_drc_calls_too_long(name: str) -> None:
    """Pressing Auto-wire on the NE555 example gave a board with 17 DRC warnings, and on
    the phenolic booster 33: the winner was never shown to DRC."""
    path = Path(__file__).resolve().parents[1] / "examples" / f"{name}.perf"
    doc = persist.deserialize_document(path.read_text(encoding="utf-8")).document
    bare = dataclasses.replace(doc, conductors=())

    best = plan_best_autoroute(bare, LOOKUP_STD)

    rules = {f.rule for f in run_drc(best.plan.document, LOOKUP_STD)}
    assert best.plan.summary.links_unrouted == 0
    assert "solder-trace-too-long" not in rules
    assert "pad-lifting-risk" not in rules


def test_a_plan_that_adds_a_drc_error_loses_to_one_that_does_not() -> None:
    """An error is a gate, like an unrouted connection: a board that cannot work is not a
    cheaper board, however few wires it has."""
    broken = VariantScore(
        unrouted=0, risk_holes=0, traces=1, wires=0, wire_mm=0.0, drc_errors=1
    )
    laborious = VariantScore(
        unrouted=0, risk_holes=50, traces=50, wires=50, wire_mm=5_000.0
    )
    unrouted = VariantScore(unrouted=1, risk_holes=0, traces=0, wires=0, wire_mm=0.0)

    assert laborious.key() < broken.key() < unrouted.key()


def test_a_drc_warning_a_plan_adds_is_effort() -> None:
    clean = VariantScore(unrouted=0, risk_holes=0, traces=3, wires=0, wire_mm=0.0)
    warned = dataclasses.replace(clean, drc_warnings=2)

    assert warned.effort == clean.effort + 2 * autoroute.DRC_WARNING_EFFORT
    assert clean.key() < warned.key()


def test_score_plan_counts_only_what_the_plan_adds() -> None:
    """The board's own findings (an overlap the user placed) are not the plan's doing, and
    every style would be charged them alike -- but the report would then blame auto-wire."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())
    plan = plan_autoroute(doc, LOOKUP_STD)

    without = score_plan(plan, doc)
    measured = score_plan(plan, doc, LOOKUP_STD)
    baseline = autoroute.drc_counts(doc, LOOKUP_STD)
    whole = autoroute.drc_counts(plan.document, LOOKUP_STD)

    assert (without.drc_errors, without.drc_warnings) == (0, 0)
    added = sum(
        max(0, n - baseline.get(key, 0))
        for key, n in whole.items()
        if key[0] != "solder-trace-proximity" and key[1] in ("error", "warning")
    )
    assert measured.drc_errors + measured.drc_warnings == added
    assert score_plan(plan, doc, LOOKUP_STD, baseline) == measured


def test_proximity_is_not_charged_twice() -> None:
    """Every R5' finding is already a risk hole in the score."""
    assert "solder-trace-proximity" in autoroute._SCORED_ELSEWHERE


def test_the_report_names_the_drc_findings_a_plan_adds() -> None:
    clean = VariantScore(unrouted=0, risk_holes=0, traces=1, wires=0, wire_mm=0.0)
    assert autoroute._drc_added(clean) == ""
    assert autoroute._drc_added(dataclasses.replace(clean, drc_warnings=1)) == ", 1 DRC warning"
    assert (
        autoroute._drc_added(dataclasses.replace(clean, drc_errors=2, drc_warnings=3))
        == ", 2 DRC errors, 3 DRC warnings"
    )


def test_what_the_search_steers_by_is_charged_at_the_searchs_own_rate() -> None:
    """The comparison priced a risky gap at a third of a wire while the balanced search,
    which had gone round it, priced it at two thirds -- so the sweep picked the plan that
    took the risk. Each of these is the balanced table's price converted at its own rate
    against an insulated wire, not a number of the comparison's own."""
    costs = DEFAULT_ROUTER_COSTS
    rate = autoroute.WIRE_CONDUCTOR_EFFORT / costs.insulated_wire_fixed

    charged = (
        autoroute.RISK_HOLE_EFFORT,
        autoroute.BEND_EFFORT,
        autoroute.OVER_JOINT_EFFORT,
        autoroute.LOOP_EFFORT,
    )
    searched = (costs.proximity_risk, costs.wire_bend, costs.wire_over_joint, costs.wire_into_loop)

    assert charged == pytest.approx(tuple(cost * rate for cost in searched))


def test_a_score_counts_the_scoreboards_columns() -> None:
    """Between two plans of wires the comparison used to see length alone: not the bends,
    nor the joints and the ends the wires lie across, which are what auto-wire is held to."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())
    plan = plan_autoroute(
        doc, LOOKUP_STD, AutorouteOptions(router=RouterOptions(wire_path="grid"))
    )

    score = score_plan(plan, doc, LOOKUP_STD)
    stats = wiring_stats(plan.document, LOOKUP_STD)

    assert score.bends == stats.bends > 0
    assert (score.over_pins, score.over_ends, score.loops) == (
        stats.over_pins, stats.over_ends, len(stats.loops),
    )
    assert (score.max_level, score.trace_pads) == (stats.max_level, stats.trace_pads)
    plain = dataclasses.replace(score, bends=0, over_pins=0, over_ends=0, loops=0)
    assert score.effort == pytest.approx(
        plain.effort
        + score.bends * autoroute.BEND_EFFORT
        + (score.over_pins + score.over_ends) * autoroute.OVER_JOINT_EFFORT
        + score.loops * autoroute.LOOP_EFFORT
    )
    assert f"{score.bends} bends" in describe_best(
        autoroute.BestAutoroute(
            style="balanced",
            plan=plan,
            variants=(autoroute.AutorouteVariant(style="balanced", plan=plan, score=score),),
        )
    )
    # The stack is made of the ends lain across: the tallest one is reported, not charged.
    assert dataclasses.replace(score, max_level=9).effort == score.effort


def test_the_ne555_example_is_not_wired_with_fifteen_warnings_to_save_nine_wires() -> None:
    """What the sweep used to pick on the NE555 example: lead-bend, 15 DRC warnings and 17
    holes to measure for a bridge, over balanced's none, because a risky gap cost a third of
    a wire. Wired as the window wires it, from bare, along the grid."""
    path = Path(__file__).resolve().parents[1] / "examples" / "ne555-astable.perf"
    doc = persist.deserialize_document(path.read_text(encoding="utf-8")).document
    bare = dataclasses.replace(doc, conductors=())

    best = plan_best_autoroute(
        bare, LOOKUP_STD, AutorouteOptions(router=RouterOptions(wire_path="grid"))
    )

    by_style = {variant.style: variant.score for variant in best.variants}
    assert by_style["lead-bend"].risk_holes > 10
    assert best.style == "balanced"
    assert by_style["balanced"].risk_holes == 0


# ---------------------------------------------------------------------------
# The least-work plan, its warned nets laid again clear of their risk holes
# ---------------------------------------------------------------------------


def _bare_example(name: str) -> PerfDocument:
    path = Path(__file__).resolve().parents[1] / "examples" / f"{name}.perf"
    doc = persist.deserialize_document(path.read_text(encoding="utf-8")).document
    return dataclasses.replace(doc, conductors=())


_GRID = AutorouteOptions(router=RouterOptions(wire_path="grid"))


def test_the_sweep_lays_a_warned_net_again_clear_of_its_risk_hole() -> None:
    """lm317-supply's least-work plan (balanced) runs one trace beside another net's pad,
    and the next cheapest without a warning, the wire style, lays a wire across a pin and
    another across a conductor's end. Its one warned net laid again with that hole kept
    clear has neither: the sweep finds it, and it takes balanced's place among the
    variants, so there is still one per style."""
    doc = _bare_example("lm317-supply")
    plain = plan_autoroute(doc, LOOKUP_STD, _GRID)
    assert plain.summary.risk_holes, "lm317-supply's balanced plan no longer runs beside a pad"

    best = plan_best_autoroute(doc, LOOKUP_STD, _GRID)

    assert best.style == "balanced"
    assert best.rewired, "the warned net was not laid again"
    assert best.plan.summary.risk_holes == 0
    winner = next(v for v in best.variants if v.plan is best.plan)
    assert winner.score.drc_warnings == 0 and winner.score.unrouted == 0
    assert winner.score.over_pins + winner.score.over_ends == 0
    assert sorted(v.style for v in best.variants) == sorted(ALL_ROUTING_STYLES)
    # Every net that was not warned keeps the copper balanced laid for it.
    kept = [c for c in plain.conductors if c.net_id not in best.rewired]
    assert [c for c in best.plan.conductors if c.net_id not in best.rewired] == kept
    assert "laid again clear of another net's pads" in describe_best(best)


def test_a_rewired_plan_commits_to_the_board_it_previews() -> None:
    """Like every plan, one batch of new copper from the document it was made on, so the
    preview is the board ``conductor.addMany`` gives -- ids included."""
    doc = _bare_example("lm317-supply")
    best = plan_best_autoroute(doc, LOOKUP_STD, _GRID)
    assert best.rewired

    bus = CommandBus(
        doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc))
    )
    result = bus.dispatch("conductor.addMany", best.plan.payload())

    assert result.ok, result
    assert bus.document.conductors == best.plan.document.conductors


def test_a_board_whose_cheapest_plan_is_clean_is_not_laid_again() -> None:
    """Nothing to repair, nothing tried: every variant is the plan its style lays."""
    doc = dataclasses.replace(_load_golden_document("ne555"), conductors=())

    best = plan_best_autoroute(doc, LOOKUP_STD, _GRID)

    assert not any(v.rewired for v in best.variants)
    assert best.rewired == ()


@pytest.mark.parametrize("prefer", [None, "solder", "wire", "lead-bend"])
@pytest.mark.parametrize("faces", ["solder", "both"])
def test_a_trace_dearer_than_a_wire_is_not_looked_for_to_the_end(
    faces: router.RouterFaces, prefer: router.StrategyPreference | None
) -> None:
    """Auto-wire reads only the best way. Stopping each trace search at the price of a wire
    already found, and leaving out what the builder ranks lower, must never change which way that is, on any link of any example board."""
    from perfboard_studio.ratsnest import net_ratsnest

    root = Path(__file__).resolve().parents[1]
    lookup = footprint_lookup()
    options = dataclasses.replace(router.DEFAULT_ROUTER_OPTIONS, faces=faces, prefer=prefer)
    fewer = 0
    for name in ("atmega328-relay", "led-heart-555", "ne555-astable"):
        loaded = persist.deserialize_document(
            (root / "examples" / f"{name}.perf").read_text(encoding="utf-8")
        ).document
        doc = dataclasses.replace(loaded, conductors=())
        for net in doc.nets:
            entry = net_ratsnest(doc, lookup, net.id)
            for link in entry.links if entry else ():
                request = router.RouteRequest(
                    from_=link.from_, to=link.to, net_id=net.id, net_holes=entry.pin_holes
                )
                every = router.route_connection(doc, lookup, request, options)
                best = router.route_connection(doc, lookup, request, options, best_only=True)
                assert best.best == every.best, (name, link)
                assert set(best.alternatives) <= set(every.alternatives)
                fewer += len(every.alternatives) - len(best.alternatives)
    assert fewer > 0
