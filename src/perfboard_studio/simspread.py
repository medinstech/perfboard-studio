"""What a circuit does with the parts that are in the drawer rather than the ones on the sheet.

A 10k resistor is anything from 9.5k to 10.5k, and a 10 uF electrolytic is anything at all, so
the 1.3 Hz a run shows is one of many. This runs the same circuit again and again with every
resistor and capacitor somewhere inside its tolerance, and says how far each net's voltage or
frequency goes, and which part takes it there.

Three sorts of run (:func:`tolerance_spread`): each part by itself at the top of its tolerance,
which says who matters; ``samples`` runs with every part drawn at random, evenly, which say what
to expect (``low`` to ``high``); and every part pushed the way that hurts, which says the worst
(``worst_low`` to ``worst_high``). A worst case takes all the parts being off together, so it is
kept apart: shown as one range it would pass for the usual.

Every run is settled by the document, the seed and its own number, so the answer is the same in
whatever order and however many at a time a :data:`~perfboard_studio.placer.Mapper` runs them.

Left at what they say, for now: the track of a potentiometer or a trimmer, coils, crystals,
semiconductors and what is inside a chip or a module. A circuit with a program in it is not run
at all: its pins are the program's to move. And a net that swings without repeating, or a hundred
times slower than another in the same circuit, is in no list: there is no one number to it.
"""

from __future__ import annotations

import math
import random
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING, Any, Literal

from .connectivity import FootprintLookup
from .model import NetId, PerfDocument
from .simchip import Program
from .simparts import quantity
from .simsolver import Capacitor, Resistor
from .simulation import SimSettings, Simulation, Wiring
from .system import circuit_parts

if TYPE_CHECKING:
    from .placer import Mapper

type SpreadKind = Literal["volts", "hertz"]
#: Why there is nothing to show: a program runs in it, the solver found no answer, or there is no
#: resistor and no capacitor in the run whose value it can read.
type NoSpread = Literal["program", "unsolved", "nothing-to-vary"]


@dataclass(frozen=True, slots=True)
class Spread:
    """How far one net goes: its voltage at rest, or on average where something else in the
    circuit swings, or how often it swings itself."""

    net: str
    net_id: NetId | None
    #: Its node in a run of this document (``simulation.Node.index``).
    node: int
    kind: SpreadKind
    #: With every part at what it says. None for a net that swings in some runs and not in that.
    nominal: float | None
    #: The furthest the runs with parts drawn at random went.
    low: float
    high: float
    #: The furthest any run went, with every part pushed one way or the other among them.
    worst_low: float
    worst_high: float
    #: The part that moves it most and its share of what all of them do, 0 to 1. None where no
    #: part moves it by anything that can be measured.
    part: str | None
    share: float
    #: In how many of the runs drawn at random it did not swing, and whether it does not in one
    #: of the worst. Nought and False for a voltage.
    stopped: int = 0
    worst_stopped: bool = False
    #: A part the simulation has no model of is on it.
    uncertain: bool = False


@dataclass(frozen=True, slots=True)
class SpreadReport:
    #: The one that goes furthest for its size first.
    spreads: tuple[Spread, ...]
    #: The parts that were varied and by how much, as a fraction: ("R1", 0.05).
    parts: tuple[tuple[str, float], ...]
    #: How many of the runs were drawn at random, how many there were of every sort, and how many
    #: of those had no answer and are in no range.
    samples: int
    runs: int
    lost: int
    reason: NoSpread | None = None


#: The spans of time an oscillator is looked for over, shortest first, in seconds.
_WINDOWS = (1e-3, 1e-2, 0.1, 1.0, 10.0, 100.0)
#: The most steps one of them is given: a fast oscillator is no more to be run for a hundred
#: seconds than waited for. Counted and not timed, so that every machine gives up at the same one.
_MOST_STEPS = 40_000
#: And once something was found to swing: a slower one beside it is worth less of a wait.
_MOST_STEPS_AFTER = 8_000
#: ``Simulation.advance`` asks whether to go on once in so many steps.
_STEPS_A_QUESTION = 8
#: Cycles a frequency is read over: with a period half as long again there are still four.
_CYCLES = 6
#: What the rest is averaged over where the circuit neither rests nor swings by itself: mains.
_DRIVEN_WINDOW = 0.5
#: Under these a difference is the measuring and not the part.
_LEAST_VOLTS = 1e-3
_LEAST_SHARE_OF_HERTZ = 3e-3
#: Runs handed to a mapper at once, between two looks at whether to go on.
_AT_ONCE = 8

_PER_CENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")


def stated_tolerance(value: str) -> float | None:
    """The tolerance a value has written on it, as a fraction: "10k 1%" is 0.01."""
    match = _PER_CENT.search(value)
    if match is None:
        return None
    stated = float(match[1].replace(",", ".")) / 100
    return stated if stated <= 0.5 else None


@dataclass(frozen=True, slots=True)
class _Job:
    """One run, and nothing in it that cannot be sent to another process."""

    doc: PerfDocument
    lookup: FootprintLookup
    wiring: Wiring
    settings: SimSettings | None
    #: What each part's value is multiplied by.
    factors: tuple[tuple[str, float], ...] = ()
    #: How long each net that swings has to be watched, by node. None before that is known.
    watch: tuple[tuple[int, float], ...] | None = None


@dataclass(frozen=True, slots=True)
class _Outcome:
    volts: Mapping[int, float]
    hertz: Mapping[int, float]
    lost: bool = False


_LOST = _Outcome({}, {}, lost=True)


def _made(job: _Job) -> Simulation:
    sim = Simulation(job.doc, job.lookup, wiring=job.wiring, window=_WINDOWS[0])
    if job.settings is not None:
        sim.restore(job.settings)
    for ref, factor in job.factors:
        for element in sim.models[ref].elements:
            if isinstance(element, Resistor):
                element.g /= factor
            elif isinstance(element, Capacitor):
                element.farads *= factor
    return sim


def _driven(sim: Simulation, settings: SimSettings | None) -> list[float]:
    """The frequencies that are put in from outside: no part in the circuit moves those."""
    given = [supply.hz for supply in sim.supplies if supply.hz and supply.on]
    given += [drive.hz for drive in (settings.drives.values() if settings else ()) if drive.kind in ("square", "sine")]
    return [hz * times for hz in given for times in (1, 2)]


def _swinging(sim: Simulation, driven: Sequence[float]) -> dict[int, float]:
    return {
        node.index: hertz for node in sim.nodes
        if not node.supply and (hertz := sim.frequency(node.index)) is not None
        and all(abs(hertz - given) > 0.02 * given for given in driven)
    }


def _average(sim: Simulation, node: int) -> float:
    """A net's voltage over the trace, each moment for as long as it lasted."""
    if not sim.trace:
        return sim.volts[node]
    total = took = 0.0
    for (t, a), (u, b) in pairwise(sim.trace):
        total += (a[node] + b[node]) / 2 * (u - t)
        took += u - t
    return total / took if took else sim.volts[node]


def _steady(sim: Simulation, node: int) -> bool:
    """Whether a net keeps to one voltage while others swing: what an average is worth telling of.
    ``Simulation.frequency`` calls half a volt a swing."""
    levels = [v[node] for _t, v in sim.trace]
    return max(levels, default=0.0) - min(levels, default=0.0) < 0.5


def _look(sim: Simulation, driven: Sequence[float], should_stop: Callable[[], bool] | None) -> dict[int, float]:
    """Which nets swing by themselves, each with the time to watch it over: found in the shortest
    window that holds three cycles of it, so a fast one is not looked for among slow samples."""
    found: dict[int, float] = {}
    for window in _WINDOWS:
        sim.set_window(window)
        asked = 0
        most = _MOST_STEPS_AFTER if found else _MOST_STEPS

        def going(most: int = most) -> bool:
            nonlocal asked
            asked += 1
            return asked * _STEPS_A_QUESTION < most and not (should_stop is not None and should_stop())

        if not sim.advance(sim.time + 2 * window, going):
            break
        for node, hertz in _swinging(sim, driven).items():
            found.setdefault(node, _CYCLES / hertz)
    return found


def _grouped(watch: Mapping[int, float]) -> tuple[tuple[int, float], ...]:
    """The nets to watch with as few windows as do: one that is within three times another is
    watched for as long as that."""
    windows: list[float] = []
    for seconds in sorted(watch.values(), reverse=True):
        if not windows or seconds * 3 < windows[-1]:
            windows.append(seconds)
    return tuple(sorted(
        (node, min(window for window in windows if window >= seconds)) for node, seconds in watch.items()
    ))


def _run(job: _Job, should_stop: Callable[[], bool] | None) -> _Outcome | None:
    """One run, wherever a mapper has it done; None when it was told to stop."""
    sim = _made(job)
    if not sim.nodes or sim.lost:
        return _LOST
    driven = _driven(sim, job.settings)
    going = None if should_stop is None else lambda: not should_stop()
    named = [node.index for node in sim.nodes if not node.supply]
    watch = dict(job.watch or ())
    if not watch:
        # Nothing swings with the parts as they are, so a circuit that rests is asked no more.
        rests = sim.settle()
        resting = {node: sim.volts[node] for node in named} if rests else {}
        if rests and job.watch is not None:
            return _Outcome(resting, {})
        watch = dict(_grouped(_look(sim, driven, should_stop)))
        if should_stop is not None and should_stop():
            return None
        if not watch and not sim.lost and resting:
            return _Outcome(resting, {})
        if not watch and not driven:
            return _LOST  # it neither rests nor repeats
        sim = _made(job)  # from the beginning, as every run that knows what to watch
    hertz: dict[int, float] = {}
    windows = sorted(set(watch.values())) or [_DRIVEN_WINDOW]
    for window in windows:
        sim.set_window(window)
        mine = {node for node, seconds in watch.items() if seconds == window}
        # A circuit that takes its time to start is given two more goes.
        for _go in range(3):
            if not sim.advance(sim.time + 1.5 * window, going):
                return _LOST if sim.lost else None
            hertz |= {node: seen for node, seen in _swinging(sim, driven).items() if node in mine}
            if mine <= hertz.keys():
                break
    return _Outcome({
        node: _average(sim, node) for node in named if node not in watch and (driven or _steady(sim, node))
    }, hertz)


def _varied(
    doc: PerfDocument, sim: Simulation, resistor: float, capacitor: float
) -> tuple[tuple[str, float], ...]:
    usual = {"resistor": resistor, "capacitor": capacitor}
    found: dict[str, float] = {}
    for part in circuit_parts(doc):
        model = sim.models.get(part.ref)
        if model is None or model.kind not in usual:
            continue
        # A link is a resistor of no ohms, and five per cent of nothing.
        if not quantity(part.value, "ohms" if model.kind == "resistor" else "farads"):
            continue
        stated = stated_tolerance(part.value)
        if off := usual[model.kind] if stated is None else stated:
            found[part.ref] = off
    return tuple(sorted(found.items()))


def _drawn(parts: Sequence[tuple[str, float]], seed: int, number: int) -> tuple[tuple[str, float], ...]:
    """What run ``number`` has every part at: a matter of the seed and the number alone."""
    chance = random.Random(f"{seed}/{number}")
    return tuple((ref, 1 + off * chance.uniform(-1, 1)) for ref, off in parts)


def tolerance_spread(
    doc: PerfDocument,
    lookup: FootprintLookup,
    *,
    wiring: Wiring = "circuit",
    settings: SimSettings | None = None,
    programs: Mapping[str, Program] | None = None,
    resistor: float = 0.05,
    capacitor: float = 0.20,
    samples: int = 40,
    seed: int = 1,
    keep_going: Callable[[int, int], bool] | None = None,
    mapper: Mapper | None = None,
) -> SpreadReport | None:
    """How far every net's voltage or frequency goes with parts inside their tolerance.

    ``resistor`` and ``capacitor`` are for the parts whose value does not state one ("10k 1%").
    ``settings`` is a run's own (``Simulation.settings``): its supplies, knobs and buttons.
    ``keep_going`` is asked with the runs done and the runs there will be, and False from it
    ends it all: the answer is then None. How many there will be is known once each part has been
    tried by itself, so that number grows once. ``mapper`` runs the runs elsewhere, a few at a
    time; the answer does not depend on it.
    """
    done, total = 0, 1 + samples

    def stopped() -> bool:
        return keep_going is not None and not keep_going(done, total)

    first = _Job(doc, lookup, wiring, settings)
    sim = _made(first)
    parts = _varied(doc, sim, resistor, capacitor)

    def none(reason: NoSpread) -> SpreadReport:
        return SpreadReport((), parts, 0, done, 0, reason)

    if programs:
        return none("program")
    if not parts:
        return none("nothing-to-vary")
    total += len(parts)

    if stopped():
        return None
    found = _run(first, stopped)
    if found is None:
        return None
    done = 1
    if found.lost:
        return none("unsolved")
    watch = _grouped({node: _CYCLES / hertz for node, hertz in found.hertz.items()})

    def each(factors: Iterable[tuple[tuple[str, float], ...]]) -> list[_Outcome] | None:
        nonlocal done
        jobs = [_Job(doc, lookup, wiring, settings, these, watch) for these in factors]
        out: list[_Outcome] = []
        while len(out) < len(jobs):
            if stopped():
                return None
            some = jobs[len(out):len(out) + (_AT_ONCE if mapper is not None else 1)]
            results: list[Any] = list(mapper(_run, some)) if mapper is not None else [_run(some[0], stopped)]
            if any(result is None for result in results):
                return None
            out += results
            done += len(some)
        return out

    alone = each(((ref, 1 + off),) for ref, off in parts)
    if alone is None:
        return None

    nets = [node for node in sim.nodes if not node.supply]
    effects: dict[tuple[int, SpreadKind], list[float]] = {}
    for node in nets:
        if (was := found.hertz.get(node.index)) is not None:
            effects[node.index, "hertz"] = [
                0.0 if one.lost else -was if (now := one.hertz.get(node.index)) is None
                else 0.0 if abs(now - was) < _LEAST_SHARE_OF_HERTZ * was else now - was
                for one in alone
            ]
        elif (rest := found.volts.get(node.index)) is not None:
            effects[node.index, "volts"] = [
                0.0 if abs(change := one.volts.get(node.index, rest) - rest) < _LEAST_VOLTS else change
                for one in alone
            ]
    # Every part pushed the way that takes a net up, and the way that takes it down. Nets that
    # hang on the same parts share their two runs.
    pushed: dict[tuple[int, ...], None] = {}
    for moves in effects.values():
        ways = tuple((move > 0) - (move < 0) for move in moves)
        if any(ways):
            pushed[ways] = pushed[tuple(-way for way in ways)] = None
    total = 1 + len(parts) + samples + len(pushed)
    random_ones = each(_drawn(parts, seed, number) for number in range(samples))
    if random_ones is None:
        return None
    worst = each(
        tuple((ref, 1 + off * way) for (ref, off), way in zip(parts, ways, strict=True) if way) for ways in pushed
    )
    if worst is None:
        return None

    rail = max((abs(supply.volts) for supply in sim.supplies), default=0.0) or 1.0
    spreads: list[tuple[float, Spread]] = []
    answered = [one for one in random_ones if not one.lost]
    others = [one for one in (*alone, *worst) if not one.lost]
    for node in nets:
        for kind in ("volts", "hertz"):
            nominal = getattr(found, kind).get(node.index)
            usual = [getattr(one, kind)[node.index] for one in answered if node.index in getattr(one, kind)]
            rare = [getattr(one, kind)[node.index] for one in others if node.index in getattr(one, kind)]
            if nominal is None and (kind == "volts" or not (usual or rare)):
                continue  # at rest in some of the runs, and that is what ``stopped`` says
            known = [nominal] if nominal is not None else []
            likely = usual + known or rare
            every = likely + rare
            moves = effects.get((node.index, kind), [])
            most = max(moves, key=abs, default=0.0)
            width = (max(every) - min(every)) / (rail if kind == "volts" else max(every))
            swings = kind == "hertz"
            spreads.append((width, Spread(
                net=node.name, net_id=node.net_id, node=node.index, kind=kind, nominal=nominal,
                low=min(likely), high=max(likely), worst_low=min(every), worst_high=max(every),
                part=parts[moves.index(most)][0] if most else None,
                share=abs(most) / math.fsum(map(abs, moves)) if most else 0.0,
                stopped=len(answered) - len(usual) if swings else 0,
                worst_stopped=swings and len(rare) < len(others),
                uncertain=node.uncertain,
            )))
    spreads.sort(key=lambda entry: (-round(entry[0], 9), entry[1].net, entry[1].node))
    everything = [*alone, *random_ones, *worst]
    return SpreadReport(
        tuple(spread for _width, spread in spreads), parts, samples, done, sum(one.lost for one in everything),
        None if spreads else "unsolved",
    )


__all__ = ["NoSpread", "Spread", "SpreadKind", "SpreadReport", "stated_tolerance", "tolerance_spread"]
