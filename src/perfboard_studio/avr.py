"""An 8-bit AVR processor, for running the program a board's microcontroller would run.

ONLY THE CORE: registers, flags, memory and instructions, with every read and write of a
peripheral's register handed to a :class:`Bus`. What those registers do is ``atmega.py``.

IT TRANSLATES RATHER THAN INTERPRETS. Python takes about a microsecond to look at an
instruction and decide what it is, and an Arduino runs sixteen of them in that time. So the
first time the program reaches an address, the instructions from there on are turned into the
source of one Python function, which is compiled and kept: registers are locals for as long as
it lasts, a flag nobody goes on to read is not worked out, and a call into a short function
carries on through it. That is some twenty times faster, and it is the same arithmetic.

A function covers one path -- a branch taken off it is a return -- and always leaves the
machine complete: ``x`` and ``d`` hold everything, and any instruction can be the next one.
A PROGRAM THAT WAITS IS NOT RUN ROUND AND ROUND. Most of what an Arduino does is go through
``loop`` to find that nothing has changed. Where the machine comes back to exactly the state it
was in, and has neither looked at a clock nor changed anything on the way, it would do the same
again until something from outside happens: all of those rounds are added to the clock at once.
Arduino's ``delay`` does look at a clock, so it is known by its instructions (``_waits``).

A path looks at the clock only when it is entered, so an interrupt is taken up to ``_LONGEST``
instructions later than the chip would take it, a few microseconds; no cycle is lost by it.

NOTHING IS GUESSED. An instruction this chip does not have, a jump into empty flash or a
register reached by its address in memory stops the program with a :class:`Fault` that says so.

Pure, like the rest of the engine: a program comes in as the TEXT of a .hex file.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Protocol

FLASH_BYTES = 32768
_WORDS = FLASH_BYTES // 2
#: Where the memory a program's variables live in begins and ends on an ATmega328P: under it are
#: the registers and the peripherals'.
RAM = 0x100
RAM_END = 0x8FF

# Places in ``Cpu.x``, which holds what is neither memory nor a register.
CYCLES, STOP, STACK, FLAG_C = 0, 1, 2, 3
FLAG_T, FLAG_I, PENDING = 9, 10, 11

_SPL, _SPH, _SREG = 0x5D, 0x5E, 0x5F
_FLAGS = "CZNVSH"
_ALL = frozenset(_FLAGS)
#: The longest path one function covers.
_LONGEST = 48
#: How many paths a round may be of, how many cycles there have to be ahead for it to be worth
#: looking for one, and how many runs go by at most before looking again.
_ROUND = 160
_WORTH_IT = 400
_MOST_PATIENCE = 15
#: How many paths a program is followed for at most, to be in ``delay``'s round twice.
_TO_THE_CALL = 40


class HexError(ValueError):
    """A file that is not a program for this chip. ``code`` says how."""

    def __init__(self, code: str, line: int = 0) -> None:
        super().__init__(f"{code} at line {line}" if line else code)
        self.code = code
        self.line = line


class Fault(Exception):
    """The program did something the simulated chip cannot do, and has stopped."""

    def __init__(self, code: str, pc: int = 0) -> None:
        super().__init__(f"{code} at 0x{pc * 2:04x}")
        self.code = code
        #: The word address, where one is known.
        self.pc = pc


def read_hex(text: str) -> bytes:
    """The flash a .hex file describes, 0xFF where it says nothing."""
    flash = bytearray(b"\xff" * FLASH_BYTES)
    base = 0
    wrote = ended = False
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        try:
            data = bytes.fromhex(line[1:]) if line[0] == ":" else b""
        except ValueError:
            data = b""
        if len(data) < 5 or len(data) != data[0] + 5:
            raise HexError("hex-not", number)
        if sum(data) & 0xFF:
            raise HexError("hex-damaged", number)
        kind, body = data[3], data[4:-1]
        if kind == 0:
            at = base + (data[1] << 8 | data[2])
            if at + len(body) > FLASH_BYTES:
                raise HexError("hex-too-big", number)
            flash[at : at + len(body)] = body
            wrote = wrote or bool(body)
        elif kind == 1:
            ended = True
            break
        elif kind in (2, 4) and len(body) == 2:
            base = int.from_bytes(body, "big") << (4 if kind == 2 else 16)
    if not wrote:
        raise HexError("hex-empty")
    if not ended:
        raise HexError("hex-cut")
    return bytes(flash)


class Bus(Protocol):
    """What the core asks of the chip around it."""

    #: Addresses whose reading or writing the chip must hear of. Every other one is memory.
    hears_reads: frozenset[int]
    hears_writes: frozenset[int]
    #: Where the memory a program's variables live in begins and ends.
    ram: int
    ram_end: int
    #: Of the reads, those that want the circuit brought up to the present first.
    wants_present: frozenset[int]
    #: Counts what goes on through ``read``, ``write`` and ``set_bit``: ``stirs`` whatever
    #: would not be the same if it were done again, ``looks`` the reading of a pin.
    stirs: int
    looks: int

    def read(self, address: int, cycle: int) -> int: ...
    def reader(self, address: int) -> Callable[[int], int]:
        """``read`` for one address, for a path that always reads that one."""
        ...
    def write(self, address: int, value: int, cycle: int) -> None: ...
    def set_bit(self, address: int, bit: int, on: bool, cycle: int) -> None: ...
    def present(self, cycle: int) -> bool:
        """Whether the circuit is close enough to ``cycle`` for a pin to be read."""
        ...
    def counts_up(self, address: int) -> int:
        """How many cycles the counter at ``address`` takes for one, while it goes from 0 to
        255 and over; 0 when it does anything else."""
        ...
    def present_until(self) -> int:
        """The last cycle ``present`` says yes to, as things are."""
        ...
    def signature(self, address: int) -> int | None:
        """What an ``lpm`` right after a write to SPMCSR reads where that asked for the row the
        chip's own numbers are in, and None where it reads the flash as ever."""
        ...
    def sleep(self) -> None: ...
    def kick(self, cycle: int) -> None:
        """The watchdog was reset."""
        ...


# ---------------------------------------------------------------------------
# Decoding
# ---------------------------------------------------------------------------

type _Ins = tuple[str, int, int, int]

_TWO = {1: "cpc", 2: "sbc", 3: "add", 4: "cpse", 5: "cp", 6: "sub", 7: "adc", 8: "and",
        9: "eor", 10: "or", 11: "mov", 0x27: "mul"}
_IMMEDIATE = {3: "cpi", 4: "sbci", 5: "subi", 6: "ori", 7: "andi", 14: "ldi"}
_ONE = {0: "com", 1: "neg", 2: "swap", 3: "inc", 5: "asr", 6: "lsr", 7: "ror", 10: "dec"}
_LONE = {0x9508: "ret", 0x9518: "reti", 0x9409: "ijmp", 0x9509: "icall", 0x9588: "sleep",
         0x9598: "nop", 0x95A8: "wdr", 0x95C8: "lpm0", 0x95E8: "spm"}
#: How a load or store goes through a pointer: (pointer, 0 as it is / 1 after / 2 before).
_THROUGH = {1: (30, 1), 2: (30, 2), 9: (28, 1), 10: (28, 2), 12: (26, 0), 13: (26, 1), 14: (26, 2)}


def _signed(k: int, bits: int) -> int:
    return k - (1 << bits) if k >> (bits - 1) else k


def _is_long(w: int) -> bool:
    return w & 0xFE0F in (0x9000, 0x9200) or w & 0xFE0C == 0x940C


def decode(words: list[int], pc: int) -> _Ins:
    """One instruction as (name, and up to three numbers), or ``bad`` for one this chip has
    not got. A jump's target is a word address."""
    w = words[pc]
    after = words[(pc + 1) % _WORDS]
    d, r = w >> 4 & 31, (w & 15) | (w >> 5 & 16)
    if w == 0xFFFF:
        return ("blank", 0, 0, 0)
    if w == 0:
        return ("nop", 0, 0, 0)
    top = w >> 8
    if top == 1:
        return ("movw", (w >> 4 & 15) * 2, (w & 15) * 2, 0)
    if top == 2:
        return ("muls", 16 + (w >> 4 & 15), 16 + (w & 15), 0)
    if top == 3:
        name = ("mulsu", "fmul", "fmuls", "fmulsu")[(w >> 6 & 2) | (w >> 3 & 1)]
        return (name, 16 + (w >> 4 & 7), 16 + (w & 7), 0)
    if w >> 10 in _TWO:
        return (_TWO[w >> 10], d, r, 0)
    high = w >> 12
    if high in _IMMEDIATE:
        return (_IMMEDIATE[high], 16 + (w >> 4 & 15), (w & 15) | (w >> 4 & 0xF0), 0)
    if high in (8, 10):
        q = (w & 7) | (w >> 7 & 0x18) | (w >> 8 & 0x20)
        return ("std" if w & 0x200 else "ldd", d, 28 if w & 8 else 30, q)
    if high in (12, 13):
        return ("rjmp" if high == 12 else "rcall", (pc + 1 + _signed(w & 4095, 12)) % _WORDS, 0, 0)
    if high == 11:
        return ("sts" if w & 2048 else "lds", d, 0x20 + ((w & 15) | (w >> 5 & 0x30)), 1)
    if high == 15:
        bit = w & 7
        if w >> 11 == 0x1E:
            to = (pc + 1 + _signed(w >> 3 & 127, 7)) % _WORDS
            return ("brbc" if w & 1024 else "brbs", bit, to, 0)
        if w & 8:
            return ("bad", w, 0, 0)
        return (("bld", "bst", "sbrc", "sbrs")[w >> 9 & 3], d, bit, 0)
    # What is left is 1001 xxxx.
    if w in _LONE:
        return (_LONE[w], 0, 0, 0)
    if top in (0x96, 0x97):
        k = (w & 15) | (w >> 2 & 0x30)
        return ("adiw" if top == 0x96 else "sbiw", 24 + (w >> 4 & 3) * 2, k, 0)
    if top in (0x98, 0x99, 0x9A, 0x9B):
        return (("cbi", "sbic", "sbi", "sbis")[top & 3], 0x20 + (w >> 3 & 31), w & 7, 0)
    if w >> 10 == 0x27:
        return ("mul", d, r, 0)
    low = w & 15
    if w >> 9 in (0x48, 0x49):
        load = w >> 9 == 0x48
        if low == 0:
            return ("lds" if load else "sts", d, after, 2)
        if low == 15:
            return ("pop" if load else "push", d, 0, 0)
        if load and low in (4, 5):
            return ("lpm", d, low & 1, 0)
        if low in _THROUGH:
            return ("ld" if load else "st", d, *_THROUGH[low])
        return ("bad", w, 0, 0)
    if w >> 9 == 0x4A:
        if low in _ONE:
            return (_ONE[low], d, 0, 0)
        if low == 8 and w < 0x9500:
            return ("bclr" if w & 0x80 else "bset", w >> 4 & 7, 0, 0)
        if low in (12, 13, 14, 15):
            return ("jmp" if low < 14 else "call", after % _WORDS, 0, 0)
    return ("bad", w, 0, 0)


_ARITHMETIC = ("add", "adc", "sub", "sbc", "subi", "sbci", "cp", "cpc", "cpi", "neg")
_WRITES: dict[str, frozenset[str]] = {
    **{op: _ALL for op in _ARITHMETIC},
    **{op: frozenset("ZNVS") for op in ("and", "or", "eor", "andi", "ori", "inc", "dec")},
    **{op: frozenset("CZNVS") for op in ("com", "asr", "lsr", "ror", "adiw", "sbiw")},
    **{op: frozenset("CZ") for op in ("mul", "muls", "mulsu", "fmul", "fmuls", "fmulsu")},
}
_CARRIES = frozenset({"adc", "sbc", "sbci", "cpc", "ror"})
#: These leave Z as it was where their own answer is zero, so a wide compare works.
_KEEPS_Z = frozenset({"sbc", "sbci", "cpc"})
_SKIPS = frozenset({"cpse", "sbrc", "sbrs", "sbic", "sbis"})
_ENDS = frozenset({"ijmp", "icall", "reti", "sleep", "bad", "blank"})
_CYCLES = {
    "adiw": 2, "sbiw": 2, "mul": 2, "muls": 2, "mulsu": 2, "fmul": 2, "fmuls": 2, "fmulsu": 2,
    "ldd": 2, "std": 2, "ld": 2, "st": 2, "lpm": 3, "lpm0": 3, "push": 2, "pop": 2, "sbi": 2,
    "cbi": 2, "rjmp": 2, "jmp": 3, "rcall": 3, "call": 4, "icall": 3, "ijmp": 2, "ret": 4,
    "reti": 4,
}


def _flags_written(ins: _Ins) -> frozenset[str]:
    op = ins[0]
    if op in ("bset", "bclr") and ins[1] < 6:
        return frozenset(_FLAGS[ins[1]])
    if op == "sts" and ins[2] == _SREG:
        return _ALL
    return _WRITES.get(op, frozenset())


def _flags_read(ins: _Ins, wanted: Iterable[str]) -> frozenset[str]:
    """What an instruction needs of the flags, where ``wanted`` of its own are used later."""
    op = ins[0]
    if op == "lds" and ins[2] == _SREG:
        return _ALL
    if op in ("brbc", "brbs"):
        return frozenset(_FLAGS[ins[1]]) if ins[1] < 6 else frozenset()
    needs = "C" if op in _CARRIES else ""
    if op in _KEEPS_Z and "Z" in wanted:
        needs += "Z"
    return frozenset(needs)


# ---------------------------------------------------------------------------
# Translating
# ---------------------------------------------------------------------------


class _Path:
    """The instructions from one address on, along the way a program most likely goes."""

    def __init__(self, words: list[int], start: int, bus: Bus) -> None:
        self.words = words
        self.start = start
        #: (address, instruction, address after it, where the path goes next or None)
        self.steps: list[tuple[int, _Ins, int, int | None]] = []
        returns: list[int] = []
        seen: set[int] = set()
        pc: int | None = start
        while pc is not None and pc not in seen and len(self.steps) < _LONGEST:
            ins = decode(words, pc)
            op = ins[0]
            if self.steps and op in ("lds", "sbic", "sbis") and (
                ins[2 if op == "lds" else 1] in bus.wants_present
            ):
                break
            seen.add(pc)
            after = (pc + 1 + _is_long(words[pc])) % _WORDS
            to: int | None = after
            if op in _ENDS:
                to = None
            elif op in ("rjmp", "jmp"):
                to = ins[1]
            elif op in ("rcall", "call"):
                returns.append(after)
                to = ins[1]
            elif op == "ret":
                to = returns.pop() if returns else None
            self.steps.append((pc, ins, after, to))
            pc = to
        #: Where it carries on when the path runs out; None where the last step says.
        self.end = pc


class _Writer:
    """The Python for one path."""

    def __init__(self, path: _Path, bus: Bus, live: Callable[[int], frozenset[str]]) -> None:
        self.path = path
        self.bus = bus
        self.live = live
        self.lines: list[str] = []
        self.held: set[int] = set()
        self.changed: set[int] = set()
        self.known: set[str] = set()
        self.worked_out: set[str] = set()
        self.cycles = 0
        self.readers: dict[str, Callable[[int], int]] = {}
        #: Whether it does what ``Bus.stirs`` counts without going by the bus's own ways, and
        #: whether it looks at a pin so.
        self.stirs = self.looks = False
        #: Whether it takes the rounds of a countdown at once.
        self.counts = False

    def reader(self, address: int) -> str:
        name = f"READ{address}"
        if address in self.bus.wants_present:
            self.looks = True
        else:
            self.stirs = True
        self.readers[name] = self.bus.reader(address)
        return name

    # -- pieces ------------------------------------------------------------

    def say(self, line: str) -> None:
        self.lines.append(line)

    def reg(self, n: int) -> str:
        if n not in self.held:
            self.say(f"r{n}=D[{n}]")
            self.held.add(n)
        return f"r{n}"

    def set_reg(self, n: int) -> str:
        self.held.add(n)
        self.changed.add(n)
        return f"r{n}"

    def flag(self, name: str) -> str:
        if name not in self.known:
            self.say(f"{name}=X[{FLAG_C + _FLAGS.index(name)}]")
            self.known.add(name)
        return name

    def set_flags(self, wanted: frozenset[str], **says: str) -> None:
        for name, how in says.items():
            if name in wanted:
                self.say(f"{name}={how}")
                self.known.add(name)
                self.worked_out.add(name)

    def leave(self, cycles: int, live: frozenset[str]) -> list[str]:
        """What puts the whole machine back in ``D`` and ``X``."""
        out = [f"D[{n}]=r{n}" for n in sorted(self.changed)]
        out += [f"X[{FLAG_C + _FLAGS.index(f)}]={f}" for f in sorted(self.worked_out & live)]
        out.append(f"X[0]+={cycles}")
        return out

    def go(self, to: int, cycles: int, indent: str = "") -> None:
        for line in self.leave(cycles, self.live(to)):
            self.say(indent + line)
        if to == self.path.start:
            self.say(f"{indent}if X[0]<X[1]:continue")
        self.say(f"{indent}return {to}")

    def pointer(self, p: int, offset: int = 0) -> None:
        low, high = self.reg(p), self.reg(p + 1)
        self.say(f"a=({low}|{high}<<8)" + (f"{offset:+d}" if offset else ""))

    def set_pointer(self, p: int, value: str) -> None:
        self.say(f"b={value}&65535;{self.set_reg(p)}=b&255;{self.set_reg(p + 1)}=b>>8")

    # -- memory ------------------------------------------------------------

    def load(self, d: int, address: int | None, pc: int, live: frozenset[str]) -> None:
        now = f"X[0]+{self.cycles}"
        if address is None:
            again = ";".join([*self.leave(self.cycles, live), f"X[1]=0;return {pc}"])
            self.say(f"if a>={self.bus.ram}:v=D[a&65535]\nelif a in PRESENT and not PRESENT_NOW({now}):{again}"
                     f"\nelse:v=READ(a,{now})")
            self.say(f"{self.set_reg(d)}=v")
        elif address == _SREG:
            bits = "|".join(f"{self.flag(f)}<<{k}" for k, f in enumerate(_FLAGS))
            self.say(f"{self.set_reg(d)}={bits}|X[{FLAG_T}]<<6|X[{FLAG_I}]<<7")
        elif address in (_SPL, _SPH):
            self.say(f"{self.set_reg(d)}=X[2]" + (">>8" if address == _SPH else "&255"))
        elif address in self.bus.hears_reads or address < 32:
            self.say(f"{self.set_reg(d)}={self.reader(address)}({now})")
        else:
            self.say(f"{self.set_reg(d)}=D[{address}]")

    def store(self, r: int, address: int | None) -> None:
        value = self.reg(r)
        now = f"X[0]+{self.cycles}"
        if address is None:
            self.say(f"if a>={self.bus.ram}:D[a&65535]={value}\nelse:WRITE(a,{value},{now})")
        elif address == _SREG:
            for k, f in enumerate(_FLAGS):
                self.say(f"{f}={value}>>{k}&1")
                self.known.add(f)
                self.worked_out.add(f)
            self.say(f"X[{FLAG_T}]={value}>>6&1;X[{FLAG_I}]={value}>>7")
        elif address == _SPL:
            self.say(f"X[2]=X[2]&65280|{value}")
        elif address == _SPH:
            self.say(f"X[2]=X[2]&255|{value}<<8")
        elif address in self.bus.hears_writes or address < 32:
            self.say(f"WRITE({address},{value},{now})")
        else:
            self.say(f"D[{address}]={value}")

    # -- arithmetic --------------------------------------------------------

    def calculate(self, ins: _Ins, wanted: frozenset[str]) -> bool:
        """An instruction that only works on registers; False for any other."""
        op, d, r, _ = ins
        signs = wanted & frozenset("NVS")
        if op in ("add", "adc"):
            x, y = self.reg(d), self.reg(r)
            self.say(f"t={x}+{y}" + (f"+{self.flag('C')}" if op == "adc" else ""))
            if signs:
                self.set_flags(_ALL, N="t>>7&1", V=f"(~({x}^{y})&({x}^t))>>7&1", S="N^V")
            self.set_flags(wanted, H=f"({x}^{y}^t)>>4&1", C="t>>8", Z="not t&255")
            self.say(f"{self.set_reg(d)}=t&255")
        elif op in ("sub", "sbc", "cp", "cpc", "subi", "sbci", "cpi"):
            x, y = self.reg(d), str(r) if op[-1] == "i" else self.reg(r)
            if op in _KEEPS_Z and "Z" in wanted:
                self.flag("Z")
            self.say(f"t={x}-{y}" + (f"-{self.flag('C')}" if op in _CARRIES else ""))
            if signs:
                self.set_flags(_ALL, N="t>>7&1", V=f"(({x}^{y})&({x}^t))>>7&1", S="N^V")
            zero = "Z and not t&255" if op in _KEEPS_Z else "not t&255"
            self.set_flags(wanted, H=f"({x}^{y}^t)>>4&1", C="t>>8&1", Z=zero)
            if op[:2] != "cp":
                self.say(f"{self.set_reg(d)}=t&255")
        elif op in ("and", "or", "eor", "andi", "ori"):
            if op == "eor" and d == r:
                self.say(f"{self.set_reg(d)}=0")
            else:
                x, y = self.reg(d), str(r) if op[-1] == "i" else self.reg(r)
                sign = {"and": "&", "or": "|", "eor": "^"}[op.removesuffix("i")]
                self.say(f"{self.set_reg(d)}={x}{sign}{y}")
            self.set_flags(wanted, Z=f"not r{d}", N=f"r{d}>>7", V="0", S=f"r{d}>>7")
        elif op in ("inc", "dec"):
            x = self.reg(d)
            self.say(f"{self.set_reg(d)}={x}{'+' if op == 'inc' else '-'}1&255")
            edge = f"r{d}=={128 if op == 'inc' else 127}"
            self.set_flags(wanted, Z=f"not r{d}", N=f"r{d}>>7", V=edge, S=f"(r{d}>>7)^({edge})")
        elif op == "com":
            self.say(f"r{d}={self.reg(d)}^255")
            self.set_reg(d)
            self.set_flags(wanted, C="1", Z=f"not r{d}", N=f"r{d}>>7", V="0", S=f"r{d}>>7")
        elif op == "neg":
            x = self.reg(d)
            self.say(f"t={x};{self.set_reg(d)}=-t&255")
            self.set_flags(wanted, H=f"(t|r{d})>>3&1", C=f"r{d}!=0", Z=f"not r{d}", N=f"r{d}>>7",
                           V=f"r{d}==128", S=f"(r{d}>>7)^(r{d}==128)")
        elif op in ("lsr", "asr", "ror"):
            x = self.reg(d)
            into = {"lsr": "", "asr": f"|{x}&128", "ror": "|C<<7"}[op]
            if op == "ror":
                self.flag("C")
            self.say(f"t={x}&1;{self.set_reg(d)}={x}>>1{into}")
            self.set_flags(wanted, C="t", Z=f"not r{d}", N=f"r{d}>>7", V=f"(r{d}>>7)^t", S="t")
        elif op in ("adiw", "sbiw"):
            self.pointer(d)
            self.say(f"t=a{'+' if op == 'adiw' else '-'}{r}")
            edge = "~a&t" if op == "adiw" else "a&~t"
            self.set_flags(wanted, C="t>>16&1", Z="not t&65535", N="t>>15&1",
                           V=f"({edge})>>15&1", S=f"(t^({edge}))>>15&1")
            self.set_pointer(d, "t")
        elif op in ("mul", "muls", "mulsu", "fmul", "fmuls", "fmulsu"):
            x, y = self.reg(d), self.reg(r)
            if op in ("muls", "mulsu", "fmuls", "fmulsu"):
                x = f"({x}-(({x}&128)<<1))"
            if op in ("muls", "fmuls"):
                y = f"({y}-(({y}&128)<<1))"
            self.say(f"t={x}*{y}&65535")
            shifted = "t<<1&65535" if op[0] == "f" else "t"
            self.say(f"b={shifted};{self.set_reg(0)}=b&255;{self.set_reg(1)}=b>>8")
            self.set_flags(wanted, C="t>>15", Z="not b")
        elif op == "mov":
            x = self.reg(r)
            self.say(f"{self.set_reg(d)}={x}")
        elif op == "movw":
            x, y = self.reg(r), self.reg(r + 1)
            self.say(f"{self.set_reg(d)}={x};{self.set_reg(d + 1)}={y}")
        elif op == "ldi":
            self.say(f"{self.set_reg(d)}={r}")
        elif op == "swap":
            x = self.reg(d)
            self.say(f"{self.set_reg(d)}=({x}<<4|{x}>>4)&255")
        elif op == "bst":
            self.say(f"X[{FLAG_T}]={self.reg(d)}>>{r}&1")
        elif op == "bld":
            x = self.reg(d)
            self.say(f"{self.set_reg(d)}={x}&{255 - (1 << r)}|X[{FLAG_T}]<<{r}")
        elif op != "nop":
            return False
        return True

    # -- the path ----------------------------------------------------------

    def write(self) -> str:
        steps = self.path.steps
        # Backwards over the path: which flags does anything still read after each step?
        wants: list[frozenset[str]] = []
        before: list[frozenset[str]] = []
        live = self.live(self.path.end) if self.path.end is not None else _ALL
        for _, ins, after, _ in reversed(steps):
            for out in self._ways_out(ins, after):
                live |= self.live(out)
            if ins[0] == "ret":
                live = _ALL  # it may turn out to go somewhere nobody looked at
            wants.append(live & _flags_written(ins))
            live = (live - _flags_written(ins)) | _flags_read(ins, wants[-1])
            before.append(live)
        wants.reverse()
        before.reverse()

        self.count_down()
        for k, (pc, ins, after, to) in enumerate(steps):
            if not self.calculate(ins, wants[k]):
                self.act(pc, ins, after, to, before[k], wants[k])
            self.cycles += _CYCLES.get(ins[0], 2 if ins[0] in ("lds", "sts") and ins[3] == 2 else 1)
        if self.path.end is not None:
            self.go(self.path.end, self.cycles)
        body = "\n".join("  " + part for line in self.lines for part in line.split("\n"))
        return f"def path():\n while 1:\n{body}\n"

    def count_down(self) -> None:
        """A path that begins by taking one off a number until it is nought -- what every delay
        is made of -- does all its rounds but the last in one go, as far as the clock may run.
        The last is done as any other, so the flags and the way out are what they were."""
        counts: list[int] = []
        cycles = 0
        for _, (op, d, r, _), _, _ in self.path.steps:
            if op == "brbc" and _FLAGS[d:d + 1] == "Z" and r == self.path.start and counts:
                break
            if not counts and op == "sbiw" and r == 1:
                counts = [d, d + 1]
            elif not counts and op in ("dec", "subi") and (op == "dec" or r == 1):
                counts = [d]
                one = op
            elif counts and op == "sbci" and r == 0 and d not in counts and one == "subi":
                counts.append(d)
            else:
                return
            if op == "sbiw":
                one = op
            cycles += _CYCLES.get(op, 1)
        else:
            return
        self.counts = True
        cycles += 2
        number = "|".join(f"D[{n}]" + (f"<<{8 * k}" if k else "") for k, n in enumerate(counts))
        top = 1 << 8 * len(counts)
        self.say(f"n={number}")
        self.say(f"k=min((n or {top})-1,(X[1]-X[0]-1)//{cycles})")
        self.say("if k>0:")
        self.say(f" n=(n or {top})-k;X[0]+=k*{cycles}")
        for k, n in enumerate(counts):
            self.say(f" D[{n}]=n>>{8 * k}&255")

    def _ways_out(self, ins: _Ins, after: int) -> list[int]:
        """Where a step may leave the path for, besides its end."""
        op = ins[0]
        if op in ("brbc", "brbs"):
            return [ins[2]]
        if op in _SKIPS:
            return [(after + 1 + _is_long(self.path.words[after])) % _WORDS]
        if (op == "bset" and ins[1] == 7) or (op == "sts" and ins[2] == _SREG):
            return [after]
        return []

    def act(
        self, pc: int, ins: _Ins, after: int, to: int | None, before: frozenset[str],
        wanted: frozenset[str],
    ) -> None:
        """Everything that is not arithmetic: memory, the peripherals and where to go."""
        op, d, r, q = ins
        now = f"X[0]+{self.cycles}"
        cycles = self.cycles
        if self.path.steps[0][0] == pc and (
            (op == "lds" and r in self.bus.wants_present)
            or (op in ("sbic", "sbis") and d in self.bus.wants_present)
        ):
            self.say(f"if not PRESENT_NOW(X[0]):X[1]=0;return {pc}")
        if op == "lds":
            self.load(d, r, pc, before)
        elif op == "sts":
            self.store(d, r)
            if r == _SREG:
                self._look_up(after, cycles + 1)
        elif op in ("ldd", "ld"):
            step = q if op == "ld" else 0
            self.pointer(r, -1 if step == 2 else 0 if op == "ld" else q)
            self.load(d, None, pc, before)
            if step:
                self.set_pointer(r, "a+1" if step == 1 else "a")
        elif op in ("std", "st"):
            step = q if op == "st" else 0
            self.pointer(r, -1 if step == 2 else 0 if op == "st" else q)
            self.store(d, None)
            if step:
                self.set_pointer(r, "a+1" if step == 1 else "a")
        elif op in ("lpm", "lpm0"):
            self.pointer(30)
            row = "v=ROW(a);" if _after_spmcsr(self.path.words, pc) else ""
            flash = f"FLASH[a&{FLASH_BYTES - 1}]"
            self.say(f"{row}{self.set_reg(0 if op == 'lpm0' else d)}="
                     + (f"{flash} if v is None else v" if row else flash))
            if op == "lpm" and r:
                self.set_pointer(30, "a+1")
        elif op == "push":
            self.say(f"a=X[2];D[a]={self.reg(d)};X[2]=a-1&65535")
        elif op == "pop":
            self.say(f"a=X[2]+1&65535;{self.set_reg(d)}=D[a];X[2]=a")
        elif op in ("sbi", "cbi"):
            on = op == "sbi"
            if d in self.bus.hears_writes:
                self.say(f"SET_BIT({d},{r},{on},{now})")
            else:
                self.say(f"D[{d}]" + (f"|={1 << r}" if on else f"&={255 - (1 << r)}"))
        elif op in ("bset", "bclr"):
            level = int(op == "bset")
            if d < 6:
                self.set_flags(wanted, **{_FLAGS[d]: str(level)})
            else:
                self.say(f"X[{FLAG_C + d}]={level}")
                if d == 7 and level and decode(self.path.words, after)[0] != "sleep":
                    # The chip runs one more instruction before an interrupt, which only
                    # matters to ``sei; sleep``: that must not lose the wake-up between them.
                    self._look_up(after, cycles + 1)
        elif op in ("brbc", "brbs"):
            test = self.flag(_FLAGS[d]) if d < 6 else f"X[{FLAG_C + d}]"
            self.say(f"if {'not ' if op == 'brbc' else ''}{test}:")
            self.go(r, cycles + 2, " ")
        elif op in _SKIPS:
            self.skip(ins, after, now)
        elif op in ("rcall", "call"):
            self.say(f"a=X[2];D[a]={after & 255};D[a-1]={after >> 8};X[2]=a-2&65535")
        elif op == "icall":
            self.pointer(30)
            self.say(f"e=a&{_WORDS - 1}")
            self.say(f"a=X[2];D[a]={after & 255};D[a-1]={after >> 8};X[2]=a-2&65535")
            self.finish(cycles + 3, "e")
        elif op == "ijmp":
            self.pointer(30)
            self.say(f"e=a&{_WORDS - 1}")
            self.finish(cycles + 2, "e")
        elif op in ("ret", "reti"):
            self.say(f"a=X[2]+2&65535;X[2]=a;e=(D[a]|D[a-1]<<8)&{_WORDS - 1}")
            if op == "reti":
                self.say(f"X[{FLAG_I}]=1")
                self.say(f"if X[{PENDING}]:X[1]=0")
            if to is None:
                self.finish(cycles + 4, "e")
            else:
                back = ";".join(self.leave(cycles + 4, _ALL))
                self.say(f"if e!={to}:{back};return e")
        elif op == "sleep":
            self.say("SLEEP();X[1]=0")
            self.finish(cycles + 1, str(after))
        elif op == "wdr":
            self.say(f"KICK({now})")
            self.stirs = True
        elif op == "spm":
            self.say(f"raise FAULT('program-writes-flash',{pc})")
        elif op not in ("rjmp", "jmp"):  # the path itself has gone there
            self.say(f"raise FAULT('program-{'blank' if op == 'blank' else 'instruction'}',{pc})")

    def _look_up(self, after: int, cycles: int) -> None:
        """Interrupts may just have been let in: leave if one is waiting."""
        out = ";".join(self.leave(cycles, self.live(after)))
        self.say(f"if X[{PENDING}] and X[{FLAG_I}]:{out};X[1]=0;return {after}")

    def finish(self, cycles: int, to: str) -> None:
        for line in self.leave(cycles, _ALL):
            self.say(line)
        self.say(f"return {to}")

    def skip(self, ins: _Ins, after: int, now: str) -> None:
        op, d, r, _ = ins
        if op == "cpse":
            x, y = self.reg(d), self.reg(r)
            test = f"{x}=={y}"
        elif op in ("sbrc", "sbrs"):
            test = f"{self.reg(d)}&{1 << r}"
        elif d in self.bus.hears_reads:
            test = f"{self.reader(d)}({now})&{1 << r}"
        else:
            test = f"D[{d}]&{1 << r}"
        long = _is_long(self.path.words[after])
        self.say(f"if not {test}:" if op in ("sbrc", "sbic") else f"if {test}:")
        self.go((after + 1 + long) % _WORDS, self.cycles + 2 + long, " ")


# ---------------------------------------------------------------------------
# Arduino's delay
# ---------------------------------------------------------------------------

_TCNT0, _TIFR0 = 0x46, 0x35
#: The core's ``micros``, from interrupts off to its return: the overflows counted so far (at
#: an address of the program's own) and timer 0's count, as microseconds in r22 to r25.
_MICROS: tuple[_Ins, ...] = (
    ("lds", 19, _SREG, 1), ("bclr", 7, 0, 0),
    ("lds", 24, -1, 2), ("lds", 25, -1, 2), ("lds", 26, -1, 2), ("lds", 27, -1, 2),
    ("lds", 18, _TCNT0, 1), ("sbis", _TIFR0, 0, 0), ("rjmp", -1, 0, 0),
    ("cpi", 18, 255, 0), ("brbs", 1, -1, 0), ("adiw", 24, 1, 0), ("adc", 26, 1, 0),
    ("adc", 27, 1, 0), ("sts", 19, _SREG, 1), ("mov", 27, 26, 0), ("mov", 26, 25, 0),
    ("mov", 25, 24, 0), ("eor", 24, 24, 0), ("movw", 22, 24, 0), ("movw", 24, 26, 0),
    ("add", 22, 18, 0), ("adc", 23, 1, 0), ("adc", 24, 1, 0), ("adc", 25, 1, 0),
    ("ldi", 20, -1, 0), ("add", 22, 22, 0), ("adc", 23, 23, 0), ("adc", 24, 24, 0),
    ("adc", 25, 25, 0), ("dec", 20, 0, 0), ("brbc", 1, -1, 0), ("ret", 0, 0, 0),
)


def _after_spmcsr(words: list[int], pc: int) -> bool:
    """Whether the instruction before the one at ``pc`` writes the register that says what an
    ``lpm`` reads: by OUT, or by the two words of STS."""
    return words[pc - 1] & 0xFE0F == 0xBE07 or (
        words[pc - 1] == 0x57 and words[pc - 2] & 0xFE0F == 0x9200)


def _listed(words: list[int], pc: int, count: int) -> list[tuple[int, _Ins]]:
    out = []
    for _ in range(count):
        out.append((pc, decode(words, pc)))
        pc = (pc + 1 + _is_long(words[pc])) % _WORDS
    return out


def _micros_shift(words: list[int], pc: int) -> int:
    """How far ``micros`` at ``pc`` shifts the count to make microseconds of it; 0 when what is
    there is not ``micros``, to the last instruction."""
    there = _listed(words, pc, len(_MICROS))
    for (_, ins), known in zip(there, _MICROS, strict=True):
        if any(b not in (-1, a) for a, b in zip(ins, known, strict=True)):
            return 0
    at = [a for a, _ in there]
    count = there[2][1][2]
    if (
        [ins[2] for _, ins in there[2:6]] != [count + k for k in range(4)]
        or count < RAM
        or (there[8][1][1], there[10][1][2], there[31][1][2]) != (at[14], at[14], at[26])
    ):
        return 0
    return there[25][1][2]


def _waits(words: list[int]) -> dict[int, tuple[int, int]]:
    """Where a program does nothing but ``while (micros() - start < so many)``, as ``delay``
    does: by where a round begins, how many and ``micros``'s shift. That is at the call, or at
    a look at whether any milliseconds are left, which is the same every round."""
    out: dict[int, tuple[int, int]] = {}
    for pc in range(11, _WORDS - 5):
        if words[pc] & 0xF0F0 != 0x3060:  # comparing r22 with a number
            continue
        for at in (pc - 6, pc - 5):
            call, *subtract, low, high, third, fourth, back = (
                ins for _, ins in _listed(words, at, 10)
            )
            head = back[2]
            left = [ins for _, ins in _listed(words, head, 5)]
            if (
                call[0] in ("call", "rcall")
                and [ins[:2] for ins in subtract]
                == [("sub", 22), ("sbc", 23), ("sbc", 24), ("sbc", 25)]
                and all(ins[2] < 18 for ins in subtract)
                and (low[:2], high[:2]) == (("cpi", 22), ("sbci", 23))
                and (third, fourth) == (("cpc", 24, 1, 0), ("cpc", 25, 1, 0))
                and back[:2] == ("brbs", 0)
                and (head == at or (head == at - 5 and left[4][:2] == ("brbs", 1) and all(
                    ins[0] == ("cpc" if k else "cp") and ins[1] < 18 and ins[2] == 1
                    for k, ins in enumerate(left[:4]))))
                and (shift := _micros_shift(words, call[1]))
            ):
                out[head] = (low[2] | high[2] << 8, shift)
    return out


class Cpu:
    """A program and where it has got to.

    ``d`` is the chip's data memory as the program addresses it: 32 registers, the
    peripherals' registers and the RAM. ``x`` is the rest, by the names at the top.
    """

    def __init__(self, flash: bytes, bus: Bus) -> None:
        self.flash = flash
        self.words = [flash[k] | flash[k + 1] << 8 for k in range(0, FLASH_BYTES, 2)]
        self.d = bytearray(65536 + 64)
        self.x: list[int] = [0] * 12
        self.x[STACK] = bus.ram_end
        self.pc = 0
        self._bus = bus
        self._paths: list[Callable[[], int] | None] = [None] * _WORDS
        self._live: dict[int, frozenset[str]] = {}
        #: Where the paths begin that stir something, and those that look at a pin.
        self._stirring: set[int] = set()
        self._looking: set[int] = set()
        self._counting: set[int] = set()
        #: How many runs to let by before looking for a round again, and the last such number.
        self._rest = self._patience = 0
        self._waits = _waits(self.words)

    def reset(self) -> None:
        """Start the program again. What is in the RAM stays, as on the chip."""
        self.d[: self._bus.ram] = bytes(self._bus.ram)
        cycles = self.x[CYCLES]
        self.x[:] = [cycles, 0, self._bus.ram_end, *[0] * 9]
        self.pc = 0

    def run(self) -> None:
        """Go on until ``x[STOP]``, or whatever the bus moves that to on the way."""
        x, paths = self.x, self._paths
        if self._waits and x[STOP] - x[CYCLES] > _WORTH_IT:
            self._wait()
        if self._rest:
            self._rest -= 1
        elif x[STOP] - x[CYCLES] > _WORTH_IT:
            self._go_round()
        pc = self.pc
        try:
            while x[0] < x[1]:
                path = paths[pc]
                if path is None:
                    path = paths[pc] = self._translate(pc)
                pc = path()
        finally:
            self.pc = pc

    def _wait(self) -> None:
        """While the program is in ``delay``, take all its rounds up to ``STOP`` but the last at
        once, or up to the one that finds a millisecond is over."""
        x = self.x
        stop, began, head = x[STOP], 0, -1
        x[STOP] = 1  # back after every path
        left = _TO_THE_CALL
        try:
            while left and x[STOP] == 1 and x[CYCLES] < stop:
                left -= 1
                if self.pc in self._waits:
                    if self.pc == head:
                        turn = x[CYCLES] - began
                        turns = self._same_turns(head, turn, stop - x[CYCLES])
                        if turns > 0:
                            x[CYCLES] += turns * turn
                            left = _TO_THE_CALL
                    head, began = self.pc, x[CYCLES]
                path = self._paths[self.pc]
                if path is None:
                    path = self._paths[self.pc] = self._translate(self.pc)
                self.pc = path()
        finally:
            if x[STOP] == 1:
                x[STOP] = stop

    def _same_turns(self, head: int, turn: int, ahead: int) -> int:
        """How many more rounds of ``turn`` cycles go as the one just done. Between two of them
        the count only goes up, so if one does not find the time over, none before it does."""
        d = self.d
        long, shift = self._waits[head]
        every = self._bus.counts_up(_TCNT0)
        if not every or d[1]:
            return 0
        # The round has left the count it read in r18, and in r22 to r25 the time that has gone
        # by, less ``long`` in the second byte, as the compare leaves it.
        low = d[22]
        second = d[23] + (long >> 8) + (low < long & 255) & 255
        gone = low | second << 8 | d[24] << 16 | d[25] << 24
        counts = min(254 - d[18], (long - 1 - gone) >> shift) - 1
        return min(counts * every // turn, ahead // turn - 1)

    def _go_round(self) -> None:
        """Find out whether the program is going round and round, and if it is, take all the
        rounds but the last at once. Either way the machine is where running it leads."""
        x, d, bus = self.x, self.d, self._bus
        end = bus.ram_end + 1
        stop, began = x[STOP], x[CYCLES]
        start = pc = self.pc
        memory, rest, stirs, looks = d[:end], x[STACK:], bus.stirs, bus.looks
        again = 1
        looked = found = gave_up = False
        # Back after every path, or a loop that is one path would not come out of it.
        x[STOP] = 1
        try:
            for count in range(_ROUND):
                path = self._paths[pc]
                if path is None:
                    path = self._paths[pc] = self._translate(pc)
                if pc in self._stirring:
                    gave_up = True
                    break
                looked = looked or pc in self._looking
                if pc in self._counting:
                    x[STOP] = stop
                    pc = path()
                    if x[STOP] == stop:
                        x[STOP] = 1
                else:
                    pc = path()
                if x[STOP] != 1 or bus.stirs != stirs or x[CYCLES] >= stop:
                    break
                if pc == start and x[STACK:] == rest and d[:end] == memory:
                    found = True
                    break
                if count == again:
                    # What it was at first may be nowhere on the round: look for where it is now.
                    again *= 2
                    start, began, memory, rest = pc, x[CYCLES], d[:end], x[STACK:]
            else:
                gave_up = True
        finally:
            self.pc = pc
        if x[STOP] == 1:
            x[STOP] = stop
        if gave_up or bus.stirs != stirs:
            self._patience = self._rest = min(2 * self._patience + 1, _MOST_PATIENCE)
        if not found:
            return
        self._patience = 0
        if looked or bus.looks != looks:
            stop = min(stop, bus.present_until())
        turn = x[CYCLES] - began
        x[CYCLES] += max((stop - x[CYCLES]) // turn, 0) * turn

    def interrupt(self, vector: int) -> None:
        """Go to an interrupt's own code; the program carries on where it was when that is
        done."""
        x, d = self.x, self.d
        at = x[STACK]
        d[at], d[at - 1] = self.pc & 255, self.pc >> 8
        x[STACK] = at - 2 & 65535
        x[FLAG_I] = 0
        x[CYCLES] += 4
        self.pc = vector

    @property
    def sreg(self) -> int:
        """The status register. Between paths it may leave out what nothing will read."""
        return sum(int(bool(self.x[FLAG_C + k])) << k for k in range(8))

    def step(self) -> None:
        """One instruction, with every flag worked out: for looking at, not for speed."""
        self.x[STOP] = self.x[CYCLES] + 1
        path = _Path(self.words, self.pc, self._bus)
        _, ins, _, to = path.steps[0]
        path.steps = path.steps[:1]
        path.end = None if ins[0] == "ret" else to
        self.pc = self._compiled(_Writer(path, self._bus, lambda _: _ALL))()

    def _translate(self, pc: int) -> Callable[[], int]:
        writer = _Writer(_Path(self.words, pc, self._bus), self._bus, self._live_at)
        made = self._compiled(writer)
        if writer.stirs:
            self._stirring.add(pc)
        if writer.counts:
            self._counting.add(pc)
        if writer.looks:
            self._looking.add(pc)
        return made

    def _compiled(self, writer: _Writer) -> Callable[[], int]:
        bus = self._bus
        names: dict[str, object] = {
            "D": self.d, "X": self.x, "FLASH": self.flash, "READ": bus.read, "WRITE": bus.write,
            "SET_BIT": bus.set_bit, "PRESENT": bus.wants_present, "PRESENT_NOW": bus.present,
            "SLEEP": bus.sleep, "KICK": bus.kick, "FAULT": Fault,
            "ROW": bus.signature,
        }
        source = writer.write()
        names.update(writer.readers)
        # The source is this module's own, made of decoded numbers; nothing in the program's
        # file reaches it as text.
        exec(compile(source, "<avr>", "exec"), names)
        path: Callable[[], int] = names["path"]  # type: ignore[assignment]
        return path

    def _live_at(self, pc: int) -> frozenset[str]:
        """The flags something may still read from ``pc`` on."""
        if pc not in self._live:
            self._live[pc] = self._look_ahead(pc, 24)
        return self._live[pc]

    def _look_ahead(self, pc: int, fuel: int) -> frozenset[str]:
        live: frozenset[str] = frozenset()
        gone: frozenset[str] = frozenset()
        while fuel > 0 and gone != _ALL:
            fuel -= 1
            ins = decode(self.words, pc)
            op = ins[0]
            live |= _flags_read(ins, _ALL) - gone
            gone |= _flags_written(ins)
            after = (pc + 1 + _is_long(self.words[pc])) % _WORDS
            if op in _ENDS or op == "ret":
                break
            if op in ("rjmp", "jmp", "rcall", "call"):
                pc = ins[1]
                continue
            if op in ("brbc", "brbs"):
                fuel //= 2
                live |= self._look_ahead(ins[2], fuel) - gone
            elif op in _SKIPS:
                fuel //= 2
                skipped = (after + 1 + _is_long(self.words[after])) % _WORDS
                live |= self._look_ahead(skipped, fuel) - gone
            pc = after
        return live | (_ALL - gone)
