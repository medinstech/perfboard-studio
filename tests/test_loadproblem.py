"""A file that does not open is explained in the window's language, not in the parser's."""

from __future__ import annotations

import errno
import json
from pathlib import Path

import pytest

from perfboard_studio import persist
from perfboard_studio.parsers.kicad import parse_kicad_netlist
from perfboard_studio.parsers.kicad_sch import parse_kicad_schematic
from perfboard_studio.ui import i18n, loadproblem

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "ne555-astable.perf"
WHOLE = EXAMPLE.read_text(encoding="utf-8")


def _with(**fields: object) -> str:
    return json.dumps({**json.loads(WHOLE), **fields})


def _no_columns() -> str:
    raw = json.loads(WHOLE)
    raw["board"]["cols"] = 0
    return json.dumps(raw)


CASES = [
    ("", "is empty"),
    ("\0\0\0\0", "is empty"),
    (WHOLE[: len(WHOLE) // 2], "is damaged"),
    ("Dear diary", "is not a Perfboard Studio board"),
    ('{"a": 1}', "is not a Perfboard Studio board"),
    (_with(formatVersion=99), "newer version"),
    (_no_columns(), "cannot be on a board"),
]


@pytest.mark.parametrize(("text", "said"), CASES)
@pytest.mark.parametrize("language", ["en", "tr", "zh"])
def test_a_file_that_does_not_open_says_why(text: str, said: str, language: str) -> None:
    problem = persist.deserialize_document(text)
    assert not problem.ok
    before = i18n.language()
    i18n.set_language(language)
    try:
        shown = loadproblem.explain(Path("C:/boards/lamp {1}.perf"), text, problem)
    finally:
        i18n.set_language(before)
    sentence, _, detail = shown.partition("\n\n")
    # The name as it is, braces and all, and without the folder.
    assert "lamp {1}.perf" in sentence and "C:" not in sentence
    # The parser's own words only where they say where in a board it went wrong.
    if said in ("is damaged", "cannot be on a board"):
        assert problem.message in detail and f"[{problem.code}]" in detail
    else:
        assert shown == sentence
    assert problem.code not in sentence and "JSON" not in sentence
    assert (said in sentence) == (language == "en")


@pytest.mark.parametrize(("name", "text", "said"), [
    ("lamp.net", "", "is empty"),
    ("lamp.net", "(kicad_pcb (version 20240108))", "a KiCad board, not a circuit"),
    ("lamp.net", '(export (components (comp (ref "R1', "is damaged"),
    ("lamp.kicad_sch", "(kicad_sch (version 20231120)", "is damaged"),
    ("lamp.net", "R1 1 2 10k", "is not a KiCad schematic or netlist"),
])
def test_an_import_that_fails_says_why(name: str, text: str, said: str) -> None:
    parse = parse_kicad_schematic if name.endswith("_sch") else parse_kicad_netlist
    with pytest.raises(ValueError) as refused:
        parse(text)
    before = i18n.language()
    try:
        for language in ("en", "tr", "zh"):
            i18n.set_language(language)
            shown = loadproblem.explain_import(Path("C:/kicad") / name, text, refused.value)
            sentence, _, detail = shown.partition("\n\n")
            assert name in sentence
            assert (str(refused.value) in detail) if said == "is damaged" else shown == sentence
            assert (said in sentence) == (language == "en")
    finally:
        i18n.set_language(before)


def _windows_says(number: int) -> OSError:
    held = PermissionError(errno.EACCES, "Permission denied", "lamp.pdf")
    held.winerror = number
    return held


@pytest.mark.parametrize(("err", "said"), [
    (_windows_says(32), "Close it there"),
    (PermissionError(errno.EACCES, "Permission denied", "lamp.pdf"), "may not be written"),
    (OSError(errno.ENOSPC, "No space left on device"), "disk is full"),
    (FileNotFoundError(errno.ENOENT, "No such file or directory"), "not there any more"),
    (OSError(errno.EROFS, "Read-only file system"), "read-only"),
])
def test_what_the_system_answered_is_said_in_words(err: OSError, said: str) -> None:
    before = i18n.language()
    try:
        i18n.set_language("en")
        assert said in loadproblem.reason(err)
        i18n.set_language("tr")
        turkish = loadproblem.reason(err)
    finally:
        i18n.set_language(before)
    assert said not in turkish and "Errno" not in turkish and not turkish.endswith(".")


def test_an_answer_nobody_put_into_words_is_passed_on() -> None:
    assert loadproblem.reason(OSError(errno.EIO, "Input/output error")) == "Input/output error"
    assert loadproblem.reason(ValueError("no pages")) == "no pages"
