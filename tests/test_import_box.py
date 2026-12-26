"""What the window says after a KiCad import, in a box that shows a dozen lines."""

from __future__ import annotations

from pathlib import Path

import pytest

from .test_header_home import _qapp  # noqa: F401
from .test_ui import _blank_window, _close


def test_a_wrong_pinout_is_said_before_the_parts_with_no_footprint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """One line a part, in the netlist's order: thirteen resistors with no footprint pushed out
    the line that says the transistor would be wired wrong."""
    from perfboard_studio.ui import main

    shown: list[str] = []
    monkeypatch.setattr(main.QMessageBox, "information",
                        staticmethod(lambda _parent, _title, text, *a, **k: shown.append(text)))
    bare = "".join(f'(comp (ref "R{i}") (value "1k"))' for i in range(1, 15))
    path = tmp_path / "t.net"
    path.write_text(
        f'(export (version "E") (components {bare}'
        '(comp (ref "Q1") (value "BC547") (footprint "Package_TO_SOT_THT:TO-92_Inline")'
        ' (libsource (lib "x") (part "BC547")))) (nets'
        ' (net (code "1") (name "A") (node (ref "Q1") (pin "1") (pinfunction "C"))'
        ' (node (ref "R1") (pin "1")))'
        ' (net (code "2") (name "B") (node (ref "Q1") (pin "3") (pinfunction "C"))'
        ' (node (ref "R2") (pin "1")))))',
        encoding="utf-8",
    )
    window = _blank_window()
    try:
        window.import_netlist_from(path)
        (text,) = shown
        first, *others = [line for line in text.splitlines() if line.startswith("  •")]
        assert first.startswith("  • Q1: ") and first.endswith("wired for the wrong pinout")
        # The resistors are one line together, not one each.
        assert sum("no footprint" in line for line in others) == 1
        assert "more" not in text.splitlines()[-1]
    finally:
        _close(window)
