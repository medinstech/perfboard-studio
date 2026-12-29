"""Settings for the whole suite, before any test module is imported."""

from __future__ import annotations

import os

import pytest

# The placer runs serially unless a test asks for workers itself (tests/test_planner_pool.py
# does, through monkeypatch). Every window a UI test builds would otherwise start up to
# four worker processes of its own on its first placement, and the suite already runs
# under a lock because parallel runs ran the machine out of memory. Set, not defaulted
# from the environment the suite inherits: a shell where somebody turned workers on to
# try the window must not change what the suite measures.
os.environ["PERFBOARD_STUDIO_PLANNER_WORKERS"] = "0"

# The dark theme, for the same reason: ui/theme.py chooses once, on import, and the View
# menu's choice is in the user's own settings. A developer who picked the light theme in
# their window must not run the suite in it.
os.environ["PERFBOARD_STUDIO_THEME"] = "dark"

# Animations off by default across the suite for deterministic offscreen tests; tests that
# exercise an animation itself override this explicitly via ``motion.set_reduced(False)``.
os.environ["PERFBOARD_STUDIO_REDUCE_MOTION"] = "1"


def _never_the_real_store(main_module, folder) -> None:  # type: ignore[no-untyped-def]
    """What ``app_settings`` falls back to between tests, and in one that calls
    ``monkeypatch.undo()``: a store of this process's own, for good. The real function is
    kept as ``real`` for the test that asks which store it names.

    The fixture below gives each test its store and takes it back at the end, and what it
    gave back was the developer's: on 2026-12-25 a run of the suite still left an offscreen
    window's geometry and panels in the registry."""
    from PySide6.QtCore import QSettings

    if hasattr(main_module.app_settings, "real"):
        return
    path = str(folder / "between-tests.ini")

    def between_tests() -> QSettings:
        return QSettings(path, QSettings.Format.IniFormat)

    between_tests.real = main_module.app_settings  # type: ignore[attr-defined]
    main_module.app_settings = between_tests


@pytest.fixture(autouse=True)
def _settings_in_a_temp_file(tmp_path, tmp_path_factory, monkeypatch):
    """Keep the recent-file list AND the saved session out of the real user store.

    HERE, FOR EVERY TEST, and not in the one file that builds most windows: it lived in
    ``tests/test_ui.py``, and two other files that build windows had no copy of it, so the
    suite wrote an offscreen test window's geometry (an 800 px screen) and docks over the
    developer's own layout. ``tests/test_settings_isolation.py`` fails if it goes again.

    A test suite has no business writing into somebody's registry, and one that did would
    also make these tests depend on whatever ran before them -- including on the developer
    having opened a board that morning. Since the window now saves its layout on close,
    and every test here closes a window, this fixture is what stands between the suite and
    the developer's own window geometry.
    """
    from PySide6.QtCore import QSettings

    from perfboard_studio.ui import main as main_module
    from perfboard_studio.ui import motion

    _never_the_real_store(main_module, tmp_path_factory.getbasetemp())
    store = QSettings(str(tmp_path / "recent.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(main_module, "app_settings", lambda: store)
    motion.reset()
    try:
        yield store
    finally:
        motion.reset()


class _NoVoices:
    """Qt's text to speech on a computer with no voice in it."""

    @staticmethod
    def availableEngines() -> list[str]:
        return []


@pytest.fixture(autouse=True)
def _nobody_is_spoken_to(monkeypatch):
    """R in the build guide reads its step aloud, and a test that presses it would say it out of
    the speakers of whoever runs the suite."""
    try:
        import PySide6.QtTextToSpeech  # noqa: F401
    except ImportError:
        return
    monkeypatch.setattr("PySide6.QtTextToSpeech.QTextToSpeech", _NoVoices)


@pytest.fixture(autouse=True)
def _the_language_a_test_picks_is_its_own():
    """Give the interface back the language it had. A test that leaves it in Turkish fails others
    in English long after, and which ones is a matter of which worker they were given to."""
    from perfboard_studio.ui import i18n

    before = i18n.language()
    yield
    if i18n.language() != before:
        i18n.set_language(before)


@pytest.fixture(autouse=True)
def _windows_are_freed_after_each_test():
    """Delete every main window a test leaves behind, closed or not.

    A closed ``MainWindow`` is never freed on its own: the lambdas its build connects to
    its children's signals hold ``self``, and Qt holds the lambdas, so the window's
    wrapper never reaches a refcount of zero. The application has one window and exits
    with it; the suite builds hundreds, and ``tests/test_ui.py`` run in one process grew
    past 8 GB with 576 of them alive and crashed in Qt near the end. Deleting the C++
    window drops the connections, and the window with them.

    Torn down after the test's own fixtures (an autouse fixture here is set up first), so
    a fixture that closes its window has done so already. Nothing is imported for a test
    that never touched Qt.
    """
    yield
    import gc
    import sys

    if "perfboard_studio.ui.main" not in sys.modules:
        return
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        return
    # By name, not by ``main.MainWindow``: a test's stand-in for it is still there, since
    # monkeypatch was asked for first, by the settings above, and is undone last.
    windows = [
        w
        for w in QApplication.topLevelWidgets()
        if ("perfboard_studio.ui.main", "MainWindow")
        in {(c.__module__, c.__qualname__) for c in type(w).__mro__}
    ]
    if not windows:
        return
    # First what the window has queued for the next turn of the event loop. Not all of it
    # names a receiver Qt could cancel with the window: ``AssemblyMode.follow`` queues a
    # plain Python method, and run a turn after the window was deleted it asked a deleted
    # guide dock whether it was visible -- an access violation in whichever later test
    # waited first (test_workflow's animation, after test_updater's Home test).
    app.processEvents()
    from PySide6.QtWidgets import QWidget

    for window in windows:
        # The 3D view is VTK's own native window inside Qt's, and VTK asks for it to be
        # finalised before it is destroyed.
        for widget in window.findChildren(QWidget):
            finalize = getattr(widget, "Finalize", None)
            if callable(finalize):
                finalize()
        window.deleteLater()
    del window, windows
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # What the window held that Qt does not own -- an update checker and its network
    # manager -- is freed by the cyclic collector: here, rather than at whatever
    # allocation trips its threshold inside a later test.
    gc.collect()


@pytest.fixture(autouse=True)
def _no_mouse_button_stays_down():
    """Let go of a mouse button a test pressed and never released.

    ``QTest.mousePress`` alone leaves Qt holding the button for the rest of the process, and
    the window rightly waits while one is down: a fitted board is not fitted again under a
    drag. The 0.34.0 dry run failed on that in a test that never touched the mouse, on the
    one worker where another had pressed before it."""
    yield
    import sys

    if "PySide6.QtWidgets" not in sys.modules:
        return
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget

    if QApplication.instance() is None or QApplication.mouseButtons() == Qt.MouseButton.NoButton:
        return
    nobody = QWidget()  # what the test pressed on may be gone, or act on the release
    for button in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
        if QApplication.mouseButtons() & button:
            QTest.mouseRelease(nobody, button)


@pytest.fixture(autouse=True)
def _recovery_in_a_temp_dir(tmp_path, monkeypatch):
    """Keep autosave records out of the real user data directory.

    The same argument as ``_settings_in_a_temp_file`` above and one step sharper: every
    window built here constructs an ``Autosave``, and closing one deletes its record, so
    without this the suite would be creating and unlinking files in the developer's own
    profile -- in the one directory whose whole purpose is to hold work that must not be
    lost.
    """
    from perfboard_studio.ui import autosave as autosave_module

    directory = tmp_path / "recovery"
    monkeypatch.setattr(autosave_module, "default_directory", lambda: directory)
    yield directory
