"""The sensors a person sets by hand (src/perfboard_studio/simsensors.py)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from perfboard_studio.catalog import CATALOG
from perfboard_studio.firmware import detect_mcus
from perfboard_studio.jobs import find_job
from perfboard_studio.model import NetNode
from perfboard_studio.simulation import Simulation
from perfboard_studio.standin import job_program
from tests.test_jobs import given
from tests.test_simulation import LOOKUP, R, circuit, codes, part, pins_of, run, stock, volts

PLUS = ("VCC", "+", "+5V", "5V")
OUT = ("OUT", "VOUT", "SIG", "S")


def one_of(pins: dict[str, str], names: tuple[str, ...]) -> str:
    return next(pins[name] for name in names if name in pins)


def fed_sensor(catalog_id: str, supply: str = "P5V", load: str = "100k") -> Simulation:
    """The sensor on a supply, and its output on a resistor to ground."""
    pins = pins_of(catalog_id)
    ground = pins.get("GND") or pins["-"]
    return run(circuit(
        [stock("U1", catalog_id), part("R1", load, R)],
        **{supply: f"U1.{one_of(pins, PLUS)}"},
        OUT=f"U1.{one_of(pins, OUT)} R1.1", GND=f"U1.{ground} R1.2",
    ))


def set_to(simulation: Simulation, key: str, value: float) -> float:
    simulation.set_control(key, value)
    assert simulation.advance(simulation.time + 0.1)
    return volts(simulation, "OUT")


@pytest.mark.parametrize(("sensor", "supply", "given"), [
    ("hc-sr501", "P5V", {0.0: 0.0, 1.0: 3.27}),
    ("ttp223-touch", "P5V", {0.0: 0.0, 1.0: 5.0}),
    ("ttp223-touch", "P3V3", {0.0: 0.0, 1.0: 3.3}),
    ("sparkfun-soil-moisture", "P5V", {0.0: 0.0, 0.5: 2.15, 1.0: 4.3}),
    ("sparkfun-soil-moisture-cable", "P3V3", {0.0: 0.0, 0.5: 1.3, 1.0: 2.6}),
    ("ss49e", "P5V", {0.5: 2.5, 0.6: 2.86, 0.4: 2.14, 1.0: 4.05, 0.0: 0.95}),
    ("sparkfun-acs712", "P5V", {0.5: 2.5, 1.0: 3.425, 0.0: 1.575}),
    ("sparkfun-temt6000", "P5V", {0.5: 0.45, 0.0: 0.005, 1.0: 5.0}),
    ("sensor-board-3pin", "P5V", {0.0: 0.0, 0.5: 2.48, 1.0: 4.95}),
])
def test_a_sensor_gives_what_it_is_set_to(
    sensor: str, supply: str, given: dict[float, float]
) -> None:
    simulation = fed_sensor(sensor, supply)
    assert not simulation.skipped and not simulation.findings
    assert len(simulation.controls) == 1 and simulation.controls[0].key == "U1"
    for value, wanted in given.items():
        assert set_to(simulation, "U1", value) == pytest.approx(wanted, abs=0.06), value


def test_a_sensor_board_with_two_outputs_gives_both() -> None:
    pins = pins_of("sensor-board-4pin")
    simulation = run(circuit(
        [stock("U1", "sensor-board-4pin"), part("R1", "100k", R), part("R2", "100k", R)],
        P5V=f"U1.{pins['+']}", GND=f"U1.{pins['-']} R1.2 R2.2",
        OUT=f"U1.{pins['A0']} R1.1", TOO=f"U1.{pins['D0']} R2.1",
    ))
    assert set_to(simulation, "U1", 0.3) == pytest.approx(1.5, abs=0.05)
    assert volts(simulation, "TOO") == pytest.approx(0.0, abs=0.05)
    assert set_to(simulation, "U1", 0.8) == pytest.approx(4.0, abs=0.05)
    assert volts(simulation, "TOO") == pytest.approx(5.0, abs=0.06)


@pytest.mark.parametrize(("sensor", "most"), [
    ("hc-sr501", 24), ("ttp223-touch", 9), ("ss49e", 9), ("sparkfun-acs712", 9), ("a3144", 30),
    ("sparkfun-temt6000", 9), ("relay-module-1ch", 9),
])
def test_a_sensor_says_it_is_fed_too_much_or_backwards(sensor: str, most: int) -> None:
    pins = pins_of(sensor)
    plus, gnd = one_of(pins, PLUS), pins["GND"]
    for ends, volts_in, code in (
        ((plus, gnd), f"{most}V", "over-voltage"), ((gnd, plus), "5V", "supply-reversed"),
    ):
        held = f" U1.{pins['IN']}" if "IN" in pins else ""
        simulation = run(circuit(
            [stock("J1", "power-header-2", volts_in), stock("U1", sensor)],
            VS=f"J1.1 U1.{ends[0]}" + held, GND=f"J1.2 U1.{ends[1]}",
        ))
        assert codes(simulation) == {code}, simulation.findings


def test_a_motion_sensor_on_three_volts_does_not_work() -> None:
    simulation = fed_sensor("hc-sr501", "P3V3")
    assert set_to(simulation, "U1", 1.0) == pytest.approx(0.0, abs=0.01)
    assert simulation.reading("U1").state == "unpowered"


def test_a_hall_switch_pulls_its_resistor_down_while_a_magnet_is_near() -> None:
    pins = pins_of("a3144")
    simulation = run(circuit(
        [stock("U1", "a3144"), part("R1", "10k", R)], P5V=f"U1.{pins['VCC']} R1.1",
        OUT=f"U1.{pins['OUT']} R1.2", GND=f"U1.{pins['GND']}",
    ))
    assert volts(simulation, "OUT") == pytest.approx(5.0, abs=0.01)
    assert set_to(simulation, "U1", 1.0) < 0.05
    assert simulation.reading("U1").state == "closed"
    assert set_to(simulation, "U1", 0.0) == pytest.approx(5.0, abs=0.01)


def test_a_reflective_sensor_sees_white_and_not_black() -> None:
    simulation = run(circuit(
        [stock("U1", "tcrt5000"), part("R1", "330", R), part("R2", "10k", R)],
        P5V="R1.1 R2.1", LED=f"R1.2 U1.{pins_of('tcrt5000')['A']}",
        OUT=f"R2.2 U1.{pins_of('tcrt5000')['C']}",
        GND=f"U1.{pins_of('tcrt5000')['K']} U1.{pins_of('tcrt5000')['E']}",
    ))
    assert not simulation.findings
    # Its LED has some 11 mA, so a milliamp comes off white: more than 10k lets through.
    assert set_to(simulation, "U1", 1.0) < 0.4
    assert set_to(simulation, "U1", 0.0) > 4.5


def test_a_relay_board_pulls_in_on_a_low_input() -> None:
    pins = pins_of("relay-module-1ch")
    for low, state in ((True, "energised"), (False, "released")):
        ends = {"P5V": f"U1.{pins['VCC']}", "GND": f"U1.{pins['GND']}"}
        ends["GND" if low else "P5V"] += f" U1.{pins['IN']}"
        simulation = run(circuit([stock("U1", "relay-module-1ch")], **ends))
        assert simulation.reading("U1").state == state
        assert not simulation.findings


@pytest.mark.parametrize(("board", "count"), [("relay-module-2ch", 2), ("relay-module-4ch", 4)])
def test_a_board_of_several_relays_says_which_are_pulled_in(board: str, count: int) -> None:
    pins = pins_of(board)
    for low in ((), (2,), tuple(range(1, count + 1))):
        ends = {"P5V": f"U1.{pins['VCC']}", "GND": f"U1.{pins['GND']}"}
        for n in range(1, count + 1):
            ends["GND" if n in low else "P5V"] += f" U1.{pins[f'IN{n}']}"
        simulation = run(circuit([stock("U1", board)], **ends))
        reading = simulation.reading("U1")
        assert [n for n, _, _ in reading.channels] == list(low)
        assert reading.state == ("energised" if low else "released")
        assert reading.amps == pytest.approx(0.071 * len(low), abs=0.002)
        assert not simulation.findings
    # A relay nobody has a use for is a spare, and stays off.
    spare = run(circuit([stock("U1", board)], P5V=f"U1.{pins['VCC']}",
                        GND=f"U1.{pins['GND']} U1.{pins['IN1']}"))
    assert [n for n, _, _ in spare.reading("U1").channels] == [1] and not spare.findings


@pytest.mark.parametrize(("stick", "across", "along", "press"), [
    ("ky-023-joystick", "VRx", "VRy", "SW"), ("sparkfun-thumb-joystick", "HORZ", "VERT", "SEL"),
])
def test_a_joystick_has_two_knobs_and_a_button(
    stick: str, across: str, along: str, press: str
) -> None:
    pins = pins_of(stick)
    doc = circuit(
        [stock("J1", stick), part("R1", "10k", R)],
        P5V=f"J1.{one_of(pins, PLUS)} R1.1", GND=f"J1.{pins['GND']}", OUT=f"J1.{pins[across]}",
        UP=f"J1.{pins[along]}", SW=f"J1.{pins[press]} R1.2",
    )
    simulation = run(doc)
    keys = [control.key for control in simulation.controls]
    assert keys == [f"J1 {across.upper()}", f"J1 {along.upper()}", "J1"]
    assert set_to(simulation, keys[0], 1.0) == pytest.approx(5.0, abs=0.02)
    assert volts(simulation, "UP") == pytest.approx(2.5, abs=0.02)
    assert volts(simulation, "SW") == pytest.approx(5.0, abs=0.01)
    set_to(simulation, "J1", 1.0)
    assert volts(simulation, "SW") < 0.01
    # The stick stays where it was put when the board changes, and the button is let go.
    again = Simulation(doc, LOOKUP)
    again.restore(simulation.settings())
    assert [control.value for control in again.controls] == [1.0, 0.5, 0.0]


def test_a_relay_by_itself_is_still_a_relay() -> None:
    relay = next(p for p in CATALOG if p.category == "relay" and "COM" in dict(p.pin_names).values())
    simulation = run(circuit([stock("K1", relay.id, "SRD-05VDC-SL-C")], GND="K1.1"))
    model = simulation.models.get("K1")
    assert model is not None and "relay-board" not in model.notes


def test_a_plug_called_something_else_is_no_sensor() -> None:
    plug = replace(stock("J1", "power-header-2", "5V"), value="PIRATE")
    assert not run(circuit([plug], GND="J1.2")).controls


def mosfet_board(sig: str, value: str = "MOSFET Module") -> Simulation:
    """An IRF520 module with ``sig`` on its input, and its VCC on nothing."""
    board = replace(part("U1", value, "hdr-1x3"), pin_names=(("1", "SIG"), ("2", "VCC"), ("3", "GND")))
    return run(circuit([board, stock("J1", "power-header-2", sig)], IN="U1.1 J1.1", GND="U1.3 J1.2"))


def test_a_mosfet_module_is_on_while_its_input_is_high() -> None:
    simulation = mosfet_board("5V")
    assert not simulation.findings and not simulation.skipped
    assert simulation.reading("U1").state == "conducting"
    [lamp] = simulation.lamps()
    assert lamp.ref == "U1" and lamp.level > 0.05
    # A kilohm to ground, and an LED with a kilohm.
    assert simulation.supply_amps("J1") == pytest.approx(8.1e-3, abs=0.5e-3)


def test_a_mosfet_module_on_three_volts_is_told_and_one_that_is_off_is_not() -> None:
    assert codes(mosfet_board("3.3V")) == {"gate-too-low"}
    assert codes(mosfet_board("24V", "IRF520 MOSFET Module")) == {"gate-overvoltage"}
    pins = replace(part("U1", "MOSFET Module", "hdr-1x3"), pin_names=(("1", "SIG"), ("2", "VCC"), ("3", "GND")))
    off = run(circuit([pins, part("R1", "10k", R)], P5V="U1.2 R1.1", GND="U1.3 R1.2"))
    assert off.reading("U1").state == "off"
    assert not codes(off) & {"gate-too-low", "power-pin-open"}


@pytest.mark.parametrize(("chip", "told"), [("arduino-nano", set()), ("esp32-devkit-v1", {"gate-too-low"})])
def test_a_mosfet_module_that_is_dimmed_is_told_only_of_too_little(chip: str, told: set[str]) -> None:
    """On the pin of a dimmer's LED, whose program switches it five hundred times a second."""
    doc = given("led-dimmer", chip).document
    [report] = detect_mcus(doc, LOOKUP)
    dimmed = next(pin.net_name for pin in report.pins if pin.role == "led")
    board = replace(part("Q9", "MOSFET Module", "hdr-1x3"), pin_names=(("1", "SIG"), ("2", "VCC"), ("3", "GND")))
    nets = tuple(
        replace(net, nodes=(*net.nodes, NetNode("Q9", "1"))) if net.name == dimmed
        else replace(net, nodes=(*net.nodes, NetNode("Q9", "3"))) if net.net_class == "ground" else net
        for net in doc.nets)
    job = find_job(doc, report)
    assert job is not None
    simulation = Simulation(replace(doc, parts=(*doc.parts, board), nets=nets), LOOKUP, window=0.5,
                            programs={report.ref: job_program(job, report)})
    [knob] = simulation.controls
    simulation.set_control(knob.key, 0.8)
    assert simulation.advance(0.3)
    assert codes(simulation) == told
