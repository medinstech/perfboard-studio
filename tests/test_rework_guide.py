"""The guide on a board that is soldered, or half of it, and whose design has been changed since:
what comes out, what goes in, and which ticks stand."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
from collections.abc import Callable, Iterator

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from perfboard_studio.commands import DeleteComponentPayload, UpdateComponentPayload
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui import i18n
from perfboard_studio.ui.benchguide import BenchItem, taken_out_key
from perfboard_studio.ui.main import ROLE_PHASE_TITLE, ROLE_STEP_FOCUS, MainWindow

EXAMPLES = pathlib.Path(__file__).resolve().parents[1] / "examples"

type Opened = Callable[..., MainWindow]


@pytest.fixture
def opened() -> Iterator[Opened]:
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    i18n.set_language("en")
    windows: list[MainWindow] = []

    def make(path: pathlib.Path | None = None, example: str = "ne555-astable") -> MainWindow:
        source = path if path is not None and path.exists() else EXAMPLES / f"{example}.perf"
        text = source.read_text(encoding="utf-8")
        if path is not None and not path.exists():
            path.write_text(text, encoding="utf-8", newline="\n")
        window = MainWindow(parse_document_or_throw(text), path)
        windows.append(window)
        window._raise_view(window.dock_guide)
        window._refresh_guide_panel()
        return window

    yield make
    for window in windows:
        window.hide()
        window.deleteLater()


def _again(window: MainWindow) -> None:
    """What an edit, or a tick that changes the list, leaves to the next turn of the loop."""
    QApplication.processEvents()
    window._refresh_guide_panel()


def _solder_everything(window: MainWindow) -> None:
    for item in list(window.bench.items):
        window._on_bench_ticked(item.key, True)
        for check in item.phase.checkpoints:
            window._on_bench_ticked(f"check:{item.phase.number}:{check.title}", True)
    _again(window)


def _id(window: MainWindow, ref: str) -> str:
    return next(one.id for one in window.bus.document.components if one.ref == ref)


def _coming_out(window: MainWindow) -> list[BenchItem]:
    return [item for item in window.bench.items if item.kind == "rework"]


def _value(window: MainWindow, ref: str, value: str) -> None:
    assert window.bus.dispatch("component.update", UpdateComponentPayload(id=_id(window, ref), value=value)).ok
    _again(window)


def test_a_part_changed_after_it_was_soldered_is_taken_out_first(opened: Opened) -> None:
    window = opened()
    _solder_everything(window)
    before = set(window.bench.done)
    assert not _coming_out(window) and any(key.startswith("check:") for key in before)

    r1 = _id(window, "R1")
    _value(window, "R1", "4k7")
    (item,) = _coming_out(window)
    assert window.bench.items[0] is item and window.bench.current == 0
    assert "R1 10k" in item.title and "R1 4k7" in item.said
    # That step is to be done again, what was measured is to be measured again, and no more.
    assert before - window.bench.done == {r1, *(key for key in before if key.startswith("check:"))}
    # And the list beside it says the same.
    head = window.guide_tree.topLevelItem(0)
    assert head is not None and head.data(0, ROLE_PHASE_TITLE) == "Changed since soldering"
    row = head.child(0)
    assert row is not None and row.data(0, ROLE_STEP_FOCUS) == item.key

    # Out it comes, and what goes in is next: not the first step there ever was.
    window.bench.done_and_next()
    assert window.bench.items[window.bench.current].key == r1
    window.bench.done_and_next()
    _again(window)
    assert not _coming_out(window) and r1 in window.bench.done


def test_undo_puts_every_tick_back(opened: Opened) -> None:
    window = opened()
    _solder_everything(window)
    before = set(window.bench.done)
    _value(window, "R1", "4k7")
    assert window.bench.done != before
    window.bus.undo()
    _again(window)
    assert window.bench.done == before and not _coming_out(window)


def test_undo_after_it_came_out_asks_for_the_old_one_back(opened: Opened) -> None:
    window = opened()
    _solder_everything(window)
    _value(window, "R1", "4k7")
    window._on_bench_ticked(_coming_out(window)[0].key, True)
    window.bus.undo()
    _again(window)
    assert not _coming_out(window)
    assert _id(window, "R1") not in window.bench.done
    assert not any(key.startswith("check:") for key in window.bench.done)


def test_a_part_deleted_from_the_design_is_still_on_the_board(opened: Opened) -> None:
    window = opened()
    _solder_everything(window)
    gone = _id(window, "C2")
    assert window.bus.dispatch("component.delete", DeleteComponentPayload(id=gone)).ok
    _again(window)
    item = next(item for item in _coming_out(window) if item.key == taken_out_key(gone))
    assert "C2" in item.title and item.said == "The design no longer has it."
    window._on_bench_ticked(item.key, True)
    _again(window)
    assert item.key not in {one.key for one in window.bench.items}


def test_what_is_not_soldered_yet_only_says_its_new_value(opened: Opened) -> None:
    window = opened()
    _value(window, "R1", "4k7")
    assert not _coming_out(window)


def test_it_is_still_said_when_the_board_is_opened_again(opened: Opened, tmp_path: pathlib.Path) -> None:
    path = tmp_path / "board.perf"
    window = opened(path)
    _solder_everything(window)
    _value(window, "R1", "4k7")
    assert window._save_to(path)
    again = opened(path)
    assert ["R1 10k" in item.title for item in _coming_out(again)] == [True]
    # And under another name, which is the same board on the bench.
    window._carry_progress(path, tmp_path / "other.perf")
    window.current_path = tmp_path / "other.perf"
    _again(window)
    assert len(_coming_out(window)) == 1


def test_a_tick_from_before_this_was_kept_is_taken_as_the_design_is(opened: Opened) -> None:
    window = opened()
    r1 = _id(window, "R1")
    window._store_done({r1})
    window._store_soldered({})
    _again(window)
    assert not _coming_out(window) and r1 in window.bench.done
    _value(window, "R1", "4k7")
    assert len(_coming_out(window)) == 1


def test_ticking_the_changed_step_itself_is_having_done_it(opened: Opened) -> None:
    window = opened()
    _solder_everything(window)
    _value(window, "R1", "4k7")
    r1 = _id(window, "R1")
    leaf = next(leaf for leaf in window._guide_leaves() if leaf.data(0, ROLE_STEP_FOCUS) == r1)
    leaf.setCheckState(0, Qt.CheckState.Checked)
    _again(window)
    assert not _coming_out(window) and r1 in window.bench.done


def test_clearing_the_progress_forgets_what_was_soldered(opened: Opened, monkeypatch: pytest.MonkeyPatch) -> None:
    window = opened()
    _solder_everything(window)
    _value(window, "R1", "4k7")
    monkeypatch.setattr(MainWindow, "_confirm", lambda self, *_args: True)
    window.act_clear_progress.trigger()
    assert not _coming_out(window) and not window.bench.done and not window._soldered()
