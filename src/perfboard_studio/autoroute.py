"""Net-level autorouting (PLAN.md Sec 6, milestone M3).

``router.route_connection`` routes ONE connection between two holes and is deliberately
narrow. This module is the layer above it: it works out which connections a board still
needs (``ratsnest``), decides what order to attempt them in, feeds them to the router one
at a time against a document that grows as it goes, and reports what it could not do.

WHY ORDER IS THE WHOLE PROBLEM.

Every route consumes board. A trace laid early takes the direct path and forces later
connections around it, so the same set of connections routed in a different order
produces a different -- often much worse -- board. Two mechanisms address that:

  CRITICALITY FIRST. Ground, then power, then the highest fan-out nets. These are the
  ones that want to become long rails along a row, and they are the ones that suffer
  most from being routed last (PLAN.md Sec 6.2). Signals are better at squeezing around
  a rail than a rail is at squeezing around signals.

  RIP-UP AND RETRY. After a pass, any net that either failed or had to fall back to an
  expensive strategy is promoted to the front of the order and the WHOLE PLAN is
  discarded and re-planned from the original document. The cheapest plan wins. This is
  ordering-based rip-up: it never edits a plan in place, which keeps every pass
  independent and the result deterministic.

  OTHER STARTING ORDERS, for a builder committed to solder. Ground first is the wrong
  start for somebody who has no wire to cross it with: a trace cannot cross a trace, so
  the rail laid first is a wall every later signal has to hop. Such a builder is also
  offered the plans the reverse order and the shortest-nets-first order produce, and the
  one cheapest to BUILD wins (see ``_starting_orders``).

WHAT IT WILL NOT DO.

It does not rip up conductors that were already in the document. A user's own routing,
and anything a previous autoroute committed, is left exactly as it is: this is an
assistant, and silently unpicking work someone did by hand is not assisting. Rip-up
applies only to routes the current planning run proposed itself.

It also does not pretend. PLAN.md Sec 13 names the trap every previous perfboard
autorouter fell into -- "it routed most of it and left four connections that were then
impossible to finish by hand". Connections that could not be routed come back in
``NetOutcome.unrouted`` with the router's own reason, and the summary counts them. A
caller that shows only the successes is misreporting, not the planner.

NOTHING IS COMMITTED HERE. The result is a PLAN: a list of new-conductor specs plus a
preview document showing their effect. The caller dispatches ``conductor.addMany`` once,
so the whole autoroute is a single undo step, and the ids in the preview document are
provisional -- the real ones are assigned by the real bus (see ``AutoroutePlan``).

Pure and deterministic: no I/O, no clock, no randomness. Same board, same plan.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .command import CommandContext, CommandError
from .commands import (
    AddConductorPayload,
    AddConductorsPayload,
    NewConductor,
    NewWireConductor,
    ReplaceConductorsPayload,
    add_conductor,
    count_noun,
    create_document_id_generator,
)
from .connectivity import FootprintLookup, PhysicalPinRef
from .drc import run_drc
from .geometry import all_pin_holes, format_hole, hole_key, holes_under_line, path_length_mm
from .model import (
    Board,
    BoardSide,
    ConductorId,
    HoleCoord,
    NetClass,
    NetId,
    PerfDocument,
    has_component_side_copper,
)
from .occupancy import build_occupancy
from .ratsnest import NetRatsnest, RatsnestLink, net_ratsnest, ratsnest
from .router import (
    DEFAULT_ROUTER_OPTIONS,
    RouteCandidate,
    RouteRequest,
    RouterOptions,
    RouteStrategy,
    RoutingStyle,
    StrategyPreference,
    costs_for_style,
    options_for_style,
    relay_grid_wire,
    route_connection,
)
from .wiringstats import wiring_stats

# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------

#: Net-class routing order (PLAN.md Sec 6.2). Ground first: it has the highest fan-out on
#: almost every board, it wants a clear rail, and every other net can be measured against
#: it afterwards. Power next, for the same reasons with one fewer pin.
NET_CLASS_PRIORITY: dict[NetClass, int] = {"ground": 0, "power": 1, "signal": 2}

#: Strategies whose use suggests the connection lost a race for board space. A solder
#: trace that had to become an insulated wire is legal, buildable and more work than it
#: needed to be -- exactly the signal a retry pass should act on.
FALLBACK_STRATEGIES: frozenset[RouteStrategy] = frozenset({"insulated-wire", "top-jumper"})

#: The two strategies that contact every hole they cross, and therefore the only ones a
#: rail can be built from: a rail exists to pick up the pins it runs over, and a wire
#: touches only its two ends.
RAIL_STRATEGIES: frozenset[RouteStrategy] = frozenset({"solder-trace", "solder-trace-wired"})

#: The preferences that commit a builder to copper traces, for whom a wire is something
#: that went wrong rather than a primitive with a price -- see ``_starting_orders``.
SOLDER_PREFERENCES: frozenset[StrategyPreference] = frozenset({"solder", "lead-bend"})


@dataclass(frozen=True, slots=True)
class AutorouteOptions:
    router: RouterOptions = DEFAULT_ROUTER_OPTIONS
    #: Ordering attempts from the criticality order, including the first. 1 disables
    #: rip-up entirely -- and the other starting orders a builder committed to solder is
    #: given with it -- which is what a test wanting to observe a single pass in isolation
    #: should ask for.
    max_passes: int = 3
    #: Charged once per separate conductor when comparing two ways to route one net
    #: (PLAN.md Sec 6.1: "a fixed penalty for every additional conductor"). Cost alone
    #: always prefers four short traces to one long rail, because it only counts solder;
    #: a person building the board pays per joint they have to prepare, position and
    #: inspect. Set to 0 to score purely on the router's own cost.
    conductor_penalty: float = 6.0
    #: Groups a net must still be split into before a rail is even attempted. Below this
    #: there is nothing for a rail to collect and the direct connection is simply better.
    rail_min_fanout: int = 3


DEFAULT_AUTOROUTE_OPTIONS = AutorouteOptions()


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RoutedLink:
    """One ratsnest connection the router turned into copper."""

    link: RatsnestLink
    strategy: RouteStrategy
    cost: float
    #: The router's own prose. Reused verbatim by the build guide, so it is kept, not
    #: regenerated from the fields above.
    explanation: str
    #: Holes this route runs close to another net (DRC R5'). These become measurement
    #: steps in the guide, which is the point of collecting them here rather than
    #: rediscovering them with a DRC pass afterwards.
    risk_holes: tuple[HoleCoord, ...]
    conductors: tuple[NewConductor, ...]


@dataclass(frozen=True, slots=True)
class UnroutedLink:
    """A connection the router declined, with the reason it gave. Never dropped."""

    link: RatsnestLink
    reason: str


@dataclass(frozen=True, slots=True)
class NetOutcome:
    net_id: NetId
    net_name: str
    net_class: NetClass
    routed: tuple[RoutedLink, ...]
    unrouted: tuple[UnroutedLink, ...]
    #: Pins the schematic names that are not on the board -- see ratsnest.NetRatsnest.
    unresolved_pins: tuple[PhysicalPinRef, ...]

    @property
    def closed(self) -> bool:
        """True when every connection this net still needed was made."""
        return not self.unrouted and not self.unresolved_pins


@dataclass(frozen=True, slots=True)
class AutorouteSummary:
    nets_considered: int
    nets_closed: int
    links_routed: int
    links_unrouted: int
    total_cost: float
    #: Routes that fell back to an insulated wire or a top jumper.
    fallback_links: int
    risk_holes: int
    #: Ordering passes actually run, including the first. >1 means rip-up did something.
    passes: int


@dataclass(frozen=True, slots=True)
class AutoroutePlan:
    """A proposed routing, not a committed one.

    ``document`` is a PREVIEW, so DRC, LVS and a 2D render can all be run against it to
    show the user what they are about to accept. It is built with the same id sequence the
    bus will use, so committing :meth:`payload` onto the document this plan was made from
    reproduces it exactly -- but it is still a preview: it was never dispatched, so it is
    on no undo stack, and planning against a document the user has since edited invalidates
    it. Commit it or discard it; do not persist it.
    """

    document: PerfDocument
    conductors: tuple[NewConductor, ...]
    nets: tuple[NetOutcome, ...]
    summary: AutorouteSummary
    label: str

    def payload(self) -> AddConductorsPayload:
        """The one command that commits this plan, as a single undo step."""
        return AddConductorsPayload(conductors=self.conductors, label=self.label)

    @property
    def is_empty(self) -> bool:
        """Nothing to commit. ``conductor.addMany`` refuses an empty batch on purpose,
        so a caller must check this rather than dispatch and hope."""
        return not self.conductors


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------


def plan_autoroute(
    doc: PerfDocument,
    lookup: FootprintLookup,
    options: AutorouteOptions = DEFAULT_AUTOROUTE_OPTIONS,
    only_net_ids: tuple[NetId, ...] | None = None,
) -> AutoroutePlan:
    """Plan the routing of every schematic net (or just ``only_net_ids``).

    Nets already closed cost nothing to include: their ratsnest is empty, so they
    contribute no work and appear in the result with empty ``routed``/``unrouted``.
    """
    wanted = _nets_to_route(doc, only_net_ids)
    if not wanted:
        return _empty_plan(doc, only_net_ids)

    order, *other_starts = _starting_orders(doc, lookup, wanted, options)
    seen_orders: list[tuple[NetId, ...]] = []
    best: _Attempt | None = None
    passes_run = 0

    for pass_number in range(1, max(1, options.max_passes) + 1):
        attempt = _route_in_order(doc, lookup, order, options, pass_number)
        passes_run = pass_number
        if best is None or _rank(attempt) < _rank(best):
            best = attempt

        troubled = _nets_to_promote(attempt)
        if not troubled:
            break
        seen_orders.append(order)
        promoted = _promote(order, troubled)
        # Re-running an order already tried would reproduce its plan exactly (planning is
        # deterministic), so there is nothing left to learn -- stop instead of burning the
        # remaining passes on a known answer.
        if promoted in seen_orders or promoted == order:
            break
        order = promoted

    assert best is not None  # The loop runs at least once, since max_passes >= 1.

    # A builder committed to solder is also given the plans two other starting orders
    # produce -- see _starting_orders. After the rip-up above rather than instead of it,
    # so the plan can only get better than it was; and not at all when max_passes asks for
    # a single pass, which is what a test observing one pass in isolation is promised.
    for start in other_starts if options.max_passes > 1 else ():
        if not _another_order_could_help(best):
            break
        passes_run += 1
        attempt = _route_in_order(doc, lookup, start, options, passes_run)
        if _build_key(attempt, doc) < _build_key(best, doc):
            best = attempt

    return _to_plan(_relay_wires(best, doc, lookup, options), passes_run)


def plan_route_net(
    doc: PerfDocument,
    lookup: FootprintLookup,
    net_id: NetId,
    options: AutorouteOptions = DEFAULT_AUTOROUTE_OPTIONS,
) -> AutoroutePlan:
    """Route a single net. Same machinery, so a one-net run and a whole-board run cannot
    disagree about how a connection should be made."""
    return plan_autoroute(doc, lookup, options, only_net_ids=(net_id,))


# ---------------------------------------------------------------------------
# Trying every style and keeping the best
# ---------------------------------------------------------------------------
#
# A routing style is an OPINION about the builder, expressed as a cost table (see
# router.RoutingStyle). Until now the user had to pick one up front and live with it,
# which means guessing -- before seeing a single route -- whether this particular board
# routes better with solder or with wire. That is a question the tool can simply answer by
# trying, because planning is pure and a plan is cheap.
#
# THE TRAP THIS AVOIDS. Each style's plan carries a `total_cost` and comparing those is
# meaningless: they are quoted in different currencies. The `wire` table prices a solder
# step at 4 and an insulated wire at 6, so its plans look cheap BY ITS OWN DEFINITION of
# cheap, and a naive `min(total_cost)` would pick the wire style on every board. Cost is
# what makes each search good at finding a plan; it cannot be what compares two of them.
#
# So the comparison is on PHYSICAL FACTS, measured off the finished plan and identical in
# meaning whichever table produced it.

#: Every style, in the order they are tried. Fixed rather than derived from the Literal so
#: the order -- and therefore the tie-break -- is deterministic and reviewable.
ALL_ROUTING_STYLES: tuple[RoutingStyle, ...] = ("balanced", "solder", "wire", "lead-bend")

#: Weights for the build-effort score below. Each is a claim about what the person holding
#: the iron actually has to do, and each is stated here rather than buried at its use site.
#:
#:   A TRACE is cheap. Drag solder along a row of pads the parts are already sitting in:
#:   position it, solder it, look at it. This is the preferred primitive and the premise
#:   the whole project rests on (PLAN.md Sec 6.1), so it is charged least.
#:
#:   A WIRE is dear, and dear by a FIXED amount before a single millimetre of it exists:
#:   measure, cut, strip both ends, tin them, dress it flat, solder twice, inspect. Pricing
#:   a wire and a trace the same -- which the first version of this did -- undercharges the
#:   one primitive that has real preparation behind it, and no board comparison built on
#:   that is worth reading.
#:
#:   PER MILLIMETRE is the part of a wire that does scale: a 60 mm run across the board is
#:   more to dress and more to go wrong than a 10 mm hop. Trace length is deliberately NOT
#:   charged at all -- length is exactly what a trace is good at.
#:
TRACE_CONDUCTOR_EFFORT = 3.0
WIRE_CONDUCTOR_EFFORT = 10.0
WIRE_MM_EFFORT = 0.08
#:   EVERYTHING ELSE IS PRICED AT THE SEARCH'S OWN RATE. The balanced search already says
#:   what a risky gap, a bend, a hole lain across and a stacking loop are worth against an
#:   insulated wire (``RouterCosts``: 12, 1, 3 and 30 to the wire's 18), and it steers by
#:   those numbers; the comparison converts them at that rate into a wire's 10 here. One
#:   table for all four variants -- the balanced one, never the variant's own -- so this is
#:   still one currency, not the trap above.
#:
#:   RISK is DRC rule R5', a trace running 0.6 mm from a pad of another net and the
#:   commonest way a hand-built board fails: 6.7, two thirds of a wire. It was 3, "a third
#:   of a wire", on the argument that a risky hole is a measurement step in the guide by
#:   comparison time -- which let the comparison overrule the search with a cheaper price
#:   for the very thing the search had gone round. On the NE555 example that picked
#:   lead-bend, 15 DRC warnings and 17 holes to measure, over balanced's 0 and 0, to save
#:   nine wires. At the search's rate risk costs what the search said it does.
#:
#:   BENDS, PINS and ENDS lain across, and LOOPS, are the auto-wire scoreboard's columns
#:   (``wiringstats``), counted on the plan's board: a corner formed with pliers, a joint
#:   hidden under a wire or a wire stacked above another's end, a wire nobody can solder in
#:   order. The comparison did not see them at all, so between two plans of wires it chose
#:   on length alone. The stack's height is not a term: it is made of the ends lain across,
#:   which are, and charging the tallest pile again would count them twice.
_SEARCH_COSTS = costs_for_style("balanced")
_PER_SEARCH_COST = WIRE_CONDUCTOR_EFFORT / _SEARCH_COSTS.insulated_wire_fixed
RISK_HOLE_EFFORT = _SEARCH_COSTS.proximity_risk * _PER_SEARCH_COST
BEND_EFFORT = _SEARCH_COSTS.wire_bend * _PER_SEARCH_COST
OVER_JOINT_EFFORT = _SEARCH_COSTS.wire_over_joint * _PER_SEARCH_COST
LOOP_EFFORT = _SEARCH_COSTS.wire_into_loop * _PER_SEARCH_COST
#:   A FACE CHANGE through a pinless hole is a via to fill and check, at the search's rate
#:   too. Zero on every plan laid on one face, so no comparison made before 0.25 moves.
FACE_CHANGE_EFFORT = _SEARCH_COSTS.face_change * _PER_SEARCH_COST
#:   A DRC WARNING the plan adds is something the builder has to read, judge and usually
#:   act on -- a pure run past the length solder holds, a phenolic pad that will lift --
#:   so it is charged half a wire. R5' (``solder-trace-proximity``) is left out of the
#:   count: every one of those is already a risk hole above, and charging it twice would
#:   make the proximity weight the one number this comparison turns on twice over. An
#:   ERROR a plan adds is not effort at all: see :meth:`VariantScore.key`.
DRC_WARNING_EFFORT = 5.0

#: DRC rules a plan's score does not count again, because the score already counts them.
_SCORED_ELSEWHERE = frozenset({"solder-trace-proximity"})

_WIRE_KINDS = frozenset({"bare-wire", "insulated-wire", "top-jumper"})


@dataclass(frozen=True, slots=True)
class VariantScore:
    """One plan measured in facts, not in the money that produced it."""

    #: Connections the router could not make. Categorical: see :meth:`key`.
    unrouted: int
    risk_holes: int
    #: Split, because a wire and a trace are not the same amount of work -- see the
    #: weights above. A lead bend counts as a trace: there is nothing to cut or strip.
    traces: int
    wires: int
    wire_mm: float
    #: DRC findings the plan ADDS to the board it was planned on, counted per rule -- the
    #: board's own findings are not the plan's doing -- and without the rules counted above.
    #: Zero when the plan was scored without a footprint lookup to run DRC with.
    drc_errors: int = 0
    drc_warnings: int = 0
    #: The scoreboard's columns (``wiringstats.wiring_stats``) on the board the plan makes:
    #: corners in its wires, holes a wire lies across where a pin is and where another
    #: conductor ends, stacking loops, the tallest stack and the pads its runs are soldered
    #: along. Counted on the whole board, so a cost new copper puts on old -- an end under a
    #: wire already there -- is the plan's; the board's own is the same in every variant.
    #: Zero, like the DRC counts, when the plan was scored without a footprint lookup.
    bends: int = 0
    over_pins: int = 0
    over_ends: int = 0
    loops: int = 0
    max_level: int = 0
    trace_pads: int = 0
    #: Holes the plan's copper changes face through (``wiringstats.vias``): zero on one face.
    face_changes: int = 0
    #: Connections of a net that prefers a face laid with none of their copper on it.
    off_face: int = 0

    @property
    def conductors(self) -> int:
        return self.traces + self.wires

    @property
    def effort(self) -> float:
        """What this board costs a person to build, once it is known to be routable."""
        return (
            self.traces * TRACE_CONDUCTOR_EFFORT
            + self.wires * WIRE_CONDUCTOR_EFFORT
            + self.wire_mm * WIRE_MM_EFFORT
            + self.risk_holes * RISK_HOLE_EFFORT
            + self.drc_warnings * DRC_WARNING_EFFORT
            + self.bends * BEND_EFFORT
            + (self.over_pins + self.over_ends) * OVER_JOINT_EFFORT
            + self.loops * LOOP_EFFORT
            + self.face_changes * FACE_CHANGE_EFFORT
        )

    def key(self) -> tuple[int, int, int, int, int, float]:
        """Comparison key. Unrouted connections come FIRST and alone, as a gate rather than
        a term in the sum: a connection the user has to finish by hand is not something to
        be traded against a tidier board elsewhere, and PLAN.md Sec 13 names routing most
        of a board and leaving four impossible connections as the trap every previous
        perfboard autorouter fell into. DRC errors the plan adds come next, as a gate too:
        a board that cannot work is not a cheaper board. Below both, effort decides.

        Three more gates stand between the errors and the effort, in this order. The
        warnings the plan adds and its pads beside another net's: a cheaper board that
        hands its builder a warning is not the better board. Then the holes where a wire
        lies across a pin or another conductor's end, each one a joint the builder must
        solder before laying the wire. They come second and not in one sum with the
        warnings, because a sum lets a plan buy back two of them with a warning, and with
        a face preferred that is a warning bought for the face. Then, where a net prefers
        a face (#14), the connections laid off it: a preference may cost wire and bends,
        never a warning or a wire over a joint. With no preference ``off_face`` is zero on
        every plan.
        """
        warnings = self.risk_holes + self.drc_warnings
        over_joints = self.over_pins + self.over_ends
        return (self.unrouted, self.drc_errors, warnings, over_joints, self.off_face, self.effort)


@dataclass(frozen=True, slots=True)
class AutorouteVariant:
    """One style's attempt, kept whether it won or lost.

    Losers are returned rather than discarded because the user's own preference is a
    legitimate reason to overrule this comparison, and they cannot exercise it against a
    number they were never shown.
    """

    style: RoutingStyle
    plan: AutoroutePlan
    score: VariantScore
    #: Nets this style's plan laid a second time, clear of the holes beside another net it
    #: first ran past (:func:`plan_best_autoroute`); empty for a plan as the style laid it.
    rewired: tuple[NetId, ...] = ()


@dataclass(frozen=True, slots=True)
class BestAutoroute:
    """The winning plan, and every variant that was measured to find it."""

    style: RoutingStyle
    plan: AutoroutePlan
    variants: tuple[AutorouteVariant, ...]

    @property
    def considered(self) -> int:
        return len(self.variants)

    @property
    def rewired(self) -> tuple[NetId, ...]:
        """The winner's nets laid again clear of their risk holes; empty when none were."""
        return next((v.rewired for v in self.variants if v.plan is self.plan), ())


def score_plan(
    plan: AutoroutePlan,
    doc: PerfDocument,
    lookup: FootprintLookup | None = None,
    baseline: Mapping[tuple[str, str], int] | None = None,
) -> VariantScore:
    """Measure a plan in style-independent terms.

    ``doc`` supplies the board, since a length in millimetres depends on its pitch, and is
    the board the plan was made from. With ``lookup``, DRC is run on the plan's preview and
    what it finds beyond ``doc``'s own findings is counted; ``baseline`` is those, from
    :func:`drc_counts`, when the caller scores several plans of one board. The scoreboard's
    columns are measured on the preview too, and need the lookup for the same reason.
    """
    wires = [c for c in plan.conductors if c.kind in _WIRE_KINDS]
    errors = warnings = 0
    if lookup is not None and plan.conductors:
        before = drc_counts(doc, lookup) if baseline is None else baseline
        for (rule, severity), count in drc_counts(plan.document, lookup).items():
            added = count - before.get((rule, severity), 0)
            if added <= 0 or rule in _SCORED_ELSEWHERE:
                continue
            if severity == "error":
                errors += added
            elif severity == "warning":
                warnings += added
    stats = wiring_stats(plan.document, lookup) if lookup is not None else None
    return VariantScore(
        unrouted=plan.summary.links_unrouted,
        risk_holes=plan.summary.risk_holes,
        traces=len(plan.conductors) - len(wires),
        wires=len(wires),
        wire_mm=sum(path_length_mm(c.path, doc.board) for c in wires),
        drc_errors=errors,
        drc_warnings=warnings,
        bends=stats.bends if stats else 0,
        over_pins=stats.over_pins if stats else 0,
        over_ends=stats.over_ends if stats else 0,
        loops=len(stats.loops) if stats else 0,
        max_level=stats.max_level if stats else 0,
        trace_pads=stats.trace_pads if stats else 0,
        face_changes=len(stats.vias) if stats else 0,
        off_face=_links_off_face(plan, doc),
    )


def _links_off_face(plan: AutoroutePlan, doc: PerfDocument) -> int:
    """Connections the plan laid with none of their copper on the face their net prefers."""
    preferring = {net.id: net.preferred_side for net in doc.nets if net.preferred_side}
    return sum(
        1
        for outcome in plan.nets
        if outcome.net_id in preferring
        for routed in outcome.routed
        if routed.conductors
        and all(conductor.side != preferring[outcome.net_id] for conductor in routed.conductors)
    )


def drc_counts(doc: PerfDocument, lookup: FootprintLookup) -> dict[tuple[str, str], int]:
    """How many DRC findings ``doc`` has, by (rule, severity)."""
    counts: dict[tuple[str, str], int] = {}
    for finding in run_drc(doc, lookup):
        key = (finding.rule, finding.severity)
        counts[key] = counts.get(key, 0) + 1
    return counts


def plan_best_autoroute(
    doc: PerfDocument,
    lookup: FootprintLookup,
    options: AutorouteOptions = DEFAULT_AUTOROUTE_OPTIONS,
    only_net_ids: tuple[NetId, ...] | None = None,
    styles: tuple[RoutingStyle, ...] = ALL_ROUTING_STYLES,
    *,
    on_style: Callable[[RoutingStyle, int, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> BestAutoroute:
    """Route the board once per style and keep the plan that is best to build.

    Every style starts from the SAME original document, so the variants are genuine
    alternatives rather than a sequence of edits, and each runs the ordinary planner --
    criticality order, rip-up and retry, chain against rail -- so a variant is exactly what
    the user would have got by choosing that style by hand.

    ``options.router`` supplies the flags a style does not set (search ceiling, crossing
    policy, top jumpers); the style replaces the cost table and the flags it implies. That
    keeps a user's "never use a top jumper" honoured across all four variants instead of
    being silently reset by the sweep.

    Deterministic: fixed style order, and ties fall to the earlier style in that order --
    so ``balanced`` wins a dead heat and this reduces to today's behaviour when nothing
    beats it.

    ``on_style(style, index, total)`` is told each style just before it is wired, ``index``
    counting from 1, for a progress label: four plans of a large board are seconds each,
    and "the solder style, 2 of 4" is what makes them read as progress. It is called on
    whatever thread runs this, so a window's callback is a plain assignment its label
    reads back, as ``boardfit.choose_board``'s ``on_trial`` is. ``should_stop`` is asked
    between styles, never during one -- a plan has no stop of its own -- and once it says
    so the best of the styles already wired is kept; the first is always wired, so there is
    always a plan. Styles run one after another in this process: the four plans are not
    put on the placer's worker pool, whose mapper hands results back only when every job
    is done, which is the progress this exists to show.

    One more plan is tried after the styles: the one that is least work to build, with
    the nets that ran beside another net's pad laid again in its own style, clear of those
    holes (:func:`_rewired_clear`). A style routes each net once, in an order, and a net
    laid early does not know the pad a later net will need; laid again with the rest of
    the board in place, a wire usually finds a way past. It competes on the same key, and
    when it wins it takes its style's place among the variants, so there is still one
    variant per style and ``rewired`` names what was laid again. It costs nothing on a
    board whose cheapest plan runs past no pad of another net.
    """
    variants: list[AutorouteVariant] = []
    baseline = drc_counts(doc, lookup)
    tried = styles or ALL_ROUTING_STYLES
    for index, style in enumerate(tried, 1):
        if variants and should_stop is not None and should_stop():
            break
        if on_style is not None:
            on_style(style, index, len(tried))
        router = options_for_style(style, options.router)
        plan = plan_autoroute(
            doc, lookup, dataclasses.replace(options, router=router), only_net_ids
        )
        variants.append(
            AutorouteVariant(
                style=style, plan=plan, score=score_plan(plan, doc, lookup, baseline)
            )
        )

    if should_stop is None or not should_stop():
        repaired = _rewired_clear(doc, lookup, options, variants, baseline)
        if repaired is not None:
            index = next(i for i, v in enumerate(variants) if v.style == repaired.style)
            # Only a strict win replaces the plan the style laid: a tie keeps it.
            if repaired.score.key() < variants[index].score.key():
                variants[index] = repaired

    # min() is stable, so an exact tie keeps the earliest style tried.
    winner = min(variants, key=lambda variant: variant.score.key())
    return BestAutoroute(
        style=winner.style, plan=winner.plan, variants=tuple(variants)
    )


def _effort_key(score: VariantScore) -> tuple[int, int, int, float]:
    """The sweep's key with the warning and joint gates taken out: least work, routed."""
    return (score.unrouted, score.drc_errors, score.off_face, score.effort)


def _rewired_clear(
    doc: PerfDocument,
    lookup: FootprintLookup,
    options: AutorouteOptions,
    variants: Sequence[AutorouteVariant],
    baseline: Mapping[tuple[str, str], int],
) -> AutorouteVariant | None:
    """The least-work variant with its warned nets laid again clear of their risk holes.

    The nets whose routes ran beside another net's pad keep nothing of theirs; every other
    net keeps its copper exactly as the style laid it, and the warned ones are planned
    again on that board, in the same style, with the holes they were warned about kept
    clear (``RouterOptions.avoid_holes``). Built from ``doc`` as one batch of new copper,
    like any plan, so its preview is what committing it makes. None when that plan runs
    past no other net's pad, or when no variant routed anything.
    """
    first = min(variants, key=lambda variant: _effort_key(variant.score))
    risky = {
        outcome.net_id: tuple(hole for routed in outcome.routed for hole in routed.risk_holes)
        for outcome in first.plan.nets
    }
    risky = {net_id: holes for net_id, holes in risky.items() if holes}
    if not risky:
        return None
    kept = tuple(c for c in first.plan.conductors if c.net_id not in risky)
    board, failed = _apply_candidate(doc, kept, _fresh_ctx(doc))
    if failed is not None:
        return None
    router = options_for_style(first.style, options.router)
    router = dataclasses.replace(
        router,
        avoid_holes=router.avoid_holes + tuple(h for holes in risky.values() for h in holes),
    )
    again = plan_autoroute(
        board, lookup, dataclasses.replace(options, router=router), tuple(risky)
    )
    conductors = kept + again.conductors
    document, failed = _apply_candidate(doc, conductors, _fresh_ctx(doc))
    if failed is not None:
        return None
    laid_again = {outcome.net_id: outcome for outcome in again.nets}
    outcomes = tuple(laid_again.get(outcome.net_id, outcome) for outcome in first.plan.nets)
    plan = _plan_from(
        document, conductors, outcomes, first.plan.summary.passes + again.summary.passes
    )
    return AutorouteVariant(
        style=first.style,
        plan=plan,
        score=score_plan(plan, doc, lookup, baseline),
        rewired=tuple(net.id for net in doc.nets if net.id in risky),
    )


def describe_best(best: BestAutoroute) -> str:
    """One line per style tried, cheapest first, saying what each would cost to build.

    Printed rather than summarised because the winner is chosen on a judgement the user is
    entitled to disagree with -- and a tool that says only "I picked solder" gives them
    nothing to disagree with.
    """
    lines = [
        f"{best.style} wins on {best.considered} variant"
        f"{'' if best.considered == 1 else 's'} tried"
    ]
    for variant in sorted(best.variants, key=lambda v: v.score.key()):
        score = variant.score
        mark = "*" if variant.style == best.style else " "
        unrouted = f"{score.unrouted} UNROUTED, " if score.unrouted else ""
        lines.append(
            f"  {mark} {variant.style:<10} {unrouted}"
            f"{variant.plan.summary.links_routed} routed, "
            f"{score.traces} trace{'' if score.traces == 1 else 's'}, "
            f"{score.wires} wire{'' if score.wires == 1 else 's'} ({score.wire_mm:.0f} mm), "
            # ASCII only: this line goes to the headless CLI, and a console on a Windows
            # code page raises UnicodeEncodeError on a character it cannot map rather than
            # dropping it -- which turns a report into a crash.
            f"{score.risk_holes} risk hole{'' if score.risk_holes == 1 else 's'}"
            + _drc_added(score)
            + _lain_across(score)
            + f"  -> effort {score.effort:.0f}"
            + _rewired_said(variant)
        )
    return "\n".join(lines)


def _rewired_said(variant: AutorouteVariant) -> str:
    """"; 2 nets laid again clear of another net's pads" for a variant that was."""
    count = len(variant.rewired)
    if not count:
        return ""
    return f"; {count} net{'' if count == 1 else 's'} laid again clear of another net's pads"


def _lain_across(score: VariantScore) -> str:
    """", 12 bends, 3 over pins, 1 over ends" -- the scoreboard's columns a plan has, and
    nothing for one with none of them."""
    parts = [
        f"{count} {name}"
        for count, name in (
            (score.bends, "bend" if score.bends == 1 else "bends"),
            (score.over_pins, "over pins"),
            (score.over_ends, "over ends"),
            (score.loops, "LOOP" if score.loops == 1 else "LOOPS"),
        )
        if count
    ]
    return "".join(", " + part for part in parts)


def _drc_added(score: VariantScore) -> str:
    """", 2 DRC warnings" for a plan that adds some, and nothing for one that adds none, so
    a report on a plan DRC is content with reads as it always did."""
    parts = []
    if score.drc_errors:
        parts.append(f"{score.drc_errors} DRC error{'' if score.drc_errors == 1 else 's'}")
    if score.drc_warnings:
        parts.append(f"{score.drc_warnings} DRC warning{'' if score.drc_warnings == 1 else 's'}")
    return "".join(", " + part for part in parts)


@dataclass(frozen=True, slots=True)
class ReroutePlan:
    """Rip up a net's existing copper and route it again from nothing.

    WHY THIS EXISTS AS A SEPARATE THING FROM ``plan_autoroute``.

    Autoroute only ADDS. It looks at what is still unconnected and connects it, which is
    the right behaviour when a board is half finished and the wrong one after a part has
    moved: the copper laid for the old position still joins the right pins, so it is
    neither stale nor redundant nor a DRC violation -- it simply describes a board that
    no longer exists, and the router adds more copper alongside it. Measured on the NE555
    fixture: routed fresh it takes 14 conductors; move one resistor and autoroute again
    and it is 16, none of which can be removed without disconnecting something. Routed
    again from scratch after the move it is 14.

    So the only way back to a clean board is to rip up and re-plan, and that is a
    different user intention from "finish the routing" -- it discards work. It gets its
    own function, its own command and its own menu entry rather than quietly becoming
    what Ctrl+R does.

    WHAT IT WILL REMOVE: conductors whose ``net_id`` names one of the nets being
    re-routed. That claim is the conductor saying "I am part of this net's routing", so
    replacing that routing replaces it. Copper with NO net_id is never touched -- that is
    hand-drawn work, which makes no claim this function could act on, and unpicking it
    would be exactly the wrong behaviour.
    """

    document: PerfDocument
    #: Conductors to delete. Empty means nothing was ripped up.
    remove_ids: tuple[ConductorId, ...]
    conductors: tuple[NewConductor, ...]
    nets: tuple[NetOutcome, ...]
    summary: AutorouteSummary
    label: str

    def payload(self) -> ReplaceConductorsPayload:
        """The one command that commits this plan, as a single undo step."""
        return ReplaceConductorsPayload(
            remove_ids=self.remove_ids, conductors=self.conductors, label=self.label
        )

    @property
    def is_empty(self) -> bool:
        return not self.remove_ids and not self.conductors


def plan_reroute(
    doc: PerfDocument,
    lookup: FootprintLookup,
    only_net_ids: tuple[NetId, ...] | None = None,
    options: AutorouteOptions = DEFAULT_AUTOROUTE_OPTIONS,
    avoid_holes: tuple[HoleCoord, ...] = (),
) -> ReroutePlan:
    """Rip up the routing of every net (or just ``only_net_ids``) and plan it again.

    ``avoid_holes`` are kept clear by everything the new plan lays, where a connection does
    not start or end (``RouterOptions.avoid_holes``): with :func:`holes_to_avoid` it is
    "wire this again without that wire", where planning again with the same settings
    would lay the same copper back.
    """
    if avoid_holes:
        options = dataclasses.replace(
            options,
            router=dataclasses.replace(
                options.router, avoid_holes=options.router.avoid_holes + avoid_holes
            ),
        )
    targets = {net.id for net in doc.nets}
    if only_net_ids is not None:
        targets &= set(only_net_ids)

    remove_ids = tuple(
        sorted(c.id for c in doc.conductors if c.net_id is not None and c.net_id in targets)
    )
    stripped = dataclasses.replace(
        doc, conductors=tuple(c for c in doc.conductors if c.id not in set(remove_ids))
    )

    plan = plan_autoroute(stripped, lookup, options, only_net_ids=only_net_ids)
    names = [net.name for net in doc.nets if net.id in targets]
    label = (
        f"Re-route {count_noun(len(names), 'net')}"
        if len(names) != 1
        else f"Re-route {names[0]}"
    )
    return ReroutePlan(
        document=plan.document,
        remove_ids=remove_ids,
        conductors=plan.conductors,
        nets=plan.nets,
        summary=plan.summary,
        label=label,
    )


def holes_to_avoid(
    doc: PerfDocument, lookup: FootprintLookup, conductor_id: ConductorId
) -> tuple[HoleCoord, ...]:
    """The holes a conductor runs through or lies across, for wiring its net again without it.

    Its two ends are left out, and so is every pin of its own net: those are where the
    net has to arrive, and a plan kept off them could wire nothing. Everything else under
    its path -- a trace's pads, the holes a wire lies over, a corner -- is what a new plan
    passed to :func:`plan_reroute` keeps clear of, so it cannot lay the same copper back.
    Raises ``KeyError`` for an id the document does not have.
    """
    conductor = next((c for c in doc.conductors if c.id == conductor_id), None)
    if conductor is None:
        raise KeyError(conductor_id)
    keep: set[str] = {hole_key(conductor.path[0]), hole_key(conductor.path[-1])}
    if conductor.net_id is not None:
        entry = net_ratsnest(doc, lookup, conductor.net_id)
        if entry is not None:
            keep.update(hole_key(hole) for hole in entry.pin_holes)
    seen: dict[str, HoleCoord] = {}
    for start, stop in zip(conductor.path, conductor.path[1:], strict=False):
        for hole in holes_under_line(start, stop):
            key = hole_key(hole)
            if key not in keep:
                seen.setdefault(key, hole)
    return tuple(seen.values())


def _count(count: int, one: str, many: str) -> str:
    """``count`` and its noun said once: "1 connection", "3 connections". The engine has
    no language of its own, and "(s)" read like a form to fill in."""
    return f"{count} {one if count == 1 else many}"


def describe_reroute(plan: ReroutePlan) -> str:
    """One line for a status bar, leading with what was thrown away."""
    if plan.is_empty:
        return "Nothing to re-route"
    parts = [_count(len(plan.remove_ids), "old conductor", "old conductors") + " removed"]
    parts.append(_count(plan.summary.links_routed, "connection", "connections") + " wired again")
    if plan.summary.links_unrouted:
        parts.append(f"{plan.summary.links_unrouted} could not be wired")
    net_count = len(plan.conductors)
    parts.append(_count(net_count, "conductor", "conductors") + " now")
    # ", ", not " · ": these lines go to the headless CLI, and a console on a Windows
    # code page raises UnicodeEncodeError on a character it cannot map rather than
    # dropping it -- which turns a report into a crash. Same rule as describe_best above.
    return ", ".join(parts)


# ---------------------------------------------------------------------------
# One ordering attempt
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Attempt:
    document: PerfDocument
    conductors: tuple[NewConductor, ...]
    outcomes: tuple[NetOutcome, ...]
    pass_number: int


def _route_in_order(
    doc: PerfDocument,
    lookup: FootprintLookup,
    order: tuple[NetId, ...],
    options: AutorouteOptions,
    pass_number: int,
) -> _Attempt:
    """Route every net once, in the given order, against a document that grows as it goes.

    Starts from the ORIGINAL document every time, which is what makes a retry a genuine
    rip-up of the previous plan rather than an addition to it.
    """
    working = doc
    planned: list[NewConductor] = []
    outcomes: dict[NetId, NetOutcome] = {}

    for net_id in order:
        entry = net_ratsnest(working, lookup, net_id)
        if entry is None:
            continue

        # Two ways to route a net, scored against each other (PLAN.md Sec 6.1-6.2). Both
        # start from the same document AND from the same id counter, so the strategy that
        # loses leaves no trace -- see _fresh_ctx for why that matters to the caller.
        candidates = [_chain_net(working, lookup, net_id, options, _fresh_ctx(working))]
        # A RAIL IS A SOLDER CONCEPT, so a builder who has committed to wire does not get
        # one. It is a trace along a row that every pin on the way past is soldered into --
        # a wire cannot do that, it touches only its two ends. This is the one place a
        # preference has to be honoured OUTSIDE route_connection's candidate sort, because
        # _rail_net reaches past `result.best` to pick a contacting strategy itself; without
        # this, "route everything with wire" still came back with solder rails in it.
        if options.router.prefer != "wire":
            rail = _rail_net(working, lookup, net_id, entry, options, _fresh_ctx(working))
            if rail is not None:
                candidates.append(rail)
        chosen = min(candidates, key=lambda plan: (plan.failures, plan.score(options)))

        working = chosen.document
        planned.extend(chosen.conductors)
        outcomes[net_id] = NetOutcome(
            net_id=entry.net_id,
            net_name=entry.net_name,
            net_class=entry.net_class,
            routed=tuple(chosen.routed),
            unrouted=tuple(chosen.unrouted),
            unresolved_pins=entry.unresolved_pins,
        )

    # Reported in document order, not routing order: a user reading the report wants it to
    # line up with their netlist, and the order work happened in is an implementation
    # detail already visible in the undo label.
    ordered = tuple(outcomes[net.id] for net in doc.nets if net.id in outcomes)
    return _Attempt(
        document=working,
        conductors=tuple(planned),
        outcomes=ordered,
        pass_number=pass_number,
    )


# ---------------------------------------------------------------------------
# Routing one net: two competing strategies
# ---------------------------------------------------------------------------


def _pin_identity(doc: PerfDocument, pin: PhysicalPinRef) -> tuple[str, str] | None:
    """``(component_id, pin_number)`` for a ratsnest pin, or None if it is not placed.

    The ratsnest names pins by REFERENCE ("R1") because that is what a netlist says; a
    lead-bend conductor names them by component ID because that is what survives a
    rename. This is the one place the two meet.
    """
    for component in doc.components:
        if component.ref == pin.component_ref:
            return component.id, pin.pin
    return None


def _fresh_ctx(doc: PerfDocument) -> CommandContext:
    """An id source seeded from ``doc``, for exploring ONE candidate.

    Deliberately per candidate rather than one shared counter for the whole run. A shared
    counter would be consumed by the strategies that lose, so the surviving conductors
    would carry ids with gaps in them -- and the preview document would then disagree with
    the document a real ``conductor.addMany`` produces, which is precisely the promise
    ``AutoroutePlan`` makes. Seeding each candidate from the current working document means
    the winner's ids are exactly the ones the bus will assign.
    """
    return CommandContext(next_id=create_document_id_generator(doc))


@dataclass(frozen=True, slots=True)
class _NetPlan:
    """One way of routing one net, ready to be compared with another."""

    document: PerfDocument
    conductors: tuple[NewConductor, ...]
    routed: tuple[RoutedLink, ...]
    unrouted: tuple[UnroutedLink, ...]

    @property
    def failures(self) -> int:
        return len(self.unrouted)

    def score(self, options: AutorouteOptions) -> float:
        """Router cost plus a charge per separate conductor.

        Without the second term the comparison is not a comparison at all: four short
        traces always beat one rail on solder alone, because solder is exactly what a
        short trace uses least of. The per-conductor charge is what encodes the thing a
        builder knows -- one long run is less work, and less to get wrong, than four
        short ones (PLAN.md Sec 6.1).
        """
        return sum(item.cost for item in self.routed) + options.conductor_penalty * len(
            self.conductors
        )


def _apply_candidate(
    doc: PerfDocument, conductors: tuple[NewConductor, ...], ctx: CommandContext
) -> tuple[PerfDocument, str | None]:
    """Apply a candidate's conductors, or report why they could not be applied.

    Staged onto a local document and only returned on success, so a candidate carrying
    several conductors can never leave the caller's document holding half of them.
    """
    staged = doc
    for spec in conductors:
        try:
            staged = add_conductor.apply(staged, AddConductorPayload(conductor=spec), ctx)
        except CommandError as err:
            # The router should only ever produce dispatchable conductors, so this is a bug
            # rather than a routing outcome -- but reporting it as an unrouted connection
            # keeps the planner honest instead of losing a whole board's plan to it.
            return doc, f"[{err.code}] {err.message}"
    return staged, None


def _chain_net(
    doc: PerfDocument,
    lookup: FootprintLookup,
    net_id: NetId,
    options: AutorouteOptions,
    ctx: CommandContext,
) -> _NetPlan:
    """Route the net one ratsnest link at a time, shortest first.

    The ratsnest is recomputed after every route, not planned once up front. Two reasons,
    and the second is the interesting one:
      - An earlier net's copper may have merged two of this net's pins, so a link planned
        up front could already be redundant.
      - A trace laid through this net's own pin holes picks those pins up as it goes (see
        ``router.RouteRequest.net_holes``), so one route can close several links at once.
        Only a fresh ratsnest knows which are left; a pre-planned list would lay a
        redundant conductor for each.
    """
    working = doc
    routed: list[RoutedLink] = []
    unrouted: list[UnroutedLink] = []
    conductors: list[NewConductor] = []
    # Pin pairs already attempted and refused. A retry would be handed the identical board
    # and give the identical answer, so this is both the loop's progress guarantee and the
    # reason it cannot spin: every iteration either routes something (shrinking the
    # ratsnest) or adds a pair here, and pairs are finite.
    refused: set[tuple[PhysicalPinRef, PhysicalPinRef]] = set()

    while True:
        current = net_ratsnest(working, lookup, net_id)
        if current is None:
            break
        # Shortest first: a short hop has few alternatives and should claim its ground
        # before a long run, which has many, spends the same board getting there.
        pending = sorted(
            (link for link in current.links if (link.a, link.b) not in refused),
            key=lambda item: (item.length_mm, item.a, item.b),
        )
        if not pending:
            break
        link = pending[0]

        result = route_connection(
            working,
            lookup,
            RouteRequest(
                from_=link.from_,
                to=link.to,
                net_id=link.net_id,
                net_holes=current.pin_holes,
                # Only the caller knows which component's pin this is, and a lead bend has
                # to name whose leg it folds.
                from_pin=_pin_identity(working, link.a),
            ),
            options.router,
            best_only=True,
        )
        if not result.ok or result.best is None:
            refused.add((link.a, link.b))
            unrouted.append(
                UnroutedLink(link=link, reason=result.reason or "The router found no route.")
            )
            continue

        best = result.best
        staged, failure = _apply_candidate(working, best.conductors, ctx)
        if failure is not None:
            refused.add((link.a, link.b))
            unrouted.append(UnroutedLink(link=link, reason=failure))
            continue

        working = staged
        conductors.extend(best.conductors)
        routed.append(
            RoutedLink(
                link=link,
                strategy=best.strategy,
                cost=best.cost,
                explanation=best.explanation,
                risk_holes=best.risk_holes,
                conductors=best.conductors,
            )
        )

    return _NetPlan(
        document=working,
        conductors=tuple(conductors),
        routed=tuple(routed),
        unrouted=tuple(unrouted),
    )


def _rail_net(
    doc: PerfDocument,
    lookup: FootprintLookup,
    net_id: NetId,
    entry: NetRatsnest,
    options: AutorouteOptions,
    ctx: CommandContext,
) -> _NetPlan | None:
    """Lay one rail along the axis most of this net's pins already share, then chain the rest.

    This is PLAN.md Sec 6.2's bus strategy, and it is how a person wires ground on
    perfboard: run a trace along the row, and let every pin on that row get soldered into
    it on the way past. Returns None when there is no rail to build -- too few pins left,
    no shared axis, or the router could not produce a *trace* along it (a wire would only
    join the two ends, which is not a rail at all).
    """
    if entry.group_count < options.rail_min_fanout:
        return None
    axis = _best_rail_axis(entry.pin_holes)
    if axis is None:
        return None
    start, end = axis

    result = route_connection(
        doc,
        lookup,
        RouteRequest(
            from_=start, to=end, net_id=net_id, net_holes=entry.pin_holes,
            from_pin=_pin_identity(doc, entry.links[0].a) if entry.links else None,
        ),
        options.router,
    )
    if not result.ok:
        return None
    # Deliberately not `result.best`: the cheapest candidate for a long run is usually a
    # bare wire, which contacts only its ends. `alternatives` exists for exactly this
    # ("use a wire instead", read backwards), so the rail picks the cheapest candidate that
    # actually contacts what it crosses.
    rail = next((c for c in result.alternatives if c.strategy in RAIL_STRATEGIES), None)
    if rail is None:
        return None

    staged, failure = _apply_candidate(doc, rail.conductors, ctx)
    if failure is not None:
        return None

    rail_step = RoutedLink(
        link=_rail_link(entry, start, end, doc),
        strategy=rail.strategy,
        cost=rail.cost,
        explanation=f"{entry.net_name} rail: {rail.explanation}",
        risk_holes=rail.risk_holes,
        conductors=rail.conductors,
    )

    # Whatever the rail did not reach is ordinary work: stubs from the remaining pins to
    # the rail, which the chain strategy already handles (the rail is now copper on this
    # net, and a pin already on it is a legal endpoint).
    rest = _chain_net(staged, lookup, net_id, options, ctx)
    return _NetPlan(
        document=rest.document,
        conductors=rail.conductors + rest.conductors,
        routed=(rail_step, *rest.routed),
        unrouted=rest.unrouted,
    )


def _best_rail_axis(pin_holes: tuple[HoleCoord, ...]) -> tuple[HoleCoord, HoleCoord] | None:
    """The two extreme pins of the row or column holding the most of this net's pins.

    Whichever line already carries the most pins is the one a rail collects the most from,
    which is the practical reading of PLAN.md Sec 6.2's "median axis". Rows are preferred
    over columns and lower indices over higher ones purely so the choice is reproducible.
    """
    if len(pin_holes) < 2:
        return None

    by_row: dict[int, list[HoleCoord]] = {}
    by_col: dict[int, list[HoleCoord]] = {}
    for hole in pin_holes:
        by_row.setdefault(hole.row, []).append(hole)
        by_col.setdefault(hole.col, []).append(hole)

    best: tuple[int, int, int, HoleCoord, HoleCoord] | None = None
    for is_column, groups, sort_key in (
        (0, by_row, lambda h: h.col),
        (1, by_col, lambda h: h.row),
    ):
        for index in sorted(groups):
            members = sorted(groups[index], key=sort_key)
            if len(members) < 2:
                continue
            # Negated count so more pins sorts first, then rows before columns, then the
            # lower line index.
            candidate = (-len(members), is_column, index, members[0], members[-1])
            if best is None or candidate[:3] < best[:3]:
                best = candidate

    if best is None:
        return None
    return best[3], best[4]


def _rail_link(
    entry: NetRatsnest, start: HoleCoord, end: HoleCoord, doc: PerfDocument
) -> RatsnestLink:
    """A link describing the rail's span, for the rail's ``RoutedLink`` to point at.

    A rail's two ends are usually NOT one of the ratsnest's own links: the spanning tree
    joins nearest neighbours, while a rail deliberately spans the whole row. So this
    describes the span the rail actually covers rather than misattributing it to a link
    the planner did not route.
    """
    return RatsnestLink(
        net_id=entry.net_id,
        net_name=entry.net_name,
        net_class=entry.net_class,
        a=_pin_label(entry, start, board=doc.board),
        b=_pin_label(entry, end, board=doc.board),
        from_=start,
        to=end,
        length_mm=path_length_mm((start, end), doc.board),
    )


def _pin_label(entry: NetRatsnest, hole: HoleCoord, *, board: Board | None) -> PhysicalPinRef:
    """Which pin sits at a rail end, for reporting.

    The ratsnest carries holes and, separately, the pins of each link, so a pin name is
    recovered from whichever link touches this hole. When none does -- possible, since a
    rail end need not be a link end -- the hole reference stands in. This is a LABEL for a
    human and the build guide, never an identity anything resolves a pin by.
    """
    for link in entry.links:
        if link.from_ == hole:
            return link.a
        if link.to == hole:
            return link.b
    return PhysicalPinRef(component_ref=format_hole(hole, board), pin="")


# ---------------------------------------------------------------------------
# Ordering
# ---------------------------------------------------------------------------


def _nets_to_route(doc: PerfDocument, only_net_ids: tuple[NetId, ...] | None) -> tuple[NetId, ...]:
    if only_net_ids is None:
        return tuple(net.id for net in doc.nets)
    wanted = set(only_net_ids)
    return tuple(net.id for net in doc.nets if net.id in wanted)


def _criticality_order(doc: PerfDocument, wanted: tuple[NetId, ...]) -> tuple[NetId, ...]:
    """Ground, then power, then descending fan-out, then name (PLAN.md Sec 6.2).

    Name last purely as a tie-break, so two same-class same-size nets always come out in
    the same order and a plan is reproducible.
    """
    by_id = {net.id: net for net in doc.nets}
    return tuple(
        sorted(
            wanted,
            key=lambda net_id: (
                NET_CLASS_PRIORITY.get(by_id[net_id].net_class, len(NET_CLASS_PRIORITY)),
                -len(by_id[net_id].nodes),
                by_id[net_id].name,
                net_id,
            ),
        )
    )


def _preferring_first(doc: PerfDocument, order: tuple[NetId, ...]) -> tuple[NetId, ...]:
    """``order`` with the nets that prefer a face moved up behind ground, keeping their
    order otherwise: a preference is easiest to keep while the board is still empty.
    Ground stays first, preferring a face or not, because everything else connects to it."""
    by_id = {net.id: net for net in doc.nets}

    def rank(net_id: NetId) -> int:
        net = by_id[net_id]
        if net.net_class == "ground":
            return 0
        return 1 if net.preferred_side is not None else 2

    return tuple(sorted(order, key=rank))


def _committed_to_solder(options: AutorouteOptions) -> bool:
    """Whether every connection has to be a trace, or wants to be one badly enough that a
    wire is a failure rather than a price: a solder or lead-bend preference, or a crossing
    policy that allows no wire at all."""
    router = options.router
    return router.prefer in SOLDER_PREFERENCES or router.crossing_policy == "refuse"


def _starting_orders(
    doc: PerfDocument,
    lookup: FootprintLookup,
    wanted: tuple[NetId, ...],
    options: AutorouteOptions,
) -> tuple[tuple[NetId, ...], ...]:
    """The orders a plan starts from: criticality alone, unless the builder is committed
    to solder, and then criticality, its reverse, and the shortest nets first.

    Criticality puts ground and power down first, and for a builder who may use wire that
    is right -- a signal that meets a rail crosses it with a wire at the price of any other
    wire. A builder committed to solder has no such way across. A TRACE CANNOT CROSS A
    TRACE, so a rail laid first is a wall: every signal on the far side of it either hops
    it with a jumper they did not want, or, when no wire is allowed at all, is not routed.

    No single order wins, so the plan is the best of them. Measured over the six examples
    and fifteen fixtures in solder style, with bends priced (``RouterCosts.trace_bend``):
    60 jumpers where criticality alone was tried, 51 now -- ne555 goes from 4 to 1,
    lpb1-booster from 5 to 2 -- and `dense` stays as it was, because criticality is the
    best order for it. With no wire allowed at all, 34 connections left unrouted become 27.
    No board is worse on any of the three counts, and it cannot be: the other orders are
    tried AFTER the usual rip-up from criticality and replace its plan only when they beat it.

    For "balanced" and "wire" the other two orders found nothing, and the placer prices
    every candidate placement through a balanced plan, so they keep the one order they had
    -- which is also what keeps every golden route and the guide's own golden where it is.
    """
    critical = _criticality_order(doc, wanted)
    if has_component_side_copper(doc.board) and (
        options.router.faces == "both" or any(net.preferred_side == "top" for net in doc.nets)
    ):
        critical = _preferring_first(doc, critical)
    if not _committed_to_solder(options):
        return (critical,)
    position = {net_id: index for index, net_id in enumerate(critical)}
    length = {entry.net_id: sum(link.length_mm for link in entry.links) for entry in ratsnest(doc, lookup)}
    shortest = tuple(sorted(wanted, key=lambda net_id: (length.get(net_id, 0.0), position[net_id])))
    return tuple(dict.fromkeys((critical, critical[::-1], shortest)))


def _another_order_could_help(attempt: _Attempt) -> bool:
    """Whether a plan leaves anything a different starting order could improve on: a
    connection left unrouted, or a wire in a board meant to be built without one."""
    return any(outcome.unrouted for outcome in attempt.outcomes) or any(
        conductor.kind in _WIRE_KINDS for conductor in attempt.conductors
    )


def _build_key(attempt: _Attempt, doc: PerfDocument) -> tuple[int, int, int, float]:
    """``VariantScore.key`` for an attempt, with the wires before the effort: unrouted
    connections first, then the wires on a board meant to be built without one, then what
    the board costs a person to build.

    Two starting orders are compared on this rather than on ``_rank``'s router cost for the
    reason ``plan_best_autoroute`` compares styles on it. A style's cost table is a lever
    that steers the search, and under the solder table two hops can come out cheaper than
    one because the traces around them are shorter -- on ``dense`` the router's cost picks
    the plan with two jumpers where the builder is better off with one.

    The wires come before the effort because taking them off is what the other orders are
    for (:func:`_another_order_could_help`), and only a builder committed to solder is given
    them. What a risky gap is worth against a wire is the exchange rate the sweep argues
    between styles, at the balanced search's rate; this builder settled it by choosing
    solder, whose table prices a risky gap at 2 and a hop at 16. Ranked on the effort alone,
    the golden NE555 went back to four jumpers over the ground rail to save eight risky
    holes.
    """
    score = score_plan(_to_plan(attempt, attempt.pass_number), doc)
    return (score.unrouted, score.drc_errors, score.wires, score.effort)


def _nets_to_promote(attempt: _Attempt) -> tuple[NetId, ...]:
    """Nets worth trying earlier: any that failed, or that settled for a fallback strategy."""
    return tuple(
        outcome.net_id
        for outcome in attempt.outcomes
        if outcome.unrouted
        or any(routed.strategy in FALLBACK_STRATEGIES for routed in outcome.routed)
    )


def _promote(order: tuple[NetId, ...], troubled: tuple[NetId, ...]) -> tuple[NetId, ...]:
    """Move the troubled nets to the front, preserving relative order within both halves."""
    promote = set(troubled)
    front = [net_id for net_id in order if net_id in promote]
    back = [net_id for net_id in order if net_id not in promote]
    return tuple(front + back)


def _rank(attempt: _Attempt) -> tuple[int, float, int]:
    """Comparison key for picking the best pass: fewest failures, then cheapest.

    Cost is the router's own quality metric and already prices fallback strategies and
    R5' proximity risk, so there is no need to weigh those separately here. The pass
    number breaks exact ties towards the earlier pass, which keeps the choice stable.
    """
    unrouted = sum(len(outcome.unrouted) for outcome in attempt.outcomes)
    cost = sum(routed.cost for outcome in attempt.outcomes for routed in outcome.routed)
    return (unrouted, cost, attempt.pass_number)


#: Times the plan's wires are laid again at most (``_relay_wires``). Every board measured
#: settles in two: the second sweep moves nothing, and
#: ``test_laying_the_wires_again_leaves_no_wire_a_cheaper_path`` holds random boards to that.
RELAY_SWEEPS = 2


def _relay_wires(
    attempt: _Attempt, doc: PerfDocument, lookup: FootprintLookup, options: AutorouteOptions
) -> _Attempt:
    """Every wire laid along the grid laid again, in plan order, against the finished plan.

    A wire is routed against the board as it was when its turn came. The wires laid after
    it were not there: the holes they lie across and along, and the loops their paths would
    close, were priced on THEM, from the far side, with this wire already in the way. Laid
    again with the whole plan on the board, the first wire gets the same say. A wire moves
    only when the same search finds it a strictly cheaper path against all the others
    (``router.relay_grid_wire``), and nothing else in the plan changes: the same wires
    between the same holes, of the same kinds and in the same order, so the ids the bus will
    assign are the ones the preview holds. A link that moved carries its new price -- on the
    finished board, which counts what the first price could not see -- and its new
    explanation.
    """
    if options.router.wire_path not in ("grid", "l-bend") or not attempt.conductors:
        return attempt
    base = len(doc.conductors)
    preview = attempt.document
    if len(preview.conductors) != base + len(attempt.conductors):
        return attempt
    specs = list(attempt.conductors)
    relaid: dict[int, RouteCandidate] = {}
    for _sweep in range(RELAY_SWEEPS):
        moved = False
        for index, spec in enumerate(specs):
            if not isinstance(spec, NewWireConductor) or spec.kind == "top-jumper":
                continue
            if spec.side != "bottom":
                continue
            at = base + index
            without = dataclasses.replace(
                preview, conductors=preview.conductors[:at] + preview.conductors[at + 1 :]
            )
            candidate = relay_grid_wire(
                without,
                lookup,
                RouteRequest(from_=spec.path[0], to=spec.path[-1], net_id=spec.net_id),
                spec.kind,
                spec.path,
                options.router,
            )
            if candidate is None:
                continue
            path = candidate.conductors[0].path
            specs[index] = dataclasses.replace(spec, path=path)
            placed = preview.conductors[at]
            preview = dataclasses.replace(
                preview,
                conductors=(
                    *preview.conductors[:at],
                    dataclasses.replace(placed, path=path),
                    *preview.conductors[at + 1 :],
                ),
            )
            relaid[index] = candidate
            moved = True
        if not moved:
            break
    if not relaid:
        return attempt
    where = {id(spec): index for index, spec in enumerate(attempt.conductors)}

    def again(routed: RoutedLink) -> RoutedLink:
        if len(routed.conductors) != 1:
            return routed
        index = where.get(id(routed.conductors[0]))
        if index is None or index not in relaid:
            return routed
        candidate = relaid[index]
        return dataclasses.replace(
            routed,
            cost=candidate.cost,
            explanation=candidate.explanation,
            conductors=(specs[index],),
        )

    outcomes = tuple(
        dataclasses.replace(outcome, routed=tuple(again(routed) for routed in outcome.routed))
        for outcome in attempt.outcomes
    )
    return dataclasses.replace(
        attempt, document=preview, conductors=tuple(specs), outcomes=outcomes
    )


# ---------------------------------------------------------------------------
# Result assembly
# ---------------------------------------------------------------------------


def _to_plan(attempt: _Attempt, passes: int) -> AutoroutePlan:
    return _plan_from(attempt.document, attempt.conductors, attempt.outcomes, passes)


def _plan_from(
    document: PerfDocument,
    conductors: tuple[NewConductor, ...],
    outcomes: tuple[NetOutcome, ...],
    passes: int,
) -> AutoroutePlan:
    routed_links = [routed for outcome in outcomes for routed in outcome.routed]
    worked_on = [outcome for outcome in outcomes if outcome.routed or outcome.unrouted]

    summary = AutorouteSummary(
        nets_considered=len(outcomes),
        nets_closed=sum(1 for outcome in outcomes if outcome.closed),
        links_routed=len(routed_links),
        links_unrouted=sum(len(outcome.unrouted) for outcome in outcomes),
        total_cost=sum(routed.cost for routed in routed_links),
        fallback_links=sum(1 for routed in routed_links if routed.strategy in FALLBACK_STRATEGIES),
        risk_holes=sum(len(routed.risk_holes) for routed in routed_links),
        passes=passes,
    )
    return AutoroutePlan(
        document=document,
        conductors=conductors,
        nets=outcomes,
        summary=summary,
        label=_label(worked_on, summary),
    )


def _label(worked_on: list[NetOutcome], summary: AutorouteSummary) -> str:
    """The undo-stack entry. Names the net when there is only one, because "Route GND" is
    what the user just asked for and "Autoroute 1 net" is a worse answer to it."""
    connections = f"{summary.links_routed} connection{'' if summary.links_routed == 1 else 's'}"
    if len(worked_on) == 1:
        return f"Route {worked_on[0].net_name} ({connections})"
    return f"Autoroute {len(worked_on)} nets ({connections})"


def _empty_plan(doc: PerfDocument, only_net_ids: tuple[NetId, ...] | None) -> AutoroutePlan:
    """No nets matched -- an empty netlist, or a net id that is not in the document."""
    reason = "no matching nets" if only_net_ids is not None else "no netlist imported"
    return AutoroutePlan(
        document=doc,
        conductors=(),
        nets=(),
        summary=AutorouteSummary(
            nets_considered=0,
            nets_closed=0,
            links_routed=0,
            links_unrouted=0,
            total_cost=0.0,
            fallback_links=0,
            risk_holes=0,
            passes=0,
        ),
        label=f"Autoroute ({reason})",
    )


# ---------------------------------------------------------------------------
# Reporting helpers, for a status line or the build guide
# ---------------------------------------------------------------------------


def describe(plan: AutoroutePlan) -> str:
    """One line for a status bar. Says what failed, because a plan that quietly reports
    only its successes is the exact failure mode PLAN.md Sec 13 warns about."""
    s = plan.summary
    if s.nets_considered == 0:
        return plan.label
    parts = [
        _count(s.links_routed, "connection", "connections")
        + f" wired across {s.nets_closed}/{s.nets_considered} nets"
    ]
    if s.links_unrouted:
        parts.append(f"{s.links_unrouted} could not be wired")
    if s.fallback_links:
        parts.append(f"{s.fallback_links} needed an insulated wire or jumper")
    if s.risk_holes:
        parts.append(_count(s.risk_holes, "pad", "pads") + " to measure for isolation")
    if s.passes > 1:
        parts.append(f"{s.passes} wiring orders tried")
    # ", ", not " · ": these lines go to the headless CLI, and a console on a Windows
    # code page raises UnicodeEncodeError on a character it cannot map rather than
    # dropping it -- which turns a report into a crash. Same rule as describe_best above.
    return ", ".join(parts)


def unrouted_links(plan: AutoroutePlan) -> tuple[UnroutedLink, ...]:
    """Every connection the planner could not make, flattened."""
    return tuple(item for outcome in plan.nets for item in outcome.unrouted)


#: Why a net that prefers a face was wired off it: the face has no pads on this board, its
#: pins there are under their own seated bodies (``OccupancyIndex.covered_pin``), the search
#: found no way there that cost less than leaving it, or some connections for each of the
#: last two ("mixed"). "kept" is a net that kept its face and reached a pin under a body
#: through a hole beside it (``FaceNote.beside``) -- the one note about a preference working.
type FaceNoteReason = Literal["no-pads", "covered", "no-way", "mixed", "kept"]


@dataclass(frozen=True, slots=True)
class FaceNote:
    """A net that prefers a face and was wired mostly or wholly off it, and why.

    A preference is a price, never a rule (``Net.preferred_side``), so the router keeps
    every connection and gives up the face where it must. Issue #14 asked for the other
    half: that it SAYS so. Without this a net set to the component side on a shield, whose
    header pins sit under their own plastic there, came back wired entirely underneath and
    nothing said a word -- the setting looked ignored.
    """

    net_id: NetId
    net_name: str
    preferred: BoardSide
    #: Connections wired with none of their copper on the preferred face, of ``total``.
    off_face: int
    total: int
    reason: FaceNoteReason
    #: The parts whose seated bodies cover the pins of the connections wired off the face,
    #: by reference, in board order: never a part whose pin a connection did not reach.
    covered_by: tuple[str, ...]
    message: str
    #: Of ``off_face``, the connections with a pin under one of ``covered_by``; the rest found
    #: no way on the face that cost less than leaving it.
    off_covered: int = 0
    #: The parts with a pin under them that a connection kept on the face reached anyway,
    #: through a hole beside it and an offcut underneath (``router._jumper_landings``).
    beside: tuple[str, ...] = ()
    #: Those pins, by name ("J2.6"), in board order: what the message names, so the builder
    #: reads which pin gets the offcut rather than guessing among a header's.
    beside_pins: tuple[str, ...] = ()


def _face_word(side: BoardSide) -> str:
    return "component" if side == "top" else "solder"


def _and_list(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def face_notes(
    doc: PerfDocument, plan: AutoroutePlan | ReroutePlan, lookup: FootprintLookup
) -> tuple[FaceNote, ...]:
    """What the plan did with each net's preferred face, where it mostly did not keep it.

    ``doc`` is the document the plan was made FROM -- for a reroute, the one still holding
    the copper it rips up, which changes nothing here: only the nets' preferences, the
    parts' references and which pins their bodies cover are read from it, and none of
    those is copper. Only the nets the plan wired are judged, each on every connection it
    made: all of a rerouted net's, since its copper was ripped up first, and on a board
    auto-wire is finishing only the ones still missing. A connection counts as off its face
    when none of its copper is on it, and it is blamed on a part only when one of its own
    pins is under that part. Said when more than half are off, because a note on every
    board is one nobody reads -- or when a connection kept on the face reached a pin under
    a body through the hole beside it, since that is copper the builder lays on the other
    face and the setting is the reason why.
    """
    preferring = {net.id: net.preferred_side for net in doc.nets if net.preferred_side}
    if not preferring:
        return ()
    occupancy = None
    refs = {component.id: component.ref for component in doc.components}
    pin_names: dict[str, tuple[int, int, str]] | None = None
    notes: list[FaceNote] = []
    for outcome in plan.nets:
        preferred = preferring.get(outcome.net_id)
        if preferred is None:
            continue
        links = [routed for routed in outcome.routed if routed.conductors]
        if not links:
            continue
        if preferred == "top" and not has_component_side_copper(doc.board):
            notes.append(_face_note(outcome, preferred, len(links), len(links), "no-pads"))
            continue
        if occupancy is None:
            occupancy = build_occupancy(doc, lookup)
        covered: list[str] = []
        beside: list[str] = []
        beside_pins: set[tuple[int, int, str]] = set()
        off = off_covered = 0
        for routed in links:
            kept = any(conductor.side == preferred for conductor in routed.conductors)
            under: list[str] = []
            for hole in (routed.link.from_, routed.link.to):
                found = occupancy.covered_pin(hole, preferred)
                # Off the face, a part is blamed only where its body sits on the pin; kept,
                # a pin under any body (one standing on its leads too) is said where an
                # offcut on the other face reached it from the hole beside.
                if found is None:
                    continue
                if kept and _reached_beside(routed, hole, preferred):
                    if pin_names is None:
                        pin_names = _pin_names(doc, lookup)
                    named = pin_names.get(hole_key(hole))
                    if named is not None:
                        beside_pins.add(named)
                    under.append(refs.get(found[0], found[0]))
                elif not kept and found[1]:
                    under.append(refs.get(found[0], found[0]))
            if kept:
                _add_new(beside, under)
                continue
            off += 1
            if under:
                off_covered += 1
                _add_new(covered, under)
        if off * 2 > len(links):
            if off_covered == off:
                reason: FaceNoteReason = "covered"
            elif off_covered:
                reason = "mixed"
            else:
                reason = "no-way"
        elif beside:
            reason = "kept"
        else:
            continue
        notes.append(
            _face_note(
                outcome, preferred, off, len(links), reason, covered, off_covered, beside,
                tuple(name for *_, name in sorted(beside_pins)),
            )
        )
    return tuple(notes)


def _pin_names(doc: PerfDocument, lookup: FootprintLookup) -> dict[str, tuple[int, int, str]]:
    """Every placed pin's hole, to its name ("J2.6") and a key that sorts it in board order:
    the part's place in the document, then the pin's in its footprint."""
    names: dict[str, tuple[int, int, str]] = {}
    for index, component in enumerate(doc.components):
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        for order, (pin, hole) in enumerate(all_pin_holes(component, footprint)):
            names.setdefault(hole_key(hole), (index, order, f"{component.ref}.{pin.number}"))
    return names


def _reached_beside(routed: RoutedLink, pin: HoleCoord, preferred: BoardSide) -> bool:
    """Whether ``routed`` reaches ``pin`` by a one-pitch offcut on the other face
    (``router._stub``), the way a jumper ending beside a covered pin does."""
    return any(
        conductor.side != preferred
        and conductor.kind == "bare-wire"
        and len(conductor.path) == 2
        and any(hole.col == pin.col and hole.row == pin.row for hole in conductor.path)
        for conductor in routed.conductors
    )


def _add_new(names: list[str], more: Sequence[str]) -> None:
    for name in more:
        if name not in names:
            names.append(name)


def _face_note(
    outcome: NetOutcome,
    preferred: BoardSide,
    off: int,
    total: int,
    reason: FaceNoteReason,
    covered: Sequence[str] = (),
    off_covered: int = 0,
    beside: Sequence[str] = (),
    beside_pins: Sequence[str] = (),
) -> FaceNote:
    return FaceNote(
        net_id=outcome.net_id,
        net_name=outcome.net_name,
        preferred=preferred,
        off_face=off,
        total=total,
        reason=reason,
        covered_by=tuple(covered),
        message=_face_note_message(
            outcome.net_name, preferred, off, total, reason, covered, off_covered,
            beside_pins or beside,
        ),
        off_covered=off_covered,
        beside=tuple(beside),
        beside_pins=tuple(beside_pins),
    )


def reached_beside_message(pins: Sequence[str]) -> str:
    """How a pin under a body is reached from its face, said with the reason: the wire ends
    in the free hole beside it and a lead offcut underneath joins the two -- in the guide's
    words, which is what a builder knows the offcut by. Not "via": the via count is a solder
    run changing face at a pad. ``pins`` are named ("J2.6"); "the bodies" when they are under
    more than one part's."""
    if len(pins) == 1:
        return (
            f"{pins[0]} is under the body, so its wire ends in the free hole beside it, "
            "and a short lead offcut underneath joins that hole to the pin."
        )
    parts = {pin.rpartition(".")[0] or pin for pin in pins}
    bodies = "bodies" if len(parts) > 1 else "body"
    return (
        f"{_and_list(pins)} are under the {bodies}, so each wire ends in the free hole beside "
        "it, and a short lead offcut underneath joins that hole to its pin."
    )


def _face_note_message(
    net: str,
    preferred: BoardSide,
    off: int,
    total: int,
    reason: FaceNoteReason,
    covered: Sequence[str],
    off_covered: int,
    beside: Sequence[str],
) -> str:
    face = _face_word(preferred)
    other = _face_word("bottom" if preferred == "top" else "top")
    reached = reached_beside_message(beside) if beside else ""
    if reason == "kept":
        kept = f" on {total - off} of its {total} connections" if off else ""
        return f"{net} is wired on the {face} side{kept}. {reached}"
    said = f"{net} prefers the {face} side, but "
    if reason == "mixed":
        why = (
            f"because its pins there are under {_and_list(covered)}, "
            f"{off - off_covered} because no clear way was found for them there"
        )
        if off == total:
            said += f"it is wired on the {other} side: {off_covered} of its connections {why}."
        else:
            said += (
                f"{off} of its {total} connections are wired on the {other} side: "
                f"{off_covered} {why}."
            )
    else:
        if reason == "no-pads":
            why = "this board has no pads there"
        elif reason == "covered":
            why = f"its pins there are under {_and_list(covered)}"
        else:
            why = "no clear way was found there" if off == total else "no clear way was found for them there"
        if off == total:
            said += f"{why}, so it is wired on the {other} side."
        else:
            said += f"{off} of its {total} connections are wired on the {other} side: {why}."
    return said + (f" {reached}" if beside else "")


@dataclass(frozen=True, slots=True)
class OffFaceNet:
    """A net whose copper is all on the face it does not prefer (``nets_off_their_face``)."""

    net_id: NetId
    net_name: str
    preferred: BoardSide
    #: Its conductors, none of them on ``preferred``.
    conductors: int


def nets_off_their_face(doc: PerfDocument) -> tuple[OffFaceNet, ...]:
    """The nets that prefer a face the board can hold copper on, have copper, and have none
    of it there -- in the order of ``doc.nets``.

    Read off the document alone, so the window can mark such a net at any time and not only
    after a plan: a net wired before its preference was set stays where it is, since
    Auto-wire keeps the copper it finds (#14), and this is how that is seen. A board with no
    component-side pads is left out, because no wiring could keep that preference and
    ``face_notes`` already says so when the board is wired.
    """
    found: list[OffFaceNet] = []
    for net in doc.nets:
        preferred = net.preferred_side
        if preferred is None or (preferred == "top" and not has_component_side_copper(doc.board)):
            continue
        sides = [conductor.side for conductor in doc.conductors if conductor.net_id == net.id]
        if sides and preferred not in sides:
            found.append(OffFaceNet(net.id, net.name, preferred, len(sides)))
    return tuple(found)


def risk_holes(plan: AutoroutePlan) -> tuple[HoleCoord, ...]:
    """Every R5' proximity hole the plan would create, for the 2D overlay and the guide's
    isolation checklist. Deduplicated, since two routes can flag the same pad."""
    seen: dict[tuple[int, int], HoleCoord] = {}
    for outcome in plan.nets:
        for routed in outcome.routed:
            for hole in routed.risk_holes:
                seen.setdefault((hole.col, hole.row), hole)
    return tuple(seen[key] for key in sorted(seen))
