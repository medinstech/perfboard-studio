"""A file that does not open, given at the start: what a double-click on a ``.perf`` does.

The installed application has no console, so the sentence it printed went nowhere: the file
was double-clicked and nothing happened at all.
"""

from __future__ import annotations

import io
import json
import os
import runpy
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from perfboard_studio.recovery import RecoveryRecord
from perfboard_studio.ui import i18n
from perfboard_studio.ui import main as main_module

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "ne555-astable.perf"
#: Taken before a test puts something else in its place.
REAL_WINDOW = main_module.MainWindow


@pytest.fixture
def boxes(monkeypatch) -> list[str]:
    """What the message boxes said; the application is the one the tests share."""
    app = QApplication.instance() or QApplication(["perfboard-studio-tests"])
    shown: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "critical", lambda parent, title, text, *rest: shown.append(text)
    )

    class Shared(QApplication):
        def __new__(cls, argv):
            return app

    monkeypatch.setattr(main_module, "QApplication", Shared)
    monkeypatch.setattr(main_module, "_apply_application_icon", lambda app: None)
    monkeypatch.setattr(main_module, "_install_qt_translations", lambda app: [])

    def no_window(*args, **kwargs):
        raise AssertionError("no window for a file that does not open")

    monkeypatch.setattr(main_module, "MainWindow", no_window)
    return shown


def start(monkeypatch, path: pathlib.Path, *, language: str = "en") -> int:
    before = i18n.language()
    monkeypatch.setattr(sys, "argv", ["perfboard-studio", "--lang", language, str(path)])
    try:
        return main_module.main()
    finally:
        i18n.set_language(before)


BAD = [
    (b"", "is empty"),
    (b"Dear diary", "is not a Perfboard Studio board"),
    (b"\x89PNG\r\n\xff\xfe", "not a text file"),
    (None, "There is no file"),
]


@pytest.mark.parametrize(("content", "said"), BAD)
def test_a_double_click_on_a_bad_file_says_so_in_a_box(
    monkeypatch, tmp_path, boxes, content: bytes | None, said: str
) -> None:
    path = tmp_path / "lamp.perf"
    if content is not None:
        path.write_bytes(content)
    monkeypatch.setattr(sys, "stderr", None)
    assert start(monkeypatch, path) == 1
    assert len(boxes) == 1 and said in boxes[0] and "lamp.perf" in boxes[0]


@pytest.mark.parametrize(("content", "said"), BAD)
def test_from_a_terminal_it_is_printed_and_no_box_waits(
    monkeypatch, tmp_path, boxes, capsys, content: bytes | None, said: str
) -> None:
    path = tmp_path / "lamp.perf"
    if content is not None:
        path.write_bytes(content)
    assert start(monkeypatch, path) == 1
    assert boxes == [] and "lamp.perf" in capsys.readouterr().err


@pytest.mark.parametrize("frozen", [True, False])
def test_through_the_launcher_it_is_a_box_too(monkeypatch, tmp_path, boxes, frozen: bool) -> None:
    """The road the installed program takes, from its own first line. ``launcher.py`` puts a
    stream nobody reads where there was none, and only then is ``main`` asked."""
    path = tmp_path / "lamp.perf"
    path.write_bytes(b"Dear diary")
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "__stderr__", None)
    if frozen:
        monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "argv", ["perfboard-studio", "--lang", "en", str(path)])
    before = i18n.language()
    try:
        with pytest.raises(SystemExit) as ended:
            runpy.run_path(str(ROOT / "launcher.py"), run_name="__main__")
    finally:
        i18n.set_language(before)
    assert isinstance(sys.stderr, io.StringIO), "the launcher's stand-in, or this tests nothing"
    assert ended.value.code == 1
    assert len(boxes) == 1 and "lamp.perf" in boxes[0]


def test_a_script_that_catches_what_is_printed_is_not_left_waiting(
    monkeypatch, tmp_path, boxes
) -> None:
    caught = io.StringIO()
    monkeypatch.setattr(sys, "stderr", caught)
    assert start(monkeypatch, tmp_path / "lamp.perf") == 1
    assert boxes == [] and "lamp.perf" in caught.getvalue()


@pytest.mark.parametrize(("platform", "terminal", "box"), [
    ("linux", False, True), ("linux", True, False), ("darwin", False, True),
    # Windows' own program without a console has no stderr; the other one is asked for.
    ("win32", False, False),
])
def test_an_installed_copy_started_by_the_desktop_has_no_console(
    monkeypatch, platform: str, terminal: bool, box: bool
) -> None:
    # A real stream: a StringIO is what the launcher leaves where there was none.
    stream = io.TextIOWrapper(io.BytesIO())
    monkeypatch.setattr(stream, "isatty", lambda: terminal)
    monkeypatch.setattr(sys, "stderr", stream)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert main_module._nobody_reads_the_console() is box


def test_the_system_s_english_is_not_shown_in_a_turkish_window(
    monkeypatch, tmp_path, boxes
) -> None:
    monkeypatch.setattr(sys, "stderr", None)
    assert start(monkeypatch, tmp_path / "yok.perf", language="tr") == 1
    assert "diye bir dosya yok" in boxes[0] and "No such file" not in boxes[0]


def test_the_window_explains_a_bad_file_wherever_it_opens_one(monkeypatch, tmp_path) -> None:
    from PySide6.QtWidgets import QWidget

    from perfboard_studio.persist import parse_document_or_throw

    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    shown: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "critical", lambda parent, title, text, *rest: shown.append(text)
    )
    monkeypatch.setattr(main_module.MainWindow, "_create_3d_widget", lambda self: QWidget())
    window = main_module.MainWindow(
        parse_document_or_throw(EXAMPLE.read_text(encoding="utf-8"))
    )
    try:
        was = window.bus.system_document
        half = EXAMPLE.read_text(encoding="utf-8")[:900]
        path = tmp_path / "lamp.perf"
        path.write_text(half, encoding="utf-8")
        window._load_path(path)
        window.on_open_example(path)
        lost = RecoveryRecord("s", None, "2026-12-25T03:00:00", "0.33.0", half)
        assert not window._load_recovered(lost)
        assert len(shown) == 3 and all("is damaged" in said for said in shown)
        assert window.bus.system_document is was
    finally:
        window.close()
        window.deleteLater()


@pytest.mark.parametrize("odd", [True, False])
def test_a_file_given_at_the_start_says_what_was_not_understood(
    monkeypatch, tmp_path, boxes, odd: bool
) -> None:
    """File > Open always did; the same file double-clicked opened without a word. Before the
    question about unsaved work, so that the two boxes never lie on each other."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QWidget

    happened: list[str] = []
    opened: list[QWidget] = []

    class Window(REAL_WINDOW):
        def _create_3d_widget(self) -> QWidget:
            return QWidget()

        def start_autosave(self) -> None:
            pass

        def consider_checking_for_updates(self) -> None:
            pass

        def offer_recovery(self) -> None:
            happened.append("recovery")
            opened.append(self)

    monkeypatch.setattr(main_module, "MainWindow", Window)
    monkeypatch.setattr(
        QMessageBox, "warning", lambda parent, title, text, *rest: happened.append(text)
    )

    def run_until_asked() -> int:
        for _ in range(500):
            if opened:
                return 0
            QTest.qWait(20)
        return 1

    monkeypatch.setattr(QApplication.instance(), "exec", run_until_asked, raising=False)
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    if odd:
        raw["somethingNew"] = 1
    path = tmp_path / "lamp.perf"
    path.write_text(json.dumps(raw), encoding="utf-8")
    try:
        assert start(monkeypatch, path) == 0
    finally:
        for window in opened:
            window.close()
            window.deleteLater()
    assert boxes == [] and happened[-1] == "recovery"
    assert len(happened) == 1 + odd
    if odd:
        assert "lamp.perf" in happened[0] and "somethingNew" in happened[0]


@pytest.mark.parametrize("named", [True, False])
def test_an_export_that_stopped_names_the_file_to_close(named: bool) -> None:
    """Four files are written at once, and one of them is open in a spreadsheet."""
    held = PermissionError(13, "Permission denied", *(["C:/boards/lamp_bom.csv"] if named else []))
    said = main_module._not_written("Could not write the guide: {err}", held)
    assert "open in another program" in said and "Errno" not in said and "denied" not in said
    assert ("lamp_bom.csv" in said) == named


def test_what_was_not_understood_is_said_in_the_window_s_language(monkeypatch, tmp_path) -> None:
    from PySide6.QtWidgets import QWidget

    from perfboard_studio.persist import deserialize_document, parse_document_or_throw

    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    monkeypatch.setattr(main_module.MainWindow, "_create_3d_widget", lambda self: QWidget())
    text = EXAMPLE.read_text(encoding="utf-8")
    raw = json.loads(text)
    raw["somethingNew"] = 1
    path = tmp_path / "lamp.perf"
    path.write_text(json.dumps(raw), encoding="utf-8")
    read = deserialize_document(path.read_text(encoding="utf-8"))
    assert read.ok
    assert read.warnings
    shown: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda parent, title, text, *rest: shown.append(text)
    )
    before = i18n.language()
    i18n.set_language("tr")
    window = main_module.MainWindow(parse_document_or_throw(text))
    try:
        window._load_path(path)
        assert len(shown) == 1
        for warning in read.warnings:
            assert warning not in shown[0], "the engine's English in a Turkish window"
    finally:
        window.close()
        window.deleteLater()
        i18n.set_language(before)
