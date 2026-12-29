"""Wiring a breadboard: jumpers into free holes, and power from the rails.

A breadboard joins five holes to a clip and nothing can be cut (``breadboard.py``), so
of stripboard's two questions only the second is left: **what is still not joined?** The
answer is a jumper wire, and three things make it a different answer from a stripboard
link:

  **A JUMPER GOES INTO A FREE HOLE.** One lead to a hole: a pin already fills its own, so a
  jumper reaches a pin by the clip it shares -- the other holes of the same five. A clip
  whose holes are all taken cannot be reached at all, and is reported (``clip-full``).

  **POWER AND GROUND COME FROM THE RAILS.** Every breadboard ever wired runs its supply
  down the long rails and drops a short jumper from each clip that needs it, so a net of
  class ground takes the - rails and a net of class power the + rails, and every island
  of it is joined to its nearer rail rather than to its neighbour. A rail somebody has
  already wired to a net stays that net's. When both rails of a pair end up carrying a
  net, one jumper bridges them at an end of the board, the way the kits show it.

  **TWO NETS IN ONE CLIP ARE NOT SEPARABLE.** Stripboard can drill between them; this
  board cannot, so the pair is reported as ``cannot-separate`` -- the same code, and the
  same answer: move a part. A pin no net declares is a net of its own for this, because
  an unused lead in a clip is joined to whatever else is in it. The placer prices
  exactly those pairs.

The plan is a ``striproute.StripboardPlan`` with no cuts, so the window, the MCP server
and the placer apply and price a breadboard's wiring through the code they already have
for a board that joins its own holes (``stripboard.apply`` takes a plan with no cuts on a
breadboard). A jumper is a ``top-jumper`` on the top side -- the one kind of copper
``not-on-breadboard`` accepts -- and a jumper that would run under a part is avoided where
another will do, by the same predicate ``jumper-under-body`` warns with.

  **A JUMPER IS LAID STRAIGHT OR ALONG THE GRID** (``wire_path``, the router's own
  option). Straight is a chord from end to end, and on a full board that is a fan of
  diagonals crossing at every angle. Along the grid is how the pre-bent kits are made: a
  run along a row and a run down a column, with as few bends as will keep the jumper out
  from under a part -- an L, or a U or a Z round one (:func:`_grid_path`). Jumpers may
  cross; on the plastic they simply lie over one another, and ``occupancy.stacking_layers``
  lifts them apart in 3D. Only the ends go into holes, so a corner may sit anywhere.

Pure and deterministic, like every planner: the same board plans the same way.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable
from itertools import pairwise

from .breadboard import (
    RAIL_CLASS,
    Rail,
    has_breadboard_pattern,
    has_hole,
    rail_of,
    rail_takes,
)
from .command import CommandContext, CommandError
from .commands import (
    AddConductorPayload,
    NewConductor,
    NewWireConductor,
    add_conductor,
    count_noun,
    create_document_id_generator,
)
from .connectivity import FootprintLookup, PhysicalPinRef, extract_physical_nets
from .geometry import format_hole, hole_key, holes_under_heads, manhattan
from .model import SEATED_ARCHETYPES, HoleCoord, Net, NetClass, NetId, PerfDocument
from .occupancy import OccupancyIndex, build_occupancy
from .router import WirePath
from .stripboard import segment_holes, segment_of
from .striproute import (
    UNDER_BODY_COST,
    Cover,
    Join,
    JumperRoute,
    PlannedLink,
    Router,
    StripboardPlan,
    StripProblem,
    UnderPrice,
    cheapest_join,
    cover_of,
    free_holes,
    net_of_pin,
    pins_by_hole,
    plan_stripboard,
    straight_router,
    take_join,
    taken_holes,
    under_cost,
    wanted_nets,
)
from .wiregauge import wire_gauge_for_current

#: Which rails a class of net takes, in the order they are handed out.
RAILS_FOR_CLASS: dict[NetClass, tuple[Rail, Rail]] = {
    "ground": ("top-", "bottom-"),
    "power": ("top+", "bottom+"),
}

#: What one bend in a jumper laid along the grid costs, in holes of extra length: enough
#: that an L beats a Z of the same length, never enough to buy a run under a part.
BEND_COST = 1

#: What a grid jumper pays per hole it runs along another one, in holes of extra length.
#: Two jumpers down one row are legal and hide each other from above -- the reason the
#: perfboard router prices ``wire_along_copper`` -- so a jumper takes a lane of its own
#: whenever one is a step or two away, and never at the price of running under a part.
ALONG_COST = 1

#: One hole-to-hole step of a grid jumper: the lower hole, and whether it runs along a row.
type Step = tuple[int, int, bool]




def plan_joined_board(
    doc: PerfDocument,
    lookup: FootprintLookup,
    only_net_ids: tuple[NetId, ...] | None = None,
    wire_path: WirePath = "straight",
) -> StripboardPlan:
    """The plan for a board that joins its own holes: a stripboard's cuts and links, or a
    breadboard's jumpers. What every caller with such a board asks.

    ``wire_path`` shapes a breadboard's jumpers; a stripboard's links are straight either
    way, because they run along its strips' cross direction already."""
    if has_breadboard_pattern(doc.board):
        return plan_breadboard(doc, lookup, only_net_ids, wire_path)
    return plan_stripboard(doc, lookup, only_net_ids)


def plan_joined_reroute(
    doc: PerfDocument,
    lookup: FootprintLookup,
    only_net_ids: tuple[NetId, ...] | None = None,
    wire_path: WirePath = "straight",
) -> StripboardPlan:
    """Re-route on a board that joins its own holes: its own planner, not the perfboard's.

    The links and jumpers that claim these nets are taken up and planned again, in the step
    that lays the new ones (``remove_ids``). ``autoroute.plan_reroute`` laid solder traces
    and bare wire on a breadboard, which is nineteen not-on-breadboard errors and a short,
    and replaced a stripboard's links with traces along strips already joined. The cuts
    stay: a cut is the board's copper taken away, it claims no net, and the planner reads
    the board as it is cut. ``wire_path`` is :func:`plan_joined_board`'s.
    """
    targets = {net.id for net in doc.nets}
    if only_net_ids is not None:
        targets &= set(only_net_ids)
    remove_ids = tuple(
        sorted(c.id for c in doc.conductors if c.net_id is not None and c.net_id in targets)
    )
    gone = set(remove_ids)
    stripped = dataclasses.replace(
        doc, conductors=tuple(c for c in doc.conductors if c.id not in gone)
    )
    plan = plan_joined_board(stripped, lookup, only_net_ids, wire_path)
    names =[net.name for net in doc.nets if net.id in targets]
    label = f"Re-route {count_noun(len(names), 'net')}" if len(names) != 1 else f"Re-route {names[0]}"
    return dataclasses.replace(plan, remove_ids=remove_ids, label=label)


def plan_breadboard(
    doc: PerfDocument,
    lookup: FootprintLookup,
    only_net_ids: tuple[NetId, ...] | None = None,
    wire_path: WirePath = "straight",
) -> StripboardPlan:
    """Work out the jumpers this breadboard needs, without touching it."""
    if not has_breadboard_pattern(doc.board):
        return StripboardPlan(
            document=doc, cuts=(), conductors=(), planned_cuts=(), links=(), label="",
            problems=(
                StripProblem(
                    code="not-breadboard",
                    message=f"This board is {doc.board.type}, not a breadboard; use autoroute on it.",
                ),
            ),
        )

    wanted = wanted_nets(doc, only_net_ids)
    every_net = wanted_nets(doc, None)
    pins = pins_by_hole(doc, lookup)
    net_of = net_of_pin(doc, every_net)
    occupancy = build_occupancy(doc, lookup)
    cover = cover_of(doc, occupancy)
    price = under_price(doc, lookup)
    route = _router(doc, occupancy, wire_path, cover, price)
    problems = _shorts(doc, pins, net_of, every_net) + _wrong_rails(doc, pins, net_of)

    # What is already joined, by the board and by anything fitted: the islands every jumper
    # below is between. The connectivity engine, not the clips, for striproute's reason --
    # a jumper somebody already fitted counts as what it is.
    island_of: dict[tuple[str, str], str] = {}
    island_holes: dict[str, list[HoleCoord]] = {}
    for island in extract_physical_nets(doc, lookup):
        island_holes[island.id] = [node.hole for node in island.nodes]
        for pin in island.pins:
            island_of[(pin.component_ref, pin.pin)] = island.id

    used = taken_holes(doc, pins)

    on_board = {(ref.component_ref, ref.pin) for ref, _ in pins.values()}
    rails = _assign_rails(doc, island_of, island_holes, net_of, on_board)
    # Which rails the board already joins to one another -- a bridge somebody fitted, or the
    # one this planner fitted last time. Every island counts, a bare bridge with no pin on
    # it included, which is why this is not read off the net's own islands below.
    joined = [_reach(doc, holes)[0] for holes in island_holes.values()]
    broken = _BrokenRails(doc, island_of, island_holes, net_of) if doc.mounting_holes else None
    conductors: list[NewConductor] = []
    links: list[PlannedLink] = []
    lanes: set[Step] = set()

    for net in doc.nets:
        if net.id not in wanted:
            continue
        islands, missing = _islands(net, on_board, island_of, island_holes)
        if missing:
            problems.append(
                StripProblem(
                    code="pin-not-found",
                    message=(
                        f"{missing} pin(s) of {net.name} could not be found on the board: the "
                        f"part is not placed, its footprint is not in the library, or the "
                        f"netlist names a pin the footprint does not have. Nothing was linked "
                        f"to them."
                    ),
                )
            )
        # An island standing nowhere a breadboard has a hole is in no clip, so no jumper
        # can reach it; DRC calls each such pin no-hole, and this says what it costs.
        holeless = [holes for holes in islands if not _reach(doc, holes)[1]]
        if holeless:
            islands = [holes for holes in islands if _reach(doc, holes)[1]]
            problems.append(
                StripProblem(
                    code="no-hole",
                    message=(
                        f"{len(holeless)} part(s) of {net.name} stand where the breadboard has "
                        f"no hole, so nothing was linked to them. Move them onto the holes."
                    ),
                    holes=tuple(holes[0] for holes in holeless if holes),
                )
            )
        own_rails = sorted(rail for rail, owner in rails.items() if owner == net.id)
        joins = (
            _to_rails(net, islands, own_rails, doc, used, route, problems, joined, broken)
            if own_rails
            else _nearest_first(net, islands, doc, used, route, problems)
        )
        for a, b in joins:
            # The ends were chosen by what a jumper costs on its own; its shape is chosen
            # knowing the ones already laid, so that it takes a lane of its own.
            path = (
                _grid_path(
                    a,
                    b,
                    doc,
                    occupancy,
                    lanes,
                    cover,
                    price,
                    max_bends=1 if wire_path == "l-bend" else None,
                )[1]
                if wire_path in ("grid", "l-bend")
                else route(a, b)[1]
            )
            lanes.update(_steps(path))
            conductors.append(
                NewWireConductor(
                    path=path,
                    kind="top-jumper",
                    side="top",
                    # The gauge every planner writes: see router._RouteContext.wire_gauge_awg.
                    gauge_awg=None if net.current_a is None else wire_gauge_for_current(net.current_a),
                    net_id=net.id,
                )
            )
            links.append(
                PlannedLink(
                    net_id=net.id, net_name=net.name, from_hole=a, to_hole=b,
                    holes=sum(manhattan(p, q) for p, q in pairwise(path)),
                )
            )

    ctx = CommandContext(next_id=create_document_id_generator(doc))
    preview = doc
    for spec in conductors:
        try:
            preview = add_conductor.apply(preview, AddConductorPayload(conductor=spec), ctx)
        except CommandError as err:  # pragma: no cover - a planner bug, reported not raised
            problems.append(StripProblem(code=err.code, message=err.message))

    return StripboardPlan(
        document=preview,
        cuts=(),
        conductors=tuple(conductors),
        planned_cuts=(),
        links=tuple(links),
        problems=tuple(problems),
        label=f"Autoroute breadboard: {count_noun(len(conductors), 'jumper')}",
    )


def _shorts(
    doc: PerfDocument,
    pins: dict[str, tuple[PhysicalPinRef, HoleCoord]],
    net_of: dict[tuple[str, str], NetId],
    names: dict[NetId, str],
) -> list[StripProblem]:
    """Every clip holding pins of two nets: shorted by the board, and nothing a wire can
    undo. One problem per pair of neighbouring pins along the clip, the way striproute
    reports a strip it cannot cut.

    A pin no net declares counts as a net of its own here. On stripboard it is a party to
    nothing because a cut can always part it later; a clip cannot be cut, so an unused
    lead in one with another lead IS joined to it -- an unused GPIO of a chip tied to a
    header's 5 V, which LVS cannot see because it asks only about declared nets. The
    placer prices exactly these pairs (``placer._build_strips``)."""
    by_clip: dict[tuple[int, int], list[tuple[PhysicalPinRef, HoleCoord]]] = {}
    for pin_ref, hole in pins.values():
        clip = segment_of(doc, hole)
        if clip is not None:
            by_clip.setdefault(clip, []).append((pin_ref, hole))

    def net(ref: PhysicalPinRef) -> NetId | tuple[str, str]:
        key = (ref.component_ref, ref.pin)
        return net_of.get(key, key)

    def said(ref: PhysicalPinRef) -> str:
        found = net_of.get((ref.component_ref, ref.pin))
        return "no net" if found is None else names[found]

    problems: list[StripProblem] = []
    for clip in sorted(by_clip):
        members = sorted(by_clip[clip], key=lambda m: (m[1].row, m[1].col, m[0].component_ref, m[0].pin))
        for (ref_a, hole_a), (ref_b, hole_b) in pairwise(members):
            if net(ref_a) == net(ref_b):
                continue
            problems.append(
                StripProblem(
                    code="cannot-separate",
                    message=(
                        f"{ref_a.component_ref}.{ref_a.pin} ({said(ref_a)}) and "
                        f"{ref_b.component_ref}.{ref_b.pin} ({said(ref_b)}) are in one clip, "
                        f"{format_hole(hole_a, doc.board)} and {format_hole(hole_b, doc.board)}: "
                        f"the breadboard joins them and nothing can be cut. Move one of the parts."
                    ),
                    holes=(hole_a, hole_b),
                )
            )
    return problems


def _wrong_rails(
    doc: PerfDocument,
    pins: dict[str, tuple[PhysicalPinRef, HoleCoord]],
    net_of: dict[tuple[str, str], NetId],
) -> list[StripProblem]:
    """Every pin standing in a rail its net is not for (``breadboard.rail_takes``). It can
    be wired -- a rail is only a long clip -- but the board would then say "+" over a
    signal, so it is reported, and the placer counts it as a conflict."""
    class_of = {net.id: net.net_class for net in doc.nets}
    problems: list[StripProblem] = []
    for pin_ref, hole in sorted(pins.values(), key=lambda p: (p[1].row, p[1].col)):
        rail = rail_of(doc.board, hole.row) if has_hole(doc.board, hole) else None
        if rail is None:
            continue
        net = net_of.get((pin_ref.component_ref, pin_ref.pin))
        if rail_takes(rail, None if net is None else class_of[net]):
            continue
        what = "a pin no net declares" if net is None else f"a {class_of[net]} net"
        problems.append(
            StripProblem(
                code="wrong-rail",
                message=(
                    f"{pin_ref.component_ref}.{pin_ref.pin} is in the {rail[:-1]} {rail[-1]} rail "
                    f"at {format_hole(hole, doc.board)}, which is for {RAIL_CLASS[rail]}, and this "
                    f"is {what}. Move the part off the rail."
                ),
                holes=(hole,),
            )
        )
    return problems


def _rail_holes(doc: PerfDocument, rail: Rail) -> list[HoleCoord]:
    """Every hole of a rail, left to right; empty on a board without that rail."""
    for row in range(doc.board.rows):
        if rail_of(doc.board, row) == rail:
            return [h for col in range(doc.board.cols) if has_hole(doc.board, h := HoleCoord(col, row))]
    return []


class _BrokenRails:
    """The rails of a board with screw holes in it, piece by piece: a bore through a rail
    leaves two, and each is a clip of its own (``stripboard.segment_of``)."""

    def __init__(
        self,
        doc: PerfDocument,
        island_of: dict[tuple[str, str], str],
        island_holes: dict[str, list[HoleCoord]],
        net_of: dict[tuple[str, str], NetId],
    ) -> None:
        self._doc = doc
        self._islands = [
            {segment_of(doc, hole) for hole in holes} for holes in island_holes.values()
        ]
        on = dict(zip(island_holes, self._islands, strict=True))
        #: What each piece already carries; None is a pin no net declares.
        self._nets: dict[tuple[int, int] | None, set[NetId | None]] = {}
        for pin, island in island_of.items():
            for segment in on[island]:
                self._nets.setdefault(segment, set()).add(net_of.get(pin))

    def pieces(self, rail: Rail, net_id: NetId) -> list[list[HoleCoord]]:
        """The pieces of a rail this net may use, left to right: not one carrying another."""
        found: dict[tuple[int, int], list[HoleCoord]] = {}
        for hole in _rail_holes(self._doc, rail):
            segment = segment_of(self._doc, hole)
            if segment is not None and self._nets.get(segment, set()) <= {net_id}:
                found.setdefault(segment, []).append(hole)
        return list(found.values())

    def are_joined(self, left: list[HoleCoord], right: list[HoleCoord]) -> bool:
        both = {segment_of(self._doc, left[0]), segment_of(self._doc, right[0])}
        return any(both <= island for island in self._islands)


def _assign_rails(
    doc: PerfDocument,
    island_of: dict[tuple[str, str], str],
    island_holes: dict[str, list[HoleCoord]],
    net_of: dict[tuple[str, str], NetId],
    on_board: set[tuple[str, str]],
) -> dict[Rail, NetId]:
    """Which net each rail carries.

    A rail already wired to a net keeps it -- handing it to another would short the two.
    The rest go by class: ground nets the - rails, power nets the + rails, in the order the
    nets are declared. One net of a class takes both rails of its pair; two take one each.
    A third ground or power net gets no rail and is wired like a signal.
    """
    board = doc.board
    nets_of_island: dict[str, set[NetId]] = {}
    for key, island in island_of.items():
        net = net_of.get(key)
        if net is not None:
            nets_of_island.setdefault(island, set()).add(net)

    owned: dict[Rail, NetId] = {}
    for island in sorted(island_holes):
        nets = nets_of_island.get(island, set())
        if len(nets) != 1:
            continue  # A rail joined to two nets is LVS's short to report, not ours to use.
        for hole in island_holes[island]:
            rail = rail_of(board, hole.row) if has_hole(board, hole) else None
            if rail is not None:
                owned.setdefault(rail, next(iter(nets)))

    present = {net_of[key] for key in on_board if key in net_of}
    for net_class, pair in RAILS_FOR_CLASS.items():
        of_class = [net.id for net in doc.nets if net.net_class == net_class and net.id in present]
        free = [rail for rail in pair if rail not in owned and _rail_holes(doc, rail)]
        if not of_class or not free:
            continue
        if len(of_class) == 1:
            for rail in free:
                owned[rail] = of_class[0]
            continue
        takers = [net for net in of_class if net not in owned.values()]
        for rail, net in zip(free, takers, strict=False):
            owned[rail] = net
    return owned


def _islands(
    net: Net,
    on_board: set[tuple[str, str]],
    island_of: dict[tuple[str, str], str],
    island_holes: dict[str, list[HoleCoord]],
) -> tuple[list[list[HoleCoord]], int]:
    """The net's islands as their holes, and how many of its pins are not on the board."""
    seen: dict[str, None] = {}
    missing = 0
    for node in net.nodes:
        key = (node.component_ref, node.pin)
        if key not in on_board or key not in island_of:
            missing += 1
            continue
        seen.setdefault(island_of[key], None)
    return [island_holes[island] for island in sorted(seen)], missing


def _reach(doc: PerfDocument, holes: Iterable[HoleCoord]) -> tuple[set[Rail], list[HoleCoord]]:
    """The rails an island already touches, and every hole of every clip it is in -- which
    is where a jumper can reach it. Of a clip a screw hole has parted, only its own piece."""
    rails: set[Rail] = set()
    reach: dict[str, HoleCoord] = {}
    for hole in holes:
        if not has_hole(doc.board, hole):
            continue
        rail = rail_of(doc.board, hole.row)
        if rail is not None:
            rails.add(rail)
        if hole_key(hole) not in reach:
            for other in segment_holes(doc, hole):
                reach.setdefault(hole_key(other), other)
    return rails, list(reach.values())


#: What a flat jumper passing UNDER a part standing on its leads costs, in holes of extra
#: length: a resistor, an LED, a TO-92, a module on its header. Little, because a short
#: jumper under one is ordinary bench practice -- and at the full price a jumper from a pin
#: to its rail went round every resistor in its column and landed 28 columns along the rail
#: on nano-relay (docs/ARCHITECTURE.md, "A breadboard is stripboard nobody can cut").
ON_LEADS_UNDER_COST = 10

#: What one passing under a part SEATED on the board costs (``model.SEATED_ARCHETYPES``): a
#: chip, a relay, a header, an electrolytic on its base. Under one the part sits on the wire,
#: so the jumper goes there only when no other route exists.
SEATED_UNDER_COST = 100


def under_price(doc: PerfDocument, lookup: FootprintLookup) -> UnderPrice:
    """What a jumper passing under each part of this board costs: :data:`SEATED_UNDER_COST`
    for a seated body or one nothing describes, :data:`ON_LEADS_UNDER_COST` for the rest."""
    on_leads = frozenset(
        component.id
        for component in doc.components
        if (footprint := lookup(component.footprint_id)) is not None
        and footprint.body.archetype not in SEATED_ARCHETYPES
    )
    return lambda part: ON_LEADS_UNDER_COST if part in on_leads else SEATED_UNDER_COST


def _router(
    doc: PerfDocument,
    occupancy: OccupancyIndex,
    wire_path: WirePath,
    cover: Cover | None = None,
    price: UnderPrice | None = None,
) -> Router:
    """The jumper between two holes for this ``wire_path``, with its cost: its length in
    holes, plus what every part it runs under costs (``price``; :data:`UNDER_BODY_COST`
    apiece without one), :data:`UNDER_BODY_COST` for each end that goes in under one, and
    :data:`BEND_COST` a bend. A straight one is a stripboard link, priced by the same
    function (``striproute.straight_router``). Remembered per pair, because the planner asks
    again for the jumper it chose."""
    if cover is None:
        cover = cover_of(doc, occupancy)
    if wire_path == "straight":
        return straight_router(occupancy, cover, price)
    max_bends = 1 if wire_path == "l-bend" else None
    seen: dict[tuple[str, str], tuple[int, JumperRoute]] = {}

    def route(a: HoleCoord, b: HoleCoord) -> tuple[int, JumperRoute]:
        key = (hole_key(a), hole_key(b))
        found = seen.get(key)
        if found is None:
            covered = sum(occupancy.body_covers(end) is not None for end in (a, b))
            cost, path = _grid_path(
                a, b, doc, occupancy, cover=cover, price=price, max_bends=max_bends
            )
            found = seen[key] = (cost + UNDER_BODY_COST * covered, path)
        return found

    return route


def _corners(points: Iterable[HoleCoord]) -> JumperRoute:
    """A path with its repeated points and its straight-through points taken out: the
    ends and the bends, which is all a wire records."""
    out: list[HoleCoord] = []
    for point in points:
        if out and out[-1] == point:
            continue
        if len(out) >= 2:
            before, last = out[-2], out[-1]
            if (before.col == last.col == point.col) or (before.row == last.row == point.row):
                out[-1] = point
                continue
        out.append(point)
    return tuple(out)


def _steps(path: JumperRoute) -> set[Step]:
    """Every hole-to-hole step a jumper along the grid runs: what :data:`ALONG_COST`
    prices another jumper for sharing."""
    steps: set[Step] = set()
    for p, q in pairwise(path):
        if p.row == q.row:
            steps.update((col, p.row, True) for col in range(min(p.col, q.col), max(p.col, q.col)))
        elif p.col == q.col:
            steps.update((p.col, row, False) for row in range(min(p.row, q.row), max(p.row, q.row)))
    return steps


def _grid_path(
    a: HoleCoord,
    b: HoleCoord,
    doc: PerfDocument,
    occupancy: OccupancyIndex,
    lanes: set[Step] | None = None,
    cover: Cover | None = None,
    price: UnderPrice | None = None,
    max_bends: int | None = None,
) -> tuple[int, JumperRoute]:
    """The cheapest jumper from a to b that runs only along rows and columns, the parts it
    passes under priced by ``price`` (:func:`under_price`).

    Every path with at most two bends (or at most one when ``max_bends=1``), which is every
    shape the pre-bent kits come in:
    straight when the ends share a row or a column, an L, and a U or a Z through any row
    or column of the board, so a jumper can step round a part rather than under it, and off
    the lanes other jumpers already run (``lanes``, :data:`ALONG_COST`). The
    length of a two-bend path is at least the Manhattan distance, which is what keeps
    :func:`striproute.cheapest_join`'s early stop exact. Ties go to the fewest corners, then the lowest
    row and column, so the plan is the same every time.

    A shape whose length and bends alone already cost more than the best found is not
    priced any further: what it would add can only make it dearer, so the answer is the
    exhaustive one, ties included.
    """
    if cover is None:
        cover = cover_of(doc, occupancy)
    if max_bends is not None and max_bends <= 1:
        candidates = {
            _corners((a, HoleCoord(b.col, a.row), b)),
            _corners((a, HoleCoord(a.col, b.row), b)),
        }
    else:
        candidates = {
            _corners((a, HoleCoord(a.col, row), HoleCoord(b.col, row), b))
            for row in range(doc.board.rows)
        } | {
            _corners((a, HoleCoord(col, a.row), HoleCoord(col, b.row), b))
            for col in range(doc.board.cols)
        }
    best: tuple[tuple[int, int, tuple[tuple[int, int], ...]], JumperRoute] | None = None
    for path in candidates:
        bends = len(path) - 2
        length = sum(manhattan(p, q) for p, q in pairwise(path))
        if best is not None and length + BEND_COST * bends > best[0][0]:
            continue
        cost = length + BEND_COST * bends + under_cost(path, occupancy, cover, price)
        if lanes:
            cost += ALONG_COST * len(_steps(path) & lanes)
        key = (cost, bends, tuple((p.row, p.col) for p in path))
        if best is None or key < best[0]:
            best = (key, path)
    assert best is not None  # a board has a row
    if max_bends is not None and cover.screws and cover.heads_over(best[1]):
        # Neither L clears the screw -- between two holes of one rail there is no L at all.
        cost, path = _grid_path(a, b, doc, occupancy, lanes, cover, price)
        if cost < best[0][0]:
            return cost, path
    return best[0][0], best[1]


def _unreachable(net: Net, holes: list[HoleCoord], doc: PerfDocument) -> StripProblem:
    first = sorted(holes, key=lambda h: (h.row, h.col))[:3]
    return StripProblem(
        code="clip-full",
        message=(
            f"Part of {net.name} (at {', '.join(format_hole(h, doc.board) for h in first)}) cannot "
            f"be reached: every hole of its clip already has a lead in it. Move a part so its "
            f"clip has a hole free for a jumper."
        ),
        holes=tuple(first),
    )


def _nearest_first(
    net: Net,
    islands: list[list[HoleCoord]],
    doc: PerfDocument,
    used: set[str],
    route: Router,
    problems: list[StripProblem],
) -> list[Join]:
    """Join a signal net's islands nearest pair first, the way striproute links a strip."""
    groups = [_reach(doc, holes)[1] for holes in islands]
    joins: list[Join] = []
    while len(groups) > 1:
        choice: tuple[int, int, int, Join] | None = None
        for i, left in enumerate(groups):
            for j in range(i + 1, len(groups)):
                found = cheapest_join(left, groups[j], used, route)
                if found is not None and (choice is None or found[0] < choice[0]):
                    choice = (found[0], i, j, found[1])
        if choice is None:
            stuck = [group for group in groups if not free_holes(group, used)]
            problems.append(_unreachable(net, (stuck or groups)[-1], doc))
            break
        _, i, j, join = choice
        joins.append(take_join(join, used))
        groups[i] = groups[i] + groups[j]
        del groups[j]
    return joins


def _to_rails(
    net: Net,
    islands: list[list[HoleCoord]],
    own_rails: list[Rail],
    doc: PerfDocument,
    used: set[str],
    route: Router,
    problems: list[StripProblem],
    joined: list[set[Rail]],
    broken: _BrokenRails | None = None,
) -> list[Join]:
    """Drop a jumper from every island of a supply net to its nearer rail, then bridge the
    two rails of the pair if both ended up carrying it -- unless something on the board
    (``joined``) already joins them. An island touching both rails through a bridge already
    fitted reaches both, and read as needing a bridge it is standing on.

    A rail a screw hole has parted (``broken``) is bridged over the hole first: it is used
    as one rail, so it has to be one.
    """
    pieces = {
        rail: broken.pieces(rail, net.id) if broken is not None else [_rail_holes(doc, rail)]
        for rail in own_rails
    }
    rail_holes = {rail: [hole for piece in pieces[rail] for hole in piece] for rail in own_rails}
    joins: list[Join] = []
    reached: set[Rail] = set()
    for holes in islands:
        touched, reach = _reach(doc, holes)
        if touched & set(own_rails):
            reached |= touched & set(own_rails)
            continue
        choice: tuple[int, Rail, Join] | None = None
        for rail in own_rails:
            found = cheapest_join(reach, rail_holes[rail], used, route)
            if found is not None and (choice is None or found[0] < choice[0]):
                choice = (found[0], rail, found[1])
        if choice is None:
            problems.append(_unreachable(net, reach, doc))
            continue
        joins.append(take_join(choice[2], used))
        reached.add(choice[1])

    under_head = holes_under_heads(doc)
    for rail in sorted(reached):
        # An end of a rail that is all under the screw's head, with nothing in it, is left alone.
        worth = [
            piece for piece in pieces[rail]
            if not under_head.issuperset(piece) or any(hole_key(hole) in used for hole in piece)
        ]
        for left, right in pairwise(worth):
            if broken is None or broken.are_joined(left, right):
                continue
            over = cheapest_join(left, right, used, route)
            if over is None:
                problems.append(_unreachable(net, right, doc))
            else:
                joins.append(take_join(over[1], used))

    if len(reached) == 2 and not any(reached <= rails for rails in joined):
        top, bottom = sorted(reached, key=lambda rail: not rail.startswith("top"))
        bridge = _bridge(rail_holes[top], rail_holes[bottom], doc, used, route)
        if bridge is not None:
            joins.append(take_join(bridge, used))
    return joins


def _bridge(
    top: list[HoleCoord],
    bottom: list[HoleCoord],
    doc: PerfDocument,
    used: set[str],
    route: Router,
) -> Join | None:
    """The jumper joining a rail pair: straight across, at the end of the board nearest an
    edge where nothing stands in the way."""
    below = {hole.col: hole for hole in free_holes(bottom, used)}
    cols = doc.board.cols
    best: tuple[tuple[int, int, int], Join] | None = None
    for a in free_holes(top, used):
        b = below.get(a.col)
        if b is None:
            continue
        key = (route(a, b)[0], min(a.col, cols - 1 - a.col), a.col)
        if best is None or key < best[0]:
            best = (key, (a, b))
    return None if best is None else best[1]
