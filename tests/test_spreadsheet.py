"""An exported CSV opens as columns in the spreadsheet of the computer it is on."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
from PySide6.QtCore import QLocale

from perfboard_studio.ui import spreadsheet

CUTS = 'net,cut_mm,awg,note\nN1,24.3,24,"cut, then strip"\nV+,-0.5,24,1.2.3; 4.7k\n'


def test_a_point_computer_gets_the_file_as_the_engine_wrote_it() -> None:
    assert spreadsheet.for_this_computer(CUTS, ".") == CUTS


def test_a_comma_computer_gets_semicolons_and_decimal_commas() -> None:
    said = spreadsheet.for_this_computer(CUTS, ",")
    assert list(csv.reader(said.splitlines(), delimiter=";")) == [
        ["net", "cut_mm", "awg", "note"],
        ["N1", "24,3", "24", "cut, then strip"],
        # Only a whole cell that is a number is one: a version or "4.7k" is a word.
        ["V+", "-0,5", "24", "1.2.3; 4.7k"],
    ]


@pytest.mark.parametrize(("locale", "separator"), [("tr_TR", ";"), ("en_US", ",")])
def test_the_file_asks_the_system_and_says_it_is_utf_8(
    locale: str, separator: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spreadsheet.QLocale, "system", staticmethod(lambda: QLocale(locale)))
    out = tmp_path / "bom.csv"
    spreadsheet.write_csv(out, "adet,değer\n1,Direnç\n")
    assert out.read_bytes() == f"adet{separator}değer\n1{separator}Direnç\n".encode("utf-8-sig")
