"""A ready circuit beside a controller (``readycircuit.joined``): wired to it in the step that
brings it."""

from __future__ import annotations

import pytest

from perfboard_studio.boardtester import board_test
from perfboard_studio.command import CommandBus
from perfboard_studio.erc import run_erc
from perfboard_studio.firmware import detect_mcus
from perfboard_studio.powerup import bus_choices, fed
from perfboard_studio.readycircuit import joined
from perfboard_studio.signalpin import signal_choices
from perfboard_studio.simulation import Simulation
from perfboard_studio.snippets import BUILTIN_SNIPPETS, plan_insert_snippet

from .test_powerup import LOOKUP, bench, nets

CHIPS = ("arduino-nano", "esp32-devkitc", "raspberry-pi-pico")


def put(bus: CommandBus, id_: str) -> None:
    block = next(one for one in BUILTIN_SNIPPETS if one.id == id_)
    payload = joined(bus.document, LOOKUP, plan_insert_snippet(bus.document, block))
    result = bus.dispatch("snippet.insert", payload)
    assert result.ok, result


@pytest.mark.parametrize("chip", CHIPS)
@pytest.mark.parametrize("id_", [one.id for one in BUILTIN_SNIPPETS])
def test_it_is_what_the_offers_would_have_made_one_by_one(id_: str, chip: str) -> None:
    at_once, by_hand = bench(("U90", chip)), bench(("U90", chip))
    before = at_once.document
    put(at_once, id_)
    block = next(one for one in BUILTIN_SNIPPETS if one.id == id_)
    payload = fed(by_hand.document, LOOKUP, plan_insert_snippet(by_hand.document, block))
    assert by_hand.dispatch("snippet.insert", payload).ok
    for part in payload.parts:
        for one in (*signal_choices(by_hand.document, LOOKUP, part.ref)[:1], *bus_choices(by_hand.document, LOOKUP, part.ref)[:1]):
            assert by_hand.dispatch("part.power", one.payload).ok
    assert nets(at_once) == nets(by_hand)
    assert [(part.ref, part.value) for part in at_once.document.parts] == [
        (part.ref, part.value) for part in by_hand.document.parts]
    assert "part-not-joined" not in {one.rule for one in run_erc(at_once.document, LOOKUP)}
    at_once.undo()
    assert at_once.document == before


def test_with_no_controller_or_with_two_it_is_only_fed() -> None:
    block = next(one for one in BUILTIN_SNIPPETS if one.id == "thermometer")
    for parts in ((), (("U90", "arduino-nano"), ("U91", "raspberry-pi-pico"))):
        bus = bench(*parts)
        plan = plan_insert_snippet(bus.document, block)
        assert joined(bus.document, LOOKUP, plan) == fed(bus.document, LOOKUP, plan)


def test_two_ready_circuits_after_each_other_share_nothing_but_the_supply() -> None:
    bus = bench(("U90", "arduino-nano"))
    put(bus, "thermometer")
    put(bus, "distance-alarm")
    assert not run_erc(bus.document, LOOKUP)
    pins = [node for name, nodes in nets(bus).items() if name not in ("+5V", "GND") for node in nodes if node.startswith("U90.")]
    assert len(pins) == len(set(pins)) == 6
    (report,) = detect_mcus(bus.document, LOOKUP)
    run = Simulation(bus.document, LOOKUP, window=1.0, programs={"U90": board_test(report)})
    run.advance(6.0)
    said = run.chips["U90"].take_sent().decode()
    assert all(word in said for word in ("22.00 C", "answers at 0x3C", " cm", "beeps")) and not run.findings
