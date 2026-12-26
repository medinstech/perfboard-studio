"""Names the builder typed or pasted, where they become part of a file or its name."""

from __future__ import annotations

import dataclasses
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from perfboard_studio import persist
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.schematic import build_schematic
from perfboard_studio.schematic_export import TitleBlock, _xml_text, drawing_to_svg
from perfboard_studio.ui import headless

BOARD = Path(__file__).parent.parent / "examples" / "atmega328-relay.perf"
ODD = "a\x01\x0b\x1b\ufffe<b>&"


def test_only_what_xml_cannot_hold_goes() -> None:
    kept = "\t\n\r 10k\u03a9 \u0131\u015f\u0131k \u65e5\u672c \U0001f4a1 <&>"
    assert _xml_text(kept) == kept
    assert _xml_text(ODD) == "a<b>&"
    assert _xml_text("\ud800") == ""


@pytest.mark.parametrize("paged", [False, True])
def test_the_sheet_opens_whatever_the_names_hold(paged: bool) -> None:
    doc = persist.parse_document_or_throw(BOARD.read_text(encoding="utf-8"))
    doc = dataclasses.replace(
        doc, components=tuple(dataclasses.replace(c, value=c.value + ODD) for c in doc.components)
    )
    drawing = build_schematic(doc, footprint_lookup())
    svg = (
        drawing_to_svg(drawing, title=ODD, page_size="A4", title_block=TitleBlock(title=ODD))
        if paged
        else drawing_to_svg(drawing, title=ODD)
    )
    assert "a<b>&" in " ".join(ET.fromstring(svg).itertext())


def test_a_part_with_a_slash_in_its_name_still_gets_its_pinout_card(tmp_path: Path) -> None:
    doc = persist.parse_document_or_throw(BOARD.read_text(encoding="utf-8"))
    doc = dataclasses.replace(
        doc, components=tuple(dataclasses.replace(c, ref=f"../{c.ref}/a") for c in doc.components)
    )
    app = QApplication.instance() or QApplication([])
    assert app is not None
    folder = tmp_path / "out"
    folder.mkdir()
    headless._write_pinouts(doc, footprint_lookup(), folder)
    assert "pinout-.._Q1_a.svg" in {path.name for path in folder.iterdir()}
    assert [path.name for path in tmp_path.iterdir()] == ["out"]
