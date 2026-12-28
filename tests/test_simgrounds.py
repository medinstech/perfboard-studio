"""A part on a supply of its own, with its ground joined to the controller's and without."""

from __future__ import annotations

from dataclasses import replace

import pytest

from perfboard_studio.firmware import detect_mcus
from perfboard_studio.jobs import find_jobs
from perfboard_studio.model import Net, NetNode
from perfboard_studio.simulation import Simulation
from perfboard_studio.standin import job_program

from .test_jobs import given
from .test_simulation import LOOKUP, codes, stock


def on_a_battery(circuit: str, value: str, plus: str, minus: str, *, joined: bool) -> tuple[Simulation, str, str]:
    """A ready circuit at its job with one part on a battery, that part and the controller."""
    doc = given(circuit, "arduino-nano").document
    ref, names = next((part.ref, part.pin_names) for part in doc.parts if part.value and value in part.value)
    ups = tuple(NetNode(ref, number) for number, name in names if name == plus)
    downs = tuple(NetNode(ref, number) for number, name in names if name == minus)
    (chip,) = detect_mcus(doc, LOOKUP)
    nets = [replace(net, nodes=tuple(node for node in net.nodes if node not in (*ups, *downs))) for net in doc.nets]
    nets.append(Net(id="own", name="OWN", net_class="power", nodes=(*ups, NetNode("BT9", "1"))))
    back = (*downs, NetNode("BT9", "2"))
    if joined:
        nets = [replace(net, nodes=(*net.nodes, *back)) if net.name == "GND" else net for net in nets]
    else:
        nets.append(Net(id="own-ground", name="OWN_GND", net_class="ground", nodes=back))
    doc = replace(doc, parts=(*doc.parts, stock("BT9", "battery-aa-holder", "4xAA 5V")), nets=tuple(nets))
    program = job_program(find_jobs(doc, chip)[0], chip)
    assert program is not None
    return Simulation(doc, LOOKUP, window=0.5, programs={chip.ref: program}), ref, chip.ref


def used(run: Simulation, first: float, until: float) -> None:
    """Every button pressed and every knob near its end at ``first`` seconds, and on from there."""
    run.advance(first)
    for control in run.controls:
        run.set_control(control.key, 0.9)
    run.advance(until)


@pytest.mark.parametrize(("circuit", "value", "plus", "minus", "seconds", "works"), [
    ("knob-servo", "SERVO", "+", "-", 1.5, lambda run, ref: run.reading(ref).turned > 100),
    ("rainbow-strip", "WS2812", "+5V", "GND", 0.5, lambda run, ref: any(map(any, run.screen(ref).colours or ()))),
    ("thermostat", "LCD1602", "VCC", "GND", 3.0, lambda run, ref: "Now" in "".join(run.screen(ref).text)),
    ("scrolling-text", "MAX7219", "VCC", "GND", 1.5, lambda run, ref: any(run.screen(ref).pages)),
])
def test_a_part_on_its_own_battery_hears_the_chip_only_with_the_grounds_joined(
    circuit: str, value: str, plus: str, minus: str, seconds: float, works
) -> None:
    """A display and a strip went on working: they take what the chip sends without the circuit."""
    for joined in (True, False):
        run, ref, chip = on_a_battery(circuit, value, plus, minus, joined=joined)
        used(run, 0.0, seconds)
        assert bool(works(run, ref)) is joined
        apart = [(f.ref, f.pin) for f in run.findings if f.code == "grounds-apart"]
        assert apart == ([] if joined else [(ref, chip)])


@pytest.mark.parametrize(("circuit", "value", "plus", "words"), [
    ("card-gate", "RC522", "3.3V", b"the card reader does not answer"),  # behind dividers to the chip's ground
    ("mp3-player", "DFPlayer", "VCC", b"the player does not answer"),
    ("temperature-logger", "DS3231", "VCC", b"the clock does not answer"),
])
def test_a_part_that_answers_says_nothing_with_the_grounds_apart(
    circuit: str, value: str, plus: str, words: bytes
) -> None:
    run, _, chip = on_a_battery(circuit, value, plus, "GND", joined=False)
    used(run, 1.0, 3.0)
    assert words in run.chips[chip].take_sent()
    assert "grounds-apart" in codes(run)
    joined, _, chip = on_a_battery(circuit, value, plus, "GND", joined=True)
    used(joined, 1.0, 3.0)
    assert words not in joined.chips[chip].take_sent()
    assert "grounds-apart" not in codes(joined)
