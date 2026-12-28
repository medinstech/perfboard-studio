"""What a circuit does to a guitar, as sound: the strings are plucked, the circuit is run on
them, and what comes out of its jack is a list of samples somebody can listen to.

The guitar is made here and is nobody's recording: a string is a delay line that hears itself
again a little duller each time round (Karplus and Strong, 1983), and what is played is three
notes and the chord they lead to, since a clipping circuit does to a chord what it does not to a
note. It is as loud as a pickup gives when it is played hard.

No clock, no file and no device: :func:`wav` gives bytes, and who called writes or plays them.
"""

from __future__ import annotations

import io
import math
import random
import struct
import wave
from collections.abc import Callable, Sequence
from typing import Protocol

#: Samples a second. A guitar amplifier's loudspeaker gives nothing over 5 kHz.
RATE = 22_050
#: The circuit is asked this many times for each sample: clipping makes harmonics over half the
#: rate, and kept they would fold back as a whistle that is in no pedal.
OVER = 2
#: What a pickup gives when the strings are hit hard, in volts.
PICKUP_V = 0.2
#: How long the circuit is left alone first, for its capacitors to fill, in seconds.
SETTLE_S = 1.0

#: What is played: when each note begins and when a hand stops it, in seconds, and its pitches.
_PHRASE: tuple[tuple[float, float, tuple[float, ...]], ...] = (
    (0.00, 0.28, (82.41,)),
    (0.28, 0.56, (98.00,)),
    (0.56, 0.84, (110.00,)),
    (0.84, 2.20, (82.41, 123.47, 164.81)),
)
#: Between two strings of a chord, in seconds: the pick's way across them.
_STRUM_S = 0.012
#: A stopped string is quiet after this long, in seconds, and the end fades for as long.
_STOP_S = 0.012

type Wave = Callable[[float], float]


class Played(Protocol):
    """What is asked of a ``simulation.Simulation``."""

    @property
    def time(self) -> float: ...

    def advance(self, until: float, keep_going: Callable[[], bool] | None = None) -> bool: ...

    def play_wave(self, pin_id: str, wave: Wave, longest_step: float) -> None: ...

    def sample(
        self, node: int, seconds: float, rate: float, keep_going: Callable[[], bool] | None = None
    ) -> list[float] | None: ...


def _string(hz: float, count: int, rate: int, seed: int) -> list[float]:
    """One plucked string. The delay is a whole number of samples and a part of one, or the high
    strings would be out of tune: at 22 kHz a sample is a fifth of a semitone of E4."""
    period = rate / hz - 0.5  # The averaging below is half a sample of delay itself.
    whole = int(period)
    part = period - whole
    noise = random.Random(seed)
    line = [noise.uniform(-1.0, 1.0) for _ in range(whole + 2)]
    for _ in range(8):  # A pick is round and a pickup dull: not all of the noise gets into the string.
        line = [(line[k] + line[k - 1]) / 2 for k in range(len(line))]
    middle = sum(line) / len(line)
    out = [x - middle for x in line]
    kept = 0.5 * 0.001 ** (1 / (hz * 10.0))  # A thousandth is left after ten seconds.
    near, between, far = kept * (1 - part), kept, kept * part
    for k in range(len(out), count):
        out.append(near * out[k - whole] + between * out[k - whole - 1] + far * out[k - whole - 2])
    return out[:count]


def guitar(rate: int = RATE, volts: float = PICKUP_V) -> tuple[float, ...]:
    """The phrase as the guitar's jack gives it, ``volts`` at its highest."""
    out = [0.0] * round(_PHRASE[-1][1] * rate)
    fade = max(1, round(_STOP_S * rate))
    for number, (begins, ends, pitches) in enumerate(_PHRASE):
        for place, hz in enumerate(pitches):
            first = round((begins + place * _STRUM_S) * rate)
            count = min(round(ends * rate), len(out)) - first
            for k, x in enumerate(_string(hz, count, rate, seed=10 * number + place)):
                out[first + k] += x * min(1.0, (count - k) / fade)
    top = max(abs(x) for x in out)
    return tuple(volts * x / top for x in out)


def _read(samples: Sequence[float], rate: float, begins: float) -> Wave:
    """``samples`` as a voltage at any moment, straight from one to the next, and none outside them."""
    last = len(samples) - 1

    def at(t: float) -> float:
        place = (t - begins) * rate
        if not 0.0 <= place < last:
            return 0.0
        k = int(place)
        return samples[k] + (samples[k + 1] - samples[k]) * (place - k)

    return at


def _low_pass(over: int, reach: int = 16) -> list[float]:
    """The taps that keep what ``1/over`` of the samples can carry: a windowed sinc."""
    cut = 0.9 / over
    taps = []
    for k in range(-reach * over + 1, reach * over):
        x = math.pi * cut * k
        window = 0.5 + 0.5 * math.cos(math.pi * k / (reach * over))
        taps.append((math.sin(x) / x if k else 1.0) * window)
    total = sum(taps)
    return [tap / total for tap in taps]


def _thinned(samples: Sequence[float], over: int) -> list[float]:
    """One of every ``over`` samples, without what so few cannot carry."""
    if over == 1:
        return list(samples)
    taps = _low_pass(over)
    half = len(taps) // 2
    padded = [samples[0]] * half + list(samples) + [samples[-1]] * half if samples else []
    return [
        sum(tap * x for tap, x in zip(taps, padded[k : k + len(taps)], strict=True))
        for k in range(0, len(samples), over)
    ]


def play(
    simulation: Played,
    pin_id: str,
    node: int,
    samples: Sequence[float],
    rate: int = RATE,
    keep_going: Callable[[float], bool] | None = None,
) -> list[float] | None:
    """What is on ``node`` while ``samples`` come in at the drive pin ``pin_id``, as many again and
    around zero, which is how a loudspeaker hears it. None when it was stopped, or when the
    circuit could not be solved.

    ``simulation`` is one made for this, with its switches and knobs as they are to be heard: it
    is left where the sound ends. ``keep_going`` is told the share that is done, from 0 to 1.
    """
    length = len(samples) / rate
    begun = simulation.time

    def on() -> bool:
        return keep_going is None or keep_going(min(1.0, (simulation.time - begun) / (SETTLE_S + length)))

    simulation.play_wave(pin_id, lambda _t: 0.0, SETTLE_S / 100)
    if not simulation.advance(begun + SETTLE_S, on):
        return None
    simulation.play_wave(pin_id, _read(samples, rate, simulation.time), 1 / (rate * OVER))
    heard = simulation.sample(node, length, rate * OVER, on)
    if heard is None:
        return None
    middle = sum(heard) / len(heard) if heard else 0.0
    return [x - middle for x in _thinned(heard, OVER)][: len(samples)]


def loudest(*sounds: Sequence[float]) -> float:
    """The highest any of them goes, in volts."""
    return max((abs(x) for sound in sounds for x in sound), default=0.0)


def loudness(samples: Sequence[float]) -> float:
    """How loud it is on the whole, in volts: the root of its mean square."""
    return math.sqrt(sum(x * x for x in samples) / len(samples)) if samples else 0.0


def wav(samples: Sequence[float], top: float, rate: int = RATE) -> bytes:
    """A mono 16-bit WAV file in which ``top`` volts are a little under as loud as it can be: the
    same ``top`` for two sounds keeps one as much louder than the other as it is."""
    scale = 0.9 * 32767 / top if top > 0 else 0.0
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(b"".join(
            struct.pack("<h", max(-32768, min(32767, round(x * scale)))) for x in samples))
    return out.getvalue()
