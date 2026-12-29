"""How the plain parts of a sketch are wired to a controller: an LED, a push button, a buzzer.

A module says what each of its pins wants; an LED says nothing, and it is the first thing most
people connect. Each has one way every tutorial shows: the LED through a resistor to a pin and
back to ground, the button between a pin and ground on the chip's own pull-up, a knob across the
supply with its wiper on an analog pin, a light sensor over a resistor of its own, and what takes
more than a pin gives through a transistor. This writes that down once, with the parts it takes
that are not there yet.

``signalpin`` offers what it finds beside a module's signal pins, and ``part.power`` carries it out
as one step. Only for a part with no wire at all: one that has some is a circuit somebody is making.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace

from .catalog import USB_5V, catalog_part, catalog_part_of, catalog_part_placed_as
from .commands import AddPartPayload, SupplyWiring
from .connectivity import FootprintLookup
from .ledcolour import led_colour
from .model import (
    ComponentInstance,
    Net,
    NetClass,
    NetNode,
    PerfDocument,
    SchematicPart,
    pin_name_of,
)
from .simparts import volts_in
from .system import circuit_parts, references_in_use

#: What stands between a pin and an LED: 9 mA from a 5 V pin over a red one, 4 mA from a 3.3 V one.
_IN_LINE = "330"
#: A BC547's base from a 5 V pin: 4 mA, and 2.5 mA from a 3.3 V one, either of which holds it shut
#: at the 70 mA of a small relay's coil.
_BASE = "1k"
#: A MOSFET's gate, and what shuts it while the controller starts and its pins are nobody's.
_GATE = "100"
_SHUT = "10k"
#: The lower half of a divider, near the middle of what a light sensor and a 10k thermistor go through.
_TO_GROUND = "10k"
#: A character display's backlight from 5 V, on a board that may have its own as well: 7 mA alone;
#: and the infrared LED of a sensor that looks for its own light.
_LIT = "220"


@dataclass(frozen=True, slots=True)
class Recipe:
    """Which of a part's leads goes where, by its name or else its number."""

    #: What the nets on the pins are called after the part: ``D1_LED`` is ``PIN_D1_LED`` in a sketch.
    word: str
    digital: tuple[str, ...] = ()
    analog: tuple[str, ...] = ()
    ground: tuple[str, ...] = ()
    supply: tuple[str, ...] = ()
    #: A resistor in every signal, or from the signal to ground.
    in_line: str = ""
    to_ground: str = ""
    #: A resistor from the signal up to the supply.
    to_supply: str = ""
    #: The signal's lead is pulled to ground by a transistor, with a diode over the coil.
    driven: bool = False
    #: Its pins set how bright it is, and so are ones that can.
    dims: bool = False
    #: A lead at the wiper of a 10k trimmer across the supply, and one on the supply through a resistor.
    set_by: str = ""
    lit: str = ""
    #: What its coil is made for, where that is not 5 V: a net that has it.
    coil_v: float = 0.0
    #: More than a BC547 carries: an IRLZ44N, and a diode that takes as much.
    heavy: bool = False

    @property
    def wants_5v(self) -> bool:
        """Whatever the pins give: a coil, and a display whose contrast is made for that."""
        return self.driven or bool(self.set_by)


_LED = Recipe("LED", digital=("A",), ground=("K",), in_line=_IN_LINE)
_BUTTON = Recipe("BUTTON", digital=("A",), ground=("B",))
_SWITCH = Recipe("SWITCH", digital=("COM",), ground=("A",))
_ENDS = Recipe("SENSOR", digital=("1",), ground=("2",))
_RGB_K = Recipe("LED", digital=("RA", "GA", "BA"), ground=("K",), in_line=_IN_LINE, dims=True)
_RGB_A = Recipe("LED", digital=("RK", "GK", "BK"), supply=("A",), in_line=_IN_LINE, dims=True)


def _pins_of(prefix: str, count: int) -> tuple[str, ...]:
    return tuple(f"{prefix}{number}" for number in range(1, count + 1))


_SEGMENTS = ("A", "B", "C", "D", "E", "F", "G", "DP")

#: By catalogue id. Not a motor or a pump: it stalls at more than the controller's own 5 V can give, and what
#: it runs from is somebody's choice. A driver takes one (``signalpin``), and the ready blocks have it.
#: The two kinds of RGB LED are told apart by the names of their leads, so each has both here.
RECIPES: Mapping[str, tuple[Recipe, ...]] = {
    **dict.fromkeys(("led-5mm", "led-3mm", "ir-led-5mm"), (_LED,)),
    **dict.fromkeys(("rgb-led-5mm-cc", "rgb-led-5mm-cc-kingbright", "rgb-led-5mm-ca",
                     "rgb-led-5mm-ca-kingbright"), (_RGB_K, _RGB_A)),
    # The same on a small board, which has no resistors of its own more often than not.
    **dict.fromkeys(("ky-009-rgb-led", "ky-016-rgb-led"), (
        Recipe("LED", digital=("R", "G", "B"), ground=("GND",), in_line=_IN_LINE, dims=True),)),
    "ky-011-two-colour-led": (Recipe("LED", digital=("R", "G"), ground=("GND",), in_line=_IN_LINE, dims=True),),
    # One digit, a resistor to each segment: one on the common pin would dim an 8 beside a 1.
    "sc56-11": (Recipe("DIGIT", digital=_SEGMENTS, ground=("CC",), in_line=_IN_LINE),),
    "sa56-11": (Recipe("DIGIT", digital=_SEGMENTS, supply=("CA",), in_line=_IN_LINE),),
    "led-bargraph-10": (Recipe("BAR", digital=_pins_of("A", 10), ground=_pins_of("K", 10), in_line=_IN_LINE),),
    **{f"dip-switch-{ways}": (Recipe("SWITCH", digital=_pins_of("A", ways), ground=_pins_of("B", ways)),)
       for ways in (4, 8)},
    # Four of its eight data lines, as the Arduino library's first example has it, and told only:
    # with RW low it never drives them, and at 5 V it hears 2.2 V (Hitachi's HD44780U sheet).
    "lcd-1602": (Recipe("LCD", digital=("RS", "E", "D4", "D5", "D6", "D7"), ground=("VSS", "RW", "K"),
                        supply=("VDD",), set_by="VO", lit="A"),),
    **dict.fromkeys(("tact-6x6", "tact-12x12", "push-button-panel"), (_BUTTON,)),
    **dict.fromkeys(("toggle-panel", "ss-12d00"), (_SWITCH,)),
    **dict.fromkeys(("reed-switch-glass", "sw-520d", "door-contact", "float-switch"), (_ENDS,)),
    "limit-switch": (Recipe("SWITCH", digital=("COM",), ground=("NO",)),),
    "buzzer-active-12mm": (Recipe("BUZZER", digital=("+",), ground=("-",)),),
    # Its coil would take 70 mA from a pin that may give 40.
    "buzzer-passive-12mm": (Recipe("BUZZER", digital=("-",), supply=("+",), driven=True),),
    "srd-05vdc-sl-c": (Recipe("RELAY", digital=("2",), supply=("5",), driven=True),),
    "srd-12vdc-sl-c": (Recipe("RELAY", digital=("2",), supply=("5",), driven=True, coil_v=12.0),),
    **dict.fromkeys(("solenoid-lock-12v", "solenoid-valve-12v"), (
        Recipe("COIL", digital=("A",), supply=("B",), driven=True, coil_v=12.0, heavy=True),)),
    # These two take less than a buzzer of the loud kind, and the 5 V of a USB is enough for them.
    "vibration-motor": (Recipe("SHAKE", digital=("A",), supply=("B",), driven=True, heavy=True),),
    "fan-5v": (Recipe("FAN", digital=("BLACK",), supply=("RED",), driven=True, heavy=True),),
    "fan-12v": (Recipe("FAN", digital=("BLACK",), supply=("RED",), driven=True, coil_v=12.0, heavy=True),),
    "piezo-disc-7bb": (Recipe("BUZZER", digital=("RED",), ground=("BLACK",)),),
    "pot-panel": (Recipe("KNOB", analog=("W",), ground=("CCW",), supply=("CW",)),),
    **dict.fromkeys(("rv09-pot", "bourns-3296w"), (Recipe("KNOB", analog=("W",), ground=("1",), supply=("3",)),)),
    "gl5528": (Recipe("LIGHT", analog=("2",), supply=("1",), to_ground=_TO_GROUND),),
    "ntc-mf52": (Recipe("HEAT", analog=("2",), supply=("1",), to_ground=_TO_GROUND),),
    # Its LED at 17 mA from 5 V and 9 mA from 3.3 V, of the 60 it takes (Vishay's sheet), and the
    # voltage of its transistor: low over white, where its own light comes back.
    "tcrt5000": (Recipe("LINE", analog=("C",), ground=("E", "K"), to_supply="10k", lit="A"),),
    "ec11-encoder": (Recipe("KNOB", digital=("A", "B"), ground=("C",)),),
}


@dataclass(frozen=True, slots=True)
class Giver:
    """A controller's pins in the order they are given out, and where its own voltage comes out."""

    digital: tuple[str, ...]
    analog: tuple[str, ...]
    supply: str
    #: What that voltage's net is called while nobody has named it. Empty for a bare chip, which
    #: has no voltage of its own: its supply is asked for only once it has one.
    volts: str = ""


def _pins(prefix: str, *numbers: int) -> tuple[str, ...]:
    return tuple(f"{prefix}{number}" for number in numbers)


#: None that decides how a chip starts, talks to its flash or is its serial port, and the I2C's two
#: last or not at all. Nothing here puts more on a pin than the controller's own voltage, so the
#: 3.3 V ones are here too.
GIVERS: Mapping[str, Giver] = {
    "arduino-nano": Giver((*_pins("D", *range(2, 13)), *_pins("A", 0, 1, 2, 3), "D13"),
                          _pins("A", 0, 1, 2, 3, 6, 7), "+5V", "+5V"),
    "sparkfun-pro-mini": Giver((*_pins("D", *range(2, 13)), *_pins("A", 0, 1, 2, 3), "D13"),
                               _pins("A", 0, 1, 2, 3), "VCC"),
    "sparkfun-pro-micro": Giver((*_pins("D", *range(4, 11)), "D16/MOSI", "D14/MISO", "D15/SCK",
                                 *_pins("A", 0, 1, 2, 3)), _pins("A", 0, 1, 2, 3), "VCC", "+5V"),
    "atmega328p": Giver((*_pins("PD", *range(2, 8)), *_pins("PB", 0, 1, 2), "MOSI", "MISO",
                         *_pins("PC", 0, 1, 2, 3), "SCK"), _pins("PC", 0, 1, 2, 3), "VCC"),
    "attiny85": Giver(_pins("PB", 1, 3, 4, 0, 2), _pins("PB", 3, 4, 2), "VCC"),
    "esp32-devkitc": Giver(_pins("IO", 13, 14, 16, 17, 18, 19, 23, 25, 26, 27, 32, 33, 4),
                           _pins("IO", 34, 35, 32, 33), "3V3", "+3V3"),
    "esp32-devkit-v1": Giver(_pins("D", 13, 14, 18, 19, 23, 25, 26, 27, 32, 33, 4),
                             _pins("D", 34, 35, 32, 33), "3V3", "+3V3"),
    "esp32-s3-devkitc-1": Giver(_pins("IO", 4, 5, 6, 7, 15, 16, 17, 18, 10, 11, 12, 13, 14),
                                _pins("IO", 1, 2, 4, 5, 6, 7), "3V3", "+3V3"),
    "esp32-c3-devkitm-1": Giver(_pins("IO", 4, 5, 6, 7, 10, 3, 1, 0), _pins("IO", 0, 1, 3, 4), "3V3", "+3V3"),
    "raspberry-pi-pico": Giver(_pins("GP", 2, 3, *range(6, 23)), _pins("GP", 26, 27, 28), "3V3", "+3V3"),
    # PC13 is its LED and gives next to nothing, PC14 and PC15 are on the clock's crystal, PA9 to PA12 are
    # its serial port and its USB, and PA15, PB3 and PB4 belong to the debugger until a program says not.
    "blue-pill": Giver((*_pins("PB", 12, 13, 14, 15), "PA8", *_pins("PB", 8, 9, 10, 11, 5, 1, 0)),
                       (*_pins("PA", 0, 1, 2, 3, 4), "PB0", "PB1"), "3V3", "+3V3"),
    "nodemcu-devkit-1.0": Giver(_pins("D", 5, 6, 7), ("A0",), "3V3", "+3V3"),
    "wemos-d1-mini": Giver(("SCK/D5", "MISO/D6", "MOSI/D7"), ("A0",), "3V3", "+3V3"),
    "seeed-xiao-esp32c3": Giver(("D1", "D2", "D3", "D10/MOSI", "D7/RX"), ("D1", "D2"), "3V3", "+3V3"),
    "seeed-xiao-rp2040": Giver(("D0", "D1", "D2", "D3", "D8/SCK", "D9/MISO", "D10/MOSI", "D7/RX", "D6/TX"),
                               _pins("D", 0, 1, 2, 3), "3V3", "+3V3"),
}


#: The pins that dim a light or set a motor's speed where not every pin does: these six of an
#: ATmega328P, of a Pro Micro's 32U4 the ones on its header, and an STM32's with a timer to spare.
PWM: Mapping[str, tuple[str, ...]] = {
    **dict.fromkeys(("arduino-nano", "sparkfun-pro-mini"), ("D3", "D5", "D6", "D9", "D10", "D11")),
    "sparkfun-pro-micro": ("D5", "D6", "D9", "D10"),
    "atmega328p": ("PD3", "PD5", "PD6", "PB1", "PB2", "MOSI"),
    # Off the timers its Arduino core moves a servo and makes a tone with.
    "blue-pill": ("PB8", "PB9", "PA8"),
}


@dataclass(frozen=True, slots=True)
class LeadWiring:
    """A controller a plain part can be wired to, and everything that takes."""

    controller: str
    #: The part's lead and the controller's pin, for the signals.
    pairs: tuple[tuple[str, str], ...]
    wirings: tuple[SupplyWiring, ...]
    #: The resistors it takes.
    parts: tuple[AddPartPayload, ...]


def lead_wirings(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> tuple[LeadWiring, ...]:
    """The controllers with pins free for ``ref``, a part with none of these leads wired yet. A
    relay whose contacts are wired is one: its coil is what this is about."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    part = parts.get(ref)
    nets = {node: net for net in doc.nets for node in net.nodes}
    if part is None:
        return ()
    named = _leads(part, lookup)
    mine = {node.pin: node for nodes in named.values() for node in nodes}
    mine |= {name: nodes[0] for name, nodes in named.items()}
    recipe = next((one for one in RECIPES.get(kind_of(part), ()) if _asked(one) <= mine.keys()), None)
    if recipe is None or any(
            node in nets for name in _asked(recipe) for node in named.get(name, [mine[name]])):
        return ()
    found = []
    for other, controller in parts.items():
        giver = GIVERS.get(kind_of(controller))
        theirs = _leads(controller, lookup)
        if recipe.coil_v:
            if not any(_has(net, recipe.coil_v) for net in doc.nets):
                return ()
        elif recipe.wants_5v and giver is not None and giver.volts != "+5V":
            # 5 V whatever the pin gives: the board's own, straight from its USB,
            # and where it runs from a supply on another pin, that supply: its USB pin is dead then.
            name = USB_5V.get(kind_of(controller), "5V")
            name = next((way for way in ("VSYS", name) if way in theirs and theirs[way][0] in nets), name)
            on = nets.get(theirs[name][0]) if name in theirs else None
            fed = on is None or (on.voltage_v if on.voltage_v is not None else volts_in(on.name)) == 5.0
            giver = replace(giver, supply=name, volts="5V") if name in theirs and fed else None
        if giver is None or other == ref:
            continue
        given: dict[str, str] = {}
        for names, pins in ((recipe.analog, giver.analog), (
                recipe.digital, (*(PWM.get(kind_of(controller), ()) if recipe.dims else ()), *giver.digital))):
            free = (pin for pin in pins if pin in theirs and theirs[pin][0] not in nets
                    and pin not in given.values())
            given.update(zip(names, free, strict=False))
        if len(given) < len(recipe.digital) + len(recipe.analog):
            continue
        wiring = _wired(doc, recipe, giver, ref, other, given, mine, theirs, nets)
        if wiring is not None:
            found.append(wiring)
    return tuple(found)


def _has(net: Net, volts: float) -> bool:
    on = net.voltage_v if net.voltage_v is not None else volts_in(net.name)
    return net.net_class == "power" and bool(net.nodes) and on is not None and abs(on - volts) <= 0.1 * volts


def _asked(recipe: Recipe) -> set[str]:
    return {*recipe.digital, *recipe.analog, *recipe.ground, *recipe.supply, *filter(None, (recipe.set_by, recipe.lit))}


def _wired(
    doc: PerfDocument, recipe: Recipe, giver: Giver, ref: str, controller: str, given: Mapping[str, str],
    mine: Mapping[str, NetNode], theirs: Mapping[str, list[NetNode]], nets: Mapping[NetNode, Net],
) -> LeadWiring | None:
    names = {net.name.strip().upper() for net in doc.nets}
    # A reference a net still names is a deleted part's, with its wires.
    refs = {ref.strip().upper() for ref in (
        *references_in_use(doc), *(node.component_ref for net in doc.nets for node in net.nodes))}
    added: list[AddPartPayload] = []
    signals: list[SupplyWiring] = []
    ground = [mine[name] for name in recipe.ground]
    supply = [mine[name] for name in recipe.supply]

    def new_name(wanted: str) -> str:
        name, again = wanted, 1
        while name.upper() in names:
            again += 1
            name = f"{wanted}_{again}"
        names.add(name.upper())
        return name

    def take(prefix: str, footprint_id: str, value: str) -> str:
        number = next(n for n in range(1, len(refs) + 2) if f"{prefix}{n}" not in refs)
        refs.add(f"{prefix}{number}")
        known = catalog_part_of(footprint_id, value)
        added.append(AddPartPayload(ref=f"{prefix}{number}", footprint_id=footprint_id, value=value) if known is None
                     else AddPartPayload(ref=f"{prefix}{number}", footprint_id=footprint_id, value=value,
                                         pin_names=known.pin_names, symbol=known.symbol, pin_roles=known.pin_roles))
        return f"{prefix}{number}"

    def resistor(value: str) -> str:
        return take("R", "r-axial-4", value)

    def known(prefix: str, id_: str) -> str:
        part = catalog_part(id_)
        assert part is not None
        return take(prefix, part.footprint_id, part.placed_value)

    for name, pin in given.items():
        net = f"{ref}_{recipe.word}" if len(given) == 1 else f"{ref}_{name}"
        at, lead = theirs[pin][0], mine[name]
        if recipe.in_line:
            line = resistor(recipe.in_line)
            signals.append(SupplyWiring(new_name(net), "signal", (at, NetNode(line, "1"))))
            signals.append(SupplyWiring(new_name(f"{ref}_{name}_R"), "signal", (NetNode(line, "2"), lead)))
        elif recipe.heavy:
            gate, shut = resistor(_GATE), resistor(_SHUT)
            switch, diode = known("Q", "irlz44n"), known("D", "1n4007")
            signals.append(SupplyWiring(new_name(net), "signal", (at, NetNode(gate, "1"))))
            signals.append(SupplyWiring(
                new_name(f"{ref}_GATE"), "signal", (NetNode(gate, "2"), NetNode(shut, "1"), NetNode(switch, "1"))))
            signals.append(SupplyWiring(
                new_name(f"{ref}_LOW"), "signal", (NetNode(switch, "2"), lead, NetNode(diode, "2"))))
            ground += (NetNode(switch, "3"), NetNode(shut, "2"))
            supply.append(NetNode(diode, "1"))
        elif recipe.driven:
            base, switch, diode = resistor(_BASE), known("Q", "bc547"), known("D", "1n4148")
            signals.append(SupplyWiring(new_name(net), "signal", (at, NetNode(base, "1"))))
            signals.append(SupplyWiring(new_name(f"{ref}_BASE"), "signal", (NetNode(base, "2"), NetNode(switch, "2"))))
            signals.append(SupplyWiring(
                new_name(f"{ref}_LOW"), "signal", (NetNode(switch, "1"), lead, NetNode(diode, "2"))))
            ground.append(NetNode(switch, "3"))
            supply.append(NetNode(diode, "1"))
        elif recipe.to_ground:
            half = resistor(recipe.to_ground)
            signals.append(SupplyWiring(new_name(net), "signal", (at, lead, NetNode(half, "1"))))
            ground.append(NetNode(half, "2"))
        elif recipe.to_supply:
            half = resistor(recipe.to_supply)
            signals.append(SupplyWiring(new_name(net), "signal", (at, lead, NetNode(half, "1"))))
            supply.append(NetNode(half, "2"))
        else:
            signals.append(SupplyWiring(new_name(net), "signal", (at, lead)))

    if recipe.lit:
        line = resistor(_LIT)
        supply.append(NetNode(line, "1"))
        signals.append(SupplyWiring(new_name(f"{ref}_{recipe.lit}"), "signal", (NetNode(line, "2"), mine[recipe.lit])))
    if recipe.set_by:
        knob = known("RV", "bourns-3296w")
        ground.append(NetNode(knob, "1"))
        supply.append(NetNode(knob, "3"))
        signals.append(SupplyWiring(new_name(f"{ref}_{recipe.set_by}"), "signal", (NetNode(knob, "2"), mine[recipe.set_by])))

    def rail(nodes: list[NetNode], pins: list[NetNode], net_class: NetClass, name: str) -> SupplyWiring | None:
        """``nodes`` on the net one of the controller's ``pins`` is on, or on a new one with it."""
        on = next((nets[pin] for pin in pins if pin in nets), None)
        if on is not None:
            return SupplyWiring(on.name, on.net_class, tuple(nodes), on.id)
        return SupplyWiring(new_name(name), net_class, (pins[0], *nodes)) if pins and name else None

    rails: list[SupplyWiring | None] = []
    if recipe.coil_v:
        coil = next(one for one in doc.nets if _has(one, recipe.coil_v))
        rails.append(SupplyWiring(coil.name, coil.net_class, tuple(supply), coil.id))
    elif supply:
        rails.append(rail(supply, theirs.get(giver.supply, []), "power", giver.volts))
    if ground:
        rails.append(rail(ground, theirs.get("GND", []), "ground", "GND"))
    done = [one for one in rails if one is not None]
    if len(done) < len(rails):
        return None
    return LeadWiring(controller, tuple(given.items()), (*signals, *done), tuple(added))


def _leads(part: ComponentInstance | SchematicPart, lookup: FootprintLookup) -> dict[str, list[NetNode]]:
    """A part's pins by name, in upper case; two of one name are joined inside it."""
    footprint = lookup(part.footprint_id)
    found: dict[str, list[NetNode]] = {}
    for pin in footprint.pins if footprint is not None else ():
        name = (pin_name_of(part, pin) or "").strip().upper() or pin.number
        found.setdefault(name, []).append(NetNode(part.ref, pin.number))
    return found


def kind_of(part: ComponentInstance | SchematicPart) -> str:
    """A part's catalogue id. An LED or a push button has its own whatever it is called: its value is
    the builder's to say, "green" or "START", and it is wired the same."""
    known = catalog_part_placed_as(part)
    if known is not None:
        return known.id
    if part.footprint_id in ("led-5mm", "led-3mm"):
        lit = not part.value.strip() or led_colour(part.value) or re.search(r"\bled\b", part.value, re.IGNORECASE)
        return part.footprint_id if lit else ""
    return {"sw-tactile-6x6": "tact-6x6", "sw-tactile-12x12": "tact-12x12"}.get(part.footprint_id, "")


__all__ = ["GIVERS", "RECIPES", "USB_5V", "Giver", "LeadWiring", "Recipe", "kind_of", "lead_wirings"]
