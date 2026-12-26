"""Read KiCad schematics with this project's parser and with KiCad, and print what differs.

    python tools/compare_kicad.py [folder] [--cli path/to/kicad-cli]

``folder`` is searched for projects; without one it is the demos that come with KiCad. Two
readings are the same when the same pins are joined, whatever the nets are called. A net KiCad
does not list, of one part's own pins tied together, is printed as "only ours".
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from perfboard_studio.parsers.kicad import KicadNetlistImport, parse_kicad_netlist
from perfboard_studio.parsers.kicad_sch import parse_kicad_schematic


def find_cli() -> Path | None:
    places = [
        *sorted(Path("C:/Program Files/KiCad").glob("*/bin/kicad-cli.exe"), reverse=True),
        Path("/usr/bin/kicad-cli"),
        Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"),
    ]
    return next((place for place in places if place.is_file()), None)


def joined(imported: KicadNetlistImport) -> set[frozenset[tuple[str, str]]]:
    return {
        frozenset((node.component_ref, node.pin) for node in net.nodes)
        for net in imported.nets if len(net.nodes) > 1
    }


def said(pins: frozenset[tuple[str, str]]) -> str:
    text = " ".join(f"{ref}.{pin}" for ref, pin in sorted(pins))
    return text if len(text) < 120 else text[:117] + "..."


def main() -> int:
    options = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    options.add_argument("folder", type=Path, nargs="?")
    options.add_argument("--cli", type=Path, default=find_cli())
    args = options.parse_args()
    if args.cli is None or not args.cli.is_file():
        print("No kicad-cli found; give its path with --cli.")
        return 2
    folder = args.folder or args.cli.parents[1] / "share" / "kicad" / "demos"
    apart = 0
    for project in sorted(folder.rglob("*.kicad_pro")):
        sheet = project.with_suffix(".kicad_sch")
        if not sheet.is_file():
            continue
        with tempfile.TemporaryDirectory() as scratch:
            made = Path(scratch) / "made.net"
            ran = subprocess.run(
                [str(args.cli), "sch", "export", "netlist", "-o", str(made), str(sheet)],
                capture_output=True, check=False,
            )
            if ran.returncode or not made.is_file():
                print(f"{sheet.stem}: KiCad made no netlist of it")
                continue
            theirs = joined(parse_kicad_netlist(made.read_text(encoding="utf-8")))

        def load(name: str, beside: Path = sheet.parent) -> str | None:
            path = beside / name
            return path.read_text(encoding="utf-8") if path.is_file() else None

        ours = joined(
            parse_kicad_schematic(sheet.read_text(encoding="utf-8"), sheet_loader=load)
        )
        print(f"{sheet.stem}: {len(theirs)} nets, {len(theirs - ours)} read otherwise")
        apart += bool(theirs - ours)
        for name, nets in (("only KiCad", theirs - ours), ("only ours", ours - theirs)):
            for pins in sorted(nets, key=lambda one: (len(one), sorted(one)))[:5]:
                print(f"    {name}: {said(pins)}")
    return 1 if apart else 0


if __name__ == "__main__":
    raise SystemExit(main())
