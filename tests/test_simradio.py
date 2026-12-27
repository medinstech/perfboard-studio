"""The nRF24L01+ and the air between two of them (``simradio.py``)."""

from __future__ import annotations

import pytest

from perfboard_studio.simradio import Air, Radio
from perfboard_studio.simulation import Simulation
from tests.test_simchip import program
from tests.test_simulation import LOOKUP, circuit, pins_of, stock

_USUAL = {"SCK": "D13", "MISO": "D12", "MOSI": "D11", "CSN": "D10", "CE": "D9"}


def with_radio(k: int, grounded: str = "", supply: str = "3V3", **moved: str) -> dict[str, str]:
    """A Nano ``A<k>`` and its radio ``U<k>``, by net; ``grounded`` are the pins that set its
    program."""
    nano, legs = pins_of("arduino-nano"), pins_of("nrf24l01")
    nets = {f"{name}{k}": f"A{k}.{nano[pin]} U{k}.{legs[name]}"
            for name, pin in {**_USUAL, **moved}.items()}
    nets[f"SUP{k}"] = f"A{k}.{nano[supply]} U{k}.{legs['VCC']}"
    nets["GND"] = " ".join([f"A{k}.{nano['GND']} U{k}.{legs['GND']}",
                            *(f"A{k}.{nano[pin]}" for pin in grounded.split())])
    return nets


def radios(*each: dict[str, str]) -> Simulation:
    refs = [f"{letter}{k + 1}" for k in range(len(each)) for letter in "AU"]
    nets: dict[str, str] = {}
    for one in each:
        nets |= one | {"GND": f"{nets.get('GND', '')} {one['GND']}".strip()}
    doc = circuit([stock(ref, "arduino-nano" if ref[0] == "A" else "nrf24l01") for ref in refs],
                  **nets)
    return Simulation(doc, LOOKUP, window=0.5,
                      programs={ref: program("radio") for ref in refs if ref[0] == "A"})


def said(run: Simulation, ref: str = "A1") -> list[str]:
    return bytes(run.chips[ref].chip.sent).decode("latin-1").split()


def codes(run: Simulation) -> set[tuple[str, str | None]]:
    return {(f.code, f.ref) for f in run.findings}


def test_a_radio_alone_is_answered_until_its_partner_is_taken_away() -> None:
    run = radios(with_radio(1))
    run.advance(0.1)
    assert said(run)[:3] == ["v0E", "s01", "s02"]
    assert ("U1", "radio-partner") in run.notes and not run.findings
    before = len(said(run))
    run.set_control("U1", 0.0)
    run.advance(0.3)
    later = said(run)[before + 1:]
    assert later and all(word[0] == "f" for word in later)


def test_two_radios_hear_one_another() -> None:
    run = radios(with_radio(1), with_radio(2, "D2"))
    run.advance(0.2)
    sent = [word[1:] for word in said(run) if word[0] == "s"]
    heard = [word[1:] for word in said(run, "A2") if word[0] == "r"]
    assert len(sent) >= 5 and "f" not in "".join(said(run))
    assert heard[:5] == sent[:5]
    assert not run.findings and not run.controls
    assert {code for _, code in run.notes} >= {"radio-together"}
    assert run.reading("U2").state == "listening" and run.reading("U1").state == ""


@pytest.mark.parametrize(("apart", "code"), [
    ("D3", "radio-channel"), ("D4", "radio-address"), ("D5", "radio-speed"), ("D6", "radio-size"),
])
def test_radios_set_apart_are_told_what_differs(apart: str, code: str) -> None:
    run = radios(with_radio(1), with_radio(2, f"D2 {apart}"))
    run.advance(0.3)
    assert (code, "U1") in codes(run)
    assert not [word for word in said(run, "A2") if word[0] == "r"]


def test_a_radio_on_5_v_and_one_off_the_spi_port_say_so() -> None:
    run = radios(with_radio(1, supply="+5V"))
    run.advance(0.05)
    assert ("over-voltage", "U1") in codes(run)
    run = radios(with_radio(1, MISO="D11", MOSI="D12"))
    assert ("spi-not-on-port", "U1") in codes(run)


# -- the chip by itself --------------------------------------------------


def tell(radio: Radio, *values: int) -> bytes:
    radio.select()
    out = bytes(radio.byte(value) for value in values)
    radio.release()
    return out


def pair() -> tuple[Radio, Radio]:
    """A sender and a listener, both up, with messages that say how long they are."""
    a, b = Radio(), Radio()
    a.air = b.air = Air([a, b])
    for radio, mode in ((a, 0x0E), (b, 0x0F)):
        radio.powered = True
        tell(radio, 0x3D, 6)
        tell(radio, 0x3C, 3)
        tell(radio, 0x20, mode)
    b.enable(0.002, True)
    return a, b


def sends(radio: Radio, at: float, *data: int) -> None:
    radio.now = at
    tell(radio, 0xA0, *data)
    radio.enable(at, True)


def test_a_message_takes_the_time_its_bits_take() -> None:
    a, b = pair()
    sends(a, 0.01, 1, 2, 3)
    a.now = 0.01 + 130e-6 + (8 * (1 + 5 + 3 + 2) + 9) / 2e6 - 1e-7
    tell(a, 0xFF)
    assert not b._in
    a.now += 2e-7
    assert tell(a, 0xFF)[0] & 0x20 == 0, "not answered yet"
    b.now = a.now
    assert tell(b, 0x60, 0)[1] == 3
    assert tell(b, 0x61, 0, 0, 0)[1:] == b"\x01\x02\x03"
    assert tell(b, 0x17, 0)[1] & 1
    a.now += 130e-6 + (8 * 8 + 9) / 2e6
    assert tell(a, 0xFF)[0] & 0x20


def test_an_answer_brings_a_message_back() -> None:
    a, b = pair()
    b.now = 0.005
    tell(b, 0xA8, 9, 8)
    sends(a, 0.01, 7)
    a.now = 0.02
    assert tell(a, 0x61, 0, 0)[1:] == b"\x09\x08"


def test_the_queue_holds_three_and_a_full_listener_answers_nobody() -> None:
    a, b = pair()
    for k in range(3):
        sends(a, 0.01 + k / 100, k)
        a.now += 0.005
        tell(a, 0x27, 0x70)
    b.now = 0.05
    assert tell(b, 0x17, 0)[1] & 3 == 2
    sends(a, 0.05, 9)
    a.now = 0.06
    status = tell(a, 0x08, 0)
    assert status[0] & 0x30 == 0x10 and status[1] == 0x13
    assert a.why == "", "once is no reason to say anything"


def test_what_it_holds_is_what_it_had_at_first_after_its_power_went() -> None:
    a, _b = pair()
    tell(a, 0x25, 90)
    assert tell(a, 0x05, 0)[1] == 90
    a.reset()
    assert tell(a, 0x05, 0)[1] == 2 and tell(a, 0x10, *[0] * 5)[1:] == b"\xe7" * 5


def test_the_wires_it_is_spoken_to_on_are_seen_to_move() -> None:
    """The radio hears them itself, and the picture of the run had them at 0 V all along."""
    run = radios(with_radio(1))
    run.advance(0.1)
    for pin in (1, 2, 3, 5):
        at = run.chips["A1"].node_at(pin)
        assert at is not None
        seen = [volts[at] for _, volts in run.trace] + [
            volts for _, low, high in run.folds for volts in (low[at], high[at])]
        assert min(seen) < 0.5 and max(seen) > 4.0, pin
