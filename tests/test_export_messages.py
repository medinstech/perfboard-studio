"""What the window says after it has written a file."""

from __future__ import annotations

from pathlib import Path

import pytest

from .test_header_home import _qapp  # noqa: F401
from .test_ui import _blank_window, _close


@pytest.mark.parametrize(("count", "said"), [
    (1, "Written to {}."),
    (2, "Written to {}, with one other file."),
    (4, "Written to {}, with 3 other files."),
])
def test_a_written_file_is_counted_without_its_absent_neighbours(
    count: int, said: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A board picture alone was "with 0 other files"."""
    from perfboard_studio.ui import main

    heard: list[str] = []
    monkeypatch.setattr(main.QMessageBox, "exec", lambda self: heard.append(self.informativeText()))
    monkeypatch.setattr(main.QMessageBox, "clickedButton", lambda self: None)
    window = _blank_window()
    try:
        window._offer_to_open([tmp_path / f"{n}.png" for n in range(count)])
        assert heard == [said.format(tmp_path)]
    finally:
        _close(window)
