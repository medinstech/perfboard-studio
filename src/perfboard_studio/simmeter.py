"""An LM3914: how high a voltage is, as ten LEDs in a row, with no program.

Its insides are smooth rather than on and off, as the chip's are: an LED fades in over a few thousandths
of the scale, so a slow signal gives no jumps to look for. A reference holds 1.28 V between REFOUT and
REFADJ, what is drawn from it sets the current of every LED, and a string of resistors from RLO to RHI
says at which voltage each one comes on. The numbers are the typical ones of TI's sheet.

Hangs off ``simparts`` and ``simsolver``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterator, Sequence

from .simparts import Alarm, PartModel, PartView, Reading, Unmodelled, Volts, node_of, supply_alarms
from .simsolver import Behaviour, Element, Resistor

#: How much of one LED's step it takes to fade in: a millivolt or so of the 125 a step is on 1.25 V.
_FADE = 0.01
#: From the supply down to where the reference, and the buffer on SIG, stop following.
_HEADROOM = 1.4


def _over(x: float) -> float:
    """0 well under zero and 1 well over."""
    return 0.5 + 0.5 * math.tanh(max(min(x, 40.0), -40.0))


def _above(x: float, width: float) -> float:
    """0 well under zero and x well above, with a bend ``width`` wide."""
    z = x / width
    return x if z > 40 else width * math.log1p(math.exp(z)) if z > -200 else 0.0


def _awake(volts: float) -> float:
    return _over((volts - 2.6) * 8)


def bar_driver(part: PartView) -> PartModel | Unmodelled | None:
    """The model of an LM3914, or None for anything else. The LM3915 and LM3916 go in other steps."""
    if re.match(r"LM3914(?!\d)", part.text) is None:
        return None
    names = ("V+", "V-", "RLO", "RHI", "SIG", "REFOUT", "REFADJ", "MODE", *(f"LED{k}" for k in range(1, 11)))
    nodes = [node for name in names if (node := node_of(part, name)) is not None]
    if len(nodes) < len(names):
        return Unmodelled("pins-unnamed")
    plus, minus, low, high, signal, reference, adjust, mode, *lamps = nodes
    #: The amps from REFOUT, in volts per milliamp; how many steps up SIG is; and 1 for a bar.
    drawn, level, bar = part.inner(), part.inner(), part.inner()

    def held(at: Volts) -> Sequence[float]:
        up, down, out, adj, amps = at
        wanted = 1.28 - _above(1.28 - (up - _HEADROOM + 0.4 - adj), 0.01)
        given = 15e-3 * math.tanh(_above(wanted - (out - adj), 1e-3) * 2.0 / 15e-3) * _awake(up - down)
        # What it gives is told to the LEDs, and costs the supply four times itself again.
        idle = (2.2e-3 + 4 * given) * _awake(up - down)
        return (given + idle, 75e-6 * _awake(up - down) - idle, -given, -75e-6 * _awake(up - down), amps - given * 1e3)

    def measured(at: Volts) -> Sequence[float]:
        up, bottom, top, sig, steps = at
        seen = sig - _above(sig - (up - _HEADROOM), 0.01)
        span = max(top - bottom, 0.05)
        return (0.0, 0.0, 0.0, 0.0, steps - max(min(10 * (seen - bottom) / span, 20.0), -10.0))

    def chosen(at: Volts) -> Sequence[float]:
        # Left open it stands under the supply, which makes a dot; on the supply it makes a bar.
        up, picked, says = at
        return ((up - 0.4 - picked) / 2e4, (picked - up + 0.4) / 2e4, says - _over((picked - up + 0.1) * 100))

    def lit(k: int) -> Callable[[Volts], Sequence[float]]:
        """The ``k``-th LED's transistor: ten times the reference's current while there is the
        voltage for it, and what is left of that under half a volt."""

        def law(at: Volts) -> Sequence[float]:
            led, down, amps, steps, as_bar = at[:5]
            on = _over((steps - k) / _FADE)
            if k < 10:
                # A dot hands over to the next one, so that it is never dark in between.
                on -= _over((steps - k - 1) / _FADE) * (1 - as_bar)
            else:
                # The next chip's first LED on MODE puts this one out.
                on *= 1 - _over((min(at[5], at[6]) - 0.6 - at[7]) * 20) * (1 - as_bar)
            most = 1e-2 * max(amps, 0.0)
            wanted = most * on
            if k == 1:
                # What tells the chip below, in a chain of them, that one of these is lit.
                wanted += 1.5e-4 * _over((steps - 2) / _FADE) * (1 - as_bar)
            if wanted < 1e-9 or led <= down:
                return (0.0,) * len(at)
            x = (led - down) * 0.019 / wanted
            taken = wanted * x / (1 + x**4) ** 0.25 if x < 100 else wanted
            return (taken, -taken, *(0.0,) * (len(at) - 2))

        return law

    leds: list[Element] = [
        Behaviour((node, minus, drawn, level, bar, *((lamps[8], plus, mode) if k == 10 else ())), lit(k))
        for k, node in enumerate(lamps, 1)
    ]
    source = Behaviour((plus, minus, reference, adjust, drawn), held)
    elements: list[Element] = [
        source, Behaviour((plus, low, high, signal, level), measured), Behaviour((plus, mode, bar), chosen),
        Resistor(high, low, 12e3), Resistor(signal, minus, 1e8), *leds,
    ]

    def read(v: Volts) -> Reading:
        if v[plus] - v[minus] < 2.5:
            return Reading(None, None, "unpowered")
        return Reading(v[signal] - v[minus], sum(led.currents(v)[0] for led in leds), "")

    def alarms(v: Volts, _watts: float) -> Iterator[Alarm]:
        yield from supply_alarms(v[plus] - v[minus], True, 25.0)
        if (amps := -source.currents(v)[2]) > 0.0101:
            yield "over-current", {"amps": amps, "limit": 0.01}

    pins = {name: number for number, name in part.names.items()}
    return PartModel(
        "logic", elements, read, max_watts=1.3, alarms=alarms, power=(plus, minus),
        needs=(reference, minus),  # What it draws from there is what the LEDs' current is set by.
        inputs=[(pins[name], part.nodes[pins[name]]) for name in ("SIG", "RHI", "RLO")],
    )


__all__ = ["bar_driver"]
