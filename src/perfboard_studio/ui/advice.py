"""What to do about a finding, in the window's language. Its own module, without Qt, because the
phone says it too."""

from __future__ import annotations

from .i18n import t


def advice(group: str, rule: str) -> str:
    """What to do about a finding, by the check it came from (``"drc"``, ``"lvs"`` or
    ``"erc"``) and its rule id, LVS kind or ERC code -- or ``""`` for one with no line.

    The finding's own sentence says what is wrong, in the engine's words, and stays as it
    is: it is what the MCP server and ``--headless`` print, and goldens compare it byte for
    byte. This is the window's second line under it, written for the person at the board:
    one step that makes the finding go away. Built at call time, like the rule titles, so
    it is said in the language the window was built in; ``tests/test_ui.py`` reads every
    rule, kind and code out of the engine and fails on one this table is silent about.
    """
    lines: dict[str, dict[str, str]] = {
        "drc": {
            "component-body-overlap": t(
                "Move one of the parts until their bodies no longer meet."),
            "component-off-board": t(
                "Move the part back onto the board, or make the board bigger under Properties."),
            "component-overhangs-edge": t(
                "Move or turn the part so its body stays over the board, or make sure the "
                "case has room for it."),
            "component-too-tall": t(
                "Lay the part down, choose a lower package, or use a taller case."),
            "conductor-crossing": t(
                "Redraw one of them, or make it an insulated wire so it can pass over the "
                "other."),
            "conductor-off-board": t(
                "Delete the copper past the edge and draw it again on the board."),
            "copper-at-covered-pin": t(
                "Lay the copper on the other face, where the pin's pad can be soldered."),
            "copper-under-body": t(
                "Lay the copper before fitting the part, or move it out from under the part."),
            "creepage-clearance": t(
                "Move the high-voltage copper at least one hole further from the other net."),
            "crossing-conductors": t(
                "Redraw one of them to go round the hole, or join the two nets if they are "
                "meant to be one."),
            "current-capacity": t(
                "Use a thicker wire, or put a wire under the solder; if the net's current was "
                "set too high, lower it."),
            "cut-track-conflict": t(
                "Move the part, or the cut, so that no pin lands where the strip is cut."),
            "duplicate-pin-hole": t(
                "Move one of the parts: a hole takes one pin."),
            "edge-connector-conflict": t(
                "Move the part off the edge finger, onto holes with pads."),
            "heat-proximity": t(
                "Move the part further from the hot one, or move the hot one to the edge."),
            "joint-under-body": t(
                "Move the part back to the component side, where its joints can be reached."),
            "jumper-under-body": t(
                "Fit the jumper before the part, or take it round the part."),
            "lead-bend-too-long": t(
                "Bend the leg across fewer holes, and use a wire for the rest of the way."),
            "mounting-hole-breaks-edge": t(
                "Move the hole in from the edge, or make the board bigger under Properties."),
            "mounting-hole-clearance": t(
                "Move the part or the wire out from under the screw head."),
            "mounting-hole-conflict": t(
                "Move the part so that no pin lands on the mounting hole."),
            "no-copper-on-face": t(
                "Lay it on the solder side, where the pads are."),
            "no-hole": t(
                "Move the part onto the breadboard's holes."),
            "not-on-breadboard": t(
                "Use a jumper wire on top instead: nothing is soldered on a breadboard."),
            "pad-lifting-risk": t(
                "Put a wire under the solder, or use a wire for the long stretch."),
            "pin-not-connected": t(
                "Wire the pin to its net, by hand or with Auto-wire."),
            "rail-without-bridge": t(
                "Bridge a finger to a hole of the board, or delete the solder on the fingers."),
            "solder-gap-needs-spine": t(
                "Put a wire under the solder across the gap, or use a wire."),
            "solder-trace-invalid-path": t(
                "Redraw the trace one hole at a time, with no diagonal step."),
            "solder-trace-proximity": t(
                "Leave an empty hole between the solder and the other net, or solder it with "
                "care and look for a bridge afterwards."),
            "solder-trace-too-long": t(
                "Use a wire for part of the run, or put a wire under the solder."),
            "superseded-footprint": t(
                "Choose the part again under Properties ▸ Change…, and draw its wires again if "
                "the finding says so."),
            "terminal-entry-blocked": t(
                "Turn the terminal, or move what stands in front of its wire entries."),
            "terminal-entry-faces-in": t(
                "Turn the terminal so that its wire entries face the edge of the board."),
            "under-module": t(
                "Fit this part before the module, or move it out from under it."),
            "usb-socket-blocked": t(
                "Turn the module so that its USB socket faces a board edge, or move the part "
                "in front of it."),
            "unknown-footprint": t(
                "Choose a package for the part under Properties ▸ Change…."),
            "wire-over-joint": t(
                "Use an insulated wire there, or take the bare wire round the joint."),
            "wire-too-thick-for-hole": t(
                "Use a thinner wire, or share the current between two wires."),
            "wrong-rail": t(
                "Move the pin to the rail its net belongs on."),
        },
        "lvs": {
            "open": t(
                "Join the pieces: draw the copper that is missing, or Redo Wiring on the net."),
            "short": t(
                "Find the copper that joins the two nets, and delete or move it."),
            "floating-conductor": t(
                "Delete the copper, or carry it on to the pin it was meant for."),
            "unplaced-component": t(
                "Place the part on the board from the Parts list."),
            "unknown-footprint": t(
                "Choose a package for the part under Properties ▸ Change…."),
            "unrouted-net": t(
                "Wire it, by hand or with Auto-wire."),
        },
        "erc": {
            "supply-unconnected": t(
                "Connect the power pin to its supply net on the sheet."),
            "supply-on-wrong-net": t(
                "Move the power pin to the right supply net."),
            "polarity-reversed": t(
                "Turn the part round on the sheet, or swap its two nets."),
            "pin-not-on-part": t(
                "Take the pin off the net, or choose the package that has it."),
            "no-power-entry": t(
                "Add the connector, battery or supply that brings power in."),
            "supply-pin-open": t(
                "Connect the other power pin as well."),
            "nc-pin-connected": t(
                "Take the “no connect” pin off its net."),
            "single-pin-net": t(
                "Connect the net to a second pin, or delete it."),
            "part-unconnected": t(
                "Wire the part into the circuit, or delete it."),
            "part-not-defined": t(
                "Add the part, or take its pins off the net."),
            "value-missing": t(
                "Give the part a value under Properties."),
            "led-no-resistor": t(
                "Put a resistor in line with the LED, on either leg: about 330 Ω on 5 V, 1k on "
                "12 V."),
            "coil-no-diode": t(
                "Put a 1N4007 across the coil, its banded end on the supply. Without it the transistor "
                "takes the kick each time it lets go. An ULN2003 has the diodes inside, with COM as their banded end."),
            "spi-held": t(
                "Take one of the two off this controller, or fit a card module whose maker says it can share the SPI wires."),
            "i2c-address-impossible": t(
                "Write the address your module has in its value, such as LCD1602 I2C 0x3F. A sketch that scans the "
                "I2C wires prints it."),
            "i2c-same-address": t(
                "Put the address pin of one of them on its supply, or change its address jumper."),
            "signal-too-high": t(
                "Run the part on 3.3 V if it can, or bring the signal down with 1k in its way and 2k "
                "from the controller's pin to ground."),
            "gate-too-low": t(
                "Take a logic-level MOSFET, such as an IRLZ44N, which has the same legs in the same order. "
                "For a MOSFET module, use a 5 V controller."),
            "stays-on": t(
                "Let the pin drive a small NPN, such as a BC547, that pulls the base or gate down, and bring that up "
                "to the supply with 10k. The load is then on while the pin is HIGH."),
            "only-pulls-down": t(
                "Put the load between the supply and that output. A transistor behind it needs a resistor of 10k from "
                "its base or gate to the supply."),
            "output-on-supply": t(
                "Take that wire off, and put what the output works for between the two. A timer's DIS has its resistor "
                "to the supply, and is not on it."),
            "wrong-display": t(
                "Take the other kind of the same display. Its common pins then go to ground for a common cathode, and "
                "to the supply for a common anode."),
            "leg-open": t(
                "Click a pin that is joined and then this leg, or let the two share the name of a net."),
            "regulator-legs": t(
                "Hold the part the way its data sheet draws it before you count its legs: an LM317, a 7905 and an LD1117 "
                "each have them in another order than a 7805."),
            "timer-legs": t(
                "In a timer that flashes, DIS goes between the two resistors on the way to the capacitor, and TRIG is "
                "joined to THR. In one that runs once, DIS is joined to the capacitor, and TRIG goes to the button."),
            "sensor-no-divider": t(
                "The sensor is one half of a voltage divider, and 10k is a good other half."),
            "crystal-no-capacitors": t(
                "Put 22 pF from each leg of the crystal to ground, as close to the chip as they go."),
            "regulator-no-capacitor": t(
                "Put it close to the regulator, its + on OUT. An electrolytic does it, and a larger one does no harm."),
            "too-many-servos": t(
                "Give the servos 5 V of their own that can bring 1 A for each two of them, and join its - to the "
                "ground of the controller."),
            "led-stays-dark": t(
                "Put fewer LEDs in one row and give each row its own resistor, or feed them from a higher supply."),
            "supply-too-high": t(
                "Take it off before you switch anything on. Give it a supply it is made for, or put a regulator or "
                "a converter between the two; a controller board often has a pin for more: VIN or RAW."),
            "supply-too-low": t(
                "Move it to the 5 V of the controller, or to a supply that gives what it asks for."),
            "supply-shorted": t(
                "Wire it between a pin and one of the two, and let a resistor hold the pin to the other. A knob has "
                "its two ends on the supply and the ground, and its middle one on the pin."),
            "transistor-reversed": t(
                "Swap those two wires. Hold the part the way its data sheet draws it before you count its legs: the "
                "order differs from one type to the next."),
            "transistor-wrong-kind": t(
                "Take the one of the other kind. An NPN or an N-MOSFET goes between the load and ground, a PNP or a "
                "P-MOSFET between the supply and the load."),
            "wires-not-crossed": t(
                "Swap the two data wires."),
            "supplies-joined": t(
                "Take one of the two off this net. What needs 3.3 V and what needs 5 V each get a net of their own."),
            "outputs-joined": t(
                "Give each a pin of its own. The program can put the two together."),
            "grounds-apart": t(
                "Join the - of every supply to the ground of the controller. A signal is a voltage against ground, so "
                "both ends need the same one; the + of each stays apart."),
            "pin-on-supply": t(
                "Take it off. A pin that has to stay high or low is set by the program, or held by a resistor of "
                "about 10k."),
            "too-high-for-pin": t(
                "Take that end to the 3.3 V of the controller. The knob or the switch works the same there."),
            "led-too-bright": t(
                "Take 330 ohms at 5 V, 220 at 3.3 V, 1k at 12 V."),
            "led-too-dim": t(
                "Take 330 ohms at 5 V, 220 at 3.3 V, 1k at 12 V."),
            "load-on-pin": t(
                "Let a transistor switch it, with a resistor before the transistor and a diode across the coil, "
                "or use a driver board. The pin then only says when."),
            "base-no-resistor": t(
                "Put about 1k between the pin and the base."),
            "pin-only-reads": t(
                "Move that wire to another pin. The ones that can only be read are good for sensors that drive "
                "their own wire."),
            "pin-floats": t(
                "Put about 10k from the pin to ground for a button that goes up to the supply, or wire the button to "
                "ground and use the pull-up inside the controller, on a pin that has one."),
            "pin-reads-no-volts": t(
                "Move that wire to an analog pin: A0 to A3 on a Nano, GP26 to GP28 on a Pico, 32 to 35 on an ESP32."),
            "pin-at-start": t(
                "Take another pin for this. The board looks at a few of its pins for an instant as it starts, and "
                "what is on them then decides what it does."),
            "pin-on-flash": t(
                "Leave these pins open, and move the wire to another one."),
            "i2c-too-high": t(
                "Run the part on 3.3 V if it can, or put a level converter in its two wires. Two resistors "
                "are no help here, since both ends talk on them."),
            "signal-too-high-for-part": t(
                "Bring each of these signals down: 1k in its way and 2k from the part's pin to ground, or a "
                "level shifter for several. A controller of 3.3 V needs neither."),
            "part-not-joined": t(
                "Join them to free pins of the controller. A Pro Mini's SDA and SCL are A4 and A5, on "
                "pads beside its rows of pins."),
            "no-pin-left": t(
                "Take something off it, or give some of them to a chip that adds pins: a PCF8574 or an "
                "MCP23017 for buttons and relays, a 74HC595 for LEDs, a PCA9685 for servos, an ADS1115 "
                "for voltages."),
            "pin-holds-it-off": t(
                "Its board leaves that pin to you. On the supply or on ground it is always on; on a "
                "controller's pin a program can put it to sleep."),
            "i2c-pins": t(
                "Move its SDA and SCL to those two pins. On others it needs a library that makes I2C "
                "in software."),
            "no-pull-up": t(
                "Put about 4.7k between the data wire and the sensor's supply."),
            "pin-roles-incomplete": t(
                "These pin roles don't match this package. Give every pin of this package "
                "a role, and only those pins, or put the part back on the package they were "
                "written for. Until then it is drawn as a plain numbered box; nothing else "
                "about the part changes."),
        },
    }
    return lines.get(group, {}).get(rule, "")


__all__ = ["advice"]
