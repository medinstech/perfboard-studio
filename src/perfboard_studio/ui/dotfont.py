"""The letters of a character display, five dots by seven: each is five columns from the left,
its lowest bit the top dot."""

from __future__ import annotations

_FROM_SPACE = (
    "0000000000" "00005F0000" "0007000700" "147F147F14" "242A7F2A12" "2313086462" "3649552250"
    "0005030000" "001C224100" "0041221C00" "14083E0814" "08083E0808" "0050300000" "0808080808"
    "0060600000" "2010080402" "3E5149453E" "00427F4000" "4261514946" "2141454B31" "1814127F10"
    "2745454539" "3C4A494930" "0171090503" "3649494936" "064949291E" "0036360000" "0056360000"
    "0814224100" "1414141414" "0041221408" "0201510906" "324979413E" "7E1111117E" "7F49494936"
    "3E41414122" "7F4141221C" "7F49494941" "7F09090901" "3E4149497A" "7F0808087F" "00417F4100"
    "2040413F01" "7F08142241" "7F40404040" "7F020C027F" "7F0408107F" "3E4141413E" "7F09090906"
    "3E4151215E" "7F09192946" "4649494931" "01017F0101" "3F4040403F" "1F2040201F" "3F4038403F"
    "6314081463" "0708700807" "6151494543" "007F414100" "15167C1615" "0041417F00" "0402010204"
    "4040404040" "0001020400" "2054545478" "7F48444438" "3844444420" "384444487F" "3854545418"
    "087E090102" "0C5252523E" "7F08040478" "00447D4000" "2040443D00" "7F10284400" "00417F4000"
    "7C04180478" "7C08040478" "3844444438" "7C14141408" "081414187C" "7C08040408" "4854545420"
    "043F444020" "3C4040207C" "1C2040201C" "3C4030403C" "4428102844" "0C5050503C" "4464544C44"
    "0008364100" "00007F0000" "0041360800" "08082A1C08" "081C2A0808"
)
_REST = {0xA0: "0000000000", 0xDF: "0705070000", 0xFF: "FFFFFFFFFF"}


def dots(code: int, drawn: bytes) -> frozenset[tuple[int, int]] | None:
    """The dots (column, row) that make a character, ``drawn`` being the program's own eight;
    None for one of the ROM's that is not in here."""
    if code < 16:
        rows = drawn[(code & 7) * 8 : (code & 7) * 8 + 8]
        return frozenset(
            (x, y) for y, row in enumerate(rows) for x in range(5) if row >> (4 - x) & 1
        )
    at = (code - 0x20) * 10
    text = _FROM_SPACE[at : at + 10] if 0x20 <= code < 0x80 else _REST.get(code)
    if text is None:
        return None
    columns = bytes.fromhex(text)
    return frozenset((x, y) for x, column in enumerate(columns) for y in range(8) if column >> y & 1)


__all__ = ["dots"]
