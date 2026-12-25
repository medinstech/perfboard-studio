"""File > Open Example lists every example that ships, the one to start with first."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from perfboard_studio.ui.home import WALKTHROUGH
from perfboard_studio.ui.main import example_paths
from tests.test_ui import _close, _load_dense, _window_on


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication(["perfboard-studio-tests"])


def test_the_menu_has_the_example_home_says_to_start_with() -> None:
    """It is in a folder of its own, and the menu read only the files beside that folder."""
    window = _window_on(_load_dense())
    try:
        window._saved_document = window.bus.document  # nothing to offer to save
        actions = window.menu_examples.actions()
        names = [action.text() for action in actions]
        assert names[0] == WALKTHROUGH
        assert names[1:] == sorted(names[1:])
        assert sorted(names) == sorted(path.stem for path in example_paths())

        actions[0].trigger()
        QApplication.processEvents()
        # Drawn and on no board yet: a copy without a name, so saving leaves the example alone.
        assert window.current_path is None
        assert window.bus.document.parts and not window.bus.document.components
        assert not window.isWindowModified()
    finally:
        _close(window)
