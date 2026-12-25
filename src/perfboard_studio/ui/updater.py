"""The host side of the update check: the network, the disk, the clock and the strip.

``updates.py`` holds every decision -- which release is newer, which file suits this
machine, what the release notes say -- and holds no I/O at all. This module is the other
half: it fetches the feed, downloads the installer, hashes what it wrote, remembers when
it last looked, and puts one dismissible strip above the board. Split that way for the
reason the rest of the engine is: the interesting failures are in the deciding, and a
test should be able to reach them by handing a function a string rather than by standing
up a web server.

IT INSTALLS ON ONE PLATFORM, AND ONLY ON A CLICK. The downloaded file is verified against
the published checksum and put in the user's Downloads folder. On a Windows Setup.exe
build whose checksum matched, the strip then offers "Install and Restart": on that click
the window asks about unsaved work as it always does, the file is hashed AGAIN (it has
been sitting in a folder that anything the user runs can write to), its signature is
checked to be this project's publisher's (``ui/authenticode.py``), and the installer is
run through Windows' own elevation prompt with ``/S /UPDATE=<pid>`` -- see
``start_install``. The installer waits for this process to end and opens the new version
itself. Everywhere else it still stops at the download and the last click is the user's:
a macOS bundle swap in /Applications and an overwritten running AppImage have no silent
switch and no way back, and a pip install updates with pip. Nothing here runs without the
click, and the elevation prompt is Windows asking, not this program deciding.

QtNetwork rather than ``urllib``, for two reasons that are both about the frozen build.
Qt uses the platform's own TLS -- Schannel on Windows, the system store on macOS -- so
there is no CA bundle to forget to pack, which is the classic way a PyInstaller build
fails at exactly the point a developer machine cannot reproduce. And the download is
asynchronous without a thread, so a three hundred megabyte installer arrives with a
progress bar and a working Cancel instead of a frozen window.

NOTHING HERE RUNS BY ITSELF. The checker is created when a check is asked for -- from the
Help menu, or once a day from ``main()`` after the window is up -- and never from a
window's constructor. That is what keeps the test suite, which builds a great many
windows, entirely off the network.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import platform
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontMetrics, QResizeEvent
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..updates import (
    CHECKSUM_ASSET,
    RELEASES_API_URL,
    Asset,
    Release,
    asset_for,
    expected_digest,
    highlights,
    installer_arguments,
    installs_in_place,
    is_web_link,
    newer_release,
    parse_releases,
    requires_signature,
    signature_verdict,
)
from ..version import __version__
from . import loadproblem, theme
from .downloadmeter import DownloadMeter, percent_label, percent_text
from .i18n import t

#: The session store's keys, kept here rather than in ``main.py`` with the window's own
#: because they are this module's business -- but read and written through a QSettings
#: the caller passes in, so that ``main.app_settings()`` stays the one store and the test
#: suite's temporary one reaches here too.
CHECK_AUTOMATICALLY_KEY = "updates/checkAutomatically"
LAST_CHECKED_KEY = "updates/lastChecked"
SKIPPED_VERSION_KEY = "updates/skippedVersion"

#: No bytes for this long and the transfer is over. Qt applies it per transfer as an
#: inactivity timeout rather than a deadline, so a slow download is not punished for
#: being slow -- only a dead one is.
TRANSFER_TIMEOUT_MS = 30_000


def now_iso() -> str:
    """The current time, stamped by the host. See ``updates.py`` on why not there."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def stored_preference(settings: Any) -> bool | None:
    """Whether automatic checks are on, or ``None`` for "nobody has been asked yet".

    Three states and not two, because the difference matters exactly once: on first run
    the application asks, and it must be able to tell "not yet asked" from "asked, and
    told no". QSettings has no tri-state, and on Windows it is the registry, which does
    not keep a bool a bool -- so this compares the stored text rather than trusting
    ``value(..., type=bool)`` to survive the round trip.
    """
    raw = settings.value(CHECK_AUTOMATICALLY_KEY, None)
    if raw is None:
        return None
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def remember_preference(settings: Any, enabled: bool) -> None:
    settings.setValue(CHECK_AUTOMATICALLY_KEY, "true" if enabled else "false")


def last_checked(settings: Any) -> str | None:
    raw = settings.value(LAST_CHECKED_KEY, None)
    return None if raw is None else str(raw)


def remember_check(settings: Any, when: str) -> None:
    settings.setValue(LAST_CHECKED_KEY, when)


def skipped_version(settings: Any) -> str:
    """The version the user pressed Hide on, which is not offered again.

    Only the version, not a flag: dismissing 0.8.0 says nothing about 0.9.0, and an
    application that takes one Hide as "never mention updates again" is one that has
    quietly stopped doing the job it was switched on to do.
    """
    raw = settings.value(SKIPPED_VERSION_KEY, "")
    return "" if raw is None else str(raw)


def remember_skip(settings: Any, version: str) -> None:
    settings.setValue(SKIPPED_VERSION_KEY, version)


def download_directory() -> Path:
    """Where a downloaded installer lands: the user's own Downloads folder.

    Not a private cache. A file somebody has to double-click has to be somewhere they can
    find it again after they close this window, and Downloads is the folder every
    platform's file manager already has a shortcut to.
    """
    location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    if location:
        return Path(location)
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TempLocation))


def installable_asset(release: Release) -> Asset | None:
    """The asset for this machine, or ``None`` if this build cannot use one.

    Two ways to get ``None`` and they are one answer to the user -- "here are the notes,
    the download is not for you". Either the project publishes nothing for this platform
    (an Intel Mac), or this is not a packaged build at all: an installer is no use to
    somebody who installed with ``pip``, whose update is ``pip install -U perfboard-studio``.
    """
    if not getattr(sys, "frozen", False):
        return None
    return asset_for(release, platform=sys.platform, machine=platform.machine())


#: Where the Windows installer records the folder it installed into
#: (``packaging/perfboard-studio.nsi``: ``Software\\Medinstech\\Perfboard Studio``).
INSTALL_KEY = "Software\\Medinstech\\Perfboard Studio"

#: The error Windows gives when somebody answers the elevation prompt with No.
ELEVATION_REFUSED = 1223


#: Where the check looks for releases, in place of GitHub's feed. For trying the whole
#: flow -- check, download, verify, install -- against a release nobody published: a local
#: server or a ``file:`` URL holding a feed in GitHub's shape, with the assets beside it.
RELEASES_URL_VARIABLE = "PERFBOARD_STUDIO_RELEASES_URL"


def releases_url() -> str:
    """The feed to read: the override if the environment names one, else GitHub's."""
    return os.environ.get(RELEASES_URL_VARIABLE, "").strip() or RELEASES_API_URL


def registered_install_dir() -> str | None:
    """The folder the Windows installer recorded, or ``None`` anywhere it cannot be read.

    The 64-bit view, which is where the installer writes (a 32-bit ``makensis`` build
    would otherwise redirect both of them into the same wrong place).
    """
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, INSTALL_KEY, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        ) as key:
            value, _kind = winreg.QueryValueEx(key, "Install_Dir")
    except OSError:
        return None
    return str(value) or None


def can_install_in_place() -> bool:
    """Whether this running copy may be offered "Install and Restart".

    The decision is ``updates.installs_in_place``; this only gathers what it is decided
    from, so that none of it needs a registry or a frozen build to be tested.
    """
    return installs_in_place(
        platform=sys.platform,
        frozen=bool(getattr(sys, "frozen", False)),
        exe_dir=str(Path(sys.executable).parent),
        install_dir=registered_install_dir(),
    )


def file_digest(path: Path) -> str:
    """The SHA-256 of a file, read in pieces: an installer is hundreds of megabytes."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class InstallAttempt:
    """What running the installer came to, for the strip to say."""

    started: bool
    message: str = ""
    #: The file was deleted rather than run. There is nothing to retry with.
    discarded: bool = False


def _run_elevated(path: str, arguments: str) -> None:
    """Ask Windows to run ``path`` with administrator rights. The ONE call that runs it.

    ``os.startfile`` with the ``runas`` verb is ShellExecute: the elevation prompt is
    Windows' own, shows the verified publisher (releases from ``FIRST_SIGNED_VERSION`` on
    are signed) and can be refused. A function on its own so that a test replaces exactly
    this and nothing else -- no suite should ever run an installer.
    """
    if sys.platform != "win32":
        raise OSError("Install and Restart is for the Windows installer only.")
    os.startfile(path, "runas", arguments)


def _read_signature(path: str) -> tuple[int, str, str]:
    """``WinVerifyTrust``'s status for ``path``, and its signer's common name and thumbprint.

    On its own so that a test replaces exactly this: no suite signs anything, and the
    ``ctypes`` behind it is loaded here, on the click, and never at start-up.
    """
    from .authenticode import read_signature

    found = read_signature(path)
    return found.status, found.common_name, found.thumbprint


def _signature_refusal(path: str) -> tuple[str, bool] | None:
    """Why the installer at ``path`` may not run, and whether it is deleted; ``None`` if it may."""
    try:
        status, name, thumbprint = _read_signature(path)
    except OSError as err:
        return t("The installer's signature could not be checked: {error}").format(error=err), False
    verdict = signature_verdict(status, name, thumbprint)
    if verdict == "trusted":
        return None
    if verdict == "unsigned":
        return t("The installer is not signed, so it was deleted and nothing was installed."), True
    if verdict == "stranger":
        return (
            t(
                "The installer is signed by {signer}, not by this program's publisher, so it "
                "was deleted and nothing was installed."
            ).format(signer=name or thumbprint),
            True,
        )
    return (
        t("The installer's signature does not hold, so it was deleted and nothing was installed."),
        True,
    )


def start_install(
    path: str, expected: str, *, version: str, pid: int | None = None
) -> InstallAttempt:
    """Run the verified installer, as the last thing this process does.

    Four refusals before anything runs, each one a thing that cannot be taken back:

    * The file is no longer there.
    * The file does not hash to what was verified when it was downloaded. It has been in
      the Downloads folder since, where anything the user ran could have replaced it; the
      checksum worth anything is the one taken just before it is run. It is DELETED, for
      the reason a failed download is.
    * From ``FIRST_SIGNED_VERSION`` on (``version`` is the release being installed), the
      file is not signed, or its signature does not hold, or it holds and is somebody
      else's. The checksum came from the same host as the file, so it proves the transfer
      and not who built it; the signature is the half that does. DELETED as well.
    * Windows says no. The prompt is refused and nothing is installed -- the window stays
      open, because this returns before anything closed it.

    ``pid`` is this process unless a test says otherwise: the installer waits for it.
    """
    target = Path(path)
    if not target.is_file():
        return InstallAttempt(False, t("The installer is no longer where it was saved."), True)
    try:
        found = file_digest(target)
    except OSError as err:
        return InstallAttempt(False, t("Could not read the installer: {error}").format(error=err))
    if found != expected:
        with contextlib.suppress(OSError):
            target.unlink(missing_ok=True)
        return InstallAttempt(
            False,
            t(
                "The installer changed after it was checked, so it was deleted and "
                "nothing was installed."
            ),
            True,
        )
    if requires_signature(version):
        refusal = _signature_refusal(str(target))
        if refusal is not None:
            message, discard = refusal
            if discard:
                with contextlib.suppress(OSError):
                    target.unlink(missing_ok=True)
            return InstallAttempt(False, message, discard)
    try:
        _run_elevated(str(target), installer_arguments(os.getpid() if pid is None else pid))
    except OSError as err:
        if getattr(err, "winerror", None) == ELEVATION_REFUSED:
            return InstallAttempt(
                False, t("Windows did not give permission, so nothing was installed.")
            )
        return InstallAttempt(
            False, t("The installer could not be started: {error}").format(error=err)
        )
    return InstallAttempt(True)


def checksum_asset(release: Release) -> Asset | None:
    for asset in release.assets:
        if asset.name.strip().lower() == CHECKSUM_ASSET.lower():
            return asset
    return None


def _request(url: str, *, json: bool = False) -> QNetworkRequest:
    """One outgoing request, with the headers GitHub asks callers for.

    The user agent is not decoration: the API answers 403 to a request without one. It
    names the version so that a release that breaks the check can be told apart in a log
    from one that does not.
    """
    request = QNetworkRequest(QUrl(url))
    request.setRawHeader(b"User-Agent", f"Perfboard Studio/{__version__}".encode())
    if json:
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setRawHeader(b"X-GitHub-Api-Version", b"2022-11-28")
    request.setAttribute(
        QNetworkRequest.Attribute.RedirectPolicyAttribute,
        QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy,
    )
    return request


class UpdateChecker(QObject):
    """Asks GitHub what the newest release is, and fetches it if asked to.

    Every outcome is a signal and none of them is an exception: an update check that
    interrupts somebody's work to report that a network is down has misunderstood its own
    importance. The window shows a failure only for a check the user asked for by hand.
    """

    #: A newer release, or None for "nothing newer" -- both are a finished check.
    checked = Signal(object)
    #: The check could not be made: no network, a captive portal, a rate limit.
    checkFailed = Signal(str)
    downloadProgress = Signal(int, int)
    #: The finished file, and whether its SHA-256 matched the published one.
    downloaded = Signal(str, bool)
    downloadFailed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._manager = QNetworkAccessManager(self)
        self._manager.setTransferTimeout(TRANSFER_TIMEOUT_MS)
        self._reply: QNetworkReply | None = None
        self._file: Any = None
        self._hash: Any = None
        self._target: Path | None = None
        self._expected: str | None = None
        self._cancelled = False
        #: The digest the last finished download matched, or ``None``: not finished, or
        #: nothing was published to match. The one-click install runs only on this.
        self.verified_digest: str | None = None

    # -- checking ------------------------------------------------------------

    def check(self, current_version: str, *, allow_prerelease: bool = False) -> None:
        reply = self._manager.get(_request(releases_url(), json=True))
        reply.finished.connect(
            lambda: self._on_feed(reply, current_version, allow_prerelease)
        )

    def _on_feed(self, reply: QNetworkReply, current: str, allow_prerelease: bool) -> None:
        reply.deleteLater()
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self.checkFailed.emit(reply.errorString())
            return
        try:
            releases = parse_releases(bytes(reply.readAll().data()).decode("utf-8", "replace"))
        except ValueError as exc:
            self.checkFailed.emit(str(exc))
            return
        self.checked.emit(newer_release(current, releases, allow_prerelease=allow_prerelease))

    # -- downloading ---------------------------------------------------------

    def download(self, release: Release, asset: Asset) -> None:
        """Fetch ``asset`` into the Downloads folder, checksum first if there is one.

        The sums file is a few hundred bytes and the installer a few hundred megabytes,
        so the small one is fetched first: knowing what the hash should be before
        spending the bandwidth means a mismatch is reported as a mismatch rather than as
        "downloaded, and by the way it is wrong".
        """
        self._cancelled = False
        self.verified_digest = None
        sums = checksum_asset(release)
        if sums is None:
            self._start(asset, expected=None)
            return
        reply = self._manager.get(_request(sums.url))
        reply.finished.connect(lambda: self._on_sums(reply, asset))

    def _on_sums(self, reply: QNetworkReply, asset: Asset) -> None:
        reply.deleteLater()
        if self._cancelled:
            return
        if reply.error() != QNetworkReply.NetworkError.NoError:
            # A missing checksum file is not a reason to refuse the download; it is a
            # reason to say the download was not verified, which is what None means here.
            self._start(asset, expected=None)
            return
        text = bytes(reply.readAll().data()).decode("utf-8", "replace")
        self._start(asset, expected=expected_digest(text, asset.name))

    def _start(self, asset: Asset, *, expected: str | None) -> None:
        directory = download_directory()
        try:
            directory.mkdir(parents=True, exist_ok=True)
            # Written under .part and renamed at the end, so that an interrupted download
            # cannot leave something in Downloads that looks like a working installer.
            self._target = directory / asset.name
            self._file = (directory / f"{asset.name}.part").open("wb")
        except OSError as exc:
            self.downloadFailed.emit(str(exc))
            return
        self._hash = hashlib.sha256()
        self._expected = expected
        reply = self._manager.get(_request(asset.url))
        self._reply = reply
        reply.readyRead.connect(lambda: self._on_chunk(reply))
        reply.downloadProgress.connect(self.downloadProgress.emit)
        reply.finished.connect(lambda: self._on_downloaded(reply))

    def _on_chunk(self, reply: QNetworkReply) -> None:
        if self._file is None:
            return
        data = bytes(reply.readAll().data())
        try:
            self._file.write(data)
        except OSError as err:
            # A disk that fills part-way through 300 MB. Every other outcome in this
            # class is a signal; this write was the one place an exception could reach
            # the event loop, with the .part file left behind because nothing cancelled.
            self.cancel()
            self.downloadFailed.emit(t("Could not write the download: {error}").format(error=loadproblem.reason(err)))
            return
        self._hash.update(data)

    def _on_downloaded(self, reply: QNetworkReply) -> None:
        reply.deleteLater()
        self._reply = None
        partial = self._close_file()
        if self._cancelled:
            self._discard(partial)
            return
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self._discard(partial)
            self.downloadFailed.emit(reply.errorString())
            return
        digest = self._hash.hexdigest() if self._hash is not None else ""
        if self._expected is not None and digest != self._expected:
            # Deleted rather than kept with a warning. A file that fails its checksum is
            # either a truncated download or something this project did not build, and
            # neither is a thing to leave sitting in somebody's Downloads folder named
            # like an installer.
            self._discard(partial)
            self.downloadFailed.emit(
                t("The download did not match its published checksum, so it was deleted.")
            )
            return
        target = self._target
        if partial is None or target is None:  # pragma: no cover - defensive
            self.downloadFailed.emit(t("The download could not be saved."))
            return
        try:
            partial.replace(target)
        except OSError as exc:
            self.downloadFailed.emit(str(exc))
            return
        self.verified_digest = self._expected
        self.downloaded.emit(str(target), self._expected is not None)

    def cancel(self) -> None:
        self._cancelled = True
        if self._reply is not None:
            self._reply.abort()

    def _close_file(self) -> Path | None:
        if self._file is None:
            return None
        name = Path(self._file.name)
        self._file.close()
        self._file = None
        return name

    def _discard(self, partial: Path | None) -> None:
        if partial is None:
            return
        # Suppressed rather than reported: the only realistic failure is the file
        # manager holding the .part file open, and a download that already failed has
        # nothing to gain from a second complaint about its leftovers.
        with contextlib.suppress(OSError):
            partial.unlink(missing_ok=True)


class ElidingLabel(QLabel):
    """A one-line label that ends in an ellipsis rather than at the edge of its box.

    Both of the strip's lines are as long as somebody else felt like making them: the
    second quotes the release notes, and the first can be the full path a download landed
    at. A QLabel does not elide on its own -- it clips, mid word, with nothing to say it
    has done so, which reads as a rendering fault rather than as "there is more, and the
    button beside me opens it".

    ``text()`` returns what was set rather than what is being shown, so that what the
    strip is CARRYING and what happens to fit in today's window stay separate questions.

    The path case is why the mode is a parameter: eliding a file name from the right
    removes the one part of a path somebody is reading it for.
    """

    def __init__(
        self,
        mode: Qt.TextElideMode = Qt.TextElideMode.ElideRight,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._full = ""
        self._mode = mode
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:
        self._full = text
        self._elide()

    def text(self) -> str:
        return self._full

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        width = max(self.width(), 0)
        shown = QFontMetrics(self.font()).elidedText(self._full, self._mode, width)
        super().setText(shown)


#: How much of a transfer its speed is measured over, how much there has to be before one
#: is said, and how often what is said may change: figures that jump with every packet
#: cannot be read.
RATE_WINDOW_S = 6.0
RATE_SETTLE_S = 1.5
RATE_EVERY_S = 1.0
#: No bytes for this long, and there is no speed to say.
STALL_MS = 3000


class TransferRate:
    """How fast a download is going, over its last few seconds. Given its times, so a test
    needs no clock."""

    def __init__(self) -> None:
        self._seen: list[tuple[float, int]] = []
        self._said_at = float("-inf")
        #: Bytes a second as last measured, or ``None`` before there is enough to say.
        self.speed: float | None = None

    def take(self, received: int, now: float) -> float | None:
        if self._seen and received < self._seen[-1][1]:
            # A new download, counted from nothing.
            self._seen.clear()
            self._said_at = float("-inf")
            self.speed = None
        self._seen.append((now, received))
        while len(self._seen) > 2 and now - self._seen[1][0] >= RATE_WINDOW_S:
            self._seen.pop(0)
        began, had = self._seen[0]
        if now - began >= RATE_SETTLE_S and now - self._said_at >= RATE_EVERY_S:
            self.speed = (received - had) / (now - began)
            self._said_at = now
        return self.speed


def rate_text(received: int, total: int, speed: float | None) -> str:
    """" · 6.2 MB/s · 24 s left", or nothing while it is not known."""
    if speed is None or speed < 1024:
        return ""
    fast = speed / (1024 * 1024)
    said = t("{speed:.1f} MB/s").format(speed=fast) if fast < 10 else t("{speed:.0f} MB/s").format(speed=fast)
    if total <= received:
        return f" · {said}"
    left = (total - received) / speed
    # Whole fives under a minute: a last digit counting up and down is noise.
    ahead = (
        t("{minutes} min left").format(minutes=round(left / 60))
        if left >= 90
        else t("{seconds} s left").format(seconds=max(1, round(left) if left < 10 else 5 * round(left / 5)))
    )
    return f" · {said} · {ahead}"


class UpdateBar(QFrame):
    """One strip above the board, from "0.8.0 is out" to "here is the file".

    A strip and not a dialog. An update is news, not a question: a modal box in front of
    a board somebody is in the middle of routing gets dismissed unread, and whichever
    button is under the pointer at the time is the one that gets pressed.
    """

    downloadRequested = Signal()
    notesRequested = Signal()
    dismissed = Signal()
    cancelRequested = Signal()
    #: "Install and Restart", pressed. Only ever offered for a verified download on a
    #: build that can replace itself (``can_install_in_place``).
    installRequested = Signal()
    #: Close the strip and remember nothing -- for the states where there is no version
    #: to skip: the file is already downloaded, or the download failed.
    closeRequested = Signal()
    revealRequested = Signal()
    #: Nothing has come for ``STALL_MS`` of a download that is under way.
    stalled = Signal()
    #: Up or down. The strip puts ITSELF up and down as the check moves through its states,
    #: and whatever contains it has to follow -- see ``main._build_update_strip``, where the
    #: whole toolbar goes when the strip does.
    #:
    #: Emitted from ``setVisible`` rather than from ``showEvent``, which is the trap: Qt
    #: sends no show event to a widget whose parent is hidden, so a strip put up while its
    #: toolbar was down announced nothing and the toolbar stayed down forever.
    visibilityChanged = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # Styled by name in the one stylesheet (``theme.stylesheet``).
        self.setObjectName("updateBar")
        self.setFrameShape(QFrame.Shape.NoFrame)
        # Exactly as tall as what it says, in every state. The strip is the only panel in
        # the window's top dock area, and a frame left to grow lets that area keep any
        # height it was once given -- a layout saved while it had swallowed the window
        # came back that way, with the panels pressed into the bottom fifth.
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.hide()

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 7, 8, 7)
        row.setSpacing(10)

        text = QVBoxLayout()
        text.setSpacing(1)
        # Middle for the headline because the long case is a file path, where the name
        # at the end is the half being read; right for the summary, which is prose.
        self.headline = ElidingLabel(Qt.TextElideMode.ElideMiddle)
        self.headline.setObjectName("updateHeadline")
        self.detail = ElidingLabel(Qt.TextElideMode.ElideRight)
        self.detail.setObjectName("updateDetail")
        text.addWidget(self.headline)
        text.addWidget(self.detail)
        row.addLayout(text, 1)

        self.percent = percent_label()
        row.addWidget(self.percent)
        # Behind all of it, in no layout.
        self.progress = DownloadMeter(self, words=(self.headline, self.detail), end=self.percent)
        self.progress.finished.connect(self.progress.hide)
        self.progress.hide()
        #: A download is under way. Not "the meter is showing": it stays a moment after a
        #: verified file has landed, to say so.
        self.downloading = False
        #: The file has just landed and matched, which the meter is showing or has shown.
        self.landed = False
        self._rate = TransferRate()
        #: Bytes stopped coming: Qt says nothing of it until it gives the transfer up, half
        #: a minute later, and "6.2 MB/s, 24 s left" stood there all the while.
        self._quiet = QTimer(self)
        self._quiet.setSingleShot(True)
        self._quiet.setInterval(STALL_MS)
        self._quiet.timeout.connect(self._on_stalled)

        self.act_download = QPushButton()
        theme.variant(self.act_download, "primary")
        self.act_download.clicked.connect(self.downloadRequested)
        self.act_notes = QPushButton(t("What Changed"))
        self.act_notes.setToolTip(t("Read what this release changes."))
        self.act_notes.clicked.connect(self.notesRequested)
        self.act_reveal = QPushButton(t("Show the File"))
        self.act_reveal.setToolTip(t("Open the folder the installer was saved in."))
        self.act_reveal.clicked.connect(self.revealRequested)
        self.act_cancel = QPushButton(t("Cancel"))
        self.act_cancel.clicked.connect(self.cancelRequested)
        self.act_install = QPushButton(t("Install and Restart"))
        self.act_install.setObjectName("updateInstall")
        theme.variant(self.act_install, "primary")
        self.act_install.setToolTip(
            t(
                "Close this window (asking about unsaved work), run the installer — Windows "
                "asks for permission — and open the new version."
            )
        )
        self.act_install.clicked.connect(self.installRequested)
        self.act_hide = QPushButton(t("Hide"))
        self.act_hide.setToolTip(
            t(
                "Stop mentioning this version. The next one will still be announced when "
                "it is released."
            )
        )
        self.act_hide.clicked.connect(self.dismissed)
        # Hide is a decision about the VERSION ("stop mentioning it"), and it was the only
        # way to close the strip after a download had landed -- so closing it told the
        # application never to mention the release the user had just fetched. Close is
        # a decision about the strip.
        self.act_close = QPushButton(t("Close"))
        self.act_close.clicked.connect(self.closeRequested)
        for button in self._buttons():
            row.addWidget(button)

    def setVisible(self, visible: bool) -> None:
        super().setVisible(visible)
        self.visibilityChanged.emit(visible)

    # -- states --------------------------------------------------------------

    def _buttons(self) -> tuple[QPushButton, ...]:
        return (
            self.act_install,
            self.act_download,
            self.act_notes,
            self.act_reveal,
            self.act_cancel,
            self.act_hide,
            self.act_close,
        )

    def _put_meter_away(self, *, landed: bool = False) -> None:
        """No download is under way. One that has just landed and matched shows it first,
        behind the buttons, which do not move when it goes."""
        self._quiet.stop()
        self.percent.hide()
        was = self.downloading
        self.downloading = False
        self.landed = landed and was
        if self.landed:
            self.progress.finish()
        else:
            self.progress.hide()

    def _show_buttons(self, *visible: QPushButton) -> None:
        for button in self._buttons():
            button.setVisible(button in visible)

    def announce(self, release: Release, current: str, *, downloadable: bool) -> None:
        """Name the release, quote its own summary of itself, offer the one useful button."""
        self.headline.setText(
            t("Perfboard Studio {new} is available — you have {old}.").format(
                new=release.version, old=current
            )
        )
        summary = highlights(release.notes)
        self.detail.setText(" · ".join(summary) if summary else "")
        self.detail.setVisible(bool(summary))
        if downloadable:
            self.act_download.setText(t("Download"))
            self.act_download.setToolTip(
                t("Fetch the installer into your Downloads folder and check it arrived intact.")
            )
        else:
            # Not a packaged build, or a platform this project does not build for. The
            # release page is where both of those are answered, so the button goes there
            # rather than pretending there is a file to fetch.
            self.act_download.setText(t("Open the Download Page"))
            self.act_download.setToolTip(
                t(
                    "There is no installer for this build. If you installed with pip, the "
                    "update is “pip install -U perfboard-studio”; the release page carries "
                    "everything else."
                )
            )
        self._put_meter_away()
        self._show_buttons(self.act_download, self.act_notes, self.act_hide)
        self.show()

    def show_progress(self, received: int, total: int) -> None:
        if not self.downloading:
            self.downloading = True
            self.landed = False
            self._rate = TransferRate()
            self.progress.begin()
        self.progress.setRange(0, max(total, 0))
        self.progress.setValue(max(received, 0))
        self.progress.show()
        self.progress.set_flowing(True)
        self.percent.setText(percent_text(received, total))
        self.percent.show()
        self._quiet.start()
        self._say_progress(received, total, rate_text(received, total, self._rate.take(received, time.monotonic())))
        self._show_buttons(self.act_cancel)

    def _on_stalled(self) -> None:
        self.progress.set_flowing(False)
        self._rate = TransferRate()
        self._say_progress(self.progress.value(), self.progress.maximum(), "")
        self.stalled.emit()

    def _say_progress(self, received: int, total: int, rate: str) -> None:
        megabytes = received / (1024 * 1024)
        if total > 0:
            self.detail.setText(
                t("Downloading… {done:.0f} of {all:.0f} MB").format(
                    done=megabytes, all=total / (1024 * 1024)
                )
                + rate
            )
        else:
            self.detail.setText(t("Downloading… {done:.0f} MB").format(done=megabytes) + rate)
        self.detail.show()

    def show_downloaded(self, path: str, verified: bool, *, can_install: bool = False) -> None:
        """The file is here. Verified on a build that can replace itself: offer to do it."""
        if verified and can_install:
            self.headline.setText(t("The update is downloaded and its checksum matched."))
            self.detail.setText(
                t(
                    "Install and Restart closes this window, asking about unsaved work, runs "
                    "the installer and opens the new version."
                )
            )
            self.detail.show()
            self._put_meter_away(landed=True)
            self._show_buttons(self.act_install, self.act_notes, self.act_reveal, self.act_close)
            self.show()
            return
        self.headline.setText(t("Downloaded to {path}").format(path=path))
        self.detail.setText(
            t("Its checksum matched. Close Perfboard Studio before you run it.")
            if verified
            else t("This release published no checksum, so the file was not verified.")
        )
        self.detail.show()
        self._put_meter_away(landed=verified)
        self._show_buttons(self.act_reveal, self.act_close)
        self.show()

    def show_install_problem(self, message: str, *, retry: bool) -> None:
        """The installer was not run. ``retry`` when the file is still there to run."""
        self.headline.setText(t("The update was not installed."))
        self.detail.setText(message)
        self.detail.show()
        self._put_meter_away()
        if retry:
            self._show_buttons(self.act_install, self.act_reveal, self.act_close)
        else:
            self._show_buttons(self.act_notes, self.act_close)
        self.show()

    def show_failure(self, message: str) -> None:
        self.headline.setText(t("The update could not be downloaded."))
        self.detail.setText(message)
        self.detail.show()
        self._put_meter_away()
        self._show_buttons(self.act_notes, self.act_close)
        self.show()

    def dismiss(self) -> None:
        self._put_meter_away()
        self.hide()


class ReleaseNotesDialog(QDialog):
    """What a release changes, in the window and not on a web page.

    The notes are the release body, which ``release.yml`` builds out of this project's
    changelog: markdown, so ``QTextBrowser.setMarkdown`` shows them as written. Links are
    NOT followed by the browser widget -- ``setOpenLinks(False)`` -- but handed to
    ``open_url`` and only when they are web links (``is_web_link``): the text arrived over
    a network, and a ``file:`` link in it is not for this window to open.

    A dialog and not the strip: the strip is one line and the notes are a page. It is not
    modal over the board's work either -- the update is news, so it can sit beside it.
    """

    #: The same two actions the strip has, so reading the notes is not a dead end.
    installRequested = Signal()
    downloadRequested = Signal()
    #: What the action button does now. ``set_action`` changes it while the dialog is open:
    #: the download finishes under a dialog somebody left up.
    _action = ""

    def __init__(self, release: Release, *, action: str, parent: QWidget | None = None) -> None:
        """``action`` is ``"install"``, ``"download"`` or ``""`` for no button but Close."""
        super().__init__(parent)
        self.release = release
        self.setObjectName("releaseNotes")
        self.setWindowTitle(t("What Changed in {version}").format(version=release.version))
        self.resize(640, 520)

        column = QVBoxLayout(self)
        column.setContentsMargins(16, 14, 16, 14)
        column.setSpacing(10)

        # A product name and a number: said the same in every language, so not through t().
        self.heading = QLabel(f"Perfboard Studio {release.version}")
        self.heading.setObjectName("releaseNotesHeading")
        column.addWidget(self.heading)

        self.browser = QTextBrowser()
        self.browser.setObjectName("releaseNotesBody")
        self.browser.setOpenLinks(False)
        self.browser.setOpenExternalLinks(False)
        self.browser.anchorClicked.connect(self._on_link)
        body = release.notes.strip()
        if body:
            self.browser.setMarkdown(body)
        else:
            self.browser.setPlainText(t("This release carries no notes."))
        column.addWidget(self.browser, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.act_web = QPushButton(t("Open on GitHub"))
        self.act_web.setToolTip(t("Open this release's page in your browser."))
        self.act_web.clicked.connect(lambda: open_url(release.url))
        row.addWidget(self.act_web)
        row.addStretch(1)
        self.act_action = QPushButton()
        self.act_action.setDefault(True)
        self.act_action.clicked.connect(self._on_action)
        self.set_action(action)
        row.addWidget(self.act_action)
        self.act_close = QPushButton(t("Close"))
        self.act_close.clicked.connect(self.reject)
        row.addWidget(self.act_close)
        column.addLayout(row)

    def set_action(self, action: str) -> None:
        """``"install"``, ``"download"`` or ``""`` for no button but Close."""
        self._action = action
        labels = {"install": t("Install and Restart"), "download": t("Download")}
        self.act_action.setText(labels.get(action, ""))
        self.act_action.setVisible(action in labels)

    def _on_action(self) -> None:
        action = self._action
        self.accept()
        if action == "install":
            self.installRequested.emit()
        elif action == "download":
            self.downloadRequested.emit()

    def _on_link(self, url: QUrl) -> None:
        text = url.toString()
        if is_web_link(text):
            open_url(text)


def open_in_file_manager(path: str) -> None:
    """Show a downloaded file where the user can double-click it.

    The containing folder rather than the file: handing the desktop an installer means
    asking the operating system to RUN it, which is the one thing this mechanism does not
    do on somebody's behalf.
    """
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))


def open_url(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


__all__ = [
    "CHECK_AUTOMATICALLY_KEY",
    "ELEVATION_REFUSED",
    "INSTALL_KEY",
    "LAST_CHECKED_KEY",
    "SKIPPED_VERSION_KEY",
    "ElidingLabel",
    "InstallAttempt",
    "ReleaseNotesDialog",
    "UpdateBar",
    "UpdateChecker",
    "can_install_in_place",
    "checksum_asset",
    "download_directory",
    "file_digest",
    "installable_asset",
    "last_checked",
    "now_iso",
    "open_in_file_manager",
    "open_url",
    "registered_install_dir",
    "remember_check",
    "remember_preference",
    "remember_skip",
    "skipped_version",
    "start_install",
    "stored_preference",
]
