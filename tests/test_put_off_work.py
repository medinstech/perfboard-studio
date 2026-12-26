"""Work put off to a later turn of the event loop names the object it belongs to, so that Qt
drops it when that object is deleted. Run after that, it asks a deleted widget something,
which ends the process with an access violation in whatever happens to be running by then."""

from __future__ import annotations

import ast
from pathlib import Path

UI = Path(__file__).parent.parent / "src" / "perfboard_studio" / "ui"


def _without_a_receiver(source: str) -> list[int]:
    """The lines of every ``singleShot(when, what)`` in ``source``, which names no receiver."""
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "singleShot"
        and len(node.args) < 3
    ]


def test_the_check_sees_a_call_with_no_receiver() -> None:
    assert _without_a_receiver("QTimer.singleShot(0, self.x)\nQTimer.singleShot(0, self, self.x)") == [1]


def test_everything_put_off_names_its_receiver() -> None:
    found = {
        path.name: lines
        for path in sorted(UI.rglob("*.py"))
        if (lines := _without_a_receiver(path.read_text(encoding="utf-8")))
    }
    assert found == {}
