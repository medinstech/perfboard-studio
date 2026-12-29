"""Running the board: a document as a circuit that is switched on.

A board that passes DRC and LVS is a faithful copy of a circuit. Whether the circuit DOES
anything -- whether the LED lights, how fast the 555 blinks, whether R3 burns -- was only ever
found out with the iron cold and the battery on. This module answers it first, from what the
document already knows: the parts, their values, their pins' names and how they are joined.

TWO WIRINGS, AND THE SECOND IS THE POINT. ``"circuit"`` runs the netlist, which is what any
schematic simulator does. ``"board"`` runs the COPPER: the nodes are the islands
``connectivity`` finds on the board as it is soldered in the document, so a pin nobody wired is
open, a bridge is a short, and a board whose rail is in two halves has one half dead. The same
circuit run both ways says what the unfinished wiring does, not only that it is unfinished.

WHAT IT WILL NOT DO IS PRETEND. A part with no model (``simparts``) is left out with its pins
open and is listed with the reason, every node it touches is marked ``uncertain``, and nothing
stands in for it. A microcontroller does what its program says: an ATmega328P given one runs it
(``simchip``), and any other has its pins left to the person, where a :class:`Drive` holds one
high, low or blinking. A supply whose voltage the document
never states is ``assumed``, and says so.

It is a host's job to say how long to run: ``advance`` takes a time to reach and a callable that
says whether to go on, because there is no clock here (CLAUDE.md, "The engine is pure"). Same
document, same settings, same steps, same answer.

Sits on ``connectivity`` and ``system`` for the wiring and on ``simparts`` for the parts;
``ui/simpanel.py`` is its consumer.
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from functools import cached_property, partial
from itertools import combinations, pairwise
from typing import Literal

from .atmega import ATmega328P
from .attiny import ATtiny85
from .catalog import catalog_part_of, catalog_part_placed_as
from .connectivity import FootprintLookup, extract_physical_nets
from .geometry import all_pin_holes
from .i2caddress import answering, could_answer
from .leadwiring import GIVERS, USB_5V
from .ledcolour import LedColour
from .model import (
    BodyArchetype,
    ComponentInstance,
    Footprint,
    Net,
    NetId,
    PerfDocument,
    SchematicPart,
    is_negative_rail,
    names_a_negative_rail,
    pin_name_of,
    supply_kind,
)
from .siglevel import RISES
from .simair import air_sensor
from .simboards import between
from .simbus import Backpack, ColourScreen, DotScreen, Lights, Oled, Timely, TwoWire
from .simcards import card_reader
from .simchip import (
    PIN_LIMIT,
    PULLUP_OHMS,
    ChipPins,
    ChipPort,
    ChipRun,
    Program,
    chip_pin,
    clock_pins,
    crystal_hz,
    pins_of,
    stand_in_amps,
    stand_in_pins,
)
from .simfeel import felt_part
from .simi2c import i2c_part
from .simknob import turned_or_lit
from .simlcd import LcdScreen
from .simmeter import bar_driver
from .simorient import orientation_sensor
from .simparts import (
    LED_FULL_AMPS,
    LED_LIT_AMPS,
    LED_LIT_SHORT,
    LED_MAX_AMPS,
    SPRING_BACK,
    Alarm,
    Bus,
    Control,
    PartModel,
    PartView,
    Reading,
    Spi,
    Strip,
    Talk,
    Unmodelled,
    cell_ohms,
    cell_volts,
    is_supply_name,
    led_volts,
    model_for,
    names_a_load,
    on_two_wires,
    onboard_regulator,
    plugged_in,
    quantity,
    supply_limits,
    volts_in,
)
from .simpixels import pixel_strip
from .simplayer import music_player
from .simports import more_pins
from .simpulse import heart_monitor, pulse_sensor
from .simradio import radio_module, radios_meet
from .simremote import remote_receiver
from .simscreens import spi_display
from .simsd import sd_module
from .simsensors import sensor_for
from .simserial import clocked_display
from .simsolver import Bjt, Capacitor, Element, Mosfet, Resistor, Solver, SolverError, Source
from .simtraffic import Called, ChipTap, Log, Said, Selected, SpiWhy, Transfer, Why, in_words
from .simuart import serial_module
from .simwire import talks_on_one_wire
from .system import board_document, board_ids, circuit_parts, every_component

#: Whose word is taken for what is joined to what.
type Wiring = Literal["circuit", "board"]

#: Every message a run can carry, as an English template with named fields. The window says
#: each in its own language by its code, and a test holds it to having a sentence for each.
MESSAGES: dict[str, str] = {
    # Why a part was left out.
    "unknown-part": "there is no model for this part",
    "unknown-footprint": "its footprint is not known",
    "no-value": "its value cannot be read",
    "pins-unnamed": "nothing says which pin is which",
    "crystal": "a crystal only matters to the chip it clocks",
    "module": "it runs a program or a protocol, so set its pins by hand",
    "no-program": "load the program it runs, or set its pins by hand",
    "plugged-in": "what plugs in here is not simulated, so set its pins by hand",
    "not-on-board": "it is not on the board yet",
    # What was assumed about one that was not.
    "led-infrared": "its light is infrared, which nobody sees",
    "led-colour": "no colour in its value, so it is taken as red",
    "ac-supply": "taken as a transformer's 50 Hz AC: the voltage is the effective one, and its peak is 1.41 times that",
    "load": "taken as something that draws the current you set, whatever the voltage is",
    "generic-diode": "not a type the simulation knows, so it is taken as an ordinary silicon diode",
    "generic-transistor": "not a type the simulation knows, so typical figures stand in for it",
    "starts-cleared": "starts from zero; a real one may wake up in any state",
    "light-sensor": "its resistance follows the light you set",
    "i2c-bytes": "the program's bytes reach it whole, so its SDA and SCL do not move on the scope",
    "address-not-possible": "the I2C address in its value is not one it can have, so it is taken to be where it is as sold",
    "distance-sensor": "it measures the distance you set",
    "humidity-sensor": "it answers as often as it is asked, with what you set; a real DHT11 wants a second between two readings and a DHT22 two",
    "wire-thermometer": "it measures the temperature you set, and says 85 degrees until it has been asked to measure, as a real one does",
    "fed-by-its-data-wire": "its supply pin is on ground, so it lives off its data wire, which is not simulated: give it its supply",
    "data-needs-pull-up": "{ref}'s data pin is held up by nothing, so nobody hears it: join it to its supply through about 4.7k",
    "encoder": "its contacts do not bounce here; a real one's do, so a program that counts every edge counts too many",
    "encoder-button-floats": "its SW pin has no pull-up here, as on many of these boards: use INPUT_PULLUP",
    "led-board-bare": "taken as LEDs with no resistors: some of these boards have them already, and theirs glow dimmer",
    "display-digits": "its colon is the point of its second digit, as most clock displays have it",
    "display-matrices": "its first chip is the one on the right, where DIN is; in each the first row is on top and the highest bit on the left",
    "display-matrix": "its first row is drawn on top with the highest bit on the left; some modules are mounted turned",
    "display-hears-nothing-clk-dio": "{ref}'s wires move and it understands nothing: look whether CLK and DIO are the wrong way round",
    "display-hears-nothing-din-cs-clk": "{ref}'s wires move and it understands nothing: look whether DIN, CS and CLK are each on the pin the program uses",
    "display-hears-nothing-spi": "{ref} is sent bytes and stays switched off: look whether its clock, data, D/C and CS are each on the pin the program uses",
    "display-other-chip": "{ref} is an SH1106 and the program writes to it as to an SSD1306, all its rows in one go: it wants the page address before each row, as U8g2 and Adafruit's SH110X library give it",
    "display-unlit": "{ref}'s picture is there and nobody sees it: its backlight pin is not high",
    "display-5110": "its bytes reach it whole, so its wires do not move on the scope. It is made for 3.3 V: a 5 V board wants a resistor in each of its five wires, or a level shifter. Some are lit by a LIGHT pin that is high and some by a low one, so here either does",
    "display-colour": "its bytes reach it whole, so its wires do not move on the scope. Some of these want red and blue the other way round, which the program sets",
    "pixels": "its colours reach it whole, so its DIN does not move on the scope",
    "usb-overload": "{ref}'s USB socket gives {amps:.0f} mA, and a computer's port is only sure of {limit:.0f} mA: feed what takes the most from a supply of its own",
    "stands-still": "it stands still however you tip it: its gyroscope reads nought",
    "clock-from-zero": "it starts stopped at 1 January 2000, as a new one does, and goes once a program sets it",
    "clock-no-crystal": "it has no crystal on X1 and X2, so its time stands still",
    "memory-empty": "it starts empty, every byte 255, and keeps what is written until the run is started anew",
    "wired-for-spi": "it is wired for SPI here, and only its I2C is simulated",
    "i2c-same-address": "{ref} and {pin} both answer at I2C address 0x{address:02X}, so a program hears neither right: change the address of one, or leave one out",
    "clock-now": "it goes from the time it is now, which spares you setting it: a new one starts at 1 January 2000. It says that it has lost its power until a program sets it",
    "clock-goes": "it goes from the first moment, from 1 January 2000, and says that it has lost its power until a program sets it",
    "no-interrupt-pin": "its interrupt pin does nothing here: a program has to ask it",
    "remote": "the keys are the little 21-key remote of the Arduino kits, which speaks NEC",
    "jfet-spread": "one JFET differs several times over from the next of its type: a middling one stands in here, and yours may want another resistor, or a trimmer, to do the same",
    "audio-taper": "its value says an audio taper: at half a turn its wiper is only 15% of the way along",
    "reverse-taper": "its value says a reverse audio taper: at half a turn its wiper is already 85% of the way along",
    "trimmer-assumed": "its value does not say how many ohms it has: 10 kΩ is assumed",
    "shifter-backwards": "{ref}'s low side gets {volts:.1f} V and its high side only {limit:.1f} V: its two supplies are the wrong way round",
    "only-raises": "{ref} only raises a voltage: {volts:.1f} V goes in, so {limit:.1f} V cannot come out",
    "charge-pump": "it gives a steady voltage here: the ripple its capacitors leave is not shown",
    "trimmed-output": "the slider sets its output here. A real one gives whatever its trimmer was left at, so set it with a meter before you join anything to it",
    "stepper": "the degrees are those of a motor with 200 steps to a turn, and its current is taken as set to 1 A on an A4988 and 1.5 A on a DRV8825",
    "steps-lost": "{ref} is sent steps while it is switched off: its RESET and SLEEP have to be high and its ENABLE low",
    "cell-cut-off": "{ref} has cut the cell off: it is below {limit:.1f} V, or more than {amps:.0f} A is taken from it",
    "spi-held": "{ref} is not heard: {pin} holds the MISO wire even when nobody asks it. Use one of the two, or a card module that lets go of that wire",
    "spi-not-on-port": "{ref} is only followed on the chip's own SPI pins: SCK on D13, MISO on D12, MOSI on D11, and a pin of its own for SDA",
    "card-reader": "the two cards are new MIFARE Classic 1K ones: every key is FF FF FF FF FF FF",
    "speaker-grounded": "SPK1 and SPK2 of {ref} both drive the speaker: neither may go to ground",
    "serial-not-crossed": "the TX of {ref} is on another TX: cross the two wires, TX to RX and RX to TX",
    "speaker-steady": "{ref} is silent: a speaker needs a sound, and it has a steady {volts:.1f} V on it, which only warms it",
    "speaker": "taken as 8 ohms: write another in its value, such as Speaker 4R",
    "music-player": "in place of a memory card: ten tracks of five seconds in every folder from 01 to 10, each one steady tone",
    "radio-partner": "another radio is taken to be there and to answer all it sends. Untick it in Controls to see what happens without one",
    "radio-together": "the radios of this design hear one another, near and with nothing lost",
    "radio-channel": "nobody hears {ref}: the radio that listens is on another channel. Give both the same one",
    "radio-speed": "nobody hears {ref}: the radio that listens is set to another data rate. Give both the same one",
    "radio-address": "nobody hears {ref}: the address it writes to is not one the other radio reads",
    "radio-size": "nobody hears {ref}: the other radio expects messages of another size. Give both the same payload size",
    "wake-not-low": "{ref} does not answer: its !WAKE pin has to be low while it is spoken to. Wire it to GND",
    "geared-stepper": "a 28BYJ-48 is taken to be in its socket, 4096 half steps to a turn of its shaft",
    "motors-elsewhere": "its motors and their supply are on its own screw terminals and are taken to be there: what is shown is which way it is told to turn them",
    "stepper-elsewhere": "its motor and that motor's supply are on its own screw terminal and are taken to be there. The degrees are those of a motor with 200 steps to a turn",
    "steps-while-off": "{ref} is sent steps while it is switched off: its EN has to be low",
    "display-driver": "its digits take turns 800 times a second; here each turn is longer, which nobody sees",
    "iset-open": "{ref} lights nothing: put a resistor from its ISET to V+, 10k for the usual LEDs",
    "iset-too-low": "{ref} gives each segment {amps:.0f} mA, and 40 is its most: the resistor from its ISET to V+ has to be 9.53k or more",
    "coils-out-of-order": "{ref} only shakes its motor: its coils are switched in the wrong order. With the Arduino Stepper library give the pins in the order IN1, IN3, IN2, IN4",
    "steps-too-fast": "{ref} is stepped faster than its motor can follow, so it stands still. A 28BYJ-48 takes about 15 turns a minute at most: slow it down",
    "gps": "it stands at one place and tells it every second in two kinds of sentence, GGA and RMC. A real one needs open sky and some minutes first",
    "bluetooth": "a phone is taken to be connected to it. What the program sends it is in the Serial tab, under its name, and you can write back there. AT commands are not answered",
    "far-radio": "another one is taken to be at the far end. What the program sends is in the Serial tab, under its name, and you can write back there. AT commands are not answered",
    "serial-speed": "{ref} makes nothing of what it is sent: it speaks {limit:.0f} baud. Set the same speed in the program",
    "servo-channels": "what its outputs do is told by its number for each: how far a servo there would be turned, or how much of the time it is on. The servos are plugged into its own headers and their current is not counted",
    "servos-unpowered": "{ref} has {volts:.1f} V on V+, which is what its servos run on: give it about 5 V",
    "sd-card": "the card in it is an empty one of 4 GB each time the simulation starts, and what the program writes to it is in the Memory Card tab. Its SPI wires do not move on the scope",
    "sd-needs-5v": "{ref} gets {volts:.1f} V, too little for the regulator that makes its card's 3.3 V: give it 5 V",
    "motor-asleep": "{ref} is told to turn its motor while it is asleep: its STBY pin has to be held high",
    "motor-supply-low": "{ref} gets {volts:.1f} V for its motor and needs at least {limit:.1f} V",
    "motor-on-its-terminal": "its motor is on its screw terminal, which has no pins here, so its state says which way it would turn",
    "load-cell": "it weighs what you set, on a 5 kg load cell that gives 1 mV for each volt of its supply. A program has to scale the number it reads, as with a real one",
    "capsule": "it hears a hum as loud as you set, and a clap when you press the button",
    "microphone": "it hears a steady hum, as loud as you set",
    "laser-distance": "it sees up to 1.2 m, as it is set to begin with, and says 8190 for anything further",
    "laser-far": "it sees up to 3.6 m, or 1.4 m set to short, and its GPIO pin is not simulated. Adafruit's library says the distance you set, and Pololu's makes 2 % less of it",
    "pulse-sensor": "put a finger on it under Controls, and set how fast the heart beats there. How much light comes back is usual, not measured: with the 6 mA most programs give its LEDs a finger is about 100000. Its INT pin is not simulated",
    "orientation": "turn it and tip it over under Controls. It counts as calibrated from the start, where a real one has to be moved about for a while first, and swapping its axes in the program does nothing here",
    "heart-monitor": "connect its electrodes under Controls, and set how fast the heart beats. The shape of a beat is a usual one, a millivolt high at the skin, with no noise and no muscle in it",
    "thermocouple-slow": "what you set is the hot end of its wires. It measures only between two questions and needs about 0.2 s for it: a program that asks more often is told the old value again",
    "thermocouple": "what you set is the hot end of its wires: the chip itself stays at 25 °C",
    "touch-pads": "touch one of its twelve pads under Controls; how far its numbers fall under a finger is usual, not measured",
    "gesture-none": "its gestures and its INT pin are not simulated: its colour, its light and how near something is are",
    "compass-flat": "it lies flat with no magnet and no iron near it, and at 0° its X points north",
    "motion-sensor": "its output is high for as long as you say something moves; a real one holds it for seconds or minutes, as its trimmer is set",
    "touch-sensor": "its output is high while you touch it, as it comes: its solder jumpers can make it stay or turn it round",
    "moisture-sensor": "it gives more the wetter you make it, up to about 0.7 V under its supply in water",
    "field-sensor": "it gives the voltage of the field you set",
    "current-sensor": "the current it measures is the one you set: what runs through its screw terminals is not on this board",
    "hall-switch": "its output only pulls low, while a magnet is near",
    "ambient-sensor": "it gives the voltage of the light you set: half is about 100 lux, all of it the sun",
    "reflective-sensor": "it sees as much of its own light as you set: little off black, much off white close by",
    "relay-board": "it pulls in when its input is LOW, as most do; what its screw terminals switch is not on this board",
    "mosfet-board": "it is on while its SIG is high, which also lights its LED; what its screw terminals switch is not on this board",
    "joystick": "each of its two knobs is set by itself",
    "signal-sensor": "nobody says which sensor it is, so its output is what you set, as a share of its supply",
    "signal-sensor-two": "nobody says which sensor it is, so A0 is what you set, as a share of its supply, and D0 goes high past half of it",
    "temperature-sensor": "it gives the voltage of the temperature you set",
    "thermistor": "its resistance follows the temperature you set",
    "solenoid": "its current is what its maker says. The maker does not give its inductance: that the current takes about 5 ms to come and go is a guess, and here it moves at once",
    "relay-contacts": "its contact pins have no names, so only the coil is simulated",
    "buzzer": "taken as a plain resistance",
    "fuse": "never blows in the simulation",
    "fan-5v": "taken as a 40 mm fan of 5 V: 0.10 A, and up to 0.30 A as it starts",
    "fan-12v": "taken as a 40 mm fan of 12 V: 0.07 A, and up to 0.09 A as it starts",
    "vibration-motor": "taken as a 10 mm coin motor: 60 mA at 3 V",
    "water-pump": "taken as a small pump that lies in the water: 120 mA at 3 V, and made for 6 V at most",
    "fan-starved": "{ref} gets {volts:.1f} V and stands still: it is made for {limit:.1f} V or more",
    "motor": "taken as a Mabuchi FA-130, a 3 V motor that takes 2.1 A held still",
    "servo": "taken as a small 9 g servo, 0 to 180 degrees for pulses of 0.54 to 2.4 ms",
    "chip-stand-in": "its own chip is not simulated: an Arduino's runs the same ready program in its place, on the same pins and at its voltage. Its speed and its radio are not shown",
    "tiny-own-clock": "it runs on its own 8 MHz, as Tools > Burn Bootloader sets it. A new ATtiny85 is set to 1 MHz until that is done",
    "chip-own-clock": "no crystal on its clock pins, so it runs on its own 8 MHz",
    # What goes wrong while it runs.
    "led-over-current": "{ref} carries {amps:.0f} mA; an LED is made for {limit:.0f} mA at most",
    "led-backwards": "{ref} has {volts:.1f} V across it backwards and has not lit: check which way round it is",
    "lcd-faint": "{ref} is too faint to read: its contrast pin has {volts:.1f} V on it, and wants less than {limit:.1f} V",
    "display-starved": "{ref} gets {volts:.1f} V and is too faint to read under about {limit:.1f} V",
    "led-reversed": "{ref} has {volts:.1f} V across it backwards; an LED takes about 5 V",
    "led-starved": "{ref} stays dark: it needs about {limit:.1f} V and gets {volts:.1f} V",
    "led-too-little": "{ref} stays dark: {pin} lets {amps:.2f} mA through, and an LED takes a few. Try a smaller resistor",
    "led-row-starved": "{pin} stay dark: one after the other they need about {limit:.1f} V and get {volts:.1f} V",
    "led-outshone": "{ref} stays dark: {pin} beside it lights at {volts:.1f} V and it needs about {limit:.1f} V. Give each its own resistor",
    "led-open": "{ref} cannot light: its pin {pin} is joined to nothing",
    "net-in-pieces": "{ref} is not joined to the rest of {pin} on the board: a wire is missing",
    "nets-joined": "Joined on the board, but not in the circuit: {pin}",
    "nets-not-wired": "Not wired on the board yet: {pin}",
    "leg-open": "{ref} does nothing: its pin {pin} is joined to nothing",
    "part-bypassed": "{ref} does nothing: its pins are all joined to each other",
    "button-one-side": "{ref} is always closed: its pins {pin} are one side of it inside. Use two in opposite corners",
    "over-current": "{ref} carries {amps:.0f} mA; it is rated for {limit:.0f} mA",
    "over-power": "{ref} turns {watts:.2f} W into heat; it is made for {limit:.2f} W",
    "capacitor-reversed": "{ref} is charged backwards, {volts:.1f} V the wrong way round",
    "capacitor-overvoltage": "{ref} has {volts:.1f} V on it and is rated for {limit:.0f} V",
    "breakdown": "{ref} has {volts:.0f} V across it and breaks down; it is rated for {limit:.0f} V",
    "gate-overvoltage": "{ref} has {volts:.0f} V on its gate; most take {limit:.0f} V",
    "gate-too-low": "{ref} gets only {volts:.1f} V on its SIG, and its MOSFET is made for 10: it may hardly turn its load on. Give it 5 V, or take a module with a logic-level MOSFET",
    "regulator-set-high": "{ref} is set for {output:.1f} V and gets only {volts:.1f} V: set it lower, or feed it {limit:.1f} V or more",
    "regulator-dropout": "{ref} gets {volts:.1f} V and needs {limit:.1f} V to hold its output",
    "regulator-backwards": "{ref} has the supply on its output and not on its input: check which way round it is",
    "diode-backwards": "{ref} lets no power through to {pin}: check which way round it is",
    "coil-diode-backwards": "{ref} is in backwards across {pin}: the current runs through it and past {pin}. Its band goes to the plus side",
    "zener-backwards": "{ref} is in backwards: it holds {volts:.1f} V, as any diode does, and not its own voltage. Its band goes to the plus side",
    "base-over-current": "{ref}'s base takes {amps:.0f} mA: it needs a resistor in front of it, or a larger one",
    "output-needs-pull-up": "{ref} pin {pin} only ever pulls its wire down, and nothing brings it up: join it to the supply through a resistor",
    "stays-on": "{ref} stays on: it switches {volts:.0f} V, and {pin} goes up to {limit:.1f} V only, which does not turn it off",
    "timer-never-empties": "{ref} pin {pin} is joined to nothing: it is what empties the capacitor, so the timer goes once and stops",
    "regulator-legs": "{ref} has the supply on its {pin} leg and none on its input: its legs may be in another order than you took them for",
    "rail-unfed": "{pin} is fed by nothing: no battery, connector or regulator is joined to it, so what is on it has no power",
    "supply-on-wrong-pin": "{ref} gets no power: the supply is on its pin {pin} instead of its supply pin",
    "ground-on-wrong-pin": "{ref} has no ground: the ground is on its pin {pin} instead of its ground pin",
    "control-on-load": "{ref} cannot switch: what it is to switch is on its {pin}, where the signal should go",
    "pnp-for-npn": "{ref} is a PNP transistor, and an NPN one is wanted here: its emitter is on the ground",
    "pmos-for-nmos": "{ref} is a P-channel MOSFET, and an N-channel one is wanted here: its source is on the ground",
    "control-on-ground": "{ref} never switches on: its {pin} is joined to the ground, and the signal goes to another of its legs",
    "transistor-backwards": "{ref} runs backwards and hardly amplifies: check that its collector and emitter are not swapped",
    "mosfet-backwards": "{ref} conducts while it is off, through the diode inside it: check that its drain and source are not swapped",
    "regulator-pushed": "{ref} makes {limit:.1f} V and has {volts:.1f} V on its output: another supply is joined there",
    "regulator-limit": "{ref} is at its current limit, {limit:.0f} mA",
    "over-voltage": "{ref} is supplied with {volts:.1f} V; it takes {limit:.1f} V at most",
    "supply-reversed": "{ref} is supplied backwards, {volts:.1f} V the wrong way round",
    "coil-undervoltage": "{ref}'s coil has {volts:.1f} V on it and does not pull in; it needs about {limit:.1f} V",
    "buzzer-steady": "{ref} is silent: a passive buzzer needs a tone, and it has a steady {volts:.1f} V on it",
    "pump-cap-missing": "{ref} gives nothing: it needs a capacitor from CAP+ to CAP-, about 10 uF with its + on CAP+",
    "pump-lv-grounded": "{ref} has its LV pin on ground with {volts:.1f} V on it, which can destroy it: leave LV open above {limit:.1f} V",
    "pot-end-open": "{ref} gives the same voltage however it is turned: its pin {pin} is joined to nothing",
    "power-pin-open": "{ref} cannot work: its pin {pin} is joined to nothing",
    "battery-backwards": "{ref} is in backwards: its + is on the ground",
    "battery-open": "{ref} gives nothing: its lead {pin} is joined to nothing",
    "lock-held": "{ref} has been held open for more than 10 seconds. A lock like this is made for 1 to 10 seconds at a time and gets hot after that: let it go as soon as the door is open",
    "coil-overvoltage": "{ref}'s coil has {volts:.1f} V on it; it is made for {limit:.1f} V at most",
    "supply-overload": "The supply {ref} gives {amps:.0f} mA: look for a short circuit",
    "pin-overload": "{ref} pin {pin} would have to give {amps:.0f} mA; most pins give {limit:.0f} mA",
    "floating-input": "{ref} pin {pin} is an input connected to nothing: a real one drifts",
    "input-needs-pull-down": "{ref} pin {pin} is held by nothing while the button is open, and a real one drifts: join it to ground through about 10k",
    "input-needs-pull-up": "{ref} pin {pin} is held by nothing while the button is open, and a real one drifts: join it to the supply through about 10k",
    "pin-overvoltage": "{ref} pin {pin} has {volts:.1f} V on it; it takes {limit:.1f} V at most",
    # What a program asked of its chip that the simulated one has not got.
    "chip-i2c": "{ref}'s program uses I2C: the bus works, but nothing on it answers",
    "chip-i2c-address": "{ref}'s program calls I2C address 0x{address:02X} and nobody answers: {pin} is at 0x{limit:02X}",
    "chip-i2c-pins": "{ref}'s program uses I2C and nobody answers: {pin}'s SDA and SCL are not on the two pins the program uses",
    "chip-i2c-nobody": "{ref}'s program calls I2C address 0x{address:02X} and nobody answers: no part on these wires can be there",
    "chip-i2c-channel": "{ref}'s program calls I2C address 0x{address:02X} and nobody answers: {pin} is there, but on channel {limit} of a multiplexer, which the program has not opened",
    "output-driven": "{ref}'s {pin} gives a signal, but the program drives that wire itself: two wires may have changed places, or two pin numbers in the program",
    "grounds-apart": "{ref} and {pin} cannot understand each other: their grounds are not joined",
    "i2c-crossed": "{ref}'s SDA and SCL are the wrong way round: swap the two wires",
    "i2c-wire-missing": "{ref} does not answer on I2C: its {pin} goes to no pin of the chip",
    "i2c-no-power": "{ref} does not answer on I2C: it has no power",
    "i2c-low-supply": "{ref} does not answer on I2C: its supply is too low for it",
    "i2c-converter-off": "{ref} does not answer on I2C: {pin}, which its wires go through, has no power",
    "i2c-held-off": "{ref} does not answer on I2C: its {pin} pin keeps it off",
    "spi-wire-missing": "{ref} hears nothing on SPI: its {pin} goes to no pin of the chip",
    "spi-wrong-pins": "{ref} hears nothing on SPI: the chip's SPI is on other pins ({pin})",
    "spi-no-power": "{ref} hears nothing on SPI: it has no power",
    "spi-low-supply": "{ref} hears nothing on SPI: its supply is too low for it",
    "spi-held-off": "{ref} hears nothing on SPI: its {pin} pin keeps it off",
    "spi-never-selected": "{ref} hears nothing on SPI: the program never pulls its {pin} low",
    "chip-spi-slave": "{ref}'s program waits to be spoken to over SPI: only the other end of SPI is simulated",
    "chip-timer-clock-pin": "{ref}'s program counts pulses on a timer's clock pin, which is not simulated",
    "chip-timer-fast-clock": "{ref}'s program runs a timer from the chip's 64 MHz clock, which is not simulated: it counts slower here",
    "chip-usi-timer": "{ref}'s program has a timer clock the USI, which is not simulated",
    "chip-timer-sync": "{ref}'s program holds its timers' prescaler, which is not simulated",
    "chip-timer-crystal": "{ref}'s program runs a timer from its own crystal, which is not simulated",
    "chip-comparator": "{ref}'s program uses the analog comparator, which is not simulated",
    "chip-adc-trigger": "{ref}'s program has the analog input started by a timer or a pin, which is not simulated",
    "chip-adc-reference": "{ref}'s program chose an analog reference the chip does not have",
    "chip-serial-synchronous": "{ref}'s program uses its serial port as SPI, which is not simulated",
    "chip-eeprom-interrupt": "{ref}'s program waits for an EEPROM interrupt, which is not simulated",
    "chip-flash-writing": "{ref}'s program writes to its own flash, which is not simulated",
    # Why a program stopped.
    "program-blank": "{ref}'s program ran past its own end into empty flash, and stopped",
    "program-instruction": "{ref}'s program reached an instruction the chip does not have, and stopped",
    "program-other-chip": "{ref}'s program was built for a bigger chip: build it for an ATtiny85",
    "program-register": "{ref}'s program reached a processor register by its address, which is not simulated, and stopped",
    "program-writes-flash": "{ref}'s program writes to its own flash, which is not simulated, and stopped",
    # About the run.
    "no-supply": "Nothing powers this circuit: no battery, power connector or supply net was found",
    "no-ground": "There is no ground net, so voltages are measured from the supply's minus",
    "lost": "The simulation could not follow the circuit past this moment",
}

#: Which of a warning's numbers are amps, and so are said in milliamps.
_MILLI = ("amps",)
_MILLI_LIMITS = frozenset({
    "led-over-current", "over-current", "regulator-limit", "pin-overload", "usb-overload",
})


#: How long a program may leave a part on its I2C wires uncalled while it calls an address nobody
#: is at, in seconds.
_CALLS_ON = 0.5
#: How many bytes on SPI that nobody heard are a program after somebody: a card is sent ten to wake it.
_FOR_NOBODY = 20
#: What of ``simtraffic.Why`` the wiring is at fault for, and the finding that says it.
_AT_FAULT: Mapping[Why, str] = {
    "wires-swapped": "i2c-crossed", "wire-missing": "i2c-wire-missing", "no-power": "i2c-no-power",
    "low-supply": "i2c-low-supply", "converter-off": "i2c-converter-off", "held-off": "i2c-held-off"}


class _OnSpi:
    """What becomes of a part on the SPI of one chip."""

    __slots__ = ("at", "count", "edges", "pin", "select", "talk", "times", "why", "wires")

    def __init__(self, wires: Mapping[str, int], talk: Talk | None = None) -> None:
        #: Its nodes, by what they are to it.
        self.wires = wires
        self.talk = talk
        self.times = self.count = self.edges = 0
        #: The chip's pin that selects it, and what the wiring alone says against it.
        self.select: int | None = None
        self.why: SpiWhy = ""
        self.pin = self.at = ""


def _time_of(chip: ATmega328P) -> float:
    return chip.seconds(chip.cycle)


def _never() -> bool:
    return False


def message_fields(finding: SimFinding) -> dict[str, object]:
    """A finding's numbers as its template wants them, for :data:`MESSAGES` or a translation."""
    fields: dict[str, object] = {"ref": finding.ref, "pin": finding.pin}
    for name, number in finding.numbers.items():
        milli = name in _MILLI or (name == "limit" and finding.code in _MILLI_LIMITS)
        fields[name] = number * 1000 if milli else number
        if finding.code in ("chip-i2c-address", "chip-i2c-nobody", "chip-i2c-channel", "i2c-same-address"):
            fields[name] = int(number)
    return fields


@dataclass(frozen=True, slots=True)
class SimFinding:
    """One thing a run found wrong, the first time it did."""

    code: str
    ref: str = ""
    pin: str = ""
    numbers: dict[str, float] = field(default_factory=dict)
    #: When, in simulated seconds.
    at: float = 0.0

    @property
    def message(self) -> str:
        return MESSAGES[self.code].format(**message_fields(self))


@dataclass(slots=True)
class Supply:
    """Where the circuit's power comes in."""

    #: Stable across a rebuild: the part it is, or the net it is put on.
    id: str
    #: The part's reference, or the net's name where no part brings it in.
    label: str
    volts: float
    #: Whether the document says the voltage, or it was assumed.
    assumed: bool
    plus: int
    minus: int
    ohms: float = 0.1
    on: bool = True
    #: Giving more than this it is feeding a short.
    most: float = 3.0
    #: How often it swings, for AC: ``volts`` is then its effective voltage. 0 is DC.
    hz: float = 0.0

    @property
    def peak(self) -> float:
        """As far from nothing as it gets."""
        return abs(self.volts) * (math.sqrt(2) if self.hz else 1.0)

    @property
    def wave(self) -> float | Callable[[float], float]:
        """Its voltage, or for AC what it is at each moment."""
        if not self.hz:
            return self.volts
        peak, turn = self.peak, 2 * math.pi * self.hz
        return lambda t: peak * math.sin(turn * t)


#: ``pullup`` is an input with its weak pull-up on, which is how a button is usually read.
type DriveKind = Literal["open", "low", "high", "pullup", "square", "sine"]
DRIVE_KINDS: tuple[DriveKind, ...] = ("open", "low", "high", "pullup", "square", "sine")


@dataclass(frozen=True, slots=True)
class Drive:
    """What a pin is made to do by hand. ``volts`` is a square wave's top or a sine's peak."""

    kind: DriveKind = "open"
    volts: float = 5.0
    hz: float = 1.0


#: What a guitar gives, near enough: the A above middle C at 200 mV.
GUITAR = Drive("sine", 0.2, 440.0)

#: How much further off a step may be while a circuit is only listened to.
_LOOSE = 16.0


@dataclass(frozen=True, slots=True)
class DrivePin:
    """A pin whose signal comes from outside the simulation, and may be set by hand."""

    id: str
    ref: str
    pin: str
    name: str
    node: int
    #: The voltage its high is, by default.
    volts: float
    #: Whether it is an audio jack's, which gets a guitar's note, ``GUITAR``, and nothing else.
    audio: bool = False


@dataclass(frozen=True, slots=True)
class Node:
    """One electrical node of the run."""

    index: int
    name: str
    #: The net it is, or the first of several it shorts together; None for one with no net.
    net_id: NetId | None
    pins: tuple[tuple[str, str], ...]
    #: A part with no model is on it, so what it really does there is not known.
    uncertain: bool
    #: The rail or ground of the circuit, rather than one of its signals.
    supply: bool


@dataclass(frozen=True, slots=True)
class Skipped:
    """A part left out of the run, and why (a code of :data:`MESSAGES`)."""

    ref: str
    value: str
    reason: str


@dataclass(frozen=True, slots=True)
class Lamp:
    """An LED, and how brightly it glows: 1 at twenty milliamps, averaged over the last
    stretch of time ``advance`` covered."""

    ref: str
    which: str
    colour: LedColour | None
    level: float


@dataclass(frozen=True, slots=True)
class Programmable:
    """A part that can run a program, whether or not one is loaded."""

    ref: str
    value: str
    #: The clock its program has to be built for.
    hz: int
    pins: ChipPins


@dataclass(frozen=True, slots=True)
class _Seat:
    """A chip's place in the circuit: where its supply, its ground and its pins are."""

    ref: str
    pins: ChipPins
    nodes: dict[str, int]
    supply: int
    ground: int
    footprint: Footprint | None = None
    hz: int = 16_000_000
    #: What the board draws by itself, in ohms across its supply.
    idles: float = 250.0


#: What a board made for an Uno is called in the list: it is not a part of the document.
UNO = "Arduino Uno"

type _Part = ComponentInstance | SchematicPart
type _PinKey = tuple[str, str]

#: Modules the Library keeps among its connectors, since a cable goes to them, and which have no
#: model. An FTDI adapter is not here: it feeds the board.
_MODULES_ON_A_CABLE = frozenset({
    "adafruit-max98357", "adafruit-rfm9x-lora",
})

#: Packages that only pass wires through. Whether one is also where power comes in is asked of
#: its pins.
_CONNECTORS: frozenset[BodyArchetype] = frozenset(
    {
        "pin-header", "pin-socket", "pin-header-ra", "pin-socket-ra", "screw-terminal",
        "screw-terminal-vertical", "box-header", "wire-to-board", "flying-leads",
    }
)
#: The pins a controller board takes its own supply at, whatever its size.
_WAYS_IN = frozenset({"VIN", "VBUS", "VSYS"})
_MINUS = frozenset({"-", "NEG", "MINUS", "IN-", "VIN-", "V-", "SLEEVE"})
#: A supply is this stiff unless it is a battery, which is not.
_SUPPLY_OHMS = 0.1
#: What a connector on the AC legs of a bridge is taken as, where nothing says: a small 12 V
#: transformer on a 50 Hz mains, with about an ohm in its windings.
_AC_VOLTS, _AC_HZ, _AC_OHMS = 12.0, 50.0, 1.0
#: What the value of a transformer's plug says. Above ``_AC_MOST`` it is the mains, which no board
#: here is tried on.
_SAYS_AC = re.compile(r"(?<![A-Z])V?AC(?![A-Z])|TRANSFORMER|TRAFO")
_AC_MOST = 60.0
#: A supply giving more than this is feeding a short, a battery apart (``cell_ohms``).
_SHORT_AMPS = 3.0
#: What was wrong only until somebody turned a knob or a supply, and is taken back then: nothing
#: was harmed by it.
_PASSING = ("lcd-faint", "regulator-set-high", "regulator-dropout", "motor-supply-low")
#: How long the capacitors on a regulator's output may take to run down, in seconds.
_EMPTIES_IN = 2.0
#: Where a regulator cannot make what it is for or set for.
_DROPS_OUT = ("regulator-set-high", "regulator-dropout")
#: How long a motor may take to get going, in seconds, before what it takes is too much.
_STARTS_IN = 0.3
#: What a computer's port has to give, USB 2.0, and what the fuse on an Arduino lets by.
_USB_AMPS = 0.5
#: What is across the supply of a chip or a module, on its own board or beside it.
_BYPASS_FARADS = 1e-6
#: A microcontroller's pin: about 25 ohms, and 40 mA is where most of them are damaged.
_DRIVE_OHMS = 25.0
_DRIVE_LIMIT = 0.04
_PULLUP_OHMS = 35e3
#: Boards whose pins are 3.3 V whatever feeds them.
_THREE_VOLT = re.compile(r"ESP|PICO|RP2040|XIAO|NODEMCU|WEMOS|D1MINI|STM32|NRF|BLUEPILL")


class _Joins:
    """Which pins are one node: a union-find over (reference, pin)."""

    def __init__(self) -> None:
        self._parent: dict[_PinKey, _PinKey] = {}

    def find(self, x: _PinKey) -> _PinKey:
        parent = self._parent.setdefault(x, x)
        while parent != x:
            x, parent = parent, self._parent[parent]
        return x

    def __contains__(self, x: _PinKey) -> bool:
        return x in self._parent

    def join(self, a: _PinKey, b: _PinKey) -> None:
        ra, rb = sorted((self.find(a), self.find(b)))
        self._parent[rb] = ra


def _is_rail(name: str) -> bool:
    """Whether a pin of this name is a supply or a ground rather than a signal."""
    return supply_kind(name) is not None or is_supply_name(name)


def _names(part: _Part, footprint: Footprint) -> dict[str, str]:
    names = {pin.number: (pin_name_of(part, pin) or "").strip().upper() for pin in footprint.pins}
    if footprint.body.archetype == "tactile-switch" and len(names) == 4 and not any(names.values()):
        # A push button nobody named is joined along its columns, as the sheet draws it.
        columns = [pin.d_col for pin in footprint.pins]
        if columns.count(min(columns)) == columns.count(max(columns)) == 2:
            for pin in footprint.pins:
                names[pin.number] = "A" if pin.d_col == min(columns) else "B"
    return names


def _bond(
    joins: _Joins, ref: str, footprint: Footprint, names: dict[str, str]
) -> Iterator[tuple[_PinKey, _PinKey]]:
    """Join the pins a part joins inside itself: a tactile switch's two legs a side, and every
    ground and every supply pin of one name, and both resets of a module. Says which."""
    switch = footprint.body.archetype == "tactile-switch"
    module = footprint.body.archetype == "module-board"
    first: dict[str, str] = {}
    for number, name in names.items():
        same = switch or _is_rail(name) or (module and name in ("RESET", "RST"))
        if not name or not same:
            continue
        if name in first:
            joins.join((ref, first[name]), (ref, number))
            yield (ref, first[name]), (ref, number)
        else:
            first[name] = number


#: Pins that take next to nothing: of two of a part's pins on one net, the other is where the
#: current goes.
_LISTENS = re.compile(r"\d*(IN|TRIG|THR|RES|RST|EN|CTRL|CV|SENSE|ADJ|G|B|D\d|A\d)")


#: The kinds of part a microcontroller's pin turns on, by themselves or on the way to one.
_TURNED_ON = frozenset({
    "resistor", "led", "diode", "transistor", "mosfet", "relay", "solenoid", "buzzer", "motor", "servo",
    "driver", "optocoupler",
})


#: What may only be waiting: a program to start, or a voltage to come up.
_SLOW_TO_TELL = frozenset({
    "led-backwards", "led-starved", "led-too-little", "led-row-starved", "led-outshone", "coil-undervoltage",
    "fan-starved",
})

#: How long a door lock's coil may be held, in seconds: its maker says 1 to 10 at a time.
_LOCK_HELD = 10.0

#: The kinds of part that do nothing with one of their two legs in the air.
_TWO_LEGS = frozenset({
    "led", "resistor", "capacitor", "inductor", "diode", "zener", "buzzer", "light-sensor",
    "thermistor", "motor", "solenoid",
})

#: What an LED with a supply on it carries at least: less is a switch or a transistor that is
#: off and leaks.
_LED_FED_AMPS = 2e-6

#: And those that do nothing with one of three there.
_THREE_LEGS = frozenset({"transistor", "mosfet", "jfet"})

#: How long a program drives a wire before it is no way of asking: a one-wire sensor is asked by
#: a pull of 18 ms at most.
_DRIVEN_FOR = 0.05

#: The kinds of part a supply is brought through on its way to what it feeds.
_PASSES_SUPPLY = frozenset({"switch", "diode", "bridge", "fuse", "regulator", "transistor", "mosfet"})


#: The findings that others come of.
_CAUSES = frozenset({
    "coil-diode-backwards", "base-over-current", "supply-on-wrong-pin", "ground-on-wrong-pin", "control-on-load",
    "control-on-ground", "pnp-for-npn", "pmos-for-nmos"})

#: What a current goes through from one end to the other.
_PASSED_THROUGH = frozenset({
    "resistor", "potentiometer", "light-sensor", "thermistor", "inductor", "fuse", "switch",
    "diode", "zener", "led", "buzzer", "relay", "solenoid", "motor",
})


def _ends_at(model: PartModel, node: int) -> tuple[int, ...]:
    """The two ends of a part, or in a block of several switches, which are joined to one another
    nowhere, of the one that is on ``node``. Of a changeover switch it is the way it starts on, and
    of one with several poles that of the pole ``node`` is on."""
    first = model.elements[0].nodes
    if len(model.controls) > 1 and model.controls[0].kind == "contact":
        return next((element.nodes for element in model.elements if node in element.nodes), first)
    if model.kind == "switch" and len(model.elements) > 2:
        return next((pole.nodes for pole in model.elements[::2] if node in pole.nodes), first)
    return first


def _carries(name: str) -> int:
    """Which of a part's pins on one net to take its current for: the lowest."""
    if _is_rail(name):
        return 0
    if "OUT" in name:
        return 1
    return 3 if _LISTENS.match(name) else 2


def _all_of(each: Sequence[Callable[[float, bool], None]]) -> Callable[[float, bool], None]:
    if len(each) == 1:
        return each[0]

    def pulse(seconds: float, high: bool) -> None:
        for one in each:
            one(seconds, high)

    return pulse


def _wire(doc: PerfDocument, lookup: FootprintLookup, wiring: Wiring, joins: _Joins) -> None:
    if wiring == "circuit":
        for net in doc.nets:
            for node in net.nodes[1:]:
                first = net.nodes[0]
                joins.join((first.component_ref, first.pin), (node.component_ref, node.pin))
        return
    for board in board_ids(doc):
        for island in extract_physical_nets(board_document(doc, board), lookup):
            for pin in island.pins[1:]:
                first_pin = island.pins[0]
                joins.join((first_pin.component_ref, first_pin.pin), (pin.component_ref, pin.pin))
    refs = {component.id: component.ref for component in every_component(doc)}
    for cable in doc.cables:
        a, b = refs.get(cable.a.connector), refs.get(cable.b.connector)
        if a is not None and b is not None:
            for wire in cable.wires:
                joins.join((a, wire.a_pin), (b, wire.b_pin))


class Simulation:
    """A circuit, switched on at time zero with every capacitor empty.

    Built once for a document and a wiring; ``advance`` runs it on. What a person sets --
    a supply's voltage, a button, a pin -- is set on it while it runs, as it would be on the
    bench, and ``settings``/``restore`` carry all of that over to the next one built.
    """

    def __init__(
        self,
        doc: PerfDocument,
        lookup: FootprintLookup,
        *,
        wiring: Wiring = "circuit",
        window: float = 10.0,
        programs: Mapping[str, Program] | None = None,
        starts: datetime | None = None,
    ) -> None:
        """``window`` is how many seconds a picture of the run covers: it decides the longest
        step, and how far back ``trace`` reaches. ``programs`` is what runs in the
        microcontrollers, by reference; see ``programmable`` for which can take one. ``starts``
        is the time a DS3231 goes from, and without it that is the first of January 2000: whoever
        runs this knows what time it is, and this does not."""
        self._starts = starts
        self.wiring = wiring
        self.window = window
        self.skipped: list[Skipped] = []
        #: (reference, code) of what was assumed about parts that are in the run.
        self.notes: list[tuple[str, str]] = []
        self.findings: list[SimFinding] = []
        #: When a control or a supply was last turned.
        self._turned_at = 0.0
        self.models: dict[str, PartModel] = {}
        self.supplies: list[Supply] = []
        self.controls: list[Control] = []
        self.drive_pins: list[DrivePin] = []
        #: The parts that can run a program, and the ones that do.
        self.programmable: list[Programmable] = []
        #: The boards whose own chip is not simulated and which can run a ready program on another
        #: in its place (``standin``). Their pins are the program's to say.
        self.stand_ins: list[Programmable] = []
        self.chips: dict[str, ChipRun] = {}
        #: Set when the solver gave up; nothing advances after it.
        self.lost = False

        self._doc = doc
        self._lookup = lookup
        #: Set by whoever will ask for ``pin_amps``, which nobody pays for otherwise.
        self.watch_currents = False
        self._log: Log | None = None
        #: When a chip's calls are next looked at, and since when (chip, address called, part not
        #: called) has been so.
        self._look_again: dict[str, float] = {}
        self._look_at_spi: dict[str, float] = {}
        #: The parts on each chip's SPI, by the chip's reference and by theirs.
        self._on_spi: dict[str, dict[str, _OnSpi]] = {}
        self._uncalled: dict[tuple[str, int, str], float] = {}
        #: Pins one part joins inside itself, and (reference, node) -> the pin that stands for
        #: all of that part's pins on the node.
        self.bonds: list[tuple[_PinKey, _PinKey]] = []
        self._leads: dict[tuple[str, int], str] = {}
        #: What went into each part at each of its elements' nodes, in ampere-seconds.
        self._drawn: dict[str, list[float]] = {}
        #: The same of each supply and each pin set by hand, by its id.
        self._given: dict[str, list[float]] = {}
        self._drawn_for = 0.0

        self._drives: dict[str, Drive] = {}
        self._drive_sources: dict[str, Source] = {}
        #: The longest step each pin playing a wave of somebody's own allows.
        self._played: dict[str, float] = {}
        self._supply_sources: dict[str, Source] = {}
        self._raised: set[tuple[str, str, str]] = set()
        #: Alarm -> when it was last on, and for how long without a break.
        self._alarm_since: dict[tuple[str, str], tuple[float, float]] = {}
        self._programs = dict(programs or {})
        self._seats: list[_Seat] = []
        #: The chips with no program: ref, supply, ground, and the volts each is made for. They
        #: are not simulated, but what is put on their supply is known all the same.
        self._idle_chips: list[tuple[str, int, int, float]] = []
        #: The other parts with no model: ref, ground, and each supply pin's node and its limit.
        self._idle_parts: list[tuple[str, int, list[tuple[int, float]]]] = []
        #: The diodes a part's supply comes through, where they are the right way round: ref,
        #: cathode, anode, and the ref, the supply pin's node and the ground of what they feed.
        self._feeding_diodes: list[tuple[str, int, int, str, int, int]] = []
        #: The transistors, by ref: the lead on the supply's or the load's side, and the nodes of the base
        #: or gate and of the far ends of the resistors there.
        self._switched_by: dict[str, tuple[int, set[int]]] = {}
        #: The diodes right across a coil or a motor: ref, the diode's own element, and the coil's ref.
        self._coil_diodes: list[tuple[str, Element, str]] = []
        #: The Zeners with no other Zener beside them, as two that clamp both ways have.
        self._lone_zeners: list[tuple[str, Element]] = []
        #: The nodes a supply reaches with nothing but a switch, a diode or the like between.
        self._fed: set[int] = set()
        #: The transistors that are a P where an N belongs.
        self._other_kind: set[str] = set()
        self._chip_amps: dict[tuple[str, int], float] = {}
        self._chip_gaps: dict[str, int] = {}
        self._elements: list[Element] = []
        self._build(doc, lookup)
        self._find_pieces()
        self._start()

    # -- building ----------------------------------------------------------

    def _build(self, doc: PerfDocument, lookup: FootprintLookup) -> None:
        on_board = {component.ref for component in every_component(doc)}
        parts: list[tuple[_Part, Footprint, dict[str, str]]] = []
        for part in circuit_parts(doc):
            footprint = lookup(part.footprint_id)
            if self.wiring == "board" and part.ref not in on_board:
                self.skipped.append(Skipped(part.ref, part.value, "not-on-board"))
            elif footprint is None:
                self.skipped.append(Skipped(part.ref, part.value, "unknown-footprint"))
            else:
                parts.append((part, footprint, _names(part, footprint)))

        self._net_of = {
            (node.component_ref, node.pin): net for net in doc.nets for node in net.nodes
        }
        joins = _Joins()
        _wire(doc, lookup, self.wiring, joins)
        one_sided = {
            part.ref: pins for part, footprint, names in parts
            if footprint.body.archetype == "tactile-switch"
            and (pins := self._used_as_one_side(joins, part.ref, names))
        }
        for part, footprint, names in parts:
            self.bonds += _bond(joins, part.ref, footprint, names)

        members: dict[_PinKey, list[_PinKey]] = {}
        for part, footprint, _ in parts:
            for pin in footprint.pins:
                key = (part.ref, pin.number)
                members.setdefault(joins.find(key), []).append(key)
        self._members = members
        self._led_rows: list[tuple[tuple[str, ...], int, int, float, Element]] = []
        self._led_pairs: list[tuple[str, str, float, Element, Element]] = []
        self._have_lit: set[str] = set()
        #: An LED between a supply and its ground with a resistor: that resistor's reference,
        #: and the two rails.
        self._led_resistors: dict[str, tuple[str, int, int]] = {}
        ground = self._find_ground(parts)
        numbers: dict[_PinKey, int] = {}
        if ground is not None:
            numbers[ground] = 0
        for root in members:
            numbers.setdefault(root, len(numbers) + (0 if ground is not None else 1))
        self._node_of = {pin: numbers[root] for root, pins in members.items() for pin in pins}
        self._pins_at = {numbers[root]: pins for root, pins in members.items()}
        self._pin_names = {
            (part.ref, number): name.upper()
            for part, _, names in parts for number, name in names.items()
        }
        for part, _, names in parts:
            for number in sorted(names, key=lambda n: (_carries(names[n]), n)):
                self._leads.setdefault((part.ref, self._node_of[(part.ref, number)]), number)
        self._count = max(numbers.values(), default=0) + 1
        has_pins = len(members)
        self._grounded = ground is not None or not has_pins
        lone = frozenset(numbers[root] for root, pins in members.items() if len(pins) == 1)

        connectors: list[tuple[_Part, Footprint, dict[str, str]]] = []
        uncertain: set[int] = set()
        loose_legs: list[tuple[str, str, list[tuple[str, int]]]] = []
        self._find_chips(parts)
        seated = {seat.ref for seat in self._seats}
        can = {entry.ref for entry in self.programmable}
        for part, footprint, names in parts:
            if part.ref in seated:
                continue
            nodes = {number: self._node_of[(part.ref, number)] for number in names}
            made = self._model(part, footprint, names, nodes, lone)
            if isinstance(made, Unmodelled) and part.ref in can:
                made = Unmodelled("no-program")
            if isinstance(made, PartModel):
                self.models[part.ref] = made
                self._elements += made.elements
                self.controls += made.controls
                self.notes += ((part.ref, code) for code in made.notes)
                # One leg in the circuit and one in the air. Both in the air is a part not
                # drawn in yet, and a display with a segment left out has more than two.
                loose = [number for number, node in nodes.items() if node in lone]
                code = "led-open" if made.kind == "led" else "leg-open"
                legs = 2 if made.kind in _TWO_LEGS else 3 if made.kind in _THREE_LEGS else 0
                own = {number for number, _ in made.inputs}
                loose = [number for number in loose if number not in own]
                if len(nodes) == legs and len(loose) in (1, 2):
                    ends = [(number, nodes[number]) for number in loose]
                    loose_legs.append((code, part.ref, ends))
                for _, _, junction in made.lamps if made.bar else ():
                    ends = [(number, node) for number, node in nodes.items()
                            if node in junction.nodes and number in loose]
                    if len(ends) == 1:
                        loose_legs.append((code, part.ref, ends))
                # A resistor of 0 ohms is a jumper, and joins what is joined already.
                jumper = made.kind == "resistor" and quantity(part.value, "ohms") == 0
                if len(nodes) > 1 and len(set(nodes.values())) == 1 and not jumper:
                    self._raise("part-bypassed", part.ref)
                elif part.ref in one_sided:
                    self._raise("button-one-side", part.ref, pin=one_sided[part.ref])
            elif made is None:
                connectors.append((part, footprint, names))
            else:
                self.skipped.append(Skipped(part.ref, part.value, made.reason))
                if part.ref not in can:
                    self._watch_supply(part, names, nodes)
                # A crystal between two clock pins changes nothing anybody would read there.
                for number, node in nodes.items():
                    if made.reason != "crystal" and not _is_rail(names[number]):
                        uncertain.add(node)

        radios_meet(tuple(self.models.items()), self.controls, self.notes)
        self._find_uno(connectors)
        # What may be a motor feeds the board only where nothing else does.
        connectors.sort(key=lambda entry: names_a_load(entry[0].value))
        self._find_supplies(connectors, parts)
        feeding = {supply.label for supply in self.supplies}
        known = {0, *(node for s in self.supplies for node in (s.plus, s.minus))}
        # A stepper's driver is modelled with the motor on it, so its plug leaves nothing out.
        turned = {node for m in self.models.values() if "stepper" in m.notes for node in m.drives}
        for part, _, names in connectors:
            if {self._node_of[(part.ref, number)] for number in names} <= turned:
                continue
            if names_a_load(part.value) and part.ref not in feeding:
                self.skipped.append(Skipped(part.ref, part.value, "plugged-in"))
                uncertain |= {self._node_of[(part.ref, number)] for number in names} - known
        if not self.supplies:
            self._raise("no-supply")
        elif not self._grounded:
            self._raise("no-ground")
        # A pin alone on a rail is on the rail: a +5V drawn at one resistor is the supply.
        self._find_open_inputs(known)
        self._find_open_supplies(connectors, known)
        self._find_unlifted(known)
        self._find_kept_full(known)
        self._find_open_ends(known)
        self._find_led_rows(known)
        for code, ref, ends in loose_legs:
            open_ends = [number for number, node in ends if node not in known]
            if len(open_ends) == 1:
                self._raise(code, ref, pin=open_ends[0])
        plugged = {self._node_of[(part.ref, n)] for part, _, names in connectors for n in names}
        for ref, model in self.models.items():
            if model.kind == "regulator" and self._fed_backwards(model, plugged | uncertain):
                self._raise("regulator-backwards", ref)
            elif model.kind == "regulator" and (model.wants_volts or 0.0) > 0:
                source, common, _ = model.elements[0].nodes[:3]
                plus = {supply.plus for supply in self.supplies}
                if common in plus and source not in plus | uncertain:
                    number = self._leads[(ref, common)]
                    self._raise("regulator-legs", ref, pin=self._pin_names.get((ref, number)) or number)
        self._fed = self._reached_from_supplies()
        if self.supplies and self.wiring != "board":
            self._find_dead_rails(known, plugged | uncertain)
        self._find_swapped_pins(uncertain)
        self._find_feeding_diodes()
        self._find_coil_diodes()
        for ref, model in self.models.items():
            if model.kind in ("transistor", "mosfet"):
                _, control, upper = model.elements[0].nodes
                self._switched_by[ref] = upper, {control, *(
                    node for other in self.models.values()
                    if other.kind == "resistor" and control in other.elements[0].nodes
                    for node in other.elements[0].nodes)} - {upper}
        self._find_led_resistors()
        self._offer_drives(connectors, parts)
        self._name_nodes(uncertain)

    def _find_open_inputs(self, known: set[int]) -> None:
        """Every input that nothing holds, and every one held only while a button is pressed:
        a button wants a resistor to the other rail, and a board without one drifts."""
        inputs = {(ref, number) for ref, m in self.models.items() for number, _ in m.inputs}
        for ref, model in self.models.items():
            for number, start in model.inputs:
                seen, look, switched = {start}, [start], []
                while look and not seen & known:
                    node = look.pop()
                    for key in self._pins_at[node]:
                        if key in inputs:
                            continue
                        other = self.models.get(key[0])
                        ends = _ends_at(other, node) if other is not None else ()
                        if other is not None and other.kind == "resistor":
                            fresh = set(ends) - seen
                            seen |= fresh
                            look += fresh
                        elif other is not None and other.kind == "switch" and (
                            {c.kind for c in other.controls} in ({"button"}, {"contact"})
                        ):
                            switched += [end for end in ends if end not in seen]
                        else:
                            seen |= known
                if seen & known:
                    continue
                if switched:
                    minus = {0, *(supply.minus for supply in self.supplies)}
                    way = "up" if any(node in minus for node in switched) else "down"
                    self._raise(f"input-needs-pull-{way}", ref, pin=number)
                else:
                    self._raise("floating-input", ref, pin=number)

    def _joined_through(self, start: int, known: set[int]) -> set[int]:
        """The nodes a current gets to from ``start`` through resistors, diodes and the like, up to
        and with the supplies' own."""
        seen, look = {start}, [start]
        while look:
            node = look.pop()
            # A node inside a part has no pins.
            for ref, _ in self._pins_at.get(node, ()) if node not in known else ():
                other = self.models.get(ref)
                if other is not None and other.kind in _PASSED_THROUGH:
                    fresh = {n for e in other.elements if node in e.nodes for n in e.nodes} - seen
                    seen |= fresh
                    look += fresh
        return seen

    def _find_kept_full(self, known: set[int]) -> None:
        """Every 555 whose capacitor is filled from the supply and has no way to be emptied, since
        nobody joined the pin that does it."""
        grounds = {0, *(supply.minus for supply in self.supplies)}
        for ref, model in self.models.items():
            for timer in model.elements if model.kind == "timer" else ():
                _, trigger, out, _, _, threshold, empties, _ = timer.nodes
                if trigger != threshold or len(self._pins_at[empties]) > 1 or empties in known or not any(
                    (other := self.models.get(key[0])) is not None and other.kind == "capacitor"
                    for key in self._pins_at[trigger]
                ):
                    continue
                reached = self._joined_through(trigger, known)
                if reached & (known - grounds) and not reached & {out, *grounds}:
                    number = self._leads[(ref, empties)]
                    name = self._pin_names.get((ref, number), "")
                    self._raise("timer-never-empties", ref, pin=f"{number} ({name})" if name else number)

    def _find_unlifted(self, known: set[int]) -> None:
        """Every output that only pulls down, on a wire that nothing could bring up: neither a
        supply, by way of what a current goes through, nor a part that may do so itself."""
        lifts = known - {0, *(supply.minus for supply in self.supplies)}
        lifts |= {node for model in self.models.values() for node in model.drives}
        deaf = {(ref, number) for ref, m in self.models.items() for number, _ in (*m.inputs, *m.pulls)}
        for ref, model in self.models.items():
            for number, start in model.pulls:
                seen, look = {start}, [start]
                while look and not seen & lifts:
                    node = look.pop()
                    for key in self._pins_at[node] if node not in known else ():
                        other = self.models.get(key[0])
                        if key in deaf or (other is not None and other.kind in ("capacitor", "mosfet")):
                            continue
                        if other is not None and other.kind == "transistor":
                            _, base, emitter = other.elements[0].nodes
                            fresh = {emitter} if node == base else lifts
                        elif other is not None and other.kind in _PASSED_THROUGH:
                            fresh = {n for e in other.elements if node in e.nodes for n in e.nodes} - seen
                        else:
                            fresh = lifts
                        seen |= fresh
                        look += fresh
                if not seen & lifts:
                    self._raise("output-needs-pull-up", ref, pin=number)

    def _find_open_ends(self, known: set[int]) -> None:
        """What does nothing for want of one of its pins, though the others are joined: a switch's
        other side, one end of a potentiometer that gives a voltage, a line of an I2C bus, and
        whatever else a part's own model says it needs."""
        listens = {key for ref, m in self.models.items() for key in ((ref, n) for n, _ in m.inputs)}
        chips = {seat.ref for seat in self._seats} | {entry.ref for entry in self.programmable}
        for ref, model in self.models.items():
            alone = {node for node, pins in self._pins_at.items() if {p[0] for p in pins} == {ref}} - known
            open_: list[int] = []
            code = "power-pin-open"
            if model.kind == "switch":
                code = "leg-open"
                ways = [set(e.nodes) for e in model.elements if len(set(e.nodes)) == 2]
                if model.controls and model.controls[0].kind == "throw" and ways:
                    # Two ways to a pole, and a pole nobody uses is no fault.
                    for one, other_way in zip(model.elements[::2], model.elements[1::2], strict=True):
                        pole = {*one.nodes, *other_way.nodes}
                        if len(pole) > 1 and not pole <= alone:
                            open_ += {*one.nodes} & {*other_way.nodes} & alone
                else:
                    open_ = [node for way in ways if len(way & alone) == 1 for node in way & alone]
            elif model.kind == "potentiometer":
                code = "pot-end-open"
                below, above = model.elements
                shared = set(below.nodes) & set(above.nodes) or {0}
                if len(shared) == 2:
                    continue  # its two ends are joined, so neither is open by itself
                (wiper,) = shared
                ends = (set(below.nodes) | set(above.nodes)) - {wiper}
                others = [key for key in self._pins_at.get(wiper, ()) if key[0] != ref]
                heard = [key for key in others if key in listens or key[0] in chips]
                if heard and all(
                    key in heard or ((other := self.models.get(key[0])) is not None and other.kind == "capacitor")
                    for key in others
                ) and len(ends & alone) == 1:
                    open_ = [*(ends & alone)]
            else:
                needs = [model.needs]
                if model.bus is not None:
                    needs.append((model.bus.data, model.bus.clock))
                for nodes in needs:
                    if not alone.issuperset(nodes):
                        open_ += [node for node in nodes if node in alone]
            for node in dict.fromkeys(open_):
                number = self._leads[(ref, node)]
                name = self._pin_names.get((ref, number), "")
                self._raise(code, ref, pin=number if code == "leg-open" or name in ("", number)
                            else f"{number} ({name})")

    def _find_open_supplies(
        self, connectors: Sequence[tuple[_Part, Footprint, dict[str, str]]], known: set[int]
    ) -> None:
        """A chip with a supply pin nobody joined, or a battery with one lead in the air. A part
        with none of its pins joined is not drawn in yet."""
        power = [(ref, model.power) for ref, model in self.models.items() if model.power]
        power += [(s.ref, (s.supply, s.ground)) for s in self._seats if s.pins.kind in ("chip", "tiny")]
        for ref, nodes in power:
            own = {node for node, pins in self._pins_at.items() if any(p[0] == ref for p in pins)}
            alone = {node for node in own if all(p[0] == ref for p in self._pins_at[node])} - known
            if alone == own:
                continue
            for node in nodes:
                if node in alone:
                    number = self._leads[(ref, node)]
                    name = self._pin_names.get((ref, number), "")
                    self._raise("power-pin-open", ref, pin=f"{number} ({name})" if name else number)
        for part, _, names in connectors:
            if not _is_cell(part, names):
                continue
            ends = [(name or n, self._node_of[(part.ref, n)]) for n, name in names.items()]
            alone_ends = [name for name, node in ends if len(self._pins_at[node]) == 1]
            if len(alone_ends) == 1 and len(ends) == 2:
                self._raise("battery-open", part.ref, pin=alone_ends[0])

    def _find_led_rows(self, known: set[int]) -> None:
        """The LEDs that share one current, end to end, and the pairs that share one voltage."""
        leds: dict[str, tuple[int, int, float, Element]] = {}
        for ref, model in self.models.items():
            if model.kind == "led" and len(model.lamps) == 1:
                _, colour, junction = model.lamps[0]
                anode, cathode = junction.nodes
                leds[ref] = (anode, cathode, led_volts(colour), junction)
        after: dict[str, str] = {}
        for ref, (_, cathode, _, _) in leds.items():
            pins = self._pins_at.get(cathode, [])
            others = [key[0] for key in pins if key[0] != ref]
            if len(pins) == 2 and cathode not in known and others and others[0] in leds and (
                leds[others[0]][0] == cathode
            ):
                after[ref] = others[0]
        for ref in leds:
            if ref in after.values():
                continue
            row = [ref]
            while (follows := after.get(row[-1])) is not None and follows not in row:
                row.append(follows)
            self._led_rows.append((
                tuple(row), leds[ref][0], leds[row[-1]][1], sum(leds[r][2] for r in row),
                leds[ref][3],
            ))
        for ref, (anode, cathode, needs, dim) in leds.items():
            for other, (a, c, takes, lit) in leds.items():
                if (a, c) == (anode, cathode) and needs - takes > LED_LIT_SHORT:
                    self._led_pairs.append((ref, other, needs, dim, lit))
                    break

    def _find_led_resistors(self) -> None:
        """The resistor in front of each LED, and the two nodes the pair of them are between: a
        supply's, a program's pin or a transistor's, which are looked at while the circuit runs."""
        for (row, top, bottom, _, _) in self._led_rows:
            plus, minus = self._past_resistor(top), self._past_resistor(bottom)
            if (plus, minus) != (top, bottom):
                node = top if plus != top else bottom
                resistor = next(
                    ref for ref, _ in self._pins_at[node]
                    if ref in self.models and self.models[ref].kind == "resistor"
                )
                self._led_resistors[row[0]] = (resistor, plus, minus)

    def _led_alarms(self, v: Sequence[float]) -> Iterator[tuple[str, str, dict[str, float], str]]:
        """An LED with nearly all there is across it that has never lit, and one held dark by
        the LED beside it. One behind a transistor that is off has next to nothing on it."""
        for row, top, bottom, needs, junction in self._led_rows:
            if row[0] in self._have_lit:
                continue
            across = v[top] - v[bottom]
            if junction.currents(v)[0] > LED_LIT_AMPS:
                self._have_lit.add(row[0])
            elif 1.0 < across < needs and across > 0.9 * (max(v) - min(v)):
                numbers = {"volts": across, "limit": needs}
                if len(row) == 1:
                    yield "led-starved", row[0], numbers, ""
                else:
                    yield "led-row-starved", row[0], numbers, ", ".join(row)
            elif (found := self._led_resistors.get(row[0])) is not None:
                resistor, plus, minus = found
                amps = junction.currents(v)[0]
                if amps > _LED_FED_AMPS and v[plus] - v[minus] > needs:
                    yield "led-too-little", row[0], {"amps": amps}, resistor
        for ref, other, needs, junction, brighter in self._led_pairs:
            if junction.currents(v)[0] < LED_LIT_AMPS < brighter.currents(v)[0] / 5:
                across = v[brighter.nodes[0]] - v[brighter.nodes[1]]
                yield "led-outshone", ref, {"volts": across, "limit": needs}, other

    def _watch_supply(
        self, part: _Part, names: dict[str, str], nodes: dict[str, int]
    ) -> None:
        """Keep an eye on what a part with no model is fed with: that is known all the same."""
        ground = next((nodes[n] for n, name in names.items() if name in ("GND", "VSS")), None)
        known = catalog_part_placed_as(part)
        limits = [
            (nodes[number], most)
            for number, most in supply_limits(known.id if known else "", names)
        ]
        if ground is not None and limits:
            self._idle_parts.append((part.ref, ground, limits))

    def _find_swapped_pins(self, uncertain: set[int]) -> None:
        """A part with its supply or its ground on another of its pins, while the pin that wants it is
        on a signal; and a transistor with its load where its signal should be. A sensor fed from
        a pin of the controller is neither: nothing else on it is on the supply."""
        grounds = {0, *(supply.minus for supply in self.supplies)}
        rails = {
            self._node_of[pin] for pin, net in self._net_of.items()
            if pin in self._node_of and (net.net_class != "signal" or is_supply_name(net.name))}
        chips = {seat.ref for seat in self._seats} | {entry.ref for entry in self.programmable}
        # With no program yet a controller's pin may be at any voltage, and is no supply for that.
        signals_on = {
            node for (ref, number), node in self._node_of.items()
            if ref in chips and not _is_rail(self._pin_names.get((ref, number), ""))}
        fed = self._fed | uncertain - signals_on | {node for m in self.models.values() for node in m.drives}

        def signalled(node: int) -> bool:
            """Whether a pin of a controller is on it, or behind a resistor on it."""
            if node in rails | grounds:
                return False
            near = {node}
            for key in self._pins_at.get(node, ()):
                if (other := self.models.get(key[0])) is not None and other.kind == "resistor":
                    near |= set(other.elements[0].nodes) - rails - grounds
            return any(key[0] in chips for one in near for key in self._pins_at.get(one, ()))

        for ref, model in self.models.items():
            if model.kind in ("transistor", "mosfet"):
                switch = model.elements[0]
                upper, control, lower = switch.nodes
                load = any(
                    (other := self.models.get(key[0])) is not None
                    and other.kind in ("motor", "solenoid", "relay", "buzzer")
                    for key in self._pins_at.get(control, ()))
                if isinstance(switch, Bjt | Mosfet) and switch.sign < 0 and (
                    lower in grounds and upper not in grounds and signalled(control)
                ):
                    self._other_kind.add(ref)
                    self._raise("pnp-for-npn" if model.kind == "transistor" else "pmos-for-nmos", ref)
                    continue
                signals = [signalled(node) for node in (upper, lower)]
                code = ("control-on-load" if load and signals[0]
                        else "control-on-ground" if control in grounds and lower not in grounds and any(signals)
                        and isinstance(switch, Bjt | Mosfet) and switch.sign > 0
                        else "")
                if code:
                    number = self._leads[(ref, control)]
                    self._raise(code, ref, pin=self._pin_names.get((ref, number)) or number)
                continue
            if len(model.power) < 2:
                continue
            pins = {number: (self._pin_names.get((ref, number), ""), node)
                    for (one, number), node in self._node_of.items() if one == ref}
            plus = {node for name, node in pins.values() if is_supply_name(name)} | set(model.power[:-1])
            minus = {node for name, node in pins.values() if name in ("GND", "VSS")} | {model.power[-1]}
            for code, wants, there in (
                ("supply-on-wrong-pin", plus, (self._fed | rails) - grounds), ("ground-on-wrong-pin", minus, grounds),
            ):
                right = there if wants is minus else fed
                missing = {
                    node for node in wants - right - rails
                    if any(key[0] != ref for key in self._pins_at.get(node, ()))}
                if not missing:
                    continue
                for number, (name, node) in pins.items():
                    if node in there and node not in plus | minus:
                        self._raise(code, ref, pin=number if name in ("", number) else f"{number} ({name})")
                        break

    def _find_dead_rails(self, known: set[int], perhaps: set[int]) -> None:
        """Every supply net that nothing brings a voltage to, though it has parts to feed. Only where
        all that is on it is known to take power and not to give any."""
        grounds = {0, *(supply.minus for supply in self.supplies)}
        feeding = (self._fed | perhaps | {node for m in self.models.values() for node in m.drives}) - grounds
        nets = {self._node_of[pin]: net for pin, net in self._net_of.items() if pin in self._node_of}
        for node, net in nets.items():
            pins = self._pins_at[node]
            power = net.net_class == "power" or is_supply_name(net.name)
            if not power or node in known or len(pins) < 2:
                continue
            if self._joined_through(node, known) & feeding:
                continue
            takes = [
                (model := self.models.get(ref)) is not None and (
                    model.kind in _PASSED_THROUGH or model.kind == "capacitor" or node in model.power
                    or any(number == pin for number, _ in model.inputs))
                for ref, pin in pins
            ]
            if all(takes):
                self._raise("rail-unfed", pin=net.name)

    def _reached_from_supplies(self) -> set[int]:
        """The nodes fed from a supply. One held up by a resistor alone is not: it may be the
        3.3 V output of a board that is not simulated, with a pull-up to 5 V on it."""
        stops = {0, *(supply.minus for supply in self.supplies)}
        reached = {supply.plus for supply in self.supplies}
        look = list(reached)
        passing = [
            nodes - stops for model in self.models.values() if model.kind in _PASSES_SUPPLY
            for nodes in (
                [set(element.nodes) for element in model.elements] if model.kind == "switch"
                else [{node for element in model.elements for node in element.nodes}])
        ] + [set(model.shunt) - stops for model in self.models.values() if model.shunt is not None]
        while look:
            node = look.pop()
            for nodes in passing:
                if node in nodes:
                    look += nodes - reached
                    reached |= nodes
        return reached

    def _find_coil_diodes(self) -> None:
        diodes = {ref: m.elements[0] for ref, m in self.models.items() if m.kind in ("diode", "zener")}
        for ref, diode in diodes.items():
            for coil, model in self.models.items():
                if model.kind in ("relay", "solenoid", "motor") and set(model.elements[0].nodes[:2]) == set(diode.nodes):
                    self._coil_diodes.append((ref, diode, coil))
                    break
            else:
                if self.models[ref].kind == "zener" and not any(
                    other != ref and self.models[other].kind == "zener"
                    and (set(near.nodes) & set(diode.nodes)) - {0}
                    for other, near in diodes.items()
                ):
                    self._lone_zeners.append((ref, diode))

    def _turned_round(self, v: Sequence[float]) -> Iterator[tuple[str, str, dict[str, float], str]]:
        """A diode that conducts where it should be stopping. One across a coil does carry the
        coil's own current for a moment as that is switched off, and no more than that."""
        for ref, diode, coil in self._coil_diodes:
            amps = diode.currents(v)[0]
            if amps > 0.02 and amps > 2 * abs(self.models[coil].read(v).amps or 0.0):
                yield "coil-diode-backwards", ref, {}, coil
        for ref, zener in self._lone_zeners:
            anode, cathode = zener.nodes
            # With its anode on the ground it is the supply that is the wrong way round.
            if zener.currents(v)[0] > 1e-3 and v[anode] > 0.3:
                yield "zener-backwards", ref, {"volts": v[anode] - v[cathode]}, ""

    def _find_feeding_diodes(self) -> None:
        """Every diode with its anode on what feeds a part, a switch or a fuse between them or
        not. One across a coil, or round a regulator from its output, feeds nothing."""
        powered = [
            (ref, m.power[0], m.power[-1]) for ref, m in self.models.items() if len(m.power) > 1
        ]
        powered += [(s.ref, s.supply, s.ground) for s in self._seats]
        powered += [(ref, plus, minus) for ref, plus, minus, _ in self._idle_chips]
        powered += [
            (ref, node, ground) for ref, ground, limits in self._idle_parts for node, _ in limits
        ]
        held = {0, *(node for s in self.supplies for node in (s.plus, s.minus))}
        held |= {node for model in self.models.values() for node in model.drives}
        passing = [
            set(element.nodes) for model in self.models.values()
            if model.kind in ("switch", "fuse") for element in model.elements
        ]
        for ref, model in self.models.items():
            if model.kind != "diode":
                continue
            anode, cathode = model.elements[0].nodes
            reached, look = {anode}, [anode]
            while look:
                node = look.pop()
                for nodes in passing:
                    if node in nodes:
                        fresh = nodes - held - reached - {cathode}
                        reached |= fresh
                        look += fresh
            if anode not in held:
                self._feeding_diodes += [
                    (ref, cathode, anode, fed, plus, ground)
                    for fed, plus, ground in powered if plus in reached
                ]

    def _diode_alarms(self, v: Sequence[float]) -> Iterator[tuple[str, str]]:
        """A diode in backwards in front of a part: the supply is on its far side, and nothing
        is on the part."""
        for ref, cathode, anode, fed, plus, ground in self._feeding_diodes:
            if v[cathode] - v[ground] > 2.0 and max(v[anode], v[plus]) - v[ground] < 0.7:
                yield ref, fed

    def _idle_alarms(self, v: Sequence[float]) -> Iterator[tuple[str, Alarm]]:
        """What is wrong with the supply of each part that is not simulated, one thing a part."""
        for ref, ground, limits in self._idle_parts:
            for node, most in limits:
                across = v[node] - v[ground]
                if node in self._fed and across > most + 0.05:
                    yield ref, ("over-voltage", {"volts": across, "limit": most})
                    break
                if ground in self._fed and across < -0.7:
                    yield ref, ("supply-reversed", {"volts": -across})
                    break

    def _used_as_one_side(self, joins: _Joins, ref: str, names: dict[str, str]) -> str:
        """The two pins a push button is wired between when they are one side of it, which the
        metal inside joins whether it is pressed or not. Asked before the parts' own joins are
        made. Nothing where the other side is wired too: the legs then carry a net across."""
        wired = [number for number in names if (ref, number) in joins]
        if len(wired) != 2 or not names[wired[0]] or names[wired[0]] != names[wired[1]]:
            return ""
        first, second = ((ref, number) for number in wired)
        net = self._net_of.get(first)
        same = net is not None and net is self._net_of.get(second)
        return "" if same or joins.find(first) == joins.find(second) else ", ".join(wired)

    def _fed_backwards(self, regulator: PartModel, perhaps: set[int]) -> bool:
        """Whether a supply is on ``regulator``'s output and none can reach its input.

        Asked of the parts and not of the voltages: behind a diode, a fuse or a switch that is
        off, the input is fed as it should be, and a battery on the output is a spare. A
        connector (in ``perhaps``) or a part with no model may feed it, so that is not said."""
        source, common, out = regulator.elements[0].nodes
        plus = {supply.plus for supply in self.supplies}
        if out not in plus or out not in regulator.drives:
            return False  # A charger's cell is a supply on what it puts out, and belongs there.
        stops = {0, common, out, *(supply.minus for supply in self.supplies)}
        reached, look = {source}, [source]
        while look:
            node = look.pop()
            if node in plus or node in perhaps:
                return False
            for element in self._elements:
                if element is not regulator.elements[0] and node in element.nodes:
                    fresh = set(element.nodes) - stops - reached
                    reached |= fresh
                    look += fresh
        return True

    def _new_node(self) -> int:
        self._count += 1
        return self._count - 1

    def _model(
        self,
        part: _Part,
        footprint: Footprint,
        names: dict[str, str],
        nodes: dict[str, int],
        lone: frozenset[int],
    ) -> PartModel | Unmodelled | None:
        """The part's model, why it has none, or None for a connector, which is only wires."""
        archetype = footprint.body.archetype
        view = PartView(
            ref=part.ref, value=part.value, symbol=part.symbol, footprint=footprint,
            pins=tuple(pin.number for pin in footprint.pins), names=names, nodes=nodes,
            open_nodes=lone, inner=self._new_node, starts=self._starts,
        )
        if part.symbol in ("battery", "jack"):
            return None
        if (talker := on_two_wires(view) or i2c_part(view) or air_sensor(view) or more_pins(view)
                or bar_driver(view) or pulse_sensor(view) or heart_monitor(view) or orientation_sensor(view)
                or felt_part(view)) is not None:
            return talker
        if (sensor := sensor_for(view) or talks_on_one_wire(view) or remote_receiver(view)) is not None:
            return sensor
        if (module := turned_or_lit(view) or clocked_display(view) or pixel_strip(view)) is not None:
            return module
        if (display := spi_display(view)) is not None:
            return display
        if (reader := card_reader(view) or radio_module(view)) is not None:
            return reader
        if (player := music_player(view) or serial_module(view) or sd_module(view)) is not None:
            return player
        if (board := between(view)) is not None:
            return board
        if archetype == "module-board":
            return Unmodelled("module")
        if archetype in _CONNECTORS or part.symbol == "motor":
            if (load := plugged_in(view)) is not None:
                return load
            if part.symbol is not None:
                return model_for(view)
            known = catalog_part_placed_as(part)
            if known is not None and (known.category not in ("connector", "power")
                                      or known.id in _MODULES_ON_A_CABLE):
                return Unmodelled("plugged-in")
            return None
        made = model_for(view)
        if isinstance(made, Unmodelled) and made.reason == "unknown-part":
            if _is_cell(part, names):
                return None
            # An IC with an instruction set, or anything else that talks: its pins may be set.
            if any(n.startswith(("RXD", "PB", "PD", "PA", "GP", "IO", "SDA")) for n in names.values()):
                return Unmodelled("module")
        return made

    # -- microcontrollers --------------------------------------------------

    def _find_chips(
        self, parts: Sequence[tuple[_Part, Footprint, dict[str, str]]]
    ) -> None:
        crystals = {
            self._node_of[(part.ref, number)]: part.value
            for part, _, names in parts
            if re.search(r"XTAL|HC-?49|CRYSTAL", part.footprint_id.upper())
            for number in names
        }
        for part, footprint, names in parts:
            known = catalog_part_placed_as(part)
            pins = pins_of(part.value, known.id if known else "", footprint.body.archetype, names)
            if pins is None and known is not None:
                self._find_stand_in(part, footprint, names, known.id)
            if pins is None or pins.supply is None or pins.ground is None:
                continue
            nodes = {number: self._node_of[(part.ref, number)] for number in names}
            supply, ground = nodes[pins.supply], nodes[pins.ground]
            hz = pins.hz
            if hz is None:
                on = [crystals.get(nodes[number]) for number in pins.clock]
                tiny = pins.kind == "tiny"
                if on and all(value is not None for value in on):
                    hz = crystal_hz(on[0] or "") or 16_000_000
                else:
                    hz = 8_000_000
                    if tiny:
                        # Those two are pins like any other then.
                        pins = replace(pins, clock=())
                    if part.ref in self._programs:
                        self.notes.append(
                            (part.ref, "tiny-own-clock" if tiny else "chip-own-clock"))
            self.programmable.append(Programmable(part.ref, part.value, hz, pins))
            if part.ref in self._programs:
                self._seats.append(
                    _Seat(part.ref, pins, nodes, supply, ground, footprint, hz,
                          {"chip": 420.0, "tiny": 1000.0}.get(pins.kind, 250.0))
                )
            else:
                self._idle_chips.append(
                    (part.ref, supply, ground, pins.volts)
                )

    def _find_stand_in(
        self, part: _Part, footprint: Footprint, names: dict[str, str], known: str
    ) -> None:
        nodes = {number: self._node_of[(part.ref, number)] for number in names}
        pins = stand_in_pins(
            known, names, {number for number, node in nodes.items() if len(self._members_at(node)) > 1})
        if pins is None or pins.supply is None or pins.ground is None:
            return
        self.stand_ins.append(Programmable(part.ref, part.value, 16_000_000, pins))
        program = self._programs.get(part.ref)
        if program is not None and program.seat:
            self.notes.append((part.ref, "chip-stand-in"))
            self._seats.append(_Seat(
                part.ref, replace(pins, pins=dict(program.seat)), nodes, nodes[pins.supply],
                nodes[pins.ground], footprint, idles=pins.volts / stand_in_amps(known)))

    def _find_uno(self, connectors: Sequence[tuple[_Part, Footprint, dict[str, str]]]) -> None:
        """A board that plugs onto an Arduino Uno is its connectors, and nothing on it says so
        but what their pins are called: D2, A0, or the nets on them."""
        if self.programmable or not self._grounded:
            return
        pins: dict[int, str] = {}
        nodes: dict[str, int] = {}
        supply: int | None = None
        for part, _, names in connectors:
            for number, name in names.items():
                key = (part.ref, number)
                net = self._net_of.get(key)
                for said in (name, net.name.upper() if net else ""):
                    if re.match(r"(D(\d|1[0-3])|A[0-5])(?![A-Z0-9])", said):
                        at = chip_pin(said)
                        if at is not None and at not in pins:
                            pins[at] = f"{part.ref}.{number}"
                            nodes[pins[at]] = self._node_of[key]
                    if re.fullmatch(r"\+?5V", said):
                        supply = self._node_of[key]
        if len(pins) < 2:
            return
        chip = ChipPins("uno", pins)
        self.programmable.append(Programmable(UNO, "", 16_000_000, chip))
        if UNO in self._programs:
            self._seats.append(
                _Seat(UNO, chip, nodes, self._new_node() if supply is None else supply, 0)
            )

    def _seat_chips(self, held: set[int]) -> None:
        """Put each chip in, once it is known where power comes in: a board with something on
        its VIN has its own regulator make the 5 V, as the real one does."""
        for seat in self._seats:
            pins = seat.pins
            ends = {
                at: seat.nodes[number] for at, number in pins.pins.items()
                if at != 14 and at not in clock_pins(pins)
            }
            joined = {at: n for at, n in ends.items() if at < 24 and len(self._members_at(n)) > 1}
            port = ChipPort(seat.supply, seat.ground, joined)
            reset = seat.nodes.get(pins.pins.get(14, ""))
            reference = seat.nodes.get(pins.reference or "")
            run = ChipRun(
                seat.ref, self._programs[seat.ref], seat.hz, port,
                alone={at: n for at, n in ends.items() if at < 24 and at not in joined},
                analog={at - 24: n for at, n in ends.items() if at >= 24},
                reset=reset, reference=reference if reference != seat.supply else None,
                kind=pins.kind,
            )
            run.set_slack(self._slack, self.window / 500)
            elements: list[Element] = [
                port,
                # What the chip and the board around it draw by themselves.
                Resistor(seat.supply, seat.ground, seat.idles),
            ]
            if reset is not None:
                elements.append(Resistor(reset, seat.supply, 10e3 if pins.raw else PULLUP_OHMS))
            drives: tuple[int, ...] = ()
            raw = seat.nodes.get(pins.raw or "")
            regulator: PartModel | None = None
            fed = {s.plus for s in self.supplies} | held
            if raw is not None and raw in fed and seat.supply not in held:
                regulator = self._own_regulator(seat, raw)
                elements += regulator.elements
                drives = (seat.supply,)
                held.add(seat.supply)
            self.chips[seat.ref] = run
            self.models[seat.ref] = _chip_model(run, elements, regulator, drives, pins.volts)
            self._elements += elements

    def _own_regulator(self, seat: _Seat, raw: int) -> PartModel:
        assert seat.footprint is not None
        return onboard_regulator(PartView(
            ref=seat.ref, value=f"AMS1117-{seat.pins.volts:.1f}", symbol="regulator",
            footprint=seat.footprint, pins=("1", "2", "3"),
            names={"1": "IN", "2": "GND", "3": "OUT"},
            nodes={"1": raw, "2": seat.ground, "3": seat.supply},
            open_nodes=frozenset(), inner=self._new_node,
        ))

    def _find_ground(
        self, parts: Iterable[tuple[_Part, Footprint, dict[str, str]]]
    ) -> _PinKey | None:
        """The node everything is measured from: the ground net with the most pins on it, or
        the node the most pins called GND are on, or a battery's minus. Failing all of those, a
        ground net with one pin on it, which is how an LED's first circuit is drawn."""
        best: tuple[int, _PinKey] | None = None
        named: dict[_PinKey, int] = {}
        minus: _PinKey | None = None
        for part, _footprint, names in parts:
            for number, name in names.items():
                if supply_kind(name) == "ground":
                    key = (part.ref, number)
                    named[key] = named.get(key, 0) + 1
                if name in _MINUS and part.symbol in ("battery", "jack") and minus is None:
                    minus = (part.ref, number)
        minus_root = None
        single = None
        for root, pins in self._members.items():
            score = 0
            for pin in pins:
                net = self._net_of.get(pin)
                if net is not None and net.net_class == "ground":
                    score += 100
                    if len(net.nodes) == 1 and single is None:
                        single = root
                    # A cell's own minus, in front of what protects it, is a ground too.
                    score += 1 if supply_kind(net.name) == "ground" else 0
                score += 10 if pin in named else 0
                if pin == minus:
                    minus_root = root
            if score >= 10 and len(pins) > 1 and (best is None or score > best[0]):
                best = (score, root)
        if best is not None:
            return best[1]
        return minus_root if minus_root is not None else single

    # -- power -------------------------------------------------------------

    def _find_supplies(
        self,
        connectors: Sequence[tuple[_Part, Footprint, dict[str, str]]],
        parts: Sequence[tuple[_Part, Footprint, dict[str, str]]],
    ) -> None:
        """Work out where the power comes in.

        A battery is one. So is a jack, and a connector with one pin on ground and another on a
        supply -- unless a regulator here already holds that rail, which makes it where power
        goes OUT: "DC IN" is only what the Library calls the terminal. A plain connector on a
        battery's own rail is a way out too, wherever it stands in the list. Failing those, a
        rail a module holds up by itself (an Arduino's 5V from its USB socket), or, on a circuit
        with no way in at all, its positive rails.
        """
        held = {node for model in self.models.values() for node in model.drives}
        wants = max((m.wants_volts or 0.0 for m in self.models.values()), default=0.0)

        def add(key: str, label: str, plus: int, minus: int, said: Sequence[str], cell: bool,
                net: Net | None, itself: str = "") -> None:
            # What the net declares is somebody's answer to this very question.
            volts = net.voltage_v if net is not None else None
            if volts is None:
                volts = cell_volts(itself)
            if volts is None:
                volts = next((v for text in said if (v := volts_in(text)) is not None), None)
            assumed = volts is None
            if volts is None:
                negative = any(names_a_negative_rail(text) for text in said)
                # Two to four AA cells are a holder's usual load, and never 9 V.
                usual = 4.5 if re.search(r"\bAAA?\b", itself.upper()) else 9.0
                volts = -12.0 if negative else wants or (usual if cell else 5.0)
            held.add(plus)
            ohms, most = cell_ohms(itself, volts) if cell else (_SUPPLY_OHMS, _SHORT_AMPS)
            self.supplies.append(
                Supply(key, label, volts, assumed, plus, minus, ohms, most=most))

        def same_rail(start: Iterable[int]) -> set[int]:
            """A rail is the same rail behind its fuse, its switch or a meter."""
            reached = set(start)
            look = list(reached)
            while look:
                node = look.pop()
                for model in self.models.values():
                    ends = _ends_at(model, node) if model.kind in ("fuse", "switch") else (
                        model.shunt or ())
                    if node in ends:
                        fresh = set(ends) - reached - {0}
                        reached |= fresh
                        look += fresh
            return reached

        def add_ac(ref: str, value: str, nodes: Mapping[str, int], nets: Mapping[str, Net | None]) -> bool:
            """A connector on the two legs a bridge takes AC at is a transformer's plug, unless it
            or its net says it is DC; and so is one that says AC and has a diode on it. Whether it
            was one."""
            value = re.sub(r"VAC\b", "V AC", value.upper())
            legs = [model.takes_ac for model in self.models.values() if model.takes_ac is not None]
            legs += self._bridges_of_diodes({part.ref for part, _, _ in connectors})
            spoken = says_ac(value)
            if spoken and len(nodes) == 2 and len(set(nodes.values())) == 2:
                here = same_rail(set(nodes.values()) - {0})
                if any(
                    model.kind == "diode" and here & set(model.elements[0].nodes)
                    for model in self.models.values()
                ):
                    first, second = nodes.values()
                    legs.append((first, second) if first else (second, first))
            for first, second in legs:
                ends = {
                    leg: number for number, node in nodes.items() for leg in (first, second)
                    if leg in same_rail([node])
                }
                if len(set(ends.values())) != 2:
                    continue
                on = [nets[ends[leg]] for leg in (first, second)]
                said = [value, *(net.name for net in on if net is not None)]
                volts = next((v for net in on if net is not None and (v := net.voltage_v)), None)
                direct = not spoken and (
                    volts is not None or any(re.search(r"DC|BAT", one.upper()) for one in said))
                volts = volts or next((v for one in said if (v := volts_in(one))), None)
                if volts is not None and volts > _AC_MOST:
                    return False
                assumed = volts is None
                if volts is None:
                    # Two diodes are in the way, and the dips between two peaks.
                    volts = wants + 3.0 if direct else max(_AC_VOLTS, math.ceil((wants + 3) / 1.4))
                plus, minus = (nodes[ends[leg]] for leg in (first, second))
                held.update({plus, minus} - {0})
                self.supplies.append(Supply(
                    ref, ref, volts, assumed, plus, minus, _SUPPLY_OHMS if direct else _AC_OHMS,
                    hz=0.0 if direct else _AC_HZ))
                if not direct:
                    self.notes.append((ref, "ac-supply"))
                return True
            return False

        ways_out: list[Callable[[], None]] = []
        plain: list[tuple[_Part, dict[str, str], dict[str, int], dict[str, Net | None]]] = []
        made_here = same_rail(held)
        for part, footprint, names in connectors:
            nodes = {number: self._node_of[(part.ref, number)] for number in names}
            nets = {number: self._net_of.get((part.ref, number)) for number in names}
            if says_ac(part.value) and add_ac(part.ref, part.value, nodes, nets):
                continue
            cell = _is_cell(part, names)
            minus_pin = next((n for n, name in names.items() if name in _MINUS), None)
            if cell and minus_pin is None and len(names) == 2:
                minus_pin = list(names)[1]
            if cell and minus_pin is not None:
                plus_pin = next(n for n in names if n != minus_pin)
                net = nets[plus_pin]
                other = nets[minus_pin]
                if (
                    net is not None and net.net_class == "ground"
                    and other is not None and is_supply_name(other.name)
                    and not names_a_negative_rail(other.name)
                ):
                    self._raise("battery-backwards", part.ref)
                # "2.1" on a jack is the size of its pin.
                itself = part.value if part.symbol != "jack" else ""
                source = partial(
                    add, part.ref, part.ref, nodes[plus_pin], nodes[minus_pin],
                    [part.value, names[plus_pin], net.name if net else ""],
                    footprint.body.archetype in ("flying-leads", "generic-box")
                    and part.symbol != "jack", net, itself,
                )
                plug = part.symbol == "jack" or re.search(r"DC|SUPPLY|POWER", part.value.upper())
                if plug and part.symbol != "battery" and volts_in(part.value) is None and (
                    nodes[plus_pin] in made_here
                ):
                    ways_out.append(source)
                else:
                    source()
                continue
            if add_ac(part.ref, part.value, nodes, nets):
                continue
            if 0 in nodes.values() and self._grounded:
                plain.append((part, names, nodes, nets))
        held |= same_rail(held)
        for part, names, nodes, nets in plain:
            for number, name in names.items():
                net = nets[number]
                node = nodes[number]
                if node == 0 or node in held or net is None or len(net.nodes) < 2:
                    continue
                rail = net.net_class == "power" or is_supply_name(net.name) or is_supply_name(name)
                if rail:
                    # The connector's own value names its voltage only when it is the one way in.
                    said = [name, net.name, *([part.value] if len(names) == 2 else [])]
                    many = sum(s.label == part.ref for s in self.supplies)
                    key = part.ref if not many else f"{part.ref}.{number}"
                    add(key, part.ref, node, 0, said, False, net)

        if not self.supplies and ways_out:
            # The one way in there is, so the regulator is the part that is wrong.
            ways_out[0]()
        if not self.supplies:
            # A terminal whose value is a voltage and nothing more, behind the diode that is there
            # for whoever connects it the wrong way round.
            for part, names, nodes, nets in plain:
                if len(names) == 2 and _ONLY_VOLTS.fullmatch(part.value.strip()):
                    live = next((n for n, node in nodes.items() if node), None)
                    if live is not None and nodes[live] not in made_here and len(self._members_at(nodes[live])) > 1:
                        add(part.ref, part.ref, nodes[live], 0, [part.value], False, nets[live])
        self._seat_chips(held)
        if not self._grounded:
            return
        skipped = {entry.ref for entry in self.skipped} | set(self.chips)
        for part, footprint, names in parts:
            if part.ref not in skipped or not isinstance(part, ComponentInstance | SchematicPart):
                continue
            roles = dict(part.pin_roles)
            known = catalog_part_of(footprint.id, part.value)
            from_usb = USB_5V.get(known.id) if known is not None else None
            if any(name in _WAYS_IN and name != from_usb and self._node_of[(part.ref, number)] in held
                   for number, name in names.items()):
                from_usb = None  # it runs from that, and there is no cable in its USB
            for number, name in names.items():
                pin = (part.ref, number)
                node = self._node_of[pin]
                net = self._net_of.get(pin)
                gives = roles.get(number) == "power-out" and is_supply_name(name)
                # A board whose pins have no roles still has its 3V3 give.
                gives = gives or (name in ("3V3", "3.3V") and (
                    part.ref in self.chips or (known is not None and known.id in GIVERS)))
                said = [name, net.name] if net is not None else []
                if name == from_usb:
                    gives, said = True, [*said[1:], "5V"]
                if gives and net is not None and len(net.nodes) > 1 and node not in held:
                    add(f"net:{net.id}", net.name, node, 0, said, False, net)
        for seat in self._seats:
            if seat.pins.on_a_board and seat.supply not in held:
                # Nothing on the board feeds it, so it is plugged into a computer.
                held.add(seat.supply)
                self.supplies.append(Supply(
                    f"usb:{seat.ref}", f"{seat.ref} USB", seat.pins.volts, False, seat.supply,
                    seat.ground,
                ))
        if self.supplies:
            return
        for net in self._doc.nets:
            if net.net_class != "power" or not net.nodes:
                continue
            first = (net.nodes[0].component_ref, net.nodes[0].pin)
            rail_node = self._node_of.get(first)
            if rail_node and rail_node not in held:
                said = [net.name] if not is_negative_rail(net) else [net.name, "-12V"]
                add(f"net:{net.id}", net.name, rail_node, 0, said, False, net)

    def _offer_drives(
        self,
        connectors: Sequence[tuple[_Part, Footprint, dict[str, str]]],
        parts: Sequence[tuple[_Part, Footprint, dict[str, str]]],
    ) -> None:
        """The pins whose signal comes from outside: a module's, and a connector's. Not one on
        ground or a supply, and one per node -- driving two pins of a node is one short."""
        by_hand = ("module", "plugged-in", "unknown-part", "no-program")
        outside = {entry.ref for entry in self.skipped if entry.reason in by_hand}
        taken = {0, *(s.plus for s in self.supplies), *(s.minus for s in self.supplies)}
        taken |= {node for model in self.models.values() for node in model.drives}
        taken |= {node for seat in self._seats for node in seat.nodes.values()}
        plugs = {part.ref for part, _, _ in connectors}
        modules_first = sorted(parts, key=lambda entry: entry[0].ref not in outside)
        for part, _footprint, names in modules_first:
            if part.ref not in outside and part.ref not in plugs:
                continue
            three = _THREE_VOLT.search(re.sub(r"[\s\-_]", "", part.value.upper())) is not None
            audio = {"T", "S"} <= set(names.values()) or {"TIP", "SLEEVE"} <= set(names.values())
            for number, name in names.items():
                key = (part.ref, number)
                node = self._node_of[key]
                net = self._net_of.get(key)
                if node in taken or _is_rail(name):
                    continue
                if len({ref for ref, _ in self._members_at(node)}) < 2 or (net and net.net_class != "signal"):
                    continue
                taken.add(node)
                self.drive_pins.append(
                    DrivePin(f"{part.ref}.{number}", part.ref, number, name, node,
                             GUITAR.volts if audio else 3.3 if three else 5.0, audio)
                )

    def _bridges_of_diodes(self, plugs: Set[str]) -> list[tuple[int, int]]:
        """The two legs four diodes take AC at: each has one diode's anode and another's cathode,
        and nothing that could drive it, since the diodes around a motor's driver look the same."""
        ends = [model.elements[0].nodes for model in self.models.values() if model.kind == "diode"]
        legs: dict[int, tuple[set[int], set[int]]] = {}
        for anode, cathode in ends:
            legs.setdefault(anode, (set(), set()))[0].add(cathode)
            legs.setdefault(cathode, (set(), set()))[1].add(anode)

        def quiet(node: int) -> bool:
            kinds = [self.models[ref].kind if ref in self.models else ""
                     for ref, _ in self._members_at(node) if ref not in plugs]
            return set(kinds) <= {"diode", "fuse", "switch", "capacitor", "resistor"}

        return [
            (first, second) for first, second in combinations(sorted(legs), 2)
            if first and legs[first][0] & legs[second][0] and legs[first][1] & legs[second][1]
            and quiet(first) and quiet(second)
        ]

    def _members_at(self, node: int) -> list[_PinKey]:
        return [pin for pin, at in self._node_of.items() if at == node]

    def pins_that_drive(self, ref: str) -> tuple[int, ...]:
        """The pins of a microcontroller that turn something on: an LED through its resistor, a
        transistor, a relay's driver. Not one with a button or a sensor on it, or a part that
        may be driving it, or one nobody has a model of."""
        entry = next((e for e in self.programmable if e.ref == ref), None)
        if entry is None:
            return ()
        found = []
        for at, number in entry.pins.pins.items():
            if at >= 24 or at == 14 or at in clock_pins(entry.pins):
                continue
            own, _, pin = number.rpartition(".") if ref == UNO else (ref, "", number)
            if self._turns_on(self._node_of[(own, pin)], own):
                found.append(at)
        return tuple(sorted(found))

    def drives_that_turn_on(self, ref: str) -> tuple[str, ...]:
        """The same of a controller whose program is not simulated: which of the pins that are
        set by hand (``DrivePin.id``) turn something on."""
        if ("module", ref) not in {(entry.reason, entry.ref) for entry in self.skipped}:
            return ()
        return tuple(pin.id for pin in self.drive_pins
                     if pin.ref == ref and self._turns_on(pin.node, ref))

    def _turns_on(self, node: int, own: str) -> bool:
        """Whether driving a node from the part ``own`` turns something on, and is up to it alone."""
        rails = {0, *(node for s in self.supplies for node in (s.plus, s.minus))}
        unknown = {skipped.ref for skipped in self.skipped} - {own}
        turned = {control.ref for control in self.controls}
        others = [key for key in self._members_at(node) if key[0] != own]
        if node in rails or any(key[0] in unknown | turned for key in others):
            return False
        models = [(key, self.models[key[0]]) for key in others if key[0] in self.models]
        return (not any(self._may_hold(model, key) for key, model in models)
                and any(model.kind in _TURNED_ON for _, model in models))

    def _may_hold(self, model: PartModel, key: _PinKey) -> bool:
        """Whether a part may be holding its pin at a voltage itself."""
        name = self._pin_names[key]
        if model.kind in _THREE_LEGS:
            return name not in ("B", "BASE", "G", "GATE")
        if model.kind in _TURNED_ON or model.kind == "capacitor":
            return "OUT" in name
        return all(number != key[1] for number, _ in model.inputs)

    def _name_nodes(self, uncertain: set[int]) -> None:
        by_node: dict[int, list[_PinKey]] = {}
        for pin, node in self._node_of.items():
            by_node.setdefault(node, []).append(pin)
        rails = {0, *(s.plus for s in self.supplies)}
        pieces: dict[NetId, int] = {}
        for pins in by_node.values():
            for net_id in {net.id for pin in pins if (net := self._net_of.get(pin)) is not None}:
                pieces[net_id] = pieces.get(net_id, 0) + 1
        self.nodes: list[Node] = []
        for index in sorted(by_node):
            pins = sorted(by_node[index])
            nets = {net.id: net for pin in pins if (net := self._net_of.get(pin)) is not None}
            if len({ref for ref, _ in pins}) < 2 and not nets:
                continue
            if nets:
                name = " + ".join(sorted(net.name for net in nets.values()))
                if len(nets) == 1 and pieces[next(iter(nets))] > 1:
                    # One net in several pieces of copper: say which piece this is.
                    name += f" ({pins[0][0]}.{pins[0][1]})"
            else:
                name = f"{pins[0][0]}.{pins[0][1]}"
            power = any(net.net_class != "signal" for net in nets.values())
            self.nodes.append(
                Node(index, name, min(nets) if nets else None, tuple(pins), index in uncertain,
                     index in rails or power)
            )

    # -- running -----------------------------------------------------------

    def _find_pieces(self) -> None:
        """A net some of whose copper is not joined to the rest: whatever is on the smaller piece
        gets nothing from it, and nothing else may say so. Told once a net, by a part on that
        piece that nothing was said of yet. The nets with no copper on them at all are told of
        together, once there is copper on any. Nets that a bridge joins are told of as well."""
        if self.wiring != "board":
            return
        pieces: dict[NetId, dict[int, list[_PinKey]]] = {}
        names: dict[NetId, str] = {}
        for pin, net in self._net_of.items():
            if (node := self._node_of.get(pin)) is not None:
                pieces.setdefault(net.id, {}).setdefault(node, []).append(pin)
                names[net.id] = net.name
        rails = {0, *(node for supply in self.supplies for node in (supply.plus, supply.minus))}
        said = {finding.ref for finding in self.findings}
        begun = any(len({ref for ref, _ in pins}) > 1 for found in pieces.values() for pins in found.values())
        bare = []
        for net_id, found in sorted(pieces.items()):
            most, *others = sorted(found, key=lambda node: (node not in rails, -len(found[node]), node))
            if len(found[most]) < 2 and all(len(found[node]) < 2 for node in others):
                if others and not said.intersection(ref for pins in found.values() for ref, _ in pins):
                    bare.append(names[net_id])
                continue
            left = sorted(ref for node in others for ref in {ref for ref, _ in found[node]})
            if left and not said.intersection(left):
                self._raise("net-in-pieces", left[0], pin=names[net_id])
        if bare and begun:
            self._raise("nets-not-wired", pin=", ".join(sorted(bare)))
        # And the other way round: two nets on one node that no part joins inside itself.
        same = {net_id: net_id for net_id in names}

        def first(net_id: NetId) -> NetId:
            while same[net_id] != net_id:
                net_id = same[net_id]
            return net_id

        for one, other in self.bonds:
            if one in self._net_of and other in self._net_of:
                same[first(self._net_of[one].id)] = first(self._net_of[other].id)
        there: dict[int, dict[NetId, str]] = {}
        for net_id, found in pieces.items():
            for node in found:
                there.setdefault(node, {}).setdefault(first(net_id), names[net_id])
        for _, joined in sorted(there.items()):
            if len(joined) > 1:
                self._raise("nets-joined", pin=" + ".join(sorted(joined.values())))

    def _start(self) -> None:
        elements = list(self._elements)
        for supply in self.supplies:
            source = Source(supply.plus, supply.minus, supply.wave, supply.ohms)
            self._supply_sources[supply.id] = source
            elements.append(source)
            if not self._grounded and supply is self.supplies[0]:
                elements.append(Resistor(supply.minus, 0, 1.0))
        # A part whose supply comes to it through something, or not at all, has the capacitor its
        # board has across it. With none it is on and off again in no time, over and over.
        firm = {0, *(node for supply in self.supplies for node in (supply.plus, supply.minus)),
                *(node for model in self.models.values() for node in model.drives)}
        fed = {model.power[:2] for model in self.models.values() if len(model.power) > 1}
        elements += [Capacitor(pair[0], pair[1], _BYPASS_FARADS) for pair in sorted(fed)
                     if pair[0] != pair[1] and not firm.issuperset(pair)]
        for pin in self.drive_pins:
            source = Source(pin.node, 0, 0.0, _DRIVE_OHMS)
            source.on = False
            self._drive_sources[pin.id] = source
            elements.append(source)
        self._outputs = {ref: list(self._outputs_on(run)) for ref, run in self.chips.items()}
        self._takes_5v = {seat.ref: seat.pins.takes_5v for seat in self._seats}
        self._apart = {ref: self._grounds_apart(run, elements) for ref, run in self.chips.items()}
        # A ground that nothing ties to the zero of the circuit goes up and down with the signals its
        # part is given, which then see none; and it needs some way there to have a voltage at all.
        for ref in sorted({ref for refs in self._apart.values() for ref in refs}):
            ground = self.models[ref].power[-1]
            elements += [Resistor(node, ground, 1e6) for _, node in self.models[ref].inputs]
            elements.append(Resistor(ground, 0, 1e8))
        self._solver = Solver(self._count, elements, max_step=self.window / 500)
        self._pace()
        self._solver.breaks.append(self._next_edge)
        if self.chips:
            self._solver.holds.append(self._hold)
        self._on_spi = {ref: {} for ref in self.chips}
        for ref, run in self.chips.items():
            for other in sorted(self._apart[ref]):
                self._raise("grounds-apart", other, pin=ref)
            self._join_two_wire(run)
            self._join_listeners(run)
        #: Asked when the next thing a program may be timing happens.
        self._timed = [model.due for model in self.models.values() if model.due is not None]
        self._watts = {ref: 0.0 for ref in self.models}
        self._supply_amps = {supply.id: 0.0 for supply in self.supplies}
        #: The supplies that are a board's own 5 V with nothing but its USB socket behind it.
        self._from_usb = {
            supply.id: seat.ref
            for supply in self.supplies if supply.id.startswith(("usb:", "net:"))
            for seat in self._seats
            if seat.pins.kind != "chip" and seat.supply == supply.plus
        }
        #: How much of an average's whole weight has gone by: it starts from nothing.
        self._weight = 0.0
        self._drive_amps: dict[str, float] = {}
        self._lit: dict[tuple[str, str], float] = {}
        #: Each lamp of a part with several, as :attr:`_watts` is: one of them can burn alone.
        self._lamp_amps = {
            ref: [0.0] * len(model.lamps)
            for ref, model in self.models.items() if len(model.lamps) > 1
        }
        #: (time, every node's voltage), oldest first.
        self.trace: deque[tuple[float, tuple[float, ...]]] = deque()
        #: Where ``trace`` left samples out for being closer than a pixel: the time of the
        #: sample that stands for them, and each node's lowest and highest among them.
        self.folds: deque[tuple[float, tuple[float, ...], tuple[float, ...]]] = deque()

    @property
    def programs(self) -> Mapping[str, Program]:
        """What runs in the microcontrollers, by reference, as it was given."""
        return self._programs

    @property
    def time(self) -> float:
        return self._solver.t

    @property
    def volts(self) -> Sequence[float]:
        """Every node's voltage now, by index."""
        return self._solver.v

    # -- what is said on the wires -----------------------------------------

    @property
    def record_traffic(self) -> bool:
        """Set by whoever will show what the programs say on I2C and SPI. What was said before that
        is not known, except which addresses were called."""
        return self._log is not None

    @record_traffic.setter
    def record_traffic(self, on: bool) -> None:
        if on is self.record_traffic:
            return
        self._log = Log() if on else None
        names = {id(device): ref for ref, device in self._devices().items()}
        for ref, run in self.chips.items():
            run.chip.tap = None if self._log is None else ChipTap(
                self._log, ref, partial(_time_of, run.chip), names)

    @property
    def traffic(self) -> tuple[Transfer, ...]:
        """The last messages, the oldest first."""
        return self._log.transfers() if self._log is not None else ()

    @property
    def traffic_dropped(self) -> int:
        """How many older ones are no longer kept."""
        return self._log.dropped if self._log is not None else 0

    @property
    def traffic_said(self) -> tuple[Said, ...]:
        """In words, what of ``traffic`` can be put into them. Worked out anew each time."""
        if self._log is None:
            return ()
        sizes = {ref: (len(seen.rows[0]), len(seen.rows)) for ref, model in self.models.items()
                 if model.bus is not None and isinstance(seen := self.screen(ref), LcdScreen) and seen.rows}
        return in_words(self._log.transfers(), self._log.before(), self._devices(), sizes)

    @property
    def unseen_spi(self) -> tuple[str, ...]:
        """The chips whose SPI port has sent bytes bit by bit into the circuit: not in ``traffic``."""
        return tuple(ref for ref, run in self.chips.items() if run.chip.sent_by_bits)

    @property
    def selected(self) -> tuple[Selected, ...]:
        """Every part on the SPI of a chip whose program has sent something there, recorded or not,
        and whether it hears any of it."""
        return tuple(self._spi_row(run, who, one) for ref, run in self.chips.items() if run.chip.sent_spi
                     for who, one in self._on_spi[ref].items())

    def _spi_row(self, run: ChipRun, who: str, one: _OnSpi) -> Selected:
        def row(why: SpiWhy, pin: str = "", at: str = "") -> Selected:
            return Selected(run.ref, who, one.times, one.count, why, pin, at)

        model, level = self.models[who], None if one.select is None else run.chip.pin_state(one.select)
        if who in self._apart[run.ref]:
            return row("grounds-apart")
        if one.why and not (one.why == "wrong-pins" and one.edges):  # or the program does it by hand
            return row(one.why, one.pin, one.at)
        off = self._why_off(model, model.read(self._solver.v).state)
        if off:
            return row(off, model.off_pin if off == "held-off" else "")
        reset = one.wires.get("reset")
        ground = self._solver.v[run.port.nodes[1]]
        if reset is not None and self._solver.v[reset] - ground < 0.8:
            return row("held-off", self._pin_on(who, reset))
        if one.select is not None and not one.times and level != "low":
            node = run.node_at(one.select)
            assert node is not None
            return row("never-selected", self._pin_on(who, one.wires.get("cs", one.wires.get("load", node))),
                       self._printed(run.ref, one.select))
        by = next((f.pin for f in self.findings if (f.code, f.ref) == ("spi-held", who)), "")
        return row("talked-over", at=by) if by else row("")

    def _why_off(self, model: PartModel, state: str) -> Literal["", "no-power", "low-supply", "held-off"]:
        """What keeps a part from hearing anybody, going by its own supply and what it says of itself."""
        if state == "unpowered":
            # One whose supply pin is on nothing has a volt or two from its own data wires.
            fed = bool(model.power) and (any(model.power[0] == supply.plus for supply in self.supplies)
                                         or any(model.power[0] in one.drives for one in self.models.values()))
            has = self._solver.v[model.power[0]] - self._solver.v[model.power[-1]] if fed else 0.0
            return "no-power" if has < 1.0 else "low-supply"
        return "held-off" if model.off_pin and state in ("in-reset", "off") else ""

    def _pin_on(self, ref: str, node: int) -> str:
        """What a part calls its pin on a node."""
        number = next((pin[1] for pin in self._pins_at.get(node, ()) if pin[0] == ref), "")
        return self._pin_names.get((ref, number), "") or number

    def _printed(self, ref: str, pin: int) -> str:
        """What is printed beside a chip's pin, or what its maker calls it."""
        pins = next(seat.pins for seat in self._seats if seat.ref == ref)
        number = pins.pins.get(pin, "")
        return pins.said.get(number, "") or self._pin_names.get((ref, number), "") or number

    @property
    def called(self) -> tuple[Called, ...]:
        """Every address the programs have called, recorded or not, and what became of it."""
        return tuple(one for ref, run in self.chips.items() for one in self._called_by(ref, run))

    def _devices(self) -> dict[str, TwoWire]:
        return {ref: model.bus.device for ref, model in self.models.items() if model.bus is not None}

    def _called_by(self, ref: str, run: ChipRun) -> list[Called]:
        everyone = self._on_two_wire(run)
        astray: dict[tuple[int | None, int | None], list[tuple[str, int, Why, str]]] = {}
        found = []
        for (data, clock, address), (times, answered) in sorted(run.chip.calls.items()):
            wires = (run.node_at(data), run.node_at(clock))
            if wires not in astray:
                astray[wires] = self._astray(run, *wires)
            asked = {at for one, two, at in run.chip.calls if (one, two) == (data, clock)}
            pin = ""
            here = [(other, bus) for other, bus in everyone if (bus.data, bus.clock) == wires]
            other, bus = next(((other, bus) for other, bus in here if address in (bus.device.address, bus.also)),
                              ("", None))
            nearby: list[tuple[str, int]] = []
            why: Why = ""
            if answered:
                pass
            elif bus is not None:
                nearby = [(other, address)]
                why, pin = self._why_deaf(run, other, bus)
            elif lost := next((one for one in astray[wires] if one[1] == address), None):
                nearby, why, pin = [lost[:2]], lost[2], lost[3]
            elif left_out := [(one, at) for one, at in self._unanswering if at in (None, address)]:
                nearby = [(one, address) for one, at in left_out if at is not None]
                why = "not-simulated" if nearby else "not-here"
            elif nearby := [(other, bus.device.address) for other, bus in here
                            if not {bus.device.address, bus.also} & asked and self._could_be_at(other, address)]:
                why = "other-address"
            elif lost := next((one for one in astray[wires] if one[1] not in asked
                               and self._could_be_at(one[0], address)), None):
                nearby, why, pin = [lost[:2]], lost[2], lost[3]
            elif here or astray[wires]:
                why = "not-here"
            elif everyone:
                nearby = [(other, bus.device.address) for other, bus in everyone]
                why = "other-pins"
            else:
                why = "nobody-there"
            found.append(Called(ref, address, times, bool(answered), other if answered else "", why, tuple(nearby), pin))
        return found

    def _why_deaf(self, run: ChipRun, ref: str, bus: Bus) -> tuple[Why, str]:
        """Why a part does not answer a call to its own address on its own wires, and which pin that
        is about."""
        if ref in self._apart[run.ref]:
            return "grounds-apart", ""
        if not bus.open():
            return "channel-closed", ""
        if bus.awake():
            return "busy", ""
        off = [one for one in bus.over if self.models[one].read(self._solver.v).state]
        if off:
            return "converter-off", off[0]
        model = self.models[ref]
        why = self._why_off(model, model.read(self._solver.v).state) or ("held-off" if model.off_pin else "no-power")
        return why, model.off_pin if why == "held-off" else ""

    def _could_be_at(self, ref: str, address: int) -> bool:
        """Whether a part could be made to answer there, or has only been given another value."""
        bus = self.models[ref].bus
        if bus is not None and isinstance(bus.device, Backpack | Oled):
            return could_answer("lcd-1602-i2c" if isinstance(bus.device, Backpack) else "ssd1306-i2c-gnd-vcc", address)
        return could_answer(self._catalog_ids.get(ref, ""), address)

    @cached_property
    def _catalog_ids(self) -> dict[str, str]:
        return {part.ref: known.id for part in circuit_parts(self._doc)
                if (known := catalog_part_placed_as(part)) is not None}

    def _astray(self, run: ChipRun, data: int | None, clock: int | None) -> list[tuple[str, int, Why, str]]:
        """Who is on the two wires a program uses the wrong way round, or on one wire of the chip's
        and with the other on none: its reference, its address, which of the two, and its pin."""
        reached = {run.node_at(pin) for pin in range(24)} - {None}
        found: list[tuple[str, int, Why, str]] = []
        for ref, model in self.models.items():
            if (bus := model.bus) is None or data is None or clock is None or data == clock:
                continue
            across = self._brought(bus, {data, clock})
            if across is not None and (across.data, across.clock) == (clock, data):
                found.append((ref, bus.device.address, "wires-swapped", ""))
                continue
            ends = [self._carried(wire, reached) for wire in (bus.data, bus.clock)]
            if (ends[0] is None) != (ends[1] is None):
                found.append((ref, bus.device.address, "wire-missing",
                              self._pin_on(ref, bus.data if ends[0] is None else bus.clock)))
        return found

    @cached_property
    def _unanswering(self) -> tuple[tuple[str, int | None], ...]:
        """The parts on I2C with no model, and their addresses where those are known."""
        known = {one.ref: one.address for one in answering(self._doc, self._lookup)}
        skipped = {one.ref for one in self.skipped} - self.chips.keys() - {one.ref for one in self.programmable}
        found: list[tuple[str, int | None]] = []
        for part in circuit_parts(self._doc):
            footprint = self._lookup(part.footprint_id)
            if part.ref not in skipped or footprint is None:
                continue
            if part.ref in known or {"SDA", "SCL"} <= {(pin_name_of(part, pin) or "").upper() for pin in footprint.pins}:
                found.append((part.ref, known.get(part.ref)))
        return tuple(found)

    def advance(self, until: float, keep_going: Callable[[], bool] | None = None) -> bool:
        """Run to ``until`` simulated seconds. ``keep_going`` is asked every few steps, and
        False from it stops short, which is how a window keeps answering while a fast circuit
        runs slower than its clock. Returns whether ``until`` was reached."""
        solver = self._solver
        started = solver.t
        lamps = [
            (ref, which, junction)
            for ref, model in self.models.items()
            for which, _colour, junction in model.lamps
        ]
        charge = [0.0] * len(lamps)
        gap = self.window / 4000
        done = 0
        if any(model.waves for model in self.models.values()):
            self._pace()  # A sound may have died away since.
        self._drawn = {}
        self._given = {}
        self._drawn_for = 0.0
        # A chip's own running is most of a step's work, so there the clock is looked at more.
        often = 1 if self.chips else 8
        while solver.t < until and not self.lost:
            before = solver.t
            try:
                solver.step()
            except (SolverError, OverflowError, ZeroDivisionError):
                self.lost = True
                self._raise("lost")
                break
            h = solver.t - before
            v = solver.v
            self._average(v, h)
            if self.watch_currents:
                self._draw(v, h)
            if self.chips:
                self._ask_chips(v, h)
            for k, (_ref, _which, junction) in enumerate(lamps):
                charge[k] += max(0.0, junction.currents(v)[0]) * h
            trace = self.trace
            # Steps bunch up at an edge; two samples closer than a pixel are one. The last
            # one always stands, so an edge keeps both its ends.
            if len(trace) >= 2 and solver.t - trace[-2][0] < gap:
                self._fold(*trace.pop())
            trace.append((solver.t, tuple(v)))
            done += 1
            if keep_going is not None and done % often == 0 and not keep_going():
                break
        while self.trace and self.trace[0][0] < solver.t - self.window * 1.05:
            self.trace.popleft()
        while self.folds and self.trace and self.folds[0][0] < self.trace[0][0]:
            self.folds.popleft()
        covered = solver.t - started
        if covered > 0:
            self._lit = {
                (ref, which): charge[k] / covered for k, (ref, which, _) in enumerate(lamps)
            }
        return solver.t >= until

    def _fold(self, was: float, v: tuple[float, ...]) -> None:
        """Take a sample out of the trace and keep how far it reached, under the time of the
        one that takes its place."""
        low = high = v
        if self.folds and self.folds[-1][0] == was:
            _, lower, higher = self.folds.pop()
            low, high = tuple(map(min, lower, v)), tuple(map(max, higher, v))
        self.folds.append((self._solver.t, low, high))

    def _average(self, v: Sequence[float], h: float) -> None:
        """Keep each part's heat averaged over a tenth of the window, and look at its limits:
        an LED flashed at 60 mA for a microsecond at power-on is not an LED being burnt."""
        share = 1.0 - math.exp(-h / (self.window / 10))
        self._weight += (1.0 - self._weight) * share
        for ref, model in self.models.items():
            watts = 0.0
            for element in model.elements:
                currents = element.currents(v)
                for node, amps in zip(element.nodes, currents, strict=True):
                    watts += v[node] * amps
            # What a capacitor or a coil takes it gives back, so only the average is heat.
            self._watts[ref] += (watts - self._watts[ref]) * share
            average = self._watts[ref]
            if model.max_watts is not None and average > model.max_watts * 1.05:
                self._raise("over-power", ref, {"watts": average, "limit": model.max_watts})
            if model.hears is not None:
                model.hears(v, h)
            if model.alarms is not None:
                still = ""
                for code, numbers in model.alarms(v, average):
                    still = code
                    if code == "led-backwards" and not self._can_only_be_dark(model):
                        continue
                    if code in ("transistor-backwards", "mosfet-backwards") and ref in self._other_kind:
                        continue
                    if code in _DROPS_OUT and not self._is_fed(model, v):
                        continue
                    # A motor starting from rest takes a driver over what it can give for long,
                    # and every one is made for that, up to its peak.
                    peak = numbers.pop("peak", 0.0)
                    at_least = _STARTS_IN if numbers.get("amps", 0.0) < peak else 0.0
                    if code == "regulator-pushed" and self._turned_at:
                        # Turned down, it waits for its load to empty the capacitors behind it.
                        at_least = _EMPTIES_IN
                    if code == "lock-held":
                        at_least = _LOCK_HELD
                    if self._lasts(code, ref, h, at_least):
                        self._raise(code, ref, numbers)
                    break
                for code in _PASSING:
                    if code != still and (code, ref, "") in self._raised:
                        self._take_back(code, ref)
        for ref, burning in self._lamp_amps.items():
            for k, (_which, _colour, junction) in enumerate(self.models[ref].lamps):
                burning[k] += (max(junction.currents(v)[0], 0.0) - burning[k]) * share
            if max(burning) > LED_MAX_AMPS * 1.08:
                self._raise("led-over-current", ref, {"amps": max(burning), "limit": LED_MAX_AMPS})
        for ref, plus, minus, volts in self._idle_chips:
            for code, numbers in _chip_supply_alarms(v[plus] - v[minus], volts):
                if self._lasts(code, ref, h):
                    self._raise(code, ref, numbers)
        for ref, (code, numbers) in self._idle_alarms(v):
            if self._lasts(code, ref, h):
                self._raise(code, ref, numbers)
        blocked: dict[str, list[str]] = {}
        for ref, fed in self._diode_alarms(v):
            blocked.setdefault(ref, []).append(fed)
        for ref, feeds in blocked.items():
            # Once a diode, though the parts behind it may run empty one after the other.
            told = any(code == "diode-backwards" and who == ref for code, who, _ in self._raised)
            if self._lasts("diode-backwards", ref, h) and not told:
                self._raise("diode-backwards", ref, pin=", ".join(dict.fromkeys(feeds)))
        for code, ref, numbers, others in (*self._turned_round(v), *self._led_alarms(v)):
            if self._lasts(code, ref, h):
                self._raise(code, ref, numbers, others)
        for supply in self.supplies:
            now = -self._supply_sources[supply.id].currents(v)[0]
            now = abs(now) if supply.hz else now if supply.volts >= 0 else -now
            self._supply_amps[supply.id] += (now - self._supply_amps[supply.id]) * share
            if self._supply_amps[supply.id] > supply.most:
                self._raise("supply-overload", supply.label,
                            {"amps": self._supply_amps[supply.id]})
            elif supply.id in self._from_usb and self._supply_amps[supply.id] > _USB_AMPS:
                self._raise("usb-overload", self._from_usb[supply.id],
                            {"amps": self._supply_amps[supply.id], "limit": _USB_AMPS})
        for pin in self.drive_pins:
            source = self._drive_sources[pin.id]
            if source.on:
                amps = abs(source.currents(v)[0])
                was = self._drive_amps.get(pin.id, 0.0)
                self._drive_amps[pin.id] = was + (amps - was) * share
                if self._drive_amps[pin.id] > _DRIVE_LIMIT:
                    self._raise(
                        "pin-overload", pin.ref,
                        {"amps": self._drive_amps[pin.id], "limit": _DRIVE_LIMIT},
                        pin=pin.name or pin.pin,
                    )

    def _is_fed(self, model: PartModel, v: Sequence[float]) -> bool:
        """Whether what a part takes comes from a supply, and not from a capacitor running
        empty: one switched off, or a switch opened in front of it, is no supply too weak."""
        given = sum(
            abs(source.currents(v)[0])
            for source in (*self._supply_sources.values(), *self._drive_sources.values())
            if source.on
        )
        taken = max(abs(amps) for element in model.elements for amps in element.currents(v))
        return given >= taken / 2

    def _draw(self, v: Sequence[float], h: float) -> None:
        self._drawn_for += h
        for ref, model in self.models.items():
            drawn = self._drawn.get(ref)
            if drawn is None:
                drawn = self._drawn[ref] = [0.0] * sum(len(e.nodes) for e in model.elements)
            k = 0
            for element in model.elements:
                for amps in element.currents(v):
                    drawn[k] += amps * h
                    k += 1
        for sources in (self._supply_sources, self._drive_sources):
            for given_id, source in sources.items():
                given = self._given.setdefault(given_id, [0.0, 0.0])
                for k, amps in enumerate(source.currents(v)):
                    given[k] += amps * h

    def pin_amps(self) -> dict[tuple[str, str], float]:
        """What each part draws out of the copper at each pin, averaged over the last stretch
        ``advance`` covered with ``watch_currents`` set: a pulsed pin as an ammeter reads it.
        Where several of a part's pins are on one node, one of them has it all."""
        found: dict[tuple[str, str], float] = {}

        def add(ref: str, node: int, amps: float) -> None:
            pin = self._leads.get((ref, node))
            if pin is not None:
                found[(ref, pin)] = found.get((ref, pin), 0.0) + amps

        if self._drawn_for <= 0:
            return found
        for ref, drawn in self._drawn.items():
            nodes = [node for element in self.models[ref].elements for node in element.nodes]
            for node, charge in zip(nodes, drawn, strict=True):
                add(ref, node, charge / self._drawn_for)
        for supply in self.supplies:
            ref = self._comes_from(supply)
            plus, minus = self._given.get(supply.id, (0.0, 0.0))
            add(ref, supply.plus, plus / self._drawn_for)
            add(ref, supply.minus, minus / self._drawn_for)
        for pin in self.drive_pins:
            amps = self._given.get(pin.id, (0.0, 0.0))[0] / self._drawn_for
            if amps:
                key = (pin.ref, pin.pin)
                found[key] = found.get(key, 0.0) + amps
        return found

    def _comes_from(self, supply: Supply) -> str:
        """The part a supply's current comes out of: the board whose USB socket it is, the
        plug it is on, or, for one that is only a net, the board with no program in it
        whose own regulator is on that net."""
        if supply.id.startswith("usb:"):
            return supply.id.removeprefix("usb:")
        return next((ref for ref, plus, _, _ in self._idle_chips
                     if supply.id.startswith("net:") and plus == supply.plus), supply.label)

    def ways_in(self) -> list[tuple[str, str]]:
        """The pins power comes in and goes back by, the first supply's first, then those a
        cable joins to another board: what ``pin_amps`` cannot account for goes there."""
        pins: list[tuple[str, str]] = []
        for supply in self.supplies:
            ref = self._comes_from(supply)
            for node in (supply.minus, supply.plus):
                lead = self._leads.get((ref, node))
                if lead is not None:
                    pins.append((ref, lead))
        refs = {component.id: component.ref for component in every_component(self._doc)}
        for cable in self._doc.cables:
            for end, side in ((cable.a, "a_pin"), (cable.b, "b_pin")):
                ref = refs.get(end.connector, "")
                pins += ((ref, getattr(wire, side)) for wire in cable.wires)
        return pins

    @property
    def _slack(self) -> float:
        """How old a voltage may be when a program reads it: nothing anybody could see on the
        scope, and never a millisecond, which is as long as a program may wait for one."""
        return min(1e-3, self.window / 5000)

    def _hold(self, t: float) -> float | None:
        """Take every chip on beside the circuit, and answer how far that lets it go."""
        soonest: float | None = None
        due = min((ask() for ask in self._timed), default=math.inf)
        if self._solver.changed:
            # A gate has just switched, and what follows from it is not in the voltages yet: a
            # program that reads them now would have the bit before.
            due = 0.0
        if 0 < due < math.inf:
            # A hair past it, or it would take another step to be there.
            soonest = t + due + 1e-7
        for run in self.chips.values():
            run.expect(t, due)
        for run in self.chips.values():
            upto, moved = run.hold(t, self._solver.v, self._solver.max_step)
            self._solver.alone.update(run.standing)
            if moved:
                self._solver.restart()
            if upto is not None:
                soonest = upto if soonest is None else min(soonest, upto)
        return soonest

    def _grounds_apart(self, run: ChipRun, elements: Sequence[Element]) -> frozenset[str]:
        """The parts on a chip's pins that run on a supply of their own with no way from its ground
        to the chip's: no current comes back, so neither can tell what the other says."""
        rails = {end for supply in self.supplies for end in (supply.plus, supply.minus)}
        # What is joined only over a signal is what this is about, so the way may not go over one;
        # nor over a capacitor, which many a part has to the zero of the circuit as its own memory.
        firm = rails.union(*(model.power for model in self.models.values()))
        signals = {node for one in self.chips.values() for node in one.reached.values()} - firm
        signals |= {node for node in self._pins_at if self._pins_near(run, node, 22_000)} - firm
        ways: dict[int, set[int]] = {}
        for element in elements:
            ends = set() if isinstance(element, Capacitor) else set(element.nodes) - signals
            for node in ends:
                ways.setdefault(node, set()).update(ends)

        def joined_to(node: int) -> set[int]:
            seen, look = {node}, [node]
            while look:
                look += (new := ways.get(look.pop(), set()) - seen)
                seen |= new
            return seen

        home = joined_to(run.port.nodes[1])
        returns = {supply.minus for supply in self.supplies}
        return frozenset(
            ref for ref, model in self.models.items()
            if model.power and home.isdisjoint(model.power) and returns & joined_to(model.power[-1])
            and any(self._pins_near(run, node, 22_000)
                    for node, pins in self._pins_at.items() if any(pin[0] == ref for pin in pins))
        )

    def _on_two_wire(self, run: ChipRun) -> list[tuple[str, Bus]]:
        """Who is on two of a chip's pins as SDA and SCL, with power or without."""
        reached = {run.node_at(pin) for pin in range(24)} - {None}
        # The port an ATmega328P has for it cannot be told that its two pins are swapped.
        swapped = None if run.kind == "tiny" else (run.node_at(13), run.node_at(12))
        found = [
            (ref, bus) for ref, model in self.models.items()
            if model.bus is not None and (bus := self._brought(model.bus, reached)) is not None
            and (bus.data, bus.clock) != swapped
        ]
        found = [(ref, replace(bus, awake=_never) if ref in self._apart[run.ref] else bus) for ref, bus in found]
        for ref, bus in found:  # which grows as it goes: a multiplexer may be behind another
            found += self._behind(ref, bus, {other for other, _ in found})
        return found

    def _brought(self, bus: Bus, ends: Set[int | None]) -> Bus | None:
        """A part's bus as if on ``ends``, where its two wires are or where level converters take
        them; None where one of them is not. Nothing gets over a converter that has no power."""
        if {bus.data, bus.clock} <= ends:
            return bus
        data, clock = self._carried(bus.data, ends), self._carried(bus.clock, ends)
        if data is None or clock is None:
            return None
        over = tuple(dict.fromkeys((*data[1], *clock[1])))

        def fed() -> bool:
            return all(self.models[ref].read(self._solver.v).state == "" for ref in over)

        return replace(bus, data=data[0], clock=clock[0], awake=lambda: fed() and bus.awake(), over=over)

    def _carried(self, wire: int, ends: Set[int | None]) -> tuple[int, tuple[str, ...]] | None:
        """Which of ``ends`` a wire is, or comes to through level converters, and through which."""
        came: dict[int, tuple[str, ...]] = {wire: ()}
        look = [wire]
        while look and wire not in ends:
            at = look.pop(0)
            for ref, model in self.models.items():
                for node in {end for pair in model.passes if at in pair for end in pair} - came.keys():
                    came[node] = (*came[at], ref)
                    look.append(node)
            wire = next((node for node in came if node in ends), wire)
        return (wire, came[wire]) if wire in ends else None

    def _behind(self, through: str, bus: Bus, known: Set[str]) -> list[tuple[str, Bus]]:
        """Who is on the channels of a multiplexer, as if on the wires of the multiplexer itself
        whenever it has theirs open."""
        found = []
        for k, (data, clock, picked) in enumerate(self.models[through].lanes):
            for ref, model in self.models.items():
                if model.bus is None or ref in known:
                    continue
                own = self._brought(model.bus, {data, clock})
                if own is None or (own.data, own.clock) != (data, clock):
                    continue

                def is_open(picked: Callable[[], bool] = picked) -> bool:
                    return bus.open() and picked()

                def awake(own: Bus = own, is_open: Callable[[], bool] = is_open) -> bool:
                    return is_open() and own.awake()

                found.append((ref, replace(
                    own, data=bus.data, clock=bus.clock, awake=awake, open=is_open,
                    behind=(*bus.behind, (through, k)))))
        return found

    def _join_two_wire(self, run: ChipRun) -> None:
        pin_on = {run.node_at(pin): pin for pin in range(23, -1, -1)}
        pairs: dict[tuple[int, int], list[tuple[str, Bus]]] = {}
        for ref, bus in self._on_two_wire(run):
            pairs.setdefault((pin_on[bus.data], pin_on[bus.clock]), []).append((ref, bus))
        tiny = run.kind == "tiny"

        def among(there: list[tuple[str, Bus]]) -> Callable[[int], TwoWire | None]:
            def at(address: int) -> TwoWire | None:
                found = next((bus.device for _, bus in there
                              if address in (bus.device.address, bus.also) and bus.awake()), None)
                if isinstance(found, Timely):
                    found.at(run.chip.seconds(run.chip.cycle))
                    if found.deaf:
                        return None
                return found

            return at

        for (sda, scl), there in pairs.items():
            # An ATmega328P has a port for it on two of its pins. Anywhere else the program does it.
            if (sda, scl) == (12, 13) and not tiny:
                run.chip.on_two_wire = among(there)
            elif sda != scl:
                run.chip.follow(sda, scl, among(there))
            self._ask_addresses(there)
        for ref, _bus in self._on_two_wire(run):
            for data, clock, _ in self.models[ref].lanes:
                self._ask_crossed(data, clock)
        if not tiny:  # That one's program may have SDA and SCL on any two pins.
            self._ask_crossed(run.node_at(12), run.node_at(13))

    def _ask_crossed(self, data: int | None, clock: int | None) -> None:
        """Whether somebody has its SDA on a chip's SCL and its SCL on the chip's SDA."""
        for ref, model in self.models.items():
            if model.bus is not None and data is not None and data != clock and (
                bus := self._brought(model.bus, {data, clock})
            ) is not None and (bus.clock, bus.data) == (data, clock):
                self._raise("i2c-crossed", ref)

    def _ask_addresses(self, there: Sequence[tuple[str, Bus]]) -> None:
        """Whether two on the same wires go by the same address. On two channels of a multiplexer
        they may, and one on a channel is on the wires before it too while that is open."""
        taken: dict[int, list[tuple[str, Bus]]] = {}
        for ref, bus in there:
            if bus.sleeps:
                continue
            others = taken.setdefault(bus.device.address, [])
            first = next((other for other, one in others if all(
                a == b for a, b in zip(one.behind, bus.behind, strict=False))), None)
            if first is not None:
                self._raise("i2c-same-address", first, {"address": bus.device.address}, pin=ref)
            others.append((ref, bus))

    def _pins_near(self, run: ChipRun, node: int, ohms: float) -> list[int]:
        """The chip's pins that are on a node, or behind a resistor of no more than ``ohms`` or a
        level shifter."""
        near = {node}
        for other in self.models.values():
            if other.kind == "resistor" and len(other.elements) == 1:
                one = other.elements[0]
                if isinstance(one, Resistor) and one.g >= 1 / ohms and node in one.nodes:
                    near |= set(one.nodes)
            near |= {end for pair in other.passes if node in pair for end in pair}
        near -= {supply.plus for supply in self.supplies}
        near -= {supply.minus for supply in self.supplies}
        return [pin for pin in range(24) if run.node_at(pin) in near]

    def _join_listeners(self, run: ChipRun) -> None:
        """Have every strip hear the pin it is on, by itself or behind the resistor that is
        usual there, and every display on SPI its wires where all it needs of them come
        straight from the chip."""
        heard: dict[int, list[Callable[[float, bool], None]]] = {}
        taken = {node for element in self._elements if element is not run.port
                 for node in element.nodes} | {pin.node for pin in self.drive_pins}
        ends = [run.node_at(pin) for pin in range(24)]
        # Two of its own pins on one wire hear each other.
        run.chip.lonely |= {pin for pin, node in enumerate(ends)
                            if node is not None and node not in taken and ends.count(node) == 1}
        on_port: list[tuple[str, Spi]] = []
        told: dict[int, set[str]] = {}

        def strip_hears(strip: Strip) -> Callable[[float, bool], None]:
            def pulse(seconds: float, high: bool) -> None:
                if strip.awake():
                    strip.pulse(seconds, high)

            return pulse

        def display_hears(spi: Spi, which: str, record: _OnSpi) -> Callable[[float, bool], None]:
            def pulse(_seconds: float, high: bool) -> None:
                record.edges += which == "clock"
                if spi.awake():
                    spi.ear.edge(which, high)

            def ends(seconds: float, high: bool) -> None:
                if run.chip.tap is not None:
                    run.chip.tap.over()
                record.times += not high
                pulse(seconds, high)

            return ends if which in ("cs", "load") else pulse

        def listens(spi: Spi) -> bool:
            level = spi.ear.level
            return spi.awake() and not ("cs" in spi.wires and level("cs")) and (
                "reset" not in spi.wires or level("reset"))

        def level_of(spi: Spi, pins: dict[str, int]) -> Callable[[str], bool]:
            in_circuit, up = spi.ear.level, run.chip.puts_out

            def level(which: str) -> bool:
                pin = pins.get(which)
                return in_circuit(which) if pin is None else up(pin)

            return level

        apart = self._apart[run.ref]
        for ref, model in self.models.items():
            if model.strip is not None and ref not in apart:
                for pin in self._pins_near(run, model.strip.data, 2200):
                    heard.setdefault(pin, []).append(strip_hears(model.strip))
            if model.spi is not None and not model.spi.ear.direct:
                spi = replace(model.spi, awake=_never) if ref in apart else model.spi
                pins = {which: found[0] for which, node in spi.wires.items()
                        if (found := self._pins_near(run, node, 22_000))}
                record = _OnSpi(spi.wires)
                record.select = pins.get("cs", pins.get("load"))
                if pins or len(self.chips) == 1:
                    self._on_spi[run.ref][ref] = record
                    self._ask_spi_pins(run, ref, record, {"clock": 5, "data": 3}, pins)
                needs = {"clock", "data", "dc", "load"} & set(spi.wires)
                if not needs <= set(pins) or len(set(pins.values())) < len(pins):
                    continue
                spi.ear.level = level_of(spi, pins)
                spi.ear.direct = True
                for which, pin in pins.items():
                    heard.setdefault(pin, []).append(display_hears(spi, which, record))
                    told.setdefault(pin, set()).add(ref)
                if (pins["clock"], pins["data"]) == (5, 3):
                    on_port.append((ref, spi))
        talkers = self._join_talkers(run, heard, told)
        run.chip.shared = frozenset(
            pin for pin, refs in told.items() if self._others_on(run.node_at(pin), refs, run.ref)
        )
        run.chip.on_pulse = {pin: _all_of(each) for pin, each in heard.items()}
        # A byte that everybody there hears whole, or nobody does, as from a part with no power, is
        # one the circuit need not be solved for.
        if (on_port or talkers) and not run.chip.shared & {3, 5}:
            def byte(value: int) -> None:
                if run.chip.tap is not None:
                    ref, wires = next(((ref, spi.wires) for ref, spi in on_port if listens(spi)), ("", {}))
                    run.chip.tap.exchanged(ref, value, selected="cs" in wires or "load" in wires)
                for ref, spi in on_port:
                    if spi.awake():
                        self._on_spi[run.ref][ref].count += listens(spi)
                        spi.ear.byte(value)

            run.chip.on_byte = byte
        if talkers:
            refs = {id(model.talk): ref for ref, model in self.models.items()}
            # One that is made deaf is another object of the same part.
            loud = [(talk, ref) for ref, model in self.models.items()
                    if (talk := model.talk) is not None and talk.holds and any(talk is one for one, _ in talkers)]
            #: The ones whose select nothing but the chip moves: while that does not, it hangs in the air.
            loose = {select for talk, select in talkers if not self._others_on(
                run.node_at(select), {refs[id(model.talk)] for model in self.models.values() if model.talk is not None
                                      and model.talk.select == talk.select}, run.ref)}

            named = [(talk, select, ref, record) for talk, select in talkers
                     for ref, record in self._on_spi[run.ref].items() if record.talk is talk]

            def exchange(value: int) -> int | None:
                for talk, select, who, record in named:
                    if not run.chip.puts_out(select) and talk.awake():
                        if not record.times and select in loose and run.chip.pin_state(select) == "in":
                            continue
                        talk.device.now = run.chip.seconds(run.chip.cycle)
                        said = talk.device.byte(value)
                        for other, ref in loud:
                            if other is not talk and other.awake():
                                self._raise("spi-held", who, pin=ref)
                                said = 0xFF
                                break
                        record.count += 1
                        if run.chip.tap is not None:
                            run.chip.tap.exchanged(who, value, said, selected=True)
                        return said
                return None

            run.chip.on_exchange = exchange

    def _join_talkers(
        self, run: ChipRun, heard: dict[int, list[Callable[[float, bool], None]]],
        told: dict[int, set[str]],
    ) -> list[tuple[Talk, int]]:
        """Everybody who speaks on SPI and is on the chip's own port for it, each with the pin that
        selects it."""
        joined = []
        deaf = set(run.chip.lonely)

        def selected(talk: Talk, record: _OnSpi) -> Callable[[float, bool], None]:
            def pulse(seconds: float, high: bool) -> None:
                record.times += not high
                talk.device.now = seconds
                if run.chip.tap is not None:
                    run.chip.tap.over()
                if high:
                    talk.device.release()
                else:
                    talk.device.select()

            return pulse

        for ref, model in self.models.items():
            if (talk := model.talk) is None:
                continue
            if ref in self._apart[run.ref]:
                talk = replace(talk, awake=_never)
            on = [self._pins_near(run, node, 22_000)
                  for node in (talk.clock, talk.data, talk.back, talk.select)]
            if not any(on) and len(self.chips) > 1:
                continue  # another chip's
            port = run.kind != "tiny" and 5 in on[0] and 3 in on[1] and 4 in on[2]
            pin = next((pin for pin in on[3] if pin not in (3, 4, 5)), None)
            record = self._on_spi[run.ref][ref] = _OnSpi(
                {"clock": talk.clock, "data": talk.data, "back": talk.back, "cs": talk.select}, talk)
            record.select = pin
            self._ask_spi_pins(run, ref, record, {"clock": 5, "data": 3, "back": 4}, {
                which: next((one for one in there if one == right), there[0])
                for (which, right), there in zip((("clock", 5), ("data", 3), ("back", 4), ("cs", pin)), on, strict=True)
                if there})
            if not port or pin is None:
                self._raise("spi-not-on-port", ref)
                # It hears nothing there, and the circuit need not be solved for each bit.
                deaf |= {pin for pins in on for pin in pins}
                for pin in {pin for pins in on for pin in pins}:
                    heard.setdefault(pin, []).append(lambda _seconds, _high: None)
                    told.setdefault(pin, set()).add(ref)
                continue
            joined.append((talk, pin))
            heard.setdefault(pin, []).append(selected(talk, record))
            told.setdefault(pin, set()).add(ref)
            for node, hears in talk.others:
                for other in self._pins_near(run, node, 22_000):
                    heard.setdefault(other, []).append(hears)
                    told.setdefault(other, set()).add(ref)
                    hears(0.0, False)
        run.chip.unheard = deaf >= {3, 5}
        return joined

    def _ask_spi_pins(self, run: ChipRun, ref: str, record: _OnSpi, port: Mapping[str, int],
                      pins: Mapping[str, int]) -> None:
        """What the wiring says against a part on SPI: a wire that goes nowhere, or one of the port's
        that is on another pin. ``pins`` is the chip's pin each of its wires is on."""
        for which in ("clock", "data", "back", "cs", "load", "dc"):
            if which in record.wires and which not in pins:
                record.why, record.pin = "wire-missing", self._pin_on(ref, record.wires[which])
                return
        if run.kind == "tiny":
            return  # That one has no such port.
        wrong = [f"{self._pin_on(ref, record.wires[which])}: {self._printed(run.ref, pins[which])} → "
                 f"{self._printed(run.ref, right)}" for which, right in port.items() if pins[which] != right]
        if wrong:
            record.why, record.at = "wrong-pins", ", ".join(wrong)

    def _others_on(self, node: int | None, refs: set[str], chip: str) -> bool:
        """Whether a node of ``chip`` reaches anything but the parts called ``refs``, a resistor
        or a level shifter on its way there and what holds it up or down."""
        there = {node for ref in refs for element in self.models[ref].elements
                 for node in element.nodes}
        there |= {end for supply in self.supplies for end in (supply.plus, supply.minus)}
        for ref, model in self.models.items():
            if ref in refs or ref == chip:
                continue
            if model.passes:
                if any(node in pair and not set(pair) <= {node, *there} for pair in model.passes):
                    return True
                continue
            for element in model.elements:
                if node in element.nodes and (
                    model.kind != "resistor" or not set(element.nodes) <= {node, *there}
                ):
                    return True
        return False

    def _ask_two_wire(self, ref: str, run: ChipRun) -> None:
        """A program whose calls nobody has answered yet: is anybody there at all? One call or
        two at the wrong address is a program looking for who there is."""
        if self.time < self._look_again.get(ref, 0.0):
            return
        self._look_again[ref] = self.time + _CALLS_ON / 50
        everyone = self._on_two_wire(run)
        there = [(other, bus) for other, bus in everyone if bus.awake()]
        used = {(run.node_at(data), run.node_at(clock)) for data, clock, _ in run.chip.calls}
        here = [(other, bus) for other, bus in everyone if (bus.data, bus.clock) in used]
        if there and here:
            address, times = max(run.chip.unanswered.items(), key=lambda called: called[1])
            if times < 5:
                return
            for other, bus in everyone:
                if bus.device.address == address and not bus.open():
                    self._raise("chip-i2c-channel", ref, {"address": address, "limit": bus.behind[-1][1]}, pin=other)
                    return
            for one in sorted(self._called_by(ref, run), key=lambda one: -one.times):
                if one.times >= 5 and self._tell(ref, one):
                    return
            if any((one.address, one.why) == (address, "not-here") for one in self._called_by(ref, run)):
                self._raise("chip-i2c-nobody", ref, {"address": address})
            return
        # Nobody who could answer. One that is there and cannot is what to say, whoever is called.
        reasons = [(other, *self._why_deaf(run, other, bus)) for other, bus in here if bus.open()]
        reasons += [(other, why, pin) for wires in sorted(used, key=str) for other, _at, why, pin in self._astray(run, *wires)]
        for other, why, pin in reasons:
            if why in _AT_FAULT:
                self._raise(_AT_FAULT[why], other, pin=pin)
        if reasons:
            return
        if everyone:
            self._raise("chip-i2c-pins", ref, pin=(there or everyone)[0][0])
        else:
            self._raise("chip-i2c", ref)

    def _tell(self, ref: str, one: Called) -> bool:
        """Say of an address nobody answers at what there is to say about it, if anything."""
        other, at = one.nearby[0] if one.nearby else ("", 0)
        if one.why in _AT_FAULT:
            self._raise(_AT_FAULT[one.why], other, pin=one.pin)
        elif one.why == "other-address" and not self._unanswering:
            self._raise("chip-i2c-address", ref, {"address": one.address, "limit": at}, pin=other)
        else:
            return False
        return True

    def _ask_the_rest(self, ref: str, run: ChipRun) -> None:
        """Somebody answers, and another is called at an address it is not at: a display at 0x3F
        and a program for one at 0x27 beside a clock that goes. Only while a part on the same
        wires is called by nobody, and that for half a second: the program may get to it yet."""
        if self.time < self._look_again.get(ref, 0.0):
            return
        self._look_again[ref] = self.time + _CALLS_ON / 5
        if not any(times >= 5 and not answered for times, answered in run.chip.calls.values()):
            return
        waiting = {other for other, bus in self._on_two_wire(run) if bus.awake()}
        for one in self._called_by(ref, run):
            nearby = tuple(near for near in one.nearby if one.why in _AT_FAULT or near[0] in waiting)
            key = (ref, one.address, one.why)
            if not nearby or one.times < 5:
                self._uncalled.pop(key, None)
            elif self.time - self._uncalled.setdefault(key, self.time) >= _CALLS_ON:
                self._tell(ref, replace(one, nearby=nearby))

    def _ask_spi(self, ref: str, run: ChipRun) -> None:
        """A program that goes on sending on SPI, and a part there that hears none of it."""
        if self.time < self._look_at_spi.get(ref, 0.0):
            return
        self._look_at_spi[ref] = self.time + _CALLS_ON / 5
        rows = [(who, one, self._spi_row(run, who, one)) for who, one in self._on_spi[ref].items()]
        lost = run.chip.sent_spi - sum(one.count for _, one, _ in rows)
        for who, one, row in rows:
            key = (ref, -1, who)
            wanted = one.times >= 5 if one.times else lost >= _FOR_NOBODY
            if row.why in ("", "grounds-apart", "talked-over") or not wanted or ("spi-not-on-port", who, "") in self._raised:
                self._uncalled.pop(key, None)
            elif self.time - self._uncalled.setdefault(key, self.time) >= _CALLS_ON:
                pin = {"wrong-pins": row.at, "never-selected": f"{row.pin} ({row.at})"}.get(row.why, row.pin)
                self._raise(f"spi-{row.why}", who, pin=pin)

    def _ask_chips(self, v: Sequence[float], h: float) -> None:
        """What the chips' pins carry, and what their programs asked for in vain."""
        share = 1.0 - math.exp(-h / (self.window / 10))
        for ref, run in self.chips.items():
            if run.fault is not None:
                self._raise(run.fault.code, ref)
            if run.chip.unanswered:
                if run.chip.answered:
                    self._ask_the_rest(ref, run)
                else:
                    self._ask_two_wire(ref, run)
            if run.chip.sent_spi and self._on_spi[ref]:
                self._ask_spi(ref, run)
            if isinstance(run.chip, ATtiny85) and run.chip.wires_by_usi:
                self._ask_crossed(run.node_at(0), run.node_at(2))
            missing = run.chip.missing
            for name in missing[self._chip_gaps.get(ref, 0):]:
                self._raise(f"chip-{name}", ref)
            self._chip_gaps[ref] = len(missing)
            port = run.port
            for pin, other, lead in self._outputs[ref]:
                if port.states.get(pin, "in") in ("high", "low") and self._lasts(
                        "output-driven", f"{other}.{lead}", h, _DRIVEN_FOR):
                    self._raise("output-driven", other, pin=lead)
            supply, ground = v[port.nodes[0]], v[port.nodes[1]]
            for switch, (upper, by) in self._switched_by.items():
                if v[upper] - ground < supply - ground + 0.6:
                    continue
                for pin, node in run.reached.items():
                    # A PNP's or a P-channel MOSFET's current is the one below nought.
                    if node in by and port.states.get(pin) == "high" and (
                        self.models[switch].read(v).amps or 0.0) < -1e-3 and self._lasts("stays-on", switch, h):
                        self._raise("stays-on", switch, {"volts": v[upper] - ground, "limit": v[node] - ground},
                                    pin=f"{ref} {self._chip_pin_name(ref, pin)}")
            for pin, node in run.reached.items():
                most = max(supply - ground, 0.0) + 0.5
                if self._takes_5v[ref] and self._chip_pin_name(ref, pin) in self._takes_5v[ref]:
                    most = min(most + 3.5, 5.5)
                if v[node] - ground > most + 0.1 and self._lasts("pin-overvoltage", f"{ref}.{pin}", h):
                    self._raise("pin-overvoltage", ref, {"volts": v[node] - ground, "limit": most},
                                pin=self._chip_pin_name(ref, pin))
                if pin >= 24:
                    continue  # it only listens
                state = port.states.get(pin, "in")
                key = (ref, pin)
                amps = abs(port.amps(pin, v)) if state in ("high", "low") else 0.0
                was = self._chip_amps.get(key, 0.0)
                if amps or was:
                    now = self._chip_amps[key] = was + (amps - was) * share
                    if now > PIN_LIMIT:
                        self._raise("pin-overload", ref, {"amps": now, "limit": PIN_LIMIT},
                                    pin=self._chip_pin_name(ref, pin))

    def _outputs_on(self, run: ChipRun) -> Iterator[tuple[int, str, str]]:
        """Each output of another part that a chip's pin is on, a resistor between them or not."""
        pins = {node: pin for pin, node in run.reached.items()}
        for part in circuit_parts(self._doc):
            known = catalog_part_placed_as(part)
            names = RISES.get(known.id, ()) if known is not None and part.ref in self.models else ()
            for (ref, number), name in self._pin_names.items():
                if ref == part.ref and name in names:
                    node = self._node_of[(ref, number)]
                    pin = pins.get(node, pins.get(self._past_resistor(node)))
                    if pin is not None:
                        yield pin, ref, name

    def _chip_pin_name(self, ref: str, pin: int) -> str:
        """An Arduino's own name for a pin, or the datasheet's where the chip stands alone."""
        pins = next(seat.pins for seat in self._seats if seat.ref == ref)
        if pins.kind == "stand-in":
            return pins.said[pins.pins[pin]]
        kind = pins.kind
        if kind in ("chip", "tiny"):
            return f"P{'BCD'[pin // 8]}{pin % 8}"
        if pin >= 24:
            return f"A{pin - 18}"
        return f"D{pin + 8}" if pin < 8 else f"A{pin - 8}" if pin < 16 else f"D{pin - 16}"

    def _can_only_be_dark(self, model: PartModel) -> bool:
        """An LED with its anode on a supply's minus or its cathode on a plus, its own resistor
        between them or not. One of a matrix waits for its turn with as much across it, and
        neither end of it is on a rail."""
        return any(
            self._past_resistor(element.nodes[0]) == s.minus or self._past_resistor(element.nodes[1]) == s.plus
            for element in model.elements for s in self.supplies
        )

    def _past_resistor(self, node: int) -> int:
        """The far end of the resistor on ``node``, where that and one more pin are all there
        is on it, and ``node`` itself where there is more."""
        pins = self._pins_at[node]
        if len(pins) == 2:
            for ref, _ in pins:
                model = self.models.get(ref)
                if model is not None and model.kind == "resistor":
                    ends = model.elements[0].nodes
                    return ends[1] if ends[0] == node else ends[0]
        return node

    def _lasts(self, code: str, ref: str, h: float, at_least: float = 0.0) -> bool:
        """Whether an alarm has gone on for ``at_least`` and a hundredth of the window, power-on's first rush
        aside. A coil's kick is over in microseconds and is the exception: once is enough. An
        LED that has yet to light is given a tenth, so that a program has time to start."""
        if code == "breakdown":
            return True
        held = self._alarm_since
        key = (code, ref)
        last, total = held.get(key, (-1.0, 0.0))
        # A pin that is dimmed puts its LED on for a thousandth of a second at a time.
        again = last >= self.time - h * 1.001 or (code == "led-too-little" and last >= 0)
        total = total + h if again else h
        held[key] = (self.time, total)
        if code in ("buzzer-steady", "speaker-steady"):
            # Slower than this is under 20 Hz, where nobody hears a tone.
            return total > 0.05
        if code == "coil-diode-backwards":
            return total > 1e-3
        if code in ("transistor-backwards", "mosfet-backwards"):
            # A coil's current runs on through a transistor that is the right way round, for the
            # few milliseconds it lasts.
            return total > max(0.05, self.window / 100)
        if code == "data-needs-pull-up":
            # A program holds the wire down for up to 20 ms to ask.
            return total > max(0.05, self.window / 100)
        if code in _DROPS_OUT:
            # However short a time is looked at, a capacitor takes its milliseconds to fill.
            return total > max(0.01, self.window / 100)
        return total > max(at_least, self.window / (10 if code in _SLOW_TO_TELL else 100))

    def _raise(
        self, code: str, ref: str = "", numbers: dict[str, float] | None = None, pin: str = ""
    ) -> None:
        if (code, ref, pin) in self._raised:
            return
        self._raised.add((code, ref, pin))
        at = self._solver.t if hasattr(self, "_solver") else 0.0
        found = SimFinding(code, ref, pin, numbers or {}, at)
        # What is wrong goes before what comes of it: the heat a short makes is there at once.
        self.findings.insert(0 if code in _CAUSES else len(self.findings), found)

    def _take_back(self, code: str, ref: str) -> None:
        """Drop a finding that is no longer true since somebody turned something. What a display's
        contrast pin is at may be a program's doing too, so that one goes whenever it is over."""
        turned = math.inf if code == "lcd-faint" else self._turned_at
        kept = [f for f in self.findings if (f.code, f.ref) != (code, ref) or f.at >= turned]
        if len(kept) < len(self.findings):
            self._raised.remove((code, ref, ""))
            self.findings = kept

    def set_window(self, seconds: float) -> None:
        """How much time the run is looked at over: the longest step, how far back ``trace``
        goes and how long an average is taken over all follow it. The run goes on."""
        self.window = seconds
        for run in self.chips.values():
            run.set_slack(self._slack, self.window / 500)
        self._pace()
        self._solver.restart()

    def _pace(self) -> None:
        """The longest step: fine enough for the picture, and for the fastest sine put in. A
        sine has no edge to land on, so nothing else would stop a step jumping whole cycles
        and showing a slow wave that is not there."""
        sines = [
            drive.hz for pin_id, drive in self._drives.items()
            if drive.kind == "sine" and pin_id in self._drive_sources
        ]
        # A capacitor behind a bridge is filled in a fifth of a half wave, so that is to be met.
        sines += [2 * supply.hz for supply in self.supplies if supply.hz]
        sines += [hz for model in self.models.values() if model.waves and (hz := model.waves())]
        self._solver.max_step = min(
            [self.window / 500, *(1 / (20 * hz) for hz in sines), *self._played.values()]
        )

    def frequency(self, node: int) -> float | None:
        """How often a node goes up and down, over the trace: hertz, or None for one that
        does not repeat, or repeats too fast for the time shown -- counting the samples that
        are left would then name a slower wave than the real one. A swing under half a volt
        is not called a signal."""
        trace = self.trace
        if len(trace) < 3:
            return None
        folds = {t: (lower[node], higher[node]) for t, lower, higher in self.folds}
        low = min([v[node] for _, v in trace] + [least for least, _ in folds.values()])
        high = max([v[node] for _, v in trace] + [most for _, most in folds.values()])
        if high - low < 0.5:
            return None
        # Up is past two thirds and down is under one, so a ripple on the way is not a cycle.
        up, down = low + (high - low) * 2 / 3, low + (high - low) / 3
        for (_, a), (t, b) in pairwise(trace):
            if t in folds:
                # A cycle hidden between two samples: down and back up, or up and back down.
                least, most = folds[t]
                ends = a[node], b[node]
                if (least < down and min(ends) > up) or (most > up and max(ends) < down):
                    return None
        rises: list[float] = []
        armed = False
        for t, v in trace:
            if v[node] < down:
                armed = True
            elif armed and v[node] > up:
                rises.append(t)
                armed = False
        if len(rises) < 3:
            return None
        gaps = [b - a for a, b in pairwise(rises)]
        mean = sum(gaps) / len(gaps)
        if mean <= 0 or max(gaps) > 1.3 * min(gaps):
            return None
        return 1 / mean

    def settle(self) -> bool:
        """Jump to where the circuit rests, every capacitor charged: a multimeter's answer
        rather than a scope's. False for one that never rests, an oscillator, and one the
        solver cannot settle; the run is then where it was."""
        if self.chips:
            return False  # a program has no resting place to jump to
        solver = self._solver
        put_back = solver.kept()
        try:
            rests = solver.operating_point()
        except (SolverError, OverflowError, ZeroDivisionError):
            rests = False
        if not rests:
            put_back()
        return rests

    # -- reading -----------------------------------------------------------

    def reading(self, ref: str) -> Reading | None:
        """What a part is doing now; None for one with no model."""
        model = self.models.get(ref)
        return None if model is None else model.read(self._solver.v)

    def watts(self, ref: str) -> float:
        """The heat a part makes, averaged over a tenth of the window, or over the run where
        that is shorter: a steady part says its own figure from the first moment."""
        return self._watts.get(ref, 0.0) / (self._weight or 1.0)

    def supply_amps(self, supply_id: str) -> float:
        """What a supply is giving, averaged as :meth:`watts` is."""
        if not any(supply.id == supply_id and supply.on for supply in self.supplies):
            return 0.0
        return self._supply_amps.get(supply_id, 0.0) / (self._weight or 1.0)

    def lamps(self) -> list[Lamp]:
        return [
            Lamp(ref, which, colour,
                 min(1.0, self._lit.get((ref, which), 0.0) / LED_FULL_AMPS))
            for ref, model in self.models.items()
            for which, colour, _junction in model.lamps
        ] + [
            Lamp(ref, which, "red", level)
            for ref, model in self.models.items() if model.glows is not None
            for which, level in model.glows(self._solver.v).items()
        ]

    def screen(self, ref: str) -> LcdScreen | DotScreen | ColourScreen | Lights | None:
        """What a character display or a graphic one shows."""
        model = self.models.get(ref)
        return None if model is None or model.screen is None else model.screen(self._solver.v)

    def node_of(self, ref: str, pin: str) -> int | None:
        return self._node_of.get((ref, pin))

    def holes(self, board: PerfDocument, lookup: FootprintLookup) -> dict[tuple[int, int], int]:
        """(column, row) -> node, for every hole of a board the circuit reaches: what a probe
        put in it would read. A hole with nothing of the circuit in it is not there."""
        found: dict[tuple[int, int], int] = {}
        for island in extract_physical_nets(board, lookup):
            node = next(
                (n for pin in island.pins
                 if (n := self._node_of.get((pin.component_ref, pin.pin))) is not None), None
            )
            if node is not None:
                for at in island.nodes:
                    found.setdefault((at.hole.col, at.hole.row), node)
        # A pin says its own hole's node: run as drawn, a bridge on the board joins nothing.
        for component in board.components:
            footprint = lookup(component.footprint_id)
            if footprint is not None:
                for pin, hole in all_pin_holes(component, footprint):
                    if (at_pin := self._node_of.get((component.ref, pin.number))) is not None:
                        found[(hole.col, hole.row)] = at_pin
        return found

    def named(self, index: int) -> Node | None:
        """The node in the list, put there if it is a pin that leads nowhere and so was left
        out of it: a program may be driving it all the same."""
        for node in self.nodes:
            if node.index == index:
                return node
        pins = self._members_at(index)
        if not pins:
            return None
        ref, number = pins[0]
        name = next((s.pins.said.get(number) for s in self._seats if s.ref == ref), None)
        self.nodes.append(Node(index, f"{ref}.{name or number}", None, tuple(pins), False, False))
        return self.nodes[-1]

    def trace_csv(self, nodes: Sequence[int]) -> str:
        """The trace of some nodes as a table: seconds, then a column of volts to a node.

        Written out in full, never as 1.2e-05: a spreadsheet that reads a decimal comma takes
        that for a word."""
        names = {node.index: node.name for node in self.nodes}
        out = io.StringIO()
        table = csv.writer(out, lineterminator="\n")
        table.writerow(["time (s)", *(f"{names[n]} (V)" for n in nodes)])
        for at, volts in self.trace:
            table.writerow([
                f"{Decimal(f'{at:.9g}'):f}",
                *(f"{Decimal(f'{volts[n]:.6g}'):f}" for n in nodes),
            ])
        return out.getvalue()

    def node_named(self, name: str) -> Node | None:
        return next((node for node in self.nodes if node.name == name), None)

    # -- turning the knobs -------------------------------------------------

    def set_supply(self, supply_id: str, volts: float, on: bool = True) -> None:
        self._turned_at = self.time
        for k, supply in enumerate(self.supplies):
            if supply.id == supply_id:
                assumed = supply.assumed and volts == supply.volts
                self.supplies[k] = replace(supply, volts=volts, on=on, assumed=assumed)
                source = self._supply_sources[supply_id]
                source.set_wave(self.supplies[k].wave, self._solver.t)
                source.on = on
                self._solver.restart()

    def set_control(self, key: str, value: float) -> None:
        """Turn one control by its ``Control.key``: the part's name, where it has only one."""
        self._turned_at = self.time
        for control in self.controls:
            if control.key == key:
                control.value = value
                control.apply(value)
                self._pace()
                self._solver.restart()

    def drive(self, pin_id: str) -> Drive:
        return self._drives.get(pin_id, Drive())

    def set_drive(self, pin_id: str, drive: Drive) -> None:
        source = self._drive_sources.get(pin_id)
        if source is None:
            return
        self._drives[pin_id] = drive
        self._played.pop(pin_id, None)
        source.on = drive.kind != "open"
        source.ohms = _PULLUP_OHMS if drive.kind == "pullup" else _DRIVE_OHMS
        if drive.kind == "square":
            period = 1 / drive.hz
            source.set_wave(
                lambda t: drive.volts if (t / period) % 1.0 < 0.5 else 0.0, self._solver.t
            )
        elif drive.kind == "sine":
            source.set_wave(
                lambda t: drive.volts * math.sin(2 * math.pi * drive.hz * t), self._solver.t
            )
        else:
            source.set_wave(drive.volts if drive.kind in ("high", "pullup") else 0.0)
        self._pace()
        self._solver.restart()

    def play_wave(
        self, pin_id: str, wave: Callable[[float], float], longest_step: float
    ) -> None:
        """Drive a pin with ``wave``, its volts at a simulated second, until it is driven some
        other way. No step is longer than ``longest_step``: nothing says how fast a wave moves,
        and one jumped over would be another."""
        source = self._drive_sources.get(pin_id)
        if source is None:
            return
        self._drives[pin_id] = Drive("low")
        self._played[pin_id] = longest_step
        source.on = True
        source.ohms = _DRIVE_OHMS
        source.set_wave(wave, self._solver.t)
        self._pace()
        self._solver.restart()

    def sample(
        self, node: int, seconds: float, rate: float,
        keep_going: Callable[[], bool] | None = None,
    ) -> list[float] | None:
        """Run on for ``seconds`` and give a node's volts ``rate`` times in each, evenly, the
        first one sample after now. ``keep_going`` is asked every few steps, and False from
        it stops. None when it was stopped or the circuit has no answer.

        Nothing is measured on the way -- no trace, no heat, no findings: this is for hearing a
        circuit, and what is measured beside a step costs as much as the step. A step may be
        further off as well: a distortion then takes a third of the time, and what comes out is
        a hundredth off."""
        solver = self._solver
        began, count = solver.t, round(seconds * rate)
        volts: list[float] = []
        done = 0
        solver.loose = _LOOSE
        while len(volts) < count and not self.lost:
            before, low = solver.t, solver.v[node]
            try:
                solver.step()
            except (SolverError, OverflowError, ZeroDivisionError):
                self.lost = True
                self._raise("lost")
                break
            h, high = solver.t - before, solver.v[node]
            if self.chips:
                self._ask_chips(solver.v, h)
            while len(volts) < count and (at := began + (len(volts) + 1) / rate) <= solver.t:
                volts.append(low + (high - low) * (at - before) / h)
            done += 1
            if keep_going is not None and done % 32 == 0 and not keep_going():
                break
        solver.loose = 1.0
        return volts if len(volts) == count else None

    def _next_edge(self, t: float) -> float | None:
        """When a driven pin next jumps."""
        soonest: float | None = None
        for pin_id, drive in self._drives.items():
            if pin_id not in self._drive_sources:
                continue
            if drive.kind != "square":
                continue
            half = 0.5 / drive.hz
            at = (math.floor(t / half + 1e-9) + 1) * half
            soonest = at if soonest is None else min(soonest, at)
        return soonest

    def settings(self) -> SimSettings:
        """Everything set by hand, to put back on the run built from the next document."""
        return SimSettings(
            {s.id: (s.volts, s.on) for s in self.supplies if not s.assumed or not s.on},
            {c.key: c.value for c in self.controls},
            dict(self._drives),
        )

    def restore(self, settings: SimSettings) -> None:
        for supply in list(self.supplies):
            if supply.id in settings.supplies:
                self.set_supply(supply.id, *settings.supplies[supply.id])
        for control in self.controls:
            # A button held down when the board changed is a button let go of.
            if control.key in settings.controls and control.kind not in SPRING_BACK:
                self.set_control(control.key, settings.controls[control.key])
        for pin_id, drive in settings.drives.items():
            self.set_drive(pin_id, drive)


@dataclass(frozen=True, slots=True)
class SimSettings:
    supplies: dict[str, tuple[float, bool]] = field(default_factory=dict)
    controls: dict[str, float] = field(default_factory=dict)
    drives: dict[str, Drive] = field(default_factory=dict)


def _chip_supply_alarms(across: float, made_for: float) -> Iterator[Alarm]:
    limit = 5.5 if made_for > 4 else 3.9
    if across > limit:
        yield "over-voltage", {"volts": across, "limit": limit}
    elif across < -0.7:
        yield "supply-reversed", {"volts": -across}


def _chip_model(
    run: ChipRun, elements: list[Element], regulator: PartModel | None, drives: tuple[int, ...],
    volts: float,
) -> PartModel:
    port = run.port
    supply, ground = port.nodes[0], port.nodes[1]

    def read(v: Sequence[float]) -> Reading:
        return Reading(v[supply] - v[ground], None, run.state)

    def alarms(v: Sequence[float], watts: float) -> Iterator[Alarm]:
        wrong = tuple(_chip_supply_alarms(v[supply] - v[ground], volts))
        yield from wrong
        if not wrong and regulator is not None and regulator.alarms is not None:
            yield from regulator.alarms(v, watts)

    return PartModel("microcontroller", elements, read, alarms=alarms, drives=drives)


def says_ac(value: str) -> bool:
    """Whether a plug's value says it is where AC comes in."""
    text = value.upper()
    return _SAYS_AC.search(text) is not None and re.search(r"DC|OUT|LOAD", text) is None


#: "12V", "12V DC", "9 V IN": nothing but what a supply gives.
_ONLY_VOLTS = re.compile(r"\+?\d+(?:[.,]\d+)?\s*V(?:\s*DC)?(?:\s*IN(?:PUT)?)?|DC\s*\d+(?:[.,]\d+)?\s*V", re.IGNORECASE)


def _is_cell(part: _Part, names: dict[str, str]) -> bool:
    """Whether the part is itself a source: a battery, its holder or clip, or a panel's jack."""
    if part.symbol in ("battery", "jack"):
        return True
    if set(names.values()) != {"+", "-"} or part.symbol is not None:
        return False
    return re.search(r"BAT|CELL|HOLDER|CR20\d\d|\d\s*V\b|DC|SUPPLY|POWER", part.value.upper()) is not None
