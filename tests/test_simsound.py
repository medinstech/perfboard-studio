"""The guitar the simulation plays, and what a circuit makes of it (src/perfboard_studio/simsound.py)."""

from __future__ import annotations

import io
import math
import wave
from collections.abc import Callable, Sequence

import pytest

from perfboard_studio.simsound import (
    OVER,
    PICKUP_V,
    RATE,
    SETTLE_S,
    _string,
    _thinned,
    guitar,
    loudest,
    loudness,
    play,
    wav,
)


class Circuit:
    """A circuit that gives ``law`` of what comes in, on ``rest`` volts, solved without a mistake."""

    def __init__(self, law: Callable[[float], float], rest: float = 0.0, lost: bool = False) -> None:
        self.law, self.rest, self.lost = law, rest, lost
        self.time = 5.0
        self.wave: Callable[[float], float] = lambda _t: 1.0
        self.steps: list[float] = []

    def advance(self, until: float, keep_going: Callable[[], bool] | None = None) -> bool:
        self.time = until
        return keep_going is None or keep_going()

    def play_wave(self, pin_id: str, wave: Callable[[float], float], longest_step: float) -> None:
        assert pin_id == "J2.1"
        self.wave = wave
        self.steps.append(longest_step)

    def sample(
        self, node: int, seconds: float, rate: float, keep_going: Callable[[], bool] | None = None
    ) -> list[float] | None:
        assert node == 3
        begun, out = self.time, []
        for k in range(1, round(seconds * rate) + 1):
            self.time = begun + k / rate
            out.append(self.rest + self.law(self.wave(self.time)))
            if self.lost or (keep_going is not None and not keep_going()):
                return None
        return out


def tone(hz: float, volts: float = 0.1, seconds: float = 0.2, rate: int = RATE) -> list[float]:
    return [volts * math.sin(2 * math.pi * hz * k / rate) for k in range(round(seconds * rate))]


def level(samples: Sequence[float], hz: float, rate: int = RATE) -> float:
    """How much of ``hz`` is in the middle half of it, as a sine's top."""
    part = samples[len(samples) // 4 : len(samples) * 3 // 4]
    a = sum(x * math.cos(2 * math.pi * hz * k / rate) for k, x in enumerate(part))
    b = sum(x * math.sin(2 * math.pi * hz * k / rate) for k, x in enumerate(part))
    return 2 * math.hypot(a, b) / len(part)


def test_the_guitar_is_the_same_every_time_and_as_loud_as_a_pickup() -> None:
    played = guitar()
    assert played == guitar() and len(played) == round(2.2 * RATE)
    assert loudest(played) == pytest.approx(PICKUP_V)
    # It rings on to the end, and stops there without a click.
    assert loudness(played[-6000:-3000]) > 0.01 and abs(played[-1]) < 0.002


@pytest.mark.parametrize("hz", [82.41, 123.47, 164.81, 329.63])
def test_a_string_is_in_tune_and_dies_away(hz: float) -> None:
    string = _string(hz, 2 * RATE, RATE, seed=1)
    window = string[4000:20384]
    near = {cents: level(window, hz * 2 ** (cents / 1200)) for cents in range(-60, 61, 5)}
    assert abs(max(near, key=lambda cents: near[cents])) <= 10
    early, late = loudness(string[2000:6000]), loudness(string[-4000:])
    assert late < early * 0.75


def test_a_wire_gives_back_what_goes_in_whatever_it_rests_on() -> None:
    circuit = Circuit(lambda v: v, rest=4.5)
    sound = tone(440.0)
    heard = play(circuit, "J2.1", 3, sound)
    assert heard is not None and len(heard) == len(sound)
    assert level(heard, 440.0) == pytest.approx(0.1, rel=0.01)
    assert abs(sum(heard) / len(heard)) < 1e-3 and loudest(heard) < 0.11
    # A quiet second first, then no step longer than the sound can hold.
    assert circuit.steps[-1] == pytest.approx(1 / (OVER * RATE))
    assert circuit.time == pytest.approx(5.0 + SETTLE_S + 0.2)


def test_what_a_clipping_circuit_makes_over_half_the_rate_does_not_whistle() -> None:
    """The third harmonic of 5 kHz is 15 kHz, which 22 050 samples a second would say as 7 050 Hz."""
    def clip(v: float) -> float:
        return max(-0.02, min(0.02, v))

    whistle = level([clip(x) for x in tone(5000.0)], RATE - 15_000.0)
    heard = play(Circuit(clip), "J2.1", 3, tone(5000.0))
    assert heard is not None and level(heard, 5000.0) > 0.018
    assert whistle > 0.004 and level(heard, RATE - 15_000.0) < whistle / 20


def test_thinning_keeps_the_low_and_drops_the_high() -> None:
    high_rate = 2 * RATE
    assert level(_thinned(tone(4000.0, rate=high_rate), 2), 4000.0) == pytest.approx(0.1, rel=0.01)
    assert loudness(_thinned(tone(13_000.0, rate=high_rate), 2)[100:-100]) < 1e-3
    assert _thinned([], 2) == [] and _thinned([1.0, 2.0], 1) == [1.0, 2.0]


def test_it_says_how_far_it_is_and_stops_when_told() -> None:
    told: list[float] = []

    def going(share: float) -> bool:
        told.append(share)
        return share < 0.95

    assert play(Circuit(lambda v: v), "J2.1", 3, tone(440.0), keep_going=going) is None
    assert told == sorted(told) and told[0] >= 0.0 and 0.95 <= told[-1] <= 1.0
    assert play(Circuit(lambda v: v), "J2.1", 3, tone(440.0), keep_going=lambda _share: False) is None
    assert play(Circuit(lambda v: v, lost=True), "J2.1", 3, tone(440.0)) is None


def test_two_sounds_keep_their_loudness_in_their_files() -> None:
    quiet, loud = tone(440.0, 0.1), tone(440.0, 1.0)
    top = loudest(quiet, loud)

    def highest(data: bytes) -> int:
        with wave.open(io.BytesIO(data)) as file:
            assert (file.getnchannels(), file.getsampwidth(), file.getframerate()) == (1, 2, RATE)
            assert file.getnframes() == len(quiet)
            frames = file.readframes(file.getnframes())
        return max(abs(int.from_bytes(frames[k : k + 2], "little", signed=True)) for k in range(0, len(frames), 2))

    assert highest(wav(loud, top)) == pytest.approx(0.9 * 32767, rel=0.01)
    assert highest(wav(loud, top)) == pytest.approx(10 * highest(wav(quiet, top)), rel=0.01)
    assert highest(wav([0.0] * len(quiet), 0.0)) == 0
