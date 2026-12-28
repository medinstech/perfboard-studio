# Examples

Twelve finished circuits, each shipped twice: as the `.net` a schematic tool exports, and as
the `.perf` that importing, placing and routing it produces. One **system** —
`relay-and-supply` — which is two of them on two boards with a cable between, as one
schematic and one file. And one **project** —
[`ne555-blinker/`](./ne555-blinker/) — which is the other end of the same workflow: a
circuit that has been drawn and not yet built. Start there if what you want to see is how
the tool goes from a schematic to a board.

```sh
perfboard-studio examples/lm317-supply.perf     # open the finished board
```

...or start from the netlist the way you would with your own circuit: **File → Import
from KiCad**, then follow the header's steps -- **Choose a Board**, **Place on the Board**
(`Ctrl+Shift+A` arranges it again from another seed), `Ctrl+R` to wire,
`Ctrl+B` for the build guide.

Every board below is one a supplier stocks, in the exact size on the packet, with the
finger strips down two edges and the screw hole in each corner it is sold with — and it is
the size this application's own **Choose a Board** recommends for that circuit, placed the
way **Place on the Board** then places it: the build script asks the same question the
window does, and the answer is tried rather than estimated — the circuit is placed, routed
and checked on a roomy board and on each size below it, and the smallest that builds as well
wins. They used to be on grids nobody sells (32 × 22, 30 × 20), and after that on sizes
written into the script by hand — atmega328-relay's said 9 × 15 cm, and it builds just as
cleanly on 7 × 9.

| | parts | board | what it is there to show |
|---|---|---|---|
| **two-led-flasher** | 11 | **2 × 8 cm**, 6 × 28, FR-4 | A first project: two BC547s take turns switching each other off, with an LED on each, on 4.5 V. No chip, so what it does can be followed with a finger. |
| **night-light** | 7 | **2 × 8 cm**, 6 × 28, FR-4 | A first project: a white LED that comes on in the dark. A GL5528 light sensor, one BC547 and 9 V; RV1 sets how dark it has to be. |
| **ne555-astable** | 8 | **2 × 8 cm**, 6 × 28, FR-4 | The starting point. A 555 flashing an LED — the circuit everybody has built. |
| **lm317-supply** | 11 | **3 × 7 cm**, 10 × 24, FR-4 | A hot part. The regulator is a TO-220, so the heat-proximity rule has something to measure. |
| **lpb1-booster** | 12 | **5 × 7 cm**, 18 × 24, **FR-2** | The material mattering. Phenolic is what a pedal actually gets built on and it is the board whose pads lift, so the guide drops the iron 30 °C (350 → 320) and cuts the dwell from 3 s to 2 s. |
| **arduino-io-shield** | 11 | **2 × 8 cm**, 6 × 28, FR-4 | Headers. Two of them, 8-pin and 6-pin, which is what a shield mostly is — and the case where lead bends and short traces do nearly all the work. |
| **parking-sensor** | 12 | **6 × 8 cm**, 22 × 27, FR-4 | A program beside the board. An Arduino Nano, an HC-SR04, three LEDs and a buzzer through a BC547, on 9 V: the nearer something is, the more lights and the faster the beep. 21 conductors, a 33-step guide. Move the distance slider in the simulator and watch. |
| **room-thermometer** | 8 | **5 × 7 cm**, 18 × 24, FR-4 | A display that runs. An Arduino Nano, a DHT22, an LCD 1602 over I2C on a cable and a blue LED, on 9 V: the display follows the sensor's temperature and humidity sliders, and the LED lights from 60 % humidity. 17 conductors, a 25-step guide. |
| **atmega328-relay** | 24 | **7 × 9 cm**, 26 × 31, FR-4 | Scale, and what it costs. An ATmega328 with a 7805, a crystal, a relay and four connectors: 24 nets, 58 conductors, an 82-step guide with 100 checkpoints and 53 wires to cut. It is also every rule at once — a TO-220 and a relay both run hot, two electrolytics mind, and the board's finger strips and corner screws take 50 holes nothing can be soldered into. |
| **nano-relay** | 14 | **7 × 9 cm**, 26 × 31, FR-4 | Real parts, out of a KiCad netlist as it stands. An Arduino Nano switching a 12 V relay through a BC547, fed by a 7805, with a push button and an LED. Nothing is named for it here: the Nano, the BC547, the 1N4007 and the 7805 come out of the catalog by their values, with their pin names; everything else by its KiCad footprint; and the Nano's pins, which KiCad numbers down one side and up the other, and the LED's, which it numbers cathode first, are renumbered by name. The terminals carry their pin names and the board two labels. |
| **led-heart** | 28 | **7 × 9 cm**, 26 × 31, FR-4 | A decorative build: twelve 5 mm blue LEDs shaped into a symmetric heart above a horizontal Arduino Nano, flanked by twelve upright 330 Ω current-limiting resistors, a `MODE` push button, a `5V IN` header and a 100 µF decoupling capacitor. Imported straight from its KiCad netlist with automatic pin renumbering, then placed explicitly so the heart silhouette is preserved and routed cleanly with zero DRC errors. |
| **led-heart-555** | 22 | **6 × 8 cm**, 22 × 27, FR-4 | Microcontroller-free and battery-powered: an NE555 astable clock with a 100 kΩ `SPEED` pot drives a CD4017 decade counter chasing ten 5 mm red LEDs arranged in a heart, fed from a 9 V battery clip through an SS-12D00 slide power switch and sharing one 470 Ω cathode resistor (since only one CD4017 output is high at a time). |
| **relay-and-supply** | 25 | **7 × 9 cm** and **6 × 8 cm**, 26 × 31 and 22 × 27, FR-4 | Several boards. nano-relay's driver and lm317-supply's regulator drawn as one schematic, the supply's parts numbered in the hundreds and its output called +12V like the relay's input, so KiCad exports one netlist. Each board is sized, placed and routed on its own, as it is with that board in front in the window; cable W1 carries +12V and GND from the supply's J102 to the relay's J1, LVS proves the whole system through it, and each board's guide measures only its own pins and ends with the harness. |
| **ne555-blinker/** | 10 | *none yet* | The workflow, rather than its result. Ten parts in the design and nothing on the board, so **Choose a Board** has a board to find and **Place on the Board** an arrangement to make. Its own [README](./ne555-blinker/README.md) walks through it. |

All thirteen route to completion, match their schematics under LVS — the system's as one
circuit across both boards and the cable — and carry no DRC error on any board.
`tests/test_examples.py` asserts exactly that on every commit, so an example cannot rot
quietly — and for the project it asserts the walkthrough its README promises instead:
that the design is still a design, that the board question still lands on a stock board,
and that placing what it tried there, routing and checking still comes out clean.

## Regenerating them

```sh
python tools/build_examples.py            # rebuild every .perf from its .net
python tools/build_examples.py --check     # write nothing; fail on a file it would change
```

`--check` builds every example again and compares it with the file in the repository byte
for byte, and CI runs it on Linux. It used to ask only whether each one still routed cleanly,
so a file stayed whatever the router of its last build had laid: five had drifted over two
router changes before anything noticed. A change to the placer or the router that moves an
example now fails there, naming the file; rebuild, read the diff and commit it with the
change.

The board each one goes on is the answer to the Board step's question
(`boardfit.choose_board`), which the script prints board by board as it is tried, and the
whole product is applied — the finger strips down two edges and the screw hole in each
corner. A finger is solid copper with no bore, which is why
`geometry.unusable_holes` exists and why the placer and the router had to be taught about
it before these examples could carry a real board.

They are routed the way **Ctrl+R** routes in the window — wires laid along the grid — and
not with the engine's own default, which lays each wire as one straight run because that is
what every golden route records. They were once routed with the engine's default, and the
first boards a stranger opened were a cat's cradle of diagonal wire the application itself
no longer produced.

The footprints are named in that script for most of them rather than read from the netlist
-- the oldest were built before the importer could read one. A netlist
knows a part is called `U1` and that three of its pins appear in nets, which is all
`guess_footprint_id` has to go on — enough for the app to land parts somewhere obvious
for you to correct, not enough for an example. An LM317 guesses to a DIP-8, and a TO-220
standing in for an 8-pin DIP would put the heat rule and the 3D height check both wrong.

The timestamps in the `.perf` files are fixed rather than current, so rebuilding an
example does not put a date change in the way of whatever the commit was about.

`nano-relay` is the one that names nothing. It reads each part exactly as
**File → Import from KiCad** does -- `parsers.kicad_parts`, the catalog, the KiCad
footprint, the renumbering -- and puts them in the design, as the window does, so it is
also the end-to-end check of that reading. Its
terminals' pin names and its two labels are the only things the script adds, because a
KiCad screw terminal calls its pins `Pin_1` and `Pin_2`.

Apart from the two hearts, whose parts are placed by hand to keep the shape, every one but
one is placed exactly as the window places it after the Board step: the
placement the board was judged by, at seed 0. They used to name seeds picked from a sweep as
the cheapest of several anneals, which made them a little better than what a user pressing
the same buttons would get. The one is `ne555-astable`, placed by the same placer from
another seed, and the script says so beside it (`seed=5`), with the reason. The 555's RESET
used to be left unconnected, which a real 555 does not tolerate. Tied to VCC, the seed-0
arrangement wired with a solder run past two other nets' pads, and this is the first board
most people open; seed 5 wires with no warning and one step fewer. Placing the design again
in the window gives a different arrangement, but the board is still exactly what the script
builds with the application's own placer and router, not one drawn by hand.

The parking sensor and the room thermometer each come with a program in two files: the `.ino`,
to read or to upload to a Nano, and the `.hex`, which the simulator runs. Neither needs a
library. The build script does not make the `.hex`. It is compiled against `tools/arduino_shim/Arduino.h`, a small header of this
project's own, so that there is none of the Arduino core in it (the room thermometer's is built
the same way, with its own name):

```sh
avr-gcc -mmcu=atmega328p -DF_CPU=16000000UL -std=gnu++11 -Os -I tools/arduino_shim -include Arduino.h -x c++ -o p.elf examples/parking-sensor.ino
avr-objcopy -O ihex -R .eeprom p.elf examples/parking-sensor.hex
```

## Adding one

Write the `.net`, add an entry to `CATALOGUE` in `tools/build_examples.py` naming the
board family -- and each part's footprint, or none at all to import it the way a user would --
and run the script. The size is not yours to name: it is what the board question answers. It fails loudly if the
circuit does not route cleanly, which is the point.

An example of several boards is a `SystemExample` in `SYSTEMS`: one `.net` for the whole
schematic, each board's name, the references that go on it and the `Example` saying what
they are, and each cable by the connectors at its ends — its wires are paired by net, as
**Add Cable** pairs them. The board question is each board's own, asked of only the parts
on it, and its answer can differ from the same circuit's on its own: the supply here is on
6 × 8 cm where `lm317-supply` is on 3 × 7, because its output is called +12V and a net
with that name is power, and the board question prices it as power.
