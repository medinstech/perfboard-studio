"""Why a file did not open or could not be written, for the person who picked it.

The engine answers a file it cannot read with a code and a sentence for whoever wrote the
file (``persist.DeserializeErr``), in English, as MCP and ``--headless`` print it. In the
window that was "[invalid-json] Could not parse file as JSON: Expecting value: line 1 column
1 (char 0)" over an empty file. Here it is said what is wrong with the file and what to do
about it, in the window's language. The engine's own words come last, and only where they
say WHERE in the file it went wrong: under "lamp.perf is not a Perfboard Studio board" they
name a line and column of something that was never a board, and read as a second fault.

``reason`` does the same for what the operating system answers: an export over a PDF that is
open in a reader said "[Errno 13] Permission denied".
"""

from __future__ import annotations

import errno
from pathlib import Path

from perfboard_studio.persist import DeserializeErr

from .i18n import t


def explain(path: Path, text: str, problem: DeserializeErr) -> str:
    """What to tell somebody whose ``path``, holding ``text``, came back as ``problem``."""
    location = f" (at {problem.path})" if problem.path else ""
    detail = f"[{problem.code}] {problem.message}{location}"
    said, has_a_place = _what_is_wrong(text, problem)
    return _with_detail(said.format(name=path.name), detail if has_a_place else "")


def _with_detail(said: str, detail: str) -> str:
    if not detail:
        return said
    return said + "\n\n" + t("Technical detail: {detail}").format(detail=detail)


def _what_is_wrong(text: str, problem: DeserializeErr) -> tuple[str, bool]:
    """The sentence, and whether the file is a board with one place in it that is wrong."""
    another_copy = t("If you have another copy of it, open that one.")
    if not text.strip("\0 \t\r\n"):
        # Zeros too: what a power cut leaves of a file that was being written.
        return t("The file {name} is empty.") + " " + another_copy, False
    if problem.code == "format-too-new":
        return t(
            "The file {name} was saved by a newer version of Perfboard Studio. Update "
            "Perfboard Studio to open it."
        ), False
    if problem.code == "invalid-json" and text.lstrip().startswith("{"):
        return (
            t("The file {name} is damaged, or part of it is missing.") + " " + another_copy, True
        )
    if problem.code == "invalid-json" or problem.path == "formatVersion":
        return t("The file {name} is not a Perfboard Studio board."), False
    return (
        t("The file {name} holds something that cannot be on a board, so it was not opened.")
        + " " + another_copy, True
    )


def explain_import(path: Path, text: str, err: Exception) -> str:
    """The same for a KiCad schematic or netlist the parser refused with ``err``."""
    said, has_a_place = _what_is_wrong_with_the_import(text)
    return _with_detail(said.format(name=path.name), str(err) if has_a_place else "")


def _what_is_wrong_with_the_import(text: str) -> tuple[str, bool]:
    start = text.strip("\0 \t\r\n\ufeff")
    if not start:
        return t("The file {name} is empty."), False
    if start.startswith("(kicad_pcb"):
        return t(
            "The file {name} is a KiCad board, not a circuit. Choose the schematic of the "
            "same project, the .kicad_sch file beside it."
        ), False
    if start.startswith(("(kicad_sch", "(export")):
        return (
            t("The file {name} is damaged, or part of it is missing.")
            + " " + t("Save or export it from KiCad again."), True
        )
    return t("The file {name} is not a KiCad schematic or netlist."), False


#: Windows' own numbers for a file somebody else holds open (sharing and lock violations),
#: which Python also reports as a plain "permission denied".
_HELD_OPEN = (32, 33)


def reason(err: Exception) -> str:
    """``err`` as the end of "Could not write lamp.pdf: ...", without the full stop."""
    number = getattr(err, "errno", None)
    if getattr(err, "winerror", None) in _HELD_OPEN:
        return t("it is open in another program. Close it there and try again")
    if number in (errno.EACCES, errno.EPERM):
        return t("it is open in another program, or this folder may not be written to")
    if number == errno.ENOSPC:
        return t("the disk is full")
    if number == errno.ENOENT:
        return t("the file or its folder is not there any more")
    if number == errno.EROFS:
        return t("the disk is read-only")
    return getattr(err, "strerror", None) or str(err)
