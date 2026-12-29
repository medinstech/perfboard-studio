"""The build guide read out loud, for hands that hold a board and an iron.

The voice is the computer's own (Qt's text to speech over what Windows, macOS or Linux has), so
nothing is downloaded and nothing leaves the machine -- and so there may be none in the reader's
language. Then the guide says so and stays silent: a Turkish step read by an English voice is
noise.

What is said is not what is written. A hole is two or three sounds ("A A 4", not "aa-four"), a
resistor is its ohms and the colours to look for, and what is only worth a glance -- the height,
the list of joints -- is left on the screen.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QLocale, QObject

from perfboard_studio.resistorcode import parse_resistance

from .i18n import language, t

if TYPE_CHECKING:
    from .benchguide import BenchItem

_TAG = re.compile(r"<[^>]+>")
#: Two holes, or two names, set side by side in bold: a pause in the voice.
_SIDE_BY_SIDE = re.compile(r"</b>\s+<b>")
#: "R1", "AA4", "e12": letters and a number, said one by one. LED1 stays a word.
_ADDRESS = re.compile(r"(?<![\w.])([A-Z]{1,2}|[a-j])(\d{1,3})(?![\w.]*\w)")
_MILLIMETRES = re.compile(r"(\d+(?:[.,]\d+)?)\s*mm\b")
_DECIMAL = re.compile(r"(?<=\d)\.(?=\d)")
#: "0.01uF", "100n", "4u7": what a capacitor or a coil says.
_FARADS = re.compile(r"^(\d+(?:[.,]\d+)?)\s*([pnuµμ])(\d*)\s*F?(?=\s|$)")

_LANGUAGES = {
    "en": QLocale.Language.English, "tr": QLocale.Language.Turkish, "zh": QLocale.Language.Chinese,
}


def _number(value: float) -> str:
    return f"{value:g}"


def _value_said(value: str) -> str:
    """A part's value the way one person says it to another."""
    ohms = parse_resistance(value)
    if ohms is not None and ohms > 0:
        if ohms >= 1e6:
            return t("{n} megohms").format(n=_number(ohms / 1e6))
        if ohms >= 1e3:
            return t("{n} kilohms").format(n=_number(ohms / 1e3))
        return t("{n} ohms").format(n=_number(ohms))
    match = _FARADS.match(value)
    if match is None:
        return value
    whole, prefix, rest = match.groups()
    amount = f"{whole}.{rest}" if rest else whole
    said = {
        "p": t("{n} picofarads"), "n": t("{n} nanofarads"),
    }.get(prefix, t("{n} microfarads")).format(n=amount)
    return said + value[match.end():]


def in_sounds(text: str) -> str:
    """Text as a voice should be given it."""
    plain = html.unescape(_TAG.sub("", _SIDE_BY_SIDE.sub(", ", text)))
    plain = _MILLIMETRES.sub(lambda m: t("{n} millimetres").format(n=m[1]), plain)
    for sign, pause in (("→", ","), (" · ", ", "), (" — ", ", "), ("×", f" {t('by')} "), ("≈", "")):
        plain = plain.replace(sign, pause)
    plain = _ADDRESS.sub(lambda m: f"{' '.join(m[1])} {m[2]}", plain)
    if language() == "tr":
        plain = _DECIMAL.sub(",", plain)
    return re.sub(r"\s+([,.])", r"\1", re.sub(r"\s{2,}", " ", plain)).strip()


def spoken(item: BenchItem, colour_name: Callable[[str], str]) -> str:
    """One step of the guide, as it is read: what it is, how to know it, and what to do."""
    said: list[str] = []
    if item.kind == "part" and item.ref and item.value:
        ohms = bool(item.resistor_bands)
        value = _value_said(item.value) if ohms or parse_resistance(item.value) is None else item.value
        said.append(f"{item.ref}, {value}")
    else:
        said.append(item.heading)
    if item.subline:
        # What follows the dot is the way it goes, which the instruction says in full.
        what = item.subline.split(" · ")[0].replace(" (", ", ").rstrip(")")
        if item.kind == "conductor":
            said[0] += f", {what}"
        else:
            said.append(what)
    if item.resistor_bands:
        said.append(t("Bands: {colours}").format(
            colours=", ".join(colour_name(band).lower() for band in item.resistor_bands)
        ))
    if item.polarity:
        said.append(item.polarity)
    said += [item.said, *item.how, item.expected]
    if item.blocking:
        said.append(t("Do not power the board until this is right."))
    # Its own full stop, or one: the voice draws breath at it.
    return " ".join(
        words if words.endswith((".", "!", "?", "。")) else f"{words}."
        for sentence in said if (words := in_sounds(sentence))
    )


class Voice(QObject):
    """The computer's voice in the window's language, looked for the first time it is asked to
    speak: a guide that is only read never loads one."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._engine: Any = None
        self._looked = False

    def _found(self) -> Any:
        if self._looked:
            return self._engine
        self._looked = True
        try:
            from PySide6.QtTextToSpeech import QTextToSpeech
        except ImportError:
            return None
        wanted = _LANGUAGES[language()]
        for name in QTextToSpeech.availableEngines():
            if name == "mock":
                continue
            engine = QTextToSpeech(name, self)
            # One Windows has its old voices in one engine and its new ones in another.
            locale = next((one for one in engine.availableLocales() if one.language() == wanted), None)
            if locale is not None:
                engine.setLocale(locale)
                self._engine = engine
                break
            engine.deleteLater()
        return self._engine

    def say(self, text: str) -> bool:
        """Say it, over whatever was being said. False where there is no voice to say it."""
        engine = self._found()
        if engine is None:
            return False
        engine.stop()
        engine.say(text)
        return True

    def stop(self) -> None:
        if self._engine is not None:
            self._engine.stop()

    def look_again(self) -> None:
        """A voice may have been installed since it was looked for."""
        if self._engine is None:
            self._looked = False


def no_voice() -> str:
    """What to say where there is none, with the way to one."""
    return t("This computer has no voice for this language. On Windows, add one under "
             "Settings, Time and language, Speech.")
