"""Two wires of a part that have changed places, with the program written for the right ones: the part
is silent, and the run says where to look."""

from __future__ import annotations

from dataclasses import replace

import pytest

from perfboard_studio.firmware import detect_mcus
from perfboard_studio.jobs import find_jobs
from perfboard_studio.model import NetNode
from perfboard_studio.simulation import Simulation
from perfboard_studio.standin import job_program

from .test_jobs import given
from .test_simulation import LOOKUP


def at_its_job(circuit: str, value: str, one: str, other: str, chip: str = "arduino-nano") -> tuple[Simulation, Simulation, str]:
    """A ready circuit at its job as it is, the same with two leads of one part swapped, and that part."""
    doc = given(circuit, chip).document
    part = next(part for part in doc.parts if part.value and value in part.value)
    at = {name: NetNode(part.ref, number) for number, name in part.pin_names}
    trade = {at[one]: at[other], at[other]: at[one]}
    (board,) = detect_mcus(doc, LOOKUP)
    program = job_program(find_jobs(doc, board)[0], board)
    assert program is not None
    crossed = replace(doc, nets=tuple(
        replace(net, nodes=tuple(trade.get(node, node) for node in net.nodes)) for net in doc.nets))
    right, wrong = (Simulation(each, LOOKUP, window=1.0, programs={board.ref: program}) for each in (doc, crossed))
    return right, wrong, part.ref


@pytest.mark.parametrize(("circuit", "value", "one", "other", "said"), [
    ("distance-alarm", "HC-SR04", "TRIG", "ECHO", "ECHO"),
    ("oven-thermometer", "MAX6675", "SCK", "SO", "SO"),
    ("oven-thermometer", "MAX6675", "SO", "CS", "SO"),
])
def test_a_program_that_drives_a_sensors_output_is_told_so(
    circuit: str, value: str, one: str, other: str, said: str
) -> None:
    """The commonest slip with an HC-SR04: it measured nothing, and nothing was said."""
    right, wrong, ref = at_its_job(circuit, value, one, other)
    for run in (right, wrong):
        run.advance(1.0)
    assert not right.findings
    assert [(f.ref, f.pin) for f in wrong.findings if f.code == "output-driven"] == [(ref, said)]


def test_an_output_behind_the_divider_of_a_three_volt_board_is_looked_at_too() -> None:
    """There ECHO reaches the pin through a resistor."""
    doc = given("distance-alarm", "esp32-devkit-v1").document
    (board,) = detect_mcus(doc, LOOKUP)
    program = job_program(find_jobs(doc, board)[0], board)
    assert program is not None
    run = Simulation(doc, LOOKUP, window=1.0, programs={board.ref: program})
    ((_pin, ref, lead),) = run._outputs[board.ref]
    assert (ref, lead) == ("U1", "ECHO")
    run.advance(1.0)
    assert "output-driven" not in {finding.code for finding in run.findings}


@pytest.mark.parametrize(("circuit", "value", "one", "other"), [
    ("four-digits", "MAX7219", "DIN", "LOAD"), ("scrolling-text", "MAX7219", "DIN", "CS"),
    ("scrolling-text", "MAX7219", "DIN", "CLK")])
def test_a_max7219_that_only_hears_noughts_understands_nothing(circuit: str, value: str, one: str, other: str) -> None:
    right, wrong, ref = at_its_job(circuit, value, one, other)
    for run in (right, wrong):
        run.advance(1.0)
    assert not right.findings
    assert [(f.code, f.ref) for f in wrong.findings] == [("display-hears-nothing-din-cs-clk", ref)]
