"""The resistor colour code: a value read as ohms, and the bands printed for it.

Arithmetic on a string, hanging off nothing, and read by both views, the build guide on
screen and the build guide as HTML -- which had a copy of its own, wrong in the same places.

A resistor is the commonest part on almost any board, and until this existed every one
of them was an anonymous beige blob in both views -- so "is the 10k in the right place"
could not be answered by looking, which is the one job the 3D view has.
The bands come from ``ComponentInstance.value``, which is already in the document, so
nothing new is stored and nothing can disagree with the netlist.

NEVER GUESS. A wrong band is worse than no band: someone would read it and fit the wrong
part. So the parser is strict and returns None on anything it does not fully understand
-- which is also what keeps a 100nF capacitor, a 2A fuse and an NE555 from being decoded
as resistances by accident.
"""

from __future__ import annotations

import math
import re

#: Digit colours, indexed by the digit. The multiplier band uses the same table.
_BAND_COLOURS: tuple[str, ...] = (
    "#141519",  # 0 black
    "#6b4423",  # 1 brown
    "#c62f2a",  # 2 red
    "#e2701f",  # 3 orange
    "#efc430",  # 4 yellow
    "#3c8f45",  # 5 green
    "#2062c4",  # 6 blue
    "#7a3fa3",  # 7 violet
    "#8f959d",  # 8 grey
    "#f2f4f8",  # 9 white
)
_BAND_GOLD = "#c9a227"
_BAND_SILVER = "#c6cad1"

#: Hex colour to English band name, single-sourced beside the band palette itself.
BAND_COLOUR_NAMES: dict[str, str] = {
    _BAND_COLOURS[0]: "Black",
    _BAND_COLOURS[1]: "Brown",
    _BAND_COLOURS[2]: "Red",
    _BAND_COLOURS[3]: "Orange",
    _BAND_COLOURS[4]: "Yellow",
    _BAND_COLOURS[5]: "Green",
    _BAND_COLOURS[6]: "Blue",
    _BAND_COLOURS[7]: "Violet",
    _BAND_COLOURS[8]: "Grey",
    _BAND_COLOURS[9]: "White",
    _BAND_GOLD: "Gold",
    _BAND_SILVER: "Silver",
}

#: `470`, `470R`, `4R7`, `10k`, `4k7`, `2.2k`, `1M`. The unit letter may stand in for the
#: decimal point, which is the whole reason this is not a float() call. Anything with a
#: letter outside this set -- `100nF`, `10uH`, `2A` -- fails to match and gets no bands.
_RESISTANCE_RE = re.compile(r"^(\d+)(?:[.,](\d+))?\s*([RKMG])?\s*(\d*)$", re.IGNORECASE)

#: `10,000`, `10 000` and `10.000`: a number in threes, which is how nobody writes ten ohms.
#: The simulation reads them so too (``simparts.quantity``).
_IN_THREES_RE = re.compile(r"^[1-9]\d{0,2}([ ,.\u00a0\u202f'])\d{3}(?:\1\d{3})*$")
#: What stands after the value on many a parts list: `1%`, `±5 %`, `1/4W`, `0.25 W`.
_RATING_RE = re.compile(r"\s+(?:±\s*)?(?:\d+(?:[.,]\d+)?\s*%|(?:\d+/\d+|\d+(?:[.,]\d+)?)\s*W)$", re.IGNORECASE)

_DECADE: dict[str, float] = {"R": 1.0, "K": 1e3, "M": 1e6, "G": 1e9}


def parse_resistance(value: str) -> float | None:
    """Ohms from a schematic value string, or None if it is not unambiguously a resistance.

    Lowercase ``m`` is read as MEGA rather than milli. That is the EDA convention every
    netlist this tool imports follows (`4m7` beside `4M7`), and a milliohm resistor is not
    a thing anyone fits to perfboard -- but it is the one deliberate ambiguity here, so it
    is written down rather than left to be discovered.
    """
    text = value.strip()
    while (without := _RATING_RE.sub("", text)) != text:
        text = without
    text = text.rstrip("ΩΩ")  # Greek capital omega, and the ohm sign.
    for suffix in ("ohms", "ohm"):
        if text.lower().endswith(suffix):
            text = text[: -len(suffix)].strip()
    text = text.strip()
    if _IN_THREES_RE.match(text):
        text = re.sub(r"\D", "", text)
    match = _RESISTANCE_RE.match(text)
    if match is None:
        return None
    whole, decimal, unit, trailing = match.groups()
    if decimal and trailing:
        return None  # `4.7k7` means nothing.
    if trailing and not unit:
        return None  # A bare `4 7` is not a value.
    mantissa = float(f"{whole}.{decimal or trailing or '0'}")
    ohms = mantissa * _DECADE[unit.upper()] if unit else mantissa
    return ohms if ohms > 0 else None


def resistance_bands(ohms: float) -> tuple[str, ...] | None:
    """The bands printed for a resistance: its digits, a multiplier and a tolerance.

    Two digits and gold for a value E24 has, the 5% part that series describes; three
    digits and brown, the 1% part's five bands, for a value that needs them. 4.75k used to
    be rounded to two and drawn as a 4.8k, and 499 as a 500 -- bands no resistor of that
    value has, on the picture a builder picks the part by. A fourth digit is None: no band
    beats a wrong band.

    The tolerance is last because it is the one at the far end that tells you which way to
    read the others.
    """
    if ohms <= 0 or not math.isfinite(ohms):
        return None
    exponent = math.floor(math.log10(ohms)) - 2
    digits = round(ohms / (10.0**exponent))
    if digits >= 1000:  # 999.6 rounds to 1000: carry it rather than emit a fourth digit.
        digits //= 10
        exponent += 1
    if not math.isclose(digits * 10.0**exponent, ohms, rel_tol=1e-6):
        return None
    tolerance = _BAND_COLOURS[1]
    if digits % 10 == 0:
        digits //= 10
        exponent += 1
        tolerance = _BAND_GOLD
    if exponent == -1:
        multiplier = _BAND_GOLD
    elif exponent == -2:
        multiplier = _BAND_SILVER
    elif 0 <= exponent < len(_BAND_COLOURS):
        multiplier = _BAND_COLOURS[exponent]
    else:
        return None  # Beyond what the code can print.
    return (*(_BAND_COLOURS[int(digit)] for digit in str(digits)), multiplier, tolerance)
