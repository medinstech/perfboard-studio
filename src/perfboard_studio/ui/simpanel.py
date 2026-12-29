"""The simulation's window: the board switched on, with its knobs and its scope.

A window of its own rather than a panel. The run is something a person sits in front of for a
minute, with a trace, a table and a row of buttons at once, and beside the board it is about;
a dock wide enough for that would take the board's own room.

THE RUN IS TIME-SLICED ON THE GUI THREAD, never on a ``QThread``: a thread running Python beside
Qt is what the planner needs the cyclic collector held off for, and this would need it for as
long as the window stands open. A tick gives the engine ``SLICE_S`` at most and draws what there
is. A circuit too fast for its clock then falls behind and says so, and the window stays alive.

IT NEVER WRITES TO THE DOCUMENT. What is set here -- a supply's voltage, a pin held high -- is
the run's and goes with the window. The engine's words are codes (``simulation.MESSAGES``,
``simparts.STATES`` and ``KINDS``); this file says each in the window's language, and
``tests/test_simpanel.py`` holds it to having every one.

A PROGRAM IS LOADED INTO THE WINDOW, not into the document, for the same reason. The file is
read here, a sketch is compiled here (``sketch.py``), and the engine is handed bytes.
"""

from __future__ import annotations

import codecs
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from time import perf_counter
from types import MappingProxyType

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPointF,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QFontDatabase,
    QHideEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
    QShowEvent,
    QTextCursor,
    QTransform,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QSplitterHandle,
    QStackedWidget,
    QStyleOptionGraphicsItem,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.avr import HexError
from perfboard_studio.boardtester import HZ as TESTER_HZ
from perfboard_studio.catalog import stands_off_board
from perfboard_studio.connectivity import FootprintLookup
from perfboard_studio.faultfinder import Findings, Measured, find_faults, points
from perfboard_studio.firmware import McuReport, detect_mcus, generate_arduino_smoke_test
from perfboard_studio.geometry import all_pin_holes, format_hole
from perfboard_studio.i2caddress import wired_addresses
from perfboard_studio.jobs import Job, find_jobs, job_sketch
from perfboard_studio.model import HoleCoord, PerfDocument
from perfboard_studio.powerbudget import Budgeting
from perfboard_studio.quickfix import QuickFix
from perfboard_studio.schematic import build_schematic
from perfboard_studio.sheetflow import SheetFlow
from perfboard_studio.simair import co2_ppm
from perfboard_studio.simboards import trimmed_volts, weighed_kg
from perfboard_studio.simbus import ColourScreen, DotScreen, Lights
from perfboard_studio.simchip import ChipRun, Program
from perfboard_studio.simfeel import TOUCHES, heat_degrees, seen_colour, turned_degrees
from perfboard_studio.simflow import CopperFlow, Flow
from perfboard_studio.simi2c import hectopascals, tilt_degrees
from perfboard_studio.simknob import KEYS, clicks
from perfboard_studio.simlcd import LcdScreen
from perfboard_studio.simparts import (
    LOAD_AMPS_MOST,
    SPRING_BACK,
    STAY,
    TEMPERATURE_RANGE,
    Control,
    Far,
    Reading,
    distance_cm,
)
from perfboard_studio.simpulse import beats_a_minute
from perfboard_studio.simremote import REMOTE
from perfboard_studio.simsensors import gauss, sensed_amps
from perfboard_studio.simspread import SpreadReport, tolerance_spread
from perfboard_studio.simulation import (
    DRIVE_KINDS,
    GUITAR,
    Drive,
    DriveKind,
    DrivePin,
    Node,
    Programmable,
    SimFinding,
    Simulation,
    Supply,
    Wiring,
    message_fields,
)
from perfboard_studio.standin import board_test, job_program
from perfboard_studio.system import circuit_parts

from . import icons, jobwords, motion, planner_pool, theme
from .bodies import LED_BODY_STYLES
from .displays import (
    Bar,
    Colours,
    Digits,
    Display,
    DisplayItem,
    DisplayStrip,
    Dots,
    Glass,
    Lamps,
    Sliders,
    display_over,
)
from .faultpanel import Bench, FaultPanel
from .hearit import SoundRow, jacks
from .i18n import counted, language, t
from .livesheet import SheetPicture, lines_of
from .numberbox import NumberBox
from .offboard import OffBoardItem
from .powerpanel import PowerPanel
from .simlive import (
    LiveCopper,
    glow_brush,
    glow_opacity,
    paint_doing,
    paint_mark,
    paint_scale,
    way_of,
)
from .sketch import (
    TINY_CORE,
    TINY_CORE_URL,
    SketchBuild,
    find_compiler,
    open_in_editor,
    saved_at,
    sketch_of,
)
from .spreadpanel import Drawer, SpreadPanel
from .spreadsheet import write_csv
from .trafficpanel import TrafficPanel
from .updater import ElidingLabel
from .valuestyle import as_shown, said
from .view2d import BoardScene, ComponentItem, hole_to_screen, screen_to_hole

#: How often a loaded program's file is looked at, to run it again when it has been saved.
SAVED_MS = 1000
#: How often the picture moves on, and what the engine may take of that: what drawing leaves
#: it, less a little for the window to answer in, and never under the first or over the second.
TICK_MS = 33
SLICE_S = 0.016
LONGEST_SLICE_S = 0.025
SPARE_S = 0.004
#: The longest a circuit's first instant may take, with the window waiting for it.
FIRST_INSTANT_S = 0.15
#: The tables are read by a person: five times a second is as fast as a number can be.
TABLE_EVERY_S = 0.2
#: How long a part is still said to sound after a beep, which itself is over in a frame or two.
SOUNDS_FOR_S = 0.4
#: A window shows its whole width in this many real seconds, except that nothing under it runs
#: faster than the clock on the wall.
SWEEP_S = 5.0
#: The widths of time on offer, in seconds.
WINDOWS: tuple[float, ...] = (60.0, 5.0, 1.0, 0.1, 0.01, 0.001, 0.0001)
DEFAULT_WINDOW = 5.0
#: The one a guitar's note is looked at on: a few of its waves.
_NOTE_WINDOW = 0.01
#: How many signals the scope shows at once.
MOST_LANES = 4


def messages() -> dict[str, str]:
    """``simulation.MESSAGES`` in the window's language."""
    return {
        "unknown-part": t("there is no model for this part"),
        "unknown-footprint": t("its footprint is not known"),
        "no-value": t("its value cannot be read"),
        "pins-unnamed": t("nothing says which pin is which"),
        "crystal": t("a crystal only matters to the chip it clocks"),
        "module": t("it runs a program or a protocol, so set its pins by hand"),
        "no-program": t("load the program it runs, or set its pins by hand"),
        "fan-5v": t("taken as a 40 mm fan of 5 V: 0.10 A, and up to 0.30 A as it starts"),
        "fan-12v": t("taken as a 40 mm fan of 12 V: 0.07 A, and up to 0.09 A as it starts"),
        "vibration-motor": t("taken as a 10 mm coin motor: 60 mA at 3 V"),
        "water-pump": t("taken as a small pump that lies in the water: 120 mA at 3 V, and made for 6 V at most"),
        "fan-starved": t("{ref} gets {volts:.1f} V and stands still: it is made for {limit:.1f} V or more"),
        "motor": t("taken as a Mabuchi FA-130, a 3 V motor that takes 2.1 A held still"),
        "servo": t("taken as a small 9 g servo, 0 to 180 degrees for pulses of 0.54 to 2.4 ms"),
        "chip-own-clock": t("no crystal on its clock pins, so it runs on its own 8 MHz"),
        "plugged-in": t("what plugs in here is not simulated, so set its pins by hand"),
        "not-on-board": t("it is not on the board yet"),
        "led-infrared": t("its light is infrared, which nobody sees"),
        "led-colour": t("no colour in its value, so it is taken as red"),
        "ac-supply": t(
            "taken as a transformer's 50 Hz AC: the voltage is the effective one, and its peak is "
            "1.41 times that"
        ),
        "load": t("taken as something that draws the current you set, whatever the voltage is"),
        "generic-diode": t(
            "not a type the simulation knows, so it is taken as an ordinary silicon diode"
        ),
        "generic-transistor": t(
            "not a type the simulation knows, so typical figures stand in for it"
        ),
        "starts-cleared": t("starts from zero; a real one may wake up in any state"),
        "light-sensor": t("its resistance follows the light you set"),
        "address-not-possible": t(
            "the I2C address in its value is not one it can have, so it is taken to be where it is as sold"),
        "i2c-bytes": t(
            "the program's bytes reach it whole, so its SDA and SCL do not move on the scope"
        ),
        "distance-sensor": t("it measures the distance you set"),
        "humidity-sensor": t(
            "it answers as often as it is asked, with what you set; a real DHT11 wants a second between two readings and a DHT22 two"
        ),
        "wire-thermometer": t(
            "it measures the temperature you set, and says 85 degrees until it has been asked to measure, as a real one does"
        ),
        "fed-by-its-data-wire": t(
            "its supply pin is on ground, so it lives off its data wire, which is not simulated: give it its supply"
        ),
        "data-needs-pull-up": t(
            "{ref}'s data pin is held up by nothing, so nobody hears it: join it to its supply through about 4.7k"
        ),
        "encoder": t(
            "its contacts do not bounce here; a real one's do, so a program that counts every edge counts too many"
        ),
        "encoder-button-floats": t(
            "its SW pin has no pull-up here, as on many of these boards: use INPUT_PULLUP"
        ),
        "led-board-bare": t(
            "taken as LEDs with no resistors: some of these boards have them already, and theirs glow dimmer"
        ),
        "display-digits": t(
            "its colon is the point of its second digit, as most clock displays have it"
        ),
        "display-matrices": t(
            "its first chip is the one on the right, where DIN is; "
            "in each the first row is on top and the highest bit on the left"
        ),
        "display-matrix": t(
            "its first row is drawn on top with the highest bit on the left; some modules are mounted turned"
        ),
        "display-hears-nothing-clk-dio": t(
            "{ref}'s wires move and it understands nothing: look whether CLK and DIO are the wrong way round"
        ),
        "display-hears-nothing-din-cs-clk": t(
            "{ref}'s wires move and it understands nothing: look whether DIN, CS and CLK are each on the pin the program uses"
        ),
        "display-hears-nothing-spi": t(
            "{ref} is sent bytes and stays switched off: look whether its clock, data, D/C and CS are each on the pin the program uses"
        ),
        "display-other-chip": t(
            "{ref} is an SH1106 and the program writes to it as to an SSD1306, all its rows in "
            "one go: it wants the page address before each row, as U8g2 and Adafruit's SH110X library give it"
        ),
        "display-unlit": t(
            "{ref}'s picture is there and nobody sees it: its backlight pin is not high"
        ),
        "display-5110": t(
            "its bytes reach it whole, so its wires do not move on the scope. It is made for 3.3 V: a 5 V board wants a resistor in each of its five wires, or a level shifter. Some are lit by a LIGHT pin that is high and some by a low one, so here either does"
        ),
        "display-colour": t(
            "its bytes reach it whole, so its wires do not move on the scope. Some of these want red and blue the other way round, which the program sets"
        ),
        "pixels": t(
            "its colours reach it whole, so its DIN does not move on the scope"
        ),
        "usb-overload": t(
            "{ref}'s USB socket gives {amps:.0f} mA, and a computer's port is only sure of {limit:.0f} mA: feed what takes the most from a supply of its own"
        ),
        "stands-still": t(
            "it stands still however you tip it: its gyroscope reads nought"
        ),
        "clock-from-zero": t(
            "it starts stopped at 1 January 2000, as a new one does, and goes once a program sets it"
        ),
        "clock-no-crystal": t(
            "it has no crystal on X1 and X2, so its time stands still"
        ),
        "memory-empty": t(
            "it starts empty, every byte 255, and keeps what is written until the run is started anew"
        ),
        "wired-for-spi": t(
            "it is wired for SPI here, and only its I2C is simulated"
        ),
        "i2c-same-address": t(
            "{ref} and {pin} both answer at I2C address 0x{address:02X}, so a program hears neither right: change the address of one, or leave one out"
        ),
        "clock-now": t(
            "it goes from the time it is now, which spares you setting it: a new one starts at "
            "1 January 2000. It says that it has lost its power until a program sets it"
        ),
        "clock-goes": t(
            "it goes from the first moment, from 1 January 2000, and says that it has lost its power until a program sets it"
        ),
        "no-interrupt-pin": t(
            "its interrupt pin does nothing here: a program has to ask it"
        ),
        "remote": t(
            "the keys are the little 21-key remote of the Arduino kits, which speaks NEC"
        ),
        "jfet-spread": t(
            "one JFET differs several times over from the next of its type: a middling one stands in here, and yours may want another resistor, or a trimmer, to do the same"
        ),
        "audio-taper": t("its value says an audio taper: at half a turn its wiper is only 15% of the way along"),
        "reverse-taper": t(
            "its value says a reverse audio taper: at half a turn its wiper is already 85% of the way along"
        ),
        "trimmer-assumed": t(
            "its value does not say how many ohms it has: 10 kΩ is assumed"
        ),
        "shifter-backwards": t(
            "{ref}'s low side gets {volts:.1f} V and its high side only {limit:.1f} V: its two supplies are the wrong way round"
        ),
        "only-raises": t(
            "{ref} only raises a voltage: {volts:.1f} V goes in, so {limit:.1f} V cannot come out"
        ),
        "charge-pump": t("it gives a steady voltage here: the ripple its capacitors leave is not shown"),
        "trimmed-output": t(
            "the slider sets its output here. A real one gives whatever its trimmer was left at, so set it with a meter before you join anything to it"
        ),
        "stepper": t(
            "the degrees are those of a motor with 200 steps to a turn, and its current is taken as set to 1 A on an A4988 and 1.5 A on a DRV8825"
        ),
        "steps-lost": t(
            "{ref} is sent steps while it is switched off: its RESET and SLEEP have to be high and its ENABLE low"
        ),
        "cell-cut-off": t(
            "{ref} has cut the cell off: it is below {limit:.1f} V, or more than {amps:.0f} A is taken from it"
        ),
        "spi-held": t(
            "{ref} is not heard: {pin} holds the MISO wire even when nobody asks it. Use one of the two, or a card module that lets go of that wire"
        ),
        "spi-not-on-port": t(
            "{ref} is only followed on the chip's own SPI pins: SCK on D13, MISO on D12, MOSI on D11, and a pin of its own for SDA"
        ),
        "card-reader": t(
            "the two cards are new MIFARE Classic 1K ones: every key is FF FF FF FF FF FF"
        ),
        "speaker-grounded": t(
            "SPK1 and SPK2 of {ref} both drive the speaker: neither may go to ground"
        ),
        "serial-not-crossed": t(
            "the TX of {ref} is on another TX: cross the two wires, TX to RX and RX to TX"
        ),
        "speaker-steady": t(
            "{ref} is silent: a speaker needs a sound, and it has a steady {volts:.1f} V on it, which only warms it"
        ),
        "speaker": t(
            "taken as 8 ohms: write another in its value, such as Speaker 4R"
        ),
        "music-player": t(
            "in place of a memory card: ten tracks of five seconds in every folder from 01 to 10, each one steady tone"
        ),
        "radio-partner": t(
            "another radio is taken to be there and to answer all it sends. Untick it in Controls to see what happens without one"
        ),
        "radio-together": t(
            "the radios of this design hear one another, near and with nothing lost"
        ),
        "radio-channel": t(
            "nobody hears {ref}: the radio that listens is on another channel. Give both the same one"
        ),
        "radio-speed": t(
            "nobody hears {ref}: the radio that listens is set to another data rate. Give both the same one"
        ),
        "radio-address": t(
            "nobody hears {ref}: the address it writes to is not one the other radio reads"
        ),
        "radio-size": t(
            "nobody hears {ref}: the other radio expects messages of another size. Give both the same payload size"
        ),
        "wake-not-low": t(
            "{ref} does not answer: its !WAKE pin has to be low while it is spoken to. Wire it to GND"
        ),
        "geared-stepper": t(
            "a 28BYJ-48 is taken to be in its socket, 4096 half steps to a turn of its shaft"
        ),
        "motors-elsewhere": t(
            "its motors and their supply are on its own screw terminals and are taken to be there: what is shown is which way it is told to turn them"
        ),
        "stepper-elsewhere": t(
            "its motor and that motor's supply are on its own screw terminal and are taken to be there. The degrees are those of a motor with 200 steps to a turn"
        ),
        "steps-while-off": t("{ref} is sent steps while it is switched off: its EN has to be low"),
        "display-driver": t(
            "its digits take turns 800 times a second; here each turn is longer, which nobody sees"
        ),
        "iset-open": t(
            "{ref} lights nothing: put a resistor from its ISET to V+, 10k for the usual LEDs"
        ),
        "iset-too-low": t(
            "{ref} gives each segment {amps:.0f} mA, and 40 is its most: the resistor from its ISET to V+ has to be 9.53k or more"
        ),
        "coils-out-of-order": t(
            "{ref} only shakes its motor: its coils are switched in the wrong order. With the Arduino Stepper library give the pins in the order IN1, IN3, IN2, IN4"
        ),
        "steps-too-fast": t(
            "{ref} is stepped faster than its motor can follow, so it stands still. A 28BYJ-48 takes about 15 turns a minute at most: slow it down"
        ),
        "gps": t(
            "it stands at one place and tells it every second in two kinds of sentence, GGA and RMC. A real one needs open sky and some minutes first"
        ),
        "bluetooth": t(
            "a phone is taken to be connected to it. What the program sends it is in the Serial tab, under its name, and you can write back there. AT commands are not answered"
        ),
        "far-radio": t(
            "another one is taken to be at the far end. What the program sends is in the Serial tab, under its name, and you can write back there. AT commands are not answered"
        ),
        "serial-speed": t(
            "{ref} makes nothing of what it is sent: it speaks {limit:.0f} baud. Set the same speed in the program"
        ),
        "servo-channels": t(
            "what its outputs do is told by its number for each: how far a servo there would be turned, or how much of the time it is on. The servos are plugged into its own headers and their current is not counted"
        ),
        "servos-unpowered": t(
            "{ref} has {volts:.1f} V on V+, which is what its servos run on: give it about 5 V"
        ),
        "sd-card": t(
            "the card in it is an empty one of 4 GB each time the simulation starts, and what the program writes to it is in the Memory Card tab. Its SPI wires do not move on the scope"
        ),
        "sd-needs-5v": t(
            "{ref} gets {volts:.1f} V, too little for the regulator that makes its card's 3.3 V: give it 5 V"
        ),
        "motor-asleep": t(
            "{ref} is told to turn its motor while it is asleep: its STBY pin has to be held high"
        ),
        "motor-supply-low": t(
            "{ref} gets {volts:.1f} V for its motor and needs at least {limit:.1f} V"
        ),
        "motor-on-its-terminal": t(
            "its motor is on its screw terminal, which has no pins here, so its state says which way it would turn"
        ),
        "load-cell": t(
            "it weighs what you set, on a 5 kg load cell that gives 1 mV for each volt of its supply. A program has to scale the number it reads, as with a real one"
        ),
        "capsule": t(
            "it hears a hum as loud as you set, and a clap when you press the button"
        ),
        "microphone": t(
            "it hears a steady hum, as loud as you set"
        ),
        "laser-distance": t(
            "it sees up to 1.2 m, as it is set to begin with, and says 8190 for anything further"
        ),
        "laser-far": t(
            "it sees up to 3.6 m, or 1.4 m set to short, and its GPIO pin is not simulated. "
            "Adafruit's library says the distance you set, and Pololu's makes 2 % less of it"
        ),
        "pulse-sensor": t(
            "put a finger on it under Controls, and set how fast the heart beats there. How much "
            "light comes back is usual, not measured: with the 6 mA most programs give its LEDs a "
            "finger is about 100000. Its INT pin is not simulated"
        ),
        "orientation": t(
            "turn it and tip it over under Controls. It counts as calibrated from the start, where a "
            "real one has to be moved about for a while first, and swapping its axes in the program "
            "does nothing here"
        ),
        "heart-monitor": t(
            "connect its electrodes under Controls, and set how fast the heart beats. The shape of a "
            "beat is a usual one, a millivolt high at the skin, with no noise and no muscle in it"
        ),
        "thermocouple-slow": t(
            "what you set is the hot end of its wires. It measures only between two questions and "
            "needs about 0.2 s for it: a program that asks more often is told the old value again"
        ),
        "thermocouple": t(
            "what you set is the hot end of its wires: the chip itself stays at 25 °C"
        ),
        "touch-pads": t(
            "touch one of its twelve pads under Controls; how far its numbers fall under a finger is "
            "usual, not measured"
        ),
        "gesture-none": t(
            "its gestures and its INT pin are not simulated: its colour, its light and how near "
            "something is are"
        ),
        "compass-flat": t(
            "it lies flat with no magnet and no iron near it, and at 0° its X points north"
        ),
        "chip-stand-in": t(
            "its own chip is not simulated: an Arduino's runs the same ready program in its place, "
            "on the same pins and at its voltage. Its speed and its radio are not shown"
        ),
        "tiny-own-clock": t(
            "it runs on its own 8 MHz, as Tools > Burn Bootloader sets it. A new ATtiny85 is set to 1 MHz until that is done"
        ),
        "program-other-chip": t(
            "{ref}'s program was built for a bigger chip: build it for an ATtiny85"
        ),
        "chip-timer-fast-clock": t(
            "{ref}'s program runs a timer from the chip's 64 MHz clock, which is not simulated: it counts slower here"
        ),
        "chip-usi-timer": t(
            "{ref}'s program has a timer clock the USI, which is not simulated"
        ),
        "motion-sensor": t(
            "its output is high for as long as you say something moves; a real one holds it for seconds or minutes, as its trimmer is set"
        ),
        "touch-sensor": t(
            "its output is high while you touch it, as it comes: its solder jumpers can make it stay or turn it round"
        ),
        "moisture-sensor": t(
            "it gives more the wetter you make it, up to about 0.7 V under its supply in water"
        ),
        "field-sensor": t(
            "it gives the voltage of the field you set"
        ),
        "current-sensor": t(
            "the current it measures is the one you set: what runs through its screw terminals is not on this board"
        ),
        "hall-switch": t(
            "its output only pulls low, while a magnet is near"
        ),
        "ambient-sensor": t(
            "it gives the voltage of the light you set: half is about 100 lux, all of it the sun"
        ),
        "reflective-sensor": t(
            "it sees as much of its own light as you set: little off black, much off white close by"
        ),
        "relay-board": t(
            "it pulls in when its input is LOW, as most do; what its screw terminals switch is not on this board"
        ),
        "mosfet-board": t(
            "it is on while its SIG is high, which also lights its LED; wha"
            "t its screw terminals switch is not on this board"
        ),
        "joystick": t(
            "each of its two knobs is set by itself"
        ),
        "signal-sensor": t(
            "nobody says which sensor it is, so its output is what you set, as a share of its supply"
        ),
        "signal-sensor-two": t(
            "nobody says which sensor it is, so A0 is what you set, as a share of its supply, and D0 goes high past half of it"
        ),
        "temperature-sensor": t("it gives the voltage of the temperature you set"),
        "thermistor": t("its resistance follows the temperature you set"),
        "solenoid": t(
            "its current is what its maker says. The maker does not give its inductance: that the "
            "current takes about 5 ms to come and go is a guess, and here it moves at once"
        ),
        "relay-contacts": t("its contact pins have no names, so only the coil is simulated"),
        "buzzer": t("taken as a plain resistance"),
        "fuse": t("never blows in the simulation"),
        "led-over-current": t(
            "{ref} carries {amps:.0f} mA; an LED is made for {limit:.0f} mA at most"
        ),
        "led-backwards": t(
            "{ref} has {volts:.1f} V across it backwards and has not lit: check which way "
            "round it is"
        ),
        "led-too-little": t(
            "{ref} stays dark: {pin} lets {amps:.2f} mA through, and an LED takes a few. "
            "Try a smaller resistor"
        ),
        "led-starved": t("{ref} stays dark: it needs about {limit:.1f} V and gets {volts:.1f} V"),
        "led-row-starved": t(
            "{pin} stay dark: one after the other they need about {limit:.1f} V and get "
            "{volts:.1f} V"
        ),
        "led-outshone": t(
            "{ref} stays dark: {pin} beside it lights at {volts:.1f} V and it needs about "
            "{limit:.1f} V. Give each its own resistor"
        ),
        "coil-undervoltage": t(
            "{ref}'s coil has {volts:.1f} V on it and does not pull in; it needs about "
            "{limit:.1f} V"
        ),
        "buzzer-steady": t(
            "{ref} is silent: a passive buzzer needs a tone, and it has a steady "
            "{volts:.1f} V on it"
        ),
        "pump-cap-missing": t(
            "{ref} gives nothing: it needs a capacitor from CAP+ to CAP-, about 10 uF with its + on CAP+"
        ),
        "pump-lv-grounded": t(
            "{ref} has its LV pin on ground with {volts:.1f} V on it, which can destroy it: leave LV "
            "open above {limit:.1f} V"
        ),
        "pot-end-open": t(
            "{ref} gives the same voltage however it is turned: its pin {pin} is joined to nothing"),
        "power-pin-open": t("{ref} cannot work: its pin {pin} is joined to nothing"),
        "battery-backwards": t("{ref} is in backwards: its + is on the ground"),
        "battery-open": t("{ref} gives nothing: its lead {pin} is joined to nothing"),
        "input-needs-pull-down": t(
            "{ref} pin {pin} is held by nothing while the button is open, and a real one "
            "drifts: join it to ground through about 10k"
        ),
        "input-needs-pull-up": t(
            "{ref} pin {pin} is held by nothing while the button is open, and a real one "
            "drifts: join it to the supply through about 10k"
        ),
        "led-open": t("{ref} cannot light: its pin {pin} is joined to nothing"),
        "diode-backwards": t(
            "{ref} lets no power through to {pin}: check which way round it is"),
        "net-in-pieces": t(
            "{ref} is not joined to the rest of {pin} on the board: a wire is missing"
        ),
        "nets-joined": t("Joined on the board, but not in the circuit: {pin}"),
        "nets-not-wired": t("Not wired on the board yet: {pin}"),
        "leg-open": t("{ref} does nothing: its pin {pin} is joined to nothing"),
        "part-bypassed": t("{ref} does nothing: its pins are all joined to each other"),
        "button-one-side": t(
            "{ref} is always closed: its pins {pin} are one side of it inside. Use two in "
            "opposite corners"
        ),
        "regulator-backwards": t(
            "{ref} has the supply on its output and not on its input: check which way "
            "round it is"
        ),
        "lcd-faint": t(
            "{ref} is too faint to read: its contrast pin has {volts:.1f} V on it, and wants "
            "less than {limit:.1f} V"
        ),
        "display-starved": t(
            "{ref} gets {volts:.1f} V and is too faint to read under about {limit:.1f} V"
        ),
        "led-reversed": t("{ref} has {volts:.1f} V across it backwards; an LED takes about 5 V"),
        "over-current": t("{ref} carries {amps:.0f} mA; it is rated for {limit:.0f} mA"),
        "over-power": t("{ref} turns {watts:.2f} W into heat; it is made for {limit:.2f} W"),
        "capacitor-reversed": t("{ref} is charged backwards, {volts:.1f} V the wrong way round"),
        "capacitor-overvoltage": t("{ref} has {volts:.1f} V on it and is rated for {limit:.0f} V"),
        "breakdown": t(
            "{ref} has {volts:.0f} V across it and breaks down; it is rated for {limit:.0f} V"
        ),
        "gate-overvoltage": t("{ref} has {volts:.0f} V on its gate; most take {limit:.0f} V"),
        "gate-too-low": t(
            "{ref} gets only {volts:.1f} V on its SIG, and its MOSFET is made for 10: it"
            " may hardly turn its load on. Give it 5 V, or take a module with a logic-level MOSFET"
        ),
        "regulator-set-high": t(
            "{ref} is set for {output:.1f} V and gets only {volts:.1f} V: set it lower, or feed it {limit:.1f} V or more"
        ),
        "regulator-dropout": t(
            "{ref} gets {volts:.1f} V and needs {limit:.1f} V to hold its output"
        ),
        "coil-diode-backwards": t(
            "{ref} is in backwards across {pin}: the current runs through it and past {pin}. "
            "Its band goes to the plus side"),
        "zener-backwards": t(
            "{ref} is in backwards: it holds {volts:.1f} V, as any diode does, and not its own voltage. "
            "Its band goes to the plus side"),
        "base-over-current": t(
            "{ref}'s base takes {amps:.0f} mA: it needs a resistor in front of it, or a larger one"),
        "output-needs-pull-up": t(
            "{ref} pin {pin} only ever pulls its wire down, and nothing brings it up: "
            "join it to the supply through a resistor"),
        "stays-on": t(
            "{ref} stays on: it switches {volts:.0f} V, and {pin} goes up to {limit:.1f} V only, "
            "which does not turn it off"),
        "timer-never-empties": t(
            "{ref} pin {pin} is joined to nothing: it is what empties the capacitor, "
            "so the timer goes once and stops"),
        "regulator-legs": t(
            "{ref} has the supply on its {pin} leg and none on its input: "
            "its legs may be in another order than you took them for"),
        "rail-unfed": t(
            "{pin} is fed by nothing: no battery, connector or regulator is joined to it, "
            "so what is on it has no power"),
        "supply-on-wrong-pin": t(
            "{ref} gets no power: the supply is on its pin {pin} instead of its supply pin"),
        "ground-on-wrong-pin": t(
            "{ref} has no ground: the ground is on its pin {pin} instead of its ground pin"),
        "control-on-load": t(
            "{ref} cannot switch: what it is to switch is on its {pin}, where the signal should go"),
        "pnp-for-npn": t(
            "{ref} is a PNP transistor, and an NPN one is wanted here: its emitter is on the ground"),
        "pmos-for-nmos": t(
            "{ref} is a P-channel MOSFET, and an N-channel one is wanted here: its source is on the ground"),
        "control-on-ground": t(
            "{ref} never switches on: its {pin} is joined to the ground, and the signal goes to another of its legs"),
        "transistor-backwards": t(
            "{ref} runs backwards and hardly amplifies: check that its collector and emitter "
            "are not swapped"
        ),
        "mosfet-backwards": t(
            "{ref} conducts while it is off, through the diode inside it: check that its drain "
            "and source are not swapped"
        ),
        "regulator-pushed": t(
            "{ref} makes {limit:.1f} V and has {volts:.1f} V on its output: another supply is "
            "joined there"
        ),
        "regulator-limit": t("{ref} is at its current limit, {limit:.0f} mA"),
        "over-voltage": t("{ref} is supplied with {volts:.1f} V; it takes {limit:.1f} V at most"),
        "supply-reversed": t("{ref} is supplied backwards, {volts:.1f} V the wrong way round"),
        "lock-held": t(
            "{ref} has been held open for more than 10 seconds. A lock like this is made for 1 to "
            "10 seconds at a time and gets hot after that: let it go as soon as the door is open"
        ),
        "coil-overvoltage": t(
            "{ref}'s coil has {volts:.1f} V on it; it is made for {limit:.1f} V at most"
        ),
        "supply-overload": t("The supply {ref} gives {amps:.0f} mA: look for a short circuit"),
        "pin-overload": t(
            "{ref} pin {pin} would have to give {amps:.0f} mA; most pins give {limit:.0f} mA"
        ),
        "pin-overvoltage": t(
            "{ref} pin {pin} has {volts:.1f} V on it; it takes {limit:.1f} V at most"
        ),
        "chip-i2c": t("{ref}'s program uses I2C: the bus works, but nothing on it answers"),
        "chip-i2c-nobody": t(
            "{ref}'s program calls I2C address 0x{address:02X} and nobody answers: no part on these wires can be there"),
        "i2c-wire-missing": t(
            "{ref} does not answer on I2C: its {pin} goes to no pin of the chip"),
        "i2c-no-power": t(
            "{ref} does not answer on I2C: it has no power"),
        "i2c-low-supply": t(
            "{ref} does not answer on I2C: its supply is too low for it"),
        "i2c-converter-off": t(
            "{ref} does not answer on I2C: {pin}, which its wires go through, has no power"),
        "i2c-held-off": t(
            "{ref} does not answer on I2C: its {pin} pin keeps it off"),
        "spi-wire-missing": t(
            "{ref} hears nothing on SPI: its {pin} goes to no pin of the chip"),
        "spi-wrong-pins": t(
            "{ref} hears nothing on SPI: the chip's SPI is on other pins ({pin})"),
        "spi-no-power": t(
            "{ref} hears nothing on SPI: it has no power"),
        "spi-low-supply": t(
            "{ref} hears nothing on SPI: its supply is too low for it"),
        "spi-held-off": t(
            "{ref} hears nothing on SPI: its {pin} pin keeps it off"),
        "spi-never-selected": t(
            "{ref} hears nothing on SPI: the program never pulls its {pin} low"),
        "chip-i2c-address": t(
            "{ref}'s program calls I2C address 0x{address:02X} and nobody answers: {pin} is at "
            "0x{limit:02X}"
        ),
        "chip-i2c-pins": t(
            "{ref}'s program uses I2C and nobody answers: {pin}'s SDA and SCL are not on the two pins the "
            "program uses"
        ),
        "chip-i2c-channel": t(
            "{ref}'s program calls I2C address 0x{address:02X} and nobody answers: {pin} is there, but "
            "on channel {limit} of a multiplexer, which the program has not opened"
        ),
        "output-driven": t(
            "{ref}'s {pin} gives a signal, but the program drives that wire itself: two wires may "
            "have changed places, or two pin numbers in the program"
        ),
        "grounds-apart": t("{ref} and {pin} cannot understand each other: their grounds are not joined"),
        "i2c-crossed": t("{ref}'s SDA and SCL are the wrong way round: swap the two wires"),
        "chip-spi-slave": t(
            "{ref}'s program waits to be spoken to over SPI: only the other end of SPI is simulated"
        ),
        "chip-timer-clock-pin": t(
            "{ref}'s program counts pulses on a timer's clock pin, which is not simulated"
        ),
        "chip-timer-sync": t(
            "{ref}'s program holds its timers' prescaler, which is not simulated"
        ),
        "chip-timer-crystal": t(
            "{ref}'s program runs a timer from its own crystal, which is not simulated"
        ),
        "chip-comparator": t(
            "{ref}'s program uses the analog comparator, which is not simulated"
        ),
        "chip-adc-trigger": t(
            "{ref}'s program has the analog input started by a timer or a pin, which is not "
            "simulated"
        ),
        "chip-adc-reference": t(
            "{ref}'s program chose an analog reference the chip does not have"
        ),
        "chip-serial-synchronous": t(
            "{ref}'s program uses its serial port as SPI, which is not simulated"
        ),
        "chip-eeprom-interrupt": t(
            "{ref}'s program waits for an EEPROM interrupt, which is not simulated"
        ),
        "chip-flash-writing": t(
            "{ref}'s program writes to its own flash, which is not simulated"
        ),
        "program-blank": t(
            "{ref}'s program ran past its own end into empty flash, and stopped"
        ),
        "program-instruction": t(
            "{ref}'s program reached an instruction the chip does not have, and stopped"
        ),
        "program-register": t(
            "{ref}'s program reached a processor register by its address, which is not "
            "simulated, and stopped"
        ),
        "program-writes-flash": t(
            "{ref}'s program writes to its own flash, which is not simulated, and stopped"
        ),
        "floating-input": t(
            "{ref} pin {pin} is an input connected to nothing: a real one drifts"
        ),
        "no-supply": t(
            "Nothing powers this circuit: no battery, power connector or supply net was found"
        ),
        "no-ground": t(
            "There is no ground net, so voltages are measured from the supply's minus"
        ),
        "lost": t("The simulation could not follow the circuit past this moment"),
    }


#: The states somebody beside the board would see or hear, which are said on the part itself. A
#: lit LED is not one, for it glows, and neither is a transistor that conducts.
DOES = frozenset({
    "energised", "sounding", "turning", "forwards", "backwards", "playing", "charging",
    "unlocked", "valve-open", "shaking", "pumping",
})


#: How far a fan's blades are drawn on in a second of the run: at their own speed they are a blur.
SPINS_DEGREES = 720


def _rpm(turns: float) -> str:
    """A motor's speed, to the hundred: what is below that is another motor's anyway."""
    return t("{number} rpm").format(number=max(int(round(turns, -2)), 100))


def _pulled(kind: str, reading: Reading) -> str:
    """Which relays of a board with several are pulled in, or switches of a block closed, after
    the word for it."""
    numbers = [str(number) for number, _, _ in reading.channels] if kind in ("relay", "switch") else []
    return " · " + ", ".join(numbers) if numbers else ""


def states() -> dict[str, str]:
    """``simparts.STATES`` in the window's language."""
    return {
        "lit": t("lit"),
        "dark": t("dark"),
        "conducting": t("conducting"),
        "off": t("cut off"),
        "saturated": t("fully on"),
        "closed": t("closed"),
        "open": t("open"),
        "energised": t("pulled in"),
        "released": t("released"),
        "high": t("output high"),
        "low": t("output low"),
        "sounding": t("sounding"),
        "silent": t("silent"),
        "unpowered": t("no power"),
        "regulating": t("regulating"),
        "dropping-out": t("dropping out"),
        "breakdown": t("breaking down"),
        "running": t("running its program"),
        "in-reset": t("held in reset"),
        "stopped": t("program stopped"),
        "turning": t("turning"),
        "shaking": t("shaking"),
        "pumping": t("pumping"),
        "forwards": t("forwards"),
        "backwards": t("backwards"),
        "braking": t("braking"),
        "still": t("standing still"),
        "charging": t("charging the cell"),
        "playing": t("playing"),
        "paused": t("paused"),
        "listening": t("listening"),
        "unlocked": t("unlocked"),
        "locked": t("locked"),
        "valve-open": t("open, water runs"),
        "valve-shut": t("shut, no water runs"),
    }


def refusals() -> dict[str, str]:
    """Why a file is not a program for the chip (``avr.HexError``), in the window's language."""
    return {
        "hex-not": t("{name} is not an Intel HEX file: line {line} cannot be read."),
        "hex-damaged": t("{name} is damaged: the checksum of line {line} is wrong."),
        "hex-too-big": t(
            "{name} is for a bigger chip: line {line} is past the end of an ATmega328P's memory."
        ),
        "hex-cut": t("{name} is cut short: its last line is missing. Copy or build it again."),
        "hex-empty": t("{name} has no program in it."),
    }


def drive_kinds() -> dict[DriveKind, str]:
    """``simulation.DRIVE_KINDS`` in the window's language."""
    return {
        "open": t("Not driven"),
        "low": t("Low"),
        "high": t("High"),
        "pullup": t("Input with pull-up"),
        "square": t("Square wave"),
        "sine": t("Sine wave"),
    }


_PREFIXES = ((1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n"))


class _WithComma(float):
    def __format__(self, spec: str) -> str:
        return super().__format__(spec).replace(".", ",")


def said_fields(finding: SimFinding) -> dict[str, object]:
    """``message_fields`` for a sentence in the window's language. A Turkish one has a comma in its
    numbers, as the ones that are written out in it do; what a meter shows keeps the point."""
    fields = message_fields(finding)
    if language() != "tr":
        return fields
    return {name: _WithComma(value) if isinstance(value, float) else value for name, value in fields.items()}


def amount(value: float, unit: str) -> str:
    """A number a meter would show: three figures and the prefix that keeps them short.
    Under ten microvolts or a nanoamp is the solver's own dust, and zero."""
    size = abs(value)
    if size < (1e-5 if unit == "V" else 1e-9):
        return f"0 {unit}"
    scale, prefix = next(
        ((s, p) for s, p in _PREFIXES if size >= s * 0.9995), _PREFIXES[-1]
    )
    shown = value / scale
    figures = 2 if abs(shown) < 9.995 else 1 if abs(shown) < 99.95 else 0
    return f"{shown:.{figures}f} {prefix}{unit}"


def window_label(seconds: float) -> str:
    """A width of time, and how fast the run then goes against the clock on the wall."""
    width = t("{n} min").format(n=round(seconds / 60)) if seconds >= 60 else amount_of_time(seconds)
    rate = run_rate(seconds)
    if rate == 1:
        pace = t("real time")
    elif rate > 1:
        pace = t("{n}× faster").format(n=round(rate))
    else:
        pace = t("{n}× slower").format(n=round(1 / rate))
    return f"{width} · {pace}"


def amount_of_time(seconds: float) -> str:
    for scale, unit in ((1.0, "s"), (1e-3, "ms"), (1e-6, "µs")):
        if seconds >= scale * 0.9995:
            return f"{seconds / scale:.3g} {unit}"
    return f"{seconds / 1e-6:.3g} µs"


def run_rate(window: float) -> float:
    """Simulated seconds to a real one."""
    return window / SWEEP_S


@dataclass(frozen=True, slots=True)
class Lane:
    name: str
    node: int
    uncertain: bool


class Scope(QWidget):
    """The traces, one above the other on one clock.

    A lane to a signal rather than all of them over one another: a board's signals share the
    same two rails, so four traces in one frame lie on top of each other, and then only a
    colour says which is which."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        #: How long the last frame took to draw.
        self.paint_seconds = 0.0
        self.setMinimumHeight(150)
        self.setMouseTracking(True)
        #: Each display in it, as it is seen.
        self._displays: dict[str, Display] = {}
        #: The blocks of switches: each one's controls, and its levers drawn on the board.
        self._blocks: dict[str, list[Control]] = {}
        self._sliders: dict[str, Sliders] = {}
        self.simulation: Simulation | None = None
        self.lanes: list[Lane] = []
        self._pointer: float | None = None
        #: The cursors put down, as times of the run, and what the widget last drew between.
        self.cursors: list[float] = []
        self._plot = QRectF()
        self._start = 0.0
        self.setToolTip(
            t(
                "Click to put a cursor here, and again for a second one: the time and the "
                "voltage between them are shown. A third click takes them away."
            )
        )

    def sizeHint(self) -> QSize:
        return QSize(560, 280)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self._pointer = event.position().x()
        self.update()

    def leaveEvent(self, event: object) -> None:
        self._pointer = None
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        x = event.position().x()
        plot = self._plot
        if event.button() != Qt.MouseButton.LeftButton or self.simulation is None:
            return
        if len(self.cursors) == 2:
            self.cursors = []
        elif plot.width() > 0 and plot.left() <= x <= plot.right():
            at = self._start + (x - plot.left()) / plot.width() * self.simulation.window
            self.cursors.append(at)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        began = perf_counter()
        self._paint()
        self.paint_seconds = perf_counter() - began

    def _paint(self) -> None:
        k = theme.ACTIVE
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(k.bg_input))
        simulation = self.simulation
        if simulation is None or not self.lanes:
            painter.setPen(QColor(k.text_tertiary))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             t("Tick a net below to see its trace"))
            return
        metrics = painter.fontMetrics()
        foot = metrics.height() + 6
        axis = metrics.horizontalAdvance("-00.0 V") + 10
        plot = QRectF(axis, 0, max(20.0, self.width() - axis - 8), self.height() - foot)
        window = simulation.window
        start = max(0.0, simulation.time - window)
        trace = shown_from(start, simulation.trace)
        self._plot, self._start = plot, start
        self.cursors = [at for at in self.cursors if start <= at <= simulation.time]

        def across(at: float) -> float:
            return plot.left() + (at - start) / window * plot.width()

        grid = QPen(QColor(k.border), 1)
        painter.setPen(grid)
        for tenth in range(0, 11, 2):
            x = plot.left() + plot.width() * tenth / 10
            painter.drawLine(QPointF(x, 0), QPointF(x, plot.bottom()))
        painter.setPen(QColor(k.text_tertiary))
        painter.drawText(
            QRectF(plot.left(), plot.bottom(), plot.width(), foot),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            t("{time} per division").format(time=amount_of_time(window / 5)),
        )
        looked = None
        if self._pointer is not None and trace and plot.left() <= self._pointer <= plot.right():
            at = start + (self._pointer - plot.left()) / plot.width() * window
            if trace[0][0] <= at <= trace[-1][0]:
                looked = min(trace, key=lambda sample: abs(sample[0] - at))
        # The pointer is the second cursor until there is one.
        marks = [min(trace, key=lambda sample: abs(sample[0] - at)) for at in self.cursors]
        if looked is not None and len(marks) < 2:
            marks.append(looked)
        if marks:
            times = "  →  ".join(amount_of_time(at) if at else "0 s" for at, _ in marks)
            if len(marks) == 2 and (span := abs(marks[1][0] - marks[0][0])) > 0:
                times += f"    Δt {amount_of_time(span)}    1/Δt {amount(1 / span, 'Hz')}"
            painter.drawText(
                QRectF(plot.left(), plot.bottom(), plot.width(), foot),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, times,
            )
        height = plot.height() / len(self.lanes)
        for row, lane in enumerate(self.lanes):
            box = QRectF(plot.left(), row * height, plot.width(), height)
            self._paint_lane(painter, box, axis, lane, trace, start, across, marks)
        painter.setPen(QPen(QColor(k.text_secondary), 1))
        for at in self.cursors:
            painter.drawLine(QPointF(across(at), 0), QPointF(across(at), plot.bottom()))
        if looked is not None:
            painter.setPen(QPen(QColor(k.text_secondary), 1, Qt.PenStyle.DashLine))
            x = across(looked[0])
            painter.drawLine(QPointF(x, 0), QPointF(x, plot.bottom()))

    def _paint_lane(
        self,
        painter: QPainter,
        box: QRectF,
        axis: float,
        lane: Lane,
        trace: Sequence[tuple[float, tuple[float, ...]]],
        start: float,
        across: Callable[[float], float],
        marks: Sequence[tuple[float, tuple[float, ...]]],
    ) -> None:
        k = theme.ACTIVE
        assert self.simulation is not None
        painter.setPen(QPen(QColor(k.border_strong), 1))
        painter.drawLine(QPointF(0, box.bottom()), QPointF(box.right(), box.bottom()))
        values = [v[lane.node] for _, v in trace]
        # Samples left out of the trace are part of what the lane has to hold: a pulse shorter
        # than a pixel, scaled by the samples round it, was drawn over the lane above.
        bands = [
            (at, lower[lane.node], higher[lane.node])
            for at, lower, higher in self.simulation.folds if at >= start
        ]
        low, high = scale_of([*values, *(v for _, *ends in bands for v in ends)])
        line = painter.fontMetrics().height()
        inner = box.adjusted(0, line + 4, 0, -5)

        def up(volts: float) -> float:
            return inner.bottom() - (volts - low) / (high - low) * inner.height()

        painter.setPen(QColor(k.text_tertiary))
        right = Qt.AlignmentFlag.AlignRight
        middle = Qt.AlignmentFlag.AlignVCenter
        painter.drawText(QRectF(0, inner.top() - line / 2, axis - 5, line), right | middle,
                         f"{high:g} V")
        if inner.height() > line * 1.6:
            painter.drawText(QRectF(0, inner.bottom() - line * 0.75, axis - 5, line),
                             right | middle, f"{low:g} V")
        if low < 0 < high:
            painter.setPen(QPen(QColor(k.border), 1))
            painter.drawLine(QPointF(box.left(), up(0)), QPointF(box.right(), up(0)))

        left = box.left()
        points = [
            QPointF(max(left, across(trace[at][0])), up(values[at]))
            for at in corners_of(values, (high - low) / max(1.0, inner.height()) / 10)
        ]
        painter.setPen(QPen(QColor(k.accent), 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(QPolygonF(points))
        # What went by between two samples, so that a wave too fast to draw is a band.
        for at, least, most in bands:
            if most - least > (high - low) * 0.02:
                painter.drawLine(QPointF(across(at), up(least)), QPointF(across(at), up(most)))

        read = [v[lane.node] for _, v in marks] or values[-1:] or [0.0]
        said = f"{lane.name}{' ?' if lane.uncertain else ''}   "
        said += "  →  ".join(amount(volts, "V") for volts in read)
        if len(read) == 2:
            said += f"   Δ {amount(read[1] - read[0], 'V')}"
        hertz = self.simulation.frequency(lane.node)
        if hertz is not None:
            said += f"   {amount(hertz, 'Hz')}"
        painter.setPen(QColor(k.text))
        painter.drawText(QRectF(box.left() + 6, box.top() + 2, box.width() - 12, line),
                         Qt.AlignmentFlag.AlignLeft | middle, said)


def corners_of(values: Sequence[float], step: float) -> list[int]:
    """Which samples a line through all of them needs: not the ones inside a level stretch,
    level being to the nearest ``step``. Most of a logic signal is levels, and thousands of
    points along them took longer to draw than the circuit took to run."""
    if not values:
        return []
    levels = [round(value / step) for value in values]
    inside = zip(levels, levels[1:], levels[2:], strict=False)
    kept = [k for k, (a, b, c) in enumerate(inside, 1) if a != b or b != c]
    return [0, *kept, len(values) - 1] if len(values) > 1 else [0]


def shown_from(
    start: float, trace: Iterable[tuple[float, tuple[float, ...]]]
) -> list[tuple[float, tuple[float, ...]]]:
    """The samples from ``start`` on, and the one before it for the line to come in from. The
    run keeps a little more than the window shows, and all of that drawn at the left edge was
    a stroke there for every pulse that had just gone out of sight."""
    kept = list(trace)
    first = next((k for k, (at, _) in enumerate(kept) if at >= start), len(kept))
    return kept[max(0, first - 1):]


def scale_of(values: Sequence[float]) -> tuple[float, float]:
    """The voltages a lane runs between: round ones, with nought in it, so that a rail reads as
    a rail and a flat line is not blown up into noise."""
    low, high = min(values, default=0.0), max(values, default=0.0)
    reach = max(abs(low), abs(high), 0.05) * 1.02
    step = 10.0 ** math.floor(math.log10(reach))
    top = next(m * step for m in (1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0) if m * step >= reach)
    floor = -top if low < -top * 0.01 else 0.0
    return floor, top if high > top * 0.01 or floor == 0.0 else 0.0


#: Under the board in its picture: the colours' scale and the switch for them.
BAND_PX = 34


class BoardPicture(QGraphicsView):
    """The board as the editor draws it, with its LEDs glowing, its buttons to press and its
    copper live.

    The board itself does not change while it runs, and drawing its parts takes longer than
    everything that does. So it is drawn once, into two pictures -- what lies under the parts,
    and the parts -- and each frame is those with the moving things between and over them."""

    pressed = Signal(str)
    released = Signal(str)
    #: The hole under the pointer, or None; and one clicked where there is nothing to press.
    pointed = Signal(object)
    probed = Signal(object)
    #: The part under the pointer, or "", where it is not on a hole of the circuit; and one
    #: clicked there.
    part_pointed = Signal(str)
    part_picked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
        )
        self.setFrameShape(QFrame.Shape.NoFrame)
        # A picture: nothing in it is selected or moved.
        self.setInteractive(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setMinimumSize(260, 200)
        self.board_scene: BoardScene | None = None
        #: The parts a press does something to.
        self.live: set[str] = set()
        #: The ones with several switches of their own: each is worked where its pins are.
        self.blocks: set[str] = set()
        #: The holes there is something to read in: elsewhere the part over a hole is meant.
        self.wired: set[tuple[int, int]] = set()
        #: Reference -> what to put on it: "!" on one in trouble, "?" on one left out.
        self.marks: dict[str, str] = {}
        #: Reference -> what it is doing, in a word.
        self.doing: dict[str, str] = {}
        #: Holes ringed for somebody to look at on the real board.
        self.places: tuple[HoleCoord, ...] = ()
        #: The hole the meter's red probe goes on.
        self.probe: HoleCoord | None = None
        #: The parts drawn beside the board where they are not on it.
        self._beside: set[str] = set()
        self._drawn_from: tuple[PerfDocument, FootprintLookup] | None = None
        self._part = ""
        self.glows: dict[str, QGraphicsEllipseItem] = {}
        self.displays: dict[str, DisplayItem] = {}
        self._held = ""
        self._ring: QGraphicsEllipseItem | None = None
        self._at: HoleCoord | None = None
        self._corner: QWidget | None = None
        self.live_copper: LiveCopper | None = None
        self._copper: QPixmap | None = None
        #: How long the last frame took to draw.
        self.paint_seconds = 0.0
        #: What the ends of the colours are called.
        self.scale_ends = ("", "")
        self._drawn: tuple[tuple[object, ...], QPixmap, QPixmap] | None = None

    def set_corner(self, widget: QWidget) -> None:
        """Keep ``widget`` in the bottom right corner, in the band under the board."""
        widget.setParent(self)
        self._corner = widget
        self._place_corner()

    def _place_corner(self) -> None:
        # The drawing's picture has it while it is the drawing that is shown.
        if self._corner is not None and self._corner.parent() is self:
            self._corner.adjustSize()
            self._corner.move(
                self.width() - self._corner.width() - theme.SPACE["sm"],
                self.height() - (BAND_PX + self._corner.height()) // 2,
            )

    def show_live(self, live: LiveCopper | None) -> None:
        self.live_copper = live
        self.viewport().update()

    # -- drawing it --------------------------------------------------------

    def _pictures(self) -> tuple[QPixmap, QPixmap]:
        scene = self.board_scene
        assert scene is not None
        port = self.viewport()
        key = (id(scene), port.size().toTuple(), port.devicePixelRatioF(), self.transform())
        if self._drawn is None or self._drawn[0] != key:
            moving: set[QGraphicsItem | None] = {
                self._ring, *self.glows.values(), *self.displays.values(), *self._turning()
            }
            still = [
                item for item in scene.items(Qt.SortOrder.AscendingOrder)
                if item.isVisible() and item not in moving
            ]
            parts = min((i.zValue() for i in scene.component_items.values()), default=0.0)

            def over(item: QGraphicsItem) -> bool:
                return item.topLevelItem().zValue() >= parts

            under = self._picture([i for i in still if not over(i)])
            under_ink = QPainter(under)
            under_ink.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOver)
            under_ink.fillRect(port.rect(), scene.backgroundBrush())
            under_ink.end()
            self._drawn = (key, under, self._picture([i for i in still if over(i)]))
        return self._drawn[1], self._drawn[2]

    def _turning(self) -> list[OffBoardItem]:
        """What moves beside the board, and so is drawn anew each time: a servo with its arm, a fan."""
        scene = self.board_scene
        return [] if scene is None else [
            thing for thing in scene.off_board_items.values() if thing.art.arm is not None]

    def _picture(self, items: Sequence[QGraphicsItem]) -> QPixmap:
        port = self.viewport()
        ratio = port.devicePixelRatioF()
        made = QPixmap(port.size() * ratio)
        made.setDevicePixelRatio(ratio)
        made.fill(Qt.GlobalColor.transparent)
        painter = QPainter(made)
        painter.setRenderHints(self.renderHints())
        for item in items:
            self._paint_item(painter, item)
        painter.end()
        return made

    def _drawn_copper(self, live: LiveCopper, like: QPixmap) -> QPixmap:
        """The live copper by itself, as big as ``like``: laid down twice, drawn once."""
        if self._copper is None or self._copper.size() != like.size():
            self._copper = QPixmap(like.size())
            self._copper.setDevicePixelRatio(like.devicePixelRatio())
        self._copper.fill(Qt.GlobalColor.transparent)
        painter = QPainter(self._copper)
        painter.setRenderHints(self.renderHints())
        painter.setTransform(self.viewportTransform())
        live.paint(painter, moving=motion.enabled())
        painter.end()
        return self._copper

    def _paint_item(self, painter: QPainter, item: QGraphicsItem) -> None:
        option = QStyleOptionGraphicsItem()
        option.exposedRect = item.boundingRect()
        painter.save()
        painter.setTransform(item.deviceTransform(self.viewportTransform()))
        painter.setOpacity(item.effectiveOpacity())
        item.paint(painter, option, None)
        painter.restore()

    def paintEvent(self, event: QPaintEvent) -> None:
        if self.board_scene is None:
            super().paintEvent(event)
            return
        began = perf_counter()
        under, parts = self._pictures()
        painter = QPainter(self.viewport())
        painter.setRenderHints(self.renderHints())
        painter.drawPixmap(0, 0, under)
        live = self.live_copper
        copper = None if live is None else self._drawn_copper(live, under)
        if copper is not None:
            painter.drawPixmap(0, 0, copper)
        painter.drawPixmap(0, 0, parts)
        if copper is not None:
            # Copper goes on under a part: seen through it, as faintly as an X-ray.
            painter.setOpacity(0.28)
            painter.drawPixmap(0, 0, copper)
            painter.setOpacity(1.0)
        for item in (*self._turning(), *self.displays.values(), *self.glows.values(), self._ring):
            if item is not None and item.isVisible():
                self._paint_item(painter, item)
        self._paint_marks(painter)
        self._paint_places(painter)
        if live is not None and live.highest > 0:
            port = self.viewport().rect()
            band = QRectF(port.left(), port.bottom() - BAND_PX, port.width(), BAND_PX)
            paint_scale(painter, band, *self.scale_ends, self.font())
        painter.end()
        self.paint_seconds = perf_counter() - began

    def show_beside(self, refs: set[str]) -> None:
        """Draw these of the parts off the board beside it: the ones that light up or can be
        pressed. A battery would only make the board smaller."""
        if refs == self._beside:
            return
        self._beside = refs
        scene = self.board_scene
        if scene is not None and self._drawn_from is not None and any(
            stands_off_board(item.comp, item.fp) for item in scene.component_items.values()
        ):
            self.show_board(*self._drawn_from)

    def _stand_beside(self, scene: BoardScene) -> None:
        if not any(
            item.comp.ref in self._beside and stands_off_board(item.comp, item.fp)
            for item in scene.component_items.values()
        ):
            return
        area = scene.sceneRect()
        scene.set_show_off_board(True)
        for comp_id, thing in list(scene.off_board_items.items()):
            if thing.comp.ref in self._beside:
                area = area.united(thing.sceneBoundingRect().adjusted(-3.0, -3.0, 3.0, 3.0))
                continue
            scene.removeItem(thing)
            del scene.off_board_items[comp_id]
            scene.component_items[comp_id].leads_carry_on = False
        scene.setSceneRect(area)

    def _outline(self, item: ComponentItem) -> QPolygonF:
        """A part's outline on the scene: beside the board, that of the thing its wires go to."""
        assert self.board_scene is not None
        thing = self.board_scene.off_board_items.get(item.comp.id)
        if thing is not None:
            return thing.mapToScene(thing.shape().boundingRect())
        return item.mapToScene(item._local_outline())

    def _paint_marks(self, painter: QPainter) -> None:
        scene = self.board_scene
        assert scene is not None
        taken: list[QRectF] = []
        for item in scene.component_items.values():
            ref = item.comp.ref
            mark, word = self.marks.get(ref, ""), self.doing.get(ref, "")
            if not mark and not word and ref != self._part:
                continue
            outline = self.mapFromScene(self._outline(item))
            if ref == self._part:
                painter.setPen(QPen(QColor(theme.ACTIVE.accent), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolygon(outline)
            box, port = QRectF(outline.boundingRect()), QRectF(self.viewport().rect())
            if word:
                paint_doing(painter, word, box, port, self.font(), taken)
            if mark:
                paint_mark(painter, mark, box, port, self.font())

    def look_at(self, holes: Sequence[HoleCoord], probe: HoleCoord | None = None) -> None:
        """Ring these holes in red, and in the selection's blue where a probe goes."""
        if (tuple(holes), probe) != (self.places, self.probe):
            self.places, self.probe = tuple(holes), probe
            self.viewport().update()

    def _paint_places(self, painter: QPainter) -> None:
        scene = self.board_scene
        if scene is None:
            return
        ringed = [(hole, theme.CANVAS_ERROR) for hole in self.places]
        if self.probe is not None and self.probe not in self.places:
            ringed.insert(0, (self.probe, theme.CANVAS_SELECTED))
        board = scene.document.board
        # Never smaller than can be seen on a board of forty rows.
        reach = max(7.0, board.pitch * 0.75 * self.transform().m11())
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for hole, colour in ringed:
            middle = QPointF(self.mapFromScene(hole_to_screen(hole, board, scene.side)))
            for width, ink in ((5.0, QColor(0, 0, 0, 150)), (2.5, QColor(colour))):
                painter.setPen(QPen(ink, width))
                painter.drawEllipse(middle, reach, reach)

    def set_marks(self, marks: dict[str, str]) -> None:
        if marks != self.marks:
            self.marks = marks
            self.viewport().update()

    def set_doing(self, doing: dict[str, str]) -> None:
        if doing != self.doing:
            self.doing = doing
            self.viewport().update()

    def show_board(self, doc: PerfDocument, lookup: FootprintLookup) -> None:
        old = self.board_scene
        scene = BoardScene(
            doc, lookup, show_ratsnest=False, show_rulers=False, show_pin_names=False
        )
        self._stand_beside(scene)
        self._drawn_from = (doc, lookup)
        scene.setParent(self)
        self.board_scene = scene
        self.live_copper = None
        self._drawn = None
        self.glows = {}
        self.displays = {}
        self._ring = None
        self._at = None
        if self._part:
            self._part = ""
            self.part_pointed.emit("")
        self.setScene(scene)
        if old is not None:
            old.deleteLater()
        self._fit()

    def set_lamps(
        self, lamps: dict[str, tuple[float, str]], each: Mapping[str, Mapping[str, float]] = MappingProxyType({}),
    ) -> None:
        """Reference -> how brightly it glows, and in what colour. ``each`` is how brightly every
        lamp of one with several does, by its name, for a drawing that says where they are."""
        scene = self.board_scene
        if scene is None:
            return
        for item in scene.component_items.values():
            lamp = lamps.get(item.comp.ref)
            if lamp is None:
                continue
            level, colour = lamp
            thing = scene.off_board_items.get(item.comp.id)
            if thing is not None and thing.art.lamps:
                for name, place in thing.art.lamps.items():
                    self._glow(f"{item.comp.ref} {name}", each.get(item.comp.ref, {}).get(name, 0.0), colour,
                               partial(self._lamp_of, thing, place))
            elif thing is not None:
                self._glow(item.comp.ref, level, colour, partial(self._lamp_of, thing, thing.art.lamp))
            else:
                self._glow(item.comp.ref, level, colour, partial(self._middle_of, item))

    def _middle_of(self, item: ComponentItem) -> tuple[QPointF, float]:
        body = self._outline(item).boundingRect()
        return body.center(), min(body.width(), body.height())

    @staticmethod
    def _lamp_of(thing: OffBoardItem, place: tuple[float, float, float] | None) -> tuple[QPointF, float]:
        """Where a lamp of a thing beside the board is, and how far across: all of it where its
        drawing does not say."""
        if place is None:
            return thing.pos(), min(thing.art.size)
        x, y, across = place
        return QTransform().rotate(thing.turn).map(QPointF(x, y)) + thing.pos(), across

    def _glow(self, key: str, level: float, colour: str, place: Callable[[], tuple[QPointF, float]]) -> None:
        glow = self.glows.get(key)
        if glow is None:
            assert self.board_scene is not None
            centre, across = place()
            reach = max(4.0, across * 1.1)
            glow = QGraphicsEllipseItem(centre.x() - reach, centre.y() - reach, 2 * reach, 2 * reach)
            glow.setPen(QPen(Qt.PenStyle.NoPen))
            glow.setZValue(1000)
            self.board_scene.addItem(glow)
            self.glows[key] = glow
        glow.setVisible(level > 0.004)
        glow.setOpacity(glow_opacity(level))
        if glow.data(0) != colour:
            glow.setData(0, colour)
            rect = glow.rect()
            glow.setBrush(glow_brush(rect.center(), rect.width() / 2, colour))

    def set_displays(self, displays: dict[str, Display]) -> None:
        """Reference -> what it shows."""
        scene = self.board_scene
        if scene is None:
            return
        for item in scene.component_items.values():
            display = displays.get(item.comp.ref)
            if display is None:
                continue
            made = self.displays.get(item.comp.ref)
            if made is None or made.display is not display:
                if made is not None:
                    scene.removeItem(made)
                made = display_over(item, display, scene.off_board_items.get(item.comp.id))
                if made is None:
                    continue
                scene.addItem(made)
                self.displays[item.comp.ref] = made
            made.update()

    def set_turned(self, simulation: Simulation) -> None:
        """Turn the arm of each servo beside the board as far as it is, in whole degrees: less
        than one is nothing anybody would see, and each is painted again. A lock's bolt is in or
        out: 1 or 0. A fan's blades go round while it runs, slowly enough to be seen, and stay
        where they were when it stops."""
        scene = self.board_scene
        for thing in scene.off_board_items.values() if scene is not None else ():
            reading = simulation.reading(thing.comp.ref)
            if (arm := thing.art.arm) is not None and arm.spins:
                if reading is not None and reading.state == "turning" and motion.enabled():
                    thing.set_degrees(float(round(simulation.time * SPINS_DEGREES) % 360))
                continue
            turned = None
            if reading is not None:
                turned = {"locked": 0.0, "unlocked": 1.0}.get(reading.state, reading.turned)
            thing.set_degrees(None if turned is None else float(round(turned)))

    def _part_at(self, event: QMouseEvent, *, live: bool) -> str:
        """The part there, the smallest of several; with ``live``, one to press."""
        scene = self.board_scene
        if scene is None:
            return ""
        point = self.mapToScene(event.position().toPoint())
        there = [
            item for item in scene.component_items.values()
            if (item.comp.ref in self.live or not live)
            and (item.contains(item.mapFromScene(point))
                 or self._outline(item).containsPoint(point, Qt.FillRule.OddEvenFill))
        ]
        if not there:
            return ""
        size = [(box.width() * box.height(), k) for k, item in enumerate(there)
                for box in (self._outline(item).boundingRect(),)]
        return there[min(size)[1]].comp.ref

    def _switch_at(self, ref: str, event: QMouseEvent) -> str:
        """What is worked by a press there on that part: it, or one switch of a block."""
        scene = self.board_scene
        if scene is None or ref not in self.blocks:
            return ref
        item = next(one for one in scene.component_items.values() if one.comp.ref == ref)
        pins = {int(pin.number): hole_to_screen(hole, item.board, item.side)
                for pin, hole in all_pin_holes(item.comp, item.fp)}
        return f"{ref} {way_of(self.mapToScene(event.position().toPoint()), pins)}"

    def _read_at(self, event: QMouseEvent) -> tuple[HoleCoord | None, str]:
        """What the pointer means there: a hole, or the part over it. A hole of the circuit
        when it is close to its middle, else the part, else whatever hole is nearest."""
        hole = self._hole_at(event)
        part = self._part_at(event, live=False)
        if part and hole is not None and (hole.col, hole.row) in self.wired:
            assert self.board_scene is not None
            board = self.board_scene.document.board
            off = hole_to_screen(hole, board, self.board_scene.side) - self.mapToScene(
                event.position().toPoint()
            )
            if math.hypot(off.x(), off.y()) < board.pitch * 0.4:
                part = ""
        return (None, part) if part else (hole, "")

    def _hole_at(self, event: QMouseEvent) -> HoleCoord | None:
        scene = self.board_scene
        if scene is None:
            return None
        board = scene.document.board
        point = self.mapToScene(event.position().toPoint())
        hole = screen_to_hole(point, board, scene.side)
        on = 0 <= hole.col < board.cols and 0 <= hole.row < board.rows
        return hole if on else None

    def _point_at(self, hole: HoleCoord | None, part: str = "") -> None:
        """Ring the hole a reading is of, or the part."""
        scene = self.board_scene
        if scene is None:
            return
        if part != self._part:
            self._part = part
            self.part_pointed.emit(part)
            self.viewport().update()
        if hole == self._at:
            return
        self._at = hole
        if self._ring is None:
            reach = scene.document.board.pitch * 0.55
            self._ring = QGraphicsEllipseItem(-reach, -reach, 2 * reach, 2 * reach)
            pen = QPen(QColor(theme.ACTIVE.accent), 2)
            pen.setCosmetic(True)
            self._ring.setPen(pen)
            self._ring.setZValue(1001)
            scene.addItem(self._ring)
        self._ring.setVisible(hole is not None)
        if hole is not None:
            self._ring.setPos(hole_to_screen(hole, scene.document.board, scene.side))
        self.pointed.emit(hole)

    def leaveEvent(self, event: object) -> None:
        self._point_at(None)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        hole, part = self._read_at(event)
        if ref := self._part_at(event, live=True):
            self._held = self._switch_at(ref, event)
            self.pressed.emit(self._held)
        elif part:
            self.part_picked.emit(part)
        elif hole is not None:
            self.probed.emit(hole)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.let_go()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        over = bool(self._part_at(event, live=True))
        self._point_at(*self._read_at(event))
        self.viewport().setCursor(
            Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor
        )

    def let_go(self) -> None:
        if self._held:
            ref, self._held = self._held, ""
            self.released.emit(ref)

    def wheelEvent(self, event: object) -> None:
        """Always the whole board: there is nothing here to go closer for."""

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()
        self._place_corner()

    def _fit(self) -> None:
        if self.board_scene is not None:
            area = self.board_scene.sceneRect()
            # The band under it is for what the colours mean.
            tall = max(self.viewport().height(), BAND_PX + 1)
            area.setBottom(area.bottom() + area.height() * BAND_PX / (tall - BAND_PX))
            self.fitInView(area, Qt.AspectRatioMode.KeepAspectRatio)


class _Gap(QSplitterHandle):
    """The space between the board and the traces, which drags. The stylesheet fills a handle
    with the hairline's grey, and this one is as wide as a gap: it was a bar down the window."""

    def paintEvent(self, _event: QPaintEvent) -> None:
        pass


class _Across(QSplitter):
    def createHandle(self) -> QSplitterHandle:
        return _Gap(self.orientation(), self)


#: As wide as the knobs may ask to be: past this a long net name scrolls.
KNOBS_MOST_PX = 480
#: As wide as the name of the part a control is on gets, its value with it.
CONTROL_NAME_PX = 150


class _KnobPane(QScrollArea):
    """The knobs, scrolling down and not across: a scroll area asks for no width of its own,
    and the last button of a row was cut in half. Asked for when the layout asks, because the
    rows are wider once the theme's type is on them than they were when they were made."""

    def __init__(self) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        rows = self.widget()
        if rows is None:
            return hint
        needs = rows.minimumSizeHint().width() + self.verticalScrollBar().sizeHint().width()
        return QSize(max(hint.width(), min(needs, KNOBS_MOST_PX)), hint.height())

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self.updateGeometry()
        return super().eventFilter(watched, event)


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("sectionHeading")
    return label


def _table(headers: Sequence[str], stretch: int) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(list(headers))
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setWordWrap(True)
    table.verticalHeader().hide()
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return table


def _put(table: QTableWidget, row: int, column: int, text: str) -> QTableWidgetItem:
    """Write a cell, making its item the first time: a table refilled five times a second
    keeps its selection and its place only if its items stay the same ones."""
    item = table.item(row, column)
    if item is None:
        item = QTableWidgetItem(text)
        table.setItem(row, column, item)
    elif item.text() != text:
        item.setText(text)
    return item


@dataclass(frozen=True, slots=True)
class LoadedProgram:
    #: Its file; None for a test the window has ready, which has none.
    path: Path | None
    program: Program
    #: It was beside the board and nobody picked it.
    found: bool = False
    #: The ready program does this one of the things the board is for.
    job: Job | None = None


#: As wide as this, the simulation's top row has room for "Save Traces…" beside its icon.
_ROOM_FOR_WORDS_PX = 1000


class SimulationWindow(QDialog):
    """Modeless: the run, its board, its scope and everything there is to turn."""

    def __init__(
        self,
        parent: QWidget | None,
        lookup: FootprintLookup,
        *,
        on_select_refs: Callable[[tuple[str, ...]], None],
        on_select_net: Callable[[str], None],
        busy: Callable[[], bool] = lambda: False,
        on_add_battery: Callable[[], None] | None = None,
        fixes: Callable[[Sequence[SimFinding]], Sequence[QuickFix | None]] | None = None,
        on_fix: Callable[[QuickFix], None] | None = None,
        own_file: Callable[[], Path | None] = lambda: None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("Simulation"))
        #: The board's file where it is the person's own: a program may be written beside it.
        self._own_file = own_file
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        # The whole window on a 1366 x 768 laptop, under its title and over the taskbar.
        room = self.screen().availableGeometry()
        self.resize(min(1160, room.width() - 40), min(740, room.height() - 60))
        self._lookup = lookup
        self._on_select_refs = on_select_refs
        self._on_select_net = on_select_net
        self._busy = busy
        self._messages = messages()
        self._states = states()
        self._system: PerfDocument | None = None
        self._shown: PerfDocument | None = None
        #: Whether anything under Controls has been moved since the window was made.
        self._has_turned = False
        self.simulation: Simulation | None = None
        self.running = True
        #: The nets on the scope, by name so that they outlive a rebuild; None until somebody
        #: ticks one, while the window chooses.
        #: Where the fault picked in the fault finder is to be looked for.
        self._fault_holes: tuple[HoleCoord, ...] = ()
        self._pin_at: dict[tuple[str, str], HoleCoord] = {}
        self._chosen: list[str] | None = None
        #: The lanes are this window's own pick and have not been looked at in motion yet.
        self._lanes_untried = False
        self._wiring_chosen = False
        self._filling = False
        self._listed = (-1, -1)
        #: What plays a guitar through the circuit, where it has two audio jacks.
        self.sound: SoundRow | None = None
        self._supply_amps: dict[str, QLabel] = {}
        self._supply_marks: dict[str, QLabel] = {}
        self._control_widgets: dict[str, QWidget] = {}
        #: The programs loaded, by the reference of the chip they are in.
        self._programs: dict[str, LoadedProgram] = {}
        self._building: tuple[str, SketchBuild] | None = None
        #: Whether the build was started by a file being saved, and by nobody here.
        self._quietly = False
        #: What was last read for each chip, and when it had been saved; and what it was at the
        #: last look, as an editor may still be at it.
        self._read: dict[str, tuple[Path, int | None]] = {}
        self._seen: dict[str, int | None] = {}
        self._saved_timer = QTimer(self)
        self._saved_timer.setInterval(SAVED_MS)
        self._saved_timer.timeout.connect(self._look_for_saved)
        self._program_note = ""
        self._folder = ""
        #: The board's own file, and whether the program beside it has had its turn.
        self._path: Path | None = None
        self._beside_tried = False
        self._heard: dict[str, codecs.IncrementalDecoder] = {}
        self._speakers: dict[str, ChipRun | Far] = {}
        #: What each of them has said, the end of it.
        self._papers: dict[str, str] = {}
        #: The phone's button that is down: whom it sends to, its letter, and when it last did.
        self._holding: tuple[str, str, float] | None = None
        self._cards: dict[str, Callable[[], Mapping[str, bytes]]] = {}
        #: The files on them when they were last looked at, by the card and the name.
        self._written: dict[tuple[str, str], bytes] = {}
        #: The hole the pointer is on, and every hole's node on the board shown.
        self._pointed: HoleCoord | None = None
        self._pointed_part = ""
        #: What feeds the circuit as drawn, when nothing feeds the board as it is wired.
        self._drawn_supplies: tuple[str, ...] = ()
        #: Nothing is drawn or placed yet; and the drawing is older than the document.
        self._empty = True
        self._sheet_due = True
        #: The net of the wire the pointer is on, on the drawing.
        self._pointed_net = ""
        self._holes: dict[tuple[int, int], int] = {}
        #: The copper of the board in front, each run's node, and the top of its colours.
        self._flow: Flow | None = None
        self._run_nodes: list[int | None] = []
        self._top = 0.0
        #: Real and simulated seconds since the speed was last worked out.
        self._stretch = (0.0, 0.0)
        #: How long the last tick spent showing what the engine had done.
        self._telling = 0.0
        self._speed: float | None = None
        self._last_tick = 0.0
        self._since_tables = 0.0
        #: When each part was last heard.
        self._heard_at: dict[str, float] = {}
        #: The boards whose own chip is not simulated and which have something ready to run.
        self._standing: list[Programmable] = []
        self._behind = 0.0
        #: Where the clock on the wall says the run should be, in simulated seconds.
        self._due = 0.0

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(theme.SPACE["md"])
        root.addLayout(self._build_bar())
        self.note = QLabel()
        self.note.setWordWrap(True)
        theme.tone(self.note, "warning")
        #: What to do about the commonest of them: a first circuit is a resistor and an LED,
        #: and nothing in it says that a battery is a part like the others.
        self.battery_button = QPushButton(t("Add a Battery"))
        self.battery_button.setAutoDefault(False)
        self.battery_button.setToolTip(
            t("Put three AA cells, 4.5 V, on the schematic, to be joined to the circuit there.")
        )
        self.battery_button.hide()
        self._fixes, self._on_fix = fixes, on_fix
        self._can_add_battery = on_add_battery is not None
        if on_add_battery is not None:
            self.battery_button.clicked.connect(lambda: on_add_battery())
        told = QHBoxLayout()
        told.setSpacing(theme.SPACE["md"])
        told.addWidget(self.note, 1)
        told.addWidget(self.battery_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(told)
        across = _Across(Qt.Orientation.Horizontal)
        across.setChildrenCollapsible(False)
        across.setHandleWidth(theme.SPACE["lg"])
        across.addWidget(self._build_board_side())
        self._scope_side = self._build_scope_side()
        across.addWidget(self._scope_side)
        across.setStretchFactor(0, 2)
        across.setStretchFactor(1, 3)
        across.setSizes([440, 700])
        root.addWidget(across, 1)

        self.timer = QTimer(self)
        # A coarse one comes round on Windows' own 16 ms beat: 33 ms of work was a tick of 47.
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self._on_timer)

    # -- building ----------------------------------------------------------

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        # Its words where there is room for them, and never at the cost of a narrow window.
        roomy = event.size().width() >= _ROOM_FOR_WORDS_PX
        self.save_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon if roomy else Qt.ToolButtonStyle.ToolButtonIconOnly)

    def _build_bar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(theme.SPACE["md"])
        self.run_button = QPushButton()
        self.run_button.setAutoDefault(False)
        theme.variant(self.run_button, "primary")
        self.run_button.clicked.connect(lambda: self.set_running(not self.running))
        bar.addWidget(self.run_button)
        self.restart_button = QPushButton(t("Restart"))
        self.restart_button.setAutoDefault(False)
        self.restart_button.setToolTip(
            t("Switch the board off and on again, with everything you set left as it is.")
        )
        self.restart_button.clicked.connect(self.restart)
        bar.addWidget(self.restart_button)
        bar.addSpacing(theme.SPACE["md"])

        bar.addWidget(QLabel(t("Simulate")))
        self.wiring_box = QComboBox()
        self.wiring_box.addItem(t("The board as it is wired"), "board")
        self.wiring_box.addItem(t("The circuit as it is drawn"), "circuit")
        self.wiring_box.setToolTip(
            t(
                "As wired, the current follows the solder and the wires on the board: a "
                "missing wire is open and a bridge is a short. As drawn, every net is "
                "connected."
            )
        )
        self.wiring_box.activated.connect(self._on_wiring_chosen)
        bar.addWidget(self.wiring_box)
        bar.addSpacing(theme.SPACE["md"])

        bar.addWidget(QLabel(t("Time shown")))
        self.window_box = QComboBox()
        for seconds in WINDOWS:
            self.window_box.addItem(window_label(seconds), seconds)
        self.window_box.setCurrentIndex(WINDOWS.index(DEFAULT_WINDOW))
        self.window_box.setToolTip(
            t(
                "How much time the traces cover. A shorter time runs slower, so a fast "
                "signal can be seen."
            )
        )
        self.window_box.currentIndexChanged.connect(self._on_window_chosen)
        bar.addWidget(self.window_box)
        # Beside the time the traces cover, and not at the end of the tabs, which had no room for
        # their own names: Tolerance and Power were behind an arrow.
        self.save_button = QToolButton()
        self.save_button.setIcon(icons.icon("export"))
        self.save_button.setText(t("Save Traces…"))
        self.save_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.save_button.setToolTip(
            t("Save what the scope shows as a table (CSV): the time and each net's voltage.")
        )
        self.save_button.clicked.connect(self._on_save_traces)
        bar.addWidget(self.save_button)
        # It gives way to the window rather than the window to it: the speed appearing in it
        # used to push a narrow window wider by itself.
        self.time_label = ElidingLabel()
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        theme.tone(self.time_label, "secondary")
        bar.addWidget(self.time_label, 1)
        return bar

    def _build_board_side(self) -> QWidget:
        side = QSplitter(Qt.Orientation.Vertical)
        side.setChildrenCollapsible(False)
        self.picture = BoardPicture()
        self.picture.pressed.connect(self._on_part_pressed)
        self.picture.released.connect(self._on_part_released)
        self.picture.pointed.connect(self._on_hole_pointed)
        self.picture.probed.connect(self._on_hole_probed)
        self.picture.part_pointed.connect(self._on_part_pointed)
        self.picture.part_picked.connect(self._on_part_picked)
        above = QWidget()
        rows = QVBoxLayout(above)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(theme.SPACE["xs"])
        self.sheet = SheetPicture()
        self.sheet.pressed.connect(self._on_part_pressed)
        self.sheet.released.connect(self._on_part_released)
        self.sheet.net_pointed.connect(self._on_net_pointed)
        self.sheet.net_probed.connect(self._on_net_probed)
        self.sheet.part_pointed.connect(self._on_part_pointed)
        self.sheet.part_picked.connect(self._on_part_picked)
        #: The board, the drawing, or what to do about there being neither.
        self.shown_in = QStackedWidget()
        self.shown_in.addWidget(self.picture)
        self.shown_in.addWidget(self.sheet)
        self.shown_in.addWidget(self._build_nothing())
        rows.addWidget(self.shown_in, 1)
        self.display_strip = DisplayStrip()
        self.display_strip.picked.connect(self._on_part_picked)
        rows.addWidget(self.display_strip)
        self.probe_label = ElidingLabel()
        theme.tone(self.probe_label, "secondary")
        self.flow_tick = QCheckBox(t("Show current"))
        self.flow_tick.setChecked(True)
        self.flow_tick.setToolTip(
            t("Colour the copper, or the drawing's wires, by voltage and show which way the "
              "current runs.")
        )
        self.flow_tick.toggled.connect(self._on_flow_ticked)
        self.picture.set_corner(self.flow_tick)
        rows.addWidget(self.probe_label)
        side.addWidget(above)
        scroll = self._knob_scroll = _KnobPane()
        self._knobs = QWidget()
        self._knob_rows = QVBoxLayout(self._knobs)
        self._knob_rows.setContentsMargins(0, theme.SPACE["sm"], theme.SPACE["sm"], 0)
        scroll.setWidget(self._knobs)
        side.addWidget(scroll)
        side.setSizes([340, 300])
        return side

    @staticmethod
    def _build_nothing() -> QWidget:
        """In place of the picture before there is a part to run."""
        page = QWidget()
        rows = QVBoxLayout(page)
        rows.addStretch(1)
        title = QLabel(theme.heading(t("Nothing to run yet")))
        said = QLabel(t(
            "Put a battery, a resistor and an LED on the schematic and join them. The circuit "
            "runs here as soon as it is drawn, before any board is built."
        ))
        theme.tone(said, "secondary")
        for label in (title, said):
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            rows.addWidget(label)
        rows.addStretch(1)
        return page

    def _build_scope_side(self) -> QWidget:
        side = QSplitter(Qt.Orientation.Vertical)
        side.setChildrenCollapsible(False)
        self.scope = Scope()
        side.addWidget(self.scope)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("simulationTabs")
        self.net_table = _table([t("Net"), t("Voltage")], 0)
        self.net_table.itemChanged.connect(self._on_net_ticked)
        self.net_table.itemSelectionChanged.connect(self._on_net_selected)
        self.tabs.addTab(self.net_table, t("Nets"))
        self.part_table = _table(
            [t("Part"), t("Value"), t("State"), t("Voltage"), t("Current"), t("Power")], 1
        )
        self.part_table.itemSelectionChanged.connect(
            lambda: self._select_part_of(self.part_table)
        )
        self.tabs.addTab(self.part_table, t("Parts"))
        self.warning_table = _table([t("Time"), t("What happens"), ""], 1)
        self.warning_table.itemSelectionChanged.connect(
            lambda: self._select_part_of(self.warning_table)
        )
        self.tabs.addTab(self.warning_table, t("Warnings"))
        self.limits_table = _table([t("Part"), t("Value"), t("Why")], 2)
        self.limits_table.itemSelectionChanged.connect(
            lambda: self._select_part_of(self.limits_table)
        )
        self.tabs.addTab(self.limits_table, t("Not Simulated"))
        self.faults = FaultPanel()
        self.faults.pointed.connect(self._on_fault_pointed)
        self.faults.looking.connect(self._on_looking)
        self.faults.probe_at.connect(lambda _pin: self._ring_places())
        self.tabs.addTab(self.faults, t("Find a Fault"))
        self.spread = SpreadPanel()
        self.spread.looking.connect(self._on_looking)
        self.spread.pointed.connect(lambda ref: self._on_select_refs((ref,)) if ref else None)
        self.tabs.addTab(self.spread, t("Tolerance"))
        self.power = PowerPanel()
        self.power.pointed.connect(lambda ref: self._on_select_refs((ref,)) if ref else None)
        self.tabs.addTab(self.power, t("Power"))
        self.traffic = TrafficPanel()
        self.traffic.pointed.connect(lambda ref: self._on_select_refs((ref,)))
        self.tabs.addTab(self.traffic, t("I2C / SPI"))
        self.tabs.currentChanged.connect(self._on_tab)
        self.tabs.addTab(self._build_serial(), t("Serial"))
        self.tabs.addTab(self._build_files(), t("Memory Card"))
        self.compiler_text = QPlainTextEdit()
        self.compiler_text.setReadOnly(True)
        # Its messages point at a letter from the line below.
        self.compiler_text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.tabs.addTab(self.compiler_text, t("Compiler"))
        self.tabs.setTabVisible(self.tabs.indexOf(self.compiler_text), False)
        side.addWidget(self.tabs)
        side.setSizes([330, 300])
        return side

    def _build_files(self) -> QWidget:
        """What a program has written to a memory card: its files, and what is in one."""
        self.files_tab = QWidget()
        rows = QVBoxLayout(self.files_tab)
        rows.setContentsMargins(0, theme.SPACE["sm"], 0, 0)
        halves = QSplitter(Qt.Orientation.Horizontal)
        self.file_table = _table([t("File"), t("File size")], 0)
        self.file_table.itemSelectionChanged.connect(self._show_file)
        halves.addWidget(self.file_table)
        self.file_text = QPlainTextEdit()
        self.file_text.setReadOnly(True)
        self.file_text.setPlaceholderText(t("The program has written no file yet"))
        halves.addWidget(self.file_text)
        halves.setSizes([220, 400])
        rows.addWidget(halves, 1)
        self.file_button = QPushButton(t("Save File…"))
        self.file_button.setAutoDefault(False)
        self.file_button.clicked.connect(self._on_save_file)
        rows.addWidget(self.file_button, 0, Qt.AlignmentFlag.AlignRight)
        return self.files_tab

    def _build_serial(self) -> QWidget:
        self.serial_tab = QWidget()
        rows = QVBoxLayout(self.serial_tab)
        rows.setContentsMargins(0, theme.SPACE["sm"], 0, 0)
        self.serial_text = QPlainTextEdit()
        self.serial_text.setReadOnly(True)
        self.serial_text.setMaximumBlockCount(5000)
        self.serial_text.setPlaceholderText(t("What the program sends on its serial port"))
        rows.addWidget(self.serial_text, 1)
        below = QHBoxLayout()
        #: Who is heard and spoken to, where there is more than one.
        self.serial_box = QComboBox()
        self.serial_box.currentIndexChanged.connect(self._on_speaker_chosen)
        below.addWidget(self.serial_box)
        self.serial_line = QLineEdit()
        self.serial_line.setPlaceholderText(t("Text to send to the program"))
        self.serial_line.returnPressed.connect(self._on_serial_sent)
        below.addWidget(self.serial_line, 1)
        send = QPushButton(t("Send"))
        send.setAutoDefault(False)
        send.clicked.connect(self._on_serial_sent)
        below.addWidget(send)
        rows.addLayout(below)
        return self.serial_tab

    # -- the document ------------------------------------------------------

    def start_over(self, path: Path | None) -> None:
        """Another document is coming, out of ``path``: the programs, the voltages and the knobs
        of the last one are not its. The same file read again keeps them."""
        if path is not None and path == self._path:
            return
        self._drop_building()
        self._path = path
        self._programs.clear()
        self._read.clear()
        self._program_note = ""
        self._beside_tried = self._wiring_chosen = False
        self._system = self._shown = self.simulation = None
        self._chosen = None

    def refresh(
        self, system: PerfDocument, shown: PerfDocument, path: Path | None = None
    ) -> None:
        """Run ``system``, the whole document, and picture ``shown``, the board in front, whose
        file is ``path``."""
        self._path = path or self._path
        if system is self._system and shown is self._shown:
            return
        first = self._system is None
        self._system, self._shown = system, shown
        if first or not self._wiring_chosen:
            wired = bool(system.conductors) or any(b.conductors for b in system.boards)
            self.wiring_box.setCurrentIndex(self.wiring_box.findData("board" if wired else "circuit"))
        self.picture.show_board(shown, self._lookup)
        self._sheet_due = True
        self._empty = not circuit_parts(system)
        # With nothing to run there is nothing to pause, trace or list: the words alone.
        self._scope_side.setVisible(not self._empty)
        self._knob_scroll.setVisible(not self._empty)
        for idle in (self.restart_button, self.wiring_box, self.window_box):
            idle.setEnabled(not self._empty)
        self._update_run_button()
        self._rebuild()
        self._look_beside()

    def _look_beside(self) -> None:
        """Load the program that lies beside the board under the board's own name, once, where
        there is one chip to put it in and nothing in it."""
        entries = self.simulation.programmable if self.simulation is not None else []
        if self._beside_tried or self._path is None or len(entries) != 1 or self._programs:
            return
        beside = self._path.with_suffix(".hex")
        if beside.is_file():
            self.load_program(entries[0].ref, beside, found=True)

    def restart(self) -> None:
        self._rebuild()
        self.set_running(True)

    def _rebuild(self) -> None:
        if self._system is None:
            return
        kept = self.simulation.settings() if self.simulation is not None else None
        wiring: Wiring = "board" if self.wiring_box.currentData() == "board" else "circuit"
        simulation = self._simulated(self._system, wiring)
        if self._test_again(simulation):
            simulation = self._simulated(self._system, wiring)
        if kept is not None:
            simulation.restore(kept)
        self.simulation = simulation
        self._standing = self._stood_in(simulation)
        self._heard_at.clear()
        self._displays = {
            ref: Digits(model.digits, colon=model.colon) if model.digits
            else Bar(model.bar) if model.bar
            else _display_for(simulation.screen(ref))
            for ref, model in simulation.models.items()
            if model.digits or model.bar or model.screen is not None
        }
        self._blocks = switch_blocks(simulation)
        self._sliders = {ref: Sliders(len(keys)) for ref, keys in self._blocks.items()}
        self.picture.blocks = self.sheet.blocks = set(self._blocks)
        self.picture.live = self.sheet.live = {
            c.key for c in simulation.controls if c.kind in SPRING_BACK | STAY | {"throw", "card"}
        } | self.picture.blocks
        self.picture.show_beside(
            {*self._displays, *(lamp.ref for lamp in simulation.lamps()), *self.picture.live,
             *(ref for ref, model in simulation.models.items()
               if model.kind in ("servo", "solenoid") or not {"fan-5v", "fan-12v"}.isdisjoint(model.notes))}
        )
        # A supply drawn and not wired on the board yet is not missing, and is asked of the
        # drawing itself: a battery, a jack, a terminal and a header all count there.
        self._drawn_supplies = ()
        if wiring == "board" and not simulation.supplies:
            drawn = self._simulated(self._system, "circuit")
            self._drawn_supplies = tuple(dict.fromkeys(s.label for s in drawn.supplies))
        self._listed = (-1, -1)
        self._top = 0.0
        self._behind = 0.0
        self._last_tick = 0.0
        self._stretch, self._speed = (0.0, 0.0), None
        self.scope.cursors = []
        self._holes = (
            simulation.holes(self._shown, self._lookup) if self._shown is not None else {}
        )
        self._fill_knobs()
        self._fill_nets()
        self._fill_limits()
        self._fill_serial()
        self._fill_files()
        self._take_copper()
        self.picture.wired = set(self._holes)
        self.faults.set_bench(self._bench(simulation))
        self.spread.set_drawer(self._drawer(simulation))
        self.power.set_meter(None if self._empty else self._budget, self._values())
        self.traffic.set_run(simulation, wired_addresses(self._system, self._lookup))
        self._look_at_traffic()
        # The first instant, so that the window opens on a live board rather than on nought --
        # as much of it as there is time for. A 555 whose timing capacitor is not joined yet
        # runs at megahertz, and all of its first instant was 13 seconds of a frozen window.
        stop = perf_counter() + FIRST_INSTANT_S
        simulation.advance(simulation.window / 1000, lambda: perf_counter() < stop)
        self._due = simulation.time
        self._update_run_button()
        self._show()
        self._show_flow(0.0)
        self._show_tables()

    def _simulated(self, system: PerfDocument, wiring: Wiring) -> Simulation:
        return Simulation(
            system, self._lookup, wiring=wiring, window=self.window_box.currentData(),
            programs={ref: loaded.program for ref, loaded in self._programs.items()},
            starts=datetime.now(),
        )

    # -- the fault finder --------------------------------------------------

    def show_fault_finder(self) -> None:
        self.tabs.setCurrentWidget(self.faults)

    def show_power_budget(self) -> None:
        self.tabs.setCurrentWidget(self.power)

    def leave_fault_finder(self) -> None:
        """Simulate was asked for, not what covers the traces: Find a Fault or the budget."""
        if self.tabs.currentWidget() in (self.faults, self.power):
            self.tabs.setCurrentIndex(0)

    def _bench(self, simulation: Simulation) -> Bench | None:
        """The board as the fault finder is told of it: where a meter goes, how its pins and
        holes are said, and a run of any circuit with the supplies, switches and programs of
        this one."""
        system, shown = self._system, self._shown
        places = points(simulation)
        if system is None or shown is None or not places:
            return None
        at = self._pin_at = {
            (component.ref, pin.number): hole
            for component in shown.components
            if (footprint := self._lookup(component.footprint_id)) is not None
            for pin, hole in all_pin_holes(component, footprint)
        }

        def say_hole(hole: HoleCoord) -> str:
            return format_hole(hole, shown.board)

        def say_pin(pin: tuple[str, str]) -> str:
            hole = at.get(pin)
            return f"{pin[0]}.{pin[1]}" + (f" ({say_hole(hole)})" if hole is not None else "")

        def look(
            readings: Sequence[Measured], going: Callable[[float], bool]
        ) -> Findings | None:
            assert self.simulation is not None
            kept = self.simulation.settings()

            def runs(circuit: PerfDocument, wiring: Wiring) -> Simulation:
                made = self._simulated(circuit, wiring)
                made.restore(kept)
                return made

            return find_faults(system, self._lookup, readings, runs=runs, keep_going=going)

        return Bench(
            points=places, say_pin=say_pin, say_hole=say_hole,
            values=self._values(), look=look,
        )

    def _drawer(self, simulation: Simulation) -> Drawer | None:
        """The circuit as the tolerance panel runs it: wired as it is here, with the supplies,
        knobs and programs of this run."""
        system = self._system
        if system is None or not simulation.supplies:
            return None
        wiring: Wiring = "board" if self.wiring_box.currentData() == "board" else "circuit"

        def run(
            resistor: float, capacitor: float, going: Callable[[int, int], bool]
        ) -> SpreadReport | None:
            assert self.simulation is not None
            last = (0, 1)

            def counted(done: int, total: int) -> bool:
                nonlocal last
                last = (done, total)
                return going(done, total)

            return tolerance_spread(
                system, self._lookup, wiring=wiring, settings=self.simulation.settings(),
                programs={ref: loaded.program for ref, loaded in self._programs.items()},
                resistor=resistor, capacitor=capacitor, keep_going=counted,
                mapper=planner_pool.mapper_for(lambda: not going(*last)),
            )

        return Drawer(rail=max(abs(supply.volts) for supply in simulation.supplies), run=run)

    def _budget(self) -> Budgeting:
        """What the supplies are asked for, as the circuit is set now. A run of its own: the one
        on the screen is neither advanced nor changed."""
        assert self._system is not None
        return Budgeting(self._system, self._lookup, run=self.simulation)

    def _on_tab(self, _index: int) -> None:
        looking = self.tabs.currentWidget() is self.faults
        if looking:
            self.faults.begin()
        self._ring_places()
        # The traces are of the board as it should be; the room is for what is measured.
        covered = looking or self.tabs.currentWidget() is self.power
        self.scope.setVisible(not covered)
        self.save_button.setVisible(not covered)

    def _ring_places(self) -> None:
        """On the board: where to look for the fault that is picked, and where the probe goes."""
        if self.tabs.currentWidget() is not self.faults:
            self.picture.look_at(())
            return
        self.picture.look_at(self._fault_holes, self._pin_at.get(self.faults.where.currentData()))

    def _on_looking(self, on: bool) -> None:
        """The run stands still while faults are tried: both want the whole of the machine."""
        if on:
            self.timer.stop()
        elif self.isVisible():
            self._last_tick = 0.0
            self.timer.start()

    def _on_fault_pointed(self, refs: list[str], holes: list[HoleCoord]) -> None:
        self._fault_holes = tuple(holes)
        self._ring_places()
        if refs:
            self._on_select_refs(tuple(refs))

    def _copied(self) -> Simulation | None:
        """The run as it is set now, begun again, to do with as one likes."""
        if self.simulation is None or self._system is None:
            return None
        copy = self._simulated(self._system, self.simulation.wiring)
        copy.restore(self.simulation.settings())
        return copy

    def _report(self, ref: str) -> McuReport | None:
        """What is on a controller's pins."""
        if self._system is None:
            return None
        return next((r for r in detect_mcus(self._system, self._lookup) if r.ref == ref), None)

    def _jobs(self, ref: str) -> tuple[Job, ...]:
        """What each circuit round a controller is for, where that can be told."""
        report = self._report(ref)
        return find_jobs(self._system, report) if report is not None and self._system is not None else ()

    def _ready_jobs(self, entry: Programmable) -> list[tuple[Job, Program]]:
        """The program that does each, where the ready ones run in this chip."""
        report = self._report(entry.ref)
        if entry.hz != TESTER_HZ or entry.pins.kind == "tiny" or report is None:
            return []
        return [(job, made) for job in self._jobs(entry.ref) if (made := job_program(job, report)) is not None]

    def _ready_test(self, simulation: Simulation, entry: Programmable) -> Program | None:
        """What there is to run in a chip before anybody has written it a program: one that tries
        every part it knows and says what each answers, or where there is none for this chip or
        nothing it could ask, the pins that turn something on, one after half a second."""
        tiny = entry.pins.kind == "tiny"
        report = self._report(entry.ref) if entry.hz == TESTER_HZ and not tiny else None
        if report is not None and (made := board_test(report)) is not None:
            return made
        pins = simulation.pins_that_drive(entry.ref)
        return Program.blink("blink", pins, entry.hz, tiny=tiny) if pins else None

    def _stood_in(self, simulation: Simulation) -> list[Programmable]:
        """The boards whose own chip is not simulated and which have a ready program: there is
        nothing else they could run here, and one without keeps its pins to be set by hand."""
        return [entry for entry in simulation.stand_ins
                if entry.ref in self._programs or self._ready_jobs(entry)
                or self._ready_test(simulation, entry) is not None]

    def _test_again(self, simulation: Simulation) -> bool:
        """Fit the ready tests to the circuit as it is now: a button put on a pin since is not
        to be driven. Whether any changed."""
        changed = False
        for entry in (*simulation.programmable, *simulation.stand_ins):
            loaded = self._programs.get(entry.ref)
            if loaded is None or loaded.path is not None:
                continue
            was = loaded.job
            # The one that was picked, whose pins may be others now, or else the first there is.
            job, fresh = min(
                self._ready_jobs(entry) if was is not None else [],
                key=lambda ready: (ready[0] != was, was is None or ready[0].way != was.way),
                default=(None, self._ready_test(simulation, entry)))
            if fresh is None:
                del self._programs[entry.ref]
            else:
                self._programs[entry.ref] = LoadedProgram(None, fresh, job=job)
                if fresh == loaded.program:
                    continue
            changed = True
        return changed

    def _take_copper(self) -> None:
        """Put in front what is being run -- the board in front as it is wired, or the drawing
        -- and take its copper or its wires apart, to show what runs in them."""
        simulation, shown, system = self.simulation, self._shown, self._system
        scene = self.picture.board_scene
        self._flow = None
        self.picture.show_live(None)
        self.sheet.show_live(None)
        if simulation is None or shown is None or system is None or scene is None:
            return
        wired = simulation.wiring == "board"
        on_board = wired and bool(shown.components)
        if on_board:
            self.shown_in.setCurrentWidget(self.picture)
            self.picture.set_corner(self.flow_tick)
        elif not self._empty:
            if self._sheet_due:
                # Not at every command on a board whose copper is what is shown.
                self.sheet.show_sheet(build_schematic(as_shown(system, self._lookup), self._lookup))
                self._sheet_due = False
            self.shown_in.setCurrentWidget(self.sheet)
            self.sheet.set_corner(self.flow_tick)
        else:
            self.shown_in.setCurrentIndex(2)
        # A board with no parts on it, run as it is wired: nothing on the drawing is joined.
        flows = on_board or not (wired or self._empty)
        self.flow_tick.setVisible(flows)
        if not flows or not self.flow_tick.isChecked():
            return
        simulation.watch_currents = True
        if on_board:
            copper = CopperFlow(shown, self._lookup, simulation.bonds, simulation.ways_in())
            self._flow = copper
            self._run_nodes = [
                self._holes.get((run.path[0].col, run.path[0].row)) for run in copper.runs
            ]
            self.picture.show_live(LiveCopper(scene, copper.runs))
        else:
            wires = SheetFlow(
                self.sheet.drawing, system.nets, simulation.bonds, simulation.ways_in()
            )
            self._flow = wires
            at = {net.id: self._node_of_net(net.id) for net in system.nets}
            self._run_nodes = [at[run.net_id] for run in wires.runs]
            self.sheet.show_live(lines_of(wires.runs))

    def _node_of_net(self, net_id: str) -> int | None:
        """The node a net of the drawing is, where any pin of it is in the run."""
        simulation, system = self.simulation, self._system
        if simulation is None or system is None:
            return None
        return next((
            node for net in system.nets if net.id == net_id for pin in net.nodes
            if (node := simulation.node_of(pin.component_ref, pin.pin)) is not None
        ), None)

    def _on_flow_ticked(self) -> None:
        self._take_copper()
        self._show_flow(0.0)

    def _show_flow(self, seconds: float) -> None:
        simulation = self.simulation
        live = self.picture.live_copper or self.sheet.live_lines
        if simulation is None or live is None or self._flow is None:
            return
        volts = simulation.volts
        at = [None if node is None else volts[node] for node in self._run_nodes]
        # The colours hold still while the voltages move under them: the most a supply is set
        # to, or what the circuit has made of it since.
        self._top = max(self._top, *(s.peak for s in simulation.supplies if s.on), 0.0,
                        *(v for v in at if v is not None))
        live.show(at, self._flow.amps(simulation.pin_amps()), self._top)
        live.move(seconds)
        self.picture.scale_ends = self.sheet.scale_ends = ("0 V", amount(self._top, "V"))
        self.picture.viewport().update()
        self.sheet.update()

    def _on_wiring_chosen(self) -> None:
        self._wiring_chosen = True
        self._rebuild()

    def _on_window_chosen(self) -> None:
        if self.simulation is not None:
            self.simulation.set_window(self.window_box.currentData())
            self._due = self.simulation.time
            self._behind = 0.0
            self._show()

    # -- the clock ---------------------------------------------------------

    def set_running(self, on: bool) -> None:
        self.running = on
        self._last_tick = 0.0
        self._stretch = (0.0, 0.0)
        self._update_run_button()

    def _update_run_button(self) -> None:
        self.run_button.setText(t("Pause") if self.running else t("Run"))
        lost = self.simulation is not None and self.simulation.lost
        self.run_button.setEnabled(not lost and not self._empty)

    def _on_timer(self) -> None:
        now = perf_counter()
        passed = now - self._last_tick if self._last_tick else TICK_MS / 1000
        self._last_tick = now
        if self.running and not self._busy():
            self.tick(min(passed, 0.1))

    def _slice(self) -> float:
        """How long the engine may run this time. A program for a microcontroller takes all it
        is given, and a small board is drawn in a third of what a big one takes."""
        on_sheet = self.shown_in.currentWidget() is self.sheet
        picture = self.sheet.paint_seconds if on_sheet else self.picture.paint_seconds
        drawn = picture + self.scope.paint_seconds + self._telling
        return max(SLICE_S, min(LONGEST_SLICE_S, TICK_MS / 1000 - drawn - SPARE_S))

    def tick(self, real_seconds: float) -> None:
        """Move the run on by that much of the wall clock."""
        simulation = self.simulation
        if simulation is None or simulation.lost:
            return
        # Kept apart from the run's own time: a step that ends past the mark is paid back by
        # the next tick, or a five-second window would run a fifth too fast.
        self._due = max(self._due, simulation.time - simulation.window / 100)
        self._due += real_seconds * run_rate(simulation.window)
        until = self._due
        began = simulation.time
        stop = perf_counter() + self._slice()
        arrived = simulation.advance(until, lambda: perf_counter() < stop)
        if arrived:
            self._behind = 0.0
        else:
            self._behind += real_seconds
            self._due = simulation.time
        told = perf_counter()
        if simulation.lost:
            self._update_run_button()
        real, simulated = self._stretch
        real, simulated = real + real_seconds, simulated + simulation.time - began
        if real >= 1.0:
            self._speed = simulated / real
            real = simulated = 0.0
        self._stretch = (real, simulated)
        self._hear()
        if self._holding is not None and simulation.time - self._holding[2] >= _AGAIN_S:
            self._send_letter(*self._holding[:2], True)
        if self._lanes_untried and simulation.time >= simulation.window / 10:
            self._lanes_untried = False
            better = livelier_lanes(simulation, self._showing)
            if better != self._showing:
                self._show_lanes(better)
        self._show()
        self._show_flow(real_seconds)
        self._since_tables += real_seconds
        if self._since_tables >= TABLE_EVERY_S:
            self._since_tables = 0.0
            self._show_tables()
        self._telling = perf_counter() - told

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._last_tick = 0.0
        self.timer.start()
        self._saved_timer.start()

    def hideEvent(self, event: QHideEvent) -> None:
        # Nothing runs behind a closed window, and a button is not left held down in one.
        self.faults.stop()
        self.spread.stop()
        self.timer.stop()
        self._saved_timer.stop()
        self.picture.let_go()
        self.sheet.let_go()
        if self._building is not None:
            # Taken up again when the window is back.
            ref = self._building[0]
            self._drop_building()
            self._read[ref] = (self._read[ref][0], None)
            self._fill_knobs()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.timer.stop()
        super().closeEvent(event)

    # -- showing it --------------------------------------------------------

    def _show(self) -> None:
        simulation = self.simulation
        if simulation is None:
            return
        self.scope.simulation = simulation
        self.scope.update()
        lamps = self._glow(simulation)
        for ref, display in self._displays.items():
            levels = {lamp.which: lamp.level for lamp in simulation.lamps() if lamp.ref == ref}
            if isinstance(display, Bar):
                display.take(levels, LED_BODY_STYLES[simulation.models[ref].lamps[0][1] or "red"].fill)
            lamps.pop(ref, None)
            if isinstance(display, Digits):
                display.take(levels)
                continue
            screen = simulation.screen(ref)
            if isinstance(display, Glass) and isinstance(screen, LcdScreen):
                display.take(screen, max(levels.values(), default=0.0))
            elif isinstance(display, Dots) and isinstance(screen, DotScreen):
                display.take(screen)
            if isinstance(display, Colours) and isinstance(screen, ColourScreen):
                display.take(screen)
            if isinstance(display, Lamps) and isinstance(screen, Lights):
                display.take(screen)
        for ref, sliders in self._sliders.items():
            reading = simulation.reading(ref)
            sliders.closed = frozenset(n for n, _, _ in reading.channels) if reading is not None else frozenset()
        self.picture.set_displays({**self._displays, **self._sliders})
        on_board = self.shown_in.currentWidget() is self.picture
        self.display_strip.show_displays({
            ref: display for ref, display in self._displays.items()
            if not (on_board and ref in self.picture.displays and self.picture.displays[ref].whole)
        })
        each: dict[str, dict[str, float]] = {}
        for lamp in simulation.lamps():
            each.setdefault(lamp.ref, {})[lamp.which] = lamp.level
        self.picture.set_lamps(lamps, each)
        self.picture.set_turned(simulation)
        self.sheet.set_lamps(lamps)
        doing = self._doing(simulation)
        self.picture.set_doing(doing)
        self.sheet.set_doing(doing)
        said = amount_of_time(simulation.time) if simulation.time else "0 s"
        if simulation.chips and self._speed is not None:
            said = t("{time} · {n} % of real time").format(
                time=said, n=round(self._speed * 100)
            )
        elif self._behind > 1.0:
            said = t("{time} · too fast for this time: choose a shorter one").format(time=said)
        self.time_label.setText(said)
        self._show_probe()

    def _doing(self, simulation: Simulation) -> dict[str, str]:
        """What each part does that somebody beside the board would see or hear. Asked for every
        frame and not with the tables, or a short beep falls between two of them."""
        doing: dict[str, str] = {}
        now = perf_counter()
        for ref, model in simulation.models.items():
            reading = simulation.reading(ref)
            if reading is None:
                continue
            state = reading.state
            if state == "sounding":
                self._heard_at[ref] = now
            elif state == "silent" and now - self._heard_at.get(ref, -math.inf) < SOUNDS_FOR_S:
                state = "sounding"
            if reading.turned is not None:
                doing[ref] = f"{reading.turned:.0f}°"
            elif reading.rpm is not None:
                doing[ref] = _rpm(reading.rpm)
            elif state in DOES:
                doing[ref] = self._states[state] + _pulled(model.kind, reading)
        return doing

    @staticmethod
    def _glow(simulation: Simulation) -> dict[str, tuple[float, str]]:
        """Each part's lamps as one light: an RGB's three mix, as they do behind one lens."""
        mixed: dict[str, list[tuple[float, QColor]]] = {}
        for lamp in simulation.lamps():
            style = LED_BODY_STYLES[lamp.colour or "red"]
            mixed.setdefault(lamp.ref, []).append((lamp.level, QColor(style.fill)))
        result: dict[str, tuple[float, str]] = {}
        for ref, lights in mixed.items():
            level = max(share for share, _ in lights)
            total = sum(share for share, _ in lights)
            if total <= 0:
                result[ref] = (0.0, lights[0][1].name())
                continue
            # In steps, so that the glow is not repainted for a shade nobody can see.
            red, green, blue = (
                round(sum(share * channel(ink) for share, ink in lights) / total / 8) * 8
                for channel in (QColor.red, QColor.green, QColor.blue)
            )
            result[ref] = (level, QColor(min(red, 255), min(green, 255), min(blue, 255)).name())
        return result

    def _show_tables(self) -> None:
        simulation = self.simulation
        if simulation is None:
            return
        self._look_at_files()
        self._look_at_traffic()
        self._filling = True
        volts = simulation.volts
        for row, node in enumerate(self._rows):
            _put(self.net_table, row, 1, amount(volts[node.index], "V"))
        for row, (ref, model) in enumerate(simulation.models.items()):
            reading = simulation.reading(ref)
            if reading is None:
                continue
            state = self._states.get(reading.state, "") + _pulled(model.kind, reading)
            if reading.turned is not None:
                state += f" · {reading.turned:.0f}°"
            if reading.rpm is not None:
                state += " · " + _rpm(reading.rpm)
            if reading.hz is not None:
                state += f" · {reading.hz:.0f} Hz"
            if reading.track is not None:
                state += " · " + t("track {number}").format(number=reading.track)
            for number, turned, up in reading.channels if model.kind not in ("relay", "switch") else ():
                state += f" · {number}: {up:.0%}" if turned is None else f" · {number}: {turned:.0f}°"
            if (display := self._displays.get(ref)) is not None and display.text.strip():
                state = " · ".join(filter(None, (state, display.text)))
            _put(self.part_table, row, 2, state)
            _put(self.part_table, row, 3,
                 "" if reading.volts is None else amount(reading.volts, "V"))
            _put(self.part_table, row, 4,
                 "" if reading.amps is None else amount(reading.amps, "A"))
            watts = simulation.watts(ref)
            hot = model.max_watts is not None and watts > model.max_watts
            item = _put(self.part_table, row, 5, amount(max(0.0, watts), "W"))
            item.setForeground(QColor(theme.colour("danger" if hot else "text")))
        for supply in simulation.supplies:
            label = self._supply_amps.get(supply.id)
            if label is not None:
                label.setText(amount(simulation.supply_amps(supply.id), "A"))
        self._show_findings(simulation)
        self._filling = False

    def _look_at_traffic(self) -> None:
        """Its tab is there once there is anything in it, and is not taken away under a reader."""
        at = self.tabs.indexOf(self.traffic)
        if not self.tabs.isTabVisible(at) or self.tabs.currentWidget() is not self.traffic:
            self.tabs.setTabVisible(at, self.traffic.has_any)
        self.traffic.follow()

    def _show_findings(self, simulation: Simulation) -> None:
        listed = (len(simulation.findings), len(simulation.skipped))
        if listed == self._listed:
            return
        self._listed = listed
        self._mark_parts(simulation)
        table = self.warning_table
        table.setRowCount(len(simulation.findings))
        for row, finding in enumerate(simulation.findings):
            when = amount_of_time(finding.at) if finding.at else "0 s"
            _put(table, row, 0, when).setData(Qt.ItemDataRole.UserRole, finding.ref)
            _put(table, row, 1, self.say(finding))
        self._offer_fixes(simulation)
        count = len(simulation.findings)
        self.tabs.setTabText(
            self.tabs.indexOf(table),
            t("Warnings ({n})").format(n=count) if count else t("Warnings"),
        )
        self._show_note(simulation)

    def _offer_fixes(self, simulation: Simulation) -> None:
        """A button beside each warning that the circuit check knows how to put right."""
        table = self.warning_table
        fixes = self._fixes(simulation.findings) if self._fixes is not None else [None] * len(simulation.findings)
        for row, fix in enumerate(fixes):
            table.removeCellWidget(row, 2)
            _put(table, row, 2, "")
            if fix is None:
                continue
            button = QPushButton(t(fix.label_key))
            button.setAutoDefault(False)
            button.setToolTip(t("Changes the circuit, and the simulation starts again. Ctrl+Z in the main window takes it back."))
            # Not at once: what it does fills this table again, and the button goes with it.
            button.clicked.connect(lambda _c=False, one=fix: QTimer.singleShot(0, self, lambda: self._put_right(one)))
            table.setCellWidget(row, 2, button)
        table.setColumnHidden(2, not any(fixes))
        # Neither a column nor a row makes room for a widget by itself, and it is laid inside the
        # cell's own padding.
        buttons = {row: made for row in range(table.rowCount()) if (made := table.cellWidget(row, 2)) is not None}
        if buttons:
            for made in buttons.values():
                made.ensurePolished()
            table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(2, max(made.sizeHint().width() for made in buttons.values()) + 2 * theme.SPACE["md"])
        table.resizeRowsToContents()
        for row, made in buttons.items():
            table.setRowHeight(row, max(table.rowHeight(row), made.sizeHint().height() + 2 * theme.SPACE["sm"]))

    def _put_right(self, fix: QuickFix) -> None:
        if self._on_fix is not None and not self._busy():
            self._on_fix(fix)

    def say(self, finding: SimFinding) -> str:
        if finding.code == "no-supply" and self._drawn_supplies:
            return counted(
                len(self._drawn_supplies),
                t("No power reaches the board: {refs} is drawn, but not wired on it yet"),
                t("No power reaches the board: {refs} are drawn, but not wired on it yet"),
                refs=", ".join(self._drawn_supplies),
            )
        return self._messages[finding.code].format(**said_fields(finding))

    def _show_note(self, simulation: Simulation) -> None:
        """The one line that says how far to believe the rest of the window."""
        lines = []
        # A circuit with nothing in it is told what to do instead, where its picture would be.
        codes = {finding.code for finding in simulation.findings}
        by_usb = [] if "no-supply" not in codes or self._drawn_supplies else [
            entry.ref for entry in (*simulation.programmable, *self._standing)
            if entry.pins.on_a_board and entry.ref not in self._programs]
        for code in () if self._empty else ("lost", "no-supply", "no-ground"):
            if code == "no-supply" and by_usb:
                lines.append(t("Nothing has power yet: with a program in it, {ref} feeds the "
                               "circuit from its USB socket.").format(ref=by_usb[0]))
                continue
            lines += [self.say(f) for f in simulation.findings if f.code == code]
        refs = [entry.ref for entry in simulation.skipped]
        if refs:
            named = ", ".join(refs[:6]) + ("…" if len(refs) > 6 else "")
            lines.append(
                t("Not simulated: {refs}. A voltage marked ? depends on them.").format(refs=named)
            )
        self.note.setText("\n".join(lines))
        self.note.setVisible(bool(lines))
        self.battery_button.setVisible(
            self._can_add_battery
            and not self._empty
            and not self._drawn_supplies
            and "no-supply" in codes and not by_usb
        )

    def _fill_limits(self) -> None:
        assert self.simulation is not None
        simulation = self.simulation
        table = self.limits_table
        table.clearContents()
        values = self._values()
        rows = [(s.ref, values.get(s.ref, s.value), s.reason, True) for s in simulation.skipped]
        rows += [(ref, values.get(ref, ""), code, False) for ref, code in simulation.notes]
        table.setRowCount(len(rows))
        for row, (ref, value, code, left_out) in enumerate(rows):
            _put(table, row, 0, ref).setData(Qt.ItemDataRole.UserRole, ref)
            _put(table, row, 1, value)
            why = self._messages[code]
            item = _put(table, row, 2, why if left_out else t("Simulated: {how}").format(how=why))
            if not left_out:
                item.setForeground(QColor(theme.colour("secondary")))
        table.resizeRowsToContents()
        count = len(simulation.skipped)
        self.tabs.setTabText(
            self.tabs.indexOf(table),
            t("Not Simulated ({n})").format(n=count) if count else t("Not Simulated"),
        )
        # With nothing in it, it pushed the tabs after it off the end of the row.
        self.tabs.setTabVisible(self.tabs.indexOf(table), bool(rows))
        self._show_note(simulation)

    def _values(self) -> dict[str, str]:
        if self._system is None:
            return {}
        return {
            part.ref: said(part.value, self._lookup(part.footprint_id), part.symbol)
            for part in circuit_parts(self._system)
        }

    # -- nets and the scope ------------------------------------------------

    def _fill_nets(self) -> None:
        assert self.simulation is not None
        simulation = self.simulation
        self._filling = True
        self._rows = sorted(simulation.nodes, key=lambda node: (node.supply, node.name))
        names = {node.name for node in self._rows}
        showing = [n for n in self._chosen or () if n in names]
        self._lanes_untried = self._chosen is None
        if self._chosen is None:
            showing = first_lanes(simulation)
        self._showing = showing
        self.net_table.clearContents()
        self.net_table.setRowCount(len(self._rows))
        for row, node in enumerate(self._rows):
            item = _put(self.net_table, row, 0, f"{node.name} ?" if node.uncertain else node.name)
            item.setData(Qt.ItemDataRole.UserRole, node.name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            on = node.name in showing
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            if node.uncertain:
                item.setToolTip(
                    t("A part that is not simulated is on this net, so its voltage may differ.")
                )
        self._fill_parts(simulation)
        self._filling = False
        self._set_lanes()

    def _fill_parts(self, simulation: Simulation) -> None:
        self.part_table.clearContents()
        self.part_table.setRowCount(len(simulation.models))
        values = self._values()
        for row, ref in enumerate(simulation.models):
            _put(self.part_table, row, 0, ref).setData(Qt.ItemDataRole.UserRole, ref)
            _put(self.part_table, row, 1, values.get(ref, ""))

    def _set_lanes(self) -> None:
        by_name = {node.name: node for node in self._rows}
        self.scope.lanes = [
            Lane(node.name, node.index, node.uncertain)
            for name in self._showing
            if (node := by_name.get(name)) is not None
        ]
        self.scope.update()

    def _on_net_ticked(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() != 0:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        showing = [n for n in self._showing if n != name]
        if item.checkState() == Qt.CheckState.Checked:
            showing.append(name)
        # One more than there is room for takes the place of the one ticked longest ago.
        self._chosen = showing[-MOST_LANES:]
        self._lanes_untried = False
        self._show_lanes(self._chosen)

    def _show_lanes(self, names: list[str]) -> None:
        self._showing = names
        self._filling = True
        for row, node in enumerate(self._rows):
            cell = self.net_table.item(row, 0)
            if cell is not None:
                on = node.name in self._showing
                cell.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self._filling = False
        self._set_lanes()

    def _on_net_selected(self) -> None:
        row = self.net_table.currentRow()
        if not self._filling and 0 <= row < len(self._rows):
            net_id = self._rows[row].net_id
            if net_id is not None:
                self._on_select_net(net_id)

    def _select_part_of(self, table: QTableWidget) -> None:
        item = table.item(table.currentRow(), 0)
        ref = item.data(Qt.ItemDataRole.UserRole) if item is not None else ""
        if ref and not self._filling:
            self._on_select_refs((ref,))

    # -- the probe ---------------------------------------------------------

    def _node_at(self, hole: HoleCoord) -> Node | None:
        index = self._holes.get((hole.col, hole.row))
        return next((node for node in self._rows if node.index == index), None)

    def _net_at(self, hole: HoleCoord) -> Node | None:
        """The same, with a pin nothing is joined to put in the list first."""
        index = self._holes.get((hole.col, hole.row))
        if index is None or self.simulation is None:
            return None
        listed = len(self.simulation.nodes)
        node = self.simulation.named(index)
        if len(self.simulation.nodes) != listed:
            self._chosen = self._showing
            self._fill_nets()
        return node

    def _show_probe(self) -> None:
        hole, simulation = self._pointed, self.simulation
        said = ""
        if self._pointed_part and simulation is not None and self._shown is not None:
            said = self._said_of(self._pointed_part)
            self.probe_label.setText(said)
        # The line may have no room for all of it.
        self.picture.setToolTip(said)
        self.sheet.setToolTip(said)
        if said:
            return
        if self.shown_in.currentWidget() is not self.picture:
            self._show_wire_probe()
            return
        if hole is None or simulation is None or self._shown is None:
            self.probe_label.setText(
                self._what_to_try()
                or t("Point at a hole or a part to read it; click a hole to see its trace.")
            )
            return
        where = format_hole(hole, self._shown.board)
        index = self._holes.get((hole.col, hole.row))
        if index is None:
            self.probe_label.setText(t("{hole}: nothing is connected here").format(hole=where))
            return
        node = self._node_at(hole)
        named = f"{where} · {node.name}" if node is not None else where
        doubt = " ?" if node is not None and node.uncertain else ""
        self.probe_label.setText(f"{named}: {amount(simulation.volts[index], 'V')}{doubt}")

    def _what_to_try(self) -> str:
        """Until something has been touched, what there is to touch: a night light on a bright
        day, or a thermometer nobody warms, looks like a board that does nothing."""
        controls = self.simulation.controls if self.simulation is not None else []
        if self._has_turned or any(
                one.job is not None for one in self._programs.values()):
            return ""  # A ready program says beside its name what there is to do.
        blinks = next((pin.ref for pin in self.simulation.drive_pins
                       if self.simulation.drives_that_turn_on(pin.ref)), None) if (
            self.simulation is not None) else None
        if blinks is not None:
            return t("{ref}'s program does not run here: press Blink Test, or set its pins "
                     "yourself, and watch the board answer.").format(ref=blinks)
        if self.simulation is not None and any(pin.audio for pin in self.simulation.drive_pins):
            return t("Play a guitar's note into the input jack, under Pins you set, and click a hole "
                     "to see what the board makes of it.")
        if not controls:
            return ""
        if any(control.kind in slider_words() for control in controls):
            return t("Move a slider under Controls and watch the board answer.")
        return t("Press {ref} on the board, or under Controls, and watch the board answer.").format(
            ref=controls[0].ref)

    def _show_wire_probe(self) -> None:
        simulation = self.simulation
        if self._empty:
            self.probe_label.setText("")
            return
        index = self._node_of_net(self._pointed_net) if self._pointed_net else None
        if index is None or simulation is None:
            self.probe_label.setText(
                self._what_to_try()
                or t("Point at a wire or a part to read it; click a wire to see its trace.")
            )
            return
        node = next((node for node in self._rows if node.index == index), None)
        doubt = " ?" if node is not None and node.uncertain else ""
        named = f"{node.name}: " if node is not None else ""
        self.probe_label.setText(f"{named}{amount(simulation.volts[index], 'V')}{doubt}")

    def _said_of(self, ref: str) -> str:
        """A part as a meter on it would say it, and what is wrong with it if anything is."""
        simulation = self.simulation
        assert simulation is not None
        value = self._values().get(ref, "")
        named = f"{ref} · {value}" if value else ref
        reading = simulation.reading(ref)
        wrong = [self.say(f) for f in simulation.findings if f.ref == ref]
        if reading is None:
            left_out = any(entry.ref == ref for entry in simulation.skipped)
            said = [t("not simulated")] if left_out else []
        else:
            said = [self._states.get(reading.state, "")]
            if reading.volts is not None:
                said.append(amount(reading.volts, "V"))
            if reading.amps is not None:
                said.append(amount(reading.amps, "A"))
            # The heat it makes over time, beside a voltage and a current of this moment.
            said.append(t("{power} on average").format(
                power=amount(max(0.0, simulation.watts(ref)), "W")))
        parts = [f"{named}: " + ", ".join(word for word in said if word) if any(said) else named]
        return " · ".join([*parts, *wrong])

    def _mark_parts(self, simulation: Simulation) -> None:
        """Put on the board what the lists beside it say of its parts."""
        marks = {entry.ref: "?" for entry in simulation.skipped}
        marks.update({finding.ref: "!" for finding in simulation.findings if finding.ref})
        self.picture.set_marks(marks)
        self.sheet.set_marks(marks)

    def _on_part_pointed(self, ref: str) -> None:
        self._pointed_part = ref
        self._show_probe()

    def _on_part_picked(self, ref: str) -> None:
        """Find a part clicked on the board in the lists: what is wrong with it, what it does,
        or why it was left out."""
        for table in (self.warning_table, self.part_table, self.limits_table):
            for row in range(table.rowCount()):
                item = table.item(row, 0)
                if item is not None and item.data(Qt.ItemDataRole.UserRole) == ref:
                    self.tabs.setCurrentWidget(table)
                    table.selectRow(row)
                    table.scrollToItem(item)
                    return

    def _on_hole_pointed(self, hole: HoleCoord | None) -> None:
        self._pointed = hole
        self._show_probe()

    def _on_net_pointed(self, net_id: str) -> None:
        self._pointed_net = net_id
        self._show_probe()

    def _on_net_probed(self, net_id: str) -> None:
        index = self._node_of_net(net_id)
        self._put_on_scope(next((node for node in self._rows if node.index == index), None))

    def _on_hole_probed(self, hole: HoleCoord) -> None:
        """Put the hole's net on the scope, and find it in the list."""
        node = self._net_at(hole)
        self._on_hole_pointed(hole)
        self._put_on_scope(node)

    def _put_on_scope(self, node: Node | None) -> None:
        if node is None:
            return
        cell = self.net_table.item(self._rows.index(node), 0)
        if cell is not None:
            cell.setCheckState(Qt.CheckState.Checked)
            self.net_table.scrollToItem(cell)

    def _on_save_traces(self) -> None:
        if self.simulation is None or not self.scope.lanes:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, t("Save Traces"), str(Path(self._folder) / "traces.csv"),
            t("Tables (*.csv);;All files (*)"),
        )
        if path:
            self.save_traces(Path(path))

    def save_traces(self, path: Path) -> None:
        assert self.simulation is not None
        said = self.simulation.trace_csv([lane.node for lane in self.scope.lanes])
        try:
            write_csv(path, said)
        except OSError as error:
            self.note.setText(t("{name} could not be written: {why}").format(
                name=path.name, why=error.strerror or str(error)))
            self.note.show()

    # -- programs ----------------------------------------------------------

    def _program_rows(self, entry: Programmable) -> list[list[QWidget]]:
        ref = entry.ref
        busy = self._building is not None and not self._quietly
        building = busy and self._building is not None and self._building[0] == ref
        loaded = self._programs.get(ref)
        by_hand = loaded is None or loaded.path is None
        ready_jobs = self._ready_jobs(entry) if by_hand and not building else []
        at_work = loaded.job if loaded is not None else None
        stands_in = entry.pins.kind == "stand-in"
        name = QLabel(f"{ref} · " + (
            entry.value if stands_in and entry.value else f"{entry.hz / 1e6:g} MHz"))
        said = ElidingLabel()
        said.setText(
            t("Compiling the sketch…") if building
            else t("No program loaded") if loaded is None
            else (
                t("Blink test") if loaded.program.name == "blink"
                else t("Trying every part") if at_work is None else t("Ready program")
            )
            if loaded.path is None
            else t("{name}, found beside the board").format(name=loaded.path.name) if loaded.found
            else loaded.path.name
        )
        if loaded is None or building:
            theme.tone(said, "secondary")
        holder = QWidget()
        across = QHBoxLayout(holder)
        across.setContentsMargins(0, 0, 0, 0)

        def button(text: str, tip: str, does: Callable[[], None]) -> None:
            made = QPushButton(text)
            made.setAutoDefault(False)
            made.setToolTip(tip)
            made.setEnabled(not busy or building)
            made.clicked.connect(lambda: does())
            across.addWidget(made)

        if building:
            button(t("Stop Compiling"), "", self._stop_building)
        else:
            if not stands_in:
                button(
                    t("Load Program…"),
                    t(
                        "A compiled program (.hex), or an Arduino sketch (.ino), which the Arduino "
                        "IDE on this computer compiles."
                    ),
                    lambda: self._on_load_program(ref),
                )
            ready = self._ready_test(self.simulation, entry) if (
                loaded is None and self.simulation is not None) else None
            if ready is not None and ready.name != "blink":
                button(
                    t("Try Every Part"),
                    t(
                        "See the board work before it has a program: a ready one lights each LED, "
                        "clicks each relay, reads each sensor and writes on each display, and "
                        "says on the Serial tab what each part answers."
                    ),
                    lambda: self.run_test(ref),
                )
            elif ready is not None:
                button(
                    t("Blink Test"),
                    t(
                        "See the board work before it has a program: every pin that turns "
                        "something on goes on for half a second and off for half. Pins with a "
                        "button or a sensor on them are left alone."
                    ),
                    lambda: self.run_test(ref),
                )
            if (loaded is None or loaded.path is None) and not stands_in:
                own = self._own_file()
                written = own is not None and self._sketch(own.parent, own.stem, ref).is_file()
                button(
                    t("Open Your Program") if written else t("Write Your Own…"),
                    t(
                        "The sketch written for this board before: it opens in the Arduino IDE, "
                        "and runs here again each time you save it."
                    ) if written else t(
                        "Makes an Arduino sketch that already knows this board: every pin by "
                        "name, every part asked. It opens in the Arduino IDE to be changed, and "
                        "runs here again each time you save it."
                    ),
                    lambda: self.write_program(ref),
                )
            if loaded is not None and (path := loaded.path) is not None:
                button(t("Load Again"), t("Read the file again after you have changed it."),
                       lambda: self.load_program(ref, path))
            if loaded is not None:
                button(t("Take Out"), t("Run without the program and set its pins by hand."),
                       lambda: self._take_out(ref))
        across.addStretch(1)
        rows: list[list[QWidget]] = [[name, said], [holder]]
        above: list[list[QWidget]] = []
        if at_work is not None and ready_jobs:
            told = QLabel(jobwords.said(at_work)[1])
            told.setWordWrap(True)
            above.append([told])
            if (sent := jobwords.sends(at_work)) is not None:
                above.append([self._phone(*sent, jobwords.steers(at_work))])
        # The first thing to press on a board nobody has written a program for; and with several
        # circuits on it, how to go from one to the next.
        refs = {part.ref for part in circuit_parts(self._system)} if self._system is not None else set()
        kinds = [job for job, _ in ready_jobs]
        for job, title in zip(kinds, jobwords.titles(kinds, refs), strict=True):
            if job == at_work:
                continue
            does = QPushButton(title)
            does.setAutoDefault(False)
            does.setEnabled(not busy)
            does.setToolTip(jobwords.said(job)[1])
            if len(ready_jobs) == 1:
                theme.variant(does, "primary")
            does.clicked.connect(lambda _=False, job=job: self.run_job(ref, job))
            above.append([does])
        rows[1:1] = above
        if loaded is not None and loaded.path is not None and not building:
            said.setToolTip(str(loaded.path))
            again = QLabel(t("Runs again each time the file is saved."))
            again.setWordWrap(True)
            theme.tone(again, "secondary")
            rows.append([again])
        return rows

    def _phone(self, ref: str, letters: Sequence[tuple[str, str]], drives: bool) -> QWidget:
        """What a phone would send to the module ``ref``, to press: four to a row, or the keys that
        drive a car, ahead and back above and below the ones between. Only those are sent again for
        as long as they are held: a letter that turns a relay over would do it over and over."""
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(theme.SPACE["xs"])
        places = [(0, 1), (1, 0), (1, 1), (1, 2), (2, 1)] if drives else [
            divmod(k, 4) for k in range(len(letters))]
        for (letter, does), (row, column) in zip(letters, places, strict=True):
            push = QPushButton(does)
            push.setAutoDefault(False)
            push.setToolTip((
                t("Sends {letter} to {ref} from the phone, and again for as long as you hold it.") if drives
                else t("Sends {letter} to {ref} from the phone.")).format(letter=letter, ref=ref))
            push.pressed.connect(lambda letter=letter: self._send_letter(ref, letter, drives))
            push.released.connect(self._let_go)
            # What is left over for a second row may be longer than the ones above it.
            grid.addWidget(push, row, column, 1, 1 if drives or not row else 2)
        grid.setColumnStretch(4, 1)
        return holder

    def _send_letter(self, ref: str, letter: str, again: bool) -> None:
        far = self._speakers.get(ref)
        if self.simulation is None or not isinstance(far, Far):
            return
        far.says(letter.encode())
        self._holding = (ref, letter, self.simulation.time) if again else None

    def _let_go(self) -> None:
        self._holding = None

    def _sketch(self, folder: Path, board: str, ref: str) -> Path:
        chips = len(self.simulation.programmable) if self.simulation is not None else 1
        return sketch_of(folder, board, ref, alone=chips < 2)

    def write_program(self, ref: str) -> None:
        """Make a sketch for this board to go on from, or find the one made before, and open it
        where it is written: what the circuit is for, or else the ready test, which has every pin
        by name and asks every part. That one as well where there are several circuits and none of
        their programs was picked."""
        report, jobs, loaded = self._report(ref), self._jobs(ref), self._programs.get(ref)
        found = loaded.job if loaded is not None and loaded.job is not None else (
            jobs[0] if len(jobs) == 1 else None)
        if report is None or self._system is None or self.simulation is None:
            return
        own = self._own_file()
        folder = str(own.parent) if own is not None else QFileDialog.getExistingDirectory(
            self, t("Choose Folder for Arduino Sketch"), self._folder)
        if not folder:
            return
        board = own.stem if own is not None else self._system.meta.name
        path = self._sketch(Path(folder), board, ref)
        try:
            if not path.exists():
                path.parent.mkdir(exist_ok=True)
                starts, text = (
                    ("the test that tries every part of the board",
                     generate_arduino_smoke_test(report, board))
                    if found is None else
                    ("a program that does what the circuit is for", job_sketch(found, report, board)))
                path.write_text(
                    f"// Yours to change: it starts as {starts}.\n"
                    "// Save it, and the simulation in Perfboard Studio runs it again.\n" + text,
                    encoding="utf-8", newline="\n",
                )
        except OSError as error:
            self._refuse(t("{name} could not be written: {why}").format(
                name=path.name, why=error.strerror or str(error)))
            return
        self.load_program(ref, path)
        if self._program_note:  # No compiler here: where the sketch is, all the same.
            self._refuse(f"{t('Saved as {path}.').format(path=path)} {self._program_note}")
        open_in_editor(path)

    def _look_for_saved(self) -> None:
        """Read a program again that has been saved since: one second after, as an editor that
        saves by itself does it in the middle of a word."""
        if self._building is not None:
            return
        for ref, (path, read) in list(self._read.items()):
            now = saved_at(path)
            still = now == self._seen.get(ref, read)
            self._seen[ref] = now
            if now is not None and now != read and still:
                self.load_program(ref, path, again=True)
                return

    def _entry(self, ref: str) -> Programmable | None:
        if (simulation := self.simulation) is None:
            return None
        return next((e for e in (*simulation.programmable, *simulation.stand_ins) if e.ref == ref), None)

    def run_test(self, ref: str) -> None:
        """Run what is ready for a chip (``_ready_test``), and show what it says if it speaks."""
        simulation = self.simulation
        entry = self._entry(ref)
        ready = self._ready_test(simulation, entry) if simulation is not None and entry else None
        if ready is not None:
            self._run_ready(ref, ready)

    def run_job(self, ref: str, job: Job | None = None) -> None:
        """Run what a circuit round a chip is for: ``job``, or the first of them."""
        entry = self._entry(ref)
        for one, ready in self._ready_jobs(entry) if entry is not None else []:
            if job is None or one == job:
                self._run_ready(ref, ready, one)
                return

    def _run_ready(self, ref: str, ready: Program, job: Job | None = None) -> None:
        self._forget_file(ref)
        self._program_note = ""
        self._programs[ref] = LoadedProgram(None, ready, job=job)
        self.restart()
        if ready.name != "blink":
            self.serial_box.setCurrentIndex(self.serial_box.findData(ref))
            self.tabs.setCurrentWidget(self.serial_tab)

    def _on_load_program(self, ref: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, t("Load Program"), self._folder, t("Programs (*.hex *.ino);;All files (*)")
        )
        if path:
            self.load_program(ref, Path(path))

    def load_program(
        self, ref: str, path: Path, *, found: bool = False, again: bool = False
    ) -> None:
        """Put a ``.hex`` into a chip, or compile an ``.ino`` first. ``again``: nobody asked for
        it here, the file was saved."""
        if self._quietly:
            self._drop_building()
        self._read[ref] = (path, saved_at(path))
        self._seen.pop(ref, None)
        self._beside_tried = True
        self._folder = str(path.parent)
        if path.suffix.lower() == ".ino":
            self._compile(ref, path, quietly=again)
            return
        if again and (was := self._programs.get(ref)) is not None:
            found = was.found
        try:
            # More than any program for the chip takes; a wrong file is not read to its end.
            with path.open("rb") as file:
                text = file.read(1 << 20).decode("ascii", "replace")
        except OSError as error:
            self._refuse(t("{name} could not be read: {why}").format(
                name=path.name, why=error.strerror or str(error)))
            return
        self._put_in(ref, path, text, found=found)

    def _put_in(self, ref: str, path: Path, text: str, *, found: bool = False) -> None:
        try:
            program = Program.from_hex(path.name, text)
        except HexError as error:
            self._refuse(refusals()[error.code].format(name=path.name, line=error.line))
            return
        self._program_note = ""
        self._programs[ref] = LoadedProgram(path, program, found)
        self.restart()

    def _refuse(self, why: str) -> None:
        self._program_note = why
        self._fill_knobs()

    def _forget_file(self, ref: str) -> None:
        """Nothing saved from now on is for this chip."""
        if self._quietly:
            self._drop_building()
        self._read.pop(ref, None)

    def _take_out(self, ref: str) -> None:
        self._forget_file(ref)
        self._beside_tried = True
        self._programs.pop(ref, None)
        self._program_note = ""
        self._rebuild()

    def _compile(self, ref: str, path: Path, *, quietly: bool = False) -> None:
        entry = next((e for e in self.simulation.programmable if e.ref == ref),
                     None) if self.simulation is not None else None
        if entry is None or self._building is not None:
            return
        compiler = find_compiler()
        if compiler is None:
            self._refuse(
                t(
                    "Arduino IDE 2 was not found on this computer, so a sketch cannot be "
                    "compiled here. In the IDE that has it choose Sketch ▸ Export Compiled "
                    "Binary, and load the .hex it makes."
                )
            )
            return
        build = SketchBuild(compiler, path, entry, self)
        self._building = (ref, build)
        self._quietly = quietly
        if not quietly:
            self._program_note = ""

        def done(text: str, said: str) -> None:
            build.deleteLater()
            if self._building is None or self._building[1] is not build:
                return  # Given up for something else.
            self._building, self._quietly = None, False
            at = self.tabs.indexOf(self.compiler_text)
            read = self.tabs.currentIndex() == at
            self.compiler_text.setPlainText(said)
            self.tabs.setTabVisible(at, not text)
            if text:
                self._put_in(ref, path, text)
                if read:
                    self.tabs.setCurrentWidget(self.serial_tab)
            elif quietly and ref in self._programs:
                self._refuse(
                    t(
                        "{name} does not compile as it is saved now: the Compiler tab says why. "
                        "The one before it runs on."
                    ).format(name=path.name)
                )
            elif f"'{TINY_CORE}:avr' not found" in said:
                self._refuse(
                    t(
                        "The Arduino IDE compiles for an ATtiny85 once it has ATTinyCore. In its "
                        "Preferences put {url} under Additional boards manager URLs, then install "
                        "ATTinyCore from the Boards Manager."
                    ).format(url=TINY_CORE_URL)
                )
            else:
                if not quietly:
                    self.tabs.setCurrentIndex(at)
                self._refuse(
                    t("{name} did not compile: the Compiler tab says why.").format(name=path.name)
                )

        build.done.connect(done)
        if not quietly:  # A knob is not taken out of the hand that is turning it.
            self._fill_knobs()
        build.start()

    def _drop_building(self) -> None:
        """Give up a build whose answer nobody waits for any more."""
        given_up, self._building, self._quietly = self._building, None, False
        if given_up is not None:
            given_up[1].stop()

    def _stop_building(self) -> None:
        if self._building is not None:
            self._building[1].stop()

    # -- the serial port ---------------------------------------------------

    def _fill_serial(self) -> None:
        assert self.simulation is not None
        #: Everybody who says something to a person: the chips, and what a Bluetooth module or a
        #: radio has at its far end.
        self._speakers = {
            **self.simulation.chips,
            **{ref: model.far for ref, model in self.simulation.models.items()
               if model.far is not None},
        }
        self._heard = {
            ref: codecs.getincrementaldecoder("utf-8")("replace") for ref in self._speakers
        }
        self._papers = dict.fromkeys(self._speakers, "")
        self.serial_text.clear()
        names = [
            ref if ref in self.simulation.chips else t("{ref}, the far end").format(ref=ref)
            for ref in self._speakers
        ]
        if [self.serial_box.itemText(k) for k in range(self.serial_box.count())] != names:
            with QSignalBlocker(self.serial_box):
                self.serial_box.clear()
                for name, ref in zip(names, self._speakers, strict=True):
                    self.serial_box.addItem(name, ref)
        self.serial_box.setVisible(len(names) > 1)
        self.tabs.setTabVisible(self.tabs.indexOf(self.serial_tab), bool(names))

    def _fill_files(self) -> None:
        """The cards' tab, after the serial one, there only where there is a card."""
        assert self.simulation is not None
        self._cards = {ref: model.files for ref, model in self.simulation.models.items()
                       if model.files is not None}
        self._written = {}
        self.file_table.setRowCount(0)
        self.tabs.setTabVisible(self.tabs.indexOf(self.files_tab), bool(self._cards))
        self._show_file()

    def _look_at_files(self) -> None:
        there = {(ref, name): data for ref, files in self._cards.items()
                 for name, data in files().items()}
        if there == self._written:
            return
        names, self._written = list(self._written), there
        table = self.file_table
        if names != list(there):
            chosen = self._file_chosen(names)
            with QSignalBlocker(table):
                table.setRowCount(len(there))
                for row, (ref, name) in enumerate(there):
                    _put(table, row, 0, name if len(self._cards) == 1 else f"{ref} · {name}")
                table.selectRow(list(there).index(chosen) if chosen in there else 0)
        for row, data in enumerate(there.values()):
            _put(table, row, 1, t("{count} bytes").format(count=len(data)))
        self._show_file()

    def _file_chosen(self, among: list[tuple[str, str]]) -> tuple[str, str] | None:
        row = self.file_table.currentRow()
        return among[row] if 0 <= row < len(among) else None

    def _show_file(self) -> None:
        chosen = self._file_chosen(list(self._written))
        self.file_button.setEnabled(chosen is not None)
        data = self._written[chosen] if chosen is not None else b""
        said = data[-_PAPER:].decode("utf-8", "replace").replace("\r", "").replace("\0", "·")
        if said != self.file_text.toPlainText():
            bar = self.file_text.verticalScrollBar()
            at, follow = bar.value(), bar.value() >= bar.maximum() - 2
            self.file_text.setPlainText(said)
            bar.setValue(bar.maximum() if follow else at)

    def _on_save_file(self) -> None:
        chosen = self._file_chosen(list(self._written))
        if chosen is None:
            return
        said, _ = QFileDialog.getSaveFileName(
            self, t("Save File"), str(Path(self._folder) / chosen[1].split("/")[-1])
        )
        if not said:
            return
        path = Path(said)
        try:
            path.write_bytes(self._written[chosen])
        except OSError as error:
            self.note.setText(t("{name} could not be written: {why}").format(
                name=path.name, why=error.strerror or str(error)))
            self.note.show()

    def _hear(self) -> None:
        for ref, speaker in self._speakers.items():
            said = self._heard[ref].decode(speaker.take_sent()).replace("\r", "")
            if not said:
                continue
            here = self.serial_box.currentData()
            self._papers[ref] = (self._papers[ref] + said)[-_PAPER:]
            if ref != here:
                # Whoever speaks first is shown, where nobody has yet.
                if not self._papers.get(here) and not self.serial_line.text():
                    self.serial_box.setCurrentIndex(self.serial_box.findData(ref))
                continue
            bar = self.serial_text.verticalScrollBar()
            follow = bar.value() >= bar.maximum() - 2
            cursor = QTextCursor(self.serial_text.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText(said)
            if follow:
                bar.setValue(bar.maximum())

    def _on_speaker_chosen(self) -> None:
        self.serial_text.setPlainText(self._papers.get(self.serial_box.currentData(), ""))
        bar = self.serial_text.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_serial_sent(self) -> None:
        run = self._speakers.get(self.serial_box.currentData())
        said = (self.serial_line.text() + "\n").encode()
        if isinstance(run, Far):
            run.says(said)
        elif run is not None:
            run.send(said)
        else:
            return
        self.serial_line.clear()

    # -- the knobs ---------------------------------------------------------

    def _fill_knobs(self) -> None:
        assert self.simulation is not None
        simulation = self.simulation
        while (taken := self._knob_rows.takeAt(0)) is not None:
            widget = taken.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._supply_amps = {}
        self._supply_marks = {}
        self._control_widgets = {}
        self._holding = None  # The button that was down is gone, and nothing says it was let go.
        if chips := [*simulation.programmable, *self._standing]:
            self._knob_rows.addWidget(_heading(t("Programs")))
            self._knob_rows.addWidget(self._grid(
                [row for entry in chips for row in self._program_rows(entry)]
            ))
            if self._program_note:
                note = QLabel(self._program_note)
                note.setWordWrap(True)
                theme.tone(note, "warning")
                self._knob_rows.addWidget(note)
        if simulation.supplies:
            self._knob_rows.addWidget(_heading(t("Power")))
            self._knob_rows.addWidget(self._grid(
                [self._supply_row(supply) for supply in simulation.supplies]
            ))
        if simulation.controls:
            self._knob_rows.addWidget(_heading(t("Controls")))
            self._knob_rows.addWidget(self._grid(
                [self._control_row(control) for control in simulation.controls
                 if control.kind != "key" and control.ref not in self._blocks]
                + [self._block_row(ref) for ref in self._blocks]
                + [self._keypad_row(ref) for ref in dict.fromkeys(
                    control.ref for control in simulation.controls if control.kind == "key"
                )]
            ))
        if simulation.drive_pins:
            self._knob_rows.addWidget(_heading(t("Pins you set")))
            refs = dict.fromkeys(pin.ref for pin in simulation.drive_pins)
            self._knob_rows.addWidget(self._grid(
                [self._blink_row(ref, pins) for ref in refs
                 if (pins := simulation.drives_that_turn_on(ref))]
                + [self._drive_row(pin) for pin in simulation.drive_pins]
            ))
        self.sound = None
        if ends := jacks(simulation):
            self._knob_rows.addWidget(_heading(t("Sound")))
            self.sound = SoundRow(self._copied, *ends)
            self._knob_rows.addWidget(self.sound)
        self._knob_rows.addStretch(1)

    @staticmethod
    def _grid(rows: Sequence[Sequence[QWidget]]) -> QWidget:
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, theme.SPACE["md"])
        grid.setHorizontalSpacing(theme.SPACE["md"])
        grid.setVerticalSpacing(theme.SPACE["xs"])
        for y, row in enumerate(rows):
            if len(row) == 1:  # the whole width, not the names' column and what is left of it
                grid.addWidget(row[0], y, 0, 1, -1)
                continue
            for x, widget in enumerate(row):
                grid.addWidget(widget, y, x)
        grid.setColumnStretch(1, 1)
        return holder

    def _supply_row(self, supply: Supply) -> list[QWidget]:
        on = QCheckBox(supply.label)
        on.setChecked(supply.on)
        box = NumberBox()
        box.setRange(0.0 if supply.hz else -60.0, 60.0)
        box.setDecimals(2)
        box.setSingleStep(0.5)
        box.setSuffix(" V AC" if supply.hz else " V")
        box.setKeyboardTracking(False)
        box.setValue(supply.volts)
        mark = QLabel(t("assumed") if supply.assumed else "")
        mark.setToolTip(t("Nothing on the board says this voltage. Set the one you will use."))
        theme.tone(mark, "warning")
        amps = QLabel("")
        theme.tone(amps, "secondary")
        self._supply_amps[supply.id] = amps
        self._supply_marks[supply.id] = mark

        def turned() -> None:
            if self.simulation is not None:
                self.simulation.set_supply(supply.id, box.value(), on.isChecked())
                self.power.changed()
                self._not_heard()
                self._top = 0.0
                mark.setText("")

        box.valueChanged.connect(turned)
        on.toggled.connect(turned)
        return [on, box, amps, mark]

    def _control_row(self, control: Control) -> list[QWidget]:
        key = control.key
        name = self._named(control)
        widget: QWidget
        if control.kind in SPRING_BACK:
            push = QPushButton(
                t("Touch") if control.kind == "touch" else t("Clap") if control.kind == "clap" else t("Hold down"))
            push.setAutoDefault(False)
            push.pressed.connect(lambda: self._turn(key, 1.0))
            push.released.connect(lambda: self._turn(key, 0.0))
            widget = push
        elif control.kind in STAY:
            tick = QCheckBox(
                t("Something moves") if control.kind == "motion"
                else t("Magnet beside it") if control.kind == "magnet"
                else t("Another radio answers") if control.kind == "partner"
                else t("It sees the sky") if control.kind == "sky"
                else t("A card is in it") if control.kind == "memory"
                else t("A finger on it") if control.kind == "finger"
                else contact_words().get(control.by, t("Closed"))
            )
            tick.setChecked(control.value > 0.5)
            tick.toggled.connect(lambda closed: self._turn(key, float(closed)))
            widget = tick
        elif control.kind in ("throw", "card"):
            choice = QComboBox()
            choice.addItems([
                _thrown(control, side) if control.kind == "throw"
                else t("Card {number}").format(number=side) if side else t("No card")
                for side in control.choices
            ])
            choice.setCurrentIndex(round(control.value))
            choice.currentIndexChanged.connect(lambda k: self._turn(key, float(k)))
            widget = choice
        else:
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(round(control.value * 100))
            said = QLabel(knob_text(control.kind, control.value))
            theme.tone(said, "secondary")
            said.setMinimumWidth(said.fontMetrics().horizontalAdvance("-0000 G"))

            def moved(position: int) -> None:
                said.setText(knob_text(control.kind, position / 100))
                self._turn(key, position / 100)

            slider.valueChanged.connect(moved)
            says, asks = slider_words()[control.kind]
            slider.setToolTip(asks)
            self._control_widgets[key] = slider
            changes = QLabel(says)
            theme.tone(changes, "secondary")
            named = QWidget()
            lines = QVBoxLayout(named)
            lines.setContentsMargins(0, 0, 0, 0)
            lines.setSpacing(0)
            lines.addWidget(name)
            lines.addWidget(changes)
            return [named, slider, said]
        self._control_widgets[key] = widget
        return [name, widget]

    def _block_row(self, ref: str) -> list[QWidget]:
        """A block of switches as it lies on the board: one part, and its levers numbered."""
        assert self.simulation is not None
        named = QWidget()
        lines = QVBoxLayout(named)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(0)
        says = QLabel(t("Ticked: slid to ON"))
        theme.tone(says, "secondary")
        lines.addWidget(self._labelled(ref, ref))
        lines.addWidget(says)
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(theme.SPACE["xs"])
        for at, control in enumerate(self._blocks[ref]):
            tick = QCheckBox(control.which)
            tick.setChecked(control.value > 0.5)
            tick.toggled.connect(lambda on, key=control.key: self._turn(key, float(on)))
            self._control_widgets[control.key] = tick
            grid.addWidget(tick, at // 4, at % 4)
        return [named, holder]

    def _named(self, control: Control) -> QLabel:
        """Which part a control is on, by what is written on it too: "U1 · DHT22"."""
        # Where the words beside it say which of its own it is, a "RH" says no more. A switch's are
        # the same for every one, and the name printed at it is what tells it.
        said = control.kind in slider_words() or control.kind == "clap" or control.by in ("thermocouple", "electrodes")
        alone = self.simulation is not None and sum(
            c.ref == control.ref and c.kind == control.kind for c in self.simulation.controls) == 1
        return self._labelled(control.ref, control.ref if said and alone else control.key)

    def _labelled(self, ref: str, name: str) -> QLabel:
        value = self._values().get(ref, "")
        whole = f"{name} · {value}" if value and value != ref else name
        label = QLabel()
        label.setText(label.fontMetrics().elidedText(
            whole, Qt.TextElideMode.ElideRight, CONTROL_NAME_PX))
        if label.text() != whole:
            label.setToolTip(whole)
        return label

    def _keypad_row(self, ref: str) -> list[QWidget]:
        """A keypad or a remote control as it is held in the hand, or the pads of an MPR121."""
        assert self.simulation is not None
        keys = {c.which: c.key for c in self.simulation.controls if c.ref == ref}
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(theme.SPACE["xs"])
        rows: Sequence[Sequence[str]] = (
            KEYS if "D" in keys else TOUCHES if "11" in keys else REMOTE)
        for y, names in enumerate(rows):
            for x, name in enumerate(names):
                if (key := keys.get(name)) is None:
                    continue
                push = QPushButton(name)
                push.setAutoDefault(False)
                push.pressed.connect(lambda key=key: self._turn(key, 1.0))
                push.released.connect(lambda key=key: self._turn(key, 0.0))
                self._control_widgets[key] = push
                grid.addWidget(push, y, x)
        return [QLabel(ref), holder]

    def _blink_row(self, ref: str, pins: Sequence[str]) -> list[QWidget]:
        """What the ready blink is for a chip whose program runs here, for one whose does not."""
        assert self.simulation is not None
        blinks = all(self.simulation.drive(pin).kind == "square" for pin in pins)
        button = QPushButton(t("Stop Blinking") if blinks else t("Blink Test"))
        button.setAutoDefault(False)
        button.setToolTip(t(
            "Its program does not run here. This turns every pin that turns something on, on for "
            "half a second and off for half, to see the board work. Pins with a button or a "
            "sensor on them are left alone."
        ))
        button.clicked.connect(lambda: self.blink_by_hand(ref, not blinks))
        return [QLabel(ref), button]

    def blink_by_hand(self, ref: str, on: bool = True) -> None:
        if self.simulation is None:
            return
        self._has_turned = True
        volts = {pin.id: pin.volts for pin in self.simulation.drive_pins}
        for pin in self.simulation.drives_that_turn_on(ref):
            self.simulation.set_drive(pin, Drive("square" if on else "open", volts[pin], 1.0))
        self.power.changed()
        self._fill_knobs()

    def _drive_row(self, pin: DrivePin) -> list[QWidget]:
        assert self.simulation is not None
        now = self.simulation.drive(pin.id)
        name = QLabel(f"{pin.ref} {pin.name or pin.pin}")
        kind = QComboBox()
        words = drive_kinds()
        if pin.audio:
            words |= {"open": t("Nothing plugged in"), "sine": t("A guitar's note")}
        for key in ("open", GUITAR.kind) if pin.audio else DRIVE_KINDS:
            kind.addItem(words[key], key)
        kind.setCurrentIndex(kind.findData(now.kind))
        rate = NumberBox()
        rate.setRange(0.1, 1e6)
        rate.setDecimals(1)
        rate.setSuffix(" Hz")
        rate.setKeyboardTracking(False)
        rate.setValue(GUITAR.hz if pin.audio and now.kind == "open" else now.hz)
        rate.setVisible(now.kind in ("square", "sine"))

        def changed() -> None:
            chosen: DriveKind = kind.currentData()
            rate.setVisible(chosen in ("square", "sine"))
            self._has_turned = True
            if self.simulation is None:
                return
            starts = self.simulation.drive(pin.id).kind != chosen
            self.simulation.set_drive(pin.id, Drive(chosen, pin.volts, rate.value()))
            self.power.changed()
            self._not_heard()
            if starts and pin.audio and chosen == GUITAR.kind and self.window_box.currentData() > _NOTE_WINDOW:
                # On any longer one a note is a solid band.
                self.window_box.setCurrentIndex(WINDOWS.index(_NOTE_WINDOW))

        kind.currentIndexChanged.connect(changed)
        rate.valueChanged.connect(changed)
        return [name, kind, rate]

    def _turn(self, key: str, value: float) -> None:
        self._has_turned = True
        if self.simulation is not None:
            self.simulation.set_control(key, value)
            self.power.changed()
            self._not_heard()

    def _not_heard(self) -> None:
        if self.sound is not None and self.simulation is not None and (ends := jacks(self.simulation)):
            self.sound.explain(*ends)

    def _on_part_pressed(self, ref: str) -> None:
        """A press on the board turns the same knob the list does, and the list shows it."""
        widget = self._control_widgets.get(ref)
        if isinstance(widget, QPushButton):
            widget.setDown(True)
            self._turn(ref, 1.0)
        elif isinstance(widget, QCheckBox):
            widget.toggle()
        elif isinstance(widget, QComboBox):
            widget.setCurrentIndex((widget.currentIndex() + 1) % max(1, widget.count()))

    def _on_part_released(self, ref: str) -> None:
        widget = self._control_widgets.get(ref)
        if isinstance(widget, QPushButton):
            widget.setDown(False)
            self._turn(ref, 0.0)

    def refresh_values(self) -> None:
        """Values are written another way now: every one of them again, and the run goes on. A
        circuit started over because of how 4.7k is spelt would lose what it was doing."""
        self._sheet_due = True
        if self.simulation is not None:
            self._fill_parts(self.simulation)
            # A button held down is made anew and never told that it was let go.
            for key, widget in self._control_widgets.items():
                if isinstance(widget, QPushButton) and widget.isDown():
                    self._turn(key, 0.0)
            self._fill_knobs()
            self.faults.say_values(self._values())
            self.power.say_values(self._values())
        self.refresh_theme()

    def refresh_theme(self) -> None:
        self.save_button.setIcon(icons.icon("export"))
        if self._shown is not None:
            self.picture.show_board(self._shown, self._lookup)
            self._take_copper()
        if self.simulation is not None:
            self._show_flow(0.0)
            self._fill_limits()
            self._show_tables()
            self._show()
        self.power.refresh_theme()
        self.traffic.refresh_theme()


def _display_for(screen: LcdScreen | DotScreen | ColourScreen | Lights | None) -> Display:
    if isinstance(screen, ColourScreen):
        return Colours()
    if isinstance(screen, Lights):
        return Lamps()
    return Dots() if isinstance(screen, DotScreen) else Glass()


#: How many letters of what somebody said are kept to be shown again.
_PAPER = 200_000
#: How often a phone's button that is held sends its letter again, in seconds of the run.
_AGAIN_S = 0.4


def switch_blocks(simulation: Simulation) -> dict[str, list[Control]]:
    """The parts that are several plain switches in one body, and each one's own."""
    blocks: dict[str, list[Control]] = {}
    for control in simulation.controls:
        if control.kind == "contact" and control.which.isdecimal():
            blocks.setdefault(control.ref, []).append(control)
    return blocks


def contact_words() -> dict[str, str]:
    """What closes a contact, said of the thing that works it: a shut door and a closed contact
    are one word in Turkish, and a float's contact closes on a full tank."""
    return {
        "door": t("The door is shut"),
        "float": t("The water lifts it"),
        "magnet": t("Magnet beside it"),
        "upright": t("It stands upright"),
        "pushed": t("Something pushes it"),
        "thermocouple": t("Its thermocouple is connected"),
        "electrodes": t("Its electrodes are on the skin"),
    }


def _thrown(control: Control, side: str) -> str:
    if control.by == "pushed" and side in ("NC", "NO"):
        return (t("Let go: joined to {pin}") if side == "NC" else t("Pushed: joined to {pin}")).format(pin=side)
    return t("Joined to {pin}").format(pin=side)


def slider_words() -> dict[str, tuple[str, str]]:
    """What each kind of slider sets: the words beside it, and its tooltip."""
    return {
        "pot": (t("Its knob"), t("How far the knob is turned.")),
        "light": (t("Light on it"), t("How bright it is.")),
        "temperature": (t("Its temperature"), t("How warm it is.")),
        "load": (t("Load on it"), t("How hard its shaft is held back.")),
        "distance": (t("Distance"), t("How far away what is in front of it stands.")),
        "field": (t("Magnetic field"), t("How strong the magnet beside it is, and which pole.")),
        "turn": (t("Its shaft"), t("How many clicks it is turned: the arrow keys turn it one at a time.")),
        "pressure": (t("Air pressure"), t("The pressure of the air: 1013 hPa at the sea.")),
        "co2": (t("Carbon dioxide"), t("How stale the air is: 400 ppm outdoors, 1500 in a full room with its windows shut.")),
        "pulse": (t("Heartbeat"), t("How fast the heart beats: 60 to 100 a minute at rest.")),
        "tilt": (t("Tipped over"), t("How far it is tipped over: in the middle it lies flat.")),
        "humidity": (t("Humidity"), t("How damp the air is.")),
        "moisture": (t("Moisture"), t("How wet the soil is.")),
        "draw": (t("What it draws"), t("How much current what is plugged in here takes.")),
        "current": (t("Measured current"), t("The current through its screw terminals.")),
        "reflection": (t("Light it gets back"), t("How much of its own light comes back to it.")),
        "signal": (t("What it gives"), t("Its output, as a share of its supply.")),
        "weight": (t("Weight on it"), t("What lies on its load cell.")),
        "loudness": (t("Loudness"), t("How loud it is around it.")),
        "colour": (t("Colour before it"), t("The colour of what it looks at.")),
        "angle": (t("Turned to"), t("How far round it is turned.")),
        "heat": (t("Heat"), t("How hot the end of its wires is.")),
        "output": (t("Its output"), t("What its trimmer is set to.")),
        "lean": (t("Its stick"), t("How far the stick is pushed: in the middle it is let go.")),
    }


def colour_names() -> dict[str, str]:
    return {
        "white": t("White"), "red": t("Red"), "orange": t("Orange"), "yellow": t("Yellow"),
        "green": t("Green"), "cyan": t("Cyan"), "blue": t("Blue"), "purple": t("Purple"),
        "black": t("Black"),
    }


def knob_text(kind: str, value: float) -> str:
    if kind == "field":
        return f"{gauss(value):+.0f} G" if abs(value - 0.5) > 1e-6 else "0 G"
    if kind == "current":
        return f"{sensed_amps(value):+.1f} A" if abs(value - 0.5) > 1e-6 else "0 A"
    if kind == "draw":
        return f"{value * LOAD_AMPS_MOST:.2f} A"
    if kind == "weight":
        return f"{weighed_kg(value):.2f} kg"
    if kind == "colour":
        return colour_names()[seen_colour(value)]
    if kind == "angle":
        return f"{turned_degrees(value):.0f}°"
    if kind == "heat":
        return f"{heat_degrees(value):.0f} °C"
    if kind == "output":
        return f"{trimmed_volts(value):.1f} V"
    if kind == "pressure":
        return f"{hectopascals(value):.0f} hPa"
    if kind == "co2":
        return f"{co2_ppm(value):.0f} ppm"
    if kind == "pulse":
        return t("{number} a minute").format(number=round(beats_a_minute(value)))
    if kind == "tilt":
        return f"{tilt_degrees(value):+.0f}°" if round(tilt_degrees(value)) else "0°"
    if kind == "turn":
        return f"{clicks(value):+d}" if clicks(value) else "0"
    if kind == "distance":
        return f"{distance_cm(value):.0f} cm"
    if kind == "temperature":
        low, high = TEMPERATURE_RANGE
        return f"{low + (high - low) * value:.0f} °C"
    return f"{value * 100:.0f} %"


_OUTPUT = re.compile(r"^(OUT|Q\d*|Y\d*|VOUT)\b|OUT\d*$", re.IGNORECASE)


def _ranked(simulation: Simulation) -> list[Node]:
    """The nets that are no rail, the likeliest to be worth looking at first: what is called
    an output, what a chip drives, then the rest by name, 2 before 10."""
    driven = {node for model in simulation.models.values() for node in model.drives}

    def by_name(name: str) -> list[tuple[int, str]]:
        return [(int(p), "") if p.isdigit() else (0, p) for p in re.split(r"([0-9]+)", name)]

    return sorted(
        (node for node in simulation.nodes if not node.supply),
        key=lambda node: (
            _OUTPUT.search(node.name) is None, node.index not in driven, by_name(node.name)
        ),
    )


def first_lanes(simulation: Simulation) -> list[str]:
    """The signals to look at before anybody says: what goes in and out of the audio jacks where
    there are any, and the rails when there is nothing else."""
    ranked = _ranked(simulation) or [node for node in simulation.nodes if node.index != 0]
    names = dict.fromkeys(_heard(simulation) + [node.name for node in ranked])
    return list(names)[: MOST_LANES - 1]


def _heard(simulation: Simulation) -> list[str]:
    """The nets on the audio jacks."""
    there = {pin.node for pin in simulation.drive_pins if pin.audio}
    return [node.name for node in simulation.nodes if node.index in there]


def livelier_lanes(simulation: Simulation, showing: Sequence[str]) -> list[str]:
    """``showing`` with each line that stands still given up for a net that moves, once the
    circuit has run a little. A 555's CTRL is a straight line at two thirds of its supply, and
    it had the place of the capacitor's rise and fall, which is what sets the pace. An output
    keeps its lane: one that has not changed yet is what is being waited for, and so do the
    audio jacks, which are still until somebody plays."""
    heard = _heard(simulation)
    began = simulation.trace[0][0] if simulation.trace else 0.0
    # Past the first moments, in which everything rises from nothing to where it stays.
    after = began + (simulation.time - began) * 0.2
    seen = [volts for at, volts in simulation.trace if at >= after]
    if len(seen) < 3:
        return list(showing)
    reach = {
        node.name: max(v[node.index] for v in seen) - min(v[node.index] for v in seen)
        for node in simulation.nodes
    }
    most = max(max(map(abs, volts)) for volts in seen)
    moving = [
        node.name for node in _ranked(simulation)
        if node.name not in showing and reach[node.name] > 0.05 * most
    ]
    return [
        moving.pop(0)
        if moving and name not in heard and _OUTPUT.search(name) is None and reach.get(name, 0.0) < 0.01 * most
        else name
        for name in showing
    ]


__all__ = [
    "BoardPicture",
    "LoadedProgram",
    "Scope",
    "SimulationWindow",
    "amount",
    "amount_of_time",
    "drive_kinds",
    "first_lanes",
    "livelier_lanes",
    "messages",
    "refusals",
    "scale_of",
    "states",
    "window_label",
]
