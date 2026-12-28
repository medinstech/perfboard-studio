"""The circuits the solver is held to ngspice on, each written once for both.

A circuit is this engine's own elements; ``netlist`` writes the same elements as SPICE cards,
with the figures read off the elements themselves, so the two cannot be given different parts.
``tools/compare_ngspice.py`` runs the cards and freezes what ngspice answers in
``spice_golden.json``; ``test_spice.py`` holds the engine to it, with no ngspice needed.

It proves the arithmetic: that the solver finds the voltages its own equations ask for. Whether
those equations are the part in your hand is the datasheet's business (``test_simulation.py``).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import pairwise

from perfboard_studio.simsolver import (
    Bjt,
    Capacitor,
    Diode,
    Element,
    Inductor,
    Mosfet,
    Resistor,
    Solver,
    Source,
)

#: ngspice's own thermal voltage at the 27 °C it runs at.
_VT = 1.380649e-23 * 300.15 / 1.602176634e-19


@dataclass(frozen=True)
class Bench:
    elements: tuple[Element, ...]
    seconds: float
    #: The nodes compared.
    watched: tuple[int, ...]
    #: The longest step either may take.
    step: float
    #: A source that is not steady, in SPICE's words.
    waves: dict[Element, str] = field(default_factory=dict)
    #: An oscillator is compared on its period and its swing, over the last half of the run:
    #: two right answers drift apart in phase.
    oscillates: bool = False
    #: How far apart they may be, in volts.
    within: float = 0.002

    @property
    def count(self) -> int:
        return 1 + max(n for e in self.elements for n in e.nodes)


def _sine(peak: float, hertz: float):
    return lambda t: peak * math.sin(2 * math.pi * hertz * t)


def _rectifier() -> Bench:
    """A bridge of 1N4007s from 12 V peak at 50 Hz into 100 uF and 470 ohms."""
    source = Source(1, 2, _sine(12, 50), 1.0)
    diodes = [Diode(a, k, 7e-9, 1.8 * 0.02585) for a, k in ((1, 3), (2, 3), (0, 1), (0, 2))]
    return Bench((source, *diodes, Capacitor(3, 0, 100e-6), Resistor(3, 0, 470)), 0.06, (3,),
                 5e-5, {source: "SIN(0 12 50)"})


def _amplifier() -> Bench:
    """One BC547 with emitter bypass: 20 mV in, some volts out, bent by its own curve."""
    source = Source(6, 0, _sine(0.02, 1000), 50.0)
    return Bench((
        Source(1, 0, 12.0, 0.1), Resistor(1, 2, 47e3), Resistor(2, 0, 10e3),
        Resistor(1, 3, 4.7e3), Resistor(4, 0, 1e3), Capacitor(4, 0, 10e-6),
        Capacitor(6, 2, 1e-6), Bjt(3, 2, 4, sign=1, beta=290), source,
    ), 0.02, (3, 4), 1e-5, {source: "SIN(0 0.02 1000)"}, within=0.005)


def _multivibrator() -> Bench:
    """Two transistors turning each other off, their bases driven volts below ground. The
    picofarads are the transistors' own: ngspice cannot follow a turn that takes no time."""
    return Bench((
        Source(1, 0, 5.0, 0.1), Resistor(1, 2, 1e3), Resistor(1, 3, 1e3),
        Resistor(1, 4, 47e3), Resistor(1, 5, 56e3), Capacitor(2, 5, 100e-9),
        Capacitor(3, 4, 100e-9), Capacitor(4, 0, 20e-12), Capacitor(5, 0, 20e-12),
        Capacitor(2, 0, 20e-12), Capacitor(3, 0, 20e-12),
        Bjt(2, 4, 0, sign=1, beta=200), Bjt(3, 5, 0, sign=1, beta=200),
    ), 0.06, (2, 3), 1e-5, oscillates=True, within=0.0002)


def _pedal() -> Bench:
    """A 2N5457 as a pedal's first stage, a guitar's 200 mV on a gate that a megohm holds down."""
    source = Source(6, 0, _sine(0.2, 440), 10e3)
    return Bench((
        Source(1, 0, 9.0, 0.1), Resistor(1, 2, 2.2e3), Resistor(3, 0, 1e3), Capacitor(3, 0, 10e-6),
        Capacitor(6, 4, 22e-9), Resistor(4, 0, 1e6), source,
        Mosfet(2, 4, 3, sign=1, threshold=-2.4, k=2 * 3e-3 / 2.4**2),
        Diode(4, 2, 1e-14, _VT), Diode(4, 3, 1e-14, _VT),
    ), 0.02, (2, 3), 1e-5, {source: "SIN(0 0.2 440)"}, within=0.005)


def _flyback() -> Bench:
    """A relay's coil switched off by a MOSFET, with the diode that takes its current."""
    gate = Source(4, 0, lambda t: 5.0 if t < 0.02 else 0.0, 100.0)
    return Bench((
        Source(1, 0, 12.0, 0.1), Inductor(1, 2, 0.3, 270.0), Diode(2, 1, 7e-9, 1.8 * 0.02585),
        Mosfet(2, 4, 0, sign=1, threshold=2.1, k=1 / (1.8 * 7.9)), gate, Resistor(4, 0, 1e5),
    # 43 ms, so that no sample falls in the microseconds where the coil runs dry at 23.4 ms.
    ), 0.043, (2,), 2e-5, {gate: "PULSE(5 0 0.02 1n 1n 1 2)"}, within=0.005)


BENCHES: dict[str, Bench] = {
    "divider": Bench((Source(1, 0, 9.0, 0.5), Resistor(1, 2, 1e3), Resistor(2, 0, 2.2e3),
                      Resistor(2, 3, 4.7e3), Resistor(3, 0, 330)), 1e-3, (2, 3), 1e-4),
    "rc": Bench((Source(1, 0, 5.0, 1.0), Resistor(1, 2, 1e3), Capacitor(2, 0, 1e-6)),
                5e-3, (2,), 1e-5),
    "ringing": Bench((Source(1, 0, 5.0, 1.0), Inductor(1, 2, 1e-3, 5.0), Capacitor(2, 0, 1e-6)),
                     2e-3, (2,), 1e-6),
    "leds": Bench((
        Source(1, 0, 5.0, 0.1), Resistor(1, 2, 220), Resistor(1, 3, 100),
        Diode(2, 0, 0.02 * math.exp(-2.0 / 0.1082), 0.1082),
        Diode(3, 0, 0.02 * math.exp(-3.2 / 0.1082), 0.1082),
    ), 1e-3, (2, 3), 1e-4),
    "zener": Bench((Source(1, 0, 12.0, 0.1), Resistor(1, 2, 470), Resistor(2, 0, 2.2e3),
                    Diode(0, 2, 1e-12, 1.5 * 0.02585, 5.1, 0.0612)), 1e-3, (2,), 1e-4),
    "saturated": Bench((Source(1, 0, 5.0, 0.1), Resistor(1, 2, 220), Resistor(1, 3, 4.7e3),
                        Bjt(2, 3, 0, sign=1, beta=290)), 1e-3, (2, 3), 1e-4),
    "pnp": Bench((Source(1, 0, 12.0, 0.1), Resistor(2, 0, 1e3), Resistor(3, 0, 470e3),
                  Bjt(2, 3, 1, sign=-1, beta=150)), 1e-3, (2, 3), 1e-4),
    "follower": Bench((Source(1, 0, 9.0, 0.1), Resistor(1, 2, 10e3), Resistor(2, 0, 10e3),
                       Mosfet(1, 2, 3, sign=1, threshold=2.1, k=0.0703), Resistor(3, 0, 100)),
                      1e-3, (3,), 1e-4),
    "rectifier": _rectifier(),
    "amplifier": _amplifier(),
    "multivibrator": _multivibrator(),
    "flyback": _flyback(),
    "pedal": _pedal(),
}


def netlist(name: str, bench: Bench) -> list[str]:
    """The same circuit as SPICE cards. Every figure comes off the element."""
    cards, models = [f"* {name}"], []
    for k, e in enumerate(bench.elements):
        on = " ".join(map(str, e.nodes))
        if isinstance(e, Source):
            wave = bench.waves.get(e, f"DC {e.volts!r}")
            cards += [f"V{k} s{k} {e.nodes[1]} {wave}", f"R{k} s{k} {e.nodes[0]} {e.ohms!r}"]
        elif isinstance(e, Resistor):
            cards.append(f"R{k} {on} {1 / e.g!r}")
        elif isinstance(e, Capacitor):
            cards.append(f"C{k} {on} {e.farads!r} ic=0")
        elif isinstance(e, Inductor):
            cards += [f"L{k} {e.nodes[0]} l{k} {e.henries!r} ic=0",
                      f"R{k} l{k} {e.nodes[1]} {e.ohms!r}"]
        elif isinstance(e, Diode):
            knee = f" BV={e._bv!r} IBV={e._bi!r} NBV={e._bn / _VT!r}" if e._bv else ""
            cards.append(f"D{k} {on} m{k}")
            models.append(f".model m{k} D(IS={e._is!r} N={e._n / _VT!r}{knee})")
        elif isinstance(e, Bjt):
            cards.append(f"Q{k} {on} m{k}")
            models.append(f".model m{k} {'NPN' if e._sign > 0 else 'PNP'}(IS={e._is!r} "
                          f"BF={e._bf!r} BR={e._br!r} NF={e._n / _VT!r} NR={e._n / _VT!r})")
        elif isinstance(e, Mosfet) and e._vth < 0:
            # A channel that is open with nothing on its gate is a JFET's; its junctions are beside it.
            cards.append(f"J{k} {on} m{k}")
            models.append(f".model m{k} NJF(VTO={e._vth!r} BETA={e._k / 2!r} LAMBDA=0 IS=1e-30)")
        elif isinstance(e, Mosfet):
            cards.append(f"M{k} {on} {e.nodes[2]} m{k} W=1 L=1")
            models.append(f".model m{k} {'NMOS' if e._sign > 0 else 'PMOS'}(LEVEL=1 "
                          f"VTO={e._sign * e._vth!r} KP={e._k!r} LAMBDA=0)")
        else:
            raise TypeError(type(e).__name__)
    return [*cards, *models, ".options temp=27 tnom=27 method=gear reltol=1e-4 abstol=1e-10 vntol=1e-7",
            f".tran {bench.step!r} {bench.seconds!r} 0 {bench.step!r} uic", ".end"]


type Trace = Sequence[tuple[float, Sequence[float]]]


def run(bench: Bench) -> list[tuple[float, tuple[float, ...]]]:
    """The same circuit in this engine: (time, the watched nodes' volts)."""
    solver = Solver(bench.count, bench.elements, max_step=bench.step)
    if any(wave.startswith("PULSE") for wave in bench.waves.values()):
        solver.breaks.append(lambda t: 0.02 if t < 0.02 else None)
    trace = []
    while solver.t < bench.seconds:
        solver.step()
        trace.append((solver.t, tuple(solver.v[n] for n in bench.watched)))
    return trace


def _rest(points: Sequence[tuple[float, float]]) -> float:
    """The level an oscillator rests at, over one side of its swing: the median over TIME.

    Its lowest sample was compared before, and that is one step of a few picoseconds in the
    middle of a turn: which one it lands on is the last bit of a rounding, so it came out as
    5 mV on one machine and 2 mV on another."""
    held = sorted(points)
    half, passed = sum(lasted for _, lasted in held) / 2, 0.0
    for volts, lasted in held:
        passed += lasted
        if passed >= half:
            return volts
    raise ValueError("it never went there")


def measured(bench: Bench, trace: Trace) -> dict[str, list[float]]:
    """What is compared: a run of samples to a node, or an oscillator's period and swing."""
    found: dict[str, list[float]] = {}
    for k, node in enumerate(bench.watched):
        points = [(t, v[k]) for t, v in trace]
        if bench.oscillates:
            late = [(t, v) for t, v in points if t > bench.seconds / 2]
            middle = (min(v for _, v in late) + max(v for _, v in late)) / 2
            held = [(v0, t1 - t0) for (t0, v0), (t1, _) in pairwise(late)]
            low = _rest([(v, lasted) for v, lasted in held if v < middle])
            high = _rest([(v, lasted) for v, lasted in held if v >= middle])
            ups = [t0 + (middle - v0) / (v1 - v0) * (t1 - t0)
                   for (t0, v0), (t1, v1) in pairwise(late)
                   if v0 < middle <= v1]
            found[f"{node}"] = [(ups[-1] - ups[0]) / (len(ups) - 1), low, high]
            continue
        samples = []
        at = 0
        for j in range(1, 41):
            t = bench.seconds * j / 41
            while points[at + 1][0] < t:
                at += 1
            (t0, v0), (t1, v1) = points[at], points[at + 1]
            samples.append(v0 + (v1 - v0) * (t - t0) / (t1 - t0) if t > t0 else v0)
        found[f"{node}"] = samples
    return found
