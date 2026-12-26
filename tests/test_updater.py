"""Tests for the update check as the window performs it (src/perfboard_studio/ui/updater.py).

``test_updates.py`` covers every decision; this file covers the parts that need Qt --
what the strip says in each of its states, what a window does with an answer, and what it
remembers afterwards.

THE LOAD-BEARING TEST HERE IS test_building_a_window_checks_nothing. This suite builds a
great many windows, and a check that ran from a constructor would put the whole of it on
the network -- slowly, flakily, and against somebody else's rate limit. The mechanism
that prevents it is that no code path from ``MainWindow.__init__`` reaches a checker;
that is asserted rather than trusted, because it is one convenient line away from being
untrue at any time.

Nothing here opens a socket. The checker's signals are emitted by hand, which is exactly
what a reply would do, and the two functions that hand a URL or a folder to the desktop
are replaced -- a test suite that opened a browser would be a test suite people run with
the sound off and the window minimised.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QElapsedTimer, QEvent, QEventLoop
from PySide6.QtWidgets import QApplication, QMessageBox

from perfboard_studio import updates as updater_updates
from perfboard_studio.commands import create_starter_document
from perfboard_studio.model import DocumentMeta
from perfboard_studio.ui import updater
from perfboard_studio.ui.main import MainWindow
from perfboard_studio.updates import Asset, Release

MAIN_SOURCE = (
    pathlib.Path(__file__).resolve().parents[1] / "src" / "perfboard_studio" / "ui" / "main.py"
).read_text(encoding="utf-8")

NEXT_RELEASE = Release(
    version="0.8.0",
    tag="v0.8.0",
    url="https://github.com/medinstech/perfboard-studio/releases/tag/v0.8.0",
    notes="- **Automatic updates.** The installers can now say so.\n",
    assets=(
        Asset(name="PerfboardStudio_0.8.0_Setup.exe", url="https://example.invalid/s.exe", size=1024),
        Asset(name="SHA256SUMS", url="https://example.invalid/SHA256SUMS", size=200),
    ),
)


@pytest.fixture(scope="session", autouse=True)
def _app():
    app = QApplication.instance() or QApplication(["perfboard-studio-tests"])
    yield app


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    """The session store, in a temporary file. See test_ui.py's own fixture on why."""
    from PySide6.QtCore import QSettings

    from perfboard_studio.ui import main as main_module

    store = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(main_module, "app_settings", lambda: store)
    return store


@pytest.fixture(autouse=True)
def _nothing_reaches_the_desktop(monkeypatch):
    """Neither a browser nor a file manager opens during a test run."""
    opened: list[str] = []
    monkeypatch.setattr(updater, "open_url", opened.append)
    monkeypatch.setattr(updater, "open_in_file_manager", opened.append)
    from perfboard_studio.ui import main as main_module

    monkeypatch.setattr(main_module.updater, "open_url", opened.append)
    monkeypatch.setattr(main_module.updater, "open_in_file_manager", opened.append)
    return opened


@pytest.fixture
def window():
    document = create_starter_document(
        DocumentMeta(name="untitled", created="2026-08-25T00:00:00", modified="2026-08-25T00:00:00")
    )
    made = MainWindow(document)
    yield made
    # A test may have stubbed these on the window. The autouse fixtures that use
    # `monkeypatch` are set up before this one and so undone after it, which would leave a
    # stubbed `close` or `_offer_to_save` in place for the very close below.
    #
    # The stub is REPLACED by the real method rather than removed. pytest 9.2 records an
    # instance attribute that was not in `__dict__` as absent and undoes it with `delattr`,
    # so a removed stub made that `delattr` raise -- and a raise inside `undo` abandons
    # every patch after it, which left `updater.start_install` stubbed into the next test
    # (CI's "'NoneType' object has no attribute 'started'"). pytest 9.0 sets the bound
    # method back instead; an entry is there for either to undo.
    for name in ("_offer_to_save", "close"):
        if name in made.__dict__:
            made.__dict__[name] = getattr(MainWindow, name).__get__(made)
    made.close()


# ---------------------------------------------------------------------------
# Nothing happens by itself
# ---------------------------------------------------------------------------


def test_building_a_window_checks_nothing(window) -> None:
    """The one that keeps this suite off the network. See the module docstring."""
    assert window._update_checker is None
    assert not window.update_bar.isVisibleTo(window)


def test_the_daily_check_is_scheduled_by_main_after_the_window_is_shown() -> None:
    """Deferred through the event loop, and from ``main()`` rather than a constructor.

    Read out of the source because the alternative is starting the real application: the
    claim is about WHERE the call is made from, which is exactly what a test that called
    the method itself would stop checking.
    """
    body = MAIN_SOURCE.split("def main() -> int:")[1]
    assert "QTimer.singleShot(UPDATE_CHECK_DELAY_MS, window, window.consider_checking_for_updates)" in body
    assert "window.show()" in body.split("QTimer.singleShot")[0]


def test_a_refused_check_asks_nobody_anything(window, monkeypatch, settings) -> None:
    updater.remember_preference(settings, False)
    started: list[bool] = []
    monkeypatch.setattr(
        window, "_start_update_check", lambda **kw: started.append(kw["by_hand"])
    )
    window.consider_checking_for_updates()
    assert started == []


def test_a_check_made_this_morning_is_not_made_again_this_afternoon(
    window, monkeypatch, settings
) -> None:
    updater.remember_preference(settings, True)
    updater.remember_check(settings, updater.now_iso())
    started: list[bool] = []
    monkeypatch.setattr(
        window, "_start_update_check", lambda **kw: started.append(kw["by_hand"])
    )
    window.consider_checking_for_updates()
    assert started == []


def test_a_check_that_is_due_runs(window, monkeypatch, settings) -> None:
    updater.remember_preference(settings, True)
    updater.remember_check(settings, "2020-01-01T00:00:00+00:00")
    started: list[bool] = []
    monkeypatch.setattr(
        window, "_start_update_check", lambda **kw: started.append(kw["by_hand"])
    )
    window.consider_checking_for_updates()
    assert started == [False], "an automatic check is not a hand-made one"


# ---------------------------------------------------------------------------
# The first run asks
# ---------------------------------------------------------------------------


def test_nobody_is_checked_up_on_before_being_asked(settings) -> None:
    """Three states, not two: 'not asked yet' is not 'said no'."""
    assert updater.stored_preference(settings) is None
    updater.remember_preference(settings, False)
    assert updater.stored_preference(settings) is False
    updater.remember_preference(settings, True)
    assert updater.stored_preference(settings) is True


def test_the_first_run_asks_and_remembers_a_yes(window, monkeypatch, settings) -> None:
    monkeypatch.setattr(QMessageBox, "exec", lambda box: box.buttons()[0].click())
    assert window._ask_about_updates(settings) is True
    assert updater.stored_preference(settings) is True
    assert window.act_auto_updates.isChecked()


def test_the_first_run_remembers_a_no_and_does_not_ask_again(
    window, monkeypatch, settings
) -> None:
    monkeypatch.setattr(QMessageBox, "exec", lambda box: box.buttons()[1].click())
    assert window._ask_about_updates(settings) is False
    assert updater.stored_preference(settings) is False
    asked: list[int] = []
    monkeypatch.setattr(window, "_ask_about_updates", lambda s: asked.append(1) or False)
    window.consider_checking_for_updates()
    assert asked == [], "the question is asked once, not on every start"


def test_the_menu_toggle_is_the_way_back(window, settings) -> None:
    window.act_auto_updates.setChecked(True)
    assert updater.stored_preference(settings) is True
    window.act_auto_updates.setChecked(False)
    assert updater.stored_preference(settings) is False


# ---------------------------------------------------------------------------
# What comes back
# ---------------------------------------------------------------------------


def test_a_new_release_puts_a_strip_above_the_board(window) -> None:
    window._update_asked_by_hand = False
    window._on_update_checked(NEXT_RELEASE)
    assert window.update_bar.isVisibleTo(window)
    headline = window.update_bar.headline.text()
    assert "0.8.0" in headline
    assert "Automatic updates" in window.update_bar.detail.text(), "the changelog's own words"


def test_nothing_newer_says_so_only_when_somebody_asked(window) -> None:
    window._update_asked_by_hand = True
    window._on_update_checked(None)
    assert "newest" in window.statusBar().currentMessage().lower()
    window.statusBar().clearMessage()
    window._update_asked_by_hand = False
    window._on_update_checked(None)
    assert window.statusBar().currentMessage() == ""
    assert not window.update_bar.isVisibleTo(window)


def test_a_check_that_failed_is_reported_only_to_whoever_asked(window) -> None:
    window._update_asked_by_hand = False
    window._on_update_check_failed("Host api.github.com not found")
    assert window.statusBar().currentMessage() == ""
    window._update_asked_by_hand = True
    window._on_update_check_failed("Host api.github.com not found")
    assert "api.github.com" in window.statusBar().currentMessage()


def test_a_finished_check_is_stamped_but_a_failed_one_is_not(window, settings) -> None:
    """So that a laptop which was offline this morning looks again this afternoon."""
    window._update_asked_by_hand = True
    window._on_update_check_failed("no network")
    assert updater.last_checked(settings) is None
    window._on_update_checked(None)
    assert updater.last_checked(settings) is not None


def test_a_hidden_version_stays_hidden_until_it_is_asked_about(window, settings) -> None:
    updater.remember_skip(settings, "0.8.0")
    window._update_asked_by_hand = False
    window._on_update_checked(NEXT_RELEASE)
    assert not window.update_bar.isVisibleTo(window)
    # From the menu, though, they have just asked about exactly that version.
    window._update_asked_by_hand = True
    window._on_update_checked(NEXT_RELEASE)
    assert window.update_bar.isVisibleTo(window)


def test_hiding_a_release_remembers_only_that_release(window, settings) -> None:
    window._update_asked_by_hand = True
    window._on_update_checked(NEXT_RELEASE)
    window.update_bar.act_hide.click()
    assert updater.skipped_version(settings) == "0.8.0"
    assert not window.update_bar.isVisibleTo(window)
    later = Release(version="0.9.0", tag="v0.9.0", url="x")
    window._update_asked_by_hand = False
    window._on_update_checked(later)
    assert window.update_bar.isVisibleTo(window), "the next release is still announced"


# ---------------------------------------------------------------------------
# The download, and what is offered instead of one
# ---------------------------------------------------------------------------


def test_a_source_install_is_sent_to_the_release_page_rather_than_an_installer(
    window, _nothing_reaches_the_desktop
) -> None:
    """An installer is no use to somebody whose update is ``pip install -U``."""
    assert not getattr(sys, "frozen", False), "the test suite is not a frozen build"
    assert updater.installable_asset(NEXT_RELEASE) is None
    window._update_asked_by_hand = True
    window._on_update_checked(NEXT_RELEASE)
    assert "Download Page" in window.update_bar.act_download.text()
    window.update_bar.act_download.click()
    assert _nothing_reaches_the_desktop == [NEXT_RELEASE.url]


def test_a_packaged_build_is_offered_the_file_for_its_own_machine(monkeypatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(updater.platform, "machine", lambda: "AMD64")
    asset = updater.installable_asset(NEXT_RELEASE)
    assert asset is not None and asset.name == "PerfboardStudio_0.8.0_Setup.exe"


def test_the_checksum_file_is_found_by_name() -> None:
    found = updater.checksum_asset(NEXT_RELEASE)
    assert found is not None and found.name == "SHA256SUMS"
    assert updater.checksum_asset(Release(version="1", tag="v1.0.0", url="x")) is None


def test_a_download_lands_where_the_user_can_find_it() -> None:
    """Downloads, not a private cache: somebody has to double-click it afterwards."""
    directory = updater.download_directory()
    assert directory.name != ""


def test_the_finished_file_is_shown_rather_than_run(window, _nothing_reaches_the_desktop) -> None:
    """The last click is the user's. See ui/updater.py on why this stops here."""
    window._on_update_downloaded("/tmp/PerfboardStudio_0.8.0_Setup.exe", True)
    assert "0.8.0_Setup.exe" in window.update_bar.headline.text()
    window.update_bar.act_reveal.click()
    assert _nothing_reaches_the_desktop == ["/tmp/PerfboardStudio_0.8.0_Setup.exe"]


# ---------------------------------------------------------------------------
# The strip itself
# ---------------------------------------------------------------------------


def test_the_strip_names_both_versions(window) -> None:
    bar = window.update_bar
    bar.announce(NEXT_RELEASE, "0.7.0", downloadable=True)
    assert "0.8.0" in bar.headline.text() and "0.7.0" in bar.headline.text()
    assert bar.act_download.isVisibleTo(bar) and bar.act_notes.isVisibleTo(bar)
    assert not bar.act_cancel.isVisibleTo(bar)


def test_a_release_with_nothing_to_quote_shows_no_summary_line(window) -> None:
    bar = window.update_bar
    bar.announce(Release(version="0.8.0", tag="v0.8.0", url="x"), "0.7.0", downloadable=True)
    assert bar.detail.text() == ""


def test_a_download_in_progress_offers_only_cancel(window) -> None:
    bar = window.update_bar
    bar.announce(NEXT_RELEASE, "0.7.0", downloadable=True)
    bar.show_progress(50 * 1024 * 1024, 300 * 1024 * 1024)
    assert bar.progress.isVisibleTo(bar)
    assert bar.act_cancel.isVisibleTo(bar)
    assert not bar.act_download.isVisibleTo(bar) and not bar.act_hide.isVisibleTo(bar)
    assert "50" in bar.detail.text() and "300" in bar.detail.text()


def test_an_unverified_download_says_so(window) -> None:
    bar = window.update_bar
    bar.show_downloaded("/tmp/x.exe", False)
    assert "not verified" in bar.detail.text()
    bar.show_downloaded("/tmp/x.exe", True)
    assert "checksum matched" in bar.detail.text()


def test_a_failed_download_keeps_the_notes_button(window) -> None:
    """The one button still worth pressing: the release page has the file on it."""
    bar = window.update_bar
    bar.show_failure("the connection was reset")
    assert bar.isVisibleTo(window)
    assert bar.act_notes.isVisibleTo(bar) and not bar.act_download.isVisibleTo(bar)
    assert "connection was reset" in bar.detail.text()


def test_cancelling_takes_the_strip_away(window) -> None:
    bar = window.update_bar
    bar.announce(NEXT_RELEASE, "0.7.0", downloadable=True)
    bar.act_cancel.click()
    assert not bar.isVisibleTo(window)


# ---------------------------------------------------------------------------
# The transfer itself
#
# Driven over `file://`, which QNetworkAccessManager serves through the same reply
# machinery as https. That reaches every line the real download runs -- the .part file,
# the incremental hash, the checksum comparison, the rename and the deletions -- without
# a socket, a server or three hundred megabytes. What it cannot reach is TLS, and TLS is
# the one part of this nobody here wrote.
# ---------------------------------------------------------------------------

PAYLOAD = b"not really an installer, but it hashes just as well"


def pump(condition, timeout_ms: int = 5000) -> None:
    """Run the event loop until ``condition()`` holds, or fail the test saying it never did."""
    clock = QElapsedTimer()
    clock.start()
    while not condition():
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        assert clock.elapsed() < timeout_ms, "the transfer never finished"


def a_local_release(tmp_path, *, sums: str | None) -> Release:
    """A release whose assets are files on this disk."""
    installer = tmp_path / "PerfboardStudio_0.8.0_Setup.exe"
    installer.write_bytes(PAYLOAD)
    assets = [Asset(name=installer.name, url=installer.as_uri(), size=len(PAYLOAD))]
    if sums is not None:
        checksums = tmp_path / "SHA256SUMS"
        checksums.write_text(sums, encoding="utf-8")
        assets.append(Asset(name="SHA256SUMS", url=checksums.as_uri(), size=len(sums)))
    return Release(version="0.8.0", tag="v0.8.0", url="x", assets=tuple(assets))


@pytest.fixture
def downloads(tmp_path, monkeypatch):
    directory = tmp_path / "downloads"
    monkeypatch.setattr(updater, "download_directory", lambda: directory)
    return directory


def dispose(checker: updater.UpdateChecker) -> None:
    """Destroy the checker HERE, rather than wherever the garbage collector gets to it.

    A checker with no parent is a reference cycle and not a refcount: it holds its
    QNetworkAccessManager, the manager holds the replies, and every reply holds a lambda
    that captures the checker back. So the name going out of scope frees nothing, and the
    cyclic collector frees it at whatever allocation happens to trip the threshold --
    which on 3.13 was inside a LATER test's ``processEvents``, pulling a manager and its
    replies out from under the event dispatcher that was walking them. A segmentation
    fault on Linux CI, and nothing at all on the other two.

    ``deleteLater`` plus an explicit drain does the same destruction at a point where no
    event loop is running, which is the whole difference. ``cancel`` first because
    ``pump`` can leave by raising: an aborted reply is one Qt finishes with, a live one is
    one the manager takes down mid-transfer.
    """
    checker.cancel()
    checker.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def start_download(release):
    """A checker wired to record its own outcome, with the transfer already running."""
    checker = updater.UpdateChecker()
    outcome: list[tuple] = []
    checker.downloaded.connect(lambda path, verified: outcome.append(("ok", path, verified)))
    checker.downloadFailed.connect(lambda message: outcome.append(("failed", message)))
    checker.download(release, release.assets[0])
    return checker, outcome


def run_download(release, downloads):
    checker, outcome = start_download(release)
    try:
        pump(lambda: bool(outcome))
        return outcome[0]
    finally:
        dispose(checker)


def test_a_verified_download_lands_under_its_own_name(tmp_path, downloads) -> None:
    digest = hashlib.sha256(PAYLOAD).hexdigest()
    release = a_local_release(tmp_path, sums=f"{digest}  PerfboardStudio_0.8.0_Setup.exe\n")
    outcome = run_download(release, downloads)
    assert outcome[0] == "ok" and outcome[2] is True
    landed = downloads / "PerfboardStudio_0.8.0_Setup.exe"
    assert pathlib.Path(outcome[1]) == landed
    assert landed.read_bytes() == PAYLOAD
    assert list(downloads.glob("*.part")) == [], "the partial file is renamed, not left behind"


def test_a_release_with_no_checksum_still_downloads_and_says_it_was_not_verified(
    tmp_path, downloads
) -> None:
    """Every release before 0.7.0 is in exactly this state, and its installer still works."""
    outcome = run_download(a_local_release(tmp_path, sums=None), downloads)
    assert outcome[0] == "ok" and outcome[2] is False
    assert (downloads / "PerfboardStudio_0.8.0_Setup.exe").read_bytes() == PAYLOAD


def test_a_finished_transfer_leaves_no_checker_behind(tmp_path, downloads) -> None:
    """The pin for `dispose`, and the only shape this failure has that a test can hold.

    A checker collected at the collector's convenience took a whole CI run down with a
    segmentation fault -- no failing test, no summary, nothing to read but the exit code.
    So what is asserted is not the crash but the thing that cannot produce it: that the
    C++ object is already gone by the time the test that made it returns.
    """
    checker, outcome = start_download(a_local_release(tmp_path, sums=None))
    pump(lambda: bool(outcome))
    dispose(checker)
    with pytest.raises(RuntimeError):
        checker.objectName()


def test_a_download_that_fails_its_checksum_is_deleted(tmp_path, downloads) -> None:
    """Not kept with a warning beside it.

    A file that fails its checksum is either a truncated download or something this
    project did not build, and neither is a thing to leave in somebody's Downloads folder
    named like an installer.
    """
    release = a_local_release(tmp_path, sums=f"{'0' * 64}  PerfboardStudio_0.8.0_Setup.exe\n")
    outcome = run_download(release, downloads)
    assert outcome[0] == "failed" and "checksum" in outcome[1]
    assert list(downloads.iterdir()) == [], "neither the file nor its .part survives"


def test_a_checksum_file_that_cannot_be_fetched_does_not_stop_the_download(
    tmp_path, downloads
) -> None:
    """A missing sums file means "unverified", not "refused"."""
    release = a_local_release(tmp_path, sums="")
    gone = tmp_path / "SHA256SUMS"
    gone.unlink()
    outcome = run_download(release, downloads)
    assert outcome[0] == "ok" and outcome[2] is False


def test_an_asset_that_is_not_there_is_reported_rather_than_half_written(
    tmp_path, downloads
) -> None:
    release = Release(
        version="0.8.0",
        tag="v0.8.0",
        url="x",
        assets=(Asset(name="missing.exe", url=(tmp_path / "missing.exe").as_uri()),),
    )
    outcome = run_download(release, downloads)
    assert outcome[0] == "failed"
    assert list(downloads.iterdir()) == []


def test_the_window_shows_what_the_transfer_did(window, tmp_path, downloads) -> None:
    """The signals the checker emits are the ones the strip is wired to."""
    digest = hashlib.sha256(PAYLOAD).hexdigest()
    release = a_local_release(tmp_path, sums=f"{digest}  PerfboardStudio_0.8.0_Setup.exe\n")
    window._update_release = release
    checker = window._checker()
    finished: list[str] = []
    checker.downloaded.connect(lambda path, verified: finished.append(path))
    checker.download(release, release.assets[0])
    pump(lambda: bool(finished))
    assert window._downloaded_update == finished[0]
    assert "checksum matched" in window.update_bar.detail.text()


def test_closing_the_window_abandons_a_download_in_flight(window, tmp_path, downloads) -> None:
    """And that is what clears the .part file: nothing else is watching for it."""
    release = a_local_release(tmp_path, sums=None)
    checker = window._checker()
    checker.download(release, release.assets[0])
    window.close()
    assert checker._cancelled is True
    pump(lambda: not list(downloads.glob("*.part")) if downloads.exists() else True)


# ---------------------------------------------------------------------------
# Install and Restart: the one click that runs something
#
# NOTHING IN THIS BLOCK RUNS AN INSTALLER. `updater._run_elevated` is the single call that
# does, and every test here replaces it before it can be reached -- a suite that ran a
# real Setup.exe would be installing into Program Files on whoever ran it.
# ---------------------------------------------------------------------------


@pytest.fixture
def elevated(monkeypatch):
    """Records what would have been run, and runs nothing."""
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(updater, "_run_elevated", lambda path, args: calls.append((path, args)))
    return calls


#: The version every installer fixture here is: from before the first signed release, so
#: the checksum alone decides -- the signature has its own tests below.
OLD = "0.8.0"


def a_downloaded_installer(tmp_path) -> tuple[str, str]:
    installer = tmp_path / "PerfboardStudio_0.8.0_Setup.exe"
    installer.write_bytes(PAYLOAD)
    return str(installer), hashlib.sha256(PAYLOAD).hexdigest()


def test_the_installer_is_run_with_the_silent_switch_and_this_processs_id(
    tmp_path, elevated
) -> None:
    path, digest = a_downloaded_installer(tmp_path)
    attempt = updater.start_install(path, digest, version=OLD, pid=4242)
    assert attempt.started
    assert elevated == [(path, "/S /UPDATE=4242")]


def test_a_file_that_changed_since_it_was_checked_is_deleted_and_never_run(
    tmp_path, elevated
) -> None:
    """The checksum is taken again, because the Downloads folder is writable by anything.

    Hashed at download time it proves the transfer arrived intact; hashed again just
    before the run it proves nobody replaced it in between -- and the second is the one
    that matters when the next thing that happens is an administrator prompt.
    """
    path, digest = a_downloaded_installer(tmp_path)
    pathlib.Path(path).write_bytes(PAYLOAD + b" and something else")
    attempt = updater.start_install(path, digest, version=OLD, pid=1)
    assert not attempt.started and attempt.discarded
    assert "deleted" in attempt.message
    assert not pathlib.Path(path).exists()
    assert elevated == []


def test_an_installer_that_is_gone_is_reported_not_run(tmp_path, elevated) -> None:
    attempt = updater.start_install(str(tmp_path / "gone.exe"), "0" * 64, version=OLD, pid=1)
    assert not attempt.started and attempt.discarded
    assert elevated == []


def test_a_refused_elevation_prompt_installs_nothing_and_keeps_the_file(
    tmp_path, monkeypatch
) -> None:
    path, digest = a_downloaded_installer(tmp_path)

    def refused(path: str, arguments: str) -> None:
        err = OSError(0, "The operation was canceled by the user", None, updater.ELEVATION_REFUSED)
        # Only Windows reads the fourth argument into `winerror`; elsewhere it is dropped,
        # and this test runs on every platform CI has.
        if getattr(err, "winerror", None) != updater.ELEVATION_REFUSED:
            err.winerror = updater.ELEVATION_REFUSED
        raise err

    monkeypatch.setattr(updater, "_run_elevated", refused)
    attempt = updater.start_install(path, digest, version=OLD, pid=1)
    assert not attempt.started and not attempt.discarded
    assert "permission" in attempt.message
    assert pathlib.Path(path).exists(), "a No at the prompt is not a reason to lose the download"


def test_any_other_failure_to_start_is_said_not_swallowed(tmp_path, monkeypatch) -> None:
    path, digest = a_downloaded_installer(tmp_path)

    def broken(path: str, arguments: str) -> None:
        raise OSError("The file is not a valid Win32 application")

    monkeypatch.setattr(updater, "_run_elevated", broken)
    attempt = updater.start_install(path, digest, version=OLD, pid=1)
    assert not attempt.started
    assert "valid Win32" in attempt.message


#: A release at or past the first signed one: its installer must be signed to run.
SIGNED = updater_updates.FIRST_SIGNED_VERSION


@pytest.fixture
def signed_by(monkeypatch):
    """Stands in for WinVerifyTrust: nothing in this suite is signed, nor signs anything."""
    asked: list[str] = []

    def install(status: int, name: str = "", thumbprint: str = "") -> list[str]:
        def read(path: str) -> tuple[int, str, str]:
            asked.append(path)
            return status, name, thumbprint

        monkeypatch.setattr(updater, "_read_signature", read)
        return asked

    return install


def test_an_installer_signed_by_the_publisher_is_run(tmp_path, elevated, signed_by) -> None:
    path, digest = a_downloaded_installer(tmp_path)
    asked = signed_by(0, updater_updates.PUBLISHER_NAME, "00" * 20)
    attempt = updater.start_install(path, digest, version=SIGNED, pid=7)
    assert attempt.started
    assert asked == [path]
    assert elevated == [(path, "/S /UPDATE=7")]


@pytest.mark.parametrize(
    ("status", "name", "said"),
    [
        (0x800B0100, "", "not signed"),
        (0, "Somebody Else Ltd", "Somebody Else Ltd"),
        (0x80096010, updater_updates.PUBLISHER_NAME, "does not hold"),
    ],
    ids=["unsigned", "stranger", "tampered"],
)
def test_an_installer_that_is_not_the_publishers_is_deleted_and_never_run(
    tmp_path, elevated, signed_by, status, name, said
) -> None:
    """Its checksum matched: the sums file and the installer came from the same host, so a
    replaced release replaces both. The signature is what says who built it."""
    path, digest = a_downloaded_installer(tmp_path)
    signed_by(status, name)
    attempt = updater.start_install(path, digest, version=SIGNED, pid=7)
    assert not attempt.started and attempt.discarded
    assert said in attempt.message and "deleted" in attempt.message
    assert not pathlib.Path(path).exists()
    assert elevated == []


def test_a_signature_that_cannot_be_read_keeps_the_file_and_runs_nothing(
    tmp_path, elevated, monkeypatch
) -> None:
    path, digest = a_downloaded_installer(tmp_path)

    def unreadable(path: str) -> tuple[int, str, str]:
        raise OSError("wintrust.dll could not be loaded")

    monkeypatch.setattr(updater, "_read_signature", unreadable)
    attempt = updater.start_install(path, digest, version=SIGNED, pid=7)
    assert not attempt.started and not attempt.discarded
    assert "wintrust" in attempt.message
    assert pathlib.Path(path).exists()
    assert elevated == []


def test_the_signature_is_read_after_the_checksum_not_instead_of_it(
    tmp_path, elevated, signed_by
) -> None:
    path, digest = a_downloaded_installer(tmp_path)
    pathlib.Path(path).write_bytes(PAYLOAD + b" swapped")
    asked = signed_by(0, updater_updates.PUBLISHER_NAME)
    attempt = updater.start_install(path, digest, version=SIGNED, pid=7)
    assert not attempt.started and "changed after it was checked" in attempt.message
    assert asked == []


def test_a_release_before_the_first_signed_one_never_has_its_signature_read(
    tmp_path, elevated, monkeypatch
) -> None:
    path, digest = a_downloaded_installer(tmp_path)
    monkeypatch.setattr(updater, "_read_signature", lambda p: pytest.fail("read a signature"))
    assert updater.start_install(path, digest, version=OLD, pid=7).started


def test_the_window_installs_naming_the_release_it_announced(window, tmp_path, monkeypatch) -> None:
    a_window_with_the_update_downloaded(window, tmp_path, monkeypatch)
    seen: list[str] = []
    monkeypatch.setattr(window, "_offer_to_save", lambda: True)
    monkeypatch.setattr(
        updater,
        "start_install",
        lambda p, d, *, version: seen.append(version) or updater.InstallAttempt(False, "no"),
    )
    window._on_update_install()
    assert seen == [NEXT_RELEASE.version]


def test_the_signature_check_is_not_loaded_at_start_up() -> None:
    """ctypes and the two DLLs are for the click that installs, not for every start."""
    import subprocess

    src = pathlib.Path(__file__).resolve().parents[1] / "src"
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, perfboard_studio.ui.main\n"
            "print('perfboard_studio.ui.authenticode' in sys.modules)",
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(src), "QT_QPA_PLATFORM": "offscreen"},
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "False"


@pytest.mark.skipif(sys.platform != "win32", reason="WinVerifyTrust is Windows'")
def test_the_real_check_calls_a_file_with_no_signature_unsigned(tmp_path) -> None:
    """The one test that reaches WinVerifyTrust: on a file nobody signed, so the structures
    handed to it are read the way Windows lays them out, and the answer is the unsigned one."""
    from perfboard_studio.ui.authenticode import read_signature

    plain = tmp_path / "PerfboardStudio_9.9.9_Setup.exe"
    plain.write_bytes(PAYLOAD)
    found = read_signature(str(plain))
    assert updater_updates.signature_verdict(found.status, "", "") == "unsigned"
    assert found.common_name == "" and found.thumbprint == ""


def test_the_one_call_that_runs_an_installer_is_called_from_nowhere_else() -> None:
    """Read from the source: `_run_elevated` is the only way out, and `start_install` its only caller."""
    source = pathlib.Path(updater.__file__).read_text(encoding="utf-8")
    assert source.count("os.startfile(") == 1
    assert source.count("_run_elevated(") == 2, "its definition and start_install's one call"
    for other in ("subprocess", "os.system", "QProcess"):
        assert other not in source, other
    assert "start_install(" not in source.replace("def start_install(", "")


def test_a_verified_download_keeps_the_digest_it_matched(tmp_path, downloads) -> None:
    digest = hashlib.sha256(PAYLOAD).hexdigest()
    release = a_local_release(tmp_path, sums=f"{digest}  PerfboardStudio_0.8.0_Setup.exe\n")
    checker, outcome = start_download(release)
    try:
        pump(lambda: bool(outcome))
        assert checker.verified_digest == digest
    finally:
        dispose(checker)


def test_an_unverified_download_has_no_digest_to_install_on(tmp_path, downloads) -> None:
    checker, outcome = start_download(a_local_release(tmp_path, sums=None))
    try:
        pump(lambda: bool(outcome))
        assert checker.verified_digest is None
    finally:
        dispose(checker)


def test_the_strip_offers_install_only_for_a_verified_download_that_can_install(window) -> None:
    bar = window.update_bar
    bar.show_downloaded("/tmp/x.exe", True, can_install=True)
    assert bar.act_install.isVisibleTo(bar) and bar.act_reveal.isVisibleTo(bar)
    bar.show_downloaded("/tmp/x.exe", False, can_install=True)
    assert not bar.act_install.isVisibleTo(bar), "no published checksum, no one-click install"
    bar.show_downloaded("/tmp/x.exe", True, can_install=False)
    assert not bar.act_install.isVisibleTo(bar), "macOS, AppImage and pip keep the file"


def test_a_refused_install_can_be_tried_again_but_a_deleted_file_cannot(window) -> None:
    bar = window.update_bar
    bar.show_install_problem("Windows did not give permission.", retry=True)
    assert bar.act_install.isVisibleTo(bar)
    bar.show_install_problem("it was deleted", retry=False)
    assert not bar.act_install.isVisibleTo(bar) and bar.act_notes.isVisibleTo(bar)


def test_a_source_run_is_never_offered_the_install(monkeypatch) -> None:
    """Under pytest nothing is frozen, so the answer is no whatever the registry says."""
    monkeypatch.setattr(updater, "registered_install_dir", lambda: str(pathlib.Path(sys.executable).parent))
    assert updater.can_install_in_place() is False


# ---------------------------------------------------------------------------
# The release notes, in the window
# ---------------------------------------------------------------------------

NOTES = "## 0.8.0\n\n- **Automatic updates.** The installers can now say so.\n\nSee [the guide](https://example.org/guide).\n"


def a_notes_dialog(action: str = ""):
    release = Release(version="0.8.0", tag="v0.8.0", url="https://example.org/r", notes=NOTES)
    return updater.ReleaseNotesDialog(release, action=action)


def test_the_notes_are_shown_as_markdown_not_as_source(window) -> None:
    dialog = a_notes_dialog()
    text = dialog.browser.toPlainText()
    assert "Automatic updates." in text
    assert "**" not in text and "##" not in text
    assert "0.8.0" in dialog.windowTitle()


def test_a_release_with_no_notes_says_so(window) -> None:
    release = Release(version="0.8.0", tag="v0.8.0", url="x")
    dialog = updater.ReleaseNotesDialog(release, action="")
    assert dialog.browser.toPlainText() == "This release carries no notes."


def test_a_web_link_in_the_notes_opens_in_the_browser_and_a_file_link_does_not(
    window, _nothing_reaches_the_desktop
) -> None:
    from PySide6.QtCore import QUrl

    dialog = a_notes_dialog()
    dialog._on_link(QUrl("https://example.org/guide"))
    dialog._on_link(QUrl("file:///C:/Windows/System32/cmd.exe"))
    dialog._on_link(QUrl("javascript:alert(1)"))
    assert _nothing_reaches_the_desktop == ["https://example.org/guide"]
    assert dialog.browser.openLinks() is False, "the widget itself follows nothing"


def test_the_notes_dialog_carries_the_action_the_strip_would(window) -> None:
    install = a_notes_dialog("install")
    seen: list[str] = []
    install.installRequested.connect(lambda: seen.append("install"))
    install.act_action.click()
    assert seen == ["install"] and install.act_action.text() == "Install and Restart"

    download = a_notes_dialog("download")
    download.downloadRequested.connect(lambda: seen.append("download"))
    download.act_action.click()
    assert seen == ["install", "download"]

    assert a_notes_dialog("").act_action.isHidden()


def test_open_on_github_still_goes_to_the_release_page(window, _nothing_reaches_the_desktop) -> None:
    dialog = a_notes_dialog()
    dialog.act_web.click()
    assert _nothing_reaches_the_desktop == ["https://example.org/r"]


# ---------------------------------------------------------------------------
# The window: the pill, the card and Install and Restart
#
# As above, nothing here runs an installer: `updater._run_elevated` or
# `updater.start_install` is replaced before any click that could reach it.
# ---------------------------------------------------------------------------


@pytest.fixture
def an_installer_exists(monkeypatch):
    """This build is one the project publishes an installer for (a source run is not)."""
    monkeypatch.setattr(updater, "installable_asset", lambda release: release.assets[0])


def a_window_with_the_update_downloaded(window, tmp_path, monkeypatch, *, can_install=True):
    """The state after a verified download, without a transfer."""
    path, digest = a_downloaded_installer(tmp_path)
    window._on_update_checked(NEXT_RELEASE)
    window._checker().verified_digest = digest
    monkeypatch.setattr(updater, "can_install_in_place", lambda: can_install)
    window._on_update_downloaded(path, True)
    return path, digest


def test_a_newer_release_shows_a_pill_in_the_header_and_a_card_on_home(window, an_installer_exists) -> None:
    home = window._make_home()
    assert window.header.update_pill.isHidden() and home.update_card.isHidden()
    window._on_update_checked(NEXT_RELEASE)
    assert not window.header.update_pill.isHidden()
    assert "0.8.0" in window.header.update_pill.text()
    assert not home.update_card.isHidden()
    assert "0.8.0" in home.update_headline.text()
    assert "Automatic updates" in home.update_detail.text()
    assert home.update_action.text() == "Download" and not home.update_action.isHidden()


def test_hiding_the_release_takes_the_pill_and_the_card_with_it(window) -> None:
    home = window._make_home()
    window._on_update_checked(NEXT_RELEASE)
    window._on_update_dismissed()
    assert window.header.update_pill.isHidden() and home.update_card.isHidden()


def test_over_home_the_card_says_the_release_and_the_strip_does_not_say_it_again(
    window, an_installer_exists
) -> None:
    """The release-candidate sitting: over Home the strip and Home's card said "0.8.0 is
    available" one above the other, and the first question was why there were two. With
    Home in front the card says it alone; with the board in front the strip says it -- an
    announcement made while Home was showing comes back on leaving it. Hide on either
    hides both."""
    home = window._make_home()
    window.show_home(home)
    window._on_update_checked(NEXT_RELEASE)
    assert not home.update_card.isHidden()
    assert window.update_strip.isHidden() and not window.update_bar.isHidden()
    assert home.update_status.isHidden() and "Automatic updates" in home.update_detail.text()

    window.leave_home()
    assert not window.update_strip.isHidden()
    window.show_home(home)
    assert window.update_strip.isHidden()

    window.leave_home()
    window._on_update_dismissed()
    assert window.update_strip.isHidden() and home.update_card.isHidden()
    window.show_home(home)
    assert window.update_strip.isHidden() and home.update_card.isHidden()


def _install_buttons_on_screen(window) -> list[object]:
    from PySide6.QtWidgets import QPushButton

    return [
        button
        for button in window.findChildren(QPushButton)
        if button.text() == "Install and Restart" and button.isVisibleTo(window)
    ]


def test_over_home_the_card_is_the_one_notice_from_download_to_a_refused_install(
    window, tmp_path, monkeypatch, an_installer_exists, _nothing_reaches_the_desktop
) -> None:
    """The release-candidate sitting, again: a refused Install and Restart put the strip
    up over Home -- "The update was not installed." with Install and Restart -- above the
    card's "0.8.0 is available" with Install and Restart: two notices, two buttons. Over
    Home the card says every state now, the download's progress with Cancel, the file
    landed with Show the File, a failure and a refusal with the button that tries again,
    and the strip waits for Home to go."""
    home = window._make_home()
    window.show_home(home)
    window._on_update_checked(NEXT_RELEASE)

    # A download started from the card: its progress is on the card. No transfer starts.
    window._checker().download = lambda release, asset: None
    window._on_update_surface_action()
    assert window._update_busy and window.update_strip.isHidden()
    assert not home.update_progress.isHidden() and not home.update_cancel.isHidden()
    assert home.update_action.isHidden()
    window._checker().downloadProgress.emit(3 * 1024 * 1024, 8 * 1024 * 1024)
    assert home.update_progress.value() == 3 * 1024 * 1024
    assert home.update_progress.maximum() == 8 * 1024 * 1024
    assert home.update_detail.text() == window.update_bar.detail.text()
    assert "3 of 8 MB" in home.update_detail.text()
    home.update_cancel.click()
    assert not window._update_busy and home.update_progress.isHidden()
    assert home.update_action.text() == "Download" and not home.update_action.isHidden()

    window._on_update_download_failed("the connection was reset")
    assert window.update_strip.isHidden()
    assert home.update_status.text() == "The update could not be downloaded."
    assert home.update_status.property("tone") == "danger"
    assert home.update_detail.text() == "the connection was reset"
    assert home.update_action.text() == "Download", "the card's button tries again"

    # Downloaded and verified: Install and Restart and Show the File, on the card.
    path, _ = a_window_with_the_update_downloaded(window, tmp_path, monkeypatch)
    assert window.update_strip.isHidden()
    assert home.update_status.text() == "The update is downloaded and its checksum matched."
    assert home.update_status.property("tone") == "text"
    assert not home.update_reveal.isHidden() and home.update_cancel.isHidden()
    home.update_reveal.click()
    assert _nothing_reaches_the_desktop[-1] == path
    assert _install_buttons_on_screen(window) == [home.update_action]

    # Windows' prompt refused: said on the card, with the one button to try again.
    monkeypatch.setattr(window, "_offer_to_save", lambda: True)
    monkeypatch.setattr(window, "close", lambda: pytest.fail("closed on a refusal"))
    refusal = "Windows did not give permission, so nothing was installed."
    monkeypatch.setattr(updater, "start_install", lambda p, d, **_: updater.InstallAttempt(False, refusal))
    window._on_update_install()
    assert window.update_strip.isHidden(), "no second notice over Home"
    assert home.update_status.text() == "The update was not installed."
    assert home.update_status.property("tone") == "danger"
    assert home.update_detail.text() == refusal
    assert not home.update_reveal.isHidden()
    assert _install_buttons_on_screen(window) == [home.update_action]

    # Leaving Home brings the strip back as it stands.
    window.leave_home()
    assert not window.update_strip.isHidden()
    assert window.update_bar.headline.text() == "The update was not installed."
    assert _install_buttons_on_screen(window) == [window.update_bar.act_install]
    window.show_home(home)
    assert window.update_strip.isHidden()


def test_closing_the_strip_after_a_download_keeps_the_way_to_install(
    window, tmp_path, monkeypatch
) -> None:
    home = window._make_home()
    a_window_with_the_update_downloaded(window, tmp_path, monkeypatch)
    assert home.update_action.text() == "Install and Restart"
    window._on_update_closed()
    assert not window.header.update_pill.isHidden(), "closing the strip is not hiding the version"
    assert window._update_action() == "install"


def test_while_a_download_runs_no_surface_offers_to_start_another(window, an_installer_exists) -> None:
    home = window._make_home()
    window._on_update_checked(NEXT_RELEASE)
    window._update_busy = True
    window._refresh_update_surfaces()
    assert window._update_action() == "" and home.update_action.isHidden()
    window._on_update_download_failed("the connection was reset")
    assert window._update_action() == "download" and not home.update_action.isHidden()


def test_a_build_that_cannot_install_itself_is_never_offered_the_install(
    window, tmp_path, monkeypatch
) -> None:
    a_window_with_the_update_downloaded(window, tmp_path, monkeypatch, can_install=False)
    assert window._update_action() == ""
    assert not window.update_bar.act_install.isVisibleTo(window.update_bar)


def test_install_and_restart_asks_about_unsaved_work_then_runs_then_closes(
    window, tmp_path, monkeypatch
) -> None:
    path, digest = a_window_with_the_update_downloaded(window, tmp_path, monkeypatch)
    order: list[str] = []
    monkeypatch.setattr(window, "_offer_to_save", lambda: order.append("asked") or True)
    monkeypatch.setattr(
        updater,
        "start_install",
        lambda p, d, **_: order.append(f"install {p == path} {d == digest}") or updater.InstallAttempt(True),
    )
    monkeypatch.setattr(
        window, "close", lambda: order.append(f"close flag={window._closing_for_update}")
    )
    window._on_update_install()
    assert order == ["asked", "install True True", "close flag=True"]
    assert window._closing_for_update is False, "the flag does not outlive the close"


def test_cancelling_the_unsaved_work_question_installs_nothing(
    window, tmp_path, monkeypatch
) -> None:
    a_window_with_the_update_downloaded(window, tmp_path, monkeypatch)
    ran: list[str] = []
    monkeypatch.setattr(window, "_offer_to_save", lambda: False)
    monkeypatch.setattr(updater, "start_install", lambda p, d, **_: ran.append("install"))
    monkeypatch.setattr(window, "close", lambda: ran.append("close"))
    window._on_update_install()
    assert ran == []


def test_a_refused_elevation_prompt_leaves_the_window_open(window, tmp_path, monkeypatch) -> None:
    a_window_with_the_update_downloaded(window, tmp_path, monkeypatch)
    closed: list[str] = []
    monkeypatch.setattr(window, "_offer_to_save", lambda: True)
    monkeypatch.setattr(window, "close", lambda: closed.append("close"))
    monkeypatch.setattr(
        updater,
        "start_install",
        lambda p, d, **_: updater.InstallAttempt(False, "Windows did not give permission."),
    )
    window._on_update_install()
    assert closed == []
    assert window.update_bar.act_install.isVisibleTo(window.update_bar), "it can be tried again"
    assert window._update_action() == "install"


def test_a_swapped_installer_is_dropped_and_the_download_can_be_made_again(
    window, tmp_path, monkeypatch, an_installer_exists
) -> None:
    path, _ = a_window_with_the_update_downloaded(window, tmp_path, monkeypatch)
    pathlib.Path(path).write_bytes(b"not what was checked")
    monkeypatch.setattr(window, "_offer_to_save", lambda: True)
    monkeypatch.setattr(updater, "_run_elevated", lambda p, a: pytest.fail("ran a swapped file"))
    window._on_update_install()
    assert not pathlib.Path(path).exists()
    assert window._downloaded_update is None
    assert window._update_action() == "download"
    assert not window.update_bar.act_install.isVisibleTo(window.update_bar)


def test_install_waits_while_the_planner_runs(window, tmp_path, monkeypatch) -> None:
    a_window_with_the_update_downloaded(window, tmp_path, monkeypatch)
    window._planner_running = True
    try:
        monkeypatch.setattr(window, "_offer_to_save", lambda: pytest.fail("asked mid-plan"))
        monkeypatch.setattr(updater, "start_install", lambda p, d, **_: pytest.fail("ran mid-plan"))
        window._on_update_install()
    finally:
        window._planner_running = False


def test_a_close_for_the_update_does_not_ask_about_unsaved_work_a_second_time(
    window, monkeypatch
) -> None:
    from PySide6.QtGui import QCloseEvent

    monkeypatch.setattr(window, "_offer_to_save", lambda: pytest.fail("asked twice"))
    window._closing_for_update = True
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted()
    window._closing_for_update = False


def test_what_changed_opens_the_notes_in_the_window_not_the_browser(
    window, tmp_path, monkeypatch, _nothing_reaches_the_desktop
) -> None:
    a_window_with_the_update_downloaded(window, tmp_path, monkeypatch)
    window._on_update_notes()
    dialog = window._notes_dialog
    assert dialog is not None and dialog.isVisible()
    assert _nothing_reaches_the_desktop == []
    assert dialog.act_action.text() == "Install and Restart"
    dialog.close()


def test_the_pill_opens_the_notes(window, an_installer_exists, _nothing_reaches_the_desktop) -> None:
    window._on_update_checked(NEXT_RELEASE)
    window.header.update_pill.click()
    assert window._notes_dialog is not None and window._notes_dialog.isVisible()
    assert window._notes_dialog.act_action.text() == "Download"
    window._notes_dialog.close()


# ---------------------------------------------------------------------------
# Follow-ups from review: one notes dialog that keeps up, Home's text as text, the feed override
# ---------------------------------------------------------------------------


def test_the_notes_dialog_is_one_and_follows_the_download(
    window, tmp_path, monkeypatch, an_installer_exists, _nothing_reaches_the_desktop
) -> None:
    window._on_update_checked(NEXT_RELEASE)
    window._on_update_notes()
    first = window._notes_dialog
    assert first is not None and first.act_action.text() == "Download"
    window._on_update_notes()
    assert window._notes_dialog is first, "a second click raises the dialog, it does not stack another"
    path, digest = a_downloaded_installer(tmp_path)
    window._checker().verified_digest = digest
    monkeypatch.setattr(updater, "can_install_in_place", lambda: True)
    window._on_update_downloaded(path, True)
    assert first.act_action.text() == "Install and Restart", "its button is not left on Download"
    window._update_busy = True
    window._refresh_update_surfaces()
    assert first.act_action.isHidden(), "and is gone while a download runs"
    first.close()


def test_the_dialog_button_does_what_it_says_now(window) -> None:
    dialog = a_notes_dialog("download")
    seen: list[str] = []
    dialog.installRequested.connect(lambda: seen.append("install"))
    dialog.downloadRequested.connect(lambda: seen.append("download"))
    dialog.set_action("install")
    dialog.act_action.click()
    assert seen == ["install"]


def test_home_shows_the_summary_as_text_and_wraps_it(window) -> None:
    from PySide6.QtCore import Qt

    home = window._make_home()
    home.set_update("0.8.0", summary="a <b>bold</b> claim · another", action="")
    assert home.update_detail.textFormat() == Qt.TextFormat.PlainText
    assert home.update_detail.wordWrap()
    assert "<b>bold</b>" in home.update_detail.text()


def test_the_feed_can_be_pointed_elsewhere_for_trying_the_whole_flow(monkeypatch) -> None:
    from perfboard_studio.updates import RELEASES_API_URL

    monkeypatch.delenv(updater.RELEASES_URL_VARIABLE, raising=False)
    assert updater.releases_url() == RELEASES_API_URL
    monkeypatch.setenv(updater.RELEASES_URL_VARIABLE, "file:///tmp/feed.json")
    assert updater.releases_url() == "file:///tmp/feed.json"
    monkeypatch.setenv(updater.RELEASES_URL_VARIABLE, "  ")
    assert updater.releases_url() == RELEASES_API_URL


# ---------------------------------------------------------------------------
# The strip is as tall as what it says, over a board as over Home
# ---------------------------------------------------------------------------


def _settle() -> None:
    for _ in range(5):
        QApplication.processEvents()


def _strip_states(bar: updater.UpdateBar):  # type: ignore[no-untyped-def]
    """Every state the strip has, each put up the way the window puts it up."""
    yield "available", lambda: bar.announce(NEXT_RELEASE, "0.7.0", downloadable=True)
    yield "downloading", lambda: bar.show_progress(300_000, 1_000_000)
    yield "downloaded", lambda: bar.show_downloaded("C:/Downloads/Setup.exe", True, can_install=True)
    yield "not installed", lambda: bar.show_install_problem(
        "Windows did not give permission, so nothing was installed.", retry=True
    )
    yield "changed and deleted", lambda: bar.show_install_problem(
        "The installer changed after it was checked, so it was deleted and nothing was installed.",
        retry=False,
    )
    yield "download failed", lambda: bar.show_failure("the connection was reset")


@pytest.mark.parametrize("announced_first", [True, False])
def test_over_a_board_the_strip_keeps_its_height_and_the_panels_keep_the_window(
    window, announced_first: bool
) -> None:
    """An RC on a 1920 x 1032 window: the strip up and an example opened, and the strip
    filled y 85-810 with the board pressed into 150 px at the bottom -- in the release's
    state and again in "not installed". The middle of the window was capped at no height
    once the panels opened, and the top dock area took what the side panels' row could not.
    Every state, the strip announced before the example and after it."""
    from perfboard_studio.ui.main import example_paths

    window.resize(1920, 1032)
    window.show()
    _settle()
    example = next(path for path in example_paths() if path.stem == "ne555-astable")
    if announced_first:
        window._on_update_checked(NEXT_RELEASE)
        _settle()
    window.on_open_example(example)
    _settle()
    if not announced_first:
        window._on_update_checked(NEXT_RELEASE)
        _settle()
    strip, bar = window.update_strip, window.update_bar
    for state, put_up in _strip_states(bar):
        put_up()
        _settle()
        assert strip.isVisible(), state
        assert strip.height() == strip.sizeHint().height(), state
        assert window.dock_board.height() > window.height() * 0.6, state


def test_a_strip_saved_tall_comes_back_as_tall_as_what_it_says(window) -> None:
    """A layout saved while the strip had swallowed the window is on the machines that ran
    the release candidate; given that height again, it keeps its own."""
    from PySide6.QtCore import Qt

    window.resize(1920, 1032)
    window.show()
    window._on_update_checked(NEXT_RELEASE)
    _settle()
    window.resizeDocks([window.update_strip], [700], Qt.Orientation.Vertical)
    _settle()
    restored = window.saveState()
    window.restoreState(restored)
    _settle()
    assert window.update_strip.height() == window.update_strip.sizeHint().height()
