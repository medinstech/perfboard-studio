"""Connectivity engine.

Determines what is ACTUALLY electrically connected on the board, as opposed to what the
schematic *intends* to be connected (see ``PerfDocument.nets``). This is the most
correctness-critical module in the project: DRC, LVS and the soldering guide's
continuity/isolation tests are all derived from its output.

Model: a union-find (disjoint set, path compression + union by rank) over nodes
identified by (hole, side), where side is 'top' | 'bottom'.

Connection semantics -- the crux of this module:

 a) Every component pin occupies a hole. Its lead passes through the board, so it
    creates nodes at that hole on BOTH sides and unions them together.

 a') A wire's end passes through its hole and is soldered underneath exactly like a
    component lead, so it joins its hole's two sides for the same reason a pin does: a
    top jumper ending on a trace's pad joins the trace. The TypeScript engine joined the
    sides only through a pin and gave no reason; that is reversed here, and recorded as
    JOINED_BEYOND_TYPESCRIPT in tests/test_connectivity.py. Not where the hole has no
    copper -- a bore took the pad, an undrilled finger, a stripboard cut.

 b) For 'solder-trace', 'solder-trace-wired' and 'strip': EVERY hole along ``path`` is
    an electrical contact -- the conductor is soldered down at each pad it crosses. All
    consecutive holes on the conductor's side are unioned.

 c) For 'bare-wire', 'insulated-wire', 'top-jumper' and 'lead-bend': ONLY the two
    endpoints (path[0] and path[-1]) are soldered. Intermediate points are routing
    geometry, not electrical contacts -- a wire passing over a pad does not connect to
    it.

 d) On STRIPBOARD, the board itself joins holes: everything on one uncut run of copper
    is one node. Nobody soldered those connections, which is the whole character of the
    board -- the design problem there is where to BREAK the copper, not where to add it.
    See stripboard.py; a cut destroys the copper at a hole and splits its strip in two.
    Whatever ends in a hole on a run is on it, from either side: a link on the component
    side goes down through its hole and is soldered to the strip, as a lead is.

A node exists here only if something makes electrical contact at it: a component pin,
or a conductor contact point. The pads a wire merely passes over are deliberately NOT
registered. They are electrically indistinguishable from the thousands of empty pads on
the board, and registering them would emit a flood of meaningless single-node nets that
every consumer (LVS floating-conductor reporting in particular) would have to filter
back out. That a wire physically occupies a hole is a geometric fact and belongs to the
router's occupancy index (occupancy.py), not to the connectivity graph.

Pure and deterministic: no I/O, no clock, no randomness. Output ordering is fully
sorted so extraction is reproducible and diffable.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import lru_cache

from .geometry import all_pin_holes, hole_key, is_inside_board, unusable_holes
from .model import (
    BoardSide,
    ComponentInstance,
    ConductorId,
    Footprint,
    HoleCoord,
    PerfDocument,
    contacts_every_path_hole,
)
from .stripboard import board_joins_holes, cut_holes, segment_of

# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------

#: Resolves a footprint id to its definition. Unknown ids are looked up a lot (once per
#: component per extraction), so callers typically hand in a dict.get-backed closure.
FootprintLookup = Callable[[str], Footprint | None]


@dataclass(frozen=True, slots=True, order=True)
class PhysicalNodeRef:
    hole: HoleCoord
    side: BoardSide


@dataclass(frozen=True, slots=True, order=True)
class PhysicalPinRef:
    component_ref: str
    pin: str


@dataclass(frozen=True, slots=True)
class PhysicalNet:
    #: Stable, derived from its lowest-sorted node -- not a counter.
    id: str
    nodes: tuple[PhysicalNodeRef, ...]
    pins: tuple[PhysicalPinRef, ...]
    conductor_ids: tuple[ConductorId, ...]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _pin_sort_key(pin: PhysicalPinRef) -> tuple[str, str]:
    return (pin.component_ref, pin.pin)


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class _Group:
    """Mutable accumulator for one union-find root, before sorting into a PhysicalNet."""

    nodes: list[PhysicalNodeRef] = field(default_factory=list)
    pins: list[PhysicalPinRef] = field(default_factory=list)
    conductor_ids: list[ConductorId] = field(default_factory=list)


def _net_id_for(lowest: PhysicalNodeRef) -> str:
    return f"net:{lowest.hole.col}:{lowest.hole.row}:{lowest.side}"


#: The last answer, with the document and lookup it was worked out for -- see
#: ``extract_physical_nets``. Held strongly, so the identity it is matched on cannot be
#: handed to another object while it is here.
_LAST_EXTRACTED: tuple[PerfDocument, FootprintLookup, tuple[PhysicalNet, ...]] | None = None


def extract_physical_nets(doc: PerfDocument, lookup: FootprintLookup) -> list[PhysicalNet]:
    """Every electrically-distinct island on the board, sorted deterministically.

    REMEMBERED FOR THE LAST DOCUMENT ASKED ABOUT. A document is immutable, so the same
    object always has the same answer, and it is mostly asked twice in a row: the
    autorouter reads the ratsnest of a board and then hands the same board to the router,
    which works out its net index from it again. On atmega328-relay's auto-place that was
    3480 calls, about 2.5 ms each, a thousand or more of them repeats. Matched by identity
    and nothing else -- an equal document built separately is worked out again, which is
    only slower, never wrong. The one entry is replaced whole, so a planner thread and the
    window reading it at once each see a consistent pair.
    """
    global _LAST_EXTRACTED
    last = _LAST_EXTRACTED
    if last is not None and last[0] is doc and last[1] is lookup:
        return list(last[2])
    nets = _extract_physical_nets(doc, lookup)
    _LAST_EXTRACTED = (doc, lookup, tuple(nets))
    return nets


def extract_physical_nets_unplated(
    doc: PerfDocument, lookup: FootprintLookup, holes: Iterable[HoleCoord]
) -> list[PhysicalNet]:
    """The islands as they would be if ``holes`` had no plating: what is soldered on their
    two faces stays two pieces of copper (rule a' is not applied there). A pin still joins
    its hole's faces -- the lead does that, not the plating.

    A question about the board, never its answer: LVS asks it of a short's pinless holes to
    find the one the short goes through. Not remembered, since each set of holes is asked
    about once."""
    return _extract_physical_nets(doc, lookup, unplated=frozenset(hole_key(h) for h in holes))


@lru_cache(maxsize=1 << 16)
def _node(col: int, row: int, side: BoardSide) -> PhysicalNodeRef:
    return PhysicalNodeRef(hole=HoleCoord(col, row), side=side)


#: Every pin on a board with the hole it stands in, in the order nets list them.
type _PinsInHoles = tuple[tuple[PhysicalPinRef, HoleCoord], ...]

#: The last board's pins, with the components and the lookup they were found for. Matched by
#: identity and held strongly, as ``_LAST_EXTRACTED`` is.
_LAST_PINS: tuple[tuple[ComponentInstance, ...], FootprintLookup, _PinsInHoles] | None = None


def _pins_in_holes(doc: PerfDocument, lookup: FootprintLookup) -> _PinsInHoles:
    """Where each pin stands. The autorouter asks for a board's nets after every connection
    it lays, and between two of them no part has moved."""
    global _LAST_PINS
    last = _LAST_PINS
    if last is not None and last[0] is doc.components and last[1] is lookup:
        return last[2]
    found: list[tuple[PhysicalPinRef, HoleCoord]] = []
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue  # Unknown footprint: skip silently, record nothing.
        for pin, hole in all_pin_holes(component, footprint):
            found.append((PhysicalPinRef(component_ref=component.ref, pin=pin.number), hole))
    found.sort(key=lambda entry: _pin_sort_key(entry[0]))
    pins = tuple(found)
    _LAST_PINS = (doc.components, lookup, pins)
    return pins


def _extract_physical_nets(
    doc: PerfDocument, lookup: FootprintLookup, *, unplated: frozenset[str] = frozenset()
) -> list[PhysicalNet]:
    """MEASURED. Routing a board of 57 parts asks for this 3500 times, and a quarter of the
    time went on text keys for the holes and on finding every pin again. A node is its
    (column, row, side) here, and a number in the union-find: which node is joined to which
    first makes no difference to the islands, and they are read off in sorted order."""
    index: dict[tuple[int, int, BoardSide], int] = {}
    parent: list[int] = []

    def touch(hole: HoleCoord, side: BoardSide) -> int:
        key = (hole.col, hole.row, side)
        at = index.get(key)
        if at is None:
            at = index[key] = len(parent)
            parent.append(at)
        return at

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        a, b = find(a), find(b)
        if a != b:
            parent[max(a, b)] = min(a, b)

    # --- Pass 1: component pins bridge top and bottom at their hole (rule a). ---
    pin_entries: list[tuple[PhysicalPinRef, int]] = []
    pin_holes: set[tuple[int, int]] = set()

    for pin_ref, hole in _pins_in_holes(doc, lookup):
        top = touch(hole, "top")
        union(top, touch(hole, "bottom"))
        pin_holes.add((hole.col, hole.row))
        pin_entries.append((pin_ref, top))

    # --- Pass 2: conductors (rules b and c). ---
    # Only CONTACT holes become nodes. For rule-b kinds that is every hole along the
    # path; for rule-c kinds it is the two endpoints only. Holes a rule-c conductor
    # merely passes over are not registered -- see the note in the module docstring.
    conductor_contact: dict[ConductorId, int] = {}

    for conductor in doc.conductors:
        path = conductor.path
        if len(path) == 0:
            continue
        touched = path if contacts_every_path_hole(conductor) else (path[0], path[-1])
        contact = touch(touched[0], conductor.side)
        for hole in touched[1:]:
            union(contact, touch(hole, conductor.side))
        conductor_contact[conductor.id] = contact

    # --- Pass 2b: a hole's pad joins what is soldered to it from either side (rule a'). ---
    #
    # A wire's end on the component side passes through its hole and is soldered underneath
    # exactly like a component lead -- to the pad a trace or a wire on the copper side in the
    # same hole is soldered to -- so it joins the hole's two sides for the same reason a pin
    # does. Only a pin used to, as the original engine had it, so a top jumper ending on a
    # trace's pad joined nothing: LVS called that board open, and could not see a short made
    # through it. Where the hole has no copper left (a bore took its pad, it is an undrilled
    # finger, a cut took the strip there) nothing joins, as nothing would.
    #
    # A finger off the grid (a rail's cell, geometry.finger_cells) has no hole at all, so
    # no plating: solder on its two faces is two pieces of copper.
    #
    # No node is ADDED, only two that are already here joined, which is why the fifteen
    # golden fixtures -- none of which has such a hole -- keep every node they had. The
    # TypeScript engine did not join them; see JOINED_BEYOND_TYPESCRIPT in
    # tests/test_connectivity.py.
    meeting = [
        (col, row)
        for col, row, side in index
        if side == "top" and (col, row) not in pin_holes and (col, row, "bottom") in index
    ]
    if meeting:
        no_copper = unusable_holes(doc) | cut_holes(doc)
        for col, row in meeting:
            hole = HoleCoord(col, row)
            key = hole_key(hole)
            if key not in unplated and key not in no_copper and is_inside_board(hole, doc.board):
                union(index[(col, row, "top")], index[(col, row, "bottom")])

    # --- Pass 3: the board's own joins (stripboard and breadboard only). ---
    #
    # A stripboard arrives with whole rows already joined, so some of this board's
    # connections were made by whoever manufactured it. A cut breaks a strip into two,
    # and stripboard.segment_of is the one answer to which run a hole is on.
    #
    # Only holes that ALREADY have a node take part. The strip physically joins all
    # thirty holes in its row, but the twenty-six nobody soldered into are electrically
    # indistinguishable from the empty pads this module deliberately does not register --
    # see the note in the docstring. Registering them would put every empty hole on the
    # board into a net, and every consumer would filter them straight back out.
    #
    # Every node in a hole takes part, whichever side it was registered on. A breadboard's
    # clip is INSIDE the hole and grips whatever is pushed into it from above, and a
    # stripboard link's end goes down through its hole and is soldered to the strip under
    # it, as a lead is. Only the copper side used to count on stripboard, so a link ending
    # in a free hole joined nothing: LVS called the ordinary way of linking two strips an
    # open, and could not see a link that shorted them.
    if board_joins_holes(doc.board):
        first_on: dict[tuple[int, int], int] = {}
        for (col, row, _side), at in index.items():
            segment = segment_of(doc, HoleCoord(col, row))
            if segment is not None:
                union(first_on.setdefault(segment, at), at)

    # --- Assemble the islands: in the order of their lowest node, each one's nodes and pins
    # in order, because the nodes and the pins are gone through in order. ---
    groups: dict[int, _Group] = {}
    for place in sorted(index):
        root = find(index[place])
        group = groups.get(root)
        if group is None:
            group = groups[root] = _Group()
        group.nodes.append(_node(*place))
    for pin_ref, at in pin_entries:
        groups[find(at)].pins.append(pin_ref)
    for conductor_id, at in conductor_contact.items():
        groups[find(at)].conductor_ids.append(conductor_id)

    return [
        PhysicalNet(
            id=_net_id_for(group.nodes[0]),
            nodes=tuple(group.nodes),
            pins=tuple(group.pins),
            conductor_ids=tuple(sorted(group.conductor_ids)),
        )
        for group in groups.values()
    ]


def net_of_pin(
    doc: PerfDocument, lookup: FootprintLookup, pin: PhysicalPinRef
) -> PhysicalNet | None:
    """The physical net containing a given pin, if any."""
    nets = extract_physical_nets(doc, lookup)
    for net in nets:
        if any(p == pin for p in net.pins):
            return net
    return None


def are_pins_connected(
    doc: PerfDocument,
    lookup: FootprintLookup,
    a: PhysicalPinRef,
    b: PhysicalPinRef,
) -> bool:
    """True iff the two pins end up in the same physical net."""
    nets = extract_physical_nets(doc, lookup)

    def net_of(pin: PhysicalPinRef) -> PhysicalNet | None:
        for net in nets:
            if any(p == pin for p in net.pins):
                return net
        return None

    net_a = net_of(a)
    net_b = net_of(b)
    return net_a is not None and net_b is not None and net_a.id == net_b.id
