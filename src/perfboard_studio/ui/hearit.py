"""Hearing a circuit in the simulation window: a guitar is played through a copy of the run, and
what comes out of the other jack is played on the computer.

The guitar and the samples are ``simsound``'s; here are the two buttons, the wait, and the sound
card. The copy is made on every press, so the run in the window is where it was afterwards.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QStandardPaths, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from perfboard_studio.simsound import guitar, loudest, loudness, play, wav
from perfboard_studio.simulation import GUITAR, Drive, DrivePin, Simulation

from . import theme
from .i18n import t
from .plannercard import PlannerCard

#: A net named for what comes in, and one named for what goes out.
_INTO = re.compile(r"(^|[^A-Z])(IN|INPUT|GUITAR)\d*($|[^A-Z])", re.IGNORECASE)
_OUT = re.compile(r"(^|[^A-Z])(OUT|OUTPUT|AMP)\d*($|[^A-Z])", re.IGNORECASE)
#: Quieter than this beside the guitar is a volume pot shut, and played as loud as the guitar it
#: would be a pedal that works.
_HARDLY = 0.05
#: Less than this apart from the guitar, beside it, is a guitar that went past the circuit.
_UNCHANGED = 0.05
#: How often the wait looks at its Cancel button, in seconds.
_LOOK_S = 0.05


def jacks(simulation: Simulation) -> tuple[DrivePin, DrivePin] | None:
    """The jack the guitar goes into and the one it is heard at, where there are two: the one a
    note is played on already, or else what their nets are called, or else as they come."""
    names = {node.index: node.name for node in simulation.nodes}
    pins = [pin for pin in simulation.drive_pins if pin.audio]
    if len({pin.node for pin in pins}) < 2:
        return None
    into = min(pins, key=lambda pin: (
        simulation.drive(pin.id).kind != GUITAR.kind,
        _OUT.search(names.get(pin.node, "")) is not None,
        _INTO.search(names.get(pin.node, "")) is None,
    ))
    out = min(
        (pin for pin in pins if pin.node != into.node),
        key=lambda pin: _OUT.search(names.get(pin.node, "")) is None,
    )
    return into, out


def play_sound(data: bytes) -> bool:
    """Play a WAV file's bytes, by Windows itself or in the player the system opens one with."""
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TempLocation)
    path = Path(folder) / "perfboard-studio-sound.wav"
    try:
        if sys.platform == "win32":
            import winsound

            winsound.PlaySound(None, 0)  # The last one may still be going, and has the file open.
            path.write_bytes(data)
            try:
                winsound.PlaySound(
                    str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
                )
                return True
            except RuntimeError:
                pass
        else:
            path.write_bytes(data)
    except OSError:
        return False
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def times(ratio: float) -> str:
    """How much louder or quieter than the guitar it comes out."""
    if 0.87 < ratio < 1.15:
        return t("It comes out as loud as the guitar.")
    n = ratio if ratio > 1 else 1 / ratio
    said = f"{n:.0f}" if n >= 9.95 else f"{n:.1f}"
    if ratio > 1:
        return t("It comes out {n} times louder than the guitar.").format(n=said)
    return t("It comes out {n} times quieter than the guitar.").format(n=said)


class SoundRow(QWidget):
    """The two buttons, and under them what is heard."""

    def __init__(
        self, copied: Callable[[], Simulation | None], into: DrivePin, out: DrivePin,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._copied = copied
        #: What plays a sound; a test puts its own here.
        self.speaker: Callable[[bytes], bool] = play_sound
        self.dry = QPushButton(t("Play the Guitar"))
        self.dry.setToolTip(t("The guitar by itself, to compare with."))
        self.dry.clicked.connect(self._on_dry)
        self.wet = QPushButton(t("Play It Through the Circuit"))
        self.wet.setToolTip(
            t("Works out what the circuit does to the guitar, which takes a few seconds, and plays it.")
        )
        self.wet.clicked.connect(self._on_wet)
        self.note = QLabel()
        self.note.setWordWrap(True)
        theme.tone(self.note, "secondary")
        buttons = QHBoxLayout()
        buttons.addWidget(self.dry)
        buttons.addWidget(self.wet)
        buttons.addStretch(1)
        rows = QVBoxLayout(self)
        rows.setContentsMargins(0, 0, 0, theme.SPACE["md"])
        rows.setSpacing(theme.SPACE["xs"])
        rows.addLayout(buttons)
        rows.addWidget(self.note)
        self.explain(into, out)

    def explain(self, into: DrivePin, out: DrivePin) -> None:
        """What a press will do. Said again once anything is set: what was heard is not this."""
        self._into, self._out = into, out
        self.note.setText(
            t("A guitar made by the program is played into {into} and heard at {out}, with the "
              "controls as they are now.").format(into=self._into.ref, out=self._out.ref)
        )

    def _give(self, samples: tuple[float, ...] | list[float], said: str) -> None:
        # Each at a level of its own: one eighteen times louder would leave the other unheard.
        if self.speaker(wav(samples, loudest(samples))):
            self.note.setText(said)
        else:
            self.note.setText(t("This computer could not play the sound."))

    def _on_dry(self) -> None:
        self._give(guitar(), t("This is the guitar by itself."))

    def _on_wet(self) -> None:
        simulation = self._copied()
        if simulation is None:
            return
        samples = guitar()
        simulation.set_drive(self._out.id, Drive("open"))
        card = PlannerCard(
            t("Playing the guitar through the circuit…"), t("Cancel"), 0, 100, self.window()
        )
        card.setWindowTitle(t("Working"))
        card.setWindowModality(Qt.WindowModality.ApplicationModal)
        card.setAutoClose(False)
        card.setAutoReset(False)
        card.show()
        looked = perf_counter()

        def going(share: float) -> bool:
            nonlocal looked
            if perf_counter() - looked >= _LOOK_S:
                card.setValue(round(100 * share))
                QApplication.processEvents()
                looked = perf_counter()
            return not card.wasCanceled()

        try:
            heard = play(simulation, self._into.id, self._out.node, samples, keep_going=going)
            stopped = card.wasCanceled()
        finally:
            card.close()
            card.deleteLater()
        if heard is None:
            if not stopped:
                self.note.setText(t("The simulation lost its way with this sound."))
            return
        ratio = loudness(heard) / loudness(samples)
        if ratio < _HARDLY:
            self.note.setText(t("Hardly anything comes out of {out}.").format(out=self._out.ref))
            return
        # What is heard is half a sample later than what was played.
        off = loudness([a - (b + c) / 2 for a, (b, c) in zip(heard, pairwise(samples), strict=False)])
        switches = [control.ref for control in simulation.controls if control.kind == "throw"]
        if switches and off < _UNCHANGED * loudness(samples):
            # A pedal opens with its footswitch up, and would seem to do nothing.
            self._give(heard, t(
                "The guitar comes out unchanged. Turn {switch} the other way and play it again."
            ).format(switch=", ".join(switches)))
            return
        self._give(heard, " ".join((
            times(ratio), t("Here both are played equally loud."),
        )))


__all__ = ["SoundRow", "jacks", "play_sound", "times"]
