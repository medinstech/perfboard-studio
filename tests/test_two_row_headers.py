"""Two-row headers are numbered as the parts are made.

``hdr-2xN``, ``hdr-2xN-ra`` and ``idc-2xN`` had pin 2 on the wrong side of pin 1: the mirror image
of the real header, which no turning mends. A ribbon cable, a programmer or a module plugged onto
one had its odd and even pins swapped. The ``-std`` ids are the parts as made; the old ones build
what they always built, because a board saved with them has its wires in those holes.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import pytest

from perfboard_studio.catalog import catalog_part
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    DEFAULT_BOARD,
    UpdateComponentPayload,
    create_document_id_generator,
    create_standard_registry,
)
from perfboard_studio.drc import run_drc
from perfboard_studio.footprints import (
    footprint_lookup,
    get_footprint,
    offered_footprints,
    replacement_moves_pins,
    standard_footprints,
)
from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.lvs import run_lvs
from perfboard_studio.model import (
        ComponentInstance,
    DocumentMeta,
    Footprint,
    HoleCoord,
    Net,
    NetNode,
    PerfDocument,
    WireConductor,
)

KICAD = Path("C:/Program Files/KiCad/10.0/share/kicad/footprints")
LOOKUP = footprint_lookup()


def _footprint(id_: str) -> Footprint:
    found = get_footprint(id_)
    assert found is not None, id_
    return found


def _cells(id_: str) -> dict[str, tuple[int, int]]:
    return {pin.number: (pin.d_col, pin.d_row) for pin in _footprint(id_).pins}


def _turns(cells: dict[str, tuple[int, int]]) -> list[dict[str, tuple[int, int]]]:
    """The pins as they lie after each quarter turn: turning is all a builder can do to a part."""
    spun = [cells]
    for _ in range(3):
        spun.append({number: (-row, col) for number, (col, row) in spun[-1].items()})
    return spun


def _drawn(rows: tuple[tuple[str, ...], ...]) -> dict[str, tuple[int, int]]:
    """A drawing seen from above, pin 1 its first entry."""
    return {name: (col, row) for row, line in enumerate(rows) for col, name in enumerate(line)}


# Microchip AVR042 (Atmel-2521), figure 4-1, "Connections for 6/10 Pin ISP Headers", from above:
# 1 MISO | 2 VTG, then SCK | MOSI, then RST | GND.
ISP_6 = _drawn((("1", "2"), ("3", "4"), ("5", "6")))


@pytest.mark.parametrize("id_", ["hdr-2x3-std", "idc-2x3-std", "hdr-2x3-ra-std"])
def test_the_isp_header_is_microchips(id_: str) -> None:
    assert ISP_6 in _turns(_cells(id_))


@pytest.mark.parametrize("id_", ["hdr-2x3", "idc-2x3", "hdr-2x3-ra"])
def test_no_turning_makes_the_old_one_microchips(id_: str) -> None:
    assert ISP_6 not in _turns(_cells(id_))


@pytest.mark.skipif(not KICAD.is_dir(), reason="KiCad's own library is not on this machine")
@pytest.mark.parametrize(("id_", "kicad"), [
    ("hdr-2x5-std", "Connector_PinHeader_2.54mm.pretty/PinHeader_2x05_P2.54mm_Vertical"),
    ("hdr-2x5-ra-std", "Connector_PinHeader_2.54mm.pretty/PinHeader_2x05_P2.54mm_Horizontal"),
    ("idc-2x5-std", "Connector_IDC.pretty/IDC-Header_2x05_P2.54mm_Vertical"),
    ("skt-2x5", "Connector_PinSocket_2.54mm.pretty/PinSocket_2x05_P2.54mm_Vertical"),
    ("skt-2x5-ra", "Connector_PinSocket_2.54mm.pretty/PinSocket_2x05_P2.54mm_Horizontal"),
])
def test_the_pins_are_where_kicads_are(id_: str, kicad: str) -> None:
    text = (KICAD / f"{kicad}.kicad_mod").read_text(encoding="utf-8")
    pads = {
        number: (round(float(x) / 2.54), round(float(y) / 2.54))
        for number, x, y in re.findall(r'\(pad "(\d+)" thru_hole \w+\s*\(at ([-\d.]+) ([-\d.]+)', text)
    }
    assert len(pads) == 10
    assert pads in _turns(_cells(id_))


@pytest.mark.parametrize("stem", ["hdr-2x{n}{std}", "hdr-2x{n}-ra{std}", "idc-2x{n}{std}"])
def test_only_the_numbering_differs(stem: str) -> None:
    old, new = (_footprint(stem.format(n=5, std=std)) for std in ("", "-std"))
    assert (old.name, old.body, old.body_height) == (new.name, new.body, new.body_height)
    assert {(p.d_col - 4, p.d_row) for p in old.pins} == {(p.d_col, p.d_row) for p in new.pins}
    assert all(
        math.isclose(a.x - 4 * 2.54, b.x, abs_tol=1e-9) and math.isclose(a.y, b.y)
        for a, b in zip(old.body_outline, new.body_outline, strict=True)
    )


def test_a_new_part_is_given_the_real_one() -> None:
    offered = offered_footprints()
    assert "hdr-2x5-std" in offered and "hdr-2x5" not in offered
    # A 2x1 is two pins: turned round, it is its own mirror image.
    assert "hdr-2x1" in offered and not replacement_moves_pins("hdr-2x1")
    assert len(offered) == len(standard_footprints())
    part = catalog_part("ky-051-level-shifter")
    assert part is not None and part.footprint_id == "hdr-2x6-std"


def _wired(rotation: Any, mirrored: bool) -> PerfDocument:
    """A 2x3 header with a wire from pin 1 to a resistor's end."""
    header = ComponentInstance(
        id="j", ref="J1", value="", footprint_id="hdr-2x3", anchor=HoleCoord(12, 8),
        rotation=rotation, mirrored=mirrored,
    )
    resistor = ComponentInstance(id="r", ref="R1", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(12, 15))
    return PerfDocument(
        meta=DocumentMeta(name="isp", created="", modified=""),
        board=DEFAULT_BOARD,
        components=(header, resistor),
        nets=(Net(id="n", name="MISO", nodes=(NetNode("J1", "1"), NetNode("R1", "1"))),),
        conductors=(WireConductor(id="w", net_id="n", path=(HoleCoord(12, 8), HoleCoord(12, 15))),),
    )


def _holes(doc: PerfDocument) -> set[HoleCoord]:
    header = doc.components[0]
    return {hole for _pin, hole in all_pin_holes(header, _footprint(header.footprint_id))}


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("mirrored", [False, True])
def test_the_current_package_stands_in_the_same_holes_and_its_wires_are_wrong(rotation: Any, mirrored: bool) -> None:
    """Pins go by number, so a wire that ended at pin 1 ends at another pin's hole. DRC says to draw
    the wires again before the package is changed, and LVS that they are wrong after it."""
    doc = _wired(rotation, mirrored)
    (said,) = [v.message for v in run_drc(doc, LOOKUP) if v.rule == "superseded-footprint"]
    assert "odd and even pins swapped" in said and "draw its wires again" in said and "hdr-2x3-std" in said
    before = run_lvs(doc, LOOKUP)
    assert before.summary.opens == 0

    bus = CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))
    assert bus.dispatch("component.update", UpdateComponentPayload(id="j", footprint_id="hdr-2x3-std")).ok
    assert _holes(bus.document) == _holes(doc)
    assert run_lvs(bus.document, LOOKUP).summary.opens == 1
    assert not [v for v in run_drc(bus.document, LOOKUP) if v.rule == "superseded-footprint"]
    bus.undo()
    assert bus.document == doc
