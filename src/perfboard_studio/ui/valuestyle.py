"""How this window writes a part's value where it SHOWS one: as typed, or 4K7 (``valueform``).

One choice for the whole program, as the theme and the language are, because a value is said in
a dozen places -- the board, the sheet, the lists, the guide, a tooltip -- and a builder
matching the sheet against the parts list needs one spelling. A field that edits a value shows
it as it was typed, and so do the file, the undo list and every netlist.
"""

from __future__ import annotations

import re
from dataclasses import replace

from ..connectivity import FootprintLookup
from ..model import Footprint, PartSymbol, PerfDocument
from ..valueform import VALUE_STYLES, ValueStyle, shown, value_kind

_style: ValueStyle = "as-written"


def value_style() -> ValueStyle:
    return _style


def set_value_style(style: str) -> ValueStyle:
    """Write values so from now on; a word that names no style is as typed."""
    global _style
    _style = next((known for known in VALUE_STYLES if known == style), "as-written")
    return _style


def said(value: str, footprint: Footprint | None, symbol: PartSymbol | None = None) -> str:
    """``value`` as this window writes it."""
    if _style == "as-written":
        return value
    return shown(value, value_kind(value, footprint, symbol), _style)


def as_shown(document: PerfDocument, lookup: FootprintLookup) -> PerfDocument:
    """``document`` with every value written as this window writes one, to draw a sheet from
    and for nothing else. The very same document where values are shown as typed."""
    if _style == "as-written":
        return document
    return replace(
        document,
        components=tuple(
            replace(c, value=said(c.value, lookup(c.footprint_id), c.symbol))
            for c in document.components
        ),
        parts=tuple(
            replace(p, value=said(p.value, lookup(p.footprint_id), p.symbol))
            for p in document.parts
        ),
        boards=tuple(
            replace(board, components=tuple(
                replace(c, value=said(c.value, lookup(c.footprint_id), c.symbol))
                for c in board.components
            ))
            for board in document.boards
        ),
    )


__all__ = ["as_shown", "said", "set_value_style", "value_style"]


_LETTER_CODE = re.compile(r"^(\d+)([RKMpnum])(\d+)(?!\w)")


def spellings(value: str, footprint: Footprint | None, symbol: PartSymbol | None = None) -> str:
    """Every way a value may be looked for: as typed, as 4K7 and as 4.7k, whichever of them the
    window happens to be showing. Whoever typed 4.7k looks for 4.7k."""
    letters = shown(value, value_kind(value, footprint, symbol), "letter")
    pointed = _LETTER_CODE.sub(lambda m: f"{m[1]}.{m[3]}{m[2]}", letters)
    return " ".join(dict.fromkeys((value, letters, pointed)))
