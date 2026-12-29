<p align="center">
  <a href="https://medinstech.com"><img alt="Medinstech · Perfboard Studio: perfboard circuit design and soldering guides. An NE555 astable goes from its schematic to its build guide: the sheet is drawn, the parts are placed and wired, the board is switched on, with its copper coloured by voltage, its LED blinking and a scope tracing it, and the guide's steps are ticked off in soldering order." src="https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/banner.svg"></a>
</p>

<p align="center">
  <b>Draw a circuit, try it on screen, and solder it from a step-by-step guide.</b><br>
  A free desktop app for perfboard, stripboard and breadboard.
</p>

<p align="center">
  <a href="https://github.com/medinstech/perfboard-studio/actions/workflows/ci.yml"><img alt="tests" src="https://img.shields.io/github/actions/workflow/status/medinstech/perfboard-studio/ci.yml?branch=main&style=flat-square&label=tests"></a>
  <a href="https://github.com/medinstech/perfboard-studio/releases/latest"><img alt="latest release" src="https://img.shields.io/github/v/release/medinstech/perfboard-studio?style=flat-square&color=0d00ff&label=release"></a>
  <a href="https://github.com/medinstech/perfboard-studio/blob/main/pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-0d00ff?style=flat-square"></a>
  <a href="https://github.com/medinstech/perfboard-studio/blob/main/LICENSE"><img alt="Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-0d00ff?style=flat-square"></a>
</p>

![The window, from a drawn NE555 circuit to its build guide: the button at the top right chooses a board, places the parts, wires them and opens the guide](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/workflow.gif)

<p align="center">
  The 555 blinker example, drawn and not yet built, taken to its build guide by the button<br>
  at the top right: a board picked from every stock size the circuit was tried<br>
  on, the parts placed, the connections wired and checked.
</p>

<p align="center">
  <b>1.</b> <a href="https://github.com/medinstech/perfboard-studio/releases/latest"><b>Download</b></a> the installer for Windows, macOS or Linux — or <a href="#running-it"><code>uv tool install perfboard-studio</code></a><br>
  <b>2.</b> On Home, draw your first circuit, open an example, or take the one-minute tour<br>
  <b>3.</b> Press the blue button at the top right until the build guide opens — it always names what comes next
</p>

<p align="center">
  <a href="https://github.com/medinstech/perfboard-studio/blob/main/docs/MCP.md">MCP server</a>
  &nbsp;·&nbsp; <a href="#or-open-one-that-is-already-built">Example boards</a>
  &nbsp;·&nbsp; <a href="https://github.com/medinstech/perfboard-studio/blob/main/CHANGELOG.md">Changelog</a>
  &nbsp;·&nbsp; <a href="https://github.com/medinstech/perfboard-studio/blob/main/README.tr.md">Türkçe</a>
  &nbsp;·&nbsp; <a href="https://github.com/medinstech/perfboard-studio/blob/main/README.zh-CN.md">中文</a>
</p>

New here? [Your first board, from Home to the build guide](https://github.com/medinstech/perfboard-studio/blob/main/docs/FIRST_BOARD.md)
takes the 555 blinker through every step above in about ten minutes.

Perfboard Studio is made for boards that are soldered by hand, and three things follow
from that. A solder trace and a wire are different connections with different costs and limits, and
the router chooses between them. The build guide is a sequence of steps with checkpoints
to measure, in the order you solder in. And the board is checked against the circuit by
extracting what is really connected, which for perfboard means the copper you laid.

---

- **A soldering guide with verification steps.** Not just "solder R1 here", but
  *"block 2 complete → U1 pin 4 to C3(−) must show continuity"* and *"before
  power-on: GND to V+ must read above 10 kΩ"*. Derived from the netlist, so it is
  exact rather than generic advice.
- **The circuit is checked, then the board.** While the circuit is still being
  drawn, ERC catches a chip whose supply pin is wired to nothing, an electrolytic or
  an LED drawn the wrong way round, a net that reaches only one pin, and a supply that
  no connector or battery brings onto the board. Once it is on the board, perfboard LVS
  extracts the board's real connectivity and compares it against the schematic: opens,
  shorts and floating conductors are reported before you pick up the iron.
- **Switch it on before you solder it.** The board runs as it is wired: LEDs light, the copper
  is coloured by its voltage, and an Arduino program runs on its ATmega328P. It is a model,
  [not yet compared with a real board](#switch-it-on-before-you-solder-it).
- **Six kinds of connection, not one.** A lead bend, a solder trace, a wired
  solder trace, bare wire, insulated wire and a jumper over the parts have different costs,
  limits and failure modes, and the router prices all six — which is what makes
  a layout that is pleasant to actually solder.
- **A breadboard first, then the perfboard.** A solderless breadboard is a board type
  too: placed, wired with jumpers and power down the rails, and given a building guide
  with no iron in it. When the circuit works, the same design goes on to perfboard — or
  onto a solderable breadboard, hole for hole.
- **Four rules only the third dimension can see.** A part too tall for the case,
  a jumper trapped under a body that gets soldered down on top of it, a
  heat-sensitive part sitting too close to a hot one, and a part tucked under a
  module's raised board, where nobody can reach it once the module is on. The 3D view
  is a checking tool, not a picture — and the board leaves as a STEP model of the same bodies, to
  draw its case round.
- **Real parts, by name.** Pick a BC547, a 7805 or an Arduino Nano out of the catalog
  and it arrives with what its datasheet calls every lead. A KiCad netlist, if you have
  one, comes in the same way — and where its symbol numbers the pins differently from the
  part in your hand, they are renumbered by name, so the board is wired for the part you
  actually solder.
- **Pin map and starter code.** For a board with a microcontroller on it, *File ▸ Export ▸
  Firmware and Pin Map…* follows the netlist from its pins and writes `pins.h`,
  an Arduino `.ino` smoke test and a MicroPython `pins.py`.
- **Agent-native.** An MCP server, a headless CLI and a git-diffable project
  file, all driving the same command bus as the GUI — so undo works across a
  session where a human and a model both edit the board.

> **Status: pre-alpha, and end to end.** A circuit goes in and a soldering guide
> comes out. What is missing is the dogfood test — nobody has yet built a real
> board by following a generated guide, and the project plan says M5 does not
> close until somebody has. Everything else runs, and every
> release ships an installer for each of the three desktop platforms, the Windows one
> code-signed from 0.26.0.

**Jump to** — [Running it](#running-it) ·
[Connections](#connections-are-not-all-the-same-thing) ·
[Both faces](#both-faces-and-the-third-dimension) ·
[Real parts](#real-parts-by-name) ·
[The schematic](#draw-the-circuit-first) ·
[Switch it on](#switch-it-on-before-you-solder-it) ·
[The guide](#the-guide-has-an-order-and-you-can-watch-it) ·
[From an agent](#from-an-agent) · [How it is built](#how-it-is-built) ·
[Documentation](#where-everything-else-is-written-down) ·
[Contributing](#contributing)

## Connections are not all the same thing

Most tools model a perfboard connection as "a wire". Perfboard has six physically
distinct ways to join two points, each with its own cost, limits and failure modes — and
modelling that difference is what lets the router produce a layout that is pleasant to
actually solder:

| | what it is | notes |
|---|---|---|
| lead bend | a component leg bent to a nearby hole | effectively free, 3–4 holes |
| **solder trace** | adjacent pads joined with solder alone | orthogonal only; ~0.6 mm to the next pad |
| **reinforced solder trace** | the same, laid over a tinned wire | ~10× lower resistance, no length limit |
| bare wire | tinned wire on the solder side | cannot cross another bare conductor |
| insulated wire | may cross freely | costs preparation time |
| jumper over the parts | insulated jumper on the component side | visible, occupies body space |

The 0.6 mm gap to the neighbouring pad is why solder traces are both so useful and so
easy to get wrong. Perfboard Studio scores that risk into the router's cost function, and turns
every flagged spot into a measurement step in the build guide.

**Or no solder at all.** A solderless breadboard is a board type too, in the three sizes it
is sold in, and its holes are named the way it prints them — `e12`, row letter first. The
placer keeps two nets out of one clip and puts each chip across the groove, the router runs
jumpers into free holes and ground and power down the rails, and the guide becomes a
building guide: jumpers first, flat on the plastic, and no iron anywhere. When the circuit
works, *File ▸ New Board from This Design…* takes it on to perfboard, and the breadboard's
file stays as it was. Or *File ▸ Same Layout on a Solderable Breadboard…* puts it on a
solderable one — the same holes and strips in copper — with every part and jumper on the
holes it had, and the guide that comes with it is a soldering guide again.

![The NE555 astable on a half-size breadboard, placed and wired](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/breadboard-3d.png)

## Both faces, and the third dimension

![the 2D editor, with an NE555 astable placed and routed](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/editor-component-side.png)

<p align="center">
  The status bar is the whole claim: no problems, and the board matching the circuit on<br>
  all seven of its nets — and one thing to check at the bench, a pad to measure for<br>
  isolation, which the build guide turns into a check with a meter.
</p>

The solder side is where the copper is, so it is a first-class view rather than a mirror
mode — and copper on the face you are *not* looking at is hatched, because a board is
opaque and a trace drawn solid says *this is in front of you*.

**And copper goes on either face.** On a board with pads on both faces, what you draw goes
on the face you are looking at, and a net can be given a face of its own — **Either**,
**Component Side** or **Solder Side** in its Properties — which Auto-wire keeps it on
wherever it can. A trace changes face through a pin of its own net, or through an empty hole
the guide has you fill and then probe; a pin that a seated part covers on that face is
reached by a wire that ends in the free hole beside it, and a short lead offcut underneath
joins that hole to the pin. Where a net could not stay on its face,
Auto-wire says which connections left it and why.

![The solder side, with far-side copper hatched](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/editor-solder-side.png)

The 3D view is a checking tool, not a picture. Four rules exist that a top-down view
cannot see at all: a part too tall for the case, a jumper trapped under a body that will
be soldered down on top of it, a heat-sensitive part sitting too close to a hot one, and a
part under a module's raised board — which from above looks like an overlap, and which
fits, but cannot be reached once the module is on.

![The same board in 3D](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/board-3d.png)

**It stands beside the board, and it answers a click.** Board, schematic, 3D and the build
guide are tabs over one canvas, and a tab dragged aside stands beside the others. A part clicked in 3D is selected on the board and on the sheet, and the build guide
goes to its step; a wire clicked there lights its net everywhere; and whatever is selected
anywhere is tinted in 3D, so the three views show one selection. **Split 2D + 3D** (`Ctrl+Shift+3`) puts the two side by side in one click.

**And it leaves as STEP.** *File ▸ Export ▸ 3D Model (STEP)…* writes the board as solids a
mechanical CAD program can measure and cut a box round: the board with every hole and
mounting bore through it, each part as the room it takes — the very outline and height
DRC's overhang and too-tall rules measure — every lead down through its hole, and every wire
as thick as the gauge the cut list prints, lifted over whatever it crosses. The application
writes the file itself, so it needs no graphics driver and no extra dependency, and a project
save puts one beside the other outputs.

## Real parts, by name

![An Arduino Nano relay driver: the catalog's parts, the Nano on its header strips, pin names and labels on the board](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/catalog-and-pin-names.png)

A package is not a part. A TO-92 is a BC547 or a 2N7000 or a 78L05, and which leg is the
base is the fact the board depends on. The Library starts with a **catalog** of the parts
a perfboard is actually built from — transistors and MOSFETs, regulators and the ways power
comes in, diodes, sensors and displays, ICs, switches, relays, buzzers and dev boards — and
picking one places it with its value, what its datasheet calls every lead and the symbol it
is drawn as, each with the datasheet it came from. A part already on the board becomes
another with **Change…** beside its package in Properties: the same place, the same reference and the
same nets, in one undo step.

**Those names are printed beside the pins**, on the board and in 3D, because a terminal or a
devkit is wired by them. They are laid out for the whole board at once: a name stops at
whatever is in its way, a part in one row prints its names on its clear side, a name short
of room is narrowed, and one with none is left off and listed in the part's tooltip. A dev
board is a **module** — its own board standing on its header strips — drawn as what is on
it, in both views, measured from the makers' drawings and KiCad's models: a Nano's chip
turned on its corner, its USB socket and its reset button; an ESP32 devkit's radio can and
antenna; a Pico in green. Which way round it goes is plain from the picture. And **the board
can be written on**: a label such as "12V IN" beside the terminal that takes it goes on
either face and is printed on the 1:1 sheet and in the guide.

![The same board in 3D: the Nano drawn as what is on it, standing on its header strips, the names beside the pins](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/module-3d.png)

**A KiCad netlist comes in as parts, not guesses.** The board above is
[`examples/nano-relay.net`](https://github.com/medinstech/perfboard-studio/blob/main/examples/nano-relay.net) imported as it stands. Its values
name catalog parts — the Nano, the BC547, the 1N4007, the 7805 — and its KiCad footprint
names measure the rest, from `R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm` to `SW_PUSH_6mm`. The
pins are renumbered by name where the schematic's symbol numbers them differently from the
part: KiCad numbers a Nano down one side and up the other, its LED cathode first, and a
generic transistor symbol with "BC547" typed on it emitter first — each of which, taken at
its number, would wire the board for a part that does not exist.

**A part on the panel is wired, not placed.** A pot, a jack or a footswitch that lives in
the enclosure goes onto the panel from its right-click menu: on the board it becomes the row
of pads its wires land in, where its pins were, so the copper still reaches them, and on the
sheet and in the parts list it is still a pot. The guide wires it in with the long wires,
says which pad goes to which lug and over which edge the wires leave, puts every wire on the
cut list in its net's colour, and checks its nets only once its wires are in.

## Draw the circuit first

The board says where everything goes. The schematic panel (`Ctrl+2`), the tab beside
it, says *what you are building* — and it is where you say it: **Add Part…**, **Connect** two
pins, **Place on the Board**. The circuit comes first and the layout second, which is how
every other EDA tool works and is the order this one could not do until now.

![The NE555 astable in the schematic panel](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/schematic.png)

**The sheet is laid out for you until you take it over.** Until anything on it is moved it
is drawn from the netlist, so there is nothing to keep in step; move a symbol, turn one or
draw a wire, and from then on the sheet is yours — until **Arrange** hands it back to the
layout, every connection kept, in one undo step. A wire goes from pin to pin, or onto a
wire already drawn — a **T**, with a dot where it lands — turning wherever you click. Once
drawn it is dragged into a new shape, or its end onto another pin, and Delete cuts it and
says which pins left the net. A net too busy to draw is joined by name with a label at the
pin or on the wire. Ground and power become rail symbols instead of wires, which is the difference
between a sheet you can read and eleven lines crossing everything. Polarity comes from the
parts library's own pin names, so an LED's cathode and a diode's cathode both end up on the
barred end — they are opposite pins, and a rule that guessed from pin 1 would draw one of
them backwards. A part whose pinout the library does not record, like a TO-92, is a
labelled box: drawing a transistor there would be asserting which lead is the base.

It also cross-probes: click a symbol and that part is selected on the board, click a wire
and its net lights up in both places. LVS saying *net VOUT is open* is a great deal more
useful when you can look at VOUT.

**And it leaves the window.** *File ▸ Export ▸ Schematic…* writes the sheet beside the
document three ways: SVG to embed or edit, PDF to print and keep next to the board, PNG to
paste into the message that asks somebody why the circuit does not work. All three come out
of the same SVG, so they cannot disagree about what the circuit is — and the exported sheet
is black on white rather than the panel's light-on-dark, because the rail symbols already
say which rail sinks and which sources, and a photocopier keeps shapes rather than colours.

## Switch it on before you solder it

*Circuit ▸ Simulate…* (`F9`), or the *Simulate* button on the board and on the schematic, powers
the circuit up in a window of its own. **The board as it is wired** runs the copper you laid, so a
missing wire is an open circuit and a bridge is a short; **The circuit as it is drawn** runs the
schematic. LEDs light by their current on the picture of the board, buttons and switches can be
pressed, and DC motors, small servos, the L293D, the LM386, the 4051 and 4066 switches, an HC-SR04
distance sensor, temperature sensors such as the LM35, seven-segment displays, the LCD 1602, the
SSD1306 OLED, the DHT11, DHT22 and DS18B20 sensors, rotary encoders, a 4 x 4 keypad, WS2812B
strips and a number of I2C modules are modelled. Click a hole to read its voltage, set two cursors
on the scope and save the traces as CSV. It warns about too much current or heat, a reversed
capacitor or supply, a relay with no flyback diode and a short, among others.

The board in that window is live: the copper is coloured by its voltage and dots run along it the
way the current does, and pointing at a part reads its voltage, current and power.

**Hear a pedal before you solder it.** With an audio jack in and another out, *Play It Through the
Circuit* runs a guitar phrase made by the program through the simulated circuit and plays what
comes out. It is the model's sound, not a built pedal's.

**It says what power the board needs.** *Circuit ▸ Power Budget…* adds up what every part draws,
now and with everything on: how long the battery lasts, how strong an adapter it takes and which
regulator gets too hot. Chips and modules are counted by their data sheets, and a part whose
current nobody knows is listed as unknown.

**It runs your program.** An ATmega328P — a Nano, a Pro Mini, a bare DIP-28 or an Uno under
its shield — takes a `.hex` directly, or an `.ino` if the Arduino IDE is installed to compile
it, and has a serial monitor; two boards wired serial to serial talk to each other. An ATtiny85
runs programs too (it has no serial port). Before there
is a program, *Try Every Part* runs a ready one on an ATmega328P at 16 MHz, which tries the parts
and says on the serial monitor what each answers; where it does not fit, *Blink Test* switches
the pins that turn something on. Your program
is not saved in the file: a `.hex` with the board's name beside the `.perf` loads by itself, and
any other you load again each time.

What it does not do:

- ESP32, ESP8266, RP2040, Nano Every and other chips are **not** simulated, and your program for
  one does not run; their pins are set by hand. Only the ready programs run on an ESP32 or a Pico
  board, with an ATmega328P standing in for its chip: speed, Wi-Fi and Bluetooth are not shown.
- On I2C only the modules it models answer. The traffic does not show on the scope: a tab of its
  own lists who the program called and what it said to them. SPI is master only.
  There is no analog comparator, no timer clocked from a pin, no timer-triggered ADC and no
  writing to flash. The window warns when a program uses one.
- On the one machine it was measured on, an Arduino example runs at between about half and three
  quarters of real time, depending on the board and on what else the computer is doing, and a motor
  driven with PWM much slower; the window says which speed it is at.
- Models are typical parts, with no board parasitics or logic delay. The Tolerance tab runs the
  circuit again with every resistor and capacitor off by its tolerance; chips and transistors
  stay typical in it, and a circuit with a program in it is not tried. A part with
  no model is listed with the reason and the nets it touches show "?". The motor is one small 3 V
  motor and a servo's current is an assumption.
- The solver's arithmetic is checked against ngspice on twelve circuits. That is not a
  measurement: **nothing here has been compared with a real board.**

The SPICE netlist export (`.cir`) is separate and unrelated to this simulator.

![The simulator running an Arduino sketch on an Uno shield: one of three LEDs lit, the pins on the scope and the serial monitor below](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/simulation.png)

## The guide has an order, and you can watch it

![The NE555 board assembling itself: parts first, then the board turns over and the copper goes on](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/assembly.gif)

Parts go in **shortest first** — a tall part fitted early stops the board lying flat on
the bench while the short ones are soldered. Then the board is turned over and the copper
goes on, and ICs are last for heat and ESD. A jumper that would end up trapped under a
part body is moved to the *first* phase, because by the time that part is down it is too
late.

The animation turns the board over halfway through for the same reason you would: a
perfboard is opaque, and fourteen of this build's twenty-two steps happen on the face you
cannot see from above. It is generated by playing the guide back through the same function
the 3D panel's assembly slider calls, so it cannot show an order the guide does not
actually give you.

Every wire step draws the wire itself twice: bent to its shape over the board's holes, and
straight, with every mark measured from one tip. The guide ends with all of them at real
size beside a 50 mm ruler — print at 100 %, cut each wire to its drawing, mark it, bend it.
Tip to tip a drawing is exactly the length the cut list gives, because both come from the
same numbers.

![Board, 3D and the build guide side by side: ten steps ticked off, and the next one, the 7805, picked out in all three](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/guide-and-3d.png)

**And it keeps your place at the bench.** The Build Guide panel (`Ctrl+4`) shows one step at
a time, large enough to read from across the bench: the board as it stands at that step,
zoomed onto the step's holes with the part picked out — from the solder side for a step done
there — then the step in the guide's words, which way round the part goes, its holes and the
phase's checks to tick. **Done, next** ticks it off and moves on, and **Back** goes back. The
ticks stay with that board — kept in the application's settings rather than in the file, so
ticking is not an edit and joins no undo — and the whole build is a click away in
**Overview**, where **Next Step to Do** finds the first step without a tick. The step is
picked out on the board and in 3D too, and the 3D view shows the board as it stands at that
moment of the build; the arrows either side of its **Play** go one step at a time, which is
how somebody with an iron in their hand wants to move through it.

## Several boards and a cable

A project can be more than one board: a controller and its supply, say, with a cable between
them. **Board ▸ Add Board** (or **+ Add Board** in the strip above the board) adds a second
board and puts it in front; the strip then names every board, and **System**, its first
entry, draws them side by side with the cables between them in their wires' colours. The
circuit is still drawn once, and each part is placed on whichever board it belongs on. To
join two boards, **Board ▸ Add Cable…** asks for a connector on each and pairs the wires
by net, saying what it could not pair rather than guessing. The same checks run across the
whole system, so a net that is open between the boards, or a cable wired the wrong way
round, is reported by the cable's name. Each board's build guide ends with the cables: what
to cut, where each end goes and what to measure.

![System: two boards and the cable between them, picked, with its wires listed in Properties](https://raw.githubusercontent.com/medinstech/perfboard-studio/main/docs/images/system/2-system.png)

The walkthrough is in [Your first board](https://github.com/medinstech/perfboard-studio/blob/main/docs/FIRST_BOARD.md#several-boards-and-a-cable),
and `examples/relay-and-supply.perf` is a finished system to open.

## Running it

It is a desktop application, so the ordinary way to get it is to install one. No Python
required.

**[⬇ Download the latest release](https://github.com/medinstech/perfboard-studio/releases/latest)**

| | |
|---|---|
| **Windows** | an `.exe` installer |
| **macOS** | a `.dmg`, Apple silicon |
| **Linux** | an `.AppImage`, x86_64 |

Each is built and smoke-tested by the tag that produced it. **From 0.26.0 the Windows
installer is code-signed by Medinstech**, and an update installs itself only from a signed
one. The macOS and Linux bundles are not signed yet, so they warn on first run and the
release notes say how to get past it. See [docs/RELEASING.md](https://github.com/medinstech/perfboard-studio/blob/main/docs/RELEASING.md).

The interface speaks **English, Turkish and Simplified Chinese** (`--lang tr`, `--lang zh`, or
follow the system locale), and so does the build guide it writes — the steps, the checks,
the cut list.

### From PyPI

For the two platforms with no build — an Intel Mac, Linux on ARM — and for anyone who
would rather not click past a signing warning. Needs **Python 3.12+**:

```sh
uv tool install perfboard-studio    # or: pipx install perfboard-studio

perfboard-studio                    # launch on a blank board
perfboard-studio some/board.perf    # ...or open a document
perfboard-studio --version
```

**`uv tool` or `pipx`, not a bare `pip install`**, because this is an application and not
a library. Both put it in an environment of its own and `perfboard-studio` on your PATH, where
`pip install` would either put 400 MB of Qt and VTK into a shared `site-packages` or, on
Debian, Ubuntu and Fedora, be refused outright by the system Python (PEP 668). From a
clone, `pip install -e .` inside a virtualenv.

Qt and VTK are most of that 400 MB. There is no smaller build, because the 3D view is a
checking tool the application depends on rather than an optional extra.

### A board from nothing

The header walks through it — **Circuit, Board, Placement, Wiring, Checks,
Build** — says where the board stands on each step, and the button at its right does
whichever comes next. By hand, it goes like this.

Open the schematic (`Ctrl+2`) and draw the circuit: drag parts onto the sheet out
of the Library, or press **Add Part…**, type what the part is and press Enter, one after
another; move and turn them where you want them, **Connect** from pin to pin or onto a wire
already drawn (click both ends and wherever it turns between them, or drag; a net joined
at a supply pin takes its name, VCC or GND) — or **Label** a pin to join it to a net by name, or right-click it for GND and
+5V — then **Place on the Board**, which first
asks which stock board to use: your circuit is placed, wired and checked on a roomy board
and on each smaller one, and the suggestion is the smallest it builds as well on. From there
**Board ▸ Rearrange Parts** (`Ctrl+Shift+A`), **Wiring ▸ Auto-wire Everything** (`Ctrl+R`),
and **File ▸ Export ▸ Build Guide…** (`Ctrl+B`). No KiCad anywhere in that.

Or lay the copper yourself. The tools beside the board are drawn as what they lay — solder
beads, a bent wire, a sleeved wire, a jumper arched over a part — and name themselves when
pointed at. Press on a hole and drag to another: the preview says, before you let go, where
the copper would join another net. In **Select**, a press on copper picks up an end, a
corner or a whole stretch and moves it.

With a circuit that already exists, start at **File ▸ Import from KiCad…** (`Ctrl+I`) on
`examples/ne555-astable.net` instead: each part arrives in the design as what its value and
its KiCad footprint say it is, and the header's steps take it from
there — **Choose a Board…**, **Place on the Board**, wiring, checks, build. That is the
sequence the screenshots above come out of — see
[`tools/screenshots.py`](https://github.com/medinstech/perfboard-studio/blob/main/tools/screenshots.py).

### Or open one that is already built

[Thirteen examples](https://github.com/medinstech/perfboard-studio/blob/main/examples/README.md) ship as both the netlist and the finished board:

```sh
perfboard-studio examples/lm317-supply.perf
```

| | what it is there to show |
|---|---|
| `two-led-flasher` | a first project — two LEDs taking turns, two transistors and no chip |
| `night-light` | a first project — an LED that comes on in the dark, with a light sensor and one transistor |
| `ne555-astable` | the starting point — a 555 flashing an LED |
| `lm317-supply` | a TO-220 regulator, so the heat rule has something to measure |
| `lpb1-booster` | built on **FR-2**, the phenolic board whose pads lift |
| `arduino-io-shield` | two headers, which is what a shield mostly is |
| `parking-sensor` | a Nano, a distance sensor, three LEDs and a buzzer, with its program beside it to simulate or upload |
| `room-thermometer` | a Nano, a DHT22 and an LCD 1602 on a cable, with a light for when it is damp and its program beside it |
| `atmega328-relay` | scale: twenty-four parts, and every rule at once |
| `nano-relay` | real parts from a KiCad netlist — a Nano on header strips, the catalog's BC547 and 7805, names on the pins, labels on the board |
| `led-heart` | a decorative build: twelve blue LEDs in a heart above an Arduino Nano, imported from KiCad with automatic pin renumbering |
| `led-heart-555` | microcontroller-free and battery-powered: a 555 and CD4017 chasing ten red LEDs in a heart, with a speed pot and slide power switch |
| `relay-and-supply` | several boards: the relay driver and its supply on two boards, joined by a cable, checked as one system |

All thirteen route to completion, match their schematics under LVS and carry no DRC error —
`tests/test_examples.py` asserts it on every commit.

### From an agent

The MCP server drives the identical command bus, so undo works across both:

```sh
claude mcp add perfboard-studio -- uvx --from "perfboard-studio[mcp]" perfboard-studio-mcp
```

Nothing has to be installed first — `uvx` fetches the package into its own cache. From a
clone it is `pip install -e ".[mcp]"` and then `claude mcp add perfboard-studio -- perfboard-studio-mcp`.
From 0.22.0 the installed application is the server too, with no Python at all: on Windows
`perfboard-studio-cli.exe --mcp`, and the path on each platform is in docs/MCP.md.

74 tools, every hole addressed the way people talk about perfboard (`A1`, `C7`,
`AC12`) — or, on a breadboard, the way it prints them (`e12`, `T+12`) — and never as raw
coordinates — down to `export_step` and `export_gerber`, which hand the finished board
to a CAD program or a PCB fab house. See [docs/MCP.md](https://github.com/medinstech/perfboard-studio/blob/main/docs/MCP.md) for the tool list,
the JSON config other clients want, and the rest of the setup.

### Headless

Renders the board in 2D and 3D and as the 1:1 PDF, writes the schematic as SVG, PDF and
PNG, the STEP model and the build guide, runs DRC and LVS and prints timings, with no
display. It is how the visual output is exercised in CI, and the fastest way to check that
a rendering change did not crash:

```sh
python -m perfboard_studio.ui.main --headless tools/diffcheck/golden/dense.perf
```

The schematic is written on a sheet cut to the drawing. `--page-size A4` (or `A3`) frames it
on that ISO page at true scale instead, and `--title-block` adds a title block with the
document's name, the application's version and today's date:

```sh
python -m perfboard_studio.ui.main --headless --page-size A4 --title-block board.perf
```

## How it is built

The document is **immutable** and every mutation is a command dispatched through one
bus — which is what makes undo work across a mixed human/agent session. The engine is
**pure**: no clock, no RNG, no filesystem, no Qt or VTK below `ui/`. The placer's
annealing is seeded, so the same document and the same seed give the same board.

That purity is load-bearing rather than decorative. This Python engine is a port of the
TypeScript one still in `packages/`, and its acceptance criterion was never "the tests
pass" but "it produces byte-identical results to the implementation it replaces" —
golden fixtures in `tools/diffcheck/`, down to the last IEEE-754 double.

```
src/perfboard_studio/            the engine: document model, command bus, connectivity,
                           router, autorouter, placer, ERC, DRC, LVS, persistence
src/perfboard_studio/guide.py    the soldering guide, and guide_export.py for HTML/CSV/JSON
src/perfboard_studio/schematic.py  the sheet, drawn from the netlist until somebody draws it,
                           and schematic_export.py for the SVG the PDF and PNG come from
src/perfboard_studio/schsymbols.py  what each part looks like on the sheet, drawn unturned
src/perfboard_studio/simulation.py  the board or the circuit switched on: simparts.py holds the models,
                           simsolver.py the solver
src/perfboard_studio/avr.py  a real program's processor, avr.py,
                           atmega.py around it
src/perfboard_studio/boardfit.py which stock board to buy, by building the design on each
src/perfboard_studio/step_export.py  the board as STEP solids, the bodies DRC measured
src/perfboard_studio/stripboard.py  the board whose copper arrives joined, and striproute.py
                           for the cuts-and-links planner that designs on one
src/perfboard_studio/breadboard.py  the breadboard's fixed pattern, solderless or soldered, and breadroute.py
                           for the jumpers and rails that wire one
src/perfboard_studio/parsers/    KiCad netlist importer, and kicad_parts.py: which part each
                           component is, and which of its legs is which
src/perfboard_studio/ui/         Qt application: 2D editor, VTK 3D view, 1:1 PDF export,
                           and headless.py, the no-display run CI checks the output with
src/perfboard_studio/mcp/        the MCP server (docs/MCP.md)
src/perfboard_studio/catalog.py  the real parts, by name, each with its datasheet
examples/                  netlists to import, and the boards they become
tests/                     ~8400 tests; the engine is mypy --strict clean
packages/                  the original TypeScript engine, kept as the reference the
                           Python port is proved against
```

The 61 THT footprints are **generated from numeric parameters**, not shipped as assets.
The same spec that draws a part in 2D extrudes its body in 3D, so the two cannot disagree,
and a part nobody has a model for is still a whole part.

**The 3D view borrows the real shape of the packages KiCad has one for** — a TO-220 with
its tab and bolt hole, a TO-92 with its legs bent out to the grid, a screw terminal with
slots in its screws — because a
potentiometer generated from a diameter and a height is a disc with a peg on it. Only the
shape above the board is borrowed: the leads through the holes are drawn from *your*
board's thickness, the body keeps its colour from this project's own table, and every part
without a model draws exactly as it did. **Those meshes are the one part of this repository
that is not Apache-2.0** — see [Licence](#licence).

**A part that is not among the 61 is described, not installed.** *Custom Part…* asks for a
pin grid and three dimensions and hands back an identifier that carries them:
`box-4x2-p1-r3-15x10x8` is a four-by-two pin grid, three holes between the rows, in a
15 × 10 × 8 mm body. Nothing is stored — the identifier *is* the definition — so a board
using a part nobody else has still opens as that part on their machine, with no library to
install and nothing to go missing. A surface-mount chip is described the same way:
`adp-soic-8` is a SOIC-8 on a DIP adapter, numbered as the DIP-8 it stands in for, and a
KiCad netlist's SOIC, SSOP, TSSOP and MSOP footprints arrive as one.

## Where it is going

Done: the editor, the library, connectivity and LVS, DRC, the router and the placement
optimiser, copper drawn and moved by dragging, wiring on both faces with a face for each
net, the stock board chosen by building the design on it, the build guide with
rendered step images, 1:1 wire drawings, assembly playback and your place in it kept, the
1:1 PDF export, the board as a STEP model to draw its enclosure round, the schematic panel
drawn and edited wire by wire, with T's and labels, and the sheet export beside it, board, schematic and 3D side by side
with one selection between them, a catalog of real parts with their pin names printed on
the board, modules on header strips drawn as what is on them, labels written on the board,
KiCad netlists read part by part, parts described by their own measurements when the
library does not have them, parts on the panel wired to the board, solderless breadboards —
the circuit tried on one and then taken to perfboard, or soldered hole for hole on a
solderable one —, crash recovery, the MCP server, English/Turkish/Chinese localisation, the
three-platform packaging that a `v*` tag runs, and the update check that tells you a release exists and fetches it (**Help ▸ Check
for Updates…**; it verifies the download against the release's `SHA256SUMS`, and on
Windows **Install and Restart** puts it in place behind the system's own prompt — nothing
runs without your click).

Next, in the order the project plan puts them:

- **The dogfood build (M5).** Somebody has to solder a real board from a generated guide.
  Until that has happened, every claim on this page is a claim about software rather than
  about a working circuit. It is also the one thing on this list that a stranger can do
  for the project — there is [an issue template for it](https://github.com/medinstech/perfboard-studio/blob/main/.github/ISSUE_TEMPLATE/board_i_could_not_build.yml).
- **Signing on macOS.** The Windows installer is signed from 0.26.0; the disk image is
  not notarized yet, so it still warns on first run and the release notes say how to get
  past it.

## Where everything else is written down

| | |
|---|---|
| [docs/MCP.md](https://github.com/medinstech/perfboard-studio/blob/main/docs/MCP.md) | the 74 MCP tools, grouped with the reason each one exists, and the client config for Claude Code, Claude Desktop, Cursor and Antigravity |
| [docs/FIRST_BOARD.md](https://github.com/medinstech/perfboard-studio/blob/main/docs/FIRST_BOARD.md) | your first board: the 555 blinker from Home to the build guide, a picture per step |
| [examples/README.md](https://github.com/medinstech/perfboard-studio/blob/main/examples/README.md) | what each example board is there to demonstrate |
| [CHANGELOG.md](https://github.com/medinstech/perfboard-studio/blob/main/CHANGELOG.md) | every release, and what an unreleased build is accumulating towards the next one |
| [docs/RELEASING.md](https://github.com/medinstech/perfboard-studio/blob/main/docs/RELEASING.md) | the tag ritual, and what `release.yml` builds out of it on three platforms |
| [docs/prior-art.md](https://github.com/medinstech/perfboard-studio/blob/main/docs/prior-art.md) | the tools that already exist in this space, and the licence boundary this project keeps from them |
| [CONTRIBUTING.md](https://github.com/medinstech/perfboard-studio/blob/main/CONTRIBUTING.md) | running the suite, which checks are gates and which are reports |
| [SECURITY.md](https://github.com/medinstech/perfboard-studio/blob/main/SECURITY.md) · [CODE_OF_CONDUCT.md](https://github.com/medinstech/perfboard-studio/blob/main/CODE_OF_CONDUCT.md) | reporting a vulnerability, and how people are expected to behave here |
| [docs/ARCHITECTURE.md](https://github.com/medinstech/perfboard-studio/blob/main/docs/ARCHITECTURE.md) | why the code is shaped the way it is, one decision to a section, and the most useful thing here for a person about to change something |

## Contributing

Issues and pull requests are welcome. Please read [CONTRIBUTING.md](https://github.com/medinstech/perfboard-studio/blob/main/CONTRIBUTING.md)
first — it covers how to run the suite, which checks are gates and which are not, and one
licence boundary that matters more here than in most projects: **do not read or port code
from the GPL-licensed tools in this space.** Perfboard Studio is clean-room with respect to
them, and that has to stay true. The record is in [docs/prior-art.md](https://github.com/medinstech/perfboard-studio/blob/main/docs/prior-art.md).

## Licence

**The code is Apache-2.0.** See [LICENSE](https://github.com/medinstech/perfboard-studio/blob/main/LICENSE) and [NOTICE](https://github.com/medinstech/perfboard-studio/blob/main/NOTICE).

**The 3D package meshes in `src/perfboard_studio/ui/models/` are CC-BY-SA 4.0**, because
they are derived from the [KiCad packages3D library](https://gitlab.com/kicad/libraries/kicad-packages3D).
They are the only part of this distribution that is not Apache-2.0, and they carry their
own [LICENSE](https://github.com/medinstech/perfboard-studio/blob/main/src/perfboard_studio/ui/models/LICENSE)
and [NOTICE.md](https://github.com/medinstech/perfboard-studio/blob/main/src/perfboard_studio/ui/models/NOTICE.md)
in that directory.

Two questions people actually have:

- **Does this affect a board I design?** No. KiCad's licence has an exception for exactly
  this: designs made with the library, and files generated from them, are not covered. Your
  `.perf`, your schematic, your build guide and the board on your bench are yours, on
  whatever terms you like. It is the same position as anybody using KiCad itself.
- **Does it affect a fork, or a build I ship?** Only that directory, and only in the usual
  CC-BY-SA way: keep its `LICENSE` and `NOTICE.md` with it. The rest of the tree stays
  Apache-2.0. `tools/import_kicad_models.py` regenerates the meshes from a KiCad
  installation if you would rather build them yourself, and deleting them costs nothing but
  the shapes — every part falls back to its generated body.
