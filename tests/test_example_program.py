"""An example with a program beside it runs by itself, and a copy of it takes the program along.

Through the main window: the simulation window by itself is tests/test_simpanel.py."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QLabel

import perfboard_studio.ui.main as main_module
from perfboard_studio.model import DocumentMeta
from tests.test_simpanel import EXAMPLES
from tests.test_ui import _close, _window_on

WHEN = "2026-01-01T00:00:00.000Z"
EXAMPLE = EXAMPLES / "parking-sensor.perf"


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication(["perfboard-studio-tests"])


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(main_module.MainWindow, "_create_3d_widget", lambda self: None)
    made = _window_on(
        main_module.create_starter_document(DocumentMeta(name="x", created=WHEN, modified=WHEN))
    )
    yield made
    if made._simulation_window is not None:
        made._simulation_window.close()
    _close(made)


def simulated(window):
    window.on_simulate()
    panel = window._simulation_window
    panel.timer.stop()
    return panel


def programs(panel) -> list[str]:
    panel._knobs.grab()
    return [label.text() for label in panel._knobs.findChildren(QLabel) if ".hex" in label.text()]


def test_an_example_opened_from_home_runs_its_program(window) -> None:
    window.on_open_example(EXAMPLE)
    assert window.current_path is None
    panel = simulated(window)
    assert programs(panel) == ["parking-sensor.hex, found beside the board"]
    # A board of one's own opened after it has none of this.
    window.on_new()
    assert window._board_file is None
    assert not simulated(window)._programs


def test_a_copy_of_an_example_takes_its_program_along(window, tmp_path, monkeypatch) -> None:
    window.on_open_example(EXAMPLE)
    copy = tmp_path / "mine.perf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(copy), ""))
    assert window.on_save_as()
    assert (tmp_path / "mine.hex").read_bytes() == EXAMPLE.with_suffix(".hex").read_bytes()
    assert (tmp_path / "mine.ino").is_file()
    assert "mine.hex" in window.statusBar().currentMessage()
    # Saved over again it leaves alone what is there now.
    (tmp_path / "mine.hex").write_text("my own", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *_a, **_k: (str(tmp_path / "mine.perf"), ""))
    assert window.on_save_as()
    assert (tmp_path / "mine.hex").read_text(encoding="utf-8") == "my own"


def test_a_board_with_no_program_is_saved_without_a_word_of_one(
    window, tmp_path, monkeypatch
) -> None:
    window.on_open_example(EXAMPLES / "ne555-astable.perf")
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *_a, **_k: (str(tmp_path / "blink.perf"), ""))
    assert window.on_save_as()
    assert [path.name for path in tmp_path.iterdir()] == ["blink.perf"]


def test_a_program_written_for_a_board_is_found_again_and_goes_with_a_copy(
    window, monkeypatch, tmp_path,
) -> None:
    """Out of its own folder, as the Arduino IDE wants it, under the new board's name."""
    from perfboard_studio.ui import simpanel

    opened = []
    monkeypatch.setattr(simpanel, "find_compiler", lambda: None)
    monkeypatch.setattr(simpanel, "open_in_editor", opened.append)
    window.on_open_example(EXAMPLE)
    for name in ("park.perf", "other.perf", "third.perf"):
        monkeypatch.setattr(QFileDialog, "getSaveFileName",
                            lambda *_a, name=name, **_k: (str(tmp_path / name), ""))
        assert window.on_save_as()
        if name == "park.perf":
            simulated(window).write_program("A1")
            sketch = tmp_path / "park" / "park.ino"
            assert opened == [sketch]
            sketch.write_text("mine")
            (sketch.parent / "notes.h").write_text("a tab of it")
            (sketch.parent / "photo.png").write_bytes(b"not a source")
            (tmp_path / "third").mkdir()
    copied = tmp_path / "other"
    assert {f.name: f.read_text() for f in copied.iterdir()} == {
        "other.ino": "mine", "notes.h": "a tab of it"}
    assert not list((tmp_path / "third").iterdir()), "a folder already there is somebody's own"

    window._load_path(tmp_path / "other.perf")
    assert window.current_path == tmp_path / "other.perf"
    panel = simulated(window)
    panel._take_out("A1")
    panel.write_program("A1")
    assert opened[-1] == copied / "other.ino" and opened[-1].read_text() == "mine"
