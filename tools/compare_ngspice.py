"""Run the solver's test circuits in ngspice, print how far apart the two are, and with
``--bless`` freeze ngspice's answers in ``tests/spice_golden.json``.

    python tools/compare_ngspice.py [--bless] [--library path/to/ngspice.dll]

It uses ngspice's shared library, which KiCad installs beside its own programs, and which is
looked for there. Only this script needs it: ``tests/test_spice.py`` reads the frozen answers.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
from ctypes import POINTER, c_bool, c_char_p, c_double, c_int, c_short, c_void_p
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from tests.spice_circuits import BENCHES, Bench, measured, netlist, run  # noqa: E402

GOLDEN = ROOT / "tests" / "spice_golden.json"


class _Vector(ctypes.Structure):
    _fields_ = [("name", c_char_p), ("type", c_int), ("flags", c_short),
                ("real", POINTER(c_double)), ("complex", c_void_p), ("length", c_int)]


def find_library() -> Path | None:
    places = [
        *sorted(Path(os.environ.get("PROGRAMFILES", "C:/Program Files"), "KiCad").glob(
            "*/bin/ngspice.dll"), reverse=True),
        Path("/Applications/KiCad/KiCad.app/Contents/PlugIns/sim/libngspice.0.dylib"),
        *Path("/usr/lib").glob("**/libngspice.so*"),
    ]
    return next((place for place in places if place.is_file()), None)


class Ngspice:
    def __init__(self, library: Path) -> None:
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(str(library.parent))
        self.lib = ctypes.CDLL(str(library))
        self.said: list[str] = []
        text = ctypes.CFUNCTYPE(c_int, c_char_p, c_int, c_void_p)
        ended = ctypes.CFUNCTYPE(c_int, c_int, c_bool, c_bool, c_int, c_void_p)

        def heard(line: bytes, _id: int, _user: object) -> int:
            self.said.append(line.decode("utf-8", "replace"))
            return 0

        # Kept: the library calls them for as long as it is loaded.
        self._calls = (text(heard), text(lambda *_: 0), ended(lambda *_: 0))
        self.lib.ngSpice_Init(*self._calls, None, None, None, None)
        self.lib.ngGet_Vec_Info.restype = POINTER(_Vector)
        self.command("version -f")
        self.version = next((s.split("stdout ")[-1].strip("* ") for s in self.said
                             if "ngspice-" in s), "ngspice")

    def command(self, text: str) -> None:
        if self.lib.ngSpice_Command(text.encode()):
            raise RuntimeError(f"{text}: " + "\n".join(self.said[-8:]))

    def vector(self, name: str) -> list[float]:
        found = self.lib.ngGet_Vec_Info(name.encode())
        if not found:
            raise RuntimeError(f"no {name}: " + "\n".join(self.said[-8:]))
        return found.contents.real[: found.contents.length]

    def run(self, name: str, bench: Bench) -> list[tuple[float, tuple[float, ...]]]:
        cards = [card.encode() for card in netlist(name, bench)]
        if self.lib.ngSpice_Circ((c_char_p * (len(cards) + 1))(*cards, None)):
            raise RuntimeError("\n".join(self.said[-8:]))
        self.command("run")
        columns = [self.vector(f"v({n})") for n in bench.watched]
        return list(zip(self.vector("time"), zip(*columns, strict=True), strict=True))


def main() -> int:
    ask = argparse.ArgumentParser(description=__doc__)
    ask.add_argument("--bless", action="store_true")
    ask.add_argument("--library", type=Path)
    given = ask.parse_args()
    library = given.library or find_library()
    if library is None:
        print("ngspice's shared library was not found: give it with --library", file=sys.stderr)
        return 2
    spice = Ngspice(library)
    print(spice.version)
    frozen: dict[str, object] = {"ngspice": spice.version, "circuits": {}}
    for name, bench in BENCHES.items():
        theirs, ours = measured(bench, spice.run(name, bench)), measured(bench, run(bench))
        frozen["circuits"][name] = {  # type: ignore[index]
            node: [float(f"{x:.7g}") for x in values] for node, values in theirs.items()}
        for node in theirs:
            pairs = list(zip(theirs[node], ours[node], strict=True))
            if bench.oscillates:
                (p, q), *swing = pairs
                worst = max(abs(a - b) for a, b in swing)
                print(f"{name:14} node {node}: period {p:.6g} / {q:.6g} s, ends {worst * 1e3:.2f} mV")
            else:
                worst = max(abs(a - b) for a, b in pairs)
                print(f"{name:14} node {node}: {worst * 1e3:8.3f} mV apart at most")
    if given.bless:
        GOLDEN.write_text(json.dumps(frozen, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
