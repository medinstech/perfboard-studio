"""How a part's value is written where it is shown: as somebody typed it, or in the letter code
printed on a schematic, where the unit's letter stands for the decimal point -- 4K7, 0R22, 2n2.

For showing alone. The document, the netlists and what an agent reads keep the value as it was
typed. A value is only rewritten where what comes out reads back as the same number, and anything
else on it -- "50V", "1%" -- stays; what is not plainly one resistance or one capacitance is shown
as it is.
"""

from __future__ import annotations

import math
import re
from typing import Literal

from .model import Footprint, PartSymbol
from .simparts import Quantity, quantity

type ValueStyle = Literal["as-written", "letter"]
VALUE_STYLES: tuple[ValueStyle, ...] = ("as-written", "letter")

#: "electrolytic" apart from "capacitor" because three digits on a ceramic are its printed code,
#: and on a can are microfarads somebody left the unit off.
type ValueKind = Literal["resistor", "capacitor", "electrolytic", "other"]

#: A number and its unit at the front of a value. In threes first: "10 000" is not ten.
_UNIT = r"(?:\s*(?:[ΩΩ]|ohms?\b|[RF]\b))?"
_HEADS = (
    re.compile(r"[1-9]\d{0,2}(?:([ ,.])\d{3}(?:\1\d{3})*)(?![\d.,])(?:\s*[KMG](?![A-Z]))?" + _UNIT, re.IGNORECASE),
    re.compile(r"(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:\s*(?:meg|[pnuµμmkgr])\d*)?" + _UNIT, re.IGNORECASE),
)
#: What may follow and is not a second value: "1%", "±5 %", "1/4W", "50 V", "1kV", "X7R", "NP0",
#: "Y2", "X1/Y2", "seramik".
_RATING = re.compile(
    r"±?\s*\d+(?:[.,]\d+)?\s*%|\d+/\d+\s*W\b|\d+(?:[.,]\d+)?\s*(?:W|k?V(?:DC|AC)?|A|mm|°?C)\b|"
    r"[XYZC]\d[A-Z]\b|\bNP0\b|\b(?:[XY][123]){1,2}\b|[^\W\d_]{2,}",
    re.IGNORECASE)
#: 1N4148, 1N60, 4N35: a semiconductor's number, and not 1.4148 nF. A capacitance has one digit
#: there, and the few with more are left as they were typed, which is no harm.
_A_NAME = re.compile(r"\dN\d{2}", re.IGNORECASE)
#: 104K, 223J, 104M: a printed code or a number of picofarads, and the letter is its tolerance.
_WITH_TOLERANCE = re.compile(r"\d+\s?[BCDFGJKMZ](?![A-Z\d])", re.IGNORECASE)
_NOT_A_RESISTANCE = re.compile(r"ntc|ptc|ldr|varist|\bmov\b", re.IGNORECASE)


def value_kind(value: str, footprint: Footprint | None, symbol: PartSymbol | None = None) -> ValueKind:
    """What the value on a part is a value of, by its package and by what the design draws it as."""
    if symbol not in (None, "potentiometer") or footprint is None:
        return "other"
    archetype = footprint.body.archetype
    if archetype == "radial-electrolytic":
        return "electrolytic"
    if archetype in ("disc-ceramic", "box-film"):
        return "capacitor"
    if archetype in ("axial-cylinder", "axial-upright"):
        if footprint.id.startswith("d-") or _A_NAME.match(value.strip()):
            return "other"
        # What reads as both is ohms: 1M here is a megohm.
        if quantity(value, "farads") is not None and quantity(value, "ohms") is None:
            return "capacitor"
        return "other" if _NOT_A_RESISTANCE.search(value) else "resistor"
    return "resistor" if archetype == "potentiometer" or symbol == "potentiometer" else "other"


def shown(value: str, kind: ValueKind, style: ValueStyle) -> str:
    """``value`` as ``style`` writes it."""
    if style == "as-written" or kind == "other" or (kind == "electrolytic" and value.strip().isdecimal()):
        return value
    what: Quantity = "ohms" if kind == "resistor" else "farads"
    text = value.strip()
    if _A_NAME.match(text) or (what == "farads" and _WITH_TOLERANCE.match(text)):
        return value
    number = quantity(text, what)
    if number is None:
        return value
    for pattern in _HEADS:
        head = pattern.match(text)
        if head is None or quantity(head[0], what) != number:
            continue
        rest = text[head.end():]
        if rest and (rest[0] not in " ,/;(" or re.search(r"\w", _RATING.sub("", rest))):
            return value
        letters = _letters(number, what)
        # Held to what it was: a number the code cannot write exactly is left alone.
        again = quantity(letters, what)
        if again is None or not math.isclose(again, number, rel_tol=1e-9, abs_tol=0.0 if number else 1e-12):
            return value
        return letters + rest
    return value


def _letters(number: float, what: Quantity) -> str:
    scales = (("G", 1e9), ("M", 1e6), ("K", 1e3), ("R", 1.0)) if what == "ohms" else (
        ("u", 1e-6), ("n", 1e-9), ("p", 1e-12))
    # The last one takes what is under it: 0R22, 0p5.
    letter, scale = next((entry for entry in scales if number >= entry[1] * (1 - 1e-9)), scales[-1])
    whole, _, part = f"{number / scale:.9f}".rstrip("0").partition(".")
    return f"{whole}{letter}{part}"


__all__ = ["VALUE_STYLES", "ValueKind", "ValueStyle", "shown", "value_kind"]
