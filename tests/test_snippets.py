"""Unit tests for reusable circuit snippets and snippet.insert."""

from __future__ import annotations

import json
from collections import Counter
from itertools import pairwise

import pytest

from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    AddPartPayload,
    ConnectPinsPayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.erc import run_erc
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import DocumentMeta, NetNode
from perfboard_studio.simulation import Drive, Simulation
from perfboard_studio.snippets import (
    _ALSO_FOUND_BY,
    BUILTIN_SNIPPETS,
    SNIPPET_CATEGORY_ORDER,
    block_found,
    block_rank,
    called_and_made_of,
    extract_snippet,
    plan_insert_snippet,
    snippet_from_json,
    snippet_to_json,
)
from perfboard_studio.ui.i18n import CHINESE, TURKISH

LOOKUP = footprint_lookup()


def _make_bus():
    doc = create_empty_document(DocumentMeta(name="Snip", created="2026-01-01", modified="2026-01-01"))
    return CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))


def test_all_builtin_snippets_have_valid_footprints_and_zero_erc_errors() -> None:
    for snippet in BUILTIN_SNIPPETS:
        for part in snippet.parts:
            assert LOOKUP(part.footprint_id) is not None, (snippet.id, part.footprint_id)
        bus = _make_bus()
        payload = plan_insert_snippet(bus.document, snippet)
        result = bus.dispatch("snippet.insert", payload)
        assert result.ok, (snippet.id, result.message)
        errors = [f for f in run_erc(bus.document, LOOKUP) if f.severity == "error"]
        assert errors == [], (snippet.id, errors)


def test_the_relay_block_carries_a_relay_somebody_can_buy() -> None:
    """It used to place ``relay-spdt``, a grid of no particular relay with unnamed pins: the
    blue SRD in every kit does not go into those holes. Its two coil legs are the driven ones."""
    block = next(s for s in BUILTIN_SNIPPETS if s.id == "npn-relay-driver")
    relay = next(part for part in block.parts if part.local_ref == "K1")
    assert relay.footprint_id == "relay-srd"
    names = dict(relay.pin_names)
    wired = [pin for net in block.nets for ref, pin in net.nodes if ref == "K1"]
    assert sorted(wired) == sorted(pin for pin, name in names.items() if name == "COIL")


def test_inserting_snippet_twice_renumbers_refs_merges_rails_and_undoes_in_one_step() -> None:
    snippet = next(s for s in BUILTIN_SNIPPETS if s.id == "reg-7805")
    bus = _make_bus()
    r1 = bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, snippet))
    assert r1.ok
    assert len(bus.document.parts) == 4
    gnd_before = next(n for n in bus.document.nets if n.name == "GND")

    r2 = bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, snippet))
    assert r2.ok
    assert len(bus.document.parts) == 8
    refs = {p.ref for p in bus.document.parts}
    assert len(refs) == 8
    gnd_after = next(n for n in bus.document.nets if n.name == "GND")
    assert len(gnd_after.nodes) == len(gnd_before.nodes) * 2

    # One undo removes the entire second block.
    bus.undo()
    assert len(bus.document.parts) == 4


def test_snippet_json_round_trip_and_extract() -> None:
    snippet = next(s for s in BUILTIN_SNIPPETS if s.id == "led-indicator")
    raw = snippet_to_json(snippet)
    restored = snippet_from_json(raw)
    assert restored == snippet

    bus = _make_bus()
    bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, snippet))
    extracted = extract_snippet(
        bus.document,
        ["R1", "D1"],
        name="My LED",
        summary="Test",
        tags=("Indicator", " 5v ", "indicator"),
    )
    assert len(extracted.parts) == 2
    assert any(n.name == "LED_A" for n in extracted.nets)
    assert extracted.user is True
    assert extracted.tags == ("indicator", "5v")
    assert snippet_from_json(snippet_to_json(extracted)) == extracted


def _fed(block_id: str) -> CommandBus:
    """A ready circuit by itself, with a header bringing its 5 V where it has no supply."""
    bus = _make_bus()
    block = next(s for s in BUILTIN_SNIPPETS if s.id == block_id)
    assert bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, block)).ok
    assert bus.dispatch("part.add", AddPartPayload(
        ref="J9", footprint_id="hdr-1x2", pin_names=(("1", "+5V"), ("2", "GND")))).ok
    for name, pin in (("+5V", "1"), ("GND", "2")):
        net = next(n for n in bus.document.nets if n.name == name)
        assert bus.dispatch("net.connect", ConnectPinsPayload(id=net.id, nodes=(NetNode("J9", pin),))).ok
    return bus


def _state(simulation: Simulation, ref: str) -> str:
    reading = simulation.reading(ref)
    assert reading is not None
    return reading.state


def test_the_night_light_is_on_in_the_dark_and_off_in_the_light() -> None:
    simulation = Simulation(_fed("night-light").document, LOOKUP)
    (light,) = simulation.controls
    for value, state in ((0.0, "lit"), (0.8, "dark"), (0.0, "lit")):
        simulation.set_control(light.key, value)
        assert simulation.advance(simulation.time + 0.3)
        assert _state(simulation, "D1") == state
    assert simulation.findings == []


def test_the_lithium_supply_makes_five_volts_and_its_switch_turns_it_off() -> None:
    bus = _make_bus()
    block = next(s for s in BUILTIN_SNIPPETS if s.id == "li-ion-5v")
    assert bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, block)).ok
    simulation = Simulation(bus.document, LOOKUP)
    switch = next(control for control in simulation.controls if control.ref == "SW1")
    simulation.advance(0.3)
    assert _state(simulation, "U2") == "regulating"
    simulation.set_control(switch.key, 1.0)
    simulation.advance(0.6)
    assert _state(simulation, "U2") == "unpowered"
    # The cell's own minus is not the circuit's ground: between them is what saves it.
    by_name = {net.name: {node.component_ref for node in net.nodes} for net in bus.document.nets}
    assert by_name["CELL-"] == {"BT1", "U1"} and "BT1" not in by_name["GND"]


@pytest.mark.parametrize(("typed", "id_"), [
    ("kilit", "keypad-lock"), ("KİLİT", "keypad-lock"), ("trafik isik", "traffic-light"), ("relay lamp", "motion-light"),
    ("rfid", "card-gate"), ("gitar", "guitar-booster"), ("pedal", "guitar-distortion"), ("true bypass", "guitar-booster")])
def test_a_ready_circuit_is_found_by_any_of_its_words(typed: str, id_: str) -> None:
    found = [one.id for one in BUILTIN_SNIPPETS if block_found(one, typed, (TURKISH[one.name], TURKISH[one.summary]))]
    assert id_ in found and len(found) <= 5


def test_a_circuit_called_by_the_word_comes_before_one_with_it_among_its_parts() -> None:
    def order(typed: str) -> list[str]:
        found = [one for one in BUILTIN_SNIPPETS if block_found(one, typed, (TURKISH[one.name], TURKISH[one.summary]))]
        return [one.id for one in sorted(found, key=lambda one: block_rank(one, typed, TURKISH[one.name]))]

    assert order("saat")[:2] == ["desk-clock", "temperature-logger"]
    assert order("clock")[0] == "desk-clock" and order("servo")[0] == "knob-servo"
    # A short word is not looked for in the middle of another, and water is before a "sürücü".
    assert set(order("su")[:2]) == {"plant-watering", "tank-filler"} and order("zar") == ["dice"]
    assert set(order("oyun")) == {"dice", "reaction-game"} and order("müzik")[0] == "mp3-player"
    assert set(order("uzaktan")) == {"remote-lamp", "phone-lamp", "phone-robot", "phone-relays"} and "doorbell" in order("ses")


def test_every_other_word_is_for_a_circuit_there_is() -> None:
    assert set(_ALSO_FOUND_BY) <= {one.id for one in BUILTIN_SNIPPETS}


@pytest.mark.parametrize("catalogue", [{}, TURKISH, CHINESE])
def test_what_a_circuit_is_made_of_is_said_apart_from_its_name(catalogue: dict[str, str]) -> None:
    for one in BUILTIN_SNIPPETS:
        called, made_of = called_and_made_of(catalogue.get(one.name, one.name))
        assert called and called[-1] not in ")）" and (made_of or "(" not in one.name), one.name
    assert called_and_made_of("Thermostat (DHT22 + LCD)") == ("Thermostat", "DHT22 + LCD")
    assert called_and_made_of("My filter") == ("My filter", "")


def test_no_topic_is_empty_and_none_holds_most_of_the_circuits() -> None:
    """Twenty of forty-one once stood under "Input", which is no help to somebody looking."""
    held = Counter(block.category for block in BUILTIN_SNIPPETS)
    assert set(held) == set(SNIPPET_CATEGORY_ORDER) - {"custom"}
    assert max(held.values()) * 3 <= len(BUILTIN_SNIPPETS)


@pytest.mark.parametrize(("before", "now"), [
    ("driver", "piece"), ("indicator", "light"), ("power", "power"), ("custom", "custom"), ("motor", "motor")])
def test_a_block_saved_under_a_topic_that_is_gone_is_still_under_one(before: str, now: str) -> None:
    saved = json.loads(snippet_to_json(BUILTIN_SNIPPETS[0])) | {"category": before}
    assert snippet_from_json(json.dumps(saved)).category == now


def test_a_clap_lights_the_led_for_five_seconds_and_silence_does_not() -> None:
    simulation = Simulation(_fed("clap-light-555").document, LOOKUP)
    assert not simulation.skipped and not run_erc(_fed("clap-light-555").document, LOOKUP)

    def lit(until: float) -> list[bool]:
        seen = []
        while simulation.time < until - 1e-9:
            assert simulation.advance(min(until, simulation.time + 0.25)), simulation.error
            seen.append((simulation.models["D1"].read(simulation.volts).amps or 0.0) > 2e-3)
        return seen

    # A 555 starts itself as the supply comes on, and goes out by itself.
    assert not any(lit(9.0)[-4:])
    for clapped_at in (9.0, 17.0):
        simulation.set_control("MK1 clap", 1.0)
        assert simulation.advance(clapped_at + 0.1), simulation.error
        simulation.set_control("MK1 clap", 0.0)
        assert all(lit(clapped_at + 4.0)) and not any(lit(clapped_at + 8.0)[-6:])
    assert not simulation.findings


def test_the_two_transistors_flash_their_leds_by_turns() -> None:
    simulation = Simulation(_fed("transistor-flasher").document, LOOKUP)
    assert not simulation.skipped and not run_erc(_fed("transistor-flasher").document, LOOKUP)
    seen = []
    for k in range(1, 81):
        assert simulation.advance(k * 0.05), simulation.error
        seen.append(tuple(abs(simulation.models[ref].read(simulation.volts).amps or 0.0) > 2e-3 for ref in ("D1", "D2")))
    settled = seen[20:]
    # One or the other, and never both out for long: about three turns in the three seconds that are left.
    assert (True, True) not in settled and settled.count((True, False)) > 15 and settled.count((False, True)) > 15
    assert 6 <= sum(a != b for a, b in pairwise(settled)) <= 16 and not simulation.findings


def test_the_level_meter_needs_no_program_and_lights_all_ten_before_the_knobs_end() -> None:
    simulation = Simulation(_fed("level-meter-lm3914").document, LOOKUP)
    assert not simulation.skipped and not run_erc(_fed("level-meter-lm3914").document, LOOKUP)
    at, lit = 0.0, []
    for turned in (0.0, 0.3, 0.6, 0.97):
        simulation.set_control("RV1", turned)
        at += 0.3
        assert simulation.advance(at), simulation.error
        amps = [diode.currents(simulation.volts)[0] for _, _, diode in simulation.models["D1"].lamps]
        lit.append(sum(each > 4e-3 for each in amps))
        assert max(amps) < 0.012
    assert lit[0] == 0 and lit == sorted(lit) and 2 <= lit[1] <= 4 and lit[3] == 10 and not simulation.findings


def test_the_digit_counts_up_by_itself_and_its_button_takes_it_back_to_zero() -> None:
    from .test_simulation import volts

    simulation = Simulation(_fed("counting-digit").document, LOOKUP)
    assert not simulation.skipped and not run_erc(_fed("counting-digit").document, LOOKUP)
    # A CD4026 draws its 6 with the top bar and its 9 with the bottom one.
    figures = ("abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg")

    def shown() -> int:
        return figures.index("".join(one for one in "abcdefg" if volts(simulation, f"SEG_{one.upper()}") > 1.2))

    counted = []
    for k in range(1, 131):
        assert simulation.advance(k * 0.1), simulation.error
        if not counted or counted[-1] != shown():
            counted.append(shown())
    assert counted[:11] == [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 0] and 12 <= len(counted) <= 14
    simulation.set_control("SW1", 1.0)
    assert simulation.advance(14.6) and shown() == 0
    simulation.set_control("SW1", 0.0)
    assert simulation.advance(16.2) and shown() in (1, 2) and not simulation.findings


# -- guitar pedals ---------------------------------------------------------------------------


def _pedal(block_id: str) -> Simulation:
    bus = _make_bus()
    block = next(s for s in BUILTIN_SNIPPETS if s.id == block_id)
    assert bus.dispatch("snippet.insert", plan_insert_snippet(bus.document, block)).ok
    # Its own jack feeds it: nothing is left to connect, and nothing to say.
    assert not run_erc(bus.document, LOOKUP)
    simulation = Simulation(bus.document, LOOKUP)
    assert not simulation.skipped and [(s.label, s.volts) for s in simulation.supplies] == [("J1", 9.0)]
    assert simulation.advance(1.0)
    return simulation


def _heard(simulation: Simulation, net: str, peak: float, **knobs: float) -> float:
    """How large a note of 440 Hz is at ``net``, top to bottom, once it has settled."""
    for ref, value in knobs.items():
        simulation.set_control(ref, value)
    simulation.set_drive("J2.1", Drive("sine", peak, 440.0))
    assert simulation.advance(simulation.time + 0.5)
    node = simulation.node_named(net)
    assert node is not None
    seen, start = [], simulation.time
    for k in range(1, 116):
        assert simulation.advance(start + k * 4e-5)
        seen.append(simulation.volts[node.index])
    return max(seen) - min(seen)


@pytest.mark.parametrize(("id_", "led"), [("guitar-booster", "D2"), ("guitar-distortion", "D4")])
def test_a_bypassed_pedal_passes_the_guitar_and_its_led_is_off(id_: str, led: str) -> None:
    simulation = _pedal(id_)
    assert _heard(simulation, "OUT", 0.1) == pytest.approx(0.2, rel=0.03)
    assert abs(simulation.models[led].read(simulation.volts).amps or 0.0) < 1e-6
    # Both ends of the coupling capacitor wait at ground, or the first press would pop.
    simulation.set_drive("J2.1", Drive("open"))
    assert simulation.advance(simulation.time + 1.0)
    for net in ("FX_IN", "FX_OUT"):
        node = simulation.node_named(net)
        assert node is not None and abs(simulation.volts[node.index]) < 0.05
    simulation.set_control("SW1", 1.0)
    assert simulation.advance(simulation.time + 0.2)
    assert abs(simulation.models[led].read(simulation.volts).amps or 0.0) > 1e-3 and not simulation.findings


def test_the_booster_is_some_eighteen_times_louder_with_its_drain_at_half_the_supply() -> None:
    simulation = _pedal("guitar-booster")
    out = _heard(simulation, "OUT", 0.02, SW1=1.0, RV1=0.3, RV2=1.0)
    drain = simulation.node_named("DRAIN")
    assert drain is not None and simulation.volts[drain.index] == pytest.approx(4.5, abs=0.5)
    assert 15 <= out / 0.04 <= 20


def test_the_distortion_cuts_the_tops_off_and_its_gain_knob_goes_up_clockwise() -> None:
    simulation = _pedal("guitar-distortion")
    low, half, full = (_heard(simulation, "AMP", 0.005, SW1=1.0, RV1=x, RV2=1.0) for x in (0.0, 0.5, 1.0))
    assert low * 3 < half and half * 3 < full
    quiet, loud = (_heard(simulation, "CLIPPED", peak, RV1=1.0) for peak in (0.02, 0.2))
    # Ten times the guitar and hardly any more out: two diodes, one each way.
    assert 0.9 < quiet < loud < 1.2 and loud < quiet * 1.1
