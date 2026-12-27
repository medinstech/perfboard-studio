"""Build the board tester: ``python tools/build_board_tester.py [folder of avr-gcc]``.

It is ``tools/board_tester/tester.cpp`` with the smoke test's own functions in it
(``perfboard_studio.testcode``), so a part is asked the same way in the sketch a person uploads
and in the program the simulator runs. It is built twice, as one chip does not hold all of it: once
to try the parts and once, with ``JOBS``, to do what a circuit is for. The result is written to
``src/perfboard_studio/data_board_tester.py``, with a digest of the source it was built from:
``tests/test_boardtester.py`` fails while the two are not the same.
"""

from __future__ import annotations

import base64
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from perfboard_studio.avr import read_hex  # noqa: E402
from perfboard_studio.boardtester import digest, source  # noqa: E402

HERE = ROOT / "tools" / "board_tester"
OUT = ROOT / "src" / "perfboard_studio" / "data_board_tester.py"


def whole_source() -> str:
    return source((HERE / "tester.cpp").read_text(encoding="utf-8"))


def built(gcc: str, copy: str, text: str, jobs: bool) -> bytes:
    """What the chip's flash holds of it, with only the functions that half of it calls."""
    with tempfile.TemporaryDirectory() as work:
        code, elf, hexed = (Path(work) / f"tester.{end}" for end in ("cpp", "elf", "hex"))
        code.write_text(text, encoding="utf-8")
        subprocess.run(
            [gcc, "-mmcu=atmega328p", "-DF_CPU=16000000UL", f"-DJOBS={int(jobs)}", "-std=gnu++11", "-Os", "-Wall",
             "-fno-exceptions", "-fno-threadsafe-statics", "-mcall-prologues", "-ffunction-sections", "-fdata-sections",
             "-Wl,--gc-sections", f"-I{HERE}", "-include", "Arduino.h", "-o", str(elf), str(code)], check=True)
        subprocess.run([copy, "-O", "ihex", "-R", ".eeprom", str(elf), str(hexed)], check=True)
        return read_hex(hexed.read_text(encoding="ascii")).rstrip(b"\xff")


def main() -> int:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    gcc = str(folder / "avr-gcc") if folder else shutil.which("avr-gcc")
    copy = str(folder / "avr-objcopy") if folder else shutil.which("avr-objcopy")
    if not gcc or not copy:
        print("avr-gcc is not on the PATH: give the folder it is in")
        return 1
    text = whole_source()
    halves = []
    for name, jobs in (("FLASH", False), ("JOBS_FLASH", True)):
        flash = built(gcc, copy, text, jobs)
        packed = base64.b85encode(zlib.compress(flash, 9)).decode("ascii")
        halves.append(f"{name} = (\n" + "\n".join(f'    "{part}"' for part in re.findall(".{1,92}", packed)) + "\n)\n")
        print(f"{name}: {len(flash)} bytes of flash, {len(packed)} of source")
    OUT.write_text(
        '"""The board tester, built by tools/build_board_tester.py: not written by hand."""\n\n'
        f'DIGEST = "{digest(text, (HERE / "Arduino.h").read_text(encoding="utf-8"))}"\n'
        + "".join(halves), encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
