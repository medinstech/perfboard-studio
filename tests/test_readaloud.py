"""The build guide read out loud (``ui/readaloud.py``). No test makes a sound: the voice is a
stand-in, or Qt is asked for its words only."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import dataclasses
import pathlib
from collections.abc import Iterator

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.guide import build_guide
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.ui import i18n, readaloud
from perfboard_studio.ui.benchguide import _band_colour_name, bench_items
from perfboard_studio.ui.main import MainWindow
from perfboard_studio.ui.readaloud import in_sounds, spoken

EXAMPLES = pathlib.Path(__file__).resolve().parents[1] / "examples"


class _Listener:
    """Hears what would have been said."""

    def __init__(self, works: bool = True) -> None:
        self.heard: list[str] = []
        self.stopped = 0
        self._works = works

    def say(self, text: str) -> bool:
        self.heard.append(text)
        return self._works

    def stop(self) -> None:
        self.stopped += 1

    def look_again(self) -> None:
        pass


@pytest.fixture
def window() -> Iterator[MainWindow]:
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    i18n.set_language("en")
    document = parse_document_or_throw((EXAMPLES / "ne555-astable.perf").read_text(encoding="utf-8"))
    shown = MainWindow(document)
    shown.show()
    shown.dock_guide.show()
    shown.dock_guide.raise_()
    QApplication.processEvents()
    shown._refresh_guide_panel()
    shown._show_bench()
    shown.bench.voice = _Listener()  # type: ignore[assignment]
    yield shown
    i18n.set_language("en")
    shown.hide()
    shown.deleteLater()


def _at(window: MainWindow, ref: str) -> int:
    return next(n for n, item in enumerate(window.bench.items) if item.ref == ref and item.kind == "part")


def test_a_hole_is_said_letter_by_letter_and_a_word_is_not() -> None:
    i18n.set_language("en")
    assert in_sounds("Fit it into <b>X4</b>  <b>AA4</b>.") == "Fit it into X 4, A A 4."
    assert in_sounds("Fit it into <b>e12</b>.") == "Fit it into e 12."
    assert in_sounds("LED1, 1N4148 and 2N5088, from USB") == "LED1, 1N4148 and 2N5088, from USB"
    assert in_sounds("P3 → H3 · 7.6 mm") == "P 3, H 3, 7.6 millimetres"


@pytest.mark.parametrize(("written", "said"), [
    ("The end at X6/B", "The end at X 6 bottom edge"),
    ("Into T-7 and T+5", "Into T minus 7 and T plus 5"),
    ("Red wire to U1.8", "Red wire to U 1 pin 8"),
    ("Tact switch, 6 x 6 mm", "Tact switch, 6 by 6 millimetres"),
    ("Pin header, 1x8", "Pin header, 1 by 8"),
    ("VOL_TOP", "VOL TOP"),
])
def test_what_is_written_for_the_eye_is_put_into_words(written: str, said: str) -> None:
    i18n.set_language("en")
    assert in_sounds(written) == said


@pytest.mark.parametrize(("value", "said"), [
    ("100k", "100 kilohms"), ("1M", "1 megohm"), ("4K7", "4.7 kilohms"), ("47uF/25V", "47 microfarads, 25V"),
    ("10uH", "10 microhenries"), ("7805", "7805"), ("9V", "9V"), ("1N4148", "1N4148"),
])
def test_a_value_is_said_as_one_builder_says_it_to_another(window: MainWindow, value: str, said: str) -> None:
    item = dataclasses.replace(window.bench.items[_at(window, "C1")], ref="RV1", value=value, resistor_bands=())
    assert spoken(item, _band_colour_name).startswith(f"R V 1, {said}.")


def _said_of(name: str, ref: str) -> str:
    document = parse_document_or_throw((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))
    guide = build_guide(document, footprint_lookup())
    items = bench_items(guide, [step for phase in guide.phases for step in phase.steps])
    return spoken(next(item for item in items if item.ref == ref and item.kind == "part"), _band_colour_name)


def test_a_note_that_changes_what_to_do_is_read_and_before_it(window: MainWindow) -> None:
    """Without it the voice had the module itself soldered to the board, and the chip where its
    socket goes. How tall a part is, and what every bare wire is warned of, stay on the screen."""
    module = _said_of("led-heart", "A1")
    assert "not the module" in module and module.index("not the module") < module.index("solder each leg")
    chip = _said_of("atmega328-relay", "U1")
    assert "Fit a socket here" in chip and chip.index("Fit a socket here") < chip.index("solder each leg")
    assert "face the left edge" in _said_of("atmega328-relay", "J1")
    everything = " ".join(spoken(item, _band_colour_name) for item in window.bench.items)
    assert "tall" not in everything and "it must not touch" not in everything


def test_more_holes_than_can_be_said_are_told_by_pin_1(window: MainWindow) -> None:
    said = spoken(window.bench.items[_at(window, "U1")], _band_colour_name)
    assert "with pin 1 in " in said and "8 pins in all" in said and "…" not in said


def test_a_part_is_said_with_its_value_and_the_colours_to_look_for(window: MainWindow) -> None:
    items = window.bench.items
    said = spoken(items[_at(window, "R1")], _band_colour_name)
    assert said.startswith("R 1, 10 kilohms. Resistor, axial, 3-hole span. Bands: brown, black, orange, gold.")
    assert "into T 1, W 1." in said and "<" not in said
    assert spoken(items[_at(window, "C1")], _band_colour_name).startswith("C 1, 10 microfarads.")
    assert spoken(items[_at(window, "C2")], _band_colour_name).startswith("C 2, 0.01 microfarads.")


def test_turkish_is_said_in_turkish_with_its_comma(window: MainWindow) -> None:
    i18n.set_language("tr")
    assert in_sounds("Bacakları 7.6 mm aralıkla bükün.") == "Bacakları 7,6 milimetre aralıkla bükün."


def test_every_step_of_every_example_can_be_said(window: MainWindow) -> None:
    for item in window.bench.items:
        said = spoken(item, _band_colour_name)
        assert said.endswith(".") and not set(said) & set("<>→×≈·"), said


def test_the_step_is_read_as_it_comes_once_asked_to(window: MainWindow) -> None:
    bench, voice = window.bench, window.bench.voice
    bench.show_item(2)
    assert voice.heard == []  # it starts silent, and is not remembered: a guide that opens talking is a fright
    bench.aloud_btn.click()
    assert len(voice.heard) == 1
    bench.done_and_next()
    assert len(voice.heard) == 2 and voice.heard[1] == spoken(bench.items[3], _band_colour_name)
    bench.aloud_btn.click()
    assert voice.stopped
    bench.go_back()
    assert len(voice.heard) == 2


def test_r_reads_the_step_in_front_and_leaving_the_guide_ends_it(window: MainWindow) -> None:
    bench, voice = window.bench, window.bench.voice
    bench.show_item(3)
    QTest.keyClick(bench, Qt.Key.Key_R)
    assert voice.heard == [spoken(bench.items[3], _band_colour_name)]
    before = voice.stopped
    window.show_board()
    QApplication.processEvents()
    assert voice.stopped > before


def test_where_there_is_no_voice_the_guide_says_so_and_lets_go(window: MainWindow) -> None:
    bench = window.bench
    bench.voice = _Listener(works=False)  # type: ignore[assignment]
    bench.aloud_btn.click()
    assert not bench.aloud_btn.isChecked()
    assert window.statusBar().currentMessage() == readaloud.no_voice()


def test_a_voice_of_another_language_is_not_used(monkeypatch: pytest.MonkeyPatch, window: MainWindow) -> None:
    from PySide6.QtCore import QLocale
    from PySide6.QtTextToSpeech import QTextToSpeech

    asked: list[str] = []

    class _English:
        def __init__(self, name: str, _parent: object) -> None:
            asked.append(name)

        @staticmethod
        def availableEngines() -> list[str]:
            return ["old", "new", "mock"]

        def availableLocales(self) -> list[QLocale]:
            return [QLocale("en_US")]

        def setLocale(self, locale: QLocale) -> None:
            assert locale.language() == QLocale.Language.English

        def stop(self) -> None: ...
        def say(self, _text: str) -> None: ...
        def deleteLater(self) -> None: ...

    assert QTextToSpeech is not None
    monkeypatch.setattr("PySide6.QtTextToSpeech.QTextToSpeech", _English)
    i18n.set_language("tr")
    assert readaloud.Voice().say("merhaba") is False and asked == ["old", "new"]
    i18n.set_language("en")
    asked.clear()
    assert readaloud.Voice().say("hello") is True and asked == ["old"]
