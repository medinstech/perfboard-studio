"""The DFPlayer Mini and the speaker on it (``simplayer.py``)."""

from __future__ import annotations

import pytest

from perfboard_studio.simplayer import SECONDS, Player, message
from perfboard_studio.simulation import Simulation
from tests.test_simchip import on, program
from tests.test_simulation import LOOKUP, circuit, part, pins_of, stock


def playing(speaker: str = "Speaker 8R", *more: object, **moved: str) -> Simulation:
    legs = pins_of("dfplayer-mini")
    u = {name: f"U1.{legs[name]}" for name in legs}
    nets = {
        "+5V": f"{on('+5V')} {u['VCC']}", "GND": f"{on('GND')} {u['GND']}",
        "TX": f"{on('D11')} {u['RX']}", "RX": f"{on('D10')} {u['TX']}",
        "SP": f"{u['SPK1']} J1.1", "SN": f"{u['SPK2']} J1.2", "BUSY": f"{u['BUSY']} {on('A0')}",
        **{name: net.format(**u) for name, net in moved.items()},
    }
    doc = circuit([
        stock("A1", "arduino-nano"), stock("U1", "dfplayer-mini"),
        part("J1", speaker, "hdr-1x2"), *more,
    ], **nets)
    return Simulation(doc, LOOKUP, window=0.5, programs={"A1": program("player")})


def said(run: Simulation) -> list[str]:
    return bytes(run.chips["A1"].chip.sent).decode("latin-1").split()


def test_a_program_plays_a_track_and_is_told_when_it_is_over() -> None:
    run = playing()
    run.advance(0.4)
    assert said(run) == [] and run.reading("U1").state == "silent"
    run.advance(0.7)
    # It is there, with its card, and has heard both times.
    assert said(run) == ["3F02", "4100", "4100"]
    now = run.reading("U1")
    assert (now.state, now.track) == ("playing", 3)
    assert run.reading("J1").state == "sounding"
    busy = next(n.index for n in run.nodes if n.name == "BUSY")
    assert run.volts[busy] < 0.1
    run.advance(SECONDS + 0.8)
    assert said(run)[3:] == ["3D03", "4100"]
    assert run.reading("U1").track == 4
    assert not run.findings


def test_a_speaker_with_an_end_on_ground_is_told() -> None:
    legs = pins_of("dfplayer-mini")
    run = playing(SN="", GND=f"{on('GND')} {{GND}} J1.2 U1.{legs['SPK2']}")
    run.advance(0.1)
    assert ("speaker-grounded", "U1") in {(f.code, f.ref) for f in run.findings}


def test_two_wires_that_are_not_crossed_are_told() -> None:
    """A Nano whose program speaks on D1, on the player's TX instead of its RX."""
    legs = pins_of("dfplayer-mini")

    def codes(tx: str, rx: str) -> set[str]:
        doc = circuit(
            [stock("A1", "arduino-nano"), stock("U1", "dfplayer-mini")],
            **{"+5V": f"{on('+5V')} U1.{legs['VCC']}", "GND": f"{on('GND')} U1.{legs['GND']}",
               "OUT": f"{on('D1/TX')} U1.{legs[tx]}", "IN": f"{on('D0/RX')} U1.{legs[rx]}"})
        run = Simulation(doc, LOOKUP, window=0.5, programs={"A1": program("cards")})
        run.advance(0.2)
        return {f.code for f in run.findings}

    assert "serial-not-crossed" in codes("TX", "RX")
    assert "serial-not-crossed" not in codes("RX", "TX")


def _alone() -> Player:
    return Player(0, 1, 2, 3, [4, 5, 6, 7], 8, 9, 10, mute=True)


def _after(*told: bytes, wait: float = 0.05) -> tuple[Player, list[tuple[int, int]], float]:
    """The player with these messages sent to it one after another, and what it answered."""
    player = _alone()
    v = [5.0, 3.3, 3.3, 3.3, 3.3, 3.3, 3.3, 3.3, 0.0, 0.0, 0.0]
    levels: list[tuple[float, bool]] = []

    def go(until: float) -> None:
        while (due := player.state.until) <= until:
            v[9] = due
            player.state = player.next_state(v)
            levels.append((due, player.state.low))
        v[9] = until
        player.state = player.next_state(v)

    player.state = player.next_state(v)
    now = 0.6
    go(now)
    levels.clear()
    for message_ in told:
        for byte in message_:
            for bit in (0, *(byte >> k & 1 for k in range(8)), 1):
                v[1] = 3.3 * bit
                go(now)
                now += 1 / 9600
                go(now)
        now += wait
        go(now)
    return player, _heard(levels), now


def _heard(levels: list[tuple[float, bool]]) -> list[tuple[int, int]]:
    def low(at: float) -> bool:
        return next((down for when, down in reversed(levels) if when <= at), False)

    out, at, end = bytearray(), 0.0, levels[-1][0] if levels else 0.0
    while (start := next((t for t, down in levels if down and t >= at), None)) is not None:
        out.append(sum((not low(start + (k + 1.5) / 9600)) << k for k in range(8)))
        at = start + 9.5 / 9600
    assert at <= end + 0.01
    answers = [bytes(out[k:k + 10]) for k in range(0, len(out), 10)]
    assert all(each == message(each[3], each[5] << 8 | each[6]) for each in answers)
    return [(each[3], each[5] << 8 | each[6]) for each in answers]


@pytest.mark.parametrize(("told", "answers"), [
    ([message(0x43, 0)], [(0x43, 30)]),
    ([message(0x06, 12), message(0x04, 0), message(0x43, 0)], [(0x43, 13)]),
    ([message(0x48, 0)], [(0x48, 10)]),
    ([message(0x03, 11)], [(0x40, 5)]),
    ([message(0x0F, 0x0C01)], [(0x40, 6)]),
    ([message(0x0F, 0x0205), message(0x42, 0), message(0x4C, 0)], [(0x42, 0x201), (0x4C, 5)]),
    ([message(0x0E, 0), message(0x42, 0)], [(0x42, 0x200)]),
    ([message(0x03, 1), message(0x0E, 0), message(0x42, 0)], [(0x42, 0x202)]),
    ([message(0x02, 0), message(0x4C, 0)], [(0x4C, 10)]),
    ([message(0x0A, 0), message(0x03, 1), message(0x42, 0)], [(0x40, 2), (0x42, 0x1000)]),
    ([message(0x13, 1)], [(0x40, 7)]),
    ([message(0x03, 1, True)], [(0x41, 0)]),
    # Eight bytes with no check in them are a message too, and ten with a wrong one are not.
    ([b"\x7e\xff\x06\x43\x00\x00\x00\xef"], [(0x43, 30)]),
    ([b"\x7e\xff\x06\x43\x00\x00\x00\xfe\x00\xef"], [(0x40, 4)]),
])
def test_what_it_answers_is_the_datasheets(
    told: list[bytes], answers: list[tuple[int, int]]
) -> None:
    assert _after(*told)[1] == answers


def test_what_comes_after_a_track() -> None:
    def tracks(*told: bytes) -> list[int]:
        player, answers, _ = _after(*told, wait=4 * SECONDS + 1)
        return [n for command, n in answers if command == 0x3D] + [player.state.track]

    assert tracks(message(0x03, 2)) == [2, 2]
    assert tracks(message(0x08, 2)) == [2, 2, 2, 2, 2]
    assert tracks(message(0x11, 1)) == [1, 2, 3, 4, 5]
    assert tracks(message(0x18, 0)) == [1, 7, 5, 2, 3]


def test_an_advertisement_cuts_in_and_the_music_goes_on() -> None:
    player, _, now = _after(message(0x03, 2), message(0x13, 9), wait=1.0)
    assert (player.state.track, player.state.doing) == (9, "playing")
    v = [5.0, 3.3, 3.3, 3.3, 3.3, 3.3, 3.3, 3.3, 0.0, now + SECONDS, 0.0]
    player.state = player.next_state(v)
    assert (player.state.track, player.state.doing) == (2, "playing")
    assert player.state.ends - now - SECONDS < SECONDS - 1.0 + 0.1


def test_its_buttons_play_and_change_the_volume() -> None:
    player, _, now = _after()

    def hold(key: int, seconds: float) -> None:
        nonlocal now
        v = [5.0, 3.3, 3.3, 3.3, 3.3, 3.3, 3.3, 3.3, 0.0, now, 0.0]
        v[key] = 0.0
        player.state = player.next_state(v)
        now += seconds
        v[9] = now
        player.state = player.next_state(v)
        v[key] = 3.3
        player.state = player.next_state(v)

    hold(5, 0.2)
    assert player.state.track == 1
    hold(5, 0.2)
    assert player.state.track == 2
    hold(4, 0.2)
    assert player.state.track == 1
    hold(7, 0.2)
    assert player.state.track == 5
    hold(4, 1.5)
    assert (player.state.track, player.state.volume) == (5, 27)
    hold(4, 0.005)
    assert player.state.track == 5, "a bounce is no press"


def test_a_steady_voltage_on_a_speaker_is_no_sound() -> None:
    doc = circuit([part("BT1", "5V", "hdr-1x2"), part("J1", "4 ohm speaker", "hdr-1x2")],
                  VCC="BT1.1 J1.1", GND="BT1.2 J1.2")
    run = Simulation(doc, LOOKUP, window=0.5)
    run.advance(0.5)
    now = run.reading("J1")
    assert now.state == "silent" and now.amps == pytest.approx(1.25, rel=0.1)
    assert "speaker-steady" in {f.code for f in run.findings}
