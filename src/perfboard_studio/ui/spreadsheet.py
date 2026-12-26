"""A CSV as the spreadsheet on this computer reads one.

Excel takes the columns apart at the system's list separator and reads the system's decimal
mark. Where that mark is a comma (Turkish, German, French...) the separator is a semicolon,
so a file with commas between its columns opened as one column, "5.1" became the fifth of
January, and without the mark that says UTF-8 every ü was two other letters. The engine's
CSV stays what it is, for MCP, ``--headless`` and the goldens; the file a person exports is
said in their computer's own terms.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from PySide6.QtCore import QLocale

_DECIMAL = re.compile(r"-?\d+\.\d+")


def for_this_computer(text: str, decimal: str | None = None) -> str:
    """``text``, a CSV with commas and points, with the separator and the decimal mark of
    ``decimal`` -- the system's own when it is not named."""
    mark = QLocale.system().decimalPoint() if decimal is None else decimal
    if mark != ",":
        return text
    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    for row in csv.reader(io.StringIO(text, newline="")):
        writer.writerow([c.replace(".", ",") if _DECIMAL.fullmatch(c) else c for c in row])
    return out.getvalue()


def write_csv(path: Path, text: str) -> None:
    """Write a CSV for a spreadsheet to open. Raises ``OSError`` as any write does."""
    path.write_text(for_this_computer(text), encoding="utf-8-sig", newline="")
