"""What a guitar pedal is made of, in the simulation: a JFET, a pot with an audio taper, a
footswitch that moves three contacts at once, a germanium diode and a pump that makes -9 V."""

from __future__ import annotations

import math

import pytest

from perfboard_studio.model import PerfDocument, SchematicPart
from perfboard_studio.simparts import _along, pot_ohms, pot_taper
from perfboard_studio.simulation import GUITAR, Drive, Simulation
from tests.test_simulation import DISC, LOOKUP, R, circuit, codes, part, pins_of, run, stock, volts

POLES = {1: ("A1", "COM1", "B1"), 2: ("A2", "COM2", "B2"), 3: ("A3", "COM3", "B3")}


def named(ref: str, value: str, footprint: str, *names: str, symbol: str | None = None) -> SchematicPart:
    return SchematicPart(
        id=f"c-{ref.lower()}", ref=ref, value=value, footprint_id=footprint, symbol=symbol,  # type: ignore[arg-type]
        pin_names=tuple((str(k), name) for k, name in enumerate(names, 1)))


def switch(ref: str, poles: int) -> SchematicPart:
    return named(ref, "switch", f"wire-{3 * poles}", *(n for k in range(1, poles + 1) for n in POLES[k]), symbol="switch")


def stage(value: str, *, drain: str = "4.7k", source: str = "1k", names: tuple[str, ...] = ("D", "S", "G")) -> PerfDocument:
    """A JFET with its gate held to ground by a megohm, as every pedal's first stage is."""
    pins = {name: k for k, name in enumerate(names or ("D", "S", "G"), 1)}
    return circuit(
        [stock("J1", "power-header-2", "9V"), named("Q1", value, "to92", *names), part("R1", drain, R),
         part("R2", source, R), part("R3", "1M", R)],
        P9V="J1.1 R1.1", GND="J1.2 R2.2 R3.2", D=f"R1.2 Q1.{pins['D']}", S=f"R2.1 Q1.{pins['S']}",
        G=f"R3.1 Q1.{pins['G']}")


@pytest.mark.parametrize(("value", "full", "shut"), [
    ("J201", 0.5e-3, -0.7), ("2N5457", 3e-3, -2.4), ("MPF102", 8e-3, -3.5),
])
def test_a_jfet_biases_itself_on_its_source_resistor(value: str, full: float, shut: float) -> None:
    simulation = run(stage(value, drain="1k"))
    amps = volts(simulation, "S") / 1e3
    # The square law at the gate voltage its own current makes.
    assert amps == pytest.approx(full * (1 - volts(simulation, "S") / -shut) ** 2, rel=0.01)
    assert simulation.reading("Q1").amps == pytest.approx(amps, rel=0.01)
    assert simulation.reading("Q1").state == "conducting"
    assert not simulation.findings and simulation.models["Q1"].notes == ["jfet-spread"]


def test_a_jfet_nobody_named_a_pin_of_goes_by_its_sheet() -> None:
    assert run(stage("J201", names=())).reading("Q1").amps == pytest.approx(
        run(stage("J201")).reading("Q1").amps or 0, rel=1e-6)


def test_a_2n3819_is_150_ohms_when_it_is_open() -> None:
    simulation = run(circuit(
        [stock("J1", "power-header-2", "9V"), named("Q1", "2N3819", "to92", "S", "G", "D"), part("R1", "100k", R)],
        P9V="J1.1 R1.1", GND="J1.2 Q1.1 Q1.2", D="R1.2 Q1.3"))
    assert volts(simulation, "D") / 90e-6 == pytest.approx(150, rel=0.02)


def test_a_gate_below_the_source_shuts_it_and_it_runs_either_way_round() -> None:
    def off(gate: str) -> PerfDocument:
        return circuit(
            [stock("J1", "power-header-2", "9V"), stock("J2", "power-header-2", "5V"),
             named("Q1", "J113", "to92", "D", "S", "G"), part("R1", "10k", R), part("R2", "1M", R)],
            P9V="J1.1 R1.1", GND="J1.2 J2.1 Q1.2" + (" R2.1" if gate == "ground" else ""),
            BELOW="J2.2" + (" R2.1" if gate == "below" else ""), D="R1.2 Q1.1", G="R2.2 Q1.3")

    assert volts(run(off("ground")), "D") < 0.1
    shut = run(off("below"))
    assert volts(shut, "D") > 8.9 and shut.reading("Q1").state == "off"

    simulation = run(circuit(
        [stock("J1", "power-header-2", "9V"), named("Q1", "J113", "to92", "D", "S", "G"), part("R1", "10k", R)],
        P9V="J1.1 R1.1", GND="J1.2 Q1.1 Q1.3", S="R1.2 Q1.2"))
    assert volts(simulation, "S") < 0.1


def test_an_open_gate_is_told_and_a_gate_on_the_supply_takes_too_much() -> None:
    parts = [stock("J1", "power-header-2", "9V"), named("Q1", "2N5457", "to92", "D", "S", "G"), part("R1", "1k", R)]
    assert "floating-input" in codes(run(circuit(parts, P9V="J1.1 R1.1", GND="J1.2 Q1.2", D="R1.2 Q1.1")))
    assert "over-current" in codes(run(circuit(parts, P9V="J1.1 R1.1 Q1.3", GND="J1.2 Q1.2", D="R1.2 Q1.1")))


@pytest.mark.parametrize(("value", "ohms", "taper"), [
    ("A100K", 1e5, "A"), ("100KA", 1e5, "A"), ("100kA", 1e5, "A"), ("100K A", 1e5, "A"), ("A 500K", 5e5, "A"),
    ("1MA", 1e6, "A"), ("100k log", 1e5, "A"), ("log 100k", 1e5, "A"), ("100k audio", 1e5, "A"),
    ("C100K", 1e5, "C"), ("100K reverse log", 1e5, "C"), ("100k anti-log", 1e5, "C"), ("A104", 1e5, "A"),
    ("B500K", 5e5, "B"), ("500KB", 5e5, "B"), ("10k", 1e4, "B"), ("100k lin", 1e5, "B"), ("W20K", 2e4, "B"),
    ("3296W-103", 1e4, "B"), ("3296W", 0, "B"), ("4k7", 4700, "B"),
])
def test_a_pots_letter_is_its_taper(value: str, ohms: float, taper: str) -> None:
    assert (pot_ohms(value), pot_taper(value)) == (pytest.approx(ohms), taper)


def test_an_audio_taper_is_slow_first_and_its_reverse_last() -> None:
    assert [round(_along("A", x), 2) for x in (0, 0.5, 1)] == [0, 0.15, 1]
    assert [round(_along("C", x), 2) for x in (0, 0.5, 1)] == [0, 0.85, 1]
    for taper in "ABC":
        travel = [_along(taper, k / 20) for k in range(21)]
        assert travel == sorted(travel)


def test_a_volume_pot_at_half_a_turn() -> None:
    for value, halfway, note in (("B100K", 4.5, []), ("A100K", 1.35, ["audio-taper"]), ("C100K", 7.65, ["reverse-taper"])):
        simulation = run(circuit([stock("J1", "power-header-2", "9V"), stock("RV1", "pot-panel", value)],
                                 P9V="J1.1 RV1.3", GND="J1.2 RV1.1", OUT="RV1.2"))
        assert volts(simulation, "OUT") == pytest.approx(halfway, abs=0.03)
        assert simulation.models["RV1"].notes == note
        simulation.set_control("RV1", 1.0)
        simulation.advance(simulation.time + 0.1)
        assert volts(simulation, "OUT") > 8.9


def bypass() -> PerfDocument:
    """True bypass: 1 V comes in, the "effect" halves it, and the third pole lights the LED."""
    return circuit(
        [stock("J1", "power-header-2", "9V"), part("R1", "8k", R), part("R2", "1k", R), switch("S1", 3),
         part("R3", "100k", R), part("R4", "100k", R), part("R5", "1M", R), part("R6", "4.7k", R),
         stock("D1", "led-5mm", "red")],
        P9V="J1.1 R1.1 D1.1", IN="R1.2 R2.1 S1.2", AROUND="S1.1 S1.4", INTO="S1.3 R3.1", HALF="R3.2 R4.1 S1.6",
        OUT="S1.5 R5.1", LED="D1.2 R6.1", FOOT="R6.2 S1.9", GND="J1.2 R2.2 R4.2 R5.2 S1.8")


def test_a_footswitch_moves_all_three_contacts() -> None:
    simulation = run(bypass())
    (control,) = simulation.controls
    assert (control.kind, control.choices) == ("throw", ("A1, A2, A3", "B1, B2, B3"))
    assert volts(simulation, "OUT") == pytest.approx(1.0, abs=0.01)
    assert (simulation.reading("D1").amps or 0) < 1e-6
    simulation.set_control("S1", 1.0)
    simulation.advance(simulation.time + 0.2)
    assert volts(simulation, "OUT") == pytest.approx(0.48, abs=0.03)
    assert (simulation.reading("D1").amps or 0) > 1e-3
    simulation.set_control("S1", 0.0)
    simulation.advance(simulation.time + 0.2)
    assert volts(simulation, "OUT") == pytest.approx(1.0, abs=0.01)
    assert not simulation.findings and not simulation.skipped


def test_a_poles_open_common_is_told_and_a_pole_nobody_uses_is_not() -> None:
    parts = [stock("J1", "power-header-2", "9V"), switch("S1", 2), part("R1", "1k", R)]
    used = run(circuit(parts, P9V="J1.1 S1.2", GND="J1.2 R1.2", OUT="R1.1 S1.1"))
    assert volts(used, "OUT") == pytest.approx(9, abs=0.1) and not used.findings
    open_ = run(circuit(parts, P9V="J1.1 S1.4", GND="J1.2 R1.2", OUT="R1.1 S1.6"))
    assert [(f.code, f.ref, f.pin) for f in open_.findings] == [("leg-open", "S1", "5")]


def test_a_switch_whose_pins_say_nothing_is_left_out() -> None:
    for names in ((), ("A1", "COM1", "B1", "A2", "COM2", "X"), ("A1", "COM1", "B1", "A2", "COM2", "B1")):
        bare = named("S1", "3PDT", "wire-6", *names, symbol="switch")
        simulation = Simulation(circuit([stock("J1", "power-header-2", "9V"), bare], P9V="J1.1 S1.1", GND="J1.2 S1.2"),
                                LOOKUP)
        assert [(s.ref, s.reason) for s in simulation.skipped] == [("S1", "pins-unnamed")]


def test_a_germanium_diode_clips_lower_than_silicon() -> None:
    drops = {}
    for value in ("1N34A", "1N4148"):
        simulation = run(circuit(
            [stock("J1", "power-header-2", "9V"), part("D1", value, "d-do35"), part("R1", "10k", R)],
            P9V="J1.1 R1.1", OUT="R1.2 D1.2", GND="J1.2 D1.1"))
        assert simulation.models["D1"].notes == []
        drops[value] = volts(simulation, "OUT")
    assert drops["1N34A"] < 0.35 < 0.5 < drops["1N4148"]


def test_a_tc1044_makes_minus_nine_from_a_pedals_supply() -> None:
    names = ("BOOST", "CAP+", "GND", "CAP-", "VOUT", "LV", "OSC", "V+")

    def pump(value: str, supply: str) -> Simulation:
        return run(circuit(
            [stock("J1", "power-header-2", supply), named("U1", value, "dip-8", *names), part("C1", "10uF", DISC),
             part("C2", "10uF", DISC), part("R1", "10k", R)],
            PV="J1.1 U1.8", GND="J1.2 U1.3 C2.1 R1.1", TOP="U1.2 C1.1", LOW="U1.4 C1.2", BELOW="U1.5 C2.2 R1.2"))

    simulation = pump("TC1044S", "9V")
    assert volts(simulation, "BELOW") == pytest.approx(-9, abs=0.2) and not simulation.findings
    assert not pump("TC1044S", "12V").findings
    assert pump("MAX1044", "12V").findings and pump("ICL7660", "12V").findings


def test_an_lt1054_gives_more_and_loses_what_its_sheet_says() -> None:
    for load, lost in (("1k", 0.35), ("82", 1.1)):
        u = pins_of("lt1054")
        simulation = run(circuit(
            [stock("J1", "power-header-2", "9V"), stock("U1", "lt1054"), part("C1", "100uF", DISC),
             part("C2", "100uF", DISC), part("R1", load, R)],
            P9V=f"J1.1 U1.{u['VCC']}", GND=f"J1.2 U1.{u['GND']} C2.1 R1.1", TOP=f"U1.{u['CAP+']} C1.1",
            LOW=f"U1.{u['CAP-']} C1.2", BELOW=f"U1.{u['VOUT']} C2.2 R1.2"))
        assert volts(simulation, "BELOW") == pytest.approx(-9 + lost, abs=0.1)
        assert codes(simulation) <= {"over-power"}


@pytest.mark.parametrize(("address", "off"), [(0, False), (5, False), (7, False), (7, True)])
def test_a_4053_sends_each_of_its_three_where_its_pin_says(address: int, off: bool) -> None:
    u = pins_of("cd4053")
    high, low = [f"U1.{u['VDD']}"], [f"U1.{u[n]}" for n in ("VSS", "VEE")]
    (high if off else low).append(f"U1.{u['INH']}")
    nets = {}
    parts = [stock("J1", "power-header-2", "9V"), stock("U1", "cd4053")]
    for k, x in enumerate("ABC"):
        (high if address >> k & 1 else low).append(f"U1.{u[x]}")
        # Its Y side is on the supply, its X side on nothing but ground.
        high.append(f"U1.{u[x + 'Y']}")
        low.append(f"U1.{u[x + 'X']}")
        parts.append(part(f"R{k + 1}", "100k", R))
        low.append(f"R{k + 1}.2")
        nets[f"OUT{x}"] = f"U1.{u[x + 'COM']} R{k + 1}.1"
    simulation = run(circuit(parts, P9V=" ".join(["J1.1", *high]), GND=" ".join(["J1.2", *low]), **nets))
    assert not simulation.skipped and not simulation.findings
    for k, x in enumerate("ABC"):
        assert volts(simulation, f"OUT{x}") == pytest.approx(9.0 if address >> k & 1 and not off else 0.0, abs=0.1)


def test_a_jfet_of_a_type_nobody_knows_is_an_ordinary_one() -> None:
    q = named("Q1", "2SK30A", "to92", "S", "G", "D", symbol="njf")
    simulation = run(circuit([stock("J1", "power-header-2", "9V"), q, part("R1", "1k", R)],
                             P9V="J1.1 R1.1", GND="J1.2 Q1.1 Q1.2", D="R1.2 Q1.3"))
    assert simulation.models["Q1"].notes == ["generic-transistor"]
    assert simulation.reading("Q1").amps == pytest.approx(3e-3, rel=0.02)


def test_an_ota_is_not_a_regulator() -> None:
    simulation = Simulation(circuit([stock("J1", "power-header-2", "9V"), stock("U1", "lm13700")],
                                    P9V="J1.1 U1.11", GND="J1.2 U1.6"), LOOKUP)
    assert [(s.ref, s.reason) for s in simulation.skipped] == [("U1", "unknown-part")]


def test_a_guitar_plugged_into_a_booster_comes_out_louder() -> None:
    q, jack = pins_of("j201"), pins_of("jack-6m35-mono")
    simulation = run(circuit(
        [stock("J1", "dc-jack-pedal"), stock("J2", "jack-6m35-mono"), stock("J3", "jack-6m35-mono"), stock("Q1", "j201"),
         part("R1", "1M", R), part("R2", "15k", R), part("R3", "1k", R), part("R4", "100k", R), part("C1", "22nF", DISC),
         part("C2", "1uF", DISC), part("C3", "10uF", DISC)],
        P9V="J1.2 R2.1", GND=f"J1.1 J2.{jack['S']} J3.{jack['S']} R1.2 R3.2 R4.2 C3.2", IN=f"J2.{jack['T']} C1.1",
        G=f"C1.2 R1.1 Q1.{q['G']}", S=f"R3.1 C3.1 Q1.{q['S']}", D=f"R2.2 Q1.{q['D']} C2.1",
        OUT=f"C2.2 R4.1 J3.{jack['T']}"))
    # The jack's minus is in its centre, and the supply goes by what its pins are called.
    assert volts(simulation, "D") > 0 and volts(simulation, "+9V") == pytest.approx(9, abs=0.01)
    ins = {pin.ref: pin for pin in simulation.drive_pins}
    assert set(ins) == {"J2", "J3"} and all(pin.audio and pin.volts == 0.2 for pin in ins.values())
    simulation.set_drive(ins["J2"].id, GUITAR)
    simulation.advance(simulation.time + 0.05)
    out = simulation.node_named("OUT")
    assert out is not None
    late = [v[out.index] for t, v in simulation.trace if t > simulation.time - 0.01]
    # 200 mV each way goes in, and what a J201 makes of it with its source held still is over ten times that.
    assert max(late) - min(late) > 3.0 and not simulation.findings


def test_a_plug_that_is_no_audio_jack_keeps_its_pins() -> None:
    simulation = Simulation(circuit([stock("J1", "power-header-2", "5V"), named("J2", "SIG", "hdr-1x2", "A", "B"),
                                     part("R1", "1k", R)], P5V="J1.1", GND="J1.2 J2.2 R1.2", X="J2.1 R1.1"), LOOKUP)
    assert [(pin.audio, pin.volts) for pin in simulation.drive_pins] == [(False, 5.0)]


def divider() -> Simulation:
    jack = pins_of("jack-6m35-mono")
    simulation = Simulation(circuit(
        [stock("J1", "jack-6m35-mono"), part("R1", "10k", R), part("R2", "10k", R),
         stock("J2", "power-header-2", "9V"), part("R3", "10k", R)],
        IN=f"J1.{jack['T']} R1.1", HALF="R1.2 R2.1", GND=f"R2.2 J1.{jack['S']} J2.2 R3.2", P9V="J2.1 R3.1"), LOOKUP)
    assert simulation.advance(0.01)
    return simulation


def test_a_wave_of_ones_own_is_played_and_sampled_evenly() -> None:
    simulation = divider()
    (pin,), node, began = simulation.drive_pins, simulation.node_named("HALF"), simulation.time
    assert node is not None
    said: list[float] = []

    def wave(t: float) -> float:
        return 0.2 * math.sin(6283.0 * t) + 0.05 * math.sin(20000.0 * t)

    simulation.play_wave(pin.id, wave, 1 / 44100)
    heard = simulation.sample(node.index, 0.02, 22050, lambda: said.append(simulation.time) or True)
    assert heard is not None and len(heard) == 441 and simulation.time == pytest.approx(began + 0.02, abs=1e-4)
    for k, volts_ in enumerate(heard, 1):
        assert volts_ == pytest.approx(wave(began + k / 22050) / 2, abs=2e-3)
    assert said == sorted(said) and said[0] > began and simulation._solver.loose == 1
    # Told to stop, it has nothing; and another drive takes the wave and its short steps away.
    assert simulation.sample(node.index, 0.02, 22050, lambda: False) is None
    simulation.set_drive(pin.id, Drive("open"))
    assert simulation._solver.max_step == pytest.approx(simulation.window / 500)
