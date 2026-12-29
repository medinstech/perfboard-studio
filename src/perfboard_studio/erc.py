"""ERC -- whether the CIRCUIT is right, before anybody asks whether the board is.

THE GAP THIS CLOSES. Everything else that checks anything looks at the board. DRC asks
whether the board can be built and LVS asks whether the board is the circuit -- and
neither can ask whether the circuit is any good, because to both of them the netlist is
the truth. An NE555 drawn with its VCC pin connected to nothing passes LVS perfectly: the
board faithfully reproduces a circuit in which the chip has no supply, the guide walks
somebody through soldering it, and the first thing anybody learns about the mistake is a
dead board. Drawing the circuit in this application, rather than importing it from a tool
that ran its own checks, is what made that the commonest mistake there is room for.

WHAT IT KNOWS IS ONLY WHAT THE DOCUMENT SAYS. Every rule reads pin NAMES --
``model.pin_name_of``, the part's declared name first and the footprint's second -- so a
part placed from the catalog, an LED (A, K) or an electrolytic (+, -) is checked, and a DIP
whose pins nobody named is not: an unnamed pin 8 is not a VCC pin to anything here. That is
deliberate rather than a gap to fill from the catalog by the part's value. Nothing in a
document refers back to ``catalog.py`` (its docstring says why), and a check that did would
give a different answer about the same file on a machine whose catalog is a release older.

ERRORS ARE CIRCUITS THAT CANNOT WORK AS DRAWN; WARNINGS ARE CIRCUITS THAT PROBABLY DO NOT.
An error stops the circuit step reading as done (``ui/workflow.py``) and the guide says it
is building a circuit with one, so an error has to be something nobody does on purpose:

- ``supply-unconnected`` -- a chip with a supply pin connected to nothing while the rest of
  it is wired; for a module, no ground pin at all (its 3V3 or 5V may be an output it does
  not need to be given, and pins of one name are joined on the module's own board).
- ``supply-on-wrong-net`` -- a VCC on a ground net, or a GND on a power net: a part drawn in
  backwards. A part whose supply pins are tied TOGETHER is exempt, because that is a
  datasheet configuration rather than a mistake (a DS18B20 in parasite mode has its VDD on
  ground).
  Or the supply and a data line of a part in each other's place (``mixups``).
- ``polarity-reversed`` -- an electrolytic with its + on ground and its - on a supply, or an
  LED with its anode on ground and its cathode on a supply, or a diode whose band is on the
  wrong end of a switched coil, or an LED between ground and the pin that should light it, turned the
  other way (``mixups``), or a diode from a supply straight to ground, or a Zener that a resistor
  feeds and that lets it all through, or the diode across a regulator that lets its input past it. Not
  a diode anywhere else: a diode from ground
  to a rail is a clamp, and that is how half of them are used. And not on a NEGATIVE rail,
  where the + on ground is exactly right (``is_negative_rail``; KiCad's import classes
  ``-12V`` and ``VEE`` as power, so the class alone would be wrong here).
- ``supply-shorted`` -- a button or a switch that joins a supply to ground when it is closed, or a knob
  that does at one end of its turn (``mixups``).
- ``supplies-joined`` -- a controller's 5 V and a 3.3 V on one net (``clashes``).
- ``pin-not-on-part`` -- a net naming a pin the footprint does not have, or a cable wire
  landing on one. The connection cannot be made by anybody. Reported, not refused, because
  only the footprint registry knows a part's pins: a command has none, and a file is opened
  under whatever version of it the reader has.

and the warnings:

- ``supply-too-high`` -- a part on more than it takes (``supplyrange``): a 9 V battery on a Nano's 5 V
  pin. Only where the voltage is known, from the net, its name or the battery on it.
- ``supply-too-low`` -- a part on less than it asks for: a servo or an HC-SR04 on 3.3 V.
- ``supply-pin-open`` -- one of several pins of a chip's supply connected to nothing while
  another is: an ATmega328's second GND.
- ``nc-pin-connected`` -- a pin the part calls NC is wired, which is how a wire meant for
  the pin beside it shows up. Not on a connector, a relay or anything with NO and COM pins,
  where NC is a normally-closed contact (the relay terminal on ``nano-relay`` is one).
- ``single-pin-net`` -- a net that reaches one pin and so connects nothing; a label spelled
  differently on the pin it was meant for is the usual cause.
- ``leg-open`` -- one leg on nothing of a part whose others are wired (``openlegs``): a resistor on one end,
  a transistor with no gate, SDA with no SCL. A module with no VCC is ``supply-unconnected``.
- ``part-unconnected`` -- a part no pin of which shares a net with any other pin.
- ``part-not-defined`` -- a net naming a reference that is neither on the board nor in the
  design. A warning, because a netlist handed to the MCP server is read before its parts
  are added, and ``commands.assert_pins_free`` calls that a perfectly good document.
- ``value-missing`` -- a part whose value IS the part, with none: a resistor, a capacitor,
  an inductor, a diode, a crystal or a pot (``VALUE_ARCHETYPES``). Its package says nothing
  about which one to fit, and the guide's step read "R1 -- I6 -> L6" with every check green
  (the newcomer walk). A chip, a module, a connector, a switch or an LED is named by its
  package or its pins, so it is never asked for one.
- ``coil-no-diode`` -- a motor's or a solenoid's coil that a transistor switches, with nothing
  to take its current when it lets go. It works on the bench, and a week later the transistor
  is dead. A relay module and a driver chip have theirs inside, and are not asked.
- ``led-no-resistor`` -- an LED whose two legs are each on something that gives all the
  current asked of it: a supply, ground, or a controller's pin with nothing but LEDs beside
  it. The first circuit most people draw is an LED on pin 13, and every other check called
  it perfect. A warning, because there are LEDs this is right for: one whose value names its
  own volts has its resistor inside, and a coin cell gives too little to need one, so
  neither is reported.
- ``no-pull-up`` -- a one-wire sensor's bare DQ (a DS18B20) that reaches a chip or a module
  with no resistor up to a supply. The part only ever pulls that wire down, so without one it
  is never heard, whatever the program does. A module on a cable has its own, and what is
  past a connector is not known, so neither is reported. The same of SDA and SCL where only
  bare chips are on them (``i2caddress.unheld``), which may work all the same.
- ``i2c-pins`` -- a part whose SDA or SCL is on a pin of an AVR that is not its SDA or SCL.
  Its I2C is on two pins inside the chip, so ``Wire`` finds nothing there. A controller whose
  program chooses the pins, an ESP32 or a Pico, is not reported.
- ``i2c-address-impossible`` -- a display whose value gives it an address its chip has not got, and
  which is taken to be at the one it is sold with.
- ``i2c-same-address`` -- two parts on one pair of I2C wires that answer at one address
  (``i2caddress``). One whose address pin a program drives is not judged.
- ``spi-held`` -- a part on SPI beside a card module that drives MISO when nobody asks it, so that
  part is never heard (``spiwiring.talked_over``).
- ``signal-too-high`` -- a 5 V part's output straight on a pin of a 3.3 V controller, which takes
  0.3 V more than its own supply (``siglevel``): an HC-SR04's ECHO on an ESP32. Only an output that
  drives its wire is reported, never one a few kilohms pull up.
- ``gate-too-low`` -- a MOSFET made for 10 V on its gate that a 3.3 V controller switches: an IRF540N on
  an ESP32. On the bench it may light an LED, and with a real load it gets hot or stays off.
- ``stays-on`` -- a PNP or a P-channel MOSFET on a supply that is above what its controller's pin gives, which
  therefore never switches it off (``highside``).
- ``only-pulls-down`` -- a lamp, a coil or a transistor that waits for an ULN2003, an LM393 or a Hall sensor to
  bring a wire up, which it never does (``oneway``).
- ``output-on-supply`` -- a chip's output with nothing between it and a supply or ground: a short circuit
  whenever it goes the other way.
- ``wrong-display`` -- a CD4511 or a CD4026 on a display with a common anode, or a 74LS47 on one with a common
  cathode.
- ``regulator-legs`` -- the supply on a regulator's OUT or straight on an LM317's ADJ (``halfwired``).
- ``timer-legs`` -- a 555 whose DIS or TRIG is on nothing, which does not time anything.
- ``sensor-no-divider`` -- a light or a heat sensor straight between a supply and a pin that reads volts.
- ``regulator-no-capacitor`` -- a low-dropout regulator whose output has not the capacitor it is only steady with.
- ``crystal-no-capacitors`` -- a bare chip's crystal with nothing from it to ground.
- ``too-many-servos`` -- three servos or more on a controller's own 5 V.
- ``led-stays-dark`` -- LEDs in a row that ask for more volts than their supply or their pin has.
- ``load-on-pin`` -- a motor, a relay's coil, a fan or a loudspeaker straight on a controller's pin
  (``pinload``), which has a tenth of the current it takes, or less.
- ``base-no-resistor`` -- a transistor's base straight on a controller's pin: it is a diode to ground,
  and takes all the pin has.
- ``transistor-reversed`` -- a transistor a controller switches with its collector on ground and its
  emitter at the load, or its drain and its source so.
- ``outputs-joined`` -- two parts that both drive one wire, or two pins of one controller on one.
- ``grounds-apart`` -- a part a controller talks to whose ground is another net than the controller's: a
  servo on a battery of its own. An optocoupler's far side has no pin on the controller, and is not one.
- ``pin-on-supply`` -- a pin of a program's straight on a supply or on ground. Not one that can read a
  voltage: that may be there to look at the supply.
- ``too-high-for-pin`` -- a knob or a switch that brings 5 V to a pin of a 3.3 V controller. A resistor
  up to 5 V is let be, as with ``signal-too-high``.
- ``led-too-bright`` -- a resistor that lets an LED of 3 or 5 mm have more than 35 mA.
- ``led-too-dim`` -- a resistor that lets it have less than a quarter of a milliampere: 33k for 330 ohms.
- ``transistor-wrong-kind`` -- a PNP or a P-MOSFET between a load and ground, or an NPN between a supply and one.
- ``wires-not-crossed`` -- a part's TX on the controller's TX, or its MOSI on the MISO of one whose SPI
  is on fixed pins.
- ``pin-only-reads`` -- a part to be driven on a pin that is only read: an LED on an ESP32's GPIO34, a
  servo on a Nano's A6.
- ``pin-at-start`` -- something that holds a pin the wrong way while the chip starts, where that pin
  decides how it does: a pull-up on an ESP32's GPIO12.
- ``pin-floats`` -- a button with nothing to hold its pin while it is open: on one of those pins, which
  have no pull-up inside, or up to a supply on a controller that cannot hold a pin down.
- ``pin-reads-no-volts`` -- a knob or a sensor that gives a voltage, on a pin that knows high and low.
- ``pin-on-flash`` -- anything on the pins an ESP32 or an ESP8266 reads its program over. It does not
  start, and says nothing of why.
- ``i2c-too-high`` -- a part on 5 V that holds SDA and SCL of a 3.3 V controller up to it: an LCD on
  an ESP32. It mostly works, and is past what the controller's maker allows.
- ``signal-too-high-for-part`` -- the other way round: a 5 V controller's pins straight on a part
  whose inputs take 3.3 V, an Uno's TX on an HC-05's RXD or its SPI on an RC522.
- ``part-not-joined`` -- a part a controller reads or drives that has its supply and no other wire
  (``signalpin.unjoined``): a display with its SDA and SCL going nowhere. The board is right, and
  shows nothing.
- ``no-pin-left`` -- the same parts where that is because every pin that would do is taken
  (``signalpin.crowded_out``): said once for all of them, since "join it to a pin" helps nobody.
- ``pin-holds-it-off`` -- a part with its supply that does nothing while a pin of it is open
  (``siglevel.held_off``): a DRV8825's RST and SLP, which it pulls down itself.
- ``pin-roles-incomplete`` -- a part whose pin roles (``model.PinRole``) do not cover its
  package's pins exactly: a pin with none, or a role on a pin the package lacks. The
  functional symbol needs every pin, so the part is drawn as a numbered box. Reported, not
  refused, for the reason ``pin-not-on-part`` is; the sheet's note says the same words.

"CONNECTED" MEANS ON A NET WITH ANOTHER PIN THAT EXISTS. A VCC pin alone on a net called
VCC is connected to nothing, and is both a single-pin net and an unpowered chip.

Pure and deterministic, like ``drc`` and ``lvs``: findings come out in ``RULES`` order and,
within a rule, in document order. The board, the copper and the sheet's geometry are never
read, so a design with nothing placed is checked exactly as a finished board is.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Container, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Literal

from .catalog import catalog_part_placed_as
from .clashes import Clash, clashes
from .connectivity import FootprintLookup
from .halfwired import Half, half_wired
from .highside import stay_on
from .i2caddress import i2c_address, impossible_address, same_addresses, unheld
from .leadwiring import GIVERS
from .mixups import Mixup, mixups
from .model import (
    BodyArchetype,
    ComponentInstance,
    Footprint,
    Net,
    NetClass,
    NetId,
    NetNode,
    PerfDocument,
    SchematicPart,
    SupplyKind,
    is_negative_rail,
    pin_name_of,
    pin_roles_misfit,
    roles_misfit_phrase,
    shorts_supplies,
    supply_kind,
)
from .oneway import com_left_open, on_supply, one_way, stays_dark
from .openlegs import OpenLeg, fed_at, open_legs
from .pinfunctions import FIXED_I2C, I2C_PINS
from .pinload import PinAsk, pin_asks
from .siglevel import (
    MOTOR_SUPPLY,
    ONE_FOR_ITS_MOTOR,
    held_off,
    held_too_high,
    too_high,
    too_low_a_part,
)
from .signalpin import crowded_out, talked_to, unjoined, untold, weak_gates
from .simparts import volts_in
from .spiwiring import talked_over
from .supplyrange import off_range
from .system import circuit_parts, connector_of

type ErcSeverity = Literal["error", "warning"]

#: Every rule, in the order findings are reported: the errors first, the circuit's
#: mistakes before its loose ends.
RULES: tuple[str, ...] = (
    "supply-unconnected",
    "supply-on-wrong-net",
    "polarity-reversed",
    "supply-shorted",
    "supplies-joined",
    "pin-not-on-part",
    "supply-too-high",
    "supply-too-low",
    "supply-pin-open",
    "no-power-entry",
    "nc-pin-connected",
    "single-pin-net",
    "leg-open",
    "part-unconnected",
    "part-not-defined",
    "value-missing",
    "led-no-resistor",
    "no-pull-up",
    "i2c-pins",
    "i2c-address-impossible",
    "i2c-same-address",
    "spi-held",
    "signal-too-high",
    "i2c-too-high",
    "gate-too-low",
    "stays-on",
    "only-pulls-down",
    "output-on-supply",
    "wrong-display",
    "led-stays-dark",
    "regulator-legs",
    "timer-legs",
    "sensor-no-divider",
    "crystal-no-capacitors",
    "regulator-no-capacitor",
    "too-many-servos",
    "signal-too-high-for-part",
    "load-on-pin",
    "base-no-resistor",
    "transistor-reversed",
    "transistor-wrong-kind",
    "wires-not-crossed",
    "outputs-joined",
    "grounds-apart",
    "pin-on-supply",
    "too-high-for-pin",
    "led-too-bright",
    "led-too-dim",
    "pin-only-reads",
    "pin-floats",
    "pin-reads-no-volts",
    "pin-on-flash",
    "pin-at-start",
    "coil-no-diode",
    "part-not-joined",
    "no-pin-left",
    "pin-holds-it-off",
    "pin-roles-incomplete",
)

SEVERITY: dict[str, ErcSeverity] = {
    "supply-unconnected": "error",
    "supply-on-wrong-net": "error",
    "polarity-reversed": "error",
    "supply-shorted": "error",
    "supplies-joined": "error",
    "pin-not-on-part": "error",
    "supply-too-high": "warning",
    "supply-too-low": "warning",
    "supply-pin-open": "warning",
    "no-power-entry": "warning",
    "nc-pin-connected": "warning",
    "single-pin-net": "warning",
    "leg-open": "warning",
    "part-unconnected": "warning",
    "part-not-defined": "warning",
    "value-missing": "warning",
    "led-no-resistor": "warning",
    "no-pull-up": "warning",
    "i2c-pins": "warning",
    "i2c-address-impossible": "warning",
    "i2c-same-address": "warning",
    "spi-held": "warning",
    "signal-too-high": "warning",
    "i2c-too-high": "warning",
    "gate-too-low": "warning",
    "stays-on": "warning",
    "only-pulls-down": "warning",
    "output-on-supply": "warning",
    "wrong-display": "warning",
    "led-stays-dark": "warning",
    "regulator-legs": "warning",
    "timer-legs": "warning",
    "sensor-no-divider": "warning",
    "crystal-no-capacitors": "warning",
    "regulator-no-capacitor": "warning",
    "too-many-servos": "warning",
    "signal-too-high-for-part": "warning",
    "load-on-pin": "warning",
    "base-no-resistor": "warning",
    "transistor-reversed": "warning",
    "transistor-wrong-kind": "warning",
    "wires-not-crossed": "warning",
    "outputs-joined": "warning",
    "grounds-apart": "warning",
    "pin-on-supply": "warning",
    "too-high-for-pin": "warning",
    "led-too-bright": "warning",
    "led-too-dim": "warning",
    "pin-only-reads": "warning",
    "pin-floats": "warning",
    "pin-reads-no-volts": "warning",
    "pin-on-flash": "warning",
    "pin-at-start": "warning",
    "coil-no-diode": "warning",
    "part-not-joined": "warning",
    "no-pin-left": "warning",
    "pin-holds-it-off": "warning",
    "pin-roles-incomplete": "warning",
}


@dataclass(frozen=True, slots=True)
class ErcFinding:
    """One thing wrong with the circuit, named down to the pin."""

    #: Stable, kebab-case, one of ``RULES``.
    rule: str
    severity: ErcSeverity
    #: English, like every engine message (CLAUDE.md, "i18n").
    message: str
    #: The parts it is about, by reference -- a finding may be about a part that is not on
    #: the board, which has no component id to give.
    refs: tuple[str, ...] = ()
    pins: tuple[NetNode, ...] = ()
    net_ids: tuple[NetId, ...] = ()


# ---------------------------------------------------------------------------
# What a part is, for these rules
# ---------------------------------------------------------------------------

#: How these rules treat a package. ``chip``: every supply pin it has is needed.
#: ``module``: a board of its own -- pins of one name are joined on it, and only its ground
#: must be shared. ``connector``: passive, any pin may be a spare, and an NC on one is as
#: likely a contact as an absence. ``passive``: no supply of its own.
type PartKind = Literal["chip", "module", "connector", "passive"]

#: Every archetype, because a test holds this to ``BodyArchetype``: a new one has to say
#: which it is rather than be checked as whatever the default would have been.
KIND_BY_ARCHETYPE: dict[BodyArchetype, PartKind] = {
    "axial-cylinder": "passive",
    "radial-electrolytic": "passive",
    "disc-ceramic": "passive",
    "box-film": "passive",
    "dip": "chip",
    "to92": "chip",
    "to220": "chip",
    "led-round": "passive",
    "pin-header": "connector",
    "pin-socket": "connector",
    "pin-header-ra": "connector",
    "pin-socket-ra": "connector",
    "screw-terminal": "connector",
    "potentiometer": "passive",
    "tactile-switch": "passive",
    "crystal-hc49": "passive",
    "relay-box": "passive",
    # A part somebody described by its pin grid -- a sensor, a module nobody stocks. If it
    # names a pin VCC it means it.
    "generic-box": "chip",
    "box-header": "connector",
    "wire-to-board": "connector",
    "screw-terminal-vertical": "connector",
    "module-board": "module",
    # A part on the panel, seen from the board as the pads its wires land in.
    "flying-leads": "connector",
    "smd-adapter": "chip",
    # A resistor or a diode, standing or lying: two leads and no supply.
    "axial-upright": "passive",
}

#: The packages whose part is its value: two leads and a number to buy by -- a resistor, a
#: capacitor of any of three bodies, an inductor or a diode in an axial body, a crystal, a
#: pot. Everything else is named by what it is (a DIP is its chip, a header its pins, an LED
#: an LED), so an empty value there leaves nothing unknown.
VALUE_ARCHETYPES: frozenset[BodyArchetype] = frozenset(
    {
        "axial-cylinder",
        "axial-upright",
        "radial-electrolytic",
        "disc-ceramic",
        "box-film",
        "crystal-hc49",
        "potentiometer",
    }
)

#: Names a pin with nothing inside it is given.
_NO_CONNECT = frozenset({"NC", "N.C.", "N/C", "DNC"})
#: Names that make NC a contact rather than an absence: a relay's set, a switch's.
_CONTACT = frozenset({"NO", "COM"})

#: The three-terminal regulators, by their pins' names: IN is the supply on these and
#: nowhere else (on a module or a custom block "IN" is as often a signal), and ADJ left open
#: is a regulator with nothing to regulate to.
_REGULATOR_SHAPES: tuple[frozenset[str], ...] = (
    frozenset({"IN", "OUT", "GND"}),
    frozenset({"IN", "OUT", "ADJ"}),
)


def _is_positive_rail(net: Net) -> bool:
    return net.net_class == "power" and not is_negative_rail(net)


def _upper(name: str | None) -> str:
    return (name or "").strip().upper()


def _pins_phrase(numbers: list[str]) -> str:
    """"pin 8", "pins 8 and 22", "pins 4, 5, 12 and 13"."""
    if len(numbers) == 1:
        return f"pin {numbers[0]}"
    return f"pins {', '.join(numbers[:-1])} and {numbers[-1]}"


def _is_are(count: int) -> str:
    return "is" if count == 1 else "are"


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------

type _Part = ComponentInstance | SchematicPart


@dataclass(frozen=True, slots=True)
class _Pin:
    number: str
    name: str | None


@dataclass(slots=True)
class _Circuit:
    """The document as these rules read it: parts by reference, and who is joined to whom."""

    parts: dict[str, _Part]
    footprints: dict[str, Footprint | None]
    #: The net each pin is on, if any.
    net_of: dict[tuple[str, str], Net]
    #: Each net's pins that EXIST -- a reference something defines, a pin its footprint has.
    real_nodes: dict[NetId, tuple[NetNode, ...]]
    findings: dict[str, list[ErcFinding]] = field(
        default_factory=lambda: {rule: [] for rule in RULES}
    )

    def exists(self, node: NetNode) -> bool:
        if node.component_ref not in self.parts:
            return False
        footprint = self.footprints[node.component_ref]
        # With no footprint there is nothing to say which pins exist; DRC and LVS report
        # the unknown footprint, and this takes the netlist's word for the pin.
        return footprint is None or any(pin.number == node.pin for pin in footprint.pins)

    def nets_of(self, ref: str) -> set[NetId]:
        """Every net a part has a pin on."""
        return {net.id for (own, _pin), net in self.net_of.items() if own == ref}

    def joined(self, ref: str, number: str) -> Net | None:
        """The net this pin is on, if that net reaches another pin that exists."""
        net = self.net_of.get((ref, number))
        if net is None or len(self.real_nodes[net.id]) < 2:
            return None
        return net

    def report(
        self,
        rule: str,
        message: str,
        *,
        refs: tuple[str, ...] = (),
        pins: tuple[NetNode, ...] = (),
        nets: tuple[Net, ...] = (),
    ) -> None:
        self.findings[rule].append(
            ErcFinding(
                rule=rule,
                severity=SEVERITY[rule],
                message=message,
                refs=refs,
                pins=pins,
                net_ids=tuple(net.id for net in nets),
            )
        )


def run_erc(doc: PerfDocument, lookup: FootprintLookup) -> tuple[ErcFinding, ...]:
    """Every finding about the circuit, errors first."""
    parts: dict[str, _Part] = {}
    # Every board's parts and the design's: on one board's view a part on the next board
    # would be a reference nothing defines.
    everything: tuple[_Part, ...] = circuit_parts(doc)
    for part in everything:
        parts.setdefault(part.ref, part)
    circuit = _Circuit(
        parts=parts,
        footprints={ref: lookup(part.footprint_id) for ref, part in parts.items()},
        net_of={},
        real_nodes={},
    )
    for net in doc.nets:
        unique = tuple(dict.fromkeys(net.nodes))
        circuit.real_nodes[net.id] = tuple(node for node in unique if circuit.exists(node))
        for node in unique:
            circuit.net_of.setdefault((node.component_ref, node.pin), net)

    waiting = unjoined(doc, lookup)
    switched = untold(doc, lookup)
    inlets = {node for idle in waiting for _name, node in idle.pins if node.component_ref != idle.ref or node in switched}
    joined_up = any(len(nodes) >= 2 for nodes in circuit.real_nodes.values())
    unfed = _check_power_entry(circuit, doc.nets) if joined_up else frozenset()
    for net in doc.nets:
        # A supply nothing brings in is that, and not a label somebody spelled another way.
        _check_net(circuit, net, circuit.real_nodes[net.id] if net.id in unfed else inlets, switched)
        _check_pull_up(circuit, net)
    _check_cables(circuit, doc)
    _check_i2c_pins(circuit)
    _check_i2c_pull_ups(circuit, doc, lookup)
    for ref, part in circuit.parts.items():
        known = catalog_part_placed_as(part)
        wrong = None if known is None else impossible_address(known.id, part.value)
        if known is None or wrong is None:
            continue
        its = ("one with a PCF8574 on its back is at 0x20 to 0x27, and one with a PCF8574A at 0x38 to 0x3F"
               if known.id == "lcd-1602-i2c" else "it is at 0x3C or 0x3D")
        circuit.report(
            "i2c-address-impossible",
            f"{ref} is said to be at I2C address 0x{wrong:02X}, where a display like this cannot be: {its}. It is taken "
            f"to be at 0x{i2c_address(known.id, part.value, {}):02X}.",
            refs=(ref,),
        )
    for clash in same_addresses(doc, lookup):
        circuit.report(
            "i2c-same-address",
            f"{', '.join(clash.refs[:-1])} and {clash.refs[-1]} answer at the same I2C address, 0x{clash.address:02X}, so a "
            f"program cannot talk to one of them alone.",
            refs=clash.refs,
        )
    for lost in talked_over(doc, lookup):
        circuit.report(
            "spi-held",
            f"{lost.loud} holds the MISO wire of {lost.controller} even when nobody asks it, so {lost.ref} is not heard "
            f"beside it. Use only one of the two, or a card module that lets go of that wire.",
            refs=(lost.ref, lost.loud, lost.controller),
            nets=(lost.net,),
        )
    for high in too_high(doc, lookup):
        chip, pin = high.chip.component_ref, high.pin
        circuit.report(
            "signal-too-high",
            f"{pin.component_ref} pin {pin.pin} ({high.pin_name}) goes up to the {high.volts:g} V it runs on, and "
            f"{high.chip_pin_name} of {chip} takes 3.3 V. That can damage the controller.",
            refs=(pin.component_ref, chip),
            pins=(pin, high.chip),
            nets=(high.net,),
        )
    for held in held_too_high(doc, lookup):
        (_, _, data, _), (_, _, clock, _) = held.lines
        circuit.report(
            "i2c-too-high",
            f"{held.ref} holds SDA and SCL up to the {held.volts:g} V it runs on, and {data} and {clock} of {held.controller} "
            f"take 3.3 V. It often works all the same, but the controller's maker does not allow it.",
            refs=(held.ref, held.controller),
            pins=tuple(node for mine, its, _name, _net in held.lines for node in (mine, its)),
            nets=tuple(net for _mine, _its, _name, net in held.lines),
        )
    for weak in weak_gates(doc, lookup):
        circuit.report(
            "gate-too-low",
            f"{weak.ref} is a MOSFET for 10 V on its gate, and {weak.pin_name} of {weak.controller} gives it 3.3 V: "
            f"with a real load it may stay off or get hot.",
            refs=(weak.ref, weak.controller),
            pins=(weak.gate, weak.pin),
            nets=(weak.net,),
        )
    for on in stay_on(doc, lookup):
        circuit.report(
            "stays-on",
            f"{on.ref} stays on whatever the program does: its {on.lead} is on {on.volts:g} V, and {on.pin_name} of "
            f"{on.controller} goes up to {on.high:g} V only, which does not switch it off.",
            refs=(on.ref, on.controller),
            pins=(on.control, on.pin),
            nets=(on.net,),
        )
    for way in one_way(doc, lookup):
        chip, load = way.out.component_ref, way.load.component_ref
        display = way.kind in ("anode", "cathode")
        what = {
            "down": f"{chip}'s {way.name} only pulls down and never gives power: {load}, which goes from it to "
                    f"ground, gets nothing.",
            "base": f"{chip}'s {way.name} only pulls down, and nothing brings {way.net.name} up, so {load} is never "
                    f"switched on.",
            "anode": f"{chip} is made for a display with a common cathode, and {load} has a common anode: it stays "
                     f"dark or lights the wrong segments.",
            "cathode": f"{chip} is made for a display with a common anode, and {load} has a common cathode: it stays "
                       f"dark or lights the wrong segments.",
        }[way.kind]
        circuit.report("wrong-display" if display else "only-pulls-down", what, refs=(load, chip),
                       pins=(way.out, way.load), nets=(way.net,))
    for half in half_wired(doc, lookup):
        rule, said = _half_said(half)
        circuit.report(
            rule, said,
            refs=(*half.refs, half.ref, *([half.other.component_ref] if half.kind == "divider" and half.other else [])),
            pins=(half.node, *([half.other] if half.other and half.kind != "swapped" else [])), nets=(half.net,),
        )
    for short in on_supply(doc, lookup):
        circuit.report(
            "output-on-supply",
            f"{short.out.component_ref}'s {short.name} is straight on {short.net.name}: a short circuit whenever it "
            f"goes {'low' if short.net.net_class == 'power' else 'high'}.",
            refs=(short.out.component_ref,), pins=(short.out,), nets=(short.net,),
        )
    for dark in stays_dark(doc, lookup):
        circuit.report(
            "led-stays-dark",
            (f"{_listed(dark.leds)} in a row need" if len(dark.leds) > 1 else f"{dark.leds[0]} needs")
            + f" about {dark.needs:.1f} V to light, and {dark.net.name} has {dark.volts:g} V.",
            refs=dark.leds, nets=(dark.net,),
        )
    for low in too_low_a_part(doc, lookup):
        *most, last = (name for name, _pin, _its, _net in low.pins)
        circuit.report(
            "signal-too-high-for-part",
            f"{low.controller} works at {low.volts:g} V, and these inputs of {low.ref} take 3.3 V: "
            f"{f'{", ".join(most)} and {last}' if most else last}. That can damage it.",
            refs=(low.ref, low.controller),
            pins=tuple(node for _name, pin, its, _net in low.pins for node in (pin, its)),
            nets=tuple(net for _name, _pin, _its, net in low.pins),
        )
    for off in off_range(doc, lookup):
        circuit.report(
            "supply-too-high" if off.over else "supply-too-low",
            f"{off.ref} takes at most {off.limit:g} V at {off.pin_name}, and {off.net.name} gives it {off.volts:g} V: "
            f"that can destroy it." if off.over else
            f"{off.ref} asks for at least {off.limit:g} V at {off.pin_name}, and {off.net.name} gives it {off.volts:g} V: "
            f"it may not work.",
            refs=(off.ref,), pins=(off.pin,), nets=(off.net,),
        )
    for mixed in mixups(doc, lookup):
        rule, message = _mixed_up(mixed)
        circuit.report(rule, message, refs=(mixed.ref, mixed.controller) if mixed.controller else (mixed.ref,),
                       pins=mixed.nodes, nets=mixed.nets)
    for at_odds in clashes(doc, lookup):
        rule, message = _clashing(at_odds)
        circuit.report(rule, message, refs=tuple(dict.fromkeys((at_odds.node.component_ref, at_odds.other.component_ref))),
                       pins=(at_odds.node, at_odds.other), nets=(at_odds.net, *((at_odds.ground,) if at_odds.ground else ())))
    for ask in pin_asks(doc, lookup):
        rule, message = _asked_of_a_pin(ask)
        circuit.report(rule, message, refs=(ask.ref, ask.controller), pins=(ask.lead, ask.pin), nets=(ask.net,))
    full, left_out = crowded_out(doc, lookup)
    if left_out:
        *most, last = left_out
        circuit.report(
            "no-pin-left",
            f"{full} has no free pin left for {f'{", ".join(most)} and {last}' if most else last}.",
            refs=(*left_out, full),
        )
    for idle in waiting:
        if idle.ref in left_out:
            continue
        *most, last = (name for name, _node in idle.pins)
        whose, reads = switched.get(idle.pins[0][1], ("", False))
        if whose == idle.ref and idle.pins[0][1].component_ref != whose:
            last = idle.pins[0][1].component_ref  # The resistor in its way: its other end is open.
        circuit.report(
            "part-not-joined",
            f"{whose} is wired but for {'what reads' if reads else 'what switches'} it: join {last} to a pin of "
            f"{idle.controller}." if whose == idle.ref else
            f"{idle.ref} has its supply, but {idle.controller} cannot use it yet: "
            f"{f'{", ".join(most)} and {last}' if most else last} still to be joined.",
            refs=(idle.ref, idle.controller),
            pins=tuple(node for _name, node in idle.pins),
        )

    for idle_pin in held_off(doc, lookup):
        *most, last = (name for name, _node in idle_pin.pins)
        circuit.report(
            "pin-holds-it-off",
            f"{idle_pin.ref} {'cannot be relied on' if idle_pin.drifts else 'does nothing'} with "
            f"{f'{", ".join(most)} and {last}' if most else last} left open: "
            + ("join that to its logic supply, or to a pin a program holds high." if idle_pin.high
               else "join that to ground, or to a pin a program holds low."),
            refs=(idle_pin.ref,),
            pins=tuple(node for _name, node in idle_pin.pins),
        )

    anything_joined = any(len(nodes) >= 2 for nodes in circuit.real_nodes.values())
    for ref, part in parts.items():
        footprint = circuit.footprints[ref]
        if footprint is None:
            continue
        if footprint.body.archetype in VALUE_ARCHETYPES and not part.value.strip():
            circuit.report(
                "value-missing",
                f"{ref} has no value, so nothing says which one to fit.",
                refs=(ref,),
            )
        misfit = pin_roles_misfit(part.pin_roles, (pin.number for pin in footprint.pins))
        if misfit is not None:
            circuit.report(
                "pin-roles-incomplete",
                f"{ref} has {roles_misfit_phrase(misfit)}, so it is drawn as a numbered box.",
                refs=(ref,),
            )
        pins = tuple(_Pin(pin.number, pin_name_of(part, pin)) for pin in footprint.pins)
        if not any(circuit.joined(ref, pin.number) for pin in pins):
            if anything_joined and ref not in left_out:
                circuit.report(
                    "part-unconnected",
                    f"{ref} is connected to nothing: no pin of it is on a net with another "
                    f"pin.",
                    refs=(ref,),
                )
            continue
        kind = KIND_BY_ARCHETYPE[footprint.body.archetype]
        if kind == "module" or _cabled(pins) or (kind == "connector" and len(pins) > 2 and fed_at(part, lookup)):
            _check_module_ground(circuit, ref, pins)
            _check_motor_supply(circuit, ref, part, pins)
        elif kind == "chip":
            _check_chip_supplies(circuit, ref, pins, _motor_pin(part))
        _check_wrong_net(circuit, ref, pins)
        backwards = _check_polarity(circuit, ref, part, footprint, pins)
        if _diode(footprint):
            _check_diode(circuit, ref, part, pins)
        if not backwards and (_is_led(part, footprint) or _hides_an_led(part, footprint)):
            _check_led(circuit, ref, part, tuple(pin for pin in pins if len(pins) == 2 or _upper(pin.name) in ("A", "K")))
        if coil := _coil(part, pins):
            _check_coil(circuit, ref, coil, com_left_open(doc, lookup, ref))
        if kind != "connector":
            _check_no_connect(circuit, ref, footprint, pins)

    told = {node for one in circuit.findings["supply-unconnected"] for node in one.pins}
    for leg in open_legs(doc, lookup):
        if leg.node not in told:
            circuit.report("supply-unconnected" if leg.kind == "supply" else "leg-open", _leg_said(leg), refs=(leg.ref,),
                           pins=(leg.node,))
    return tuple(finding for rule in RULES for finding in circuit.findings[rule])


#: What each kind of transistor is called, and the one that would be in its place.
_KINDS = {"npn": ("NPN", "PNP"), "pnp": ("PNP", "NPN"), "nmos": ("N-MOSFET", "P-MOSFET"), "pmos": ("P-MOSFET", "N-MOSFET")}


def _mixed_up(one: Mixup) -> tuple[str, str]:
    """The rule and the words for leads that are the wrong way round."""
    pin = f"{one.pin_name} of {one.controller}"
    match one.kind:
        case "transistor":
            return "transistor-reversed", (f"{one.ref} is the wrong way round: its {one.lead} is on {one.nets[0].name}, where "
                                           f"its {one.other} belongs, so it does not switch as it should.")
        case "other-kind":
            mine, wanted = _KINDS[one.made]
            return "transistor-wrong-kind", (f"{one.ref} is {mine}, and its {one.lead} is on {one.nets[0].name}, where "
                                             f"{wanted} belongs: no pin can switch it there.")
        case "light":
            said = {"A": "anode", "K": "cathode"}
            return "polarity-reversed", (f"{one.ref} is the wrong way round: its {said[one.other]} goes to {pin} and its "
                                         f"{said[one.lead]} to {one.nets[0].name}, so it never lights.")
        case "fed" | "control":
            return "supply-on-wrong-net" if one.kind == "fed" else "transistor-reversed", (
                f"{one.ref}'s {one.lead} goes to {pin} and its {one.other} to {one.nets[0].name}: "
                f"the two are the wrong way round.")
        case "serial":
            return "wires-not-crossed", (f"{one.ref}'s {one.lead} goes to {pin}: what one of them says on its TX, the "
                                         f"other hears on its RX.")
        case "spi":
            return "wires-not-crossed", f"{one.ref}'s {one.lead} goes to {pin}, which is where its {one.other} belongs."
        case "closed":
            return "supply-shorted", (f"{one.ref} joins {one.nets[0].name} straight to {one.nets[1].name} when it is "
                                      f"closed: a short circuit.")
        case "turned":
            return "supply-shorted", (f"{one.ref} joins {one.nets[0].name} straight to {one.nets[1].name} at one end of its "
                                      f"turn: a short circuit.")


def _clashing(one: Clash) -> tuple[str, str]:
    """The rule and the words for two on one wire that do not agree, or for more than it takes."""
    ref, other = one.node.component_ref, one.other.component_ref
    match one.kind:
        case "outputs" if ref == other:
            return "outputs-joined", (f"{one.lead} and {one.other_lead} of {ref} are joined on {one.net.name}: when a program "
                                      f"makes one high and the other low, it is a short circuit.")
        case "outputs":
            return "outputs-joined", (f"{ref}'s {one.lead} and {other}'s {one.other_lead} both drive {one.net.name}: when one "
                                      f"is high and the other low, neither is read right.")
        case "apart":
            return "grounds-apart", (f"{ref}'s {one.lead} goes to {one.other_lead} of {other}, but their grounds, {one.net.name} "
                                     f"and {one.ground.name if one.ground else ''}, are not joined: neither can tell what the "
                                     f"other says.")
        case "supplies":
            return "supplies-joined", (f"{one.net.name} joins {one.lead} of {ref} to {one.other_lead} of {other}: two "
                                       f"different voltages on one wire, which can destroy the board.")
        case "held":
            return "pin-on-supply", (f"{one.lead} of {ref} is straight on {one.net.name}: as soon as a program makes it an "
                                     f"output, it can be a short circuit.")
        case "high":
            return "too-high-for-pin", (f"{ref} brings the {one.volts:g} V of {one.net.name} to {one.other_lead} of {other}, "
                                        f"which takes 3.3 V. That can damage the controller.")
        case "bright":
            return "led-too-bright", (f"{ref} lets about {one.milliamps} mA through {other}, and an LED is made for 20 mA: "
                                      f"it or the pin that feeds it can burn out.")
        case "dim":
            return "led-too-dim", (f"{ref} lets only about {one.milliamps:g} mA through {other}, and an LED wants 2 to 20 mA: "
                                   f"it stays all but dark.")


def _asked_of_a_pin(ask: PinAsk) -> tuple[str, str]:
    """The rule and the words for what a pin cannot do."""
    pin = f"{ask.pin_name} of {ask.controller}"
    match ask.kind:
        case "load":
            return "load-on-pin", (f"{ask.ref} is straight on {pin}: it takes more current than a pin can give, "
                                   f"and that can kill the pin.")
        case "base":
            return "base-no-resistor", (f"Nothing between {pin} and the base of {ask.ref} holds the current down: "
                                        f"it can kill the pin or the transistor.")
        case "driven":
            return "pin-only-reads", f"{pin} can only be read, so a program cannot drive {ask.ref} with it."
        case "open":
            return "pin-floats", f"{pin} has no pull-up inside, so nothing holds it while {ask.ref} is open."
        case "dropped":
            return "pin-floats", (f"{ask.ref} joins {pin} to {ask.supply.name if ask.supply else ask.net.name}, and "
                                  f"nothing brings that pin down while it is open: it reads at random.")
        case "volts":
            return "pin-reads-no-volts", f"{ask.ref} gives a voltage, and {pin} only knows high and low."
        case "high" | "low":
            return "pin-at-start", (f"{pin} is looked at as the board starts, and {ask.ref} holds it {ask.kind} then: "
                                    f"it may not start its program.")
        case "memory":
            return "pin-on-flash", (f"{pin} is one of the wires to the memory its program is in: with {ask.ref} "
                                    f"on it, it may not start.")


#: What the two AC legs of a diode bridge are called.
_AC_LEGS = frozenset({"AC", "AC1", "AC2", "~", "~1", "~2"})

#: How many supply nets a ``no-power-entry`` finding names before it says how many more: a
#: fixture of random parts can have a dozen, and a sentence listing them all is not read.
NAMED_SUPPLY_NETS = 3

#: The kinds of part through which power can come onto the board: a connector -- a pin
#: header, a screw terminal, a box header, or the pads a battery clip, a holder or a panel
#: jack is wired to (flying leads) -- or a module, a devkit powered by its own USB.
_ENTRY_KINDS: frozenset[PartKind] = frozenset({"connector", "module"})


_CAPACITORS: frozenset[BodyArchetype] = frozenset({"radial-electrolytic", "disc-ceramic", "box-film"})


def _only_takes(part: ComponentInstance | SchematicPart) -> bool:
    """A part whose supply pins, by their roles, are only taken from. A controller's board is not
    one: its USB socket is a way in."""
    return bool(_taken_at(part))


def _taken_at(part: ComponentInstance | SchematicPart) -> frozenset[str]:
    """The pins such a part takes its supply at. One with no roles written on it is a board a
    controller talks to, and has one pin a supply can be: an L298N's second gives 5 V."""
    known = catalog_part_placed_as(part)
    if known is not None and known.id in GIVERS:
        return frozenset()
    if part.pin_roles or known is None or not talked_to(known.id):
        return frozenset(pin for pin, role in part.pin_roles if role == "power")
    pins = [pin for pin, name in known.pin_names if supply_kind(name) == "positive"]
    return frozenset(pins if len(pins) == 1 else ())


def _waits_for_power(circuit: _Circuit, nets: tuple[Net, ...]) -> set[NetId]:
    """The supplies with one pin on them that only want feeding: an LED and its resistor between a
    +5V and a GND, each on one lead. One whose voltage another net has too is a slip of the pen."""
    grounds = [net for net in nets if net.net_class == "ground"]
    volts = {net.id: net.voltage_v if net.voltage_v is not None else volts_in(net.name)
             for net in nets if net.net_class == "power" and not is_negative_rail(net)}
    known = [one for one in volts.values() if one]
    if len(grounds) != 1 or not known:
        return set()
    return {net.id for net in nets if len(circuit.real_nodes[net.id]) == 1
            and (net is grounds[0] or ((own := volts.get(net.id)) and known.count(own) == 1))}


def _check_power_entry(circuit: _Circuit, nets: tuple[Net, ...]) -> frozenset[NetId]:
    """``no-power-entry``: the circuit needs a supply, and nothing brings one onto the board.

    A 555 blinker drawn pin to pin, with VCC and GND joined and no battery clip or terminal
    anywhere, passed every check and the guide wrote its build: a board with no way to
    power it. The rule is that and no more. It NEEDS a supply when a chip or a module has a
    supply pin (``supply_kind``, or a regulator's IN) on a net that joins it to something,
    or when a net is of the power or ground class; and power ENTERS when any connector or
    module has a pin on one of those nets, but for one that is known to take its supply and
    give none: a sensor's module, a motor driver's. Whether the entry reaches both the rail and
    ground, or comes in through a regulator, is the circuit's topology and is not judged:
    a terminal on a regulator's IN is an entry, and so is one that comes in through a
    diode or a bridge of them, a transformer's two wires say.

    Returned are the nets it said that of.
    """
    waits = _waits_for_power(circuit, nets)
    supply: dict[NetId, Net] = {
        net.id: net
        for net in nets
        if net.net_class in ("power", "ground") and (
            len(circuit.real_nodes[net.id]) >= 2 or net.id in waits)
    }
    needing: list[tuple[NetNode, SupplyKind | None]] = []
    for ref, part in circuit.parts.items():
        footprint = circuit.footprints[ref]
        if footprint is None or KIND_BY_ARCHETYPE[footprint.body.archetype] not in (
            "chip",
            "module",
        ):
            continue
        pins = tuple(_Pin(pin.number, pin_name_of(part, pin)) for pin in footprint.pins)
        regulator = frozenset(_upper(pin.name) for pin in pins) in _REGULATOR_SHAPES
        for pin in pins:
            kind = supply_kind(pin.name)
            if kind is None and not (regulator and _upper(pin.name) == "IN"):
                continue
            net = circuit.joined(ref, pin.number)
            if net is not None:
                supply[net.id] = net
                needing.append((NetNode(component_ref=ref, pin=pin.number), kind))
    if not supply:
        return frozenset()
    fed = supply.keys() | _before_the_diodes(circuit, supply.values())
    for ref in circuit.parts:
        footprint = circuit.footprints[ref]
        if footprint is None or KIND_BY_ARCHETYPE[footprint.body.archetype] not in _ENTRY_KINDS:
            continue
        if _only_takes(circuit.parts[ref]):
            continue
        for lead in footprint.pins:
            net = circuit.net_of.get((ref, lead.number))
            if net is not None and net.id in fed:
                return _check_unfed(circuit, supply.values())

    ordered = [net for net in nets if net.id in supply]
    names = [net.name for net in ordered[:NAMED_SUPPLY_NETS]]
    more = len(ordered) - len(names)
    if more:
        named = f"{', '.join(names)} and {more} more"
    elif len(names) > 1:
        named = f"{', '.join(names[:-1])} and {names[-1]}"
    else:
        named = names[0]
    # Ringed on the pin that most wants the power: a positive supply pin if one is wired.
    ring = next(
        (node for node, kind in needing if kind == "positive"),
        needing[0][0] if needing else None,
    )
    circuit.report(
        "no-power-entry",
        f"Nothing brings power onto the board: no connector, terminal, battery clip or module "
        f"is wired to {named}. Wire one to the supply and to ground.",
        refs=tuple(dict.fromkeys(node.component_ref for node, _kind in needing)),
        pins=(ring,) if ring is not None else (),
        nets=tuple(ordered),
    )
    return frozenset(supply)


#: A coil on two wires: it takes power, and kicks when what feeds it lets go.
_COILS = frozenset({"dc-motor-130", "vibration-motor", "water-pump-3v", "solenoid-lock-12v", "solenoid-valve-12v"})


def _is_coil(part: _Part) -> bool:
    known = catalog_part_placed_as(part)
    return known is not None and known.id in _COILS


def _coil(part: _Part, pins: tuple[_Pin, ...]) -> tuple[_Pin, ...]:
    """The two ends of a part's coil, or nothing. A bare relay's are two of its five."""
    if _is_coil(part):
        return pins
    coil = tuple(pin for pin in pins if _upper(pin.name) == "COIL")
    return coil if len(coil) == 2 else ()


def _pulls_down(circuit: _Circuit, net_id: NetId) -> str | None:
    """The transistor whose drain or collector is on a net."""
    return next((end.component_ref for end in circuit.real_nodes[net_id]
                 if (shape := circuit.footprints[end.component_ref]) is not None and len(shape.pins) == 3
                 and _pin_said(circuit, end) in ("D", "C")), None)


def _check_coil(
    circuit: _Circuit, ref: str, pins: tuple[_Pin, ...], com_open: tuple[NetNode, NetNode, Net] | None,
) -> None:
    """``coil-no-diode``: a transistor lets go of a coil, and nothing is there to take its current."""
    nets = [circuit.joined(ref, pin.number) for pin in pins]
    if len(nets) != 2 or nets[0] is None or nets[1] is None or nets[0].id == nets[1].id:
        return
    if com_open is not None:
        out, com, plus = com_open
        circuit.report(
            "coil-no-diode",
            f"{out.component_ref} lets go of the coil of {ref} with its COM on nothing: the voltage then jumps and "
            f"can kill the chip. Join COM to {plus.name}.",
            refs=(ref, out.component_ref), pins=(com,), nets=(plus,),
        )
        return
    supply, low = nets if nets[0].net_class == "power" else (nets[1], nets[0])
    if supply is None or low is None or supply.net_class != "power" or low.net_class == "power":
        return
    switch = _pulls_down(circuit, low.id)
    if switch is None:
        return
    across = [node for node in circuit.real_nodes[low.id] if _diode(circuit.footprints[node.component_ref])
              and circuit.nets_of(node.component_ref) == {supply.id, low.id}]
    for node in across:
        diode = circuit.footprints[node.component_ref]
        named = {} if diode is None else {
            _upper(pin_name_of(circuit.parts[node.component_ref], pin)): pin.number for pin in diode.pins}
        if named.get("K") == node.pin and "A" in named:
            circuit.report(
                "polarity-reversed",
                f"{node.component_ref} is across the coil of {ref} the wrong way round: whenever {switch} is on, "
                f"it is a short circuit. Its banded end belongs on {supply.name}.",
                refs=(node.component_ref, ref),
                pins=(NetNode(node.component_ref, named["A"]), node),
                nets=(supply, low),
            )
    if across:
        return
    circuit.report(
        "coil-no-diode",
        f"{switch} switches the coil of {ref} with no diode across it: when it lets go, the voltage jumps "
        f"and can kill the transistor. Put a diode across the coil, its banded end on {supply.name}.",
        refs=(ref, switch),
        pins=tuple(NetNode(ref, pin.number) for pin in pins),
        nets=(supply, low),
    )


def _only_pulls(circuit: _Circuit, ref: str, supply: Net) -> bool:
    """A resistor from a supply to a signal: it holds that up, and brings nothing in."""
    return circuit.footprints[ref] is not None and circuit.parts[ref].footprint_id.startswith("r-") and all(
        net.net_class == "signal" for (own, _pin), net in circuit.net_of.items() if own == ref and net.id != supply.id)


def _diode(footprint: Footprint | None) -> bool:
    return footprint is not None and footprint.id.startswith("d-") and len(footprint.pins) == 2


def _before_the_diodes(circuit: _Circuit, supplies: Iterable[Net]) -> set[NetId]:
    """The nets that feed one of these through a diode: its anode's where its cathode is on a supply,
    its cathode's where its anode is on ground, and both AC legs of a bridge."""
    before: set[NetId] = set()
    for supply in supplies:
        pulled = _behind_a_transistor(circuit, supply)
        for node in circuit.real_nodes[supply.id]:
            ref, said = node.component_ref, _pin_said(circuit, node)
            if ref in pulled:
                continue
            if _diode(circuit.footprints[ref]) and said == ("A" if supply.net_class == "ground" else "K"):
                before |= circuit.nets_of(ref)
            elif said in ("+", "-") and (footprint := circuit.footprints[ref]) is not None:
                before |= {
                    net.id for pin in footprint.pins
                    if _upper(pin_name_of(circuit.parts[ref], pin)) in _AC_LEGS
                    and (net := circuit.net_of.get((ref, pin.number))) is not None}
    return before


def _behind_a_transistor(circuit: _Circuit, supply: Net) -> dict[str, NetId]:
    """Each diode with its cathode on ``supply`` and its anode where a transistor pulls down, and that net."""
    found = {}
    for node in circuit.real_nodes[supply.id]:
        diode = circuit.footprints[node.component_ref]
        if not _diode(diode) or _pin_said(circuit, node) != "K":
            continue
        for pulled in circuit.nets_of(node.component_ref) - {supply.id}:
            if _pulls_down(circuit, pulled) is not None:
                found[node.component_ref] = pulled
    return found


def _pin_said(circuit: _Circuit, node: NetNode) -> str:
    footprint = circuit.footprints[node.component_ref]
    pin = None if footprint is None else next((one for one in footprint.pins if one.number == node.pin), None)
    return "" if pin is None else _upper(pin_name_of(circuit.parts[node.component_ref], pin))


def _check_unfed(circuit: _Circuit, supplies: Iterable[Net]) -> frozenset[NetId]:
    """The same for one supply of several: a motor's 12 V beside the 5 V of a controller. Said only
    where everything on the net is known to take: a catalogue part's supply pin, a capacitor
    beside one or a resistor that holds a signal up. Anything else on it may be what feeds it."""
    said = set()
    for net in supplies:
        nodes = circuit.real_nodes[net.id]
        if net.net_class != "power" or is_negative_rail(net):
            continue
        takers = [node for node in nodes if node.pin in _taken_at(circuit.parts[node.component_ref])]
        # A motor or a lock's coil takes, and the diode across it gives nothing.
        turned = [node for node in nodes if _is_coil(circuit.parts[node.component_ref])]
        across = {other for node in turned for other in circuit.nets_of(node.component_ref)} - {net.id}
        takers += turned
        # What a transistor switches, a relay or a load on a connector, and the diode across it: before
        # the load is there, the diode alone.
        switched = _behind_a_transistor(circuit, net)
        takers += [node for node in nodes
                   if node not in takers and circuit.nets_of(node.component_ref) & set(switched.values())]
        rest = {node.component_ref for node in nodes if node not in takers
                and not (_diode(circuit.footprints[node.component_ref])
                         and across & circuit.nets_of(node.component_ref))
                and not _only_pulls(circuit, node.component_ref, net)}
        if not takers or any(
                (footprint := circuit.footprints[ref]) is None
                or footprint.body.archetype not in _CAPACITORS for ref in rest):
            continue
        takers = [node for node in takers if not _diode(circuit.footprints[node.component_ref])] or takers
        circuit.report(
            "no-power-entry",
            f"Nothing brings {net.name} onto the board: all that is on it takes power. Wire a "
            f"connector, a battery or a regulator to it and to ground.",
            refs=tuple(dict.fromkeys(node.component_ref for node in takers)),
            pins=(takers[0],),
            nets=(net,),
        )
        said.add(net.id)
    return frozenset(said)


def _check_cables(circuit: _Circuit, doc: PerfDocument) -> None:
    """``pin-not-on-part`` for a cable: a wire landing on a pin its connector does not have
    -- named in the cable's own words, and after the nets', in document order."""
    for cable in doc.cables:
        for wire in cable.wires:
            for end, pin in ((cable.a, wire.a_pin), (cable.b, wire.b_pin)):
                part = connector_of(doc, end)
                if part is None:
                    continue
                footprint = circuit.footprints.get(part.ref)
                if footprint is None or any(p.number == pin for p in footprint.pins):
                    continue
                circuit.report(
                    "pin-not-on-part",
                    f"{cable.ref} lands on {part.ref} pin {pin}, which {footprint.id} does not "
                    f"have.",
                    refs=(cable.ref, part.ref),
                    pins=(NetNode(component_ref=part.ref, pin=pin),),
                )


def _check_net(
    circuit: _Circuit, net: Net, inlets: Container[NetNode], switched: Mapping[NetNode, tuple[str, bool]],
) -> None:
    """``part-not-defined``, ``pin-not-on-part`` and ``single-pin-net``: that one not of where a
    transistor waits to be told, which is ``part-not-joined`` and one click to put right."""
    for node in dict.fromkeys(net.nodes):
        if node.component_ref not in circuit.parts:
            circuit.report(
                "part-not-defined",
                f"{net.name} names {node.component_ref}, which is neither on the board nor "
                f"in the design.",
                refs=(node.component_ref,),
                pins=(node,),
                nets=(net,),
            )
            continue
        footprint = circuit.footprints[node.component_ref]
        if footprint is not None and not circuit.exists(node):
            circuit.report(
                "pin-not-on-part",
                f"{net.name} names {node.component_ref} pin {node.pin}, which {footprint.id} "
                f"does not have.",
                refs=(node.component_ref,),
                pins=(node,),
                nets=(net,),
            )
    real = circuit.real_nodes[net.id]
    if not net.nodes:
        circuit.report("single-pin-net", f"{net.name} reaches no pin at all.", nets=(net,))
    elif len(real) == 1 and real[0] not in inlets:
        only = real[0]
        if only in switched:
            whose, reads = switched[only]
            why = (f"{net.name} reaches only {only.component_ref} pin {only.pin}, so nothing "
                   f"{'reads' if reads else 'switches'} {whose} "
                   f"yet. Wire a controller's pin or a connector to it.")
        elif net.net_class == "power" and _given_at(circuit, only):
            why = f"{net.name} comes from {only.component_ref} pin {only.pin} and nothing runs on it yet."
        elif net.net_class != "signal":
            why = (f"{net.name} reaches only {only.component_ref} pin {only.pin}, a supply with nothing else on it yet. "
                   f"Wire what gives it or what takes it; where that is there already, its label is spelled differently.")
        elif net.net_class == "signal" and _given_at(circuit, only):
            why = f"{net.name} comes out of {only.component_ref} pin {only.pin} and leads nowhere yet."
        elif net.net_class == "signal" and _held_up(circuit, only):
            why = f"{net.name} is held up by {only.component_ref} and nothing else is on it yet."
        else:
            why = (f"{net.name} reaches only {only.component_ref} pin {only.pin}, so it connects "
                   f"nothing. A label spelled differently on the pin it was meant for is the usual "
                   f"cause.")
        circuit.report(
            "single-pin-net",
            why,
            refs=(only.component_ref,),
            pins=(only,),
            nets=(net,),
        )


def _held_up(circuit: _Circuit, node: NetNode) -> bool:
    """Whether this is a resistor with its other lead on a supply: a pull-up, waiting for its line."""
    if not circuit.parts[node.component_ref].footprint_id.startswith("r-"):
        return False
    rest = [net for (ref, pin), net in circuit.net_of.items() if ref == node.component_ref and pin != node.pin]
    return len(rest) == 1 and rest[0].net_class == "power" and not is_negative_rail(rest[0])


def _given_at(circuit: _Circuit, node: NetNode) -> bool:
    """Whether a converter or a regulator gives its supply at this pin, or a timer its signal."""
    return _pin_said(circuit, node).rstrip("+") in ("OUT", "VOUT")


def _cabled(pins: tuple[_Pin, ...]) -> bool:
    """A servo or a sensor board on its cable: a "+", a "-" and what it says or is told."""
    return len(pins) > 2 and {"+", "-"} <= {pin.name for pin in pins}


def _needs_no_ground(circuit: _Circuit, ref: str) -> bool:
    """A controller that gives its own voltage to what only its pins let through -- a digit's common
    anode on its 5 V and the segments on pins -- so that every current comes back through a pin.
    Not where a lead is open or anything has a ground: that lead, or that ground, is what is missing."""
    known = catalog_part_placed_as(circuit.parts[ref])
    giver = GIVERS.get(known.id) if known is not None else None
    footprint = circuit.footprints[ref]
    if giver is None or footprint is None or not any(
            circuit.joined(ref, pin.number) for pin in footprint.pins
            if pin_name_of(circuit.parts[ref], pin) == giver.supply):
        return False
    for other, part in circuit.parts.items():
        its = circuit.footprints[other]
        if other == ref or its is None or not circuit.nets_of(other):
            continue
        names = {pin.number: pin_name_of(part, pin) or pin.number for pin in its.pins}
        joined = {name for number, name in names.items() if circuit.joined(other, number)}
        if joined != set(names.values()) or any(supply_kind(name) == "ground" or name == "-" for name in joined):
            return False
    return True


def _check_module_ground(circuit: _Circuit, ref: str, pins: tuple[_Pin, ...]) -> None:
    """A module with something wired and none of its ground: ``supply-unconnected``."""
    grounds = [pin for pin in pins if supply_kind(pin.name) == "ground" or (pin.name == "-" and _cabled(pins))]
    if not grounds or any(circuit.joined(ref, pin.number) for pin in grounds):
        return
    if _needs_no_ground(circuit, ref):
        return
    numbers = [pin.number for pin in grounds]
    names = "/".join(sorted({pin.name or "" for pin in grounds}))
    circuit.report(
        "supply-unconnected",
        f"{ref} {_pins_phrase(numbers)} ({names}) {_is_are(len(numbers))} connected to "
        f"nothing, so the module shares no ground with the rest of the circuit.",
        refs=(ref,),
        pins=tuple(NetNode(ref, number) for number in numbers),
    )


def _motor_pin(part: ComponentInstance | SchematicPart) -> str:
    """The pin a motor driver takes what it drives from, where this is one."""
    known = catalog_part_placed_as(part)
    return "" if known is None else (
        MOTOR_SUPPLY[known.id][0] if known.id in MOTOR_SUPPLY else ONE_FOR_ITS_MOTOR.get(known.id, ""))


#: What a driver without the supply of its motor, or its servos, comes to.
_NO_MOTOR_SUPPLY = "so what it drives has no supply"


def _check_motor_supply(
    circuit: _Circuit, ref: str, part: ComponentInstance | SchematicPart, pins: tuple[_Pin, ...]
) -> None:
    """``supply-unconnected`` for a driver's board that is wired but for what it drives with."""
    name = _motor_pin(part)
    pin = next((pin for pin in pins if pin.name == name), None) if name else None
    if pin is not None and circuit.joined(ref, pin.number) is None:
        circuit.report(
            "supply-unconnected",
            f"{ref} pin {pin.number} ({name}) is connected to nothing, {_NO_MOTOR_SUPPLY}.",
            refs=(ref,), pins=(NetNode(ref, pin.number),))


def _check_chip_supplies(circuit: _Circuit, ref: str, pins: tuple[_Pin, ...], motor: str) -> None:
    """``supply-unconnected`` for a supply with no pin wired, ``supply-pin-open`` for one
    pin of a supply that has others wired."""
    regulator = frozenset(_upper(pin.name) for pin in pins) in _REGULATOR_SHAPES
    by_name: dict[str, list[_Pin]] = {}
    for pin in pins:
        upper = _upper(pin.name)
        if supply_kind(pin.name) is not None or (regulator and upper in {"IN", "ADJ"}):
            by_name.setdefault(upper, []).append(pin)

    for upper, group in by_name.items():
        name = group[0].name or upper
        open_pins = [pin.number for pin in group if circuit.joined(ref, pin.number) is None]
        if not open_pins:
            continue
        if len(open_pins) == len(group):
            consequence = _NO_MOTOR_SUPPLY if name == motor else {
                "positive": "so the chip is not powered",
                "ground": "so the chip has no ground",
                "negative": "so the chip has no supply",
            }.get(
                supply_kind(name) or "",
                "so its output is not regulated"
                if upper == "ADJ"
                else "so the regulator has no input",
            )
            circuit.report(
                "supply-unconnected",
                f"{ref} {_pins_phrase(open_pins)} ({name}) {_is_are(len(open_pins))} "
                f"connected to nothing, {consequence}.",
                refs=(ref,),
                pins=tuple(NetNode(ref, number) for number in open_pins),
            )
            continue
        wired = [pin.number for pin in group if pin.number not in open_pins]
        for number in open_pins:
            circuit.report(
                "supply-pin-open",
                f"{ref} pin {number} ({name}) is connected to nothing, while "
                f"{_pins_phrase(wired)} ({name}) {_is_are(len(wired))}. Every supply pin of "
                f"a chip is meant to be connected.",
                refs=(ref,),
                pins=(NetNode(ref, number),),
            )


#: The class a net named after a supply pin of each kind has (``model.supply_net_class``).
#: A negative pin's net may be either, so the rule never fires on one.
_KIND_CLASS: dict[SupplyKind, NetClass] = {
    "positive": "power",
    "ground": "ground",
    "negative": "power",
}


def _check_wrong_net(circuit: _Circuit, ref: str, pins: tuple[_Pin, ...]) -> None:
    """``supply-on-wrong-net``: a supply pin on a net of the opposite class."""
    placed: list[tuple[_Pin, SupplyKind, Net]] = []
    for pin in pins:
        kind = supply_kind(pin.name)
        net = circuit.joined(ref, pin.number)
        if kind is not None and net is not None:
            placed.append((pin, kind, net))
    # A part whose positive and ground or negative pins share a net is tied off on purpose
    # -- parasite power, an unused gate held down -- not a part drawn in backwards.
    positive = {net.id for _, kind, net in placed if kind == "positive"}
    other = {net.id for _, kind, net in placed if kind != "positive"}
    if positive & other and not any(kind == "ground" and net.net_class == "power" for _, kind, net in placed):
        return
    for pin, kind, net in placed:
        if kind == "negative" or not shorts_supplies(_KIND_CLASS[kind], net.net_class):
            continue
        if kind == "positive":
            where, what = "a ground net", "its supply is connected to ground"
        else:
            where, what = "a power net", "its ground is connected to a supply"
        circuit.report(
            "supply-on-wrong-net",
            f"{ref} pin {pin.number} ({pin.name}) is on {net.name}, {where}: {what}.",
            refs=(ref,),
            pins=(NetNode(ref, pin.number),),
            nets=(net,),
        )


def _check_polarity(
    circuit: _Circuit, ref: str, part: _Part, footprint: Footprint, pins: tuple[_Pin, ...]
) -> bool:
    """``polarity-reversed``: the positive lead on ground and the negative on a supply.
    Whether it was said."""
    by_name = {_upper(pin.name): pin for pin in pins}
    if "+" in by_name and "-" in by_name and not by_name.keys() & _AC_LEGS:
        positive, negative = by_name["+"], by_name["-"]
        words = ("+ lead", "- lead", "")
    elif _is_led(part, footprint) and "A" in by_name and "K" in by_name:
        positive, negative = by_name["A"], by_name["K"]
        words = ("anode", "cathode", " and will never light")
    else:
        return False
    up, down = circuit.joined(ref, positive.number), circuit.joined(ref, negative.number)
    if up is None or down is None:
        return False
    backwards = up.net_class == "ground" and _is_positive_rail(down)
    if backwards:
        circuit.report(
            "polarity-reversed",
            f"{ref}'s {words[0]} (pin {positive.number}) is on {up.name}, a ground net, and "
            f"its {words[1]} (pin {negative.number}) on {down.name}, a supply: it is drawn "
            f"the wrong way round{words[2]}.",
            refs=(ref,),
            pins=(NetNode(ref, positive.number), NetNode(ref, negative.number)),
            nets=(up, down),
        )
    elif words[0] == "+ lead" and up.net_class == "signal" and _is_positive_rail(down) and (
            switch := _joins_to_ground(circuit, up)) is not None:
        # Fed on its - and switched on its +: nothing sounds, and a capacitor may burst.
        backwards = True
        circuit.report(
            "polarity-reversed",
            f"{ref} is the wrong way round: its - is on {down.name} and its + on {switch}.",
            refs=(ref,),
            pins=(NetNode(ref, positive.number), NetNode(ref, negative.number)),
            nets=(up, down),
        )
    return backwards


def _joins_to_ground(circuit: _Circuit, net: Net) -> str | None:
    """The transistor that joins a net to ground when it is on: that net at its collector or its
    drain, and ground at its other end."""
    for end in circuit.real_nodes[net.id]:
        shape = circuit.footprints[end.component_ref]
        if shape is None or len(shape.pins) != 3 or _pin_said(circuit, end) not in ("D", "C"):
            continue
        for pin in shape.pins:
            other = circuit.joined(end.component_ref, pin.number)
            if other is not None and other.net_class == "ground" and _pin_said(
                    circuit, NetNode(end.component_ref, pin.number)) in ("S", "E"):
                return end.component_ref
    return None


def _check_diode(circuit: _Circuit, ref: str, part: _Part, pins: tuple[_Pin, ...]) -> None:
    """``polarity-reversed``: a diode that lets a supply through to ground. With a resistor before or
    after it that is a voltage of 0.7 V, which somebody may want of a diode and nobody of a Zener."""
    by_name = {_upper(pin.name): pin for pin in pins}
    if "A" not in by_name or "K" not in by_name:
        return
    up, down = (circuit.joined(ref, by_name[name].number) for name in "AK")
    if up is None or down is None or up.id == down.id:
        return
    regulator, band = _passed_by(circuit, up, down)
    if band is not None:
        said = (f"current goes through it past {regulator}, which then cannot hold its voltage. "
                f"Its banded end belongs on {band.name}.")
    elif _is_positive_rail(up) and down.net_class == "ground":
        said = f"like this it joins {up.name} to {down.name}, a short circuit. Its banded end belongs on {up.name}."
    elif part.symbol == "zener" and down.net_class == "ground" and (
            supply := _through_a_resistor(circuit, up, _is_positive_rail)) is not None:
        said = (f"current from {supply.name} goes straight through it as through an ordinary diode, so it holds "
                f"no voltage. Its banded end belongs on {up.name}.")
    elif part.symbol == "zener" and _is_positive_rail(up) and down.net_class == "signal" and (
            _through_a_resistor(circuit, down, lambda net: net.net_class == "ground") is not None):
        said = (f"current from {up.name} goes straight through it as through an ordinary diode, so it holds "
                f"no voltage. Its banded end belongs on {up.name}.")
    elif _is_positive_rail(up) and down.net_class == "signal" and (switch := _joins_to_ground(circuit, down)) is not None and not any(
            circuit.nets_of(node.component_ref) >= {up.id, down.id}
            and (_is_coil(circuit.parts[node.component_ref]) or _pin_said(circuit, node) == "COIL")
            for node in circuit.real_nodes[down.id]):
        # Across a coil it is told of with the coil.
        said = f"whenever {switch} is on, it is a short circuit. Its banded end belongs on {up.name}."
    else:
        return
    circuit.report(
        "polarity-reversed", f"{ref} is the wrong way round: {said}", refs=(ref, regulator) if regulator else (ref,),
        pins=(NetNode(ref, by_name["A"].number), NetNode(ref, by_name["K"].number)), nets=(up, down),
    )


#: The linear regulators that work below ground, where the input is the lower of the two.
_BELOW_GROUND = re.compile(r"(?<!\d)(?:79[LM]?\d\d|337)(?!\d)", re.IGNORECASE)


def _passed_by(circuit: _Circuit, up: Net, down: Net) -> tuple[str, Net | None]:
    """The regulator a diode from ``up`` to ``down`` leads round, and the net its band belongs on.
    From the output back to the input it guards the regulator when the supply goes first, and is off
    while it works; the other way round the input goes straight to what is fed from it."""
    for node in circuit.real_nodes[up.id]:
        shape = circuit.footprints[node.component_ref]
        if shape is None or not 3 <= len(shape.pins) <= 4:
            continue
        ref = node.component_ref
        part = circuit.parts[ref]
        nets = {_upper(pin_name_of(part, pin)): circuit.joined(ref, pin.number) for pin in shape.pins}
        in_, out = (next((nets[name] for name in names if name in nets), None)
                    for names in (("IN", "VI", "VIN"), ("OUT", "VO", "VOUT")))
        if in_ is None or out is None or not nets.keys() & {"GND", "ADJ"}:
            continue
        below = _BELOW_GROUND.search(part.value) is not None or is_negative_rail(in_) or is_negative_rail(out)
        if (up.id, down.id) == ((out.id, in_.id) if below else (in_.id, out.id)):
            return ref, up  # Turned round, its band is where its other end is now.
    return "", None


def _through_a_resistor(circuit: _Circuit, net: Net, wanted: Callable[[Net], bool]) -> Net | None:
    """The net on the other end of a resistor on this one, where it is one of those that are ``wanted``."""
    for node in circuit.real_nodes[net.id]:
        shape = circuit.footprints[node.component_ref]
        if shape is None or len(shape.pins) != 2 or not shape.id.startswith("r-"):
            continue
        for pin in shape.pins:
            other = circuit.joined(node.component_ref, pin.number)
            if other is not None and other.id != net.id and wanted(other):
                return other
    return None


def _is_led(part: _Part, footprint: Footprint) -> bool:
    return footprint.body.archetype == "led-round" or part.symbol == "led"


def _hides_an_led(part: _Part, footprint: Footprint) -> bool:
    """An optocoupler with bare legs: an LED on two of them, a transistor on the others."""
    names = {_upper(pin_name_of(part, pin)) for pin in footprint.pins}
    return footprint.id.startswith("dip-") and names >= {"A", "K", "C", "E"} and names <= {"A", "K", "C", "E", "B", "NC"}


#: A controller's own pins, on a devkit and on a bare chip: each gives tens of milliamperes to
#: whatever asks. "A1" on a chip is as often an address, so a chip's have to be ports.
_MODULE_PIN = re.compile(r"(?:D|A|IO|GP|GPIO|P[A-D])\d")
_CHIP_PIN = re.compile(r"(?:P[A-D]|GP|GPIO|IO)\d")
#: An LED sold for a voltage has its resistor inside it: "12V red".
_FOR_VOLTS = re.compile(r"\d\s*V\b", re.IGNORECASE)
_COIN_CELL = re.compile(r"\b(?:CR|LIR)\d{4}\b|\bcoin\b", re.IGNORECASE)


def _leg_said(leg: OpenLeg) -> str:
    """The words for a leg nobody has wired."""
    ref, name = leg.ref, leg.name
    match leg.kind:
        case "leg":
            return f"{ref}'s leg {name} is on nothing, and with only one leg joined no current goes through it."
        case "transistor":
            return f"{ref}'s leg {name} is on nothing: it switches only with all three of them joined."
        case "bus":
            return f"{ref}'s {name} is on nothing: it is read over SDA and SCL together."
        case "end":
            return f"{ref}'s leg {name} is on nothing, so turning it changes nothing: one end goes to the supply, the other to ground."
        case "told":
            return f"{ref}'s {name} is on nothing, so nobody tells it what to play."
        case "supply":
            return f"{ref} pin {leg.node.pin} ({name}) is connected to nothing, so it has no supply."


def _half_said(half: Half) -> tuple[str, str]:
    """The rule and the words for what is one wire or one part short."""
    ref, name, net = half.ref, half.name, half.net.name
    to = half.to.name if half.to is not None else ""
    match half.kind:
        case "swapped":
            return "regulator-legs", (f"{ref} makes {half.volts:g} V, and {net} brings {half.there:g} V to its OUT: that "
                                      f"belongs on its IN.")
        case "adj":
            return "regulator-legs", (f"{ref}'s ADJ is straight on {net}: it belongs between two resistors, and the supply "
                                      f"on IN.")
        case "discharge":
            return "timer-legs", (f"{ref}'s {name} is on nothing, so nothing empties its capacitor: its output changes once "
                                  f"and stays so.")
        case "threshold":
            return "timer-legs", f"{ref}'s {name} is on nothing, so once started it never knows when to stop."
        case "trigger":
            return "timer-legs", f"{ref}'s {name} is on nothing, so it starts by chance or never."
        case "divider":
            chip = half.other.component_ref if half.other is not None else ""
            return "sensor-no-divider", (f"{name} of {chip} reads nothing useful from {ref} alone: it takes a resistor from "
                                         f"that pin to {to} to make a voltage of it.")
        case "crystal":
            return "crystal-no-capacitors", (f"{ref} has no capacitors to ground: without them the chip may not start, or "
                                             f"not each time.")
        case "steady":
            return "regulator-no-capacitor", (f"{ref} needs at least {half.least:g} µF from its OUT to ground: without it the "
                                              f"voltage it makes is not steady.")
        case "servos":
            return "too-many-servos", (f"{_listed(half.refs)} all draw from {name} of {ref}, which has about half an ampere "
                                       f"to give, and one servo that is held takes more.")


def _listed(refs: tuple[str, ...]) -> str:
    *most, last = refs
    return f"{', '.join(most)} and {last}" if most else last


def _check_led(circuit: _Circuit, ref: str, part: _Part, pins: tuple[_Pin, ...]) -> None:
    """``led-no-resistor``: nothing between an LED and what feeds it holds its current down."""
    nets = [circuit.joined(ref, pin.number) for pin in pins]
    if len(nets) != 2 or _FOR_VOLTS.search(part.value):
        return
    a, b = nets
    if a is None or b is None or a.id == b.id:
        return
    ends = [_feeds(circuit, net) for net in (a, b)]
    if None in ends or (ends[0] == ends[1] and ends[0] != "pin"):
        return
    circuit.report(
        "led-no-resistor",
        f"{ref} is between {a.name} and {b.name} with no resistor: nothing limits its current, "
        f"so it or the pin that feeds it can burn out.",
        refs=(ref,),
        pins=tuple(NetNode(ref, pin.number) for pin in pins),
        nets=(a, b),
    )


def _check_i2c_pins(circuit: _Circuit) -> None:
    """``i2c-pins``, once for each part, with both of its wires where both are wrong."""
    chips = {}
    for ref, part in circuit.parts.items():
        known = catalog_part_placed_as(part)
        if known is not None and known.id in FIXED_I2C:
            chips[ref] = I2C_PINS[known.id]
    if not chips:
        return
    names = {
        (ref, pin.number): _upper(pin_name_of(part, pin))
        for ref, part in circuit.parts.items() if (footprint := circuit.footprints[ref]) is not None
        for pin in footprint.pins}
    for ref in circuit.parts:
        lines = {name: number for (owner, number), name in names.items() if owner == ref and name in ("SDA", "SCL")}
        if ref in chips or len(lines) < 2:
            continue  # An RC522's one SDA is its SPI select.
        for chip, own in chips.items():
            wrong = []
            for line, right in zip(("SDA", "SCL"), own, strict=True):
                net = circuit.net_of.get((ref, lines[line]))
                there = [] if net is None else [
                    names[chip, node.pin] for node in circuit.real_nodes[net.id] if node.component_ref == chip]
                if there and right.upper() not in there:
                    wrong.append((line, there[0]))
            if not wrong:
                continue
            what = (f"SDA and SCL go to {wrong[0][1]} and {wrong[1][1]}" if len(wrong) == 2
                    else f"{wrong[0][0]} goes to {wrong[0][1]}")
            circuit.report(
                "i2c-pins",
                f"{ref}'s {what} of {chip}. The I2C that Wire uses is on its {own[0]} (SDA) and {own[1]} "
                f"(SCL), so Wire does not find it.",
                refs=(ref, chip),
                pins=tuple(NetNode(ref, lines[line]) for line, _pin in wrong),
            )


def _check_i2c_pull_ups(circuit: _Circuit, doc: PerfDocument, lookup: FootprintLookup) -> None:
    """``no-pull-up`` for two I2C wires with bare chips on them, once for the pair."""
    named = {net.id: net for net in doc.nets}
    for one in unheld(doc, lookup):
        what = " and ".join(name for name, _pin, _net in one.lines)
        circuit.report(
            "no-pull-up",
            f"{one.refs[0]}'s {what} {'have' if len(one.lines) == 2 else 'has'} no resistor up to its supply, "
            f"so I2C may not work, or stop working on a longer wire: the pull-ups inside the controller are "
            f"weak. It takes about 4.7k on each wire, whatever the number of chips.",
            refs=one.refs,
            pins=tuple(pin for _name, pin, _net in one.lines),
            nets=tuple(named[net] for _name, _pin, net in one.lines),
        )


def _check_pull_up(circuit: _Circuit, net: Net) -> None:
    """``no-pull-up``: a one-wire sensor nothing holds up. One finding for a wire, however many
    are on it: one resistor serves them all."""
    sensors: list[NetNode] = []
    heard = False
    for node in circuit.real_nodes[net.id]:
        part, footprint = circuit.parts[node.component_ref], circuit.footprints[node.component_ref]
        if footprint is None:
            return
        archetype = footprint.body.archetype
        name = next(pin_name_of(part, pin) for pin in footprint.pins if pin.number == node.pin)
        if archetype == "to92" and _upper(name) == "DQ":
            sensors.append(node)
        elif archetype in ("axial-cylinder", "axial-upright"):
            ends = [circuit.net_of.get((node.component_ref, pin.number)) for pin in footprint.pins]
            if any(end is not None and end.net_class == "power" for end in ends):
                return
        elif KIND_BY_ARCHETYPE[archetype] == "connector":
            return
        else:
            heard = heard or KIND_BY_ARCHETYPE[archetype] in ("chip", "module")
    if not sensors or not heard:
        return
    first = sensors[0]
    circuit.report(
        "no-pull-up",
        f"{first.component_ref} pin {first.pin} (DQ) has no resistor up to its supply, so nothing on "
        f"{net.name} is heard. It takes one of about 4.7k, whatever the number of sensors on it.",
        refs=tuple(node.component_ref for node in sensors),
        pins=tuple(sensors),
        nets=(net,),
    )


def _feeds(circuit: _Circuit, net: Net) -> Literal["power", "ground", "pin"] | None:
    """What stands behind a net that gives an LED all it asks for, or None: a resistor, a
    transistor or anything else on a net of its own may be what limits it."""
    pins = 0
    fed_by_pins = True
    for node in circuit.real_nodes[net.id]:
        part, footprint = circuit.parts[node.component_ref], circuit.footprints[node.component_ref]
        if footprint is None or _COIN_CELL.search(part.value):
            return None
        if _is_led(part, footprint) or _hides_an_led(part, footprint):
            continue
        shape = {"module": _MODULE_PIN, "chip": _CHIP_PIN}.get(
            KIND_BY_ARCHETYPE[footprint.body.archetype]
        )
        name = next(pin_name_of(part, pin) for pin in footprint.pins if pin.number == node.pin)
        pins += 1
        fed_by_pins = fed_by_pins and shape is not None and bool(shape.match(_upper(name)))
    if net.net_class == "power":
        return "power"
    if net.net_class == "ground":
        return "ground"
    return "pin" if pins and fed_by_pins else None


def _check_no_connect(
    circuit: _Circuit, ref: str, footprint: Footprint, pins: tuple[_Pin, ...]
) -> None:
    """``nc-pin-connected``: a pin with nothing inside it, wired."""
    if footprint.body.archetype == "relay-box":
        return
    if {_upper(pin.name) for pin in pins} & _CONTACT:
        return
    for pin in pins:
        if _upper(pin.name) not in _NO_CONNECT:
            continue
        net = circuit.joined(ref, pin.number)
        if net is None:
            continue
        circuit.report(
            "nc-pin-connected",
            f"{ref} pin {pin.number} ({pin.name}) is on {net.name}, but the part has nothing "
            f"inside on that pin. Check whether the wire was meant for a pin beside it.",
            refs=(ref,),
            pins=(NetNode(ref, pin.number),),
            nets=(net,),
        )
