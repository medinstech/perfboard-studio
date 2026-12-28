"""No test reaches the real settings store or the real recovery directory.

The fixtures that redirect both live in ``tests/conftest.py`` and apply to every test. They
used to live in ``tests/test_ui.py`` alone, and two other files that build windows had no
copy, so the suite wrote an offscreen test window's geometry and docks over the developer's
own layout in the registry. These fail if the redirection goes away again -- and they check
the store BEFORE building a window, so a failure here does not itself write anything.
"""

from __future__ import annotations

import os
import pathlib

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from perfboard_studio import persist
from perfboard_studio.ui import autosave
from perfboard_studio.ui import main as main_module

GOLDEN = pathlib.Path(__file__).resolve().parent.parent / "tools" / "diffcheck" / "golden" / "dense.perf"


def _real_store_name() -> str:
    """Where the application keeps its settings, said without opening it for writing."""
    return QSettings("Perfboard Studio", "Perfboard Studio").fileName()


def test_every_test_is_given_a_settings_store_of_its_own(tmp_path: pathlib.Path) -> None:
    store = main_module.app_settings()
    assert store.fileName() != _real_store_name()
    assert pathlib.Path(store.fileName()).resolve().is_relative_to(tmp_path.resolve())


def test_a_window_outliving_its_tests_store_still_misses_the_real_one(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The store is a ``monkeypatch``, so a test that calls ``undo``, or a window closed
    after its test, used to be back on the developer's own."""
    monkeypatch.undo()
    store = main_module.app_settings()
    assert store.fileName() != _real_store_name()
    assert store.format() == QSettings.Format.IniFormat


def test_every_test_is_given_a_recovery_directory_of_its_own(tmp_path: pathlib.Path) -> None:
    assert autosave.default_directory().resolve().is_relative_to(tmp_path.resolve())


def test_a_window_built_and_closed_saves_its_session_where_the_test_said(
    tmp_path: pathlib.Path,
) -> None:
    """The seam, not the parts: the window's own save path lands in the test's store."""
    store = main_module.app_settings()
    assert pathlib.Path(store.fileName()).resolve().is_relative_to(tmp_path.resolve())

    QApplication.instance() or QApplication(["perfboard-studio-tests"])
    document = persist.deserialize_document(GOLDEN.read_text(encoding="utf-8")).document
    window = main_module.MainWindow(document)
    window._mark_saved()
    window.close()

    assert main_module.app_settings().value(main_module.GEOMETRY_KEY) is not None


_LEFT_BEHIND: list[object] = []


def test_a_window_left_behind_a_stand_in_for_its_class(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The clean-up after a test runs while the test's ``monkeypatch`` still holds: a
    function where ``MainWindow`` was made it raise, in whichever run had a widget left."""
    QApplication.instance() or QApplication(["perfboard-studio-tests"])
    document = persist.deserialize_document(GOLDEN.read_text(encoding="utf-8")).document
    window = main_module.MainWindow(document)
    window._mark_saved()
    window.close()
    _LEFT_BEHIND.append(window)
    monkeypatch.setattr(main_module, "MainWindow", lambda *args: None)


def test_that_window_was_freed_all_the_same() -> None:
    """The other half of the test above; on its own there is nothing to look at."""
    from shiboken6 import isValid

    assert not any(isValid(window) for window in _LEFT_BEHIND)


@pytest.mark.parametrize("held", [Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton, None])
def test_a_button_one_test_leaves_down_is_up_for_the_next(held: Qt.MouseButton | None) -> None:
    """Each run but the last leaves a button down on purpose; the next one finds none."""
    application = QApplication.instance() or QApplication([])
    assert QApplication.mouseButtons() == Qt.MouseButton.NoButton
    if held is not None:
        QTest.mousePress(QWidget(), held)
        assert QApplication.mouseButtons() == held
    del application
