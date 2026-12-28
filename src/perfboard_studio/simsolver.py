"""The arithmetic under the board simulation: a small circuit solver.

Nodal analysis over a handful of element kinds, solved in pure Python. No numpy and no
SPICE: the circuits a perfboard holds are tens of nodes, the application depends on
neither, and the engine has to stay a thing the MCP server and the headless run can import.
What a PART is made of -- which of these elements stand in for an NE555 -- is
``simulation.py``'s business; nothing here has heard of a document.

FOUR CHOICES, each made to be boring rather than fast:

- **Every source has a series resistance**, so every element is a conductance and a current
  and the matrix is purely nodal. An ideal voltage source needs a row of its own with a zero
  on its diagonal, which needs pivoting; a real one has an internal resistance anyway.
- **The order of elimination is worked out once**, from which nodes touch which
  (:class:`_Lu`), and replayed for every solve. Numbers change on each Newton pass and the
  shape never does.
- **Backward Euler, then BDF2.** Both are L-stable: a 10 us supply time constant under a
  20 ms step settles instead of ringing, which the trapezoidal rule would do for ever. The
  first step after anything jumps is Euler, since the past says nothing about it.
- **A switch is not a steep curve.** A 555's flip-flop, a gate, a relay's blade and a
  counter are :class:`Discrete`: linear between events, with a state that changes only on an
  accepted step. The step is cut back until it lands on the threshold, so a timer's period
  is the circuit's and not the step's.

Voltages are measured from node 0. Currents are INTO the element at each of its nodes, so an
element's power is the sum of v x i over them, whatever it is.

Pure and deterministic, like the rest of the engine: time is a number that goes up when
:meth:`Solver.step` is called, and the caller decides how often.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Hashable, Sequence
from typing import Any

#: The reference node.
GROUND = 0
#: From every node to ground, so a node nothing drives still has an answer. 10 V across it
#: is a nanoamp, far under anything a perfboard is built to do.
GMIN = 1e-10
#: kT/q at room temperature.
VT = 0.02585

_MAX_NEWTON = 80
#: How often a circuit that has thrown itself over is let go a little further.
_MAX_LET_GO = 2000
#: Newton has settled when no node moves further than this between passes.
_V_REL = 1e-4
_V_ABS = 1e-5
#: The error one step may add to a stored voltage: a thousandth of it, and half a millivolt.
_LTE_REL = 1e-3
_LTE_ABS = 5e-4
#: The shortest step there is. Past it the solver says it cannot follow the circuit.
_MIN_STEP = 1e-12


class SolverError(Exception):
    """The equations did not settle. The circuit is beyond this solver, or impossible."""


# ---------------------------------------------------------------------------
# The matrix
# ---------------------------------------------------------------------------


class _Lu:
    """A sparse matrix with one shape, factored as often as its numbers change.

    Pivots are taken on the diagonal in minimum-degree order. That is safe because every
    node has at least ``GMIN`` on its diagonal and every element here adds to it.
    """

    __slots__ = ("_back", "_order", "_plan", "size", "slots", "trash")

    def __init__(self, count: int, pairs: set[tuple[int, int]]) -> None:
        rows: dict[int, set[int]] = {n: {n} for n in range(1, count)}
        for i, j in pairs:
            if i and j:
                # Kept symmetric in SHAPE: a transistor couples collector to base and not
                # the other way about, and an ordering by degree wants an undirected graph.
                rows[i].add(j)
                rows[j].add(i)
        left = {n: set(row) for n, row in rows.items()}
        order: list[int] = []
        while left:
            pivot = min(left, key=lambda n: (len(left[n]), n))
            touching = left.pop(pivot)
            touching.discard(pivot)
            order.append(pivot)
            for i in touching:
                left[i].discard(pivot)
                left[i] |= touching
                rows[i] |= touching
        self.slots: dict[tuple[int, int], int] = {}
        for i in sorted(rows):
            for j in sorted(rows[i]):
                self.slots[(i, j)] = len(self.slots)
        #: Where a stamp on the ground row or column goes to be ignored.
        self.trash = len(self.slots)
        self.size = self.trash + 1
        place = {n: k for k, n in enumerate(order)}
        # Per pivot: its own slot, then for each row below it, that row, its slot in the
        # pivot's column, and the (target, source) slot pairs the elimination touches.
        plan: list[tuple[int, int, tuple[tuple[int, int, tuple[tuple[int, int], ...]], ...]]] = []
        back: list[tuple[int, int, tuple[tuple[int, int], ...]]] = []
        for k, pivot in enumerate(order):
            later = sorted((j for j in rows[pivot] if place[j] > k), key=lambda j: place[j])
            plan.append(
                (
                    pivot,
                    self.slots[(pivot, pivot)],
                    tuple(
                        (
                            i,
                            self.slots[(i, pivot)],
                            tuple((self.slots[(i, j)], self.slots[(pivot, j)]) for j in later),
                        )
                        for i in later
                    ),
                )
            )
            back.append(
                (
                    pivot,
                    self.slots[(pivot, pivot)],
                    tuple((self.slots[(pivot, j)], j) for j in later),
                )
            )
        self._plan = plan
        self._back = list(reversed(back))
        self._order = order

    def slot(self, i: int, j: int) -> int:
        return self.slots[(i, j)] if i and j else self.trash

    def solve(self, a: list[float], b: list[float]) -> list[float]:
        """Solve in place: ``a`` and ``b`` are used up, and ``b`` is returned as the answer."""
        for pivot, diagonal, below in self._plan:
            d = a[diagonal]
            if d == 0.0 or d != d:
                raise SolverError("singular")
            top = b[pivot]
            for row, column, pairs in below:
                factor = a[column]
                if factor == 0.0:
                    continue
                factor /= d
                for target, source in pairs:
                    a[target] -= factor * a[source]
                b[row] -= factor * top
        for pivot, diagonal, after in self._back:
            total = b[pivot]
            for slot, j in after:
                total -= a[slot] * b[j]
            b[pivot] = total / a[diagonal]
        b[0] = 0.0
        return b


# ---------------------------------------------------------------------------
# Elements
# ---------------------------------------------------------------------------


class Element:
    """Something between nodes. ``stamp`` adds its conductances and currents to the system."""

    nodes: tuple[int, ...]
    _s: tuple[int, ...] = ()

    def bind(self, slot: Callable[[int, int], int]) -> None:
        """Learn where in the matrix each pair of this element's nodes is kept."""
        self._s = tuple(slot(i, j) for i in self.nodes for j in self.nodes)

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        raise NotImplementedError

    def currents(self, v: Sequence[float]) -> tuple[float, ...]:
        """The current into the element at each of its nodes."""
        raise NotImplementedError


class Resistor(Element):
    """A conductance somebody may change: a resistor, a pot's track, a contact."""

    def __init__(self, a: int, b: int, ohms: float) -> None:
        self.nodes = (a, b)
        self.g = 1.0 / max(ohms, 1e-3)

    def set_ohms(self, ohms: float) -> None:
        self.g = 1.0 / max(ohms, 1e-3)

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        g = self.g
        s = self._s
        a[s[0]] += g
        a[s[1]] -= g
        a[s[2]] -= g
        a[s[3]] += g

    def currents(self, v: Sequence[float]) -> tuple[float, ...]:
        i = self.g * (v[self.nodes[0]] - v[self.nodes[1]])
        return (i, -i)


class Source(Element):
    """A voltage behind a resistance, plus to minus, as a function of time.

    ``on`` False is a source taken off the board: no voltage and no path through it.
    """

    def __init__(
        self, plus: int, minus: int, volts: float | Callable[[float], float], ohms: float
    ) -> None:
        self.nodes = (plus, minus)
        self.ohms = max(ohms, 1e-3)
        self.on = True
        self._wave: Callable[[float], float] = (
            volts if callable(volts) else (lambda _t, _v=float(volts): _v)  # type: ignore[misc]
        )
        self.volts = self._wave(0.0)

    def set_wave(self, volts: float | Callable[[float], float], t: float = 0.0) -> None:
        self._wave = volts if callable(volts) else (lambda _t, _v=float(volts): _v)  # type: ignore[misc]
        self.volts = self._wave(t)

    def at(self, t: float) -> None:
        self.volts = self._wave(t)

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        if not self.on:
            return
        g = 1.0 / self.ohms
        s = self._s
        a[s[0]] += g
        a[s[1]] -= g
        a[s[2]] -= g
        a[s[3]] += g
        i = g * self.volts
        b[self.nodes[0]] += i
        b[self.nodes[1]] -= i

    def currents(self, v: Sequence[float]) -> tuple[float, ...]:
        if not self.on:
            return (0.0, 0.0)
        i = (v[self.nodes[0]] - v[self.nodes[1]] - self.volts) / self.ohms
        return (i, -i)


class Storage(Element):
    """An element with a past: a capacitor's voltage or an inductor's current.

    ``x`` is what it stores now and ``history`` what it stored at the last steps, newest
    first; the solver sets ``c0`` and ``past`` before each step, so that the derivative of
    ``x`` is ``c0 * x + past``. ``c0`` zero is DC, where nothing changes.
    """

    x: float
    history: list[float]
    c0: float
    past: float
    #: How many times further off than another one it may be in a step.
    slack: float = 1.0

    def stored(self, v: Sequence[float]) -> float:
        raise NotImplementedError


class Capacitor(Storage):
    """Two plates."""

    def __init__(self, a: int, b: int, farads: float) -> None:
        self.nodes = (a, b)
        self.farads = farads
        self.x = 0.0
        self.history = [0.0]
        self.c0 = 0.0
        self.past = 0.0

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        if self.c0 == 0.0:
            return
        g = self.farads * self.c0
        i = self.farads * self.past
        s = self._s
        a[s[0]] += g
        a[s[1]] -= g
        a[s[2]] -= g
        a[s[3]] += g
        b[self.nodes[0]] -= i
        b[self.nodes[1]] += i

    def stored(self, v: Sequence[float]) -> float:
        return v[self.nodes[0]] - v[self.nodes[1]]

    def currents(self, v: Sequence[float]) -> tuple[float, ...]:
        i = self.farads * (self.c0 * self.stored(v) + self.past) if self.c0 else 0.0
        return (i, -i)


class Clock(Capacitor):
    """What a part inside keeps its time with: a steady current charges it, which a step of any
    length gets right, and how it is emptied afterwards is nobody's business. So no step is ever
    made shorter for its sake."""

    slack = 1e9


class Inductor(Storage):
    """An inductance and the resistance of its own wire, in series."""

    def __init__(self, a: int, b: int, henries: float, ohms: float) -> None:
        self.nodes = (a, b)
        self.henries = henries
        self.ohms = max(ohms, 1e-3)
        self.x = 0.0
        #: The most it has carried of late.
        self.carried = 0.0
        self.history = [0.0]
        self.c0 = 0.0
        self.past = 0.0

    def _norton(self) -> tuple[float, float]:
        g = 1.0 / (self.ohms + self.henries * self.c0)
        return g, -g * self.henries * self.past

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        g, i = self._norton()
        s = self._s
        a[s[0]] += g
        a[s[1]] -= g
        a[s[2]] -= g
        a[s[3]] += g
        b[self.nodes[0]] -= i
        b[self.nodes[1]] += i

    def stored(self, v: Sequence[float]) -> float:
        g, i = self._norton()
        return g * (v[self.nodes[0]] - v[self.nodes[1]]) + i

    def currents(self, v: Sequence[float]) -> tuple[float, ...]:
        i = self.stored(v)
        return (i, -i)


class Winding(Inductor):
    """A motor's winding from ``a`` to ``b``, less the voltage of ``speed`` over ground, which
    is what the turning makes against it; and what it draws is put into ``speed``.

    The rotor hangs from ground and not from the motor's own pins on purpose. It is a very
    large capacitor, and in a short step a larger conductance still: across a pin nothing else
    holds, it is all there is on that node's diagonal, and what is left of the diagonal once
    its own node is eliminated is rounding.
    """

    def __init__(self, a: int, b: int, speed: int, henries: float, ohms: float) -> None:
        super().__init__(a, b, henries, ohms)
        self.nodes = (a, b, speed)

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        g, i = self._norton()
        for k, (row, one) in enumerate(zip(self.nodes, (1.0, -1.0, -1.0), strict=True)):
            for j, other in enumerate((1.0, -1.0, -1.0)):
                a[self._s[3 * k + j]] += g * one * other
            b[row] -= i * one

    def stored(self, v: Sequence[float]) -> float:
        g, i = self._norton()
        a, b, speed = self.nodes
        return g * (v[a] - v[b] - v[speed]) + i

    def currents(self, v: Sequence[float]) -> tuple[float, ...]:
        i = self.stored(v)
        return (i, -i, -i)


class Nonlinear(Element):
    """An element whose stamp depends on the guess. ``settled`` is False while it is still
    holding a junction back from the voltage the last pass asked for."""

    settled = True

    def forget(self) -> None:
        """Start the junction's own memory again, for a solve from nothing."""


def _limited(new: float, old: float, scale: float, critical: float) -> float:
    """How far a junction may be moved in one pass (SPICE's ``pnjlim``): an exponential
    taken a volt too far is a current no later pass comes back from."""
    if new > critical and abs(new - old) > 2 * scale:
        if old > 0:
            step = 1 + (new - old) / scale
            return old + scale * math.log(step) if step > 0 else critical
        return scale * math.log(max(new / scale, 1e-30)) if new > 0 else critical
    return new


class Diode(Nonlinear):
    """A junction, with a reverse breakdown when it is given one.

    ``scale`` is n x VT: how many volts multiply the current by e. An LED's is taken wide
    enough to carry its series resistance too, so it needs no node of its own inside.
    """

    def __init__(
        self,
        anode: int,
        cathode: int,
        saturation: float,
        scale: float,
        breakdown: float | None = None,
        breakdown_scale: float = 0.05,
        breakdown_amps: float = 5e-3,
    ) -> None:
        self.nodes = (anode, cathode)
        self._is = saturation
        self._n = scale
        self._critical = scale * math.log(scale / (math.sqrt(2) * saturation))
        self._bv = breakdown
        self._bn = breakdown_scale
        self._bi = breakdown_amps
        self._at = 0.0

    def forget(self) -> None:
        self._at = 0.0

    def _law(self, vd: float) -> tuple[float, float]:
        e = math.exp(min(vd / self._n, 200.0))
        i = self._is * (e - 1.0)
        g = self._is * e / self._n
        if self._bv is not None:
            r = self._bi * math.exp(min((-vd - self._bv) / self._bn, 200.0))
            i -= r
            g += r / self._bn
        return i, g

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        p, n = self.nodes
        wanted = v[p] - v[n]
        vd = _limited(wanted, self._at, self._n, self._critical)
        if self._bv is not None and wanted < -self._bv + 10 * self._bn:
            # The same hold on the way into breakdown, seen from its own knee.
            knee = self._bn * math.log(self._bn / (math.sqrt(2) * self._bi) + 1.0)
            vd = -_limited(-wanted - self._bv, -self._at - self._bv, self._bn, knee) - self._bv
        self.settled = abs(vd - wanted) <= _V_REL * abs(wanted) + _V_ABS
        self._at = vd
        i, g = self._law(vd)
        g += GMIN
        i0 = i - g * vd
        s = self._s
        a[s[0]] += g
        a[s[1]] -= g
        a[s[2]] -= g
        a[s[3]] += g
        b[p] -= i0
        b[n] += i0

    def currents(self, v: Sequence[float]) -> tuple[float, ...]:
        i = self._law(v[self.nodes[0]] - v[self.nodes[1]])[0]
        return (i, -i)


class Bjt(Nonlinear):
    """Ebers-Moll, transport form: two junctions and a current between them. ``sign`` is
    1 for an NPN and -1 for a PNP. Nodes are collector, base, emitter."""

    def __init__(
        self,
        collector: int,
        base: int,
        emitter: int,
        *,
        sign: int,
        beta: float,
        saturation: float = 1e-14,
        scale: float = VT,
        beta_reverse: float = 4.0,
    ) -> None:
        self.nodes = (collector, base, emitter)
        self.sign = self._sign = sign
        self._bf = beta
        self._br = beta_reverse
        self._is = saturation
        self._n = scale
        self._critical = scale * math.log(scale / (math.sqrt(2) * saturation))
        self._be = 0.0
        self._bc = 0.0

    def forget(self) -> None:
        self._be = 0.0
        self._bc = 0.0

    def _junction(self, x: float) -> tuple[float, float]:
        e = math.exp(min(x / self._n, 200.0))
        return self._is * (e - 1.0), self._is * e / self._n

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        c, base, e = self.nodes
        sign = self._sign
        want_be = sign * (v[base] - v[e])
        want_bc = sign * (v[base] - v[c])
        vbe = _limited(want_be, self._be, self._n, self._critical)
        vbc = _limited(want_bc, self._bc, self._n, self._critical)
        self.settled = (
            abs(vbe - want_be) <= _V_REL * abs(want_be) + _V_ABS
            and abs(vbc - want_bc) <= _V_REL * abs(want_bc) + _V_ABS
        )
        self._be = vbe
        self._bc = vbc
        i_f, g_f = self._junction(vbe)
        i_r, g_r = self._junction(vbc)
        g_f += GMIN
        g_r += GMIN
        # Into the collector and the base, and what each changes by with vbe and vbc.
        ic = i_f - i_r * (1 + 1 / self._br)
        ib = i_f / self._bf + i_r / self._br
        c_be, c_bc = g_f, -g_r * (1 + 1 / self._br)
        b_be, b_bc = g_f / self._bf, g_r / self._br
        ic0 = sign * (ic - c_be * vbe - c_bc * vbc)
        ib0 = sign * (ib - b_be * vbe - b_bc * vbc)
        s = self._s
        # Row by row: collector, base, emitter; column by column: collector, base, emitter.
        a[s[0]] -= c_bc
        a[s[1]] += c_be + c_bc
        a[s[2]] -= c_be
        a[s[3]] -= b_bc
        a[s[4]] += b_be + b_bc
        a[s[5]] -= b_be
        a[s[6]] += c_bc + b_bc
        a[s[7]] -= c_be + c_bc + b_be + b_bc
        a[s[8]] += c_be + b_be
        b[c] -= ic0
        b[base] -= ib0
        b[e] += ic0 + ib0

    def currents(self, v: Sequence[float]) -> tuple[float, ...]:
        c, base, e = self.nodes
        i_f, _ = self._junction(self._sign * (v[base] - v[e]))
        i_r, _ = self._junction(self._sign * (v[base] - v[c]))
        ic = self._sign * (i_f - i_r * (1 + 1 / self._br))
        ib = self._sign * (i_f / self._bf + i_r / self._br)
        return (ic, ib, -ic - ib)


class Mosfet(Nonlinear):
    """The square law, either way round. ``sign`` is 1 for N-channel and -1 for P. Nodes are
    drain, gate, source; its body diode is a :class:`Diode` beside it."""

    def __init__(
        self, drain: int, gate: int, source: int, *, sign: int, threshold: float, k: float
    ) -> None:
        self.nodes = (drain, gate, source)
        self.sign = self._sign = sign
        self._vth = threshold
        self._k = k

    def _law(self, vgs: float, vds: float) -> tuple[float, float, float]:
        """Drain current, and its slope with vgs and with vds, for vds >= 0."""
        over = vgs - self._vth
        if over <= 0:
            return 0.0, 0.0, 0.0
        k = self._k
        if vds < over:
            return k * (over - vds / 2) * vds, k * vds, k * (over - vds)
        return k / 2 * over * over, k * over, 0.0

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        d, g, s_ = self.nodes
        sign = self._sign
        vds = sign * (v[d] - v[s_])
        vgs = sign * (v[g] - v[s_])
        s = self._s
        if vds >= 0:
            i, gm, gds = self._law(vgs, vds)
            gds += GMIN
            i0 = sign * (i - gm * vgs - gds * vds)
            a[s[0]] += gds
            a[s[1]] += gm
            a[s[2]] -= gds + gm
            a[s[6]] -= gds
            a[s[7]] -= gm
            a[s[8]] += gds + gm
        else:
            # The channel run backwards: what is called the drain is the source.
            i, gm, gds = self._law(vgs - vds, -vds)
            gds += GMIN
            i, i0 = -i, sign * (-i + gm * (vgs - vds) + gds * -vds)
            a[s[0]] += gds + gm
            a[s[1]] -= gm
            a[s[2]] -= gds
            a[s[6]] -= gds + gm
            a[s[7]] += gm
            a[s[8]] += gds
        b[d] -= i0
        b[s_] += i0

    def currents(self, v: Sequence[float]) -> tuple[float, ...]:
        d, g, s_ = self.nodes
        vds = self._sign * (v[d] - v[s_])
        vgs = self._sign * (v[g] - v[s_])
        i = self._law(vgs, vds)[0] if vds >= 0 else -self._law(vgs - vds, -vds)[0]
        i *= self._sign
        return (i, 0.0, -i)


class Behaviour(Nonlinear):
    """An element given as the currents it takes for the voltages on it, its slopes measured
    rather than written out: a regulator, an op-amp's stages, an optocoupler. ``law`` must be
    smooth, since Newton follows its slope."""

    def __init__(
        self, nodes: Sequence[int], law: Callable[[Sequence[float]], Sequence[float]]
    ) -> None:
        self.nodes = tuple(nodes)
        self._law = law

    def stamp(self, a: list[float], b: list[float], v: list[float]) -> None:
        nodes = self.nodes
        law = self._law
        count = len(nodes)
        at = [v[n] for n in nodes]
        base = law(at)
        rest = list(base)
        s = self._s
        for j in range(count):
            here = at[j]
            at[j] = here + 1e-6
            moved = law(at)
            at[j] = here
            for i in range(count):
                g = (moved[i] - base[i]) * 1e6
                if g:
                    a[s[i * count + j]] += g
                    rest[i] -= g * here
        for i in range(count):
            b[nodes[i]] -= rest[i]

    def currents(self, v: Sequence[float]) -> tuple[float, ...]:
        return tuple(self._law([v[n] for n in self.nodes]))


class Discrete(Element):
    """An element that is linear between events: outputs are conductances to a voltage, and
    a ``state`` that says which. ``next_state`` is asked on every solved step and answers
    without changing anything; the solver decides which step to believe.
    """

    state: Any

    def next_state(self, v: Sequence[float]) -> Hashable:
        raise NotImplementedError

    def margins(self, v: Sequence[float]) -> Sequence[float]:
        """The numbers whose changing sign is what changes the state, for finding when."""
        raise NotImplementedError

    def margins_before(self, v: Sequence[float]) -> Sequence[float]:
        """The same at the start of the step, where ``v`` is what it began from."""
        return self.margins(v)

    def accepted(self, v: Sequence[float]) -> None:
        """A step was kept: a drive strength that follows the supply may be brought up to date."""


# ---------------------------------------------------------------------------
# The solver
# ---------------------------------------------------------------------------


#: How many times longer than the last a step may be where nothing moves.
_LEAP = 8.0
#: The same for the step after the first one past a jump.
_FIRST_LEAP = 200.0


class Solver:
    """A circuit and where it has got to. ``v`` is every node's voltage at time ``t``."""

    def __init__(self, count: int, elements: Sequence[Element], *, max_step: float) -> None:
        """``count`` nodes with ground among them; ``max_step`` is the longest step taken,
        which is what decides how finely a picture of the result can be drawn."""
        self.elements = tuple(elements)
        pairs = {(i, j) for e in self.elements for i in e.nodes for j in e.nodes}
        self._lu = _Lu(count, pairs)
        for element in self.elements:
            element.bind(self._lu.slot)
        self._count = count
        self._diagonal = [self._lu.slot(n, n) for n in range(1, count)]
        self._nonlinear = [e for e in self.elements if isinstance(e, Nonlinear)]
        self._linear = [e for e in self.elements if not isinstance(e, Nonlinear)]
        self._storage = [e for e in self.elements if isinstance(e, Storage)]
        self._discrete = [e for e in self.elements if isinstance(e, Discrete)]
        self._sources = [e for e in self.elements if isinstance(e, Source)]
        self.max_step = max_step
        #: How many times as far off as usual a step may be: for a run nobody measures.
        self.loose = 1.0
        self.t = 0.0
        self.v = [0.0] * count
        #: The steps taken since the last jump, newest first; none is an Euler step next.
        self._steps: list[float] = []
        self._next = 0.0
        #: State changes the last step found. They are made as the next one starts, so that
        #: between steps ``v`` and every element's state are of the same moment, and a
        #: current read there is one that flowed.
        self._pending: list[tuple[Discrete, Any]] = []
        #: Times a source jumps at, asked for by whoever made the source.
        self.breaks: list[Callable[[float], float | None]] = []
        #: Asked once as each step begins how far it may go at most: something that runs beside
        #: the circuit, and may throw switches in it before it answers.
        self.holds: list[Callable[[float], float | None]] = []
        #: Whether something is about to be otherwise than ``v`` has it, from ``t`` on.
        self.changed = False
        #: Nodes no element is on, and the voltage each is at all the same: a pin that leads
        #: nowhere costs the matrix nothing.
        self.alone: dict[int, float] = {}

    # -- one solve ---------------------------------------------------------

    def _newton(
        self, start: Sequence[float], extra: float = 0.0, held: Sequence[float] | None = None
    ) -> list[float]:
        """The voltages every element agrees on, from ``start``. ``extra`` is added to
        every node's path to ground, or to the voltage it is ``held`` at, which is how a hard
        solve is walked up to."""
        size = self._lu.size
        base_a = [0.0] * size
        base_b = [0.0] * self._count
        v = list(start)
        for slot in self._diagonal:
            base_a[slot] = GMIN + extra
        for n, volts in self.alone.items():
            base_b[n] = (GMIN + extra) * volts
        if held is not None:
            for n in range(1, self._count):
                if n not in self.alone:
                    base_b[n] += extra * held[n]
        for element in self._linear:
            element.stamp(base_a, base_b, v)
        if not self._nonlinear:
            return self._lu.solve(base_a, base_b)
        went = [0.0] * self._count
        tether = 0.0
        for attempt in range(_MAX_NEWTON):
            a = base_a[:]
            b = base_b[:]
            for element in self._nonlinear:
                element.stamp(a, b, v)
            new = self._lu.solve(a, b)
            worst = 0.0
            for n, (old, now) in enumerate(zip(v, new, strict=True)):
                far = now - old
                if -_V_ABS < far < _V_ABS:
                    continue  # nearly every node on nearly every pass, and it is there
                moved = abs(far) / (_V_REL * abs(now) + _V_ABS)
                if moved > worst:
                    worst = moved
                # A base with a current into it and its junctions still off is sent a million
                # volts away by the straight line; nothing on a perfboard is ever that far.
                reach = 5.0 + 2.0 * abs(old)
                if abs(far) > reach:
                    new[n] = old + math.copysign(reach, far)
            if worst != worst or worst == math.inf:
                raise SolverError("diverged")
            if worst <= 1.0 and all(e.settled for e in self._nonlinear):
                return new
            if attempt >= 8:
                # Still going, so it is stepping back and forth over a bend -- a regulator's,
                # between nothing and its limit. The whole step is kept on a tether, halved
                # each time it turns back on itself, which closes in on the bend.
                step = [now - old for old, now in zip(v, new, strict=True)]
                far = max(abs(x) for x in step)
                if attempt == 8:
                    tether = far
                elif sum(x * y for x, y in zip(step, went, strict=True)) < 0:
                    tether = max(min(tether, max(abs(x) for x in went)) / 2, 1e-4)
                else:
                    tether *= 1.5
                if far > tether:
                    step = [x * tether / far for x in step]
                    new = [old + x for old, x in zip(v, step, strict=True)]
                went = step
            v = new
        raise SolverError("no convergence")

    # -- DC ----------------------------------------------------------------

    def operating_point(self) -> bool:
        """Where the circuit rests: capacitors open, coils only their wire. Returns False
        for a circuit that has no rest because its own logic keeps changing it -- an
        oscillator -- and leaves the last point it tried."""
        self._commit()
        for storage in self._storage:
            storage.c0 = 0.0
            storage.past = 0.0
        for source in self._sources:
            source.at(self.t)
        seen: set[tuple[Hashable, ...]] = set()
        settled = False
        while True:
            self.v = self._rest()
            for chip in self._discrete:
                chip.accepted(self.v)
            now = tuple(e.state for e in self._discrete)
            after = tuple(e.next_state(self.v) for e in self._discrete)
            if after == now:
                settled = True
                break
            if after in seen or len(seen) > 200:
                break
            seen.add(after)
            for chip, state in zip(self._discrete, after, strict=True):
                chip.state = state
        for storage in self._storage:
            storage.x = storage.stored(self.v)
            storage.history = [storage.x]
        self._steps = []
        self._next = 0.0
        return settled

    def _rest(self) -> list[float]:
        try:
            return self._newton(self.v)
        except SolverError:
            return self._walked()

    def _walked(self) -> list[float]:
        """The solve begun from nothing, with every node first tied to ground hard and then
        ever more loosely, each answer the next one's guess."""
        for element in self._nonlinear:
            element.forget()
        v = [0.0] * self._count
        extra = 1e-1
        while extra > GMIN:
            v = self._newton(v, extra)
            extra /= 10
        return self._newton(v)

    def _let_go(self) -> list[float]:
        """The solve for a circuit that has just thrown itself over -- two transistors, each
        driving the other -- where the voltages it stood at are no answer any more and the next
        ones are far off. Every node is held where it was, let go a little, held where it came
        to, and so on: what the few picofarads in every real part make of it."""
        for element in self._nonlinear:
            element.forget()
        v = list(self.v)
        hold = 1.0
        for _ in range(_MAX_LET_GO):
            try:
                if hold < GMIN:
                    return self._newton(v)
                v = self._newton(v, hold, v)
                hold /= 2
            except SolverError:
                # On its way over. It has to be held hard enough to be followed there, and a
                # hold too light to matter would leave it standing on the edge.
                hold = max(hold * 4, 1e-4)
                if hold > 1e4:
                    raise
        raise SolverError("no rest")

    # -- time --------------------------------------------------------------

    def kept(self) -> Callable[[], None]:
        """Remember all of where the run is, and give back what puts it there again: the
        voltages alone are not it, since a capacitor's charge and a chip's state are kept
        in the elements."""
        v, steps, following = list(self.v), list(self._steps), self._next
        pending = list(self._pending)
        stores = [(s, s.x, list(s.history), s.c0, s.past) for s in self._storage]
        chips = [(chip, chip.state) for chip in self._discrete]

        def put_back() -> None:
            self.v, self._steps, self._next, self._pending = v, steps, following, pending
            for storage, x, history, c0, past in stores:
                storage.x, storage.history, storage.c0, storage.past = x, history, c0, past
            for chip, state in chips:
                chip.state = state
                chip.accepted(v)

        return put_back

    def restart(self) -> None:
        """Something jumped -- a switch was thrown -- so the past says nothing about the
        next step. What is stored stays: that is the whole of what a capacitor does."""
        self._steps = []
        for storage in self._storage:
            storage.history = [storage.x]
        self._next = self._first_step()

    def _first_step(self) -> float:
        return min(1e-6, self.max_step * 1e-3)

    def _commit(self) -> None:
        for chip, state in self._pending:
            chip.state = state
        self._pending = []

    def step(self) -> None:
        """Move on by one step, of whatever length the circuit allows."""
        self._commit()
        limit = self.max_step
        for hold in self.holds:
            upto = hold(self.t)
            if upto is not None:
                limit = min(limit, max(upto - self.t, _MIN_STEP))
        for source_break in self.breaks:
            at = source_break(self.t)
            if at is not None and at > self.t:
                limit = min(limit, max(at - self.t, _MIN_STEP))
        h = min(self._next or self._first_step(), limit)
        landing = max(1e-9, self.max_step * 1e-5)
        cuts = 0
        failures = 0
        thrown = False
        while True:
            try:
                new = self._try(h, thrown)
            except SolverError:
                failures += 1
                h /= 8
                if h < _MIN_STEP or failures > 14:
                    raise SolverError(f"no solution past {self.t:g} s") from None
                # Nothing on this side of a jump is an answer beyond it, and creeping up on
                # one takes hundreds of ever shorter steps: near enough, it is made.
                thrown = h < self._first_step()
                self._steps = []
                for element in self._nonlinear:
                    element.forget()
                continue
            error = self._error(new, h)
            if error > 1.0 and h > 1e-10:
                h *= max(0.1, 0.9 * error ** (-1 / (self._order(h) + 1)))
                continue
            changes = [
                (e, state) for e in self._discrete if (state := e.next_state(new)) != e.state
            ]
            if changes and h > landing and cuts == 0 and not self._steps:
                # The first step after a jump: where it stood before says nothing about when.
                # It is the jump itself that did it, or it is not.
                h = landing
                cuts = 1
                continue
            if changes and h > landing and cuts < 12:
                when = min(self._crossing(e, new) for e, _ in changes)
                if (1 - when) * h > landing:
                    # Land on it, a hair past rather than a hair before.
                    h = max(when * h + landing / 4, landing / 2)
                    cuts += 1
                    continue
            break
        order = self._order(h)
        self.t += h
        self.v = new
        for storage in self._storage:
            storage.x = storage.stored(new)
            storage.history.insert(0, storage.x)
            if isinstance(storage, Inductor):
                storage.carried = max(abs(storage.x), storage.carried * math.exp(-h / 0.02))
            del storage.history[3:]
        self._steps.insert(0, h)
        del self._steps[2:]
        for chip in self._discrete:
            chip.accepted(new)
        jumped = bool(changes) or any(
            (at := source_break(self.t - h)) is not None and at <= self.t + _MIN_STEP
            for source_break in self.breaks
        )
        self._pending = changes
        self.changed = bool(changes)
        if jumped:
            self.restart()
        else:
            # Doubling, and faster over a stretch where nothing moves.
            if len(self._steps) == 1:
                # The first after a jump, with no past to be judged by: by how far it moved.
                grow = min(_FIRST_LEAP, max(2.0, 0.01 / max(self._drift(), 1e-9)))
            elif error <= 0:
                grow = 2.0
            else:
                most = _LEAP if error < 1e-4 else 2.0
                grow = min(most, max(0.3, 0.9 * error ** (-1 / (order + 1))))
            # With nothing stored there is nothing to creep up on.
            self._next = h * grow if self._storage else self.max_step

    def _drift(self) -> float:
        """How far the stored value that moved most in the last step moved, against what an
        error in it may be."""
        worst = 0.0
        for storage in self._storage:
            x, x0 = storage.history[:2]
            floor = 1e-5 if isinstance(storage, Inductor) else _LTE_ABS
            allowed = (_LTE_REL * max(abs(x), abs(x0)) + floor) * storage.slack
            worst = max(worst, abs(x - x0) / allowed)
        return worst

    def _order(self, h: float) -> int:
        """Two steps back are looked at, unless this one is so much longer than the last that
        the formula for it would no longer be a stable one."""
        if not self._steps or h > 2.4 * self._steps[0] or not self._long_enough():
            return 1
        return 2

    def _long_enough(self) -> bool:
        return all(len(s.history) >= 2 for s in self._storage)

    def _try(self, h: float, thrown: bool = False) -> list[float]:
        t = self.t + h
        for source in self._sources:
            source.at(t)
        if self._order(h) == 2:
            r = h / self._steps[0]
            c0 = (1 + 2 * r) / (1 + r) / h
            c1 = -(1 + r) / h
            c2 = r * r / (1 + r) / h
            for storage in self._storage:
                storage.c0 = c0
                storage.past = c1 * storage.history[0] + c2 * storage.history[1]
        else:
            for storage in self._storage:
                storage.c0 = 1 / h
                storage.past = -storage.history[0] / h
        if thrown:
            return self._let_go()
        try:
            return self._newton(self.v)
        except SolverError:
            # Something without a capacitor on it may have to jump a long way at once -- a
            # supply switched on, a gate thrown -- and no shorter step makes that nearer.
            return self._walked()

    def _error(self, new: Sequence[float], h: float) -> float:
        """How far the worst stored value came out from where its past pointed, against how
        far it may: over 1 and the step is taken again, shorter."""
        steps = self._steps
        worst = 0.0
        for storage in self._storage:
            history = storage.history
            if len(history) < 2 or not steps:
                continue
            x0, x1 = history[0], history[1]
            slope = (x0 - x1) / steps[0]
            guess = x0 + slope * h
            share = 0.5
            if len(history) >= 3 and len(steps) >= 2:
                before = (x1 - history[2]) / steps[1]
                bend = (slope - before) / (steps[0] + steps[1])
                guess += bend * h * (h + steps[0])
                share = 0.25
            x = storage.stored(new)
            allowed = _LTE_REL * max(abs(x), abs(x0)) + _LTE_ABS
            if isinstance(storage, Inductor):
                allowed = _LTE_REL * 5 * max(abs(x), abs(x0), storage.carried) + 1e-5
            miss = share * abs(x - guess) / (allowed * storage.slack * self.loose)
            if miss > worst:
                worst = miss
        return worst

    def _crossing(self, element: Discrete, new: Sequence[float]) -> float:
        """How far through the step the element's state changed, 0 to 1."""
        when = 1.0
        for before, after in zip(
            element.margins_before(self.v), element.margins(new), strict=True
        ):
            if (before > 0) != (after > 0) and before != after:
                when = min(when, before / (before - after))
        return max(when, 0.0)
