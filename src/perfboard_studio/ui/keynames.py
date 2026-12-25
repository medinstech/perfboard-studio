"""Qt's own words in the window's language, with a key called what is printed on it.

Qt translates the names of keys with everything else, and its Turkish says "Kontrol+B" for
Ctrl+B, "Seçenek+Baş" for Alt+Home and "Vazgeç" for Esc. None of that is on a Turkish
keyboard, where the keys read Ctrl, Alt, Home and Esc, as this application's own hints call
them.
"""

from __future__ import annotations

from PySide6.QtCore import QTranslator

#: Keys with a picture on them, or nothing: these are said in words, Qt's own.
UNMARKED = frozenset({"Space", "Left", "Up", "Right", "Down"})
#: What is printed on a key Qt has another English name for.
PRINTED = {"Return": "Enter"}


class QtWords(QTranslator):
    """A translation of Qt's that leaves the names of keys alone."""

    def translate(
        self, context: str, sourceText: str, disambiguation: str | None = None, n: int = -1
    ) -> str:
        if context == "QShortcut" and sourceText not in UNMARKED:
            return PRINTED.get(sourceText, sourceText)
        # A word Qt's file has no translation of comes back empty, and handed on like that it
        # is drawn as nothing at all: its English instead, as Qt does without this class.
        return super().translate(context, sourceText, disambiguation, n) or sourceText


__all__ = ["QtWords"]
