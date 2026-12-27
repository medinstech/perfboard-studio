"""An Arduino sketch compiled into the ``.hex`` the simulated chip runs (``simchip.py``).

The compiler is the one the Arduino IDE 2 brings, ``arduino-cli``, run as a program of its own:
it is found where the IDE installs it or on the PATH, and never shipped or downloaded. The
sketch's path goes to it as one argument of a list, so nothing in a file's name is ever read as
a command. It has ``LIMIT_S`` to finish, and can be stopped before.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import (
    QObject,
    QProcess,
    QProcessEnvironment,
    QTemporaryDir,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QDesktopServices

from perfboard_studio.firmware import sketch_stem
from perfboard_studio.simulation import Programmable

#: A first build compiles the whole Arduino core, which a slow machine takes a minute over.
LIMIT_S = 240

#: Who an ATtiny85's sketch is compiled by: a core that the Arduino IDE does not bring, and where
#: its Boards Manager gets it from.
TINY_CORE = "ATTinyCore"
TINY_CORE_URL = "http://drazzy.com/package_drazzy.com_index.json"

#: How arduino-cli is told where the libraries are that everybody has.
_LIBRARIES = "ARDUINO_DIRECTORIES_BUILTIN_LIBRARIES"

_IN_THE_IDE = Path("resources", "app", "lib", "backend", "resources")


def find_compiler() -> Path | None:
    """Where ``arduino-cli`` is on this machine, if it is."""
    name = "arduino-cli.exe" if sys.platform == "win32" else "arduino-cli"
    places: list[Path] = []
    if sys.platform == "win32":
        for variable, folder in (
            ("LOCALAPPDATA", "Programs/Arduino IDE"), ("PROGRAMFILES", "Arduino IDE"),
        ):
            if root := os.environ.get(variable):
                places.append(Path(root, folder) / _IN_THE_IDE)
    elif sys.platform == "darwin":
        app = Path("Arduino IDE.app", "Contents", "Resources", "app", "lib", "backend", "resources")
        places += [Path("/Applications") / app, Path.home() / "Applications" / app]
    else:
        places += [Path(root) / _IN_THE_IDE for root in ("/opt/arduino-ide", "/usr/share/arduino-ide")]
    for place in places:
        if (place / name).is_file():
            return place / name
    found = shutil.which(name)
    return Path(found) if found else None


def arguments(sketch: Path, target: Programmable, output: Path) -> list[str]:
    """What the compiler is told: the board, its clock where that is not the board's own, and
    the IDE's settings, which say where the person's own libraries are."""
    board = "arduino:avr:nano" if target.pins.kind == "nano" else "arduino:avr:uno"
    if target.pins.kind == "pro-mini":
        board = f"arduino:avr:pro:cpu={'8' if target.hz == 8_000_000 else '16'}MHzatmega328"
    if target.pins.kind == "tiny":
        board = f"{TINY_CORE}:avr:attinyx5:chip=85"
    said = ["compile", "--no-color", "-b", board, "--output-dir", str(output)]
    if target.hz != 16_000_000 and target.pins.kind != "pro-mini":
        said += ["--build-property", f"build.f_cpu={target.hz}L"]
    if (settings := _settings()).is_file():
        said += ["--config-file", str(settings)]
    return [*said, "--", str(sketch)]


def _settings() -> Path:
    """What the IDE tells its compiler, if it is there."""
    return Path.home() / ".arduinoIDE" / "arduino-cli.yaml"


def bundled_libraries() -> Path | None:
    """Where the IDE keeps the libraries it comes with -- Servo, SD, LiquidCrystal, Stepper. It
    tells its compiler so each time it starts it, and writes it down nowhere."""
    if sys.platform == "win32":
        data = Path(os.environ.get("LOCALAPPDATA", ""), "Arduino15")
    elif sys.platform == "darwin":
        data = Path.home() / "Library" / "Arduino15"
    else:
        data = Path.home() / ".arduino15"
    try:
        said = _settings().read_text(encoding="utf-8", errors="replace")
    except OSError:
        said = ""
    if moved := re.search(r"^ +data: *['\"]?(.+?)['\"]? *$", said, re.MULTILINE):
        data = Path(moved[1])
    found = data / "libraries"
    return found if found.is_dir() and not re.search(r"^ +builtin:", said, re.MULTILINE) else None


def sketch_of(folder: Path, board: str, ref: str, *, alone: bool) -> Path:
    """Where the program somebody writes for the chip ``ref`` of ``board`` is kept. The Arduino
    IDE opens a sketch only out of a folder of its own name, so it has one; and where the chip
    is not ``alone`` on the board, its reference is in the name."""
    stem = sketch_stem(board, ref)
    if not alone:
        stem = f"{stem}_{sketch_stem(ref, ref)}"
    return folder / stem / f"{stem}.ino"


def carry_sketch(theirs: Path, ours: Path) -> bool:
    """Copy a sketch with the sources in its folder, unless there is one at ``ours``."""
    if not theirs.is_file() or ours.parent.exists():
        return False
    ours.parent.mkdir()
    for file in _sources(theirs):
        (ours.parent / (ours.name if file.name == theirs.name else file.name)).write_bytes(
            file.read_bytes())
    return True


def _sources(sketch: Path) -> list[Path]:
    return [f for f in sketch.parent.iterdir()
            if f.suffix in (".ino", ".h", ".cpp", ".c") and f.is_file()]


def saved_at(path: Path) -> int | None:
    """When a program was last saved, or None while there is no file: an editor may take it away
    for a moment. A sketch in a folder of its own is all the source there."""
    try:
        files = [path]
        if path.suffix.lower() == ".ino" and path.parent.name == path.stem:
            files += _sources(path)
        return max(file.stat().st_mtime_ns for file in files)
    except OSError:
        return None


def open_in_editor(path: Path) -> None:
    """Open a sketch with what the computer opens sketches with, which is the Arduino IDE where
    it is installed."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class SketchBuild(QObject):
    """One run of the compiler. ``done`` says the program's text, "" where there is none, and
    what the compiler wrote."""

    done = Signal(str, str)

    def __init__(
        self, compiler: Path, sketch: Path, target: Programmable, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self._output = QTemporaryDir()
        self._sketch = sketch
        self._ended = False
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._failed)
        self._limit = QTimer(self)
        self._limit.setSingleShot(True)
        self._limit.timeout.connect(self.stop)
        self.process.setProgram(str(compiler))
        self.process.setArguments(arguments(sketch, target, Path(self._output.path())))
        around = QProcessEnvironment.systemEnvironment()
        libraries = bundled_libraries()
        if libraries is not None and not around.contains(_LIBRARIES):
            around.insert(_LIBRARIES, str(libraries))
        self.process.setProcessEnvironment(around)

    def start(self) -> None:
        self._limit.start(LIMIT_S * 1000)
        self.process.start()

    def stop(self) -> None:
        """Give up on it: ``done`` follows, with no program."""
        self.process.kill()

    def _failed(self, error: QProcess.ProcessError) -> None:
        # The one failure that no ``finished`` follows.
        if error == QProcess.ProcessError.FailedToStart:
            self._end("", self.process.errorString())

    def _finished(self, code: int, status: QProcess.ExitStatus) -> None:
        said = bytes(self.process.readAll().data()).decode("utf-8", "replace").replace("\r\n", "\n")
        built = Path(self._output.path()) / f"{self._sketch.name}.hex"
        program = ""
        if code == 0 and status == QProcess.ExitStatus.NormalExit and built.is_file():
            program = built.read_text(encoding="ascii", errors="replace")
        self._end(program, said.strip())

    def _end(self, program: str, said: str) -> None:
        if not self._ended:
            self._ended = True
            self._limit.stop()
            self.done.emit(program, said)


__all__ = [
    "LIMIT_S", "TINY_CORE", "TINY_CORE_URL", "SketchBuild", "arguments", "bundled_libraries", "carry_sketch", "find_compiler", "open_in_editor",
    "saved_at", "sketch_of",
]
