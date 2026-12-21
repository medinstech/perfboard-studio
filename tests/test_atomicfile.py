"""``ui/atomicfile.py``: a save leaves the old file or the new one, never half of either."""

from __future__ import annotations

import errno
import os
import stat
import sys
import tempfile
from pathlib import Path

import pytest

from perfboard_studio.ui.atomicfile import write_text_atomic

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")


def _siblings(directory: Path) -> list[str]:
    return sorted(entry.name for entry in directory.iterdir())


def test_the_text_is_written_as_utf8_with_newlines_untouched(tmp_path: Path) -> None:
    target = tmp_path / "board.perf"
    target.write_text("old", encoding="utf-8")

    write_text_atomic(target, "a\nb\r\nc \u00e7\u0131\n")

    assert target.read_bytes() == b"a\nb\r\nc \xc3\xa7\xc4\xb1\n"


def test_a_file_that_does_not_exist_yet_is_created(tmp_path: Path) -> None:
    target = tmp_path / "new.perf"

    write_text_atomic(target, "{}\n")

    assert target.read_text(encoding="utf-8") == "{}\n"
    assert _siblings(tmp_path) == ["new.perf"]


def test_no_temporary_file_is_left_beside_the_target(tmp_path: Path) -> None:
    target = tmp_path / "board.perf"
    target.write_text("old", encoding="utf-8")

    write_text_atomic(target, "new")

    assert target.read_text(encoding="utf-8") == "new"
    assert _siblings(tmp_path) == ["board.perf"]


def test_a_failed_write_leaves_the_old_file_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reason this module exists: a full disk used to leave a truncated board."""
    target = tmp_path / "board.perf"
    target.write_text("the whole old board", encoding="utf-8")

    def disk_full(_descriptor: int) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "fsync", disk_full)
    with pytest.raises(OSError, match="No space"):
        write_text_atomic(target, "the new board, which never finishes")

    assert target.read_text(encoding="utf-8") == "the whole old board"
    assert _siblings(tmp_path) == ["board.perf"]


def test_an_existing_file_keeps_its_symlink(tmp_path: Path) -> None:
    real = tmp_path / "real.perf"
    real.write_text("old", encoding="utf-8")
    link = tmp_path / "link.perf"
    try:
        link.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available here")

    write_text_atomic(link, "new")

    assert link.is_symlink()
    assert real.read_text(encoding="utf-8") == "new"
    assert _siblings(tmp_path) == ["link.perf", "real.perf"]


@posix_only
def test_an_existing_file_keeps_its_permission_bits(tmp_path: Path) -> None:
    target = tmp_path / "board.perf"
    target.write_text("old", encoding="utf-8")
    target.chmod(0o640)

    write_text_atomic(target, "new")

    assert stat.S_IMODE(target.stat().st_mode) == 0o640


def test_it_writes_in_place_when_no_temporary_file_can_be_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folder that allows writing to existing files and nothing else."""
    target = tmp_path / "board.perf"
    target.write_text("old", encoding="utf-8")

    def refused(*_args: object, **_kwargs: object) -> tuple[int, str]:
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(tempfile, "mkstemp", refused)
    write_text_atomic(target, "new")

    assert target.read_text(encoding="utf-8") == "new"
    assert _siblings(tmp_path) == ["board.perf"]


def test_it_writes_in_place_when_the_rename_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows refuses to replace a file that a scanner or an indexer has open."""
    target = tmp_path / "board.perf"
    target.write_text("old", encoding="utf-8")

    def sharing_violation(*_args: object, **_kwargs: object) -> None:
        raise PermissionError(errno.EACCES, "The process cannot access the file")

    monkeypatch.setattr(os, "replace", sharing_violation)
    write_text_atomic(target, "new")

    assert target.read_text(encoding="utf-8") == "new"
    assert _siblings(tmp_path) == ["board.perf"]
