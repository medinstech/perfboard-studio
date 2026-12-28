"""What is wrong with a board that was built and does not work, from what a meter reads on it.

A fault is made in a copy of the circuit -- a joint that does not hold, solder between two holes,
a part the wrong way round, a resistor of another value -- and the copy is run. The faults under
which every reading is what the meter showed are the ones worth looking for, and what to measure
next is the net on which those that are left differ most.

One fault at a time: two at once would explain nearly any reading, and so nothing. What is
tried is what goes wrong in soldering; a chip that is dead inside is not among it.

Pure, like the simulation it runs: who calls gives the circuit and says how it is run.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import combinations, count, pairwise
from typing import Literal

from .connectivity import FootprintLookup
from .geometry import all_pin_holes
from .model import ComponentInstance, HoleCoord, Net, NetNode, PerfDocument
from .simparts import quantity
from .simulation import Simulation, Wiring

type Pin = tuple[str, str]
type FaultKind = Literal[
    "open-joint",  # a pin's joint, or the end of the wire to it, does not hold
    "broken-run",  # a wire or a solder run that does not reach
    "bridge",  # solder between two holes that are not to be joined
    "turned-round",  # a part put in the other way round
    "wrong-value",  # a resistor ten times too large or too small: one band misread
    "swapped",  # two resistors in one another's places
]

#: How likely each is before anything is measured, as a share of a whole tolerance: a tie goes to
#: the cold joint, which is most of what goes wrong.
_UNLIKELY: dict[FaultKind, float] = {
    "open-joint": 0.0, "bridge": 0.15, "broken-run": 0.15, "turned-round": 0.2, "wrong-value": 0.35,
    "swapped": 0.4,
}
#: What a reading may be off by and still be the same: a hand meter, and parts that are not
#: exactly the ones simulated.
_NEAR_V, _NEAR_SHARE = 0.15, 0.07
#: How long a circuit that never rests is looked at, in seconds, and the share of it that is
#: only its beginning.
_LOOK_S, _BEGINNING = 4.0, 0.4
#: How often such a run is asked whether to go on, which is every eighth step, before it is
#: stopped: with its timing capacitor off, a 555 runs at megahertz, and what it averages shows
#: long before the four seconds are over.
_MOST_ASKED = 400
#: A net that goes up and down oftener than this reads as its average on a meter.
_BLURS_HZ = 3.0
#: More resistors than this and swapping every two of them is no longer worth its time.
_MOST_SWAPPED = 24


@dataclass(frozen=True, slots=True)
class Measured:
    """What the meter showed, black probe on ground and red on this pin."""

    pin: Pin
    volts: float


@dataclass(frozen=True, slots=True)
class Fault:
    kind: FaultKind
    #: The parts it is about, and the pins to look at.
    refs: tuple[str, ...] = ()
    pins: tuple[Pin, ...] = ()
    #: The nets that a bridge joins, or the one that a run belongs to.
    nets: tuple[str, ...] = ()
    #: Where to look on the board: for a bridge, two holes side by side, and the next two.
    holes: tuple[HoleCoord, ...] = ()
    #: What the resistor would be.
    value: str = ""


@dataclass(frozen=True, slots=True)
class Suspect:
    fault: Fault
    #: What each reading would be under it, lowest and highest, in the order they were given.
    shows: tuple[tuple[float, float], ...]


@dataclass(frozen=True, slots=True)
class Point:
    """Somewhere to put the red probe."""

    net: str
    pin: Pin


@dataclass(frozen=True, slots=True)
class Findings:
    #: The likeliest first.
    suspects: tuple[Suspect, ...]
    #: Whether the board as it was meant to be gives the same readings.
    healthy: bool
    #: What tells the suspects apart best; None when nothing does.
    measure_next: Point | None
    tried: int


type Shown = dict[Pin, tuple[float, float]]
type Runs = Callable[[PerfDocument, Wiring], Simulation]


def points(simulation: Simulation) -> tuple[Point, ...]:
    """Every net a meter can be put on, with one pin of it to touch: the supplies first."""
    found = []
    for node in simulation.nodes:
        if node.index == 0 or node.net_id is None:
            continue
        pin = min(node.pins, key=lambda at: (len({p for p in node.pins if p[0] == at[0]}), at))
        found.append((not node.supply, node.name, Point(node.name, pin)))
    return tuple(point for _, _, point in sorted(found, key=lambda entry: entry[:2]))


def expected(simulation: Simulation, pins: Iterable[Pin]) -> Shown:
    """What a meter would show on each pin once the circuit is where it goes: the same number
    twice where it stands still, the lowest and highest where a needle would follow it."""
    asked = {pin: node for pin in pins if (node := simulation.node_of(*pin)) is not None}
    if simulation.settle():
        return {pin: (simulation.volts[node], simulation.volts[node]) for pin, node in asked.items()}
    began = simulation.time
    asks = count()
    simulation.advance(began + _LOOK_S, lambda: next(asks) < _MOST_ASKED)
    beginning = began + (simulation.time - began) * _BEGINNING
    late = [entry for entry in simulation.trace if entry[0] >= beginning]
    if len(late) < 2:
        late = list(simulation.trace)[-2:]
    shown: Shown = {}
    for pin, node in asked.items():
        seen = [volts[node] for _, volts in late] or [0.0]
        low, high = min(seen), max(seen)
        if high - low > _NEAR_V and _often(late, node, low, high) > _BLURS_HZ:
            total = sum((a[1][node] + b[1][node]) / 2 * (b[0] - a[0]) for a, b in pairwise(late))
            low = high = total / (late[-1][0] - late[0][0])
        shown[pin] = (low, high)
    return shown


def _often(trace: Sequence[tuple[float, tuple[float, ...]]], node: int, low: float, high: float) -> float:
    """How many times a second it goes up past its middle."""
    middle = (low + high) / 2
    ups = sum(1 for a, b in pairwise(trace) if a[1][node] < middle <= b[1][node])
    return ups / max(trace[-1][0] - trace[0][0], 1e-9)


def _miss(read: float, shown: tuple[float, float]) -> float:
    """How far a reading is outside what is shown, 1 being as far as it may be."""
    low, high = shown
    out = max(low - read, read - high, 0.0)
    return out / (_NEAR_V + _NEAR_SHARE * max(abs(read), abs(low), abs(high)))


def _apart(a: tuple[float, float], b: tuple[float, float]) -> bool:
    """Whether a meter tells the two from one another."""
    return _miss(a[0], b) > 1 or _miss(a[1], b) > 1 or _miss(b[0], a) > 1 or _miss(b[1], a) > 1


# -- making faults -----------------------------------------------------------------------------


def _without(nets: tuple[Net, ...], pin: Pin) -> tuple[Net, ...]:
    return tuple(
        replace(net, nodes=tuple(n for n in net.nodes if (n.component_ref, n.pin) != pin)) for net in nets
    )


def _renamed(nets: tuple[Net, ...], names: dict[Pin, Pin]) -> tuple[Net, ...]:
    """Every pin of ``names`` where the other one was."""
    return tuple(
        replace(net, nodes=tuple(
            NetNode(*names.get((n.component_ref, n.pin), (n.component_ref, n.pin))) for n in net.nodes
        ))
        for net in nets
    )


def _faults(doc: PerfDocument, lookup: FootprintLookup, base: Simulation) -> Iterator[tuple[Fault, PerfDocument, Wiring]]:
    """Every fault there is to try, and the circuit with it in."""
    at: dict[Pin, HoleCoord] = {}
    placed: dict[str, ComponentInstance] = {component.ref: component for component in doc.components}
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is not None:
            at |= {(component.ref, pin.number): hole for pin, hole in all_pin_holes(component, footprint)}
    held = [(net, [(n.component_ref, n.pin) for n in net.nodes if n.component_ref in placed]) for net in doc.nets]

    for net, pins in held:
        for pin in pins:
            if len(pins) > 1:
                yield (Fault("open-joint", (pin[0],), (pin,), (net.name,), (at[pin],) if pin in at else ()),
                       replace(doc, nets=_without(doc.nets, pin)), "circuit")

    yield from _bridges(doc, lookup, base)
    yield from _turned(doc, lookup, at)
    yield from _values(doc, at)

    # A run that leaves more than one pin on each side of it; one pin alone is an open joint.
    for index, conductor in enumerate(doc.conductors):
        broken = replace(doc, conductors=doc.conductors[:index] + doc.conductors[index + 1:])
        of = next((net for net in doc.nets if net.id == conductor.net_id), None)
        if of is None:
            continue
        run = Simulation(broken, lookup, wiring="board")
        sides: dict[int | None, int] = {}
        for node in of.nodes:
            where = run.node_of(node.component_ref, node.pin)
            sides[where] = sides.get(where, 0) + 1
        if sum(count > 1 for count in sides.values()) > 1:
            yield (Fault("broken-run", (), (), (of.name,), (conductor.path[0], conductor.path[-1])),
                   broken, "board")


def _bridges(
    doc: PerfDocument, lookup: FootprintLookup, base: Simulation
) -> Iterator[tuple[Fault, PerfDocument, Wiring]]:
    """Solder between two holes side by side whose copper is not one another's. Two nets that are
    side by side in several places are one fault, with every one of them to look at."""
    holes = base.holes(doc, lookup)
    by_node = {node.index: node for node in base.nodes}
    between: dict[tuple[int, int], list[HoleCoord]] = {}
    for (col, row), here in sorted(holes.items(), key=lambda entry: (entry[0][1], entry[0][0])):
        for beside in ((col + 1, row), (col, row + 1)):
            there = holes.get(beside)
            if there is not None and there != here:
                between.setdefault((min(here, there), max(here, there)), []).extend(
                    (HoleCoord(col, row), HoleCoord(*beside)))
    nets = {net.id: net for net in doc.nets}
    for pair, places in between.items():
        # The ground, or else a supply, takes the other in: it is still there to be found.
        found = sorted((by_node[index] for index in pair if index in by_node),
                       key=lambda node: (node.index != 0, not node.supply))
        ids = [node.net_id for node in found if node.net_id is not None]
        if len(set(ids)) < 2:
            continue
        keep, gone = ids
        whole = replace(nets[keep], nodes=nets[keep].nodes + nets[gone].nodes)
        yield (Fault("bridge", (), (), tuple(node.name for node in found), tuple(places)),
               replace(doc, nets=tuple(whole if net.id == keep else net for net in doc.nets if net.id != gone)),
               "circuit")


#: What goes in either way round without a word, and does not work the one way.
_THREE_IN_A_ROW = frozenset({"to92", "to220"})


def _turned(
    doc: PerfDocument, lookup: FootprintLookup, at: dict[Pin, HoleCoord]
) -> Iterator[tuple[Fault, PerfDocument, Wiring]]:
    for component in doc.components:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            continue
        numbers = [pin.number for pin in footprint.pins]
        count = len(numbers)
        archetype = footprint.body.archetype
        if count == 2 and footprint.polarized:
            other = dict(zip(numbers, reversed(numbers), strict=True))
        elif count == 3 and archetype in _THREE_IN_A_ROW:
            other = {numbers[0]: numbers[2], numbers[2]: numbers[0]}
        elif archetype == "dip" and count % 2 == 0:
            half = count // 2
            other = {numbers[k]: numbers[(k + half) % count] for k in range(count)}
        else:
            continue
        ref = component.ref
        yield (Fault("turned-round", (ref,), tuple((ref, n) for n in numbers[:1]), (),
                     tuple(at[(ref, n)] for n in numbers[:1] if (ref, n) in at)),
               replace(doc, nets=_renamed(doc.nets, {(ref, a): (ref, b) for a, b in other.items()})), "circuit")


_RESISTOR = re.compile(r"R\d")


def _values(doc: PerfDocument, at: dict[Pin, HoleCoord]) -> Iterator[tuple[Fault, PerfDocument, Wiring]]:
    resistors = [
        (component, ohms) for component in doc.components
        if _RESISTOR.match(component.ref) and (ohms := quantity(component.value, "ohms"))
    ]

    def changed(values: dict[str, str]) -> PerfDocument:
        return replace(doc, components=tuple(
            replace(c, value=values[c.ref]) if c.ref in values else c for c in doc.components
        ))

    def holes(*refs: str) -> tuple[HoleCoord, ...]:
        return tuple(hole for (ref, _), hole in at.items() if ref in refs)

    for component, ohms in resistors:
        for times in (10.0, 0.1):
            value = _spelt(ohms * times)
            yield (Fault("wrong-value", (component.ref,), (), (), holes(component.ref), value),
                   changed({component.ref: value}), "circuit")
    if len(resistors) <= _MOST_SWAPPED:
        for (a, a_ohms), (b, b_ohms) in combinations(resistors, 2):
            if a_ohms != b_ohms:
                yield (Fault("swapped", (a.ref, b.ref), (), (), holes(a.ref, b.ref)),
                       changed({a.ref: b.value, b.ref: a.value}), "circuit")


def _spelt(ohms: float) -> str:
    for scale, letter in ((1e6, "M"), (1e3, "k")):
        if ohms >= scale * 0.9995:
            return f"{ohms / scale:.4g}{letter}"
    return f"{ohms:.4g}"


# -- looking for them --------------------------------------------------------------------------


def find_faults(
    doc: PerfDocument,
    lookup: FootprintLookup,
    readings: Sequence[Measured],
    *,
    runs: Runs | None = None,
    keep_going: Callable[[float], bool] | None = None,
) -> Findings | None:
    """Every single fault under which the board reads what the meter showed. ``runs`` makes the
    simulation of a circuit, with its supplies, switches and programs as they are on the bench.
    ``keep_going`` is told the share that is done, and False from it stops, which gives None."""
    begun = runs or (lambda circuit, wiring: Simulation(circuit, lookup, wiring=wiring))
    base = begun(doc, "circuit")
    # A battery at 8.4 V is no fault: what is read on a supply is what that supply gives.
    read = {base.node_of(*reading.pin): reading.volts for reading in readings}
    gives = {
        supply.id: read[supply.plus] for supply in base.supplies
        if supply.plus in read and not supply.hz and 0.6 < read[supply.plus] / (supply.volts or 1.0) < 1.15
    }

    def make(circuit: PerfDocument, wiring: Wiring) -> Simulation:
        simulation = begun(circuit, wiring)
        for supply in simulation.supplies:
            if supply.id in gives:
                simulation.set_supply(supply.id, gives[supply.id], supply.on)
        return simulation

    everywhere = points(base)
    pins = list(dict.fromkeys([reading.pin for reading in readings] + [point.pin for point in everywhere]))
    normal = expected(make(doc, "circuit"), pins)

    def fits(shown: Shown) -> float | None:
        """How far the worst reading is from what is shown, and None for too far."""
        worst = 0.0
        for reading in readings:
            miss = _miss(reading.volts, shown.get(reading.pin, (0.0, 0.0)))
            if miss > 1:
                return None
            worst = max(worst, miss)
        return worst

    tries = list(_faults(doc, lookup, base))
    left: list[tuple[float, Fault, Shown]] = []
    for done, (fault, circuit, wiring) in enumerate(tries):
        if keep_going is not None and not keep_going(done / len(tries)):
            return None
        shown = expected(make(circuit, wiring), pins)
        miss = fits(shown)
        # One that changes nothing a meter sees is no answer to why the board does not work.
        if miss is None or not any(_apart(shown.get(pin, (0.0, 0.0)), normal.get(pin, (0.0, 0.0))) for pin in pins):
            continue
        left.append((miss + _UNLIKELY[fault.kind], fault, shown))
    left.sort(key=lambda entry: entry[0])
    left = _together(left)
    return Findings(
        tuple(
            Suspect(fault, tuple(shown.get(reading.pin, (0.0, 0.0)) for reading in readings))
            for _, fault, shown in left
        ),
        bool(readings) and fits(normal) is not None,
        _tells_apart([shown for _, _, shown in left], everywhere, {reading.pin for reading in readings}),
        len(tries),
    )


def _together(left: list[tuple[float, Fault, Shown]]) -> list[tuple[float, Fault, Shown]]:
    """The two legs of one part, either of which leaves it out of the circuit, as one."""
    out: list[tuple[float, Fault, Shown]] = []
    for score, fault, shown in left:
        for k, (first, other, its) in enumerate(out):
            if (
                fault.kind == other.kind == "open-joint" and fault.refs == other.refs
                and not any(_apart(shown.get(pin, (0.0, 0.0)), its.get(pin, (0.0, 0.0))) for pin in its)
            ):
                out[k] = (first, replace(
                    other, pins=other.pins + fault.pins, holes=other.holes + fault.holes,
                    nets=tuple(dict.fromkeys(other.nets + fault.nets)),
                ), its)
                break
        else:
            out.append((score, fault, shown))
    return out


def _tells_apart(left: Sequence[Shown], everywhere: Sequence[Point], known: set[Pin]) -> Point | None:
    """The net on which the most pairs of what is left read differently."""
    best, most = None, 0
    for point in everywhere:
        if point.pin in known:
            continue
        shown = [entry.get(point.pin, (0.0, 0.0)) for entry in left]
        pairs = sum(_apart(a, b) for a, b in combinations(shown, 2))
        if pairs > most:
            best, most = point, pairs
    return best


__all__ = ["Fault", "Findings", "Measured", "Point", "Suspect", "expected", "find_faults", "points"]
