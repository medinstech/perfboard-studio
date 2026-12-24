"""The traces a download is drawn along (ui/downloadmeter.py) and what is said beside them."""

from __future__ import annotations

import os
from itertools import pairwise

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QElapsedTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QWidget

from perfboard_studio.ui import downloadmeter, motion, updater
from perfboard_studio.ui.downloadmeter import DownloadMeter, lay_traces, percent_text
from perfboard_studio.ui.home import Home, UpdateStatus
from perfboard_studio.updates import Release

MB = 1024 * 1024
#: What the meters under test cover, hidden before they go.
HOLDERS: list[QWidget] = []
RELEASE = Release(version="9.9.0", tag="v9.9.0", url="x")


@pytest.fixture(scope="module")
def app() -> QApplication:
    return QApplication.instance() or QApplication([])  # type: ignore[return-value]


@pytest.fixture
def moving(monkeypatch):
    """Motion on, and quick."""
    monkeypatch.setattr(downloadmeter, "VALUE_MS", 40)
    monkeypatch.setattr(downloadmeter, "FINISH_MS", 100)
    motion.set_reduced(False)
    yield
    motion.reset()


@pytest.fixture(autouse=True)
def _put_away():
    yield
    for holder in HOLDERS:
        holder.hide()
    HOLDERS.clear()


def _until(condition, ms: int = 3000) -> None:
    clock = QElapsedTimer()
    clock.start()
    while not condition():
        QApplication.processEvents()
        assert clock.elapsed() < ms, "it never got there"


def _meter(width: int = 800, height: int = 52) -> DownloadMeter:
    holder = QWidget()
    holder.resize(width, height)
    HOLDERS.append(holder)
    return DownloadMeter(holder)


def _drawn(meter: DownloadMeter) -> QImage:
    return meter.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)


def _lit(meter: DownloadMeter) -> int:
    """The columns with light in them: colour, where an unlit trace is grey."""
    image = _drawn(meter)
    return sum(
        any(image.pixelColor(x, y).saturation() > 110 for y in range(image.height()))
        for x in range(image.width())
    )


@pytest.mark.parametrize("width", [420, 760, 1000, 1920, 3840])
@pytest.mark.parametrize("height", [44, 52, 90, 130])
def test_no_two_traces_cross_or_touch(width: int, height: int) -> None:
    traces = lay_traces(width, height, width - 160)
    assert len(traces) >= 4
    for trace in traces:
        for (x0, y0), (x1, y1) in pairwise(trace):
            assert x1 >= x0 and (y0 == y1 or x1 - x0 == pytest.approx(abs(y1 - y0)))
            assert 0 < y0 < height and 0 < y1 < height
    for x in range(1, width - 160):
        across = [downloadmeter._upto(trace, x)[-1][1] for trace in traces]
        assert min(b - a for a, b in pairwise(across)) >= downloadmeter.LANE_PX - 1e-6, x
    assert traces == lay_traces(width, height, width - 160)
    assert any(len(trace) > 4 for trace in traces), "they turn"


def test_a_surface_too_small_for_traces_has_none(app) -> None:
    assert lay_traces(100, 52, 40) == () == lay_traces(500, 12, 400)
    meter = _meter(60, 10)
    meter.parentWidget().show()
    _drawn(meter)


def test_reduced_motion_stands_at_the_figure_with_nothing_running(app) -> None:
    meter = _meter()
    heard: list[int] = []
    meter.finished.connect(lambda: heard.append(1))
    meter.parentWidget().show()
    meter.begin()
    meter.setRange(0, 200)
    meter.setValue(50)
    assert meter.shown == 0.25 and not meter.running()
    meter.finish()
    assert (meter.shown, meter.done, meter.running(), heard) == (1.0, 1.0, False, [1])


def test_the_light_reaches_as_far_as_the_bytes_say(app) -> None:
    meter = _meter()
    meter.parentWidget().show()
    meter.setRange(0, 100)
    lengths = []
    for value in (0, 25, 50, 75, 100):
        meter.setValue(value)
        lengths.append(_lit(meter))
    assert lengths[0] == 0
    for value, length in zip((25, 50, 75, 100), lengths[1:], strict=True):
        assert length == pytest.approx(value / 100 * 790, abs=30)


def test_the_light_eases_to_a_figure_and_never_past_it(app, moving) -> None:
    meter = _meter()
    meter.parentWidget().show()
    meter.begin()
    meter.setRange(0, 100)
    meter.setValue(60)
    assert meter.shown < 0.6
    seen: list[float] = []

    def there() -> bool:
        seen.append(meter.shown)
        return meter.shown == pytest.approx(0.6)

    _until(there)
    assert seen == sorted(seen) and max(seen) <= 0.6 + 1e-9


def test_the_green_comes_back_once_and_then_the_end_is_said(app, moving) -> None:
    meter = _meter()
    heard: list[float] = []
    meter.finished.connect(lambda: heard.append(meter.done))
    meter.parentWidget().show()
    meter.begin()
    meter.setRange(0, 100)
    meter.setValue(40)
    meter.finish()
    assert meter.finishing() and meter.done == 0.0
    _until(lambda: bool(heard))
    QApplication.processEvents()
    assert heard == [1.0] and not meter.running()


def test_taken_off_the_screen_half_way_it_still_says_it_ended(app, moving) -> None:
    meter = _meter()
    heard: list[int] = []
    meter.finished.connect(lambda: heard.append(1))
    meter.parentWidget().show()
    meter.finish()
    meter.parentWidget().hide()
    assert heard == [1] and not meter.running()


def test_nothing_runs_while_it_is_hidden_or_nothing_comes(app, moving) -> None:
    meter = _meter()
    meter.begin()
    assert not meter.running()
    meter.parentWidget().show()
    assert meter.running(), "packets"
    meter.set_flowing(False)
    assert not meter.running()
    meter.set_flowing(True)
    assert meter.running()
    meter.parentWidget().hide()
    assert not meter.running()


def test_a_download_of_no_known_length_is_drawn_too(app, moving) -> None:
    meter = _meter()
    meter.parentWidget().show()
    meter.begin()
    before = _drawn(meter)
    meter.seconds += 0.5
    assert _drawn(meter) != before
    meter.finish()
    assert meter.fraction() == 1.0


def test_it_covers_its_parent_and_takes_no_click(app) -> None:
    meter = _meter()
    meter.parentWidget().show()
    meter.parentWidget().resize(500, 70)
    QApplication.processEvents()
    assert meter.geometry() == meter.parentWidget().rect()
    assert meter.parentWidget().childAt(200, 30) is None


# -- the strip round it -----------------------------------------------------------------


def _bar() -> updater.UpdateBar:
    bar = updater.UpdateBar()
    bar.announce(RELEASE, "9.8.0", downloadable=True)
    return bar


def test_a_matched_file_is_shown_and_the_buttons_stay_put(app, moving) -> None:
    bar = _bar()
    bar.resize(1000, bar.sizeHint().height())
    bar.show_progress(MB, 8 * MB)
    assert bar.downloading
    bar.show_downloaded("C:/x.exe", True, can_install=True)
    QApplication.processEvents()
    assert not bar.downloading and bar.landed and bar.progress.finishing()
    where = bar.act_install.geometry()
    _until(lambda: bar.progress.isHidden())
    QApplication.processEvents()
    assert bar.act_install.geometry() == where


@pytest.mark.parametrize("end", ["unverified", "failed", "cancelled"])
def test_only_a_matched_file_is_shown_green(app, moving, end: str) -> None:
    bar = _bar()
    bar.show_progress(MB, 8 * MB)
    if end == "unverified":
        bar.show_downloaded("C:/x.exe", False)
    elif end == "failed":
        bar.show_failure("the connection was reset")
    else:
        bar.dismiss()
    assert bar.progress.isHidden() and not bar.landed and not bar.downloading
    assert bar.progress.done == 0.0 and bar.percent.isHidden()


def test_home_shows_a_landed_file_once(app, moving) -> None:
    home = Home([], lambda _id: None)
    home.show()
    home.set_update("9.9.0", status=UpdateStatus(detail="1 of 8 MB", progress=(MB, 8 * MB)))
    assert home.update_percent.text() == "12%" and not home.update_percent.isHidden()
    landed = UpdateStatus(headline="Downloaded.", detail="Install closes this.", landed=True)
    home.set_update("9.9.0", action="install", status=landed)
    assert home.update_progress.finishing() and home.update_percent.isHidden()
    home.set_update("9.9.0", action="install", status=landed)
    assert home.update_progress.finishing(), "said twice, it runs on"
    _until(lambda: home.update_progress.isHidden())
    home.set_update("9.9.0", action="install", status=landed)
    assert home.update_progress.isHidden(), "and is not run again"


def test_when_nothing_comes_the_speed_is_not_left_standing(app, moving) -> None:
    """Qt gives a dead transfer up after half a minute, and says nothing until then."""
    bar = _bar()
    heard: list[int] = []
    bar.stalled.connect(lambda: heard.append(1))
    bar._rate.speed = None
    bar.show_progress(MB, 8 * MB)
    bar._rate.speed, bar._rate._said_at = 2.0 * MB, 1e12
    bar.show_progress(2 * MB, 8 * MB)
    assert "2.0 MB/s" in bar.detail.text() and bar._quiet.isActive()
    bar._quiet.timeout.emit()
    assert "MB/s" not in bar.detail.text() and "2 of 8 MB" in bar.detail.text()
    assert heard == [1] and not bar.progress.flowing
    bar.show_progress(3 * MB, 8 * MB)
    assert bar.progress.flowing
    bar.dismiss()
    assert not bar._quiet.isActive()


def test_the_percentage_is_whole_and_not_a_hundred_too_soon() -> None:
    assert percent_text(0, 8) == "0%" and percent_text(8 * MB - 1, 8 * MB) == "99%"
    assert percent_text(8, 8) == "100%" and percent_text(5, 0) == ""


def test_a_second_download_starts_unlit(app) -> None:
    bar = _bar()
    bar.show_progress(8 * MB, 8 * MB)
    bar.show_downloaded("C:/x.exe", True, can_install=True)
    bar.show_progress(0, 8 * MB)
    assert (bar.progress.shown, bar.progress.done) == (0.0, 0.0)


def test_the_speed_is_measured_over_the_last_seconds_and_said_once_a_second() -> None:
    rate = updater.TransferRate()
    assert rate.take(0, 0.0) is None and rate.take(MB, 0.5) is None
    assert rate.take(4 * MB, 2.0) == 2 * MB
    assert rate.take(9 * MB, 2.4) == 2 * MB, "held for a second"
    for second in range(3, 20):
        speed = rate.take((9 + 5 * (second - 2)) * MB, float(second))
    assert speed == 5 * MB, "the slow start is forgotten"
    assert rate.take(0, 21.0) is None, "a new download"


def test_the_speed_and_the_time_left_are_words_a_person_can_use() -> None:
    assert updater.rate_text(MB, 9 * MB, None) == ""
    assert updater.rate_text(MB, 9 * MB, 0.0) == ""
    assert updater.rate_text(MB, 63 * MB, 2 * MB) == " · 2.0 MB/s · 30 s left"
    assert updater.rate_text(0, 7 * MB, 2 * MB) == " · 2.0 MB/s · 4 s left"
    assert updater.rate_text(0, 3600 * MB, 20 * MB) == " · 20 MB/s · 3 min left"
    assert updater.rate_text(MB, 0, 2 * MB) == " · 2.0 MB/s"
