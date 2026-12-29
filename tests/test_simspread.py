"""How far a circuit goes with its parts inside their tolerance."""

from __future__ import annotations

import dataclasses
import pathlib
import pickle
from collections.abc import Callable, Sequence
from typing import Any

import pytest

from perfboard_studio import simspread
from perfboard_studio.model import PerfDocument
from perfboard_studio.persist import deserialize_document, serialize_document
from perfboard_studio.simchip import Program
from perfboard_studio.simspread import Spread, SpreadReport, stated_tolerance, tolerance_spread
from perfboard_studio.simulation import Simulation
from tests.test_simulation import CAN, DISC, EXAMPLES, LED, LOOKUP, R, circuit, part, stock


def divider(top: str = "10k", bottom: str = "10k") -> PerfDocument:
    return circuit(
        [stock("J1", "power-header-2", "9V"), part("R1", top, R), part("R2", bottom, R)],
        P9V="J1.1 R1.1", MID="R1.2 R2.1", GND="J1.2 R2.2",
    )


def blinker(held: tuple[str, str] | None = None) -> PerfDocument:
    """A 555 at about 100 Hz; ``held`` puts its reset on a divider instead of on the supply."""
    parts = [
        stock("J1", "power-header-2", "9V"), stock("U1", "ne555"), part("R1", "10k", R), part("R2", "68k", R),
        part("C1", "100nF", DISC), part("C2", "10nF", DISC), part("R3", "10k", R),
    ]
    nets = {
        "P9V": "J1.1 U1.8 R1.1", "GND": "J1.2 U1.1 C1.2 C2.2 R3.2", "DIS": "U1.7 R1.2 R2.1",
        "THR": "U1.6 U1.2 R2.2 C1.1", "CTRL": "U1.5 C2.1", "OUT": "U1.3 R3.1",
    }
    if held is None:
        nets["P9V"] += " U1.4"
    else:
        parts += [part("R4", held[0], R), part("R5", held[1], R)]
        nets["P9V"] += " R4.1"
        nets["GND"] += " R5.2"
        nets["RST"] = "U1.4 R4.2 R5.1"
    return circuit(parts, **nets)


def spread(doc: PerfDocument, **options: Any) -> SpreadReport:
    report = tolerance_spread(doc, LOOKUP, **options)
    assert report is not None
    return report


def of(report: SpreadReport, net: str, kind: str = "volts") -> Spread:
    return next(s for s in report.spreads if s.net == net and s.kind == kind)


def test_a_dividers_worst_is_the_one_worked_out_by_hand() -> None:
    report = spread(divider())
    assert report.reason is None and report.lost == 0
    assert report.parts == (("R1", 0.05), ("R2", 0.05))
    middle = of(report, "MID")
    assert middle.nominal == pytest.approx(4.5, rel=1e-3)
    assert middle.worst_low == pytest.approx(9 * 0.95 / (0.95 + 1.05), rel=1e-3)
    assert middle.worst_high == pytest.approx(9 * 1.05 / (0.95 + 1.05), rel=1e-3)
    # What is usual is inside that, and the two are not the same.
    assert middle.worst_low < middle.low < 4.45 and 4.55 < middle.high < middle.worst_high
    assert middle.share == pytest.approx(0.5, abs=0.03)


def test_a_tolerance_written_on_a_part_is_its_own() -> None:
    report = spread(divider("10k 1%", "10k"))
    assert report.parts == (("R1", 0.01), ("R2", 0.05))
    assert of(report, "MID").part == "R2" and of(report, "MID").share > 0.8
    assert [stated_tolerance(v) for v in ("10k 1%", "10k ±0,5 %", "10k", "100nF 20% X7R", "90%")] == [
        0.01, 0.005, None, 0.2, None]


def test_a_555s_frequency_goes_with_its_capacitor() -> None:
    report = spread(blinker())
    out = of(report, "OUT", "hertz")
    assert out.nominal == pytest.approx(1 / (0.693 * (10e3 + 2 * 68e3) * 100e-9), rel=0.02)
    assert out.part == "C1" and out.share > 0.6
    assert out.worst_low == pytest.approx(out.nominal / 1.2 / 1.05, rel=0.02)
    assert out.worst_high == pytest.approx(out.nominal / 0.8 / 0.95, rel=0.02)
    assert (out.stopped, out.worst_stopped) == (0, False)
    # What does not swing beside it is said in volts, and what does is not.
    assert of(report, "CTRL").nominal == pytest.approx(6.0, rel=0.02)
    assert not [s for s in report.spreads if s.net == "OUT" and s.kind == "volts"]


def test_an_oscillator_that_stops_is_counted_and_puts_no_nought_in_the_range() -> None:
    """Reset is let go of at 0.7 V, and with the chip's own pull-up this one has 0.71."""
    report = spread(blinker(("13.3k", "1k")))
    out = of(report, "OUT", "hertz")
    assert out.nominal is not None
    assert 0 < out.stopped < report.samples
    assert out.worst_stopped
    assert out.worst_low > out.nominal / 1.3
    assert report.lost == 0


def test_one_that_only_starts_with_some_parts_is_said_too() -> None:
    report = spread(blinker(("14k", "1k")))  # 0.68 V
    out = of(report, "OUT", "hertz")
    assert out.nominal is None and 0 < out.stopped < report.samples
    assert out.low > 50


def _backwards(work: Callable[[Any, Any], Any], jobs: Sequence[Any]) -> list[Any]:
    """Every job through a pickle, the last one first: as good as in another process."""
    done = {k: pickle.loads(pickle.dumps(work(pickle.loads(pickle.dumps(jobs[k])), None))) for k in reversed(range(len(jobs)))}
    return [done[k] for k in range(len(jobs))]


@pytest.mark.parametrize("doc", [divider(), blinker(("13.3k", "1k"))], ids=["rests", "swings"])
def test_the_answer_is_the_seeds_whoever_runs_it(doc: PerfDocument) -> None:
    before = serialize_document(doc)
    once = spread(doc, samples=12)
    assert spread(doc, samples=12) == once
    assert spread(doc, samples=12, mapper=_backwards) == once
    assert spread(doc, samples=12, seed=2) != once
    assert serialize_document(doc) == before
    # Fewer runs are the first of more, so asking for more only widens.
    more = spread(doc, samples=20)
    for one, wider in ((s, next(w for w in more.spreads if (w.node, w.kind) == (s.node, s.kind))) for s in once.spreads):
        assert wider.low <= one.low and wider.high >= one.high


def test_a_part_off_its_value_runs_as_one_with_that_value_written_on_it() -> None:
    for doc, ref, factor, value in (
        (divider(), "R1", 1.05, "10.5k"), (blinker(), "C1", 1.2, "120nF"), (blinker(), "R2", 1.05, "71.4k"),
    ):
        written = dataclasses.replace(doc, parts=tuple(
            dataclasses.replace(p, value=value) if p.ref == ref else p for p in doc.parts))
        by_factor = simspread._run(simspread._Job(doc, LOOKUP, "circuit", None, ((ref, factor),)), None)
        by_value = simspread._run(simspread._Job(written, LOOKUP, "circuit", None), None)
        assert by_factor is not None and by_value is not None
        assert by_factor.volts == pytest.approx(by_value.volts) and by_factor.hertz == pytest.approx(by_value.hertz)


def test_it_can_be_stopped_and_says_how_far_it_is() -> None:
    seen: list[tuple[int, int]] = []

    def going(done: int, total: int) -> bool:
        seen.append((done, total))
        return True

    report = spread(divider(), samples=10, keep_going=going)
    assert [done for done, _ in seen] == sorted(done for done, _ in seen)
    assert seen[-1] == (report.runs - 1, report.runs)
    for stop_at in (0, 1, 5, report.runs - 1):
        assert tolerance_spread(divider(), LOOKUP, samples=10, keep_going=lambda done, _t, n=stop_at: done < n) is None
        assert tolerance_spread(
            divider(), LOOKUP, samples=10, mapper=_backwards, keep_going=lambda done, _t, n=stop_at: done < n - 8) is None


def test_the_knobs_and_supplies_are_where_they_were_put() -> None:
    doc = divider()
    sim = Simulation(doc, LOOKUP)
    sim.set_supply(sim.supplies[0].id, 5.0, True)
    assert of(spread(doc, settings=sim.settings()), "MID").nominal == pytest.approx(2.5, rel=1e-3)


def test_nothing_to_show_says_why() -> None:
    lamp = circuit([stock("J1", "power-header-2", "9V"), part("D1", "Red LED", LED)], P9V="J1.1 D1.2", GND="J1.2 D1.1")
    assert spread(lamp).reason == "nothing-to-vary"
    link = circuit([stock("J1", "power-header-2", "9V"), part("R1", "0", R)], P9V="J1.1 R1.1", X="R1.2", GND="J1.2")
    assert spread(link).reason == "nothing-to-vary"
    report = spread(divider(), programs={"A1": Program("x", b"")})
    assert report.reason == "program" and report.spreads == ()


def test_a_transformers_hum_is_no_frequency_of_the_circuits() -> None:
    doc = circuit(
        [stock("J1", "power-header-2", "9VAC"), stock("D1", "1n4007"), part("C1", "1000uF", CAN), part("R1", "1k", R)],
        AC="J1.1 D1.2", GND="J1.2 C1.2 R1.2", OUT="D1.1 C1.1 R1.1",
    )
    sim = Simulation(doc, LOOKUP)
    if not any(supply.hz for supply in sim.supplies):
        pytest.skip("no AC supply is read off this")
    report = spread(doc, samples=4)
    assert {s.kind for s in report.spreads} == {"volts"}


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("**/*.perf")), ids=lambda p: p.stem)
def test_every_example_has_an_answer(path: pathlib.Path) -> None:
    loaded = deserialize_document(path.read_text(encoding="utf-8"))
    assert loaded.ok
    report = spread(loaded.document, samples=2)
    assert report.lost == 0
    assert report.reason is None and report.spreads
    for one in report.spreads:
        assert one.worst_low <= one.low <= one.high <= one.worst_high
        assert one.nominal is None or one.low <= one.nominal <= one.high
        assert 0 <= one.share <= 1 and (one.part is None) == (one.share == 0)
