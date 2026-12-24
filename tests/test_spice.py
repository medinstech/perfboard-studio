"""The solver against ngspice, on the circuits of ``spice_circuits.py``.

The answers in ``spice_golden.json`` are ngspice's own, frozen with its version by
``tools/compare_ngspice.py --bless``, so this needs no ngspice.
"""

from __future__ import annotations

import json
import pathlib

import pytest

from .spice_circuits import BENCHES, measured, netlist, run

GOLDEN = json.loads(
    (pathlib.Path(__file__).resolve().parent / "spice_golden.json").read_text(encoding="utf-8"))


def test_every_circuit_has_ngspices_answer() -> None:
    assert set(GOLDEN["circuits"]) == set(BENCHES)
    assert GOLDEN["ngspice"].startswith("ngspice-")


@pytest.mark.parametrize("name", sorted(BENCHES))
def test_the_solver_finds_what_ngspice_does(name: str) -> None:
    bench = BENCHES[name]
    theirs, ours = GOLDEN["circuits"][name], measured(bench, run(bench))
    assert set(theirs) == set(ours)
    for node, expected in theirs.items():
        if bench.oscillates:
            assert ours[node][0] == pytest.approx(expected[0], rel=5e-4)
            assert ours[node][1:] == pytest.approx(expected[1:], abs=bench.within)
        else:
            assert ours[node] == pytest.approx(expected, abs=bench.within)


def test_the_circuits_are_not_ones_that_agree_on_nothing() -> None:
    """Forty equal zeros would agree too."""
    for name, answers in GOLDEN["circuits"].items():
        assert max(abs(v) for values in answers.values() for v in values) > 0.2, name
    assert any(card.startswith("Q") for card in netlist("m", BENCHES["multivibrator"]))
