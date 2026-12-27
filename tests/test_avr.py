"""The AVR processor (src/perfboard_studio/avr.py) and the chip around it (atmega.py).

The flags are worked out by hand from the AVR Instruction Set Manual. While this was written the
same core was also run beside avr8js 0.21.1 over 6 000 random programs, and agreed but for two
mistakes of avr8js's own: the half carry, which it takes from bit 0, and NEG of 0x80.
"""

from __future__ import annotations

import pathlib
import random

import pytest

from perfboard_studio import avr
from perfboard_studio.atmega import ATmega328P
from perfboard_studio.avr import CYCLES, RAM_END, STACK, STOP, Cpu, Fault, HexError, read_hex

PROGRAMS = pathlib.Path(__file__).resolve().parent / "avr_programs"
HZ = 16_000_000


class Memory:
    """A bus with nothing on it but memory."""

    hears_reads: frozenset[int] = frozenset()
    hears_writes: frozenset[int] = frozenset()
    wants_present: frozenset[int] = frozenset()
    ram, ram_end = 0x100, 0x8FF

    def __init__(self) -> None:
        self.slept = 0
        self.stirs = self.looks = 0

    def read(self, address: int, cycle: int) -> int:
        return self.cpu.d[address]

    def reader(self, address: int):
        return lambda cycle: self.cpu.d[address]

    def write(self, address: int, value: int, cycle: int) -> None:
        self.cpu.d[address] = value

    def set_bit(self, address: int, bit: int, on: bool, cycle: int) -> None:
        raise AssertionError

    def present(self, cycle: int) -> bool:
        return True

    def counts_up(self, address: int) -> int:
        return 0

    def present_until(self) -> int:
        return 1 << 62

    def signature(self, address: int) -> int | None:
        return None

    def sleep(self) -> None:
        self.slept += 1

    def kick(self, cycle: int) -> None: ...


def machine(*words: int) -> Cpu:
    flash = b"".join(w.to_bytes(2, "little") for w in words)
    bus = Memory()
    bus.cpu = Cpu(flash + bytes(32768 - len(flash)), bus)
    return bus.cpu


def two(op: int, d: int, r: int) -> int:
    """An instruction on two registers: 0000 oo rd dddd rrrr."""
    return op << 10 | (r & 16) << 5 | d << 4 | r & 15


ADC, SBC, ADD, CP, SUB, CPC = 7, 2, 3, 5, 6, 1


def flags(cpu: Cpu) -> str:
    return "".join(name for k, name in enumerate("CZNVSHTI") if cpu.sreg >> k & 1)


@pytest.mark.parametrize(
    ("op", "x", "y", "carry", "result", "expected"),
    [
        (ADD, 0x0F, 0x01, 0, 0x10, "H"),
        (ADD, 0xFF, 0x01, 0, 0x00, "CZH"),
        (ADD, 0x7F, 0x01, 0, 0x80, "NVH"),
        (ADD, 0x80, 0x80, 0, 0x00, "CZVS"),
        (ADC, 0x7F, 0x00, 1, 0x80, "NVH"),
        (ADC, 0xFF, 0xFF, 1, 0xFF, "CNSH"),
        (SUB, 0x10, 0x01, 0, 0x0F, "H"),
        (SUB, 0x00, 0x01, 0, 0xFF, "CNSH"),
        (SUB, 0x80, 0x01, 0, 0x7F, "VSH"),
        (SUB, 0x7F, 0xFF, 0, 0x80, "CNV"),
        (SUB, 0x55, 0x55, 0, 0x00, "Z"),
        (CP, 0x01, 0x02, 0, 0x01, "CNSH"),
        (SBC, 0x00, 0x00, 1, 0xFF, "CNSH"),
    ],
)
def test_the_flags_of_a_sum(op, x, y, carry, result, expected) -> None:
    cpu = machine(two(op, 5, 20))
    cpu.d[5], cpu.d[20], cpu.x[3] = x, y, carry
    cpu.step()
    assert cpu.d[5] == result
    assert flags(cpu) == expected


def test_a_wide_compare_is_equal_only_if_every_byte_is() -> None:
    """CPC leaves Z alone where its own bytes match, or 0x0100 would equal 0x0000."""
    cpu = machine(two(CP, 0, 2), two(CPC, 1, 3), two(CP, 0, 2), two(CPC, 3, 3))
    cpu.d[0:4] = bytes([0, 1, 5, 1])
    cpu.step()
    cpu.step()
    assert "Z" not in flags(cpu)
    cpu.d[2] = 0
    cpu.step()
    cpu.step()
    assert "Z" in flags(cpu)


@pytest.mark.parametrize(
    ("word", "before", "after", "expected"),
    [
        (0x9401, 0x80, 0x80, "CNV"),  # NEG: only 0x80 overflows
        (0x9401, 0x01, 0xFF, "CNSH"),
        (0x9401, 0x00, 0x00, "Z"),
        (0x9400, 0x55, 0xAA, "CNS"),  # COM always sets C
        (0x9403, 0x7F, 0x80, "NV"),  # INC and DEC leave C alone
        (0x940A, 0x80, 0x7F, "VS"),
        (0x9406, 0x01, 0x00, "CZVS"),  # LSR
        (0x9405, 0x81, 0xC0, "CNS"),  # ASR
        (0x9402, 0x1E, 0xE1, ""),  # SWAP touches none
    ],
)
def test_the_flags_of_one_register(word, before, after, expected) -> None:
    cpu = machine(word)
    cpu.d[0] = before
    cpu.step()
    assert (cpu.d[0], flags(cpu)) == (after, expected)


def test_multiplying_signed_unsigned_and_fractional() -> None:
    cpu = machine(0x9F01, 0x0201, 0x0301, 0x0309)  # MUL, MULS, MULSU, FMUL of r16 and r17
    for expected in (0xFF * 2, 0xFFFE, 0xFFFE, 0xFF * 2 * 2):
        cpu.d[16], cpu.d[17] = 0xFF, 2
        cpu.step()
        assert cpu.d[0] | cpu.d[1] << 8 == expected & 0xFFFF


def test_a_word_added_to_and_taken_from() -> None:
    cpu = machine(0x9601, 0x9701)  # ADIW r24,1 ; SBIW r24,1
    cpu.d[24], cpu.d[25] = 0xFF, 0x7F
    cpu.step()
    assert (cpu.d[24], cpu.d[25], flags(cpu)) == (0, 0x80, "NV")
    cpu.step()
    assert (cpu.d[24], cpu.d[25], flags(cpu)) == (0xFF, 0x7F, "VS")


def test_a_call_comes_back_and_costs_what_the_manual_says() -> None:
    # RCALL +1 ; SLEEP ; LDI r16,7 ; RET
    cpu = machine(0xD001, 0x9588, 0xE007, 0x9508)
    cpu.x[STOP] = 1
    cpu.run()
    assert cpu.d[16] == 7
    assert cpu.x[STACK] == RAM_END
    assert cpu.x[CYCLES] == 3 + 1 + 4 + 1


def test_a_path_leaves_the_machine_as_single_steps_do() -> None:
    """The point of translating is that nothing can tell: whole paths against one instruction
    at a time, over programs made of everything that works on registers and flags."""
    chance = random.Random(7)
    singles = (0, 1, 2, 3, 5, 6, 7, 10)

    def word() -> int:
        d, r = chance.randrange(32), chance.randrange(32)
        return chance.choice([
            two(chance.choice([1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 0x27, 4]), d, r),
            chance.choice([3, 4, 5, 6, 7, 14]) << 12 | chance.randrange(4096),
            0x9400 | d << 4 | chance.choice(singles),
            0x9600 | chance.randrange(512),
            0xF000 | chance.randrange(2) << 10 | chance.randrange(6) << 3 | chance.randrange(7),
            chance.choice([0xFC00, 0xFE00, 0xFA00, 0xF800]) | d << 4 | r & 7,
            0xB60F | d << 4 if chance.random() < 0.3 else 0x0100 | r,
        ])

    for _ in range(120):
        words = [word() for _ in range(40)] + [0] * 60 + [0xCFFF]
        start = bytes(chance.randrange(256) for _ in range(32))
        fast, slow = machine(*words), machine(*words)
        fast.d[:32] = slow.d[:32] = start
        while fast.pc < 45:
            fast.x[STOP] = fast.x[CYCLES] + 1
            fast.run()
        while slow.pc != fast.pc or slow.x[CYCLES] < fast.x[CYCLES]:
            slow.step()
        assert fast.x[CYCLES] == slow.x[CYCLES]
        assert fast.d[:32] == slow.d[:32]


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("", "hex-empty"),
        ("void setup() {}", "hex-not"),
        (":10000000FF", "hex-not"),
        (":0100000001FF", "hex-damaged"),
        (":048000000102030472", "hex-too-big"),
        (":00000001FF", "hex-empty"),
        (":020010003412A8", "hex-cut"),
    ],
)
def test_a_file_that_is_no_program_is_refused(text: str, code: str) -> None:
    with pytest.raises(HexError) as refused:
        read_hex(text)
    assert refused.value.code == code


def test_a_program_is_put_where_its_file_says() -> None:
    flash = read_hex(":020010003412A8\n:00000001FF\n:not read past the end")
    assert flash[0x10:0x12] == b"\x34\x12"
    assert flash[:0x10] == b"\xff" * 16
    assert len(flash) == 32768


@pytest.mark.parametrize(
    ("words", "code"),
    [
        ([0x0000], "program-blank"),
        ([0x9404], "program-instruction"),
        ([0xE0A0, 0xE0B0, 0x910C], "program-register"),  # LD r16,X with X at a register
        ([0x95E8], "program-writes-flash"),
    ],
)
def test_what_the_chip_cannot_do_stops_the_program_and_says_so(words, code) -> None:
    flash = b"".join(w.to_bytes(2, "little") for w in words).ljust(32768, b"\xff")
    chip = ATmega328P(flash, HZ)
    with pytest.raises(Fault) as stopped:
        chip.run(1000)
    assert stopped.value.code == code


# -- the chip ---------------------------------------------------------------


def chip(program: str) -> ATmega328P:
    made = ATmega328P(read_hex((PROGRAMS / f"{program}.hex").read_text()), HZ)
    made.slack = 1 << 40
    return made


def moves_of(made: ATmega328P, seconds: float, pin: int) -> list[tuple[float, str]]:
    found = []
    while made.cycle < seconds * HZ:
        made.run(int(seconds * HZ))
        while made.moves:
            cycle, which, state = made.moves.popleft()
            if which == pin:
                found.append((cycle / HZ, state))
        made.look(made.volts, made.cycle)
    return found


def test_a_timer_interrupt_keeps_time() -> None:
    edges = moves_of(chip("blink"), 0.65, 5)[1:]
    assert [state for _, state in edges] == ["high", "low", "high", "low", "high", "low"]
    for k, (at, _) in enumerate(edges, 1):
        assert at == pytest.approx(0.1 * k, abs=2e-5)


@pytest.mark.parametrize(("volts", "duty"), [(0.0, 1 / 256), (2.5, 129 / 256), (4.0, 205 / 256)])
def test_the_pwm_is_as_wide_as_the_reading(volts: float, duty: float) -> None:
    made = chip("knob")
    made.volts[8] = volts
    made.volts[18] = 5.0
    edges = [(t, s) for t, s in moves_of(made, 0.06, 1) if t > 0.03]
    rises = [t for t, s in edges if s == "high"]
    period = (rises[-1] - rises[0]) / (len(rises) - 1)
    assert period == pytest.approx(256 * 64 / HZ, rel=1e-6)
    falls = [t for t, s in edges if s == "low" and t > rises[0]]
    assert (falls[0] - rises[0]) / period == pytest.approx(duty, abs=1e-6)


def test_a_full_pwm_never_drops() -> None:
    made = chip("knob")
    made.volts[8] = 5.0
    assert [s for t, s in moves_of(made, 0.05, 1) if t > 0.03] == []
    assert made.pin_state(1) == "high"


def test_the_serial_port_takes_the_time_its_speed_gives_it() -> None:
    made = chip("blink")
    assert made.baud == HZ / 16
    moves_of(made, 0.1005, 5)
    assert made.baud == pytest.approx(9615, abs=1)
    assert made.sent == b""  # ten bits at 9600 baud are a millisecond
    moves_of(made, 0.102, 5)
    assert made.sent == b"0"


def test_what_the_chip_has_not_got_is_named_once() -> None:
    # LDI r16,0x40 ; STS ACSR ; STS TCCR0B with an outside clock ; twice over
    words = [0xE406, 0x9300, 0x0050, 0xE006, 0x9300, 0x0045] * 2 + [0xCFFF]
    flash = b"".join(w.to_bytes(2, "little") for w in words).ljust(32768, b"\xff")
    made = ATmega328P(flash, HZ)
    made.run(200)
    assert made.missing == ["comparator", "timer-clock-pin"]


def two_wire(made: ATmega328P, *writes: tuple[int, int]) -> list[int]:
    """What the I2C status register says once each write to its registers has had its effect."""
    said = []
    cycle = 0
    for address, value in writes:
        made.write(address, value, cycle)
        cycle += 10_000
        made.run(cycle)
        said.append(made.cpu.d[0xB9] & 0xF8)
    return said


def test_a_stop_and_a_start_in_one_write_start_again() -> None:
    made = ATmega328P(b"\xff\xcf" + bytes(0x7FFE), 16_000_000)
    control = 0xBC
    # Started; started again without a stop between; a stop and a start at once.
    assert two_wire(made, (control, 0xA4), (control, 0xA4), (control, 0xB4)) == [0x08, 0x10, 0x08]
    assert made.cpu.d[control] & 0x80


def test_i2c_switched_off_forgets_that_it_had_started() -> None:
    made = ATmega328P(b"\xff\xcf" + bytes(0x7FFE), 16_000_000)
    control = 0xBC
    assert two_wire(made, (control, 0xA4), (control, 0x00), (control, 0xA4)) == [0x08, 0xF8, 0x08]


@pytest.mark.parametrize("loop", [
    (0x9701, 0xF7F1),  # sbiw r24, 1; brne
    (0x958A, 0xF7F1),  # dec r24; brne
    (0x5081, 0xF7F1),  # subi r24, 1; brne
    (0x5081, 0x4090, 0x40A0, 0xF7E1),  # subi r24, 1; sbci r25, 0; sbci r26, 0; brne
])
def test_a_countdown_done_at_once_is_the_countdown_done_by_turns(loop: tuple[int, ...]) -> None:
    for low, high, top, after in (
        (1, 0, 0, 10**6), (0, 0, 0, 900), (2, 1, 0, 10**6), (200, 3, 0, 1000), (7, 0, 2, 5000),
        (255, 255, 255, 777), (3, 0, 0, 9),
    ):
        # And one instruction more, so that the loop has a way out.
        fast, slow = machine(*loop, 0x0000, 0xCFFF), machine(*loop, 0x0000, 0xCFFF)
        for cpu in (fast, slow):
            cpu.d[24:27] = bytes((low, high, top))
        out = len(loop)
        while fast.pc < out and fast.x[CYCLES] < after:
            # An interrupt or the circuit stops it wherever it likes.
            fast.x[STOP] = min(fast.x[CYCLES] + 331, after)
            fast.run()
        while slow.x[CYCLES] < fast.x[CYCLES]:
            slow.step()
        assert (slow.pc, slow.x[CYCLES]) == (fast.pc, fast.x[CYCLES])
        assert slow.d[24:27] == fast.d[24:27]


def test_a_long_delay_takes_no_time_to_run() -> None:
    cpu = machine(0x9701, 0xF7F1, 0xCFFF)
    runs = 0
    path = cpu._translate(0)

    def counted() -> int:
        nonlocal runs
        runs += 1
        return path()

    cpu._paths[0] = counted
    cpu.d[24:26] = b"\xff\xff"
    cpu.x[STOP] = 10**6
    while cpu.pc == 0 and cpu.x[CYCLES] < 65535 * 4 - 1:
        cpu.run()
    assert runs == 1 and cpu.x[CYCLES] >= 65535 * 4 - 1


# -- a program that waits ----------------------------------------------------


def states(name: str, stops: list[int], poke: tuple[int, int] | None = None) -> list[object]:
    """Everything the chip is made of at each of ``stops``, with pin D2 pulled down in the third
    fifth of them and ``poke`` written to a register half way."""
    made = chip(name)
    made.slack = 9000
    seen: list[object] = []
    for k, stop in enumerate(stops):
        if poke and k == len(stops) // 2:
            made.write(*poke, made.cycle)
        while made.cycle < stop:
            made.run(stop)
            made.moves.clear()
            volts = list(made.volts)
            volts[2] = 0.0 if 2 <= 5 * k // len(stops) < 4 else 5.0
            made.look(volts, made.cycle)
        seen.append((made.cycle, made.cpu.pc, tuple(made.cpu.x), bytes(made.cpu.d)))
    return seen


@pytest.mark.parametrize("name", ["wait", "remote", "knob", "blink", "clocked", "ping"])
def test_rounds_taken_at_once_leave_the_chip_as_rounds_taken_one_by_one(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    rng = random.Random(name)
    stops, at = [], 0
    for _ in range(150):
        at += rng.choice([17, 300, 1500, 9000, 16000, 40000])
        stops.append(at)
    quick = states(name, stops)
    monkeypatch.setattr(avr, "_WORTH_IT", 1 << 62)
    assert quick == states(name, stops)


@pytest.mark.parametrize("poke", [
    (0x45, 5),  # timer 0 at a sixteenth of its speed, which makes the wait as much longer
    (0x45, 0),  # stopped: the wait never ends
    (0x44, 1),  # counting up and down
    (0x6E, 0),  # its overflow no longer heard of
])
def test_a_wait_on_a_timer_set_otherwise_is_still_the_same(
    poke: tuple[int, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    stops = list(range(7000, 1_400_000, 7000))
    quick = states("wait", stops, poke)
    monkeypatch.setattr(avr, "_WORTH_IT", 1 << 62)
    assert quick == states("wait", stops, poke)


def test_a_wait_and_an_idle_look_at_a_pin_take_no_time_to_run(
    monkeypatch: pytest.MonkeyPatch
) -> None:
    for level, most in ((5.0, 6000), (0.0, 9000)):
        made = chip("wait")
        reads = 0
        for name in ("_port_level", "read"):
            real = getattr(made, name)

            def counted(*args: int, real=real) -> int:
                nonlocal reads
                reads += 1
                return real(*args)

            setattr(made, name, counted)
        timer = made._timers[0]
        count = timer.low_count

        def looked(cycle: int, count=count) -> int:
            nonlocal reads
            reads += 1
            return count(cycle)

        reader = made.reader
        monkeypatch.setattr(made, "reader", lambda address, reader=reader, timer=timer, looked=looked:
                            looked if address == timer.tcnt else reader(address))
        volts = list(made.volts)
        volts[2] = level
        made.look(volts, 0)
        moves_of(made, 0.5, 5)
        # Half a second is 1.6 million rounds of one and 100 000 of the other, and timer 0 calls
        # the program away 488 times.
        assert 0 < reads < most


def test_a_timer_set_to_what_it_was_already_is_left_alone() -> None:
    # Arduino's digitalRead does this at every look at a pin with a PWM.
    made = chip("wait")
    timer = made._timers[0]
    for address in (timer.tccra, timer.tccrb):
        due, stirs = timer.due(), made.stirs
        made.write(address, made.cpu.d[address], 0)
        assert made.stirs == stirs and timer._due == due
        made.write(address, made.cpu.d[address] ^ 1, 0)
        assert made.stirs == stirs + 1


def test_only_the_loop_of_delay_is_taken_for_it() -> None:
    flash = read_hex((PROGRAMS / "wait.hex").read_text())
    words = [flash[k] | flash[k + 1] << 8 for k in range(0, len(flash), 2)]
    [(head, how)] = avr._waits(words).items()
    assert how == (1000, 2)
    begins = avr.decode(words, head)[1]
    for at in [*range(begins, begins + 37), *range(head, head + 11)]:
        other = list(words)
        other[at] ^= 1 << 4  # another register or another number
        if at != head:  # where a call goes is in its second word, on a chip this small
            assert avr._waits(other) != {head: how}, at
