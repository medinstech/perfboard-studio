"""The circuit solver against circuits with an answer on paper (src/perfboard_studio/simsolver.py).

Every expected number here is worked out from the circuit, never copied from a run: a solver
compared with its own output agrees with itself whatever it does.
"""

from __future__ import annotations

import math

import pytest

from perfboard_studio.simsolver import (
    VT,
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


def rest(count: int, *elements: Element) -> list[float]:
    solver = Solver(count, elements, max_step=1.0)
    assert solver.operating_point()
    return solver.v


def test_a_divider_divides() -> None:
    v = rest(3, Source(1, 0, 10.0, 1.0), Resistor(1, 2, 999.0), Resistor(2, 0, 1000.0))
    assert v[2] == pytest.approx(5.0, rel=1e-6)


def test_the_order_of_elimination_does_not_change_the_answer() -> None:
    """A ladder has a closed answer and enough nodes for the sparse factoring to reorder and
    fill in: every rung halves what is left (R, 2R, ended in 2R)."""
    rungs = 12
    elements: list[Element] = [Source(1, 0, 4096.0, 1e-3)]
    for k in range(1, rungs + 1):
        elements += [Resistor(k, k + 1, 1000.0), Resistor(k + 1, 0, 2000.0)]
    elements.append(Resistor(rungs + 1, 0, 2000.0))
    v = rest(rungs + 2, *elements)
    for k in range(1, rungs + 2):
        assert v[k] == pytest.approx(4096.0 / 2 ** (k - 1), rel=1e-4)


@pytest.mark.parametrize("max_step", [1e-5, 5e-5, 1e-3])
def test_a_capacitor_charges_on_its_curve_whatever_the_step(max_step: float) -> None:
    solver = Solver(
        3, [Source(1, 0, 5.0, 1.0), Resistor(1, 2, 999.0), Capacitor(2, 0, 1e-6)],
        max_step=max_step,
    )
    while solver.t < 3e-3:
        solver.step()
        assert solver.v[2] == pytest.approx(5 * (1 - math.exp(-solver.t / 1e-3)), abs=0.02)


def test_a_coil_takes_up_its_current_on_its_curve() -> None:
    coil = Inductor(1, 0, 0.1, 99.0)
    solver = Solver(2, [Source(1, 0, 10.0, 1.0), coil], max_step=5e-5)
    while solver.t < 3e-3:
        solver.step()
        assert coil.x == pytest.approx(0.1 * (1 - math.exp(-solver.t / 1e-3)), abs=5e-4)


def test_a_ring_of_coil_and_capacitor_rings_at_its_frequency() -> None:
    """An undamped-looking LC is what a badly chosen integration method damps or blows up."""
    coil, capacitor = Inductor(1, 0, 1e-3, 0.01), Capacitor(1, 0, 1e-6)
    solver = Solver(2, [coil, capacitor], max_step=1e-6)
    capacitor.x = 1.0
    capacitor.history = [1.0]
    crossings = []
    was = 1.0
    while solver.t < 1e-3:
        solver.step()
        now = solver.v[1]
        if (was > 0) != (now > 0):
            crossings.append(solver.t)
        was = now
    period = 2 * (crossings[-1] - crossings[0]) / (len(crossings) - 1)
    assert period == pytest.approx(2 * math.pi * math.sqrt(1e-3 * 1e-6), rel=0.01)


def test_a_diode_drops_what_its_law_says() -> None:
    v = rest(3, Source(1, 0, 5.0, 1.0), Resistor(1, 2, 999.0), Diode(2, 0, 1e-12, VT))
    amps = (5.0 - v[2]) / 1000.0
    assert v[2] == pytest.approx(VT * math.log(amps / 1e-12 + 1), abs=1e-3)


def test_a_zener_holds_its_voltage_backwards() -> None:
    v = rest(
        3, Source(1, 0, 12.0, 1.0), Resistor(1, 2, 1399.0),
        Diode(0, 2, 1e-12, 1.5 * VT, breakdown=5.1),
    )
    assert v[2] == pytest.approx(5.1, abs=0.05)


@pytest.mark.parametrize("sign", [1, -1])
def test_a_transistor_amplifies_and_saturates(sign: int) -> None:
    beta = 200.0
    weak = Bjt(2, 3, 0, sign=sign, beta=beta)
    v = rest(
        4, Source(1, 0, sign * 10.0, 0.1), Resistor(1, 2, 1000.0), Resistor(1, 3, 1e6), weak
    )
    base = (10.0 - abs(v[3])) / 1e6
    assert abs(weak.currents(v)[0]) == pytest.approx(beta * base, rel=0.02)
    assert abs(v[2]) == pytest.approx(10.0 - 1000.0 * beta * base, rel=0.02)

    v = rest(
        4, Source(1, 0, sign * 10.0, 0.1), Resistor(1, 2, 1000.0), Resistor(1, 3, 1e4),
        Bjt(2, 3, 0, sign=sign, beta=beta),
    )
    assert 0 < sign * v[2] < 0.2


@pytest.mark.parametrize("sign", [1, -1])
def test_a_mosfet_follows_the_square_law_both_ways_round(sign: int) -> None:
    law = {"threshold": 2.0, "k": 0.01}
    v = rest(
        4, Source(1, 0, sign * 10.0, 0.01), Resistor(1, 2, 100.0), Source(3, 0, sign * 4.0, 1.0),
        Mosfet(2, 3, 0, sign=sign, **law),
    )
    assert sign * v[2] == pytest.approx(10.0 - 100.0 * 0.01 / 2 * (4 - 2) ** 2, rel=1e-3)
    # Turned round, drain for source, the channel is the same channel.
    turned = rest(
        4, Source(1, 0, sign * 10.0, 0.01), Resistor(1, 2, 100.0), Source(3, 0, sign * 4.0, 1.0),
        Mosfet(0, 3, 2, sign=sign, **law),
    )
    assert turned[2] == pytest.approx(v[2], rel=1e-6)


def test_every_element_gives_back_the_current_it_takes() -> None:
    """Kirchhoff's law over each element's own nodes, which is what makes the sum of volts by
    amps over them its power."""
    elements: list[Element] = [
        Source(1, 0, 10.0, 0.1), Resistor(1, 2, 1000.0), Resistor(1, 3, 1e5),
        Bjt(2, 3, 4, sign=1, beta=100.0), Resistor(4, 0, 100.0), Diode(4, 0, 1e-9, VT),
        Mosfet(1, 2, 4, sign=1, threshold=2.0, k=0.01), Capacitor(2, 0, 1e-6),
    ]
    solver = Solver(5, elements, max_step=1e-4)
    for _ in range(50):
        solver.step()
        for element in elements:
            assert sum(element.currents(solver.v)) == pytest.approx(0.0, abs=1e-12)


def test_a_node_nothing_drives_still_has_an_answer() -> None:
    v = rest(4, Source(1, 0, 5.0, 1.0), Resistor(2, 3, 100.0))
    assert v[2] == pytest.approx(0.0, abs=1e-6)
    assert v[1] == pytest.approx(5.0, rel=1e-6)
