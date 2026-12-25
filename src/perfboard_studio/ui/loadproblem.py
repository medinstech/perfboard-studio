"""Why a board file did not open, for the person who picked it.

The engine answers a file it cannot read with a code and a sentence for whoever wrote the
file (``persist.DeserializeErr``), in English, as MCP and ``--headless`` print it. In the
window that was "[invalid-json] Could not parse file as JSON: Expecting value: line 1 column
1 (char 0)" over an empty file. Here it is said what is wrong with the file and what to do
about it, in the window's language, with the engine's own words last for a bug report.
"""

from __future__ import annotations

from pathlib import Path

from perfboard_studio.persist import DeserializeErr

from .i18n import t


def explain(path: Path, text: str, problem: DeserializeErr) -> str:
    """What to tell somebody whose ``path``, holding ``text``, came back as ``problem``."""
    location = f" (at {problem.path})" if problem.path else ""
    detail = f"[{problem.code}] {problem.message}{location}"
    said = _what_is_wrong(text, problem).format(name=path.name)
    return said + "\n\n" + t("Technical detail: {detail}").format(detail=detail)


def _what_is_wrong(text: str, problem: DeserializeErr) -> str:
    another_copy = t("If you have another copy of it, open that one.")
    if not text.strip("\0 \t\r\n"):
        # Zeros too: what a power cut leaves of a file that was being written.
        return t("The file {name} is empty.") + " " + another_copy
    if problem.code == "format-too-new":
        return t(
            "The file {name} was saved by a newer version of Perfboard Studio. Update "
            "Perfboard Studio to open it."
        )
    if problem.code == "invalid-json" and text.lstrip().startswith("{"):
        return t("The file {name} is damaged, or part of it is missing.") + " " + another_copy
    if problem.code == "invalid-json" or problem.path == "formatVersion":
        return t("The file {name} is not a Perfboard Studio board.")
    return (
        t("The file {name} holds something that cannot be on a board, so it was not opened.")
        + " " + another_copy
    )
