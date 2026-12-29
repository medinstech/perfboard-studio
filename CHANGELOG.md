# Changelog

Everything notable that changes in Perfboard Studio is written down here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Two version numbers exist in this project and they move independently:

- **The application version**, the one below, single-sourced from
  [`src/perfboard_studio/version.py`](./src/perfboard_studio/version.py). While the major version is
  0, a **minor** bump is where breaking changes land.
- **The document format version** (`DOCUMENT_FORMAT_VERSION` in `model.py`), bumped only
  when a `.perf` file written by an older build needs migrating in order to load. It is
  at **1** and has never moved.

The release ritual is in [docs/RELEASING.md](./docs/RELEASING.md), and
`tests/test_version.py` fails if this file and `version.py` disagree in either
direction — so the version cannot be bumped without a changelog entry, or a section
closed without a bump.

## [Unreleased]

### Added

- **Find a Fault** (Circuit menu, and a tab of the simulation). For a board that is soldered and
  does not work: it says where to put a multimeter's probe, takes what the meter shows, and
  lists what would make the board read so -- a joint that does not hold, solder between two
  holes, a part the wrong way round, a misread resistor -- with the place ringed on the board.
- **Case and Drill Template** (Board menu). Choose the box, see where the holes for its knobs,
  jacks and switches go and whether the board fits too, drag them where you want them, and
  save a page at true size to tape on the case and drill through.
- **Problems are marked on the board.** Each part, or hole, the board check finds fault with
  carries a small mark: a disc for an error, a triangle for a warning, which nothing on the
  board showed before. Rest the pointer on one to read what is wrong and what to do; click it
  to go to its row. Off under Show, and never on a print or an exported picture.
- **Parts on Hand** (View menu, and a tab of BOM and Wires). Write down the parts you have once, or
  paste them from a spreadsheet: every design's parts list then says which of them you have, which
  value will do instead, and what to buy. When the board is built, one button takes its parts out
  of the list.

- **Power Budget** (Circuit ▸ Power Budget…, a tab of the simulation). What every part draws from
  each supply, now and with everything on, and what comes of it: how long the battery lasts, how
  strong an adapter the board needs, whether a regulator or a USB port is asked for too much, and
  which regulator gets too hot to hold. Chips and modules are counted by their data sheets, each
  line says where its figure is from, and what nobody knows is listed and not guessed.
- **I2C / SPI** (a tab of the simulation). Who the program called and what became of it, so that a
  blank display says why: "0x27: nobody answers, and the program never calls J1 (0x3F)". Under it
  what each part was told, in words (switches the display on, writes "Hello") or in bytes. With no
  program it lists the addresses one has to call and the pins they are on.
- **Tolerance** (a tab of the simulation). A 10k resistor is 9.5k to 10.5k and an electrolytic is
  20% either way: this runs the circuit dozens of times with every part somewhere inside its
  tolerance and shows how far each net goes, usually and at worst, which part takes it there,
  and whether an oscillator may not start.
- **The build guide reads aloud** (Read aloud, under Done; R says a step again). For hands
  that hold a board and an iron: each step is said as it comes, with the colours of a
  resistor's bands, in the window's language and the computer's own voice.
- **Values written 4K7 and 2n2** (Settings, Appearance: Component Values). If that is how you
  read them, the board, the schematic, the lists, the build guide and what you export write
  them so. The file and the fields you type in keep what you typed.

### Changed

- **Properties is one column of names and one of fields.** Which side a part is on, its
  rotation and a net's class are each one control with the answer lit, not a row of boxes to
  tick; a chip's eight pins are listed without scrolling; and the panel starts level with the
  ones beside it.
- **The keys that work now are in the status bar**: for a selected part, or for looking around.
- **The words on an empty board stand under it or beside it**, not over its holes.
- **Which board is this going on?** shows its boards in even rows, and the chosen one is
  outlined instead of tinted.
- **Pin names on the schematic can be read**: in the sheet's own ink inside a chip, and smaller
  rather than gone when it is zoomed out, down to about 55%.
- Step names stay on screen in a 1280 px window.
- **The quietest text is easier to read**, in both themes: counts, headings of columns,
  disabled buttons.

### Fixed

- **The build guide knows what is already soldered.** A step stayed ticked when its part was given
  another value, moved, turned or deleted afterwards, and a deleted part dropped out of the list
  while it was still on the board. The guide now begins with what has changed since: what to take
  out, from which holes, and what goes in instead. Those steps are to be done again, and so are the
  checks before power. Undo takes it back, and a wire that Auto-Wire lays again just as it was
  keeps its tick.
- Each board of a system has its own ticks for its preparation, its track cuts and its checks. One
  tick was both boards', so the second was measured before anybody had touched it.
- **A key pressed in the build guide no longer changes the board behind it.** R turned the part
  the step was about, M mirrored it and L locked it, and C, J, T or W left the guide.
- Home counts the last board's parts and nets in the window's language.
- An I2C part wired to other pins than the program uses is told so in the simulation. It said the
  program calls 0x27 and nobody answers, and that the display is at 0x27.
- A program that calls a display at the wrong address is told so in the simulation when another part
  on the same wires answers. It was told only when nobody answered at all.
- The build guide no longer asks for the legs of a pin header, a screw terminal, a button or a buzzer to
  be bent.
- The circuit check knows an LCD or OLED whose value says its address, such as "LCD1602 I2C 0x3F".
- *Try all the parts* and the Arduino test sketch leave out no display whose value says its address, and
  two of a kind on the same wires are each tried at their own.
- An LCD on I2C can be told any address its backpack can have, 0x20 to 0x27 or 0x38 to 0x3F. One it cannot
  have was taken for 0x27 without a word, and the circuit check now says so.
- A part that does not answer a program is told why: SDA and SCL swapped, one of them on nothing, no power, a
  RESET pin that keeps it off, a level converter with no power. It was mostly told that nothing is there.
- The same for SPI: a card reader or display that hears nothing says whether it has no power, is on the wrong
  pins or is never selected. Nothing was said of it.
- The circuit check says when SDA and SCL have only bare chips on them and no resistor holds them up, and
  one click adds the resistors.
- The library's heading "Pins" no longer stands over a count of parts.
- A value on the schematic is not printed on another part's body.
- A start no longer shows Split 2D + 3D pressed and "Export the Guide" with no guide in front.
- Add Label with the board scrolled out of view puts the label on the board; nothing happened.
- Align and Distribute on the schematic are off until enough symbols are selected.
- The build guide's first step shows the whole board, screw holes included.
- A selected wire's line leaves the status bar with the selection.
- A new board's header shows Auto-Place and Auto-Wire as pictures; it had them in words.
- An empty build guide no longer offers Next Step to Do.
- A button with nothing to do looks it: an empty simulation offered a bright Pause.
- The wire list says its colours in the window's language, and its tabs stay where they are.
- A screw hole between two strips is a hole from underneath in 3D too; the copper closed over it.
- Every dialog has its answers in the order your computer's own dialogs do; three had them the other
  way round.
- The chosen tab of a dialog has one line under it, not one above and one below.
- **Hole addresses are not left floating beside the board**: those a part hides are said outside
  the board only for three or more in a row, and never where a wire leaves it.
- **Part names keep off each other better**: a name moves off another part's body where there is
  room, and long names beside the board go on two lines. At the smallest zoom some still touch.
- **Auto-place keeps the parts on the board out from under the wires** that run to jacks, pots and
  switches off it. Such a board takes a little longer to place.
- **Turning the board over in 3D is one turn**, without the bare copper flashing white on the way.
- The holes beside a screw hole are drawn as holes, in 2D and in 3D; they were filled in. One
  drilled over the board's edge leaves a notch in the 3D view, not a tab in the air.
- Simulation opens on its readings again after Find a Fault was used.
- **A screw hole drilled through a strip parts it**, on stripboard and on a solderable breadboard.
  The strip used to count as whole, so a board that is open on the bench passed the check.
- **Auto-wire lays no wire across a screw hole or under the screw's head** while there is a way
  round, on every kind of board, and the board check says so of one drawn by hand. It also warns
  of a mounting hole that runs out through the edge of the board.
- **Auto-wire on stripboard and solderable breadboards** no longer ends a link in a hole whose
  copper a screw hole or an edge contact took, and says so when a strip has no hole left that a
  link can be soldered into.
- **Two quick fixes**: Add a Pull-down Resistor is no longer offered where it would be refused, and
  a potentiometer whose middle leg is on a supply is not joined to ground, which shorted it.
- **Two-row pin headers are numbered as the real part is.** `hdr-2xN` (since 0.4.0), its right-angle
  version (since 0.26.0) and the IDC box header `idc-2xN` (since 0.13.0) were the mirror image of it:
  looking from pin 1 to pin 3, pin 2 was on the wrong side. A ribbon cable, a programmer or a module
  plugged onto one had its odd and even pins swapped. New parts are right, the KY-051 level shifter
  among them. Female headers and modules were not affected. A saved board opens as it was, and
  Problems names its old headers: a header whose wires go to single pins by the build guide works as
  it is, so put it on the current package, and draw its wires again, only if a cable, a programmer or
  a module plugs onto it.
- **KiCad netlists turn LEDs the right way round.** KiCad counts an LED's legs from the other end, so
  a board laid out from the netlist had every LED in backwards. What was wired to a push button's
  third and fourth leg was lost, and now lands on its two pads.
- **KiCad finds the packages of an exported netlist.** Resistors, diodes, capacitors and wire pads
  carried names KiCad's library does not have, and are now called by the nearest one it has.
- **The build guide names the parts that are not on the board yet.** They were missing from its parts
  list and its steps without a word. The female header strips a module plugs into are on the list of
  what to have ready.
- **SPICE netlists read values as the app's own simulation does.** "10 kΩ" came out as 10 ohms and
  "100 nF" as 100 farads. Nets that differ only by capitals stay apart, and a transistor whose leads
  have no names is left as a stub that says so.
- **Gerber files of stripboard and solderable breadboards** keep a strip whole where it passes a
  screw hole. The strip was left out without a word, and the made board was open there. A track
  there is no room for is now named by its two holes.
- **A loose schematic wire whose part, wire or port was deleted** can be joined to something else.
  It was drawn as free, but joining it put a pin of the deleted part on a net, or was refused.
- **A schematic wire with one corner stays square** when what is at both its ends is moved; now and
  then it was drawn on a slant.
- **A track can be cut only once in the same hole**; a second cut there is refused.
- **The simulation runs with a potentiometer whose two ends are joined** instead of stopping.
- **Moving or aligning schematic symbols can no longer save a file that will not open**, and
  neither can a number too large to be read back.
- **What a command says when it cannot be done is in the window's language**: about eighty more
  such messages have Turkish and Chinese. Align and Distribute on the schematic also say what to
  select in a whole sentence.
- **MCP:** `place_parts` answers a malformed entry or a rotation that is not a quarter turn with
  what it expects, instead of failing or rounding it.

## [0.35.0] - 2026-12-29

The guitar pedal release: a pedal can be heard in the simulation before it is soldered, two
pedals come ready to start from, and the parts they are built from are in the Library. It is all
simulated; nobody has built either pedal.

### Added

- **Hear a pedal before you solder it:** with two audio jacks, the simulation window has *Play the
  Guitar* and *Play It Through the Circuit*. A guitar phrase made by the program, not a recording,
  is run through the simulated circuit with the controls as they are, then played, and the window
  says how many times louder it comes out. It takes a few seconds of computing, longer for a
  distortion, and can be cancelled. On macOS and Linux the system's player opens a `.wav`, which
  has not been tried. It is the model's sound, not a built pedal's.
- **The scope starts on what goes into and comes out of the audio jacks**, and playing a guitar's
  note shows 10 ms, a few waves.
- **Two ready circuits under a new topic, *Guitar Pedals*:** *Guitar Booster with True Bypass
  (J201 + 3PDT footswitch)* and *Guitar Distortion with True Bypass (TL071 + two 1N4148)*. Both
  were placed and auto-wired with no DRC error and a clean LVS; in the simulation the booster is
  about 18 times louder with 4.5 V on the drain and the distortion clips near 1 V peak to peak.
  Nobody has built either.
- **Parts for guitar pedals in the Library:** the J201, 2N5457, MPF102 and J113 JFETs with their
  own symbol, the 2N5089, PT2399, LM13700, TC1044S, LT1054 and CD4053B, a 3PDT footswitch, a DPDT
  toggle, 6.35 mm mono and stereo jacks, a 3.5 mm stereo jack and a centre-negative DC jack.
- **The Library search reads a pot's taper** (*A100K*, *100k audio pot*, *log pot*), and answers
  some parts it does not have with one that does the job, such as the 4558, the BC108, germanium
  transistors and the MN3207.
- **More parts in the simulator:** N-channel JFETs (J201, 2N5457 to 2N5459, MPF102, 2N3819 and
  J111 to J113; any other is run as a typical one), the TC1044S / MAX1044 and LT1054 charge pumps,
  the CD4053, the 1N34A germanium diode, audio and reverse audio pot tapers (A100K, C100K), and
  DPDT and 3PDT switches that move all their contacts at once. An audio jack can be fed
  *A guitar's note* (440 Hz, 200 mV). A JFET stage was checked against ngspice's own JFET model;
  no real pedal was measured.

### Changed

- **On the sheet an audio jack is drawn as a jack**, at the edge of the sheet with its lugs
  lettered (T and S, and R on a stereo one), instead of a numbered box.
- **Auto-place and Auto-wire pressed over the schematic bring the board to the front**, so the
  result is seen.

### Fixed

- **On a sheet zoomed out to fit, a part whose name had no room is no longer left without one**;
  the name moves a little aside.
- **The English build guide no longer says "1 holes"** for leads one hole apart.
- **Beside the board, a wire to a jack, a display, a module or a footswitch always ends on the lug
  lettered for its pin.** When the part's pads were turned about it could be drawn on another one,
  a jack's ground on T. If you wired a part from that picture, check it against the build guide,
  which was right.
- **The ready pedals' jacks are drawn as jacks beside the board**, not as grey boxes.
- **An N-channel JFET imported from KiCad is no longer drawn as a MOSFET.**
- **On a sheet the app draws by itself, two supply names between neighbouring parts no longer lie
  on each other.**
- **An LM13700 is no longer simulated as a negative voltage regulator.** It is listed as not
  simulated, and so is the PT2399.
- **The circuit check no longer calls two leads swapped when they are on the same wire**, as on a
  part fed from a controller's pin with its data line on it; the swap button changed nothing there.
  A ground connected to a supply is no longer offered a swap of two other pins.
- ***Move to Board* on a part that has already been removed is refused** instead of ending in an
  error.

## [0.34.0] - 2026-12-28

### Added

- **A room thermometer among the examples, with its program:** an Arduino Nano, a DHT22, an LCD
  1602 over I2C on a cable and a light for when it is damp. In the simulator the display follows
  the sensor's sliders.
- **A parking sensor among the examples, with its program:** an Arduino Nano, a distance
  sensor, three LEDs and a buzzer. The `.ino` is there to read or upload, and the simulator
  runs the `.hex` beside it.
- **A part standing in front of a module's USB socket is warned of** on a Nano, Pico, ESP32
  board, NodeMCU, Pro Micro or XIAO, when it is too tall for the cable to pass over, and
  auto-placing keeps such parts out of there. The plug's size is an estimate.
- **Two first projects among the examples**, neither with a chip: two LEDs taking turns on two
  transistors, and a night light that comes on when its light sensor is covered. Both can be
  simulated as they are.
- **The simulator shows the schematic when a circuit is simulated as drawn**, so it runs before
  there is a board: wires coloured by their voltage, the current moving along them, LEDs lit,
  buttons to press, and the mouse wheel to go closer. That half of the window was empty.
- **The simulator offers a battery to a drawn circuit that has no supply.** *Add a Battery*
  puts three AA cells, 4.5 V, on the sheet, to be joined to the circuit there. A supply that is
  drawn but not wired on the board yet is named instead of offering another.
- **The simulator points out more wiring mistakes:** an LED with one leg joined to nothing, a
  regulator with the supply on its output, a part whose pins are all joined to each other, and
  a push button wired between two pins that are one side of it, so it is always closed.
- **Too much supply, or the supply the wrong way round, is reported on a programmable chip with
  no program loaded and on parts that are not simulated.** On the chip it was said only once a
  program ran. Thirteen modules, sensors and displays are held to the most their datasheet
  allows, any pin called 3V3 to 3.6 V, and a part with a supply and a ground pin says when it is
  supplied backwards.
- **The simulator says what a first circuit most often gets wrong:** an input that only a button
  holds, and which resistor it wants; a chip's supply pin or a battery's lead joined to
  nothing; a relay given less than it pulls in at (about 75 % of its rated voltage); LEDs one
  after the other that need more than the supply has; an LED kept dark by one of another
  colour beside it on the same resistor; and a passive buzzer on a steady voltage.
- **The Library's buzzers and the piezo disc are simulated**, and so is a push button whose
  legs have no names. An active buzzer sounds or is backwards; a passive one is a plain
  resistance, and its tone is not played.
- **The simulator warns of a supply wired onto a regulator's output**, and of a transistor or
  MOSFET that looks fitted with its two ends swapped.
- **The parts search takes a value, a colour or a voltage along with the part**: "10k
  resistor", "100nF capacitor", "500k pot", "white LED" or "3 AA battery", in Turkish too.
  These found nothing before. The part is placed with that value.
- **A light sensor and a thermistor have their own symbols on the schematic** instead of a
  plain box.
- **The simulator names mistakes that left a board dark with an empty list**: a resistor,
  capacitor, diode, coil, buzzer, motor, light sensor, thermistor or transistor with one leg
  joined to nothing; a diode in backwards in front of a chip or a regulator; a regulator with
  its input and ground swapped, or in backwards behind a diode; an LED turned round behind its
  own resistor; and a battery with its + on the ground.
- **Each slider in the simulator says what it changes**: light, knob, temperature or load.
- **A panel-mount toggle switch and a 5 mm infrared LED are in the parts catalog.**
- **More parts are simulated:** an HC-SR04 distance sensor with a slider from 2 cm to 4 m, which
  a program can time with `pulseIn`; the LM35, TMP35, TMP36 and TMP37 temperature sensors; an
  SW-520D tilt switch and a reed switch; the 74HC165 and 74HC245; and an AMS1117-3.3 module.
  An infrared LED has its own model, with its lower voltage and no visible glow.
- **A seven-segment display shows what it says in the simulator**, one digit or four.
- **The simulator warns of an LED kept dark by a resistor too big for it**, naming the resistor,
  and of an RGB LED or a display digit wired without a resistor.
- **An LCD 1602 and an SSD1306 128x64 OLED show what an Arduino sketch writes to them** in the
  simulator. The LCD works on its sixteen pins or over I2C with a backpack, and as on a real one
  its contrast has to be right; the window says when it is not. I2C traffic is not visible on the
  scope, and the OLED's own scrolling is ignored.
- **The simulator warns of SDA and SCL swapped, and of a program calling the wrong I2C
  address.**
- **Sensors you set by hand are simulated**, among them the HC-SR501 motion sensor, the TTP223
  touch button, soil moisture, the A3144 and SS49E hall sensors, the ACS712, the TEMT6000, the
  TCRT5000, the relay board, joysticks and several KY modules.
- **A `.hex` with the board's name beside the `.perf` loads by itself**, also for an example
  opened from Home. *Save As* takes the `.hex` and `.ino` along and never writes over a file
  that is there.
- **DHT11, DHT22 and DS18B20 are simulated**, read over their one wire by the program's own
  timing, with temperature and humidity set by hand. A missing pull-up is told, and a DS18B20
  says 85 degrees until it has been asked to measure. One powered from its data wire is left
  out, with the reason.
- **The circuit check warns of an LED with no resistor**: one leg on a supply, ground or a
  controller's pin and the other on another of these. It is silent about an LED whose value names
  volts, one on a coin cell, one behind a transistor or driver, and LEDs in a row.
  *Add a Resistor* puts one in line in one click, sized by the supply's voltage (up to 25 V).
- **Many more parts and modules are simulated:** KY-040 and EC11 rotary encoders, a 4 x 4 keypad,
  the KY LED boards, a TM1637 clock, a MAX7219 matrix module, WS2812B strips (the value sets the
  length, "WS2812B x8"), an LM311, an infrared remote receiver, PCF8574 and MCP23017 pin
  expanders, MCP3008, ADS1115 and INA219 converters, an MCP4725, and over I2C the BMP280,
  BME280, MPU-6050, SHT31, AHT20 and BH1750 sensors, DS1307 and DS3231 clocks and a 24LC256
  memory. The MPU-6050 stands still, the BMP280 and BME280 work over I2C only, and the memory
  forgets when a run is restarted.
- **The simulator warns of two parts on one I2C address, and of more than 500 mA through a
  board's USB socket.**
- **Displays, lights and buttons at the end of a cable work on their own drawing beside the
  board** while it is simulated: they light up and can be pressed.
- **Modules on a cable are drawn as themselves beside the board**, among them the TM1637 clock,
  MAX7219 matrix, keypad, KY-040, HC-05, RC522, L298N, DS3231, ST7735, Nokia 5110 and a
  WS2812B strip as long as its value says. They were plain boxes with a name.
- **A part's supply and ground can be connected in one step.** In the list of checks, a part whose
  supply is not connected has a *Connect Its Power* button. A right-click on the part lists the
  same supplies as *Power It from*. It offers only a supply the part can take, so a DHT22 is never
  put on a 9 V battery or an nRF24L01 on 5 V.
  It covers 16 more parts through their VIN, mostly Adafruit breakouts.
- **Graphic displays are simulated:** a Nokia 5110, ST7735 and ILI9341 colour screens and
  Adafruit's 1.14 inch ST7789. They show a picture only while a program is loaded, red and blue
  are shown as the program means them although some real modules swap them, and of the panel
  settings only the 5110's contrast is kept.
- **The circuit check warns of a DS18B20 with no pull-up resistor** on its data wire, and *Add a
  Pull-up Resistor* adds a 4.7k in one step. It says nothing about a wire that leaves through a
  connector, or about a DHT11 or DHT22.
- **"Try Every Part" in the simulator** runs a ready program, with no compiler needed, on a board
  with an ATmega328P at 16 MHz: it lights LEDs, clicks relays, runs motors and servos, beeps,
  reads sensors and analogue parts, looks for parts on I2C, writes on displays (SPI ones get colour
  stripes, a Nokia 5110 squares), reads a card held to an RC522, plays a DFPlayer's first track, and says on the *Serial* tab what
  each part answered. Other chips the simulator runs still get *Blink Test*.
- **Level shifters, boost and buck modules, motor drivers and more sensors are simulated:** MT3608,
  XL6009 and LM2596 with a slider as the trimmer; A4988 and DRV8825, which count steps and show
  the shaft's angle but do not simulate the motor; DRV8833 and DRV8871; HX711 (a 5 kg cell is
  assumed), MAX4466 and MAX9814; a MAX485 pair, 6N137 and CD4060; and ADXL345, TCS34725, AS5600,
  HMC5883L and QMC5883P compasses, VL53L0X and MAX31855. The accelerometer and compasses stand
  still, with no noise.
- **A part's right-click menu connects its I2C** to the controller in one step, such as *Connect
  Its I2C to U1 (SDA A4, SCL A5)*. Boost and buck modules can be powered the same way.
- **A module's signal pins are wired to the controller in one step** from its right-click menu,
  such as *Connect Its Signal Pins to U1 (TRIG → D2, ECHO → D3)*, for 26 sensors, displays and
  relay modules on an Arduino Nano or Pro Mini, a bare ATmega328P or ATtiny85, a Pro Micro, or
  an ESP32, ESP8266, Pico or XIAO board. It leaves the serial and I2C pins free and takes D13
  last; a 3.3 V board is offered only where its pins are safe, and an HC-SR04 gets its divider in
  the same step. Your program has to name the same pins.
- **"Write Your Own…" in the simulator** makes an Arduino sketch that already names the board's
  pins and asks every part, saved in a folder beside the board, opens it in the Arduino IDE and
  runs it. A loaded sketch or `.hex` runs again each time it is saved; if a save does not
  compile, the program before it runs on and the *Compiler* tab says why. For ATmega328P boards,
  and compiling needs Arduino IDE 2. A board opened again with its sketch beside it offers *Open
  Your Program*, and *Save As* copies the sketch along.
- **The circuit check finds two I2C mistakes:** SDA or SCL on a pin where the chip has no I2C
  (crossed wires get *Swap SDA and SCL*), and two parts answering at one address (*Change One
  Address* moves one that has a free address pin).
- **LSM6DS3 and APDS9960 sensors are simulated.** The LSM6DS3 stands still, and the
  APDS9960's gestures and INT pin are not simulated.
- **A plain part is wired to the controller in one step:** right-click an LED, RGB LED, button,
  switch, tilt or reed switch, active buzzer, piezo disc, knob, light sensor, thermistor or EC11
  encoder that has no wire yet and choose *Connect It to U1 (D2)*. Its ground or supply is
  joined too, the resistor it needs is added, and one undo takes it all back. It works with 14
  controllers, 3.3 V ones included, though a bare chip or Pro Mini has to have its supply named
  first for parts that need one. In the list of checks it is *Connect It to a Free Pin*. On a
  board with a 5 V pin of its own, a bare 5 V relay (SRD-05VDC-SL-C) and a passive buzzer are wired too, each through
  a BC547 with its base resistor and a 1N4148 over the coil. DC motors are left out: they can
  stall at more than the board's 5 V gives.
- **The circuit check warns of a signal too high for a 3.3 V controller**, such as an HC-SR04's
  ECHO wired straight to an ESP32. One click powers the part from 3.3 V where it runs on that, or
  adds a 1k / 2k divider. It covers outputs that drive their wire up, not a line that is only
  pulled up to 5 V. The limits come from the makers' datasheets; nothing was tried on hardware.
- **The MPR121 touch sensor and the TB6612FNG motor driver are simulated.**
- **ATtiny85 programs run in the simulator**, a `.hex` or the ready blink: pins, both timers with
  PWM, the ADC, the EEPROM, sleep, pin-change interrupts and I2C through its USI. With no crystal
  it runs at 8 MHz. An `.ino` needs ATTinyCore in the Arduino IDE (the panel says how); no Arduino
  library was tried on it. The 64 MHz timer clock and a timer-clocked USI are not simulated. I2C a
  program does by itself on two ordinary pins is followed too.
- **The TP4056 charger module is simulated:** a lithium cell feeds the circuit through it, it cuts
  the cell off below 2.4 V or above 3 A, and 5 V on its input charges it. The simulated cell keeps
  its voltage, so battery life cannot be read from it.
- **More ways to power a circuit in one step:** a Pico (VSYS), ESP32 DevKitC, S3 and C3, a D1 mini
  or a Nano can be fed, with a warning, repeated in the build guide, where the supply would share a
  wire with the board's own USB. A 7805, 7809, 7812, 78L05, MCP1700 or LD1117V33 comes with its two
  capacitors, an 18650 or LiPo cell goes to a TP4056, and an LED with no controller is lit through
  its own resistor. A circuit with nothing to feed it is offered *Bring the Power In*: a USB-C
  socket, a 9 V clip, a LiPo cell or a barrel jack. The ranges come from makers' pages and
  datasheets where one could be found; none of it has been tried on hardware.
- **The circuit check says when a part has its supply but the controller cannot use it yet.**
  *Connect Its Signal Pins* now adds the 4.7k pull-up a DHT11, DHT22 or DS18B20 needs, and joins an
  ATtiny85's I2C.
- **New parts and ready circuits:** a USB-C power socket, an 18650 holder, a LiPo cell and a
  NEO-6M GPS module; and circuit blocks for a rechargeable 5 V supply (18650, TP4056, MT3608), an
  MCP1700 3.3 V regulator, a night light and a light sensor divider.
- ***Connect Its Signal Pins* covers SPI parts, serial modules and motor drivers:** ST7735,
  ILI9341 and Adafruit 1.14" screens, Nokia 5110, micro SD, RC522, nRF24L01+, MAX31855 and RFM9x
  LoRa (clock and data on the board's own SPI pins; on a 5 V board the RC522, ST7735 and 5110 get a
  1k and a 2k resistor on each input); HC-05, HC-06, HC-12, GPS, ULN2003, L298N, DRV8871, HX711 and AD8232. An HC RXD on a 5 V
  board gets its divider. Adafruit's BME280 and BMP280 join I2C by the names they print, and an
  ESP32 DevKit V1 offers its 3.3 V. Only the wiring was tested for the SPI parts, except the
  ILI9341 and 1.14" screens, which ran in the simulator; nothing was tried on hardware.
- **An RC522 card reader is simulated, with two cards to hold to it.** A program can find a card,
  read its number, open a sector with the factory key, read and write a block and put the card to
  sleep. It works only on the ATmega328P's own SPI pins, and the sector access bits are not enforced.
  It was checked with a program written from NXP's datasheets, not with a library or a real
  reader.
- **The circuit check warns of a 5 V controller wired straight to inputs that take 3.3 V**, such
  as an HC-05's RXD, an RC522 or an ESP-01. A single wire gets *Add Two Resistors*.
- **A DFPlayer Mini and a speaker are simulated:** a program can play, pause, skip, repeat, set
  the volume and ask questions, and the buttons on IO1, IO2 and ADKEY work. There is no memory
  card and no sound from the computer: folders 01 to 10 each hold ten 5 s tracks of one steady
  tone, and resistor-ladder keys on ADKEY are not modelled. A two-pin connector with the value
  "Speaker 8R" says whether it sounds. Neither DFRobot's library nor a real module was tried.
- **One-step signal wiring covers more:** a DFPlayer Mini (its RX through a 1k / 2k divider on 5 V
  boards), a MAX485 module, a MAX98357 amplifier (ESP32 and Pico only), and STEP and DIR of an
  A4988 or DRV8825. None of it was tried on real hardware.
- **Ready circuits join the controller already in the design**, its supply and ground in the same
  step, on 3.3 V where the controller is 3.3 V; a controller added afterwards is offered *Power
  +5V from It*.
- **Two more ready circuits, a stepper motor driver (A4988) and an MP3 player (DFPlayer and
  speaker)**, and a 40 mm loudspeaker in the parts catalog.
- **A ready circuit for two small DC motors (DRV8833)**, both ways and at their own speed, with a
  100 uF capacitor; a lithium cell for the motors is offered in one click.
- **The nRF24L01 radio is simulated:** two radios in one design hear each other, one alone has an
  assumed partner that answers (it can be unticked), and it says why a message is not heard. The
  IRQ pin, distance and loss are not simulated. It was checked with our own program against
  Nordic's specification, not with the RF24 library or a real module.
- **The wires of SPI modules and displays move in the scope's plots.** They are thinned out, so a
  plot shows that there is traffic but not every byte, and MISO stays still on the RC522 and
  nRF24L01.
- **The circuit check reports a supply that nothing feeds**, such as a "+12V" net, even when
  another supply is fed; one click adds a barrel jack.
- **Motor drivers are wired to the controller in one step:** TB6612, DRV8833 and L293D, with the
  speed inputs on PWM pins. A driver with two supplies (A4988, TB6612, L293D) is offered its logic
  supply first and the motor's second, never from a controller's own output.
- **"Try Every Part" and the test sketch turn motors** through TB6612, DRV8833, L293D, L298N and
  DRV8871, step an A4988 or DRV8825 200 steps and back, turn a ULN2003 board's motor and ask an
  nRF24L01 whether it answers. Tried in the simulator only, not on hardware.
- **SCD4x CO2 and CCS811 air quality sensors are simulated**, with sliders. A CCS811 whose !WAKE
  pin is not on GND is named, since it does not answer; powering it in one step grounds it. Its
  TVOC value simply follows its CO2 value. Checked with our own program against the datasheets,
  not with the makers' libraries or real modules.
- **The circuit check names a part held off by an open pin**, such as a DRV8825's RST and SLP, an
  A4988's RESET, an ESP-01's EN or a CCS811's !WAKE, and *Switch It On* wires it. Powering such a
  part from the menu wires the pin too.
- **A PCA9685's chip and servo supply are two steps, and a TMC2209 gets STEP and DIR in one.** The
  motor supply of an A4988 or DRV8825 brings the 100 uF capacitor Pololu asks for, and an ESP-01
  is no longer offered a Nano's 3.3 V, which gives 50 mA.
- **A 28BYJ-48 turns on its ULN2003 board in the simulator** and says when its coils are driven in
  the wrong order or too fast; L298N and L293D show which way each motor is told to turn (an
  L298N's motors are assumed, not simulated). The top speed is an approximate figure, not checked
  on a real motor.
- **GPS (NEO-6M), Bluetooth (HC-05, HC-06) and HC-12 modules are simulated**, and a page of the
  *Serial* tab is the far end of a radio, where you read what the program sent and write back. They
  run at 9600 baud with no AT commands; the GPS stands at one place, sends GGA and RMC only and has
  its place after 2 seconds, far sooner than a real one. Tried with our own programs, not with
  TinyGPS++ or real modules.
- **"Try Every Part" asks a GPS, says hello through an HC module and reads an HX711's number**, and
  these join the controller in one step. Nothing was tried on real modules.
- **Each kind of battery sags in its own way in the simulator** (AA, lithium, coin cell, 9 V
  block); all of them behaved like a 9 V block.
- **Two more ready circuits: a thermometer with a display (DHT22 and OLED) and a distance alarm
  (HC-SR04 and buzzer).** Beside a 3.3 V controller the thermometer runs on 3.3 V.
- **A sensor whose pull-up is already on its data pin is offered its wire, and a transistor whose
  base or gate resistor ends in the air is offered a PWM pin.**
- **The parts search knows "scale", "weight", "clock" and "stepper driver"**, and the Turkish
  words for these, for distance and for a remote control.
- **A ready circuit put into a design with one controller is wired to it in the same step**, its
  supply, ground, sensors, displays and switches on free pins, dividers included; one undo takes it
  all back.
- **The PCA9685 16-channel servo board is simulated:** the Parts list says how far each output's
  servo is turned or how long it is on. The servos plug into the board's own headers, so they are not
  drawn moving and their current is not counted. A starting motor no longer brings an over-current
  warning from its driver; one held still longer than about 0.3 s does.
- **The PCA9685's I2C address (0x40) is known**, so the board test asks for it and it is reported
  against an INA219 at the same address.
- **A micro SD card module is simulated**, with a *Memory Card* tab where you read and save the
  files a program writes. The card is an empty 4 GB one each time the simulation starts. Tried with
  Arduino's SD library, not with SdFat or a real card.
- **"Try Every Part" and the test sketch read a micro SD card's first block**, and never write to it.
- **The parts search knows "memory card", "card reader", "data logger", "barometer", "pump", "fan",
  "converter" and "headphone"**, and the Turkish words.
- **Two more ready circuits: plant watering (a soil sensor and a pump) and a temperature logger
  (DHT22, clock and SD card).**
- **The light sensor divider and the debounced button are wired to the controller in one step**, and
  so are ones you draw yourself, if nothing reads them yet and their supply is no higher than the
  controller's pins take.
- **A SparkFun soil moisture sensor on a header is in the parts catalog**, with its probe on a cable
  beside the board; the older one stays, so saved boards keep working.
- **The circuit check reports a motor whose supply nothing feeds**, such as "Nothing brings +3V7
  onto the board", and one click adds the battery.
- **Powering a logic chip also ties the pins that switch it on** (74HC595, 165, 245, 138, 4051,
  CD4017, CD4060 and the MCP3008's VREF), the circuit check names one left open and one click ties
  it. The 74HC4051 can now be powered in one step.
- **MCP3008, 74HC595, 74HC165 and the MAX7219 chip's data pins are wired to the controller in one
  step**, the first three on 3.3 V beside a 3.3 V controller. "Try Every Part" lights a 74HC595's
  outputs in turn and prints an MCP3008's eight inputs.
- **A ready circuit for eight LEDs on three pins (74HC595)**, and searching "thermometer" finds the
  DHT11, DHT22 and DS18B20. Tried in the simulator, not on real chips.
- **A WS2812B strip, the KY-009, KY-016 and KY-011 LED boards and a parallel 16x2 LCD are wired to
  the controller in one step**, with their resistors and the LCD's contrast trimmer. "Try Every
  Part" runs the strip through its colours and writes "Hello!" on the LCD. Nothing was tried on
  real hardware.
- **The circuit check says what a net with a single pin waits for** (a supply, a timer output or a
  pull-up) and names the missing supply of a load switched by a transistor. A controller run from
  USB is offered its ground alone beside a motor's own battery.
- **The circuit check says when a motor driver has no supply for its motor** (L293D, TB6612FNG,
  DRV8871, DRV8833, A4988, DRV8825 and the PCA9685's servos), and *Bring the Power In* adds one
  that suits it with its ground: four AA cells for 6 V, a 9 V DC jack for a DRV8871, 12 V with a
  capacitor for the stepper drivers. A DC motor joins the free outputs of an L293D, TB6612FNG or
  DRV8833 in one step. Simulated only, not on real hardware.
- **A TCRT5000 line sensor, a single seven-segment digit (SC56-11, SA56-11) and a 12 V relay are
  wired to the controller in one step**, with their resistors, or the relay's transistor and diode;
  the 12 V relay only where the circuit already has 12 V. The circuit check no longer says a
  controller's ground is unconnected where no current needs it. Simulated only.
- **The parts search knows more everyday words**, such as "robot", "water pump", "alev" and "çizgi
  izleyen"; "mic" lists the microphones before the micro SD board, and the MOSFET load driver among
  the ready circuits is found by "pump", "solenoid", "valve" and "lock".
- **A part that needs a controller has *Add a Controller* in its right-click menu** when the design
  has none, offering a Nano, an ESP32-DevKitC V4 or a Pico, wired in one step.
- **An Adafruit TMC2209 stepper driver is simulated**, counting steps and showing degrees (its
  motor is on its own terminal), and "Try Every Part" turns it. Simulated only.
- **A controller whose own chip is not simulated, such as an ESP32 or a Pico, has *Blink Test* in
  the simulation window**, and a faint display's warning goes away once its trimmer is turned.
- **ATtiny85 programs built with ATTinyCore, TinyWireM, Tiny4kOLED or Adafruit NeoPixel run in the
  simulator**, tried with one sketch each.
- **A bare MAX7219 with seven-segment digits wired to it lights them** in the simulator.
- **A ready circuit for a four-digit display on three pins (MAX7219 and CC56-12)**, with its
  brightness resistor and two capacitors. It joins a Nano, ESP32 or Pico in one step and "Try Every
  Part" lights it. The MAX7219's inputs ask for 3.5 V, so a 3.3 V controller may need a level
  shifter; the part's note says so. Simulated only.
- **Four more ready circuits: a traffic light, a motion-switched lamp, a door lock with a keypad
  and a gate opened by a card.** Each joins a Nano, ESP32 or Pico in one step. Tried in the
  simulator, not on a real board.
- **An LED, buzzer or button that is already on ground is offered a free pin in one step**, and an
  LED or push button is recognised whatever its value says ("Green", "START").
- **The simulation runs what a circuit is for, with nothing to compile:** a traffic light, keypad
  lock, card gate, plant watering, motion lamp, parking sensor, distance alarm, thermometer, servo
  knob, relay button or LED row, known from its parts and wires, so a hand-drawn one counts too.
  *Write Your Own…* starts from the same program as an Arduino sketch, and the firmware window has
  it too. In the simulation it runs on ATmega328-type boards such as a Nano, and on an ESP32 or Pico with
  a stand-in chip (below). ESP32 sketches were checked by compiling only, Pico sketches were not
  compiled. Nothing was tried on a real board.
- **An adjustable regulator set above what its supply allows is told to be set lower.**
- **Four more ready circuits, each with its own program: a parking sensor, a lamp switched by a
  button, a servo turned by a knob and six running lights with a button.** Placed and wired with a
  Nano, ESP32 or Pico in the app; not tried on a real board.
- **Home has a *Ready Circuit…* button**: the circuits that do something by themselves come first,
  and the one you pick starts the design.
- **Circuit Blocks offers a controller with a block that needs one** (Arduino Nano,
  ESP32-DevKitC V4 or Raspberry Pi Pico) and adds both, wired together, in one undo step.
- **Eight LEDs on a 74HC595 and a four-digit stopwatch on a MAX7219 have their own programs**, and a
  servo's arm in the simulation turns as far as the servo does.
- **Five more ready circuits with their programs: a clock with a display, a thermostat, a reaction
  game, a lamp on a remote control and a lamp for the dark.** The Nano sketches compile against the
  Arduino core; nothing was tried on a real board.
- **A design started from Home's *Ready Circuit…* is named after the circuit.**
- **Two diode bridges (DB107 and 2W10) are in the parts catalog, with a ready circuit for a 5 V
  supply from a transformer (low voltage side only).** In the simulation a connector on
  a bridge's AC legs runs as a 50 Hz transformer, and the panel shows "V AC". A ready circuit for a rainbow on a WS2812B
  strip, with its program on a Nano, is there too.
- **While the simulation runs, a relay, motor, buzzer or player says on the part itself what it is
  doing.**
- **Motors, a stepper and an MP3 player have programs of their own too:** two motors that drive,
  turn and back, the same with a distance sensor as a robot that turns away (a new ready circuit), a
  stepper that turns each way, and a DFPlayer that plays track after track with a button for the
  next. Tried in the simulator only.
- **Two ready circuits for a knob: it sets how bright an LED is or how fast a motor turns.** Each
  comes with its program; tried in the simulator only.
- **A power meter ready circuit (INA219 and OLED)** shows volts and amperes, up to 26 V and 3.2 A,
  with its program. Tried in the simulator only.
- **A two-pin plug called "Load" with one pin on GND draws current in the simulation**, set with a
  slider from 0 to 1 A, so the power meter circuit has something to show.
- **Four parts on wires: a panel push button, a magnetic door contact, a float switch and a limit
  switch**, drawn beside the board and working in the simulation.
- **Two ready circuits with their programs: a door alarm and a tank filler**, whose pump stops after
  60 seconds if the float never answers. Tried in the simulator only.
- **Two ready circuits with their programs: a doorbell and electronic dice** with the die drawn on
  an OLED. Tried in the simulator only.
- **In the simulation, a passive buzzer, piezo disc or loudspeaker says when it sounds and at what
  pitch**, and a door contact, float or limit switch says what works it, such as "The door is
  shut", instead of "Closed".
- **The parts search finds a stepper driver by "adım motoru" and a buzzer by "zil".**
- **A pulse meter ready circuit (MAX30105 and OLED)** draws each heartbeat and says beats a minute.
  It is not for medical use. Tried in the simulator only.
- **The TCA9548A multiplexer, the MAX30105 pulse sensor and the VL53L1X distance sensor are
  simulated.** You lay a finger on the pulse sensor and set the heartbeat.
- **A 12 V solenoid door lock and a 12 V water valve stand beside the board and are simulated**;
  the simulator warns when the lock is held open for more than 10 seconds. Tried in the simulator only,
  not on a real board.
- **A door opener ready circuit** opens the lock for 3 seconds at a press. The watering and tank
  programs also run a valve in place of a pump, and the code lock works a solenoid lock with no
  relay.
- **The circuit check warns of a motor or solenoid that a transistor switches with no diode across
  it**, and *Add a Diode* puts one in.
- **A solenoid is wired to the controller in one step on a board with 12 V**, with its MOSFET,
  two resistors and diode.
- **A DC motor has its own symbol on the schematic** instead of a plain connector.
- **The temperature logger circuit has its program:** every ten seconds it adds a line to
  `log.csv` on the memory card with the time, temperature and humidity, and says when there is no
  card. It includes the Arduino IDE's SD library. The Nano sketch was built and run in the
  simulator; the ESP32 one was only checked by the compiler and the Pico one not compiled. Not
  tried on a real board.
- **The clock and logger sketches set a DS3231 that has lost its time** to the time the sketch was
  compiled.
- **The circuit check reports a coil's diode fitted backwards**, a short through the transistor,
  and *Flip Polarity* puts it right.
- **Two ready circuits worked from an Android phone over an HC-05 Bluetooth module**, with any
  Bluetooth serial app: a lamp switched by sending 1 or 0, and a robot driven with F, B, L and R
  that stops on S or after a second of silence. An iPhone cannot connect to an HC-05. Tried in the
  simulator only, with no real module, phone or robot.
- **A simulated DS3231 clock starts from the computer's time**, not from 1 January 2000.
- **A MAX6675 thermocouple module (0 to 1023 °C) is in the parts catalog**, wired in one step and
  simulated, with an oven thermometer ready circuit (OLED) and its program. "Try Every Part" asks
  it, and now the MAX31855 too, which it passed over. Tried in the simulator only, with no real
  module, oven or board.
- **The simulation window has buttons for what a phone would send** to the two Bluetooth circuits.
- **A robot arm ready circuit, four servos each turned by its own knob** on one 5 V 3 A supply,
  with its program. It is not offered with a Pico, which has three analog inputs. Tried in the
  simulator only.
- **The BNO055 is wired to a controller in one step, and it and the AD8232 are simulated.**
- **2-channel and 4-channel relay modules are in the parts catalog**, active low as their maker's
  guides say, with a ready circuit for four relays switched from a phone: each relay has a number
  and 0 switches all off. Tried in the simulator only, not on a real module.
- **The circuit check says when a small micro SD module shares the SPI wire with an RC522 or a
  thermocouple module**, which are then not heard, and a MAX6675 or MAX31855 gets three pins of its
  own.
- **Simulating the board as wired warns when a net is in pieces or not wired yet.**
- **Two or three ready circuits on one controller each get their own program**, picked from a list
  above the sketch under *Circuit's Program (.ino)*; many pairs had none. Tried in the simulator
  only.
- **A second ready circuit joins properly beside the first on an ESP32 or Pico**, moved to 3.3 V,
  and a motor driver gets pins of its own on a full Nano.
- **The parts search finds more everyday words**, such as "photocell", "propeller" and "weight".
- **`perfboard-studio --help` prints a usage text, and the simulation of the wired board names the
  nets a solder bridge joins.**
- **A MAX7219 8x32 module, four LED matrices in one, with a scrolling text ready circuit**: it
  scrolls HELLO until you send other words from the serial monitor. Tried in the simulator only; no
  real module was tried, and the order of its five pins is assumed from the 8x8 module.
- **The circuit check says when a controller has no free pin left**, and suggests chips that add
  pins.
- **The simulation panel has a button for each circuit's program** on a controller with several.
- **A 3 V water pump, a vibration motor and 5 V and 12 V fans are in the parts catalog and
  simulated.** Their figures come from makers' and sellers' sheets; the pump's winding and the
  spin-up times are estimates.
- **Two more ready circuits with their programs:** a fan that runs from 28 °C down to 26 °C, and a
  vibration motor that shakes faster the nearer something is. The second is a hobby project, not a
  safety device. The plant watering circuit now uses the water pump. Tried in the simulator only,
  not on real hardware.
- **Scrolling text shows the Turkish letters** that ASCII lacks.
- **1.3 inch OLED displays with the SH1106 chip are supported, in both pin orders,** and simulated;
  the ready programs and sketches drive either chip, and the simulation says when a program writes
  to one as to an SSD1306. Not tried on a real display.
- **The ready programs also run in the simulation with an ESP32 or a Pico on the board.** This is
  not an ESP32 being simulated: an ATmega328P stands in for the chip, on the same pins at 3.3 V,
  and the app says so. Speed, Wi-Fi and Bluetooth are not shown, and your own ESP32 program cannot
  be loaded. No circuit was run this way on an ESP32-S3-DevKitC-1, ESP32-CAM, ESP-01 or XIAO
  ESP32C3, and none of it on real hardware.
- **The 30-pin ESP32 DevKit V1 is offered as a controller** for the ready circuits.
- **A 5 V I2C part on a 3.3 V controller is warned of**, such as an LCD that cannot run on 3.3 V,
  and a level converter is added in one click.
- **The rainbow LED strip lights whole from an ESP32**, not only its first LED; it is not offered on
  a Pico or ESP8266. Tried in the simulator and compiled only.
- **An IRF520 MOSFET module is in the parts library**, standing beside the board, and simulated.
  Its size comes from a seller's preliminary datasheet. Not tried on real hardware.
- **A 3.3 V controller switching a MOSFET made for 10 V on its gate is warned of** (IRF520N,
  IRF540N, IRFZ44N, IRF3205 or the module), and a bare one is changed to an IRLZ44N in one click.
- **The circuit check catches common wiring mistakes, most with a one-click fix:** a motor or coil
  straight on a controller pin, a transistor base with no resistor, a floating button, something on
  a read-only or flash pin, a supply too high or too low for a part, a transistor or LED reversed,
  TX to TX or MOSI and MISO swapped, a button or knob shorting the supply, two outputs joined, 5 V
  into a 3.3 V pin and an LED resistor that is too small. Checked by tests, not on real hardware.
- **A relay module's own LEDs light in their places in the simulation**, and a net drawn from a
  controller's 5V pin is named +5V.
- **The circuit check warns of an ESP pin held at the wrong level while the chip starts, and of a
  part on its own supply whose ground is not joined to the controller's**; *Join the Two Grounds*
  fixes the second.
- **The STM32 Blue Pill is offered as a controller.** An Arduino chip stands in for it in the
  simulation. The programs of the ready circuits compile for it with ST's Arduino core, except the
  temperature logger's, which was not compiled; nothing ran on a real board.
- **More chips run in the simulation:** CD4001, 4071, 4081, 4069 and 74HC02 gates, CD4026, CD4040
  and 74HC393 counters, CD4511 and 74LS47 display decoders, 74HC74, 74HC164, CD4094, 74HC573,
  74HC125, 74HC244, the NE556, the LM3914 meter, ICL7660 (a negative supply from one battery),
  MCP23008, MCP3208 and MCP41010. MCP3208 is also wired in one step and read by "Try Every Part".
- **The parts library has a ten-segment LED bar graph, 4- and 8-way DIP switches, which the
  simulation works segment by segment and lever by lever, and more through-hole chips and everyday
  parts**, such as the TLC555, ATtiny84, MAX232, MC34063A, S8050, BD139, 1N5822, 7912, 4N25 and
  1 W Zeners. The MQ-3 to MQ-135 sensors are found by name.
- **Two more ready circuits:** a level bar (a knob and ten LEDs, with its program) and a level
  meter with an LM3914 that needs none.
- **The circuit check reports a Zener fitted backwards or any diode that joins a supply to ground,
  and the simulation says when a program drives a sensor's own output**, as with TRIG and ECHO
  swapped.
- **The board's test program names each light and switch of one body** ("SW1 A2: LOW"), and the
  parts search knows more everyday words ("fuse", "opto-isolator", "DIP switch"). Nothing here was
  tried on real hardware.
- **More circuit warnings, several fixed in one click:** a PNP or P-channel MOSFET a pin cannot
  turn off; a ULN2003, LM393 or Hall sensor output with nothing to pull it up; the wrong kind of
  seven-segment display; LEDs in a row on too few volts; an output straight on a supply; a ULN2003
  with COM open; an optocoupler LED with no resistor; a 555 with RESET, DIS or TRIG open; a supply
  on a regulator's output or an LM317's ADJ; a light or heat sensor with no second resistor; an
  ATmega crystal without capacitors; three or more servos on a controller's own 5 V.
- **The simulator says why a circuit fails when a coil diode or Zener is backwards, a base has no
  resistor, an output has no pull-up or a small motor gets over 6.5 V.**
- **An electret microphone capsule is simulated** (a hum by slider, a clap by button), and two
  ready circuits need no program: a two-transistor flasher, whose two halves now blink when they
  are equal, and a light switched by a clap. None of this was tried on real hardware.
- **The circuit check names a leg nobody has wired**, such as a resistor's second end, a display's
  VCC or SDA without SCL, and offers to join it to ground or the supply where that is clear.
- **Wires that changed places are caught, each with a one-click swap:** a supply or ground pin on a
  data line, + and - of a servo or buzzer, a transistor with its load on its base, a motor's diode
  turned round. An LED behind a far too large resistor gets the usual value in one click.
- **For a part it lacks, such as an S9013, AO3400 or TMC2208, the Library offers one that does the
  job and says why.** That table is from general knowledge, not checked against datasheets one by
  one.
- **A Pro Mini is offered its supply:** 5 V at VCC, 6 to 12 V at RAW. None of this was tried on
  real hardware.
- **A warning in the simulation window has a button beside it where there is a one-step fix**, such
  as swapping two pins or joining an open leg; one click changes the circuit and runs it again, and
  Ctrl+Z in the main window takes it back. Not every warning has one.
- **A PNP where an NPN belongs (or a P-channel for an N-channel) is named**, with *Take Its
  Counterpart* as the fix, and *Join the Two Loose Ends* puts back a wire that came off.
- **A ready circuit for a digit that counts by itself** (NE555, CD4026 and SC56-11), with no
  program. Not tried on real hardware.
- **LD1117V33, LM2940-5 and MCP1700-3302 regulators with too small a capacitor on their output are
  warned of**, and one click adds it; the sizes are from the makers' datasheets.
- **On the schematic a buzzer, speaker, piezo disc and electret microphone have their own
  symbols**, told by the part's value.
- **The Library answers more names it does not have** (LCD 2004, AO3401, LM338, 2N3055, TDA2030,
  HT16K33, APA102, SCD30 and others) with a part that does the job, and the search knows more
  Turkish words.

### Changed

- **Digits and displays that stand on the board are placed upright**, except on stripboard, a board
  too small for it or a display already standing otherwise on your board.
- **A controller's USB socket is laid out at the board's edge**, so its cable stays off the board.
- **Turkish circuit check messages write volts and amperes with a comma** ("4,5 V"); millimetres
  keep the point.
- **The firmware window's pin map and the sketch comments name the part at the end of a wire**,
  "J1 CS (MAX6675)" instead of "header J1".
- **A fresh layout is turned half round when a display would stand upside down** or a row of LEDs
  would count from right to left.
- **Ready circuits are found by more everyday Turkish words**, such as "müzik", "oyun", "garaj",
  "uzaktan" and "su", and a short word only where a word begins with it.
- **Circuit Blocks are sorted by what they are for:** Light, Motors, Measurement, Around the House,
  Display and Sound, Power and Building Blocks. Blocks you saved before move to the nearest one.
- **Circuit Blocks shows a circuit's parts on a second line under its name**, not in brackets
  after it.
- **A search in Circuit Blocks shows a circuit called by the word before one that only has it among
  its parts**, and *Parts* finds a power terminal for "car battery" or "akü".
- **A search in the ready circuits shows the circuit a word names first**: "park" gives the parking
  sensor before the circuits that only mention it.
- **Searching the ready circuits goes word by word**, with or without Turkish letters, and finds a
  softened Turkish ending: "kilit" finds "Kapı Kilidi".
- **LEDs that belong together are placed in a row**, in order, each with its resistor behind it:
  three or more on a shared net, on pad-per-hole boards. Smaller boards take rows of four or five;
  where no row fits, they are placed as before.
- **The circuit check says what a circuit with nothing powering it needs**: a lone LED and resistor
  now get "Nothing brings power onto the board" with a one-click fix, a relay or MOSFET block says
  nothing switches its transistor yet, and a converter that nothing runs on its output yet.
- **Programs that talk fast to a part without a model no longer make the simulation crawl.** In one
  measured case 14 ms of such a program went from 3.9 s to under 0.1 s on one machine.
- **Beside a 3.3 V controller, 3V3 is offered before 5V**, and a Pico's VBUS or the VIN of an
  ESP32 DevKit V1 or NodeMCU counts as the USB's 5 V while nothing else feeds the board.
- **The board's own test says a relay "clicks"** instead of "on".
- **The smoke-test sketch in *Firmware and Pin Map* asks the same parts in the same way**, needs no
  library but `Wire`, and lists in a comment what it does not try.
- **The simulation window fits the screen**, each slider carries its part's name, and a hint says
  what to touch first.
- **The build guide names a part that is off the board by what it is**, such as "Battery off the
  board, on 2 wires" where it said "Flying leads".
- **A simulated program that waits runs about 3 to 7 times faster**, in `delay()`, `millis()` and
  `digitalRead()` loops, with the same result.
- **Several displays along one edge stand together** beside the board, not the last far off.
- **Programs run faster in the simulator.** On one machine, a second of the parking sensor
  example took 0.19 s of work instead of 1.31 s with something near, and 0.43 s instead of
  2.97 s with it far.
- **The Parts list shows a battery, motor, switch, display or module that stands beside the
  board as itself.** They all had the same picture of wires or pins.
- **A battery of 1.5 to 6 V is drawn beside the board as its AA holder**, one cell for each
  1.5 V; an AA holder with no value has three. An infrared LED is drawn blue-grey and is not lit
  red.
- **The simulator's scope opens on lines that move.** When nobody has picked the traces, a line
  that stands still gives its place to one that moves, so the 555 examples open on the
  capacitor's rise and fall. Numbered nets are listed 2 before 10.
- **Selecting and zooming on the board are faster.** Measured off screen on one example board of
  24 parts (`atmega328-relay`): Select All went from 18.6 to 2.8 ms, a move with everything
  selected from 75 to 57 ms, and a frame while zooming from 71 to 52 ms. Panning close up is
  unchanged.
- **Auto-wire is faster, for the same copper.** Against 0.33.1, one pass over an already placed
  board in processor time went from 4.4 s to 2.6 s for KiCad's `pic_programmer` demo (57
  parts) and from 5.0 s to 2.5 s for `complex_hierarchy` (68 parts). On the small
  `atmega328-relay` example the gain was about a quarter. A later change took one board trial of KiCad's
  `interf_u` demo (24 parts, 110 nets) from 60.8 s to 28.2 s of processor time, with the same
  placement and copper; small boards gain little from it. Wiring both faces of the same demo takes 21.7 s
  instead of 37.7 s.
- **Parts added from the Library and not joined yet stand in rows on the sheet**, in the order
  they were added, instead of one long row and one long column. With 36 parts the sheet is
  shown at about 40 % instead of 17 %, and adding a part no longer moves the others.
- **Parts beside the board, such as a battery or a relay module, stand closer together where
  that shows the board larger.** A 3 x 7 cm board with a 9 V battery and a relay module is drawn
  about a quarter larger.
- **The two ends of a circuit's only battery, jack or power input are named V+ and GND when
  they are wired**, so *Arrange* draws them as supply and ground symbols, the battery's wire is
  red, and on a breadboard they go to the red and blue rails. They were N1 and N3, ordinary
  signals.
- **A sheet arranged with three or more chips goes in rows when one row would be a long strip**,
  so more of it can be read in the window: KiCad's `complex_hierarchy` demo fits at 24 %
  instead of 15 %. Arranging a big sheet is about three times faster, 114 parts in about 12 s
  instead of 40 s on one machine.
- **Trying boards (*Choose a Board*) and auto-placing are faster on big circuits**, with the
  same result. One board trial in one process, in processor time, measured during 0.34 work: `complex_hierarchy` (68
  parts) went from 36 s to 25 s and `pic_programmer` (57 parts) from 38 s to 33 s; `royer1`
  (17 parts) is about the same.
- **An arranged sheet names a net at its pins instead of drawing a wire longer than 250 mm.**
  On KiCad's `interf_u` demo, whose sheet had wires up to about a metre long, arranging went
  from 15.6 s to 0.9 s, time the window stood still for when the board was opened. The shipped
  examples' sheets are unchanged.
- **A connector with 25 or more pins is arranged on the sheet as a block of its own, with its
  parts beside it**, like a chip, instead of being stacked down the sheet's edge. The sheet of
  KiCad's `interf_u` demo goes from 493 x 1006 mm to 589 x 602 mm.
- **The 3D view and the build guide's step pictures are drawn faster**, the empty board being
  built once and kept. On one machine the 82 step pictures of the `atmega328-relay` example took
  9.6 s instead of 16.0, and the 72 of `led-heart` 7.6 s instead of 13.7; the pictures are the
  same.

### Fixed

- **A damaged or hand-edited `.perf` file with an absurd number in it no longer freezes the
  window.** It is refused, with the place in the file named. A board can have at most 1000
  columns and 1000 rows, in a file and through the MCP server; the window offers up to 300.
  Something drawn more than 5 m away on the schematic is left out with a warning, and the rest
  opens.
- **A part deleted from the board is not given a place on the sheet by *Arrange*.** The saved
  file then opened with a warning about a symbol that is not in the document, and the part's
  wires were drawn right across the sheet.
- **An imported KiCad part with no matching package is guessed closer to what it is.** A valve,
  a transformer, a motor, a lamp, and a switch with 3 or with 5 or more pins (not a DIP switch)
  come in on flying leads; a valve or transformer was guessed as a DIP and a motor as a
  resistor. A fuse, a buzzer, a two-lead varistor and a crystal called X1 come in as those
  parts. The import review still marks each as a guess.
- **An imported KiCad part whose pins are letters can be wired**, such as an audio jack's R, S
  and T, a USB-C socket's A5 or a mounting pin MP. The pin did not exist on the guessed part,
  and the circuit check reported it with nothing to be done. It gets a number here, with its
  KiCad name written on the part, and keeps it when the file is imported again. A chip with
  more than 40 pins comes in as a two-row pin header with a pin for each, a stand-in and not
  its package.
- **A chip from a KiCad netlist keeps the names of the pins wired to nothing.** They were
  blank; the same chip from the `.kicad_sch` had them.
- **SPICE part names such as `Q2N3904` and `D1N4148` are recognised** as the catalog's 2N3904
  and 1N4148.
- **An LED numbered D1 with an unknown package no longer comes in as a rectifier**, nor a
  transistor called T5 as a DIP-8. MPSA42, 2SC2240, BS250 and similar are drawn as transistors
  by their part number.
- **The program could end with an access violation while the theme was being applied**, if a
  closed window was cleaned up at that moment.
- **What a KiCad import has to say is one line a thing, the most serious first.** One line a
  part filled the box, and hid what would be wired wrongly.
- **The simulator gives a battery the voltage its value says.** "5", "3xAA", "CR2032",
  "18650", "2S LiPo" and "3,7" were all a 9 V battery. An "AA holder" with no count is taken as
  4.5 V, and a bare number on a barrel jack is read as its size, not its voltage.
- **An imported KiCad part is never guessed as a package with fewer pins than the netlist
  wires.** An amplifier called A1 with four pins was a resistor, which stopped the Circuit step.
- **A transistor the catalog does not know is drawn as NPN, PNP, N-channel or P-channel** when
  KiCad's symbol name or description says which and its three legs are named. It was a plain
  box.
- **A battery whose value states a voltage other than 9 V is drawn beside the board as a box
  with its value**, not as a block with "9V" on it.
- **A KiCad import leaves out a mounting hole, fiducial or logo wired to nothing**, and says so.
  It came in as a one-pin header, whose pin the window went on asking to have connected.
- **The notes on why an imported footprint was not matched are in Turkish and Chinese too.**
- **A package guessed for an imported part has every pin the netlist names.** A chip wired on
  pins 1 and 20 was a DIP-8, and so was a six-pin connector.
- **A guessed capacitor with a polarized symbol, or of 10 uF or more, is an electrolytic with
  its plus marked.** It was a disc with no polarity. A test point is guessed as one pin, and a battery or a speaker as
  two wires.
- **A KiCad terminal block of a 5.00 mm pitch is guessed as a screw terminal**, not a pin
  header; a SIP resistor array as one row of pins, not a DIP-14; and a simulation's voltage or
  current source as two wires off the board, not a resistor.
- **A coil imported from KiCad with no footprint comes in as an inductor**, not with a
  resistor's body and symbol, and **a battery or a DC source as a battery with its voltage**, so
  the simulation has a supply. A source that states only an AC or other signal is two wires off
  the board. A barrel jack with no matching footprint comes in as a panel jack on two wires, so
  it is a supply too.
- **A value in a `.kicad_sch` that names another field, such as `${SIM.PARAMS}`, shows that
  field's text.**
- **Picking a part on the sheet lets go of parts still selected on the board**, so a key such
  as *Delete* or *L* no longer reaches a part you were not looking at.
- **A regulator is no longer reported as starved while its capacitor runs empty** after the
  power is switched off in a simulation.
- **The `led-heart` example's capacitor no longer stands in front of the Nano's USB socket.**
- **On the sheet drawn for you, a wire no longer runs through a supply's name** on a connector
  with a supply right under a ground (GND, VCC, SDA, SCL), and *Arrange* no longer draws that
  ground and supply on top of each other.
- **A four-pin GY-BME280 is no longer reported as over its voltage on 5 V.**
- **`--headless` counts a placement's DRC errors without the old wires.**
- **A part that brings its own resistor no longer takes the reference of a deleted part** whose
  wires are still in the circuit.
- **A display a sketch resets a second time is no longer said to stay off** while bytes arrive.
- **A sensor or driver that only takes a supply no longer counts as what brings power onto the
  board** in the circuit check.
- **Modules without a model on a cable are listed as not simulated**, such as a micro SD,
  PCA9685, MAX98357 or TMC2209; nine of them were left out of the list.
- **"Bring the Power In" joins the "-" pin of a servo or a sensor board to ground too**, not only its
  "+", and the circuit check reports a "-" left open.
- **The board test's OLED picture is the right way up** as most modules stand.
- **"Nothing brings power onto the board" no longer comes up when power comes in through a diode
  bridge or diodes.**
- **A controller added to a board fed from a 7 to 12 V terminal now gives the 5 V parts their
  supply**, not only taking the terminal at VIN.
- **The LM317 ready circuit gives more when its knob is turned up**, not less; it has a 2k trimmer
  instead of 10k and is told 12 V comes in.
- **A motor's M and the minus of a battery or jack stay upright on the schematic** when the
  symbol is turned.
- **A logic chip whose ground wire is missing no longer brings the simulation almost to a stop**
  (74HC00, 04, 14, 86 and 595, CD4011, 4093 and 4017, with their other pins held high).
- **A counter or shift register in the simulation no longer counts a clock that is already high
  as the power comes on**; a counter could begin at 1.
- **Two parts that only touch are no longer reported as overlapping**; before, it depended on the
  holes they stood in.
- **A program that reads a logic chip very fast no longer gets each bit one place late.**
- **A program reads a pin tied to ground as low** in the simulator.
- **The build guide and the lists call a buzzer, trimmer, humidity sensor, light sensor or
  display by what it is.** Nineteen of these bodies all read "Custom part, 2x1 pins,
  12x12x9.5 mm".
- **Searching for an LED finds the 5 mm one first, and "red led" no longer finds the infrared
  one.**
- **The parts search finds what was typed**: "male header" no longer finds female ones, "1/4W
  resistor" and "ic socket" find something, and "1k" places a resistor even with a reed switch
  already on the board, where it placed the switch's body.
- **A flasher with a transistor in backwards no longer stops the simulation** with "could not
  follow the circuit".
- **The current shown on the copper adds up on a board that has just switched.**
- **A battery drawn on solder-wire pads in KiCad keeps its plus and minus, and its battery
  symbol,** when the netlist is imported.
- **A resistor written "10,000", "10.000" or "10 000" gets the colour bands of ten thousand
  ohms**, on the board and in the build guide. The first two had the bands of a 10 ohm part and
  the third none. A value followed by a tolerance or wattage, such as "10k 1%" or "10k 1/4W",
  gets its bands too.
- **The simulator reads "10,000", "10 000", "10.000" and "10 kilo ohm" as ten thousand ohms,
  and "2,200uF" as 2200 uF.** It took them for 10 ohms and 2.2 uF without saying so.
- **A value or name holding an invisible control character, pasted in with the text, no longer
  spoils the schematic export.** No program opened the SVG and the PDF failed; those characters
  are now left out.
- **`--headless` no longer stops at the pinout card of a part with a slash in its name**, such
  as `SW1/2`; the slash is written as `_` in the file name.
- **"Show", offered after a part moves to another board, goes away with its message.** After
  *Undo* it stayed, and gave an error once that board was undone too.
- **Right-click menus and one-off dialogs no longer stay in memory after they close.** Each
  dialog used to hold its memory for as long as the window was open, about 0.8 to 3.6 MB an
  opening in the five measured.
- **A power terminal on a regulator's output is taken as where power goes out.** The simulator
  ran it as a second supply, so a 7805's rail read 9 V with no warning. A plain connector on a
  battery's rail is no second supply either.
- **Several symbols deleted from the sheet are one undo step**, and *Edit > Delete* also takes
  a selected wire, loose wire or port there.
- **With the schematic in sight, select all, copy, paste, duplicate, delete, fit and zoom no
  longer act on the board behind it.**
- **Exported tables open as columns in a spreadsheet where the decimal mark is a comma** (a
  Turkish, German or French Windows), with their letters intact: the parts list, the cut list,
  saved traces and the project folder's copies. The MCP server and `--headless` still write
  commas and points.
- **The SPICE netlist writes a battery, or a jack with a stated voltage, as a voltage source.**
  It was a stub, so the circuit had no source in it. With no voltage stated it stays a stub,
  with a comment that says how to give one.
- **A potentiometer is its two track halves in the SPICE netlist**, with its turn as a
  parameter (`turn_RV1`). It was an empty stub.
- **A SPICE netlist with a part named like a net, or with two parts of one value and different
  pin counts, loads in ngspice.** A RESET button on a RESET net could stop the whole file from
  loading. Such stubs now carry their pin count in the name.
- **The board is fitted again when what stands beside it outgrows the view.** Its bottom rows
  were left under the tool bar.
- **Facing pin names inside a chip no longer run into each other** in a small window ("TRIGOUT"
  on a 555).
- **An export of one file no longer says "with 0 other files".**
- **Deleting the last pin of a net takes the net too**, unless it has a voltage, a current, a
  port or copper. An emptied sheet no longer reports nets with no pins.
- **The build guide's last page says, for each check still open, which holes to touch and what
  the meter should read.** Both were only in a tooltip there.
- **"Jumper passes under" is no longer said about a part mounted off the board**, such as a
  battery or a motor, which has only its wires' ends on the board.
- **A jumper that runs under a part on a breadboard is told to be pushed in first.** The guide
  said to solder it.
- **"5V power", "12V adapter" and "güç kaynağı" find the power inputs in the Library**; they
  found nothing. "screw terminal 2" or "pin header 4" finds that terminal or header first.
- **On the schematic, the names along a symbol's top and bottom no longer run into one
  another** at the zoom a sheet opens at. An Arduino Nano read "VIN+5V3V3" and "GNDGND".
- **Typing "wire" or "IC socket" in the Library says how each is had:** a wire is drawn with
  *C*, and the guide says when to fit a socket. "op amp" finds the op-amps before the
  microphone amplifiers.
- **A circuit drawn with one pin on +5V and one on GND runs**, where nothing else feeds it. The
  simulator said nothing powers it.
- **A supply's current and a part's heat are right from the first moment** of a simulation,
  instead of climbing from nothing.
- **After *Enter* in the Library with the sheet in front, the hint says to press C and join the
  pins**, instead of to click a hole.
- **"push button" in the Library finds the 6 x 6 mm button with its named legs**, not the
  bare package, which has no pin names.
- **The Circuit step says to press C before clicking two pins** on the sheet. Under the arrow
  tool, two clicks only picked the parts.
- **The build guide says when to plug in a module that sits on header strips**, such as an
  Arduino Nano. Its step said the module plugs in last, after the power-up checks, and no later
  step ever said to do it. The guide now ends with it: measure the supply at the empty strips,
  switch off, plug the module in with pin 1 at the hole named, and switch on again.
- **The guide asks for ICs to be fitted only on a board that has some.**
- **A pin named after its net is printed once** in the guide's checks, not as "(GND) (GND)".
- **A file double-clicked in the file manager says which parts of it were not understood**, as
  *File > Open* does.

## [0.33.1] - 2026-12-27

A small fix release for what a first try of 0.33.0 turned up: KiCad files read
wrongly, a push button drawn wrongly on the sheet, finding a part, opening a KiCad netlist from
Home, installing from PyPI, a simulation that could freeze its window, and sketches that use a
library of the Arduino IDE's.

### Fixed

- **A `.net` file from KiCad 10 wires a transistor and an LED to the right legs.** KiCad 10
  writes a pin's name with its number (`E_1`), and the app no longer matched it: a transistor
  drawn with a symbol whose pin order differs from the real part (a BC547 on `Q_NPN_EBC`), and
  an LED such as `LED1` with a guessed package, were wired to the wrong legs without a word.
  Import such a file again and compare the board with it. A `.kicad_sch` import was not
  affected.
- **Importing a KiCad schematic (`.kicad_sch`) reads its wiring as KiCad does.** A symbol both
  turned and mirrored had its pins swapped, so a diode came in backwards; a symbol edited in its
  own schematic could come in with no connections; hidden supply pins were left open; nets on a
  bus were lost where it went into a sub-sheet; power flags whose reference does not start with
  `#FLG` were one net, a short between supply and ground; a name with a slash could become two
  nets; and parts excluded from the board came along. If you imported a `.kicad_sch`, import it
  again and compare the board with it. A `.net` import was not affected, except that a slash
  was shown as `{slash}`.
- **The sheet draws a push button by the legs that are joined inside it.** The 6 x 6 and
  12 x 12 mm buttons were drawn with pins 1-2 and 3-4 as the joined pairs, and in the part it
  is 1-3 and 2-4: a circuit wired left to right across the symbol was a button always pressed.
  Check a board wired from such a sheet.
- **The simulation window no longer freezes on a 555 whose timing capacitor is not joined**, as
  when C1 of the NE555 example was turned round with the simulation open. It stood still for
  several seconds (13 s measured); it now answers in about 0.2 s and the circuit runs on.
- **A sketch that uses a library which comes with the Arduino IDE compiles in the simulation
  window.** With Servo, LiquidCrystal, SD or Stepper it stopped with "No such file or directory",
  though the IDE compiles it. Tried on Windows with those four.
- **Searching the library for a kind of part finds that kind first.** *Enter* on "button"
  placed a coin cell holder. A round number from 100 up, such as 220 or 4700, is taken as a
  resistor of that many ohms, and the part gets it as its value. A second part taken from the
  catalog keeps its value and pin names.
- **Importing a KiCad netlist while Home is in front shows the circuit on the whole window**,
  whether the file is dropped or picked from the menu. Home stayed, with the sheet squeezed
  beside it. The same for a panel opened from the menu bar itself (*Alt* and a letter, or a
  Mac's menu bar).
- **An install from PyPI carries the example boards**, so Home has its cards and the tour
  starts. The `uv`, `pipx` and `pip` install of 0.33.0 had none; the installers always did.
- **File > Open Example lists the example to start with**, first. It was missing there and from
  the command search.
- **`perfboard-studio-mcp` without the `mcp` extra says what to install** instead of ending in a
  traceback, and the KiCad import dialog counts its notes in words.
- **The tour no longer says Auto-wire lays solder first.**

## [0.33.0] - 2026-12-25

**Also new since 0.31.0:** 0.32.0 went to PyPI only, with no installers, so this is the first release with installers
to carry its changes. In short (the full list is under 0.32.0 below):

- **Firmware Pin Map and starter code** from the netlist (`pins.h`, an Arduino `.ino` smoke
  test, MicroPython `pins.py`).
- **Split 2D + 3D** view (`Ctrl+Shift+3`), a live preview and presets in *Custom Part*, and
  clearer guides while drawing wire by hand.
- **New 2D part artwork, library icons and 3D materials and lighting**, and a refreshed Home,
  schematic and Build Guide.
- **Saving keeps the previous file** if it fails part-way (a crash or a full disk).

### Added

- **Simulate the board before you solder it** (*Circuit ▸ Simulate…*, `F9`). Runs the board as
  it is wired, where a missing wire is an open and a bridge is a short, or the circuit as it
  is drawn. LEDs light on the picture of the board, buttons and switches work, a scope shows
  up to four traces, and it warns of over-current, over-heating, reversed parts, a relay with
  no flyback diode and more. Models are typical parts; a part with no model is listed with
  the reason.
- **The simulator runs ATmega328P programs** (Nano, Pro Mini, bare DIP-28, Uno shields): a
  `.hex` directly, or an `.ino` compiled by an installed Arduino IDE, with a serial monitor,
  and two boards talk over their serial lines. ESP32, RP2040 and other chips do not run a
  program; nothing answers on I2C and SPI is master only. It runs slower than real time:
  on the one machine it was measured on, an Arduino example at between about half and three
  quarters of it, depending on the board and on what else the computer is doing.
- **Measure on the simulated board:** click a hole for its voltage, set two cursors on the
  scope, and save the traces as CSV.
- **More parts simulate:** DC motors, small servos, the L293D family, the LM386, the 4051 and
  the 4066. Most part limits were checked against makers' datasheets, and wrong ones
  corrected.
- **The simulated board is live:** its copper is coloured by voltage and dots run along it the
  way the current does, faster for more (*Show current* turns it off). Pointing at a part
  reads its voltage, current and power, and clicking it finds it in the lists. A part over a
  limit carries a red mark and one that is not simulated a question mark, and an LED soldered
  in the wrong way round is told of.
- **Blink Test:** a board with a microcontroller can be seen working before it has a program.
  Every pin that turns something on goes on for half a second and off for half; pins with a
  button or a sensor are left alone.
- **A *Simulate* button on the board and on the schematic**, besides the *Circuit* menu and
  `F9`.
- The solver's arithmetic is checked against ngspice on twelve circuits. No result has been
  compared with a real board.

### Changed

- **An update's download is drawn as light running along a board's traces**, in the strip
  and on Home, with the percentage, speed and time left, turning green once the file is
  verified. The download is done by the version you already have, so you will first see this
  with an update *after* 0.33.0.

- **The build guide prints with boxes to tick**, its pictures beside the words and no heading
  left alone at the foot of a page: the 555 example's guide went from 22 pages to 17.
- **The HTML build guide is readable on a phone:** pictures and words take the full width and a
  step's tag sits over its title.
- **Panning the board is faster**, about a quarter on a full board.
- **The 1:1 sheet's heading is readable**, and a board that does not fit A4 goes to A3, or
  past that to a page made to its size, instead of losing its edges.
- **The schematic's PDF and PNG print their text at the size it was written**, and larger
  where there is room.
- **The window:** on the schematic a part's name and value no longer sit on the lines; a long
  part name takes two lines in the library; a circuit block is previewed as the sheet it
  becomes; the Properties panel keeps one width and its actions look like buttons; a window
  made bigger gives the new room to the board rather than the parts list; Design Summary
  shows every net; and the command search shows each command's menu icon.

### Fixed

- **Worker processes no longer stay behind a program that was ended.** If Perfboard Studio
  crashed or was ended from Task Manager while *Place on the Board* was working, its four worker
  processes, about 27 MB each, stayed until the computer was restarted. Now they end with it.
- **Selecting a part on a stock board no longer raises an internal error** each time the board
  is redrawn.
- **Design Summary scores one board of several on the whole circuit.** It marked a board down
  for the parts on the others: a finished two-board example scored 28 out of 100.
- **Pinout cards** are drawn without black frames or a chip's notch outside its body.
- **Notices no longer cover the button at the top** when the schematic, the 3D view or the
  guide is in front.
- **A saved layout with the library across nearly half of the window is put right** on a laptop
  screen (1280 to 1440 px) too, not only at 1920; a library dragged wide on purpose is kept.
- **A board or KiCad file that does not open says what is wrong with it and what to do**, in
  the window's language; it was the parser's English. Double-clicking such a board shows the
  message, where the installed Windows app did nothing at all.
- **An export or a save that fails says why** (the file open in another program, a full disk,
  a folder that is gone) and names the file.
- **The notes after a KiCad import**, the warning that a part's pins do not match among them,
  are in Turkish and Chinese too.
- **The guide asks for a drill only when there is a hole to drill.**
- **The schematic export dialog starts a drawing's revision at 1**, not at the program's
  version.

- **The relay in two examples was wired by another relay's pin order.** In `nano-relay`
  (since 0.22.0) and `relay-and-supply` (since 0.24.0), 12 V went to the common contact and
  one end of the coil to the load terminal, so a board built from either would never have
  switched. Both are wired by the SRD relay's own pins and placed and routed again. **If you
  started from one of them, check the relay's connections before building.**
- **Symbol places on every board but the first survive reopening.** In a project of several
  boards, where the symbols of the other boards stood on the sheet was dropped when the file
  was opened again.
- **Firmware and Pin Map matches the board it was read from.** Only microcontrollers are
  detected (an LCD, an EEPROM or an I/O expander no longer passes for one); XIAO and ESP32
  pin numbers are the ones the board is wired to; an LED gets the level that lights it; a
  header or module line is left an input, where driving it low could short a sensor's
  output; an ICSP header needs its reset line too; MicroPython reads analog pins as each
  board does; typed names can no longer break the code; and a file that cannot be written
  is reported.
- **Circuit blocks and the pin map's last column follow the interface language** (Turkish,
  Chinese), in the status line and *Undo* too, and the relay driver block places a real SRD relay with its coil driven.
- **Resistors of three significant digits show the right colour bands**: 4.75k was drawn as
  4.8k. The *8 mm LED* quick preset in *Custom Part*, which made no part, is gone.
- **Numbers that are not finite (NaN, infinity) are refused** by the command that would set
  them, instead of leaving a document that could not be saved; and a file holding a
  conductor with no holes is refused on opening rather than failing in the build guide.
- **A narrow Build Guide panel keeps room for the step's picture.** Its buttons stood one
  under another; they now share lines.
- **Layout and wording in the window:** the rows of the Settings list no longer overlap;
  column letters no longer run together above a wide board when zoomed out; the empty
  schematic's words no longer start under the tool rail in a narrow window; the panel tabs
  and the problems bar line up with their panels; Turkish uses one word each for a net, a
  pad, a part and a package; and Chinese lists no longer show an access key's letter.
- **Shortcuts pressed on Home go back to the board first:** `Ctrl+1` to `Ctrl+8` and the
  like no longer open a panel beside Home, and `Ctrl+Shift+3` works from anywhere.
- **In a Chinese window the OK and Cancel buttons are Chinese.** In a narrow window the
  problem list keeps its *Details* column, and the simulator's window can be made narrow
  without cutting off its buttons.

## [0.32.0] - 2026-12-24

### Added

- **Firmware Pin Map & Starter Code generator.** Auto-detects onboard MCUs (`Arduino Nano`,
  `ATmega328P`, `ESP32`, `ESP8266`, `ATtiny85`, `Raspberry Pi Pico`, `STM32`, and more),
  traces connected peripherals across the netlist, verifies programming-header readiness
  (USB / FTDI / ICSP) for bare MCUs, and generates copyable/exportable `pins.h`, Arduino
  `.ino` smoke-test sketches (with direct IDE folder export), and MicroPython `pins.py`
  (*File ▸ Export ▸ Firmware and Pin Map…* and the Build Guide finish bar).
- **One-click Side-by-Side 2D + 3D Split View (`Ctrl+Shift+3`).** Dedicated
  `Split 2D + 3D` toggle on both the 2D canvas toolbar and the 3D panel footer cleanly
  splits the 2D board and live-updating 3D viewport side by side without squeezing the
  Properties panel or resetting side docks.
- **Live 2D Preview & Quick Presets in Custom Part dialog.** Rebuilt *Custom Part* into a
  two-column footprint wizard with a live high-DPI `BoardScene` perfboard preview showing
  real package art and typed pin names, one-click engineering presets (`DIP-8/14/16/20/28W`,
  `SOIC-8/16`, `TSSOP-20`, `2×15`, `2P/3P/4P/6P`, and more), dimension/grid chips, and a
  copyable monospace ID bar.
- **Target-Net Pad Beacons & Live Wire HUD.** Manual conductor drawing now highlights all
  valid destination pads on the active net, confirms target-pad lock with an emerald double
  snap ring, previews rounded wire bends with an elbow pivot dot, and displays a compact
  live length/net readout pill beside the pointer.

### Changed

- **Bespoke 2D component vector art & redesigned Parts Library icons.** Replaced jagged mesh
  projections for core through-hole archetypes with resolution-independent vector artwork
  (`ui/partart2d.py`), upgraded screw terminals to 3-zone Phoenix blocks, and redesigned all
  25 Parts Library component icons (`ui/icons.py`).
- **2D & 3D perfboard, wire, and studio lighting overhaul.** Added FR-4 fiberglass
  micro-weave and phenolic grain, milled raw laminate edges, solder-mask clearance moats,
  plated through-hole barrels, raised 3D pads, feathered wire contact shadows,
  component-clearance wire arching, dual-softbox studio IBL lighting, radial vignette
  backdrop, and frosted-glass 3D pin labels.
- **Home screen, Schematic view, Build Guide, and UI chrome polish.** Upgraded Home with
  sidebar icons, elevated Hero banner with metadata chips and emerald workflow progress
  connectors, and `Start here` pill badges; upgraded Schematic with precision dot/crosshair
  grids, rounded shaded IC/module bodies, and crisp tinted net flags; refined Build Guide
  framing and converted the 3D panel footer into a compact two-row bar.

### Fixed

- **Atomic `.perf` saves (#24).** Window Save, file autosave, Save Project, and MCP
  `save_document` now write through `ui/atomicfile.write_text_atomic` (hidden temporary
  file + `fsync` + `os.replace`, with in-place fallback when a rename is refused), so a
  crash or full disk keeps the previous saved file intact; file autosave also re-arms
  the Qt file watcher after replacing the file.
- **Schematic power and ground rail label colours.** Rail labels (`+12V`, `+5V`, `GND`) now
  render in bold matching rail-class colours (power orange / ground slate) instead of
  signal blue.
- **Workspace layout split stability & Build Guide initial sizing.** Fixed Qt tab-group
  `splitDockWidget` nesting when switching between tabbed and side-by-side layouts, skipped
  empty-bounds actors from System 3D pick ownership so multi-board hit-testing centres on
  real board geometry, and ensured the Build Guide canvas repaints cleanly on first display
  (`showEvent`).

## [0.31.0] - 2026-12-21

### Added

- **The STEP model carries each part's own 3D model.** A part is written as the shape the
  3D view draws -- a terminal block with its screws, a TO-92 on its legs -- instead of the
  box or cylinder DRC measures, so the board looks in a CAD program the way it does on
  screen and a lid checked against it is checked against the part. Every model is a closed
  faceted solid, never a surface: the view's actors are welded per part and split into
  pieces joined across their edges (shells touching only at a corner are two solids,
  not one a CAD program splits), a piece that does not close is written as its convex hull, and a
  heavy one is thinned while its box stays within 0.05 mm. A board's file is a few
  megabytes and imports in seconds. The MCP `export_step` lists the parts written as a
  model in `modelled`, and still writes envelopes with `envelope=true`.
- **DRC, LVS, and ERC Quick Fixes.** Selecting a finding leaf row in the Problems drawer now
  surfaces one-click remediation buttons (reinforce trace, insulate wire, swap pins, remove
  floating conductor, thinner AWG, and inline *Set Value…* for missing component values) as
  well as matching context-menu actions.
- **Reusable Circuit Blocks (Snippets).** Nine ERC-clean built-in subcircuits plus saving,
  editing metadata (name, category, description, tags), deleting, and inserting user-defined
  blocks as a single undoable `snippet.insert` command. The browser uses a native
  Settings-style sidebar and renders a vector schematic mini-preview on schematic paper.
- **Board Analytics & Design Summary tab.** Added a *Design Summary* tab inside *BOM and
  Wire Summary* with design health score, dimensions, DRC/LVS/ERC summary, wiring totals,
  hole utilization bar, conductor breakdown, net electrical resistance/drop/loss/AWG
  estimates, and Markdown summary copy.
- **Visual Undo/Redo History timeline.** Modeless History dialog with a quiet vertical
  timeline rail, step numbers, search filtering, Undo/Redo buttons, and one-click jump to
  any state.
- **Direct KiCad Schematic (`.kicad_sch`) importer & review wizard.** Imports KiCad 6/7/8/9
  schematics directly with hierarchical sub-sheet loading, per-sheet local label isolation,
  `(extends ...)` derived symbols, `(instances ...)` reference/unit overrides, `(bus ...)` /
  `(bus_entry ...)` merging, and an interactive symbol-to-package mapping review dialog
  (*Show guessed only*, *Apply change to matching parts*).
- **3D view controls, Net Spotlight, Workspace Layouts, Library Favorites & Recents.** Added
  smooth 3D camera presets (`Iso`, `Top`, `Bottom`, `Front`, `Side`), X-Ray bodies, and
  enclosure height-limit ceiling plane; `H` Net Spotlight across 2D/schematic/3D; interactive
  `%` zoom indicator and workspace layout presets; Library Favorites and Recently Used
  groups persisted in settings; and search, remaining-only filter, theme toggle, and phase
  jump bar in the offline HTML build guide.

### Changed

- **Unified native UI design language across all dialogs.** Aligned *Design Summary / BOM*,
  *Circuit Blocks*, *History*, and the *KiCad Import* review dialog with the window's calm
  `Settings` and schematic aesthetic (open surface layouts, hairline separators, sentence-case
  headings, quiet selection fills, and native schematic-paper previews) with zero inline
  stylesheet overrides.
- **Modularized `MainWindow` internals.** Extracted `DrcPanelMixin` (`ui/drcpanel.py`),
  `Viewport3DMixin` (`ui/viewport3d.py`), and `LibraryPanelMixin` (`ui/librarypanel.py`)
  from `ui/main.py` while keeping startup free of VTK/numpy imports.
- **Large-board responsiveness.** Cached the schematic input signature to skip redundant
  `build_schematic()` rebuilds on board-only edits, and added adaptive 3D refresh debouncing
  (150–450 ms).

### Fixed

- **Non-UTF-8 files and deeply nested S-expressions now report errors instead of
  tracebacks (#23).** MCP `open_document` and `import_netlist` now catch
  `UnicodeDecodeError` and report `"not UTF-8 text"` as a `SessionError`, and
  `parse_sexpr` enforces a 256-level nesting limit (`MAX_DEPTH`) that raises
  `SExprSyntaxError` (`ValueError`) instead of `RecursionError` for malformed `.net` and
  `.kicad_sch` files.
- **DRC now measures parts as tall as the 3D view draws them.** Some parts were drawn
  from KiCad's model taller than the height the design rules checked: a screw terminal
  by 3.8 mm (13.8 mm, not 10), a TO-92 and the round LEDs standing on their legs by 2–3.5
  mm, the 5 mm film capacitor by 4 mm, the DO-35 / DO-41 diodes and disc capacitors by a
  fraction of a millimetre. A part under a raised module or a lid could pass DRC while
  colliding on screen. Each now takes its model's top as its height, and a test holds every
  part drawn from a model under the height DRC measures. A diode drawn without its model
  stands its barrel off the board to the same height, as the STEP envelope already did.
- **The STEP model no longer draws one wire post inside another.** Two lifted wires soldered
  in one hole each brought a post down to it, the same post twice or a short one inside a
  tall one, and Inventor dropped the inner solid on import. A post another one in the same
  hole and face holds is no longer written.
- **Problems bar clipping, theme refresh, and dialog polish.** Narrow windows now hide the
  trailing board/side label in `ProblemsBar` cleanly on resize; Quick Fixes resolve from
  leaf finding rows; Net Spotlight refreshes 3D on net change; 3D camera presets cancel
  in-flight animations cleanly; live theme switching refreshes open Analytics, BOM, and
  History dialogs; and *Recently Used* parts track board placements and render at the top
  when no favorites exist.

## [0.30.0] - 2026-12-16

### Added

- **PCB Fabrication Files export (Gerber X2 + Excellon drill ZIP, #22).** *File ▸ Export ▸
  PCB Fabrication Files (Gerber)…* turns the placed parts and wiring of the board in front
  into a fab-ready 2-layer through-hole PCB archive (`F_Cu.gtl`, `B_Cu.gbl`, `F_Mask.gts`,
  `B_Mask.gbs`, `F_Silkscreen.gto`, `B_Silkscreen.gbo`, `Edge_Cuts.gm1`, `PTH.drl`, plus
  `NPTH.drl` when mounting holes are present) ready to upload directly to JLCPCB, PCBWay, or
  OSH Park. Conflict-free perfboard paths keep their face, while crossing or over-pin wires
  are routed cleanly across both copper layers on a half-pitch grid with plated vias so the
  fabricated PCB has no shorts. Also written by `--headless` (`board_gerber.zip`) and
  exposed in the MCP server as `export_gerber` (74 tools total, needing neither Qt nor GL).

### Changed

- Updated the draft winget and Scoop manifests to the signed `0.29.0` Windows installer.

## [0.29.0] - 2026-12-04

### Added

- **Arduino Nano LED Heart example (`examples/led-heart.perf` / `.net`).** Twelve 5 mm blue
  LEDs arranged in a symmetric heart above a horizontal Arduino Nano on a 7 × 9 cm board,
  with twelve upright 330 Ω current-limiting resistors, a `MODE` push button, a `5V IN`
  header, and a 100 µF decoupling capacitor — ERC-clean, LVS-clean, 0 DRC errors, and
  registered on the Home page (EN / TR / ZH).
- **Battery-powered 555 + 4017 LED Heart example (`examples/led-heart-555.perf` / `.net`).**
  A microcontroller-free LED heart chaser on a 6 × 8 cm board: an NE555 clock with a
  100 kΩ speed potentiometer drives a CD4017 decade counter chasing ten 5 mm red LEDs in a
  heart, powered by a 9 V battery clip behind an SS-12D00 slide power switch (0 ERC
  findings, 0 DRC errors, LVS-clean, EN / TR / ZH).

### Changed

- **2D board visual overhaul for cleaner EDA legibility.** Deepened the FR-4 green and blue
  solder masks with a softer satin HASL pad finish, milled mounting-hole collars, and
  metallic-gradient edge fingers so empty pads no longer visually overpower components and
  wiring; recessed far-side copper (`FAR_SIDE_OPACITY = 0.54`, softer outline) for clear
  front/back hierarchy; upgraded near-side solder traces, domed joints, and lifted insulated
  wires; replaced hard-edged component sheen bands with smooth cylindrical and spherical
  gradients (including shaded resistor colour bands, glossy LED lenses, and 3-step contact
  shadows); added a subtle workbench dot grid behind the board; and refined net flags and
  pin-name tags.
- Updated the draft winget and Scoop manifests to the signed `0.28.0` Windows installer.

### Fixed

- **Schematic auto-layout keeps multi-hub blocks separate and wraps tall columns.** In
  `schlayout.py`, laying out a second hub (such as `U1` beside `U2` on `led-heart-555`) now
  shifts the whole hub block right of the previous block instead of letting its left-side
  columns collide with the prior hub's right-side parts; tall columns of six or more parts
  (such as the ten LEDs on `led-heart`) split into balanced interleaved sub-columns so the
  sheet stays landscape.
- **Net flags on the solder side no longer collide with component references or duplicate nearby.**
  `NetNameLayerItem` now avoids settled component reference labels and board notes, and spaces
  repeated flags for the same net at least 130 px apart when zoomed in.
- **Documentation and packaging metadata consistency.** Synced all three READMEs to list all
  nine finished examples (including `led-heart` and `led-heart-555`), fixed the schematic
  shortcut (`Ctrl+2`) and current boardfit/guide numbers in `examples/ne555-blinker/README.md`,
  updated `SECURITY.md` supported versions, aligned Python install instructions on
  `uv tool install` / `pipx`, and added `Chinese (Simplified)` and `Python 3.14` trove
  classifiers in `pyproject.toml`.

## [0.28.0] - 2026-12-02

### Added

- **File ▸ Export ▸ Board Image (PNG).** The side of the board in view as a picture, drawn
  as the 2D view shows it, with what *Show on the Board* turns on, but whole, at 12 pixels a
  millimetre, and without the panels, the selection, the hover or the problem markers. The
  name it suggests says the side, as the 1:1 sheets do.
- **2D Board Align & Distribute (*Edit ▸ Align on Board* and board context menu).** Line up
  selected board components along their left, right, top, or bottom pin edges, or evenly
  distribute three or more parts horizontally or vertically on the hole grid in a single undo
  step (with visual left/right respected on the solder side).
- **MCP `export_netlist` tool (73 tools total).** Agents can now export the whole circuit as
  KiCad (`.net`) or SPICE (`.cir`), either returned inline as text for simulation/inspection
  or written to a path, with no Qt or GL dependency.
- **Printed numbering as hole addresses (Issue #16).** Under *Board ▸ Design the Board… ▸
  Legend and text*, boards with a unique custom legend (such as `1–46` across and `A–L`
  down, or doubled letters `AA, BB, CC…`) can now opt into *Use printed numbering as hole
  addresses*: rulers, status bar hover readout, DRC/LVS messages, build guide steps, and
  `parse_hole` / MCP tools all speak the board's own printed addresses (persisted as
  `board.labels.useAsAddresses`, omitted when `false`).

### Changed

- **Several parts mirror as one piece.** Pressing `M` over a selection of several parts now
  mirrors the group horizontally about the middle of its pins in one undo step, keeping the
  parts' layout intact (matching `R` / `Shift+R` group rotation) rather than mirroring each
  part about its own pin 1.
- **The P-channel MOSFETs say how to wire them as reverse-polarity protection.** The
  IRF9540N's, IRF4905's and IRF9Z34N's check named only the high-side switch; it now also
  says drain to the input and source to the load, the way round in which the body diode
  conducts while the supply is connected correctly.
- **Several parts turn as one piece.** R and Shift+R over a selection of several parts turn
  the group a quarter turn about the middle of its pins, each part keeping its place
  relative to the others, where each used to turn about its own pin 1 and the group came
  apart. It is one undo step that a locked part refuses whole; a group turned past the edge
  slides back on in one piece, and one too big for the board turned is refused. A single
  part still turns about pin 1.
- **UI/UX polish across Properties, dark-mode checkboxes, and floating selection bar.**
  Unchecked checkbox and radio-button borders are now higher contrast in dark mode; the
  300 px Properties panel's *Layout and Wiring* buttons and dropdowns use compact labels
  and padding so Turkish and English text no longer clips; multi-selection Properties adds
  an *Align* menu button; and the floating selection bar clears the bottom-right view bar.
- Updated the draft winget and Scoop manifests to the signed `0.27.0` Windows installer.

### Fixed

- **Unwritable or locked PDF targets no longer fail silently.** `export_pdf` and
  `svg_to_pdf` now check `QPainter.isActive()` and raise `OSError` when Qt cannot open the
  output PDF (for example, overwriting a PDF currently open in a viewer on Windows), instead
  of logging painter warnings and reporting success against a stale file.
- **Dotted filenames keep their version suffix on save and export.** Saving or exporting
  under a name such as `amp_v1.2` without typing an extension now appends the extension
  (`amp_v1.2.perf`, `amp_v1.2.png`, `amp_v1.2.pdf`, `amp_v1.2.step`) instead of replacing
  `.2` via `Path.with_suffix`.
- **3D Snapshot export** now offers to open the written image and shows its filename in the
  status bar, matching the other image and document exports.

## [0.27.0] - 2026-11-30

### Added

- **Always-visible Settings, repeatable Auto-Place / Auto-Wire, and live Wiring Preferences.**
  Added a permanent **Settings** (`⚙`) button plus repeatable **Auto-Place** and **Auto-Wire**
  buttons to the top header bar, and a live **Layout and Wiring** section to the right-hand
  Properties panel with one-click *Style*, *Crossings*, *Wire shape*, *Wire on both faces*,
  *Auto-Place*, *Auto-Wire / Redo Wiring*, *BOM and Wires…*, and *Settings…* controls.
- **Compact 3D wire stacking and realistic wire gauge.** Critical-path tie-breaking in
  `occupancy.stacking_layers`, realistic 28 AWG hookup wire gauge (`HOOKUP_RADIUS_MM` 0.30 mm),
  and dedicated wire-over-wire vertical spacing (`WIRE_STACK_STEP_MM` 0.73 mm above level 1)
  with smooth 8-step arched end bends cut dense straight-wire stack heights roughly in half
  while preserving full tube clearance.
- **2D Board visual polish.** Added a soft board drop shadow, subtle directional satin FR-4
  gradient and top-left bevel to `BoardSubstrateItem` (screen only; 1:1 prints stay flat),
  shaded metallic HASL pads with calmer luminance, boosted far-side wire legibility in *Both
  Faces* view (removed double alpha washout and added specular highlight), and switched
  on-screen pin-name pills to dark translucent tags matching net flags (with borderless subtle
  tags on DIP IC bodies).
- **Interactive BOM & Wire Summary dialog (*View ▸ BOM and Wire Summary…*).** Modeless
  two-tab viewer showing grouped BOM lines and every wire's net, type, endpoints, cut length,
  gauge, colour swatch, and bend count (`Straight`, `1 bend (L)`, `2+ (Zigzag)`). Clicking a
  row highlights the matching parts or wires on the board; includes live search, a *Show bent
  wires only* filter, one-click *Straighten Selected* / *Straighten All Bent*, and CSV copy
  and export.
- **One-click *Straighten Wire* and *Straighten All Bent Wires*.** Bent wires now offer a
  *Straighten Wire* button in Properties (single or multi-selection) and *Wiring ▸ Straighten
  All Bent Wires* to remove all intermediate corners in one undo step; bare wires whose
  direct path would cross another net's copper are automatically upgraded to insulated wire
  so straightening never introduces a short.
- **Wire Shape option (*Straight*, *Single L-bend*, *Multi-bend grid*).** *Wiring ▸ Wire Shape*
  (and *Settings* / Properties / MCP `wires="l-bend"`) now offers three wire shapes:
  *Straight (no bends)* for pre-cut jumpers or point-to-point flexible hookup wire, *Straight
  or single L-bend (max 1 bend)* for stiff solid-core wire without multi-bend zigzags, and
  *Along the grid (multi-bend)* (default, keeping stacking low on dense boards). Applies to
  perfboard and breadboard jumpers alike.
- **KiCad (`.net`) and SPICE (`.cir`) netlist export.** *File ▸ Export* now writes the
  whole circuit (all boards plus unplaced schematic parts) either as a KiCad Eeschema
  S-expression netlist with standard through-hole footprints and pin functions (round-tripping
  cleanly through Perfboard Studio's own importer) or as a SPICE3 / ngspice / LTspice deck
  with ground mapped to node `0`, normalised passive values (including `4k7` → `4.7k` and
  `1M` → `1meg`), pin-name-ordered diodes/BJTs/MOSFETs, and `.model`/`.subckt` stub comments.
- **Update existing parts from a re-imported KiCad netlist.** Re-importing an updated `.net`
  file now compares every part already on the board or on the schematic against the netlist
  and opens a checkable preview (*Update Parts from Netlist*) listing each changed value,
  mapped footprint, pin name/role or symbol. Ticked updates apply in one undo step
  (`part.refreshMany`) across all boards and unplaced parts; a locked placed part whose
  package would change stays unchecked and disabled until unlocked, and changing a placed
  part's package drops only its lead bends while leaving existing wires for DRC and LVS
  (#16).
- **Verified functional pin roles for DS1307, MAX485 and DS18B20.** Verified against the
  Analog Devices (Maxim) datasheets and promoted into the catalog's active `PIN_ROLES`, so
  all three draw as functional symbols on the schematic sheet.
- **MCP schematic tools (`arrange_sheet`, `renumber_parts`) and paper-frame rendering.**
  Agents can now lay out the schematic sheet by functional blocks (`arrange_sheet`, whole
  sheet or named `refs`), renumber references across the whole design in reading order or by
  explicit mapping (`renumber_parts`, one undo step), and frame `render_schematic` on ISO
  `A4`/`A3` paper with an engineering `title_block` (`72` tools total).
- **Staggered TO-92 (`to92-s`) and one-click Properties package switches.** Generated TO-92
  package with the middle leg stepped one row back (`(0, 0)`, `(1, -1)`, `(2, 0)`), drawn
  with its D-shaped body in 2D, 3D and STEP; KiCad's `TO-92_HandSolder` and `TO-92_Wide`
  footprints import as `to92-s` while preserving catalog transistor/sensor/regulator pinouts
  (#16). Properties now offers a **Leads (Inline / Staggered)** toggle on TO-92 parts and a
  **Mount (Flat / Standing)** toggle on axial resistors and diodes (both placed and
  schematic parts, one undo step).

### Changed

- Updated the draft winget and Scoop manifests to the signed `0.26.0` Windows installer and
  brought `PLAN.md` and `packaging/README.md` up to date with Windows code signing and
  Simplified Chinese installer support.

### Fixed

- **Solderless breadboard wire ends.** Stopped drawing solder fillets (3D) and wet solder domes
  (2D) at wire endpoints on solderless breadboards; breadboard jumper wires now plug straight
  into the plastic socket holes with tinned solid-core pin tips extending into the spring clips.
- **Properties panel vertical fit on 720p displays.** Hid the empty pinout-card row when a part
  has no pinout diagram and tightened `_PartEditor` spacing so the last row stays visible at
  720 px height on macOS as well as Windows and Linux.

## [0.26.0] - 2026-11-27

### Added

- **A Chinese README.** `README.zh-CN.md` translates the landing page, with a 中文 link in
  the English and Turkish READMEs, and `tests/test_docs.py` now holds all three to the same
  shape, headings and inline code spans. (thanks @652436962)
- **Settings.** Every preference of the window in one place, with a search that finds a
  setting by its English or Turkish words, whichever language the window is in ("tema" in
  an English window, "wheel" in a Turkish one): Ctrl+,, or the top of ☰. Five categories --
  General, Appearance, Shown on the Board, Wiring, Files and Updates -- and each row says in a
  sentence what it does. Every row is the same switch as its menu item, the board's Show
  button or the header's sun and moon, so they always agree. The theme, the language, Reduce
  Motion, the board's colour and the mouse wheel moved out of View into it (Ctrl+K still finds
  each by name), and View is now in three named groups. The automatic update check says
  "Not chosen yet" until it is chosen, and a version hidden with Hide can be offered again.
  ☰ also opens with Settings, the command search and the last boards opened above the menus.
  Show Pin Names and Show Labels on the Board are now remembered between sessions like the
  other Show items.
- **A part from the sheet is the part in hand on the board.** A part put on the sheet (Enter,
  a double-click or a drop) and a part still off the board picked in the Part List with the
  board in front come onto the board in hand, their reference and value over the ghost; a
  click places THAT part under its own reference, one undo step, and the next part still off
  the board comes into hand, by reference in natural order (C1, C2, C10, R1), with the banner
  counting what is left. R turns it as it turns a Library part, Esc puts it down, and a hole
  the board refuses leaves it in hand. A dropped part used to arrive as its footprint, and the
  click put down a second part with a new reference beside the one on the sheet.
- **A pinout card for every part the catalogue knows the pins of.** Right-click a part in
  the Library or the Parts panel and choose Show Pinout, or follow the link under its package
  in Properties: every pin is drawn where its pad is, seen from above, with its name, its port
  and what it can do besides (PWM, ADC, I2C, SPI, UART, interrupts...) coloured by kind, and a
  numbered warning where a pin needs one -- the ESP32's strapping pins, its input-only pins,
  a pin with an LED on it. The functions are read from the makers' documents, which the card
  names at its foot. The part in the middle is the board view's own drawing of it, alone, with
  no board behind it; the card follows the window's theme and language, and Save SVG writes it
  on white into the project's `outputs/`. `--headless` writes a `pinout-<ref>.svg` for every
  part on the board that has one (#16).
- **Female headers and right-angle strips.** `skt-RxC` is a female header (a pin socket),
  `hdr-RxC-ra` and `skt-RxC-ra` the right-angle header and socket, one or two rows, numbered
  as `hdr-RxC` is. A right-angle strip lies flat past its last row as far as KiCad 10's
  `_Horizontal` models measure, and is meant to point off the board: the edge rule and the
  placer let it reach past the edge on that side only, the guide says which edge it points
  to, and the placer moves it to an edge as it does a header. KiCad's `PinSocket` now reads
  as a female header and `_Horizontal` as right-angle, and the catalog offers common sizes.
  Each is drawn as what it is, in 2D, in 3D and in the parts list: a socket all plastic
  with a dark mouth over every pin; a right-angle strip its gold legs bent over, the
  moulding on its side and, for a header, the pins on out past it -- rather than one
  black block over every hole its body reaches. A cable on one leaves it sideways, out of the
  far face, in a DuPont shell lying over a header's pin (#16).
- **Who makes it.** The Medinstech mark and name sit in Home's corner, under the version, and
  in Help ▸ About, each a link to www.medinstech.com. The dark theme has its own white mark, with the figure cut out of it.
  The logo files are the company's trademark and not under the Apache licence (NOTICE).
- **A printed legend can go on past Z in doubled letters.** `AxisLegend.letters = "doubled"`
  prints A..Z, then AA, BB, .. ZZ, as some boards do, where the default carries on AA, AB, ..
  as the addresses do. Left out of a board file and a saved board family at its default, so
  every board and family keeps its bytes; the Board Designer now offers an "after Z" choice
  (AA, AB, AC… / AA, BB, CC…) and a Letters across / Numbers across switch, and the guide
  and the MCP server's board info say it (#16).
- **A custom board takes the border you ask for.** `boardfamily.size_for_grid` and
  `size_for_mm` take a border (across, down), and `FIT_TO_GRID` cuts the board flush, half a
  pitch past its outermost holes. Typed in millimetres with a border, the board is cut to the
  grid that fits and that border, rather than the leftover widening the margin; the Board
  Designer exposes Border fields and a "Fit board to hole grid" option (#16).
- **An LED's colour is read from its value.** "green", "LED 5mm yellow", "warm white" or
  "kırmızı": `ledcolour.led_colour` names the colour a part's value gives, by whole words in
  English and Turkish, so "infrared" is not red, and a value naming two colours names none.
  It is a name, not a shade: the 2D view, the 3D view, the part icons and the STEP export
  draw a round LED dome in that colour, and keep an explicit body colour (an RGB LED's milky
  dome) as it is (#16).
- **A chip on the sheet is drawn by what its pins do.** A part whose pins declare their roles
  -- the NE555, a regulator, a module from the catalogue -- is drawn as its functional
  symbol: inputs on the left, outputs on the right, the supply on top and ground underneath,
  unused pins left off. The roles were stored and never reached the sheet, so every such part
  was still a box of numbered pins. Connectors keep the room their reference and value are
  printed in, so a value no longer sits on the rail below it.
- **What a part off the board is, drawn beside it.** A battery on its clip, a pot or a
  button on the panel, an e-stop, a motor, a display or a relay module down a cable: the
  board holds only the pads their wires land in, and the 2D view now draws each one as the
  thing it is, at its real size, beside the edge its wires leave over. Its wires run to its
  lugs in their nets' colours, and a module on a header gets its jumper cable from the
  header pins. A thing is placed clear of the board, of the other things and of their
  cables, and the same board is laid out the same way every time. Drag one to put it
  somewhere else: that is one undo step (`component.placeOffBoard`), and where it was put
  is saved with the part as `offBoardAt`. The field is left out of the file until a thing
  is moved, so every board saved before this opens and saves byte for byte as it did.
  A part on the board is refused a place beside it. A thing dropped onto the board is laid
  out again rather than drawn over its parts.
  Clicking a thing selects its part. View > Show on the Board > Parts Off the Board turns
  them off. The screen only: prints, PDFs, the headless run and the guide still show the
  board alone, and no rule, route or guide step reads where a thing is drawn.
- **A part can say what each of its pins does.** Each pin can carry a role: a supply in or
  out, ground, an input, an output, both ways, passive, or not connected. Roles are kept in
  the file as `pinRoles` and left out when a part has none, so every board saved before
  this opens and saves byte for byte as it did. They travel with the part wherever its pin
  names do. They are the ground the sheet's functional symbols will be drawn on: supplies
  on top, ground below, inputs left, outputs right. Roles that do not cover the package's
  pins exactly leave the part a numbered box, and the circuit check says why
  (`pin-roles-incomplete`).
- **Grounds, supplies and net names are put on the sheet by hand.** A new tool on the
  sheet's tool bar puts down a ground, a supply or a net's name; its menu offers the
  design's own grounds and supplies, another supply, or any name. Click a pin and the
  symbol hangs from it, the pin joining that net. Click bare sheet and it stands there, and
  Connect wires pins to it. A placed one is selected, dragged and deleted like a wire:
  Delete takes off the net any pin only it held, and one Ctrl+Z brings both back. A wire
  always comes into a ground or supply from the side away from its bars, so one dragged
  below its pin is never drawn upside down. They are saved in the file as `sheetPorts`,
  left out when there are none.
- **Every net's name is written on its wires on the board.** Like a net label on the sheet:
  once per net, on its longest straight run, while the whole board is in view, and on every
  long run once you zoom in. A name goes only on a straight run three holes long or more,
  and is never written over another one, on a run shorter than itself, or on the copper of
  the far face. View ▸ Show on the Board ▸ Net Names on Wires (N) turns them off, and the
  window remembers it. The 1:1 print, the exports and the pictures are unchanged.
- **Eight more symbols on the sheet**: a voltage regulator, a relay, a switch, a push
  button, a buzzer, an inductor, a motor and an optocoupler, picked in a part's Symbol
  field. Each is checked against the part's pins: a push button, an inductor or a motor
  needs exactly two leads, and the others are found by the pins' NAMES, never their
  numbers, because a 7805, an LM317 and an LD1117 put IN, GND and OUT on three different
  legs of one TO-220, and a relay names COIL twice. Where a symbol leaves room, the names
  are printed inside it. A relay or switch whose pins are not named keeps the symbol its
  package gave it, and a declaration the names do not fit is a numbered box, with
  Properties saying why. No catalog part is switched over yet: a 7805 from the catalog is
  drawn as before until somebody picks Voltage regulator for it.
- **Rearrange shows what it found as cards above the board.** Each card is wired the way
  Auto-wire would wire it, so the cards compare what you would build: connections made,
  solder runs, insulated and bare wires, parts that move, parts hard to build. The board as
  it is is the first card. Click a card (or press 1–9) to see it on the board, framed and
  read-only, before Apply. On a wired board, Apply asks first and replaces the wiring in one
  undo step. Try Other Arrangements adds cards instead of replacing them, and Rearrange on an
  unchanged board brings the same cards back at once. With every part placed, clicking the
  Placement step opens them too.
- **A wire on the sheet may end on nothing.** A wire you stop drawing before it reaches a
  pin stays as you drew it, ending in an open square: press Enter, or double-click bare
  sheet. It may start on a pin, on another wire or on a port, or on nothing at all, and it
  joins nothing: the circuit, the board check and the guide are exactly as they were. Pick
  the wire tool at its open end and carry on, and the moment it reaches a pin, a wire or a
  port it becomes the wire that joins them, in one undo step. In Select a free wire is
  dragged by a corner, a run or its end, and Delete takes it away. Press G on selected (or
  pointed-at) symbols or a port and they follow the pointer with every wire on them
  stretching, square to the sheet, free wires and port links included, as KiCad's G does; a
  click or Enter puts them down, Escape puts them back, and the whole move is one undo step.
  Free wires are saved as `sheetLooseWires`, left out of the file when there are none, so
  every board saved before this opens and saves byte for byte as it did.
- **Copy, cut, paste and duplicate on the sheet.** Ctrl+C, Ctrl+X, Ctrl+V and Ctrl+D take
  the selected symbols with the wires between them, the ports, the free wires and the notes,
  as text on the system clipboard, so a block goes into another document or another window.
  A paste lands two grid squares down and right of where it came from, and each part takes
  the next free reference of its own kind (R7 becomes R8), its pins' names and roles and its
  note going with it. One undo step. X and Y (and M, which is X) mirror the selected symbols
  horizontally or vertically. A symbol's reference and value can be dragged off where the
  layout put them, and stay there (`refOffset` and `valueOffset`, left out of the file while
  unmoved). Behind it are two more commands, `sheet.align` (left, right, top, bottom, and
  spread evenly across or down, from three symbols) and `part.renumber` (references taken
  left to right, top to bottom); the Circuit menu has both, Align and Distribute (Ctrl+Alt
  with an arrow, H or V) and Renumber Parts (Ctrl+Alt+N), each one undo step.
- **The sheet leaves on paper whatever the window wears, on a frame if asked.** An export is
  drawn in the white paper ink even when the sheet panel is in its dark look, so a PDF no
  longer depends on the theme it was made in. `drawing_to_svg` takes an ISO `page_size`
  (`"A4"` or `"A3"`, landscape or portrait by the drawing's shape): the sheet is framed at
  true 1 mm to the mm and scaled down only when it would not fit, and the PDF carries the
  page with no margin added. A `TitleBlock` (title, revision, date, sheet number) is drawn
  in the bottom right corner; the host passes every value in, and the revision falls back to
  the application's version. Both are off by default, so an export nobody asked a frame of
  is as it was. File ▸ Export ▸ Schematic… now asks: the page (Auto, A4 or A3) and a title
  block whose fields start as the document's name, the version, today's date and "1 / 1",
  ticked for you once a page is chosen. `--headless` takes the same with `--page-size`
  (`auto`, `A4` or `A3`) and `--title-block`.
- **Remove All Wiring.** Wiring ▸ Remove All Wiring… takes up every conductor that belongs
  to a net, in one undo step, after asking (the button says what it does, and Cancel is the
  default). Hand-drawn copper with no net is left alone.
- **A wire's colour is picked in Properties.** A selected wire shows the ten stocked
  insulation colours, Custom… for any other, and By net, which hands it back to its net's own
  colour and leaves `color` out of the file again. Several wires selected change together in
  one undo step; a solder trace in the same selection is not a wire and keeps what it has.
- **Reduce Motion.** Settings ▸ Reduce Motion lands every animation (a part dropping into the 3D
  view, a wire drawing itself, the board turning over) on its final state at once, live and
  remembered. `PERFBOARD_STUDIO_REDUCE_MOTION=1` (or `0`) pins it for one run, and the test
  suite pins it on so renders and tests stay deterministic.
- **MCP: `merge_nets`** joins one net into another in one undo step, the way a wire or a
  label between two nets does on the sheet. The net named `into` keeps its name and class
  and takes the other net's pins, and any current, voltage or face it does not declare
  itself. Copper laid for the net that went now belongs to the one that stayed, but none of
  it moves, so the board check reports the net split until the two pieces are wired. Before
  it, an agent had to take every pin off one net and put each on the other, in several
  undo steps, with the circuit wrong in between. A supply and its ground are refused. 70
  tools.
- **MCP: pin roles.** `add_part`, `place_component` and `update_part` take `pin_roles`,
  and a catalog part brings the roles read from its maker's pin table, only on its own
  footprint under its own pin names. `get_component`, `list_parts` and `list_catalog` show
  them. `add_part`'s description names every symbol and pin role the model has, written
  from the model's own types: it had listed 6 of the 18 symbols.
- **The interface speaks Chinese.** `--lang zh`, or a `zh_CN` locale, opens the window and
  every tooltip, menu, dialog and message in Simplified Chinese — a full catalogue beside
  the Turkish one, translated from the English rather than through it, with the same
  accelerators and the same placeholders. The build guide follows: its steps, checks,
  orientation notes and cut list are written in Chinese too, with the page tagged `zh-Hans`
  and the JSON export `zh`, and the MCP `generate_guide` tool takes `"language": "zh"`. A
  line of several clauses -- the guide's summary, an engine message said clause by clause --
  is joined with the Chinese comma, a list with the enumeration comma 、, and a word filled
  into a sentence takes no space between it and the Chinese beside it; a pinout card
  measures a Chinese label at its width and breaks a Chinese note between characters. The
  language menu offers 中文, and the settings search finds a setting by its Chinese words.
  (thanks @652436962)
- **The catalogue knows what its pins do, and three more parts.** 89 of its parts now carry
  pin roles (none did in 0.25): the NE555, ATmega328P, Arduino Nano, the relay module, the
  74HC logic, the op-amps, comparators and bus parts, the I2C and SPI boards, the stepper and
  motor drivers and the dev boards. Each role set was read from the maker's own document, and
  a part with no document read keeps its numbered box and waits in a drafts table rather than
  being guessed. A catalogue part placed on the board or added to the sheet brings its roles on
  its own package only, as it brings its pin names, and renaming a pin in Properties leaves
  them alone. Every three-pin linear regulator (78xx, 7905, LM317T and LM337T, 78L05, MCP1700,
  LD1117V33, AMS1117-3.3) declares the regulator symbol. New parts: the Adafruit PCF8574 GPIO
  expander (STEMMA QT), the SparkFun Rotary Encoder Breakout - Illuminated (RGB), whose
  pin tables were read off their makers' Eagle boards, and the 2N5088.
- **Modules with two headers of different lengths.** `mod2-` is a module with a longer header
  on one edge and a shorter one on the opposite edge, the shorter centred along the longer,
  numbered row by row, with a pin only where the module has one. The two modules above sit on
  it, and it is drawn and measured like every other module footprint.
- **The Build Guide is an assembly bench.** With the guide in front, the editing panels step
  aside and come back as they were when you leave it. It now walks the build from the bare
  board to the power-up: before the first part, the jobs of the board itself (take a stock
  board or cut one, drill only the holes it was not sold with, mark or find A1) are tasks and
  checks, and at the end each IC is fitted on its own named pin 1. The measurements before
  power are one item with a row to tick for each, and every step says how in numbered lines
  over a picture that names its pins, with the whole board beside it. The same tasks are in
  the guide's exports and in the Turkish guide. The window names a stock board by
  the rule the guide uses.

### Changed

- **Modules and chips in 2D look like the parts.** A recognised module's chips are moulded
  black with tin legs and their number lasered on, its cans brushed metal with the name
  etched in, its crystals and USB sockets metal, its own silkscreen printed, and each plated
  hole shows the header pin's tip in its solder -- gold on Adafruit's boards. A DIP has the
  dimple by pin 1 and its number lasered along it. Lit and shadowed on screen, flat on the
  1:1 sheet; nothing is printed the part does not carry. Each
  module is painted once per zoom and stretched while a zoom moves, so a board full of
  modules repaints faster than before rather than slower. SparkFun's illuminated rotary
  encoder breakout is drawn as itself too: the encoder's base and steel bracket, its M9
  bushing and the clear knurled shaft its LEDs light, from SparkFun's board and the
  encoder's maker drawing. So are the ESP32-CAM -- its micro SD socket, the camera on it
  with its flex down to the connector, the flash LED and its name, from a photograph
  rectified on its own pins -- and the DFPlayer Mini, its socket, chips and status LED
  from DFRobot's drawing -- and Adafruit's PCF8574 QT, from its Eagle board, whose own pin
  names are printed on its pinout card and left to the window's names on the board.
  Adafruit's black boards have gold-plated holes, as their blue ones do.
- **The command palette says where everything is.** With nothing typed, Ctrl+K opens on
  the commands last run from it, the files last opened and what the step bar's current step
  suggests ("Suggested for Wiring"), then each menu as its own section; with something
  typed, what matches is grouped under Commands, Parts, Nets, Examples and Recent Files, the
  group with the best match first. Each row has its icon on a tile, its menu path quieter
  beside the name and its key drawn as keycaps, and a footer says which keys move, run and
  close. The arrows step over the headers. Holding Ctrl+K no longer flips it open and shut.
  It closes like a palette: a click outside it (which still lands), Escape or Ctrl+K again, the
  window losing the foreground, and it stays over a dock tab bar made after it opened. Inside a
  rank a command comes before an example or a recent file, so "r" is Rotate and Redo before
  relay-and-supply.
- **Toolbar icons and floating canvas bars are redrawn and aligned.** Seventeen ambiguous
  toolbar icons (`rotate`, `flip`, `mirror`, `supply`, `clear`, `exploded`, `sch-place`,
  `float`, `import`, `export`, `autoplace`, `new-net`, `label`, `shape`, `show`,
  `ratsnest`, `sch-add`) were redrawn in a single round-cap vector language, and nine more
  (`top-jumper`, `solder-trace`, `solder-trace-wired`, `bare-wire`, `insulated-wire`,
  `ground`, `undo`, `redo`, `camera`) were centred, given clean margins and scaled to match
  their neighbours. Floating canvas bar separators now paint as quiet `border_strong`
  hairlines instead of bright `WindowText`, the `Show` menu chevron sits centred beside its
  label, and flyout tool buttons tuck a compact indicator into their bottom-right corner.
- **Switching between dark and light themes happens live, with no restart and no dialog.**
  Choosing Dark or Light from Settings ▸ Theme or the header toggle immediately re-applies the
  application palette and stylesheet and recolours the header, Home, docks, icons, Inspector,
  toasts, Problems drawer, step bar, 2D canvas, schematic ink (Night in dark), System view
  and 3D viewport background in place. Language stays next-start.
- **Install and Restart runs only an installer this project signed.** Besides the checksum,
  the downloaded `Setup.exe` must carry an intact Authenticode signature that Windows trusts,
  made by the project's publisher; an unsigned installer, one changed after signing, or one
  signed by anybody else is deleted and nothing is installed. Releases from 0.26.0 on are
  signed, so the publisher shown at Windows' permission prompt is no longer "Unknown".
- **A hop one hole short of an end goes on into the end.** Auto-wire used to land an
  insulated hop beside a pin and solder the last hole: a jumper to cut, strip and solder,
  then one more pad to bridge. The hop now carries on to the end when it is in line and
  still within `max_hop_holes`, so the link is one jumper; on the tour's board that is what
  sent the supply round the long way. A link that folds into a single hop end to end is the
  insulated wire it is, offered once at the wire's price, never a second time as a "hopped
  solder trace" at the hop's. Every example keeps its suggested board;
  `arduino-io-shield` loses a conductor and its one warning.
- **Over Home the top row says what the application is.** The icon and "Perfboard Studio"
  at the left, the search in the middle of the window, and Home's own doors at the right:
  New Circuit, Open, Tour, and a sun or a moon that switches the theme through the View
  menu's choice. A narrow window sheds the labels to icons, which keep them as tooltips,
  and then the search's width, before anything overlaps. Over a board the row keeps only
  the icon, since the steps hold the middle.
- **A long run shows a card, and an empty panel shows its icon.** Auto-place, auto-wire,
  the board trial and the guide's pictures used to put up the platform's progress dialog;
  they show a card over the window now, with what is being done, the time it has taken so
  far, a bar that keeps moving while nothing can say how far the run has got (and fills
  smoothly when something can), and Cancel. The Nets, Parts, sheet and guide panels show
  their own icon over the words they say when empty, and a panel that becomes empty while
  it is in view lets the words fade in rather than appear in one frame. With Reduce Motion
  on, the bar is still and the words are simply there.
- **Hover eases in.** A Home card rises two pixels off the page on a soft shadow while
  the pointer is on it, the header's buttons and the wire-colour swatches fade their hover
  in and out over 120 ms instead of switching, and a primary button sinks a pixel as it is
  pressed. With Reduce Motion on, hover is the plain switch it was.
- **The 3D camera swings back instead of jumping.** Reset View, and the turn-over with
  the board, carry the camera round what it looks at to the standard view in about
  0.4 s, so the board is seen turning back rather than replaced; turning it over tumbles
  it over the top. A drag or a wheel turn mid-swing takes the camera where it stands, the
  first framing of the panel is still a cut, and with Reduce Motion on it is a cut too.
- **Auto-wire is seen laying its copper.** When a route lands, the conductors it laid fade
  in one after another in the order the planner laid them, about a second in all however many
  there are, and the copper that was already there stays as it is. Every conductor is on the
  board and can be clicked from the first frame; with Settings ▸ Reduce Motion it is simply there.
- **The command palette and the Problems drawer move.** Ctrl+K's palette drops the last few
  pixels into place as its shadow deepens, with the keyboard in the field from the first frame;
  the Problems drawer slides open from its bar and back down to it, the list in view the whole
  way. Both are still under Settings ▸ Reduce Motion, and closing the palette is never animated.
- **Feedback arrives as a toast, and its Undo takes back only what it names.** Saved, wired,
  arranged, a setting changed: up to three cards stack at the bottom right of the window, with
  no dialog to dismiss, slide in and out, and stay up longer while the pointer rests on one.
  The same words go to the status bar. The Undo on a toast used to take back whatever was last
  by the time it was pressed: a part nudged after Auto-wire was undone by the button
  under "Wired 12 links", and after a Ctrl+Z it took back a second command. It now takes back
  the command the toast reports, says what it undid, and when a later change or a Ctrl+Z has
  moved past it says so and changes nothing.
- **The step bar moves with the work.** The line between two steps fills as the first is
  done, a pill slides to the step you are on instead of jumping, and a step completed brightens
  for a moment. Under Reduce Motion each is simply in its final state.
- **The 2D view flies to where it is sent.** Fit the Sheet, going to a problem or a hole,
  and selecting a part in the Parts list carry the board's and the sheet's view to the
  target in a quarter of a second, zooming at an even rate, where they used to cut; a soft ring
  then pulses once on the target. Neither runs with Reduce Motion on, and the ring is never in
  a print, a PDF or an image export.
- **The examples are wired again by today's router.** `arduino-io-shield`, `atmega328-relay`,
  `nano-relay` and `relay-and-supply` had not been rebuilt over the router's last changes;
  every example carries its parts' pin roles and regulator symbol, `ne555-astable`'s RESET is
  tied to VCC instead of left unconnected, and `build_examples --check` compares every file
  with what the script builds, byte for byte, and runs in CI, so a placer or router change
  that moves an example says so the day it does.
- **The panels are cards.** Every panel stands on the window's gutter as a card with round
  corners instead of a region ruled off by hairlines, and the gutter between two panels is
  what is dragged to resize them. A group's tabs (Library, Parts, Nets; Board, Schematic,
  3D View, Build Guide) are pills. In the Library each part's picture sits on a soft tile, so
  a black TO-92 no longer disappears into the dark panel, every group says how many parts it
  holds, and the rows lose their stripes and gain room. The Properties title is the panel's
  heading, and Board Settings… is a button rather than an underlined link. On the light
  canvas the name under a part drawn off the board is dark, where it was white on white.
- **Parts put straight on the board are a circuit still being drawn.** Placed from the
  Library onto the holes with no sheet ever opened, the first part without a value turned
  the bar amber with a Problems count, and the Circuit step's hint and Next sent you to the
  sheet. Until copper goes down, a missing value and a part on no net are now still to do.
  Once every part is on the board, the hint says to press C and click a pin and the pin it
  connects to, Next arms the board's Connect, and Set the Values keeps the board in front.
- **A relay, a crystal and a pot say what they are on the board.** A relay is drawn as a
  grey case with square shoulders and its coil and contact printed on top, a crystal carries
  its frequency on the can, and a pot its value on the case in the case's own ink.
- **Pin names keep off the board's printed letters and numbers.** A chip on the first row
  or column prints the names that have no room beside it on its own top, and its marking
  moves into the strip they leave. A name with nowhere else to go still crosses the legend
  rather than being lost. On screen, a row or column address a part or a name stands on is
  said again just outside the board, ruler style; the 1:1 print is unchanged.
- **Of two wires that cost Auto-wire the same, it lays the one lying across fewer joints.**
  A tie used to go to whichever path the search happened to try first. Over the
  scoreboard's 23 boards, each wired from bare: wires lying across a pin 22 → 17, wire
  5372 → 5309 mm, bends 332 → 336, the tallest stack still 4. The costs are unchanged.
- **The sheet is laid out by what belongs together, and Arrange does it on request.** The
  sheet drawn for you put each part in whichever cell of a grid was free, so a crystal, its
  two capacitors and the reset network ended up wherever there was room, tied to the chip by
  net names: 30 of atmega328-relay's 35 printed names were such pairs at U1's pins, and it
  prints 13 now. The chips are now the centres. The parts that hang off a chip's pins go
  beside it, on the side those pins are on, in columns by how far each is from the chip;
  connectors stand at the edges; a part no chip reaches flows left to right in a band above
  it. Every part is turned so its supply pin points up, its ground pin down and its signal
  pins towards the part they connect to. A net inside a block is a wire, a net from one
  block to another is a name, and a wire far longer than the gap it crosses is left to its
  name. The result is an ordinary sheet, so every symbol and wire in it can be moved,
  turned and redrawn like one you drew. The sheet's Arrange button now does that
  (`sheet.arrange`) in one undo step, on the whole sheet or, with two or more symbols
  selected, on those; it used to hand the sheet back to the old grid. `tools/schematic_scoreboard.py`
  counts the result per example (printed names, wires, crossings, bends, length, area and
  overlaps, which must stay 0) and takes `--before` a saved run to show the change.
- **The sheet names a wire only where its name tells you something.** Every wired net's
  name was printed over its longest run, so the relay example printed 39 names, most of
  them saying nothing the wire did not. A net drawn as a wire is now named where it
  reaches a connector, a jack, a battery or a part off the board. Every other wire's name
  is shown while its net is lit, and the exports leave it out. Names written at a pin are
  unchanged.
- **Every problem says what to do about it, in full.** A row in the Problems drawer cut its
  sentence off at the column's edge, and nothing said what to do. A pane beside the list now
  shows the picked (or pointed-at) finding whole, with a "What to do:" step for its rule.
  There is one for every DRC rule, LVS kind and ERC code, and a test reads them off the
  engine so a new rule cannot arrive without one. Every row carries the same text as its
  tooltip.
- **The board against the circuit comes right after the circuit.** "Matches circuit (LVS)"
  (broken nets, shorts, stray copper: a board that will not work) was the drawer's last
  group, under every DRC warning. It is now second, with its wrong kinds before what is only
  left to wire, and it opens by itself when the board is not the circuit.
- **Opening Problems goes to the first problem.** A click on the bar or Ctrl+7 opened a list
  of folded groups. Now it picks the first finding, with its rule's row in view. A row
  already picked is kept.
- **Going to a finding shows the board round it.** Two pads were framed alone at the zoom's
  limit. The view now frames at least 8 holes each way and never zooms past 24 px per mm.
- **A ring or a part drawn in error explains itself.** Hovering a ringed hole, or a part
  drawn red, shows its findings and what to do. A click on a ring opens the drawer to its
  row and selects what the row selects, so Properties shows the copper the finding is about.
- **The sheet in the dark theme is drawn with the engine's Night ink.** The panel and a
  Night render now read one table (`schematic_export.NIGHT`) instead of two kept equal by a
  test. The values are the dark theme's own, so nothing on screen moves.
- **Compare With Before shows what the route replaced, and keeps showing it.** The dashed
  ghosts are the copper the last route took up, fixed when the route lands: a wire you delete
  by hand afterwards, or Remove All Wiring, no longer turns into a ghost of a route that never
  touched it. A route that replaced nothing leaves the comparison off.
- **The Windows installer is signed by Medinstech.** The installer, the uninstaller it
  carries and both executables are signed and timestamped, so the UAC prompt names the
  publisher instead of "Unknown". The key cannot leave Certum's cloud, so a tag's run now
  ends at a draft, and `packaging/sign-release.ps1` signs the bundle that run built, packs
  the installer, writes `SHA256SUMS` over the signed file and publishes. The macOS disk image
  and the AppImage are not signed yet.

### Fixed

- **The illuminated RGB encoder's LEDs are common anode.** The SparkFun breakout's check said
  COMMON was COM-15141's common cathode and went to ground; the maker's drawing marks pin 5 +
  and the colours' pins -, so COMMON goes to the supply, a colour lights when its pin is
  pulled to ground, and SWITCH reads high when pushed and wants a pull-down.
- **The header's search puts the palette away.** Clicked with the palette open, it closed
  it on the press as a click outside and opened it again on the release, so the palette
  could be closed with Ctrl+K and Escape but not from the button that opened it.
- **Dragging a symbol on a sheet drawn for you moves only that symbol.** The drag was drawn
  live with only the symbol being dragged, and until the first drop froze the sheet that one
  placement was the whole sheet: every other symbol was parked in a column past the right
  edge for as long as the drag went on. A sheet not frozen yet now starts from where it is
  drawn, so the drag shows what the drop saves.
- **Axial resistor Properties fit a 720 px window on every platform.** The Body and Span
  controls now start collapsed behind a `1/4 W · 3 holes ▸` link beside the part's heading,
  so selecting a resistor adds no height to Properties on Linux or macOS (#16).
- **Arrange This Symbol lays out that symbol only.** It used to take the symbol's entry out
  of a hand-drawn sheet, which parked it in the overflow column at the right edge. It now
  re-lays it beside its neighbours (`sheet.arrange` for the one reference) and every other
  symbol stays where it was, in one undo step.
- **Removing the wiring of several nets says so.** The undo entry read "Delete 5
  conductor(s)"; it now reads "Remove the wiring of 5 nets", in Turkish too.
- **A resistor's body is no longer its span.** A KiCad `R_Axial_DIN0204` (1/8 W) arrived as
  the library's 1/4 W 0207 on every span, and a 0207 on six holes as its 1/2 W 0309, each body
  bigger than the part and measured so by DRC. The DIN size now picks the body and the span
  picks the holes: `footprints.axial_resistor_id(span, body)` spells any of 0204, 0207 and
  0309 on any span it lies flat in, as the library's own resistor where that is exactly the
  body. A size longer than its span is not believed, and reads as the library's resistor
  for the span, as it did before. Properties now offers Body (1/8 W, 1/4 W, 1/2 W) and Span
  controls for axial resistors (#16).
- **The sheet drawn for you puts a dot on every join again.** It lays each connection
  pin to pin and lets one net's wires share a line, and a dot went only where three wire
  ENDS met, so a wire leaving a shared line was a join with no dot, drawn like a crossing:
  three on ne555-astable, ten on lm317-supply. A dot now goes wherever three or more ways
  of one net meet; a wire crossing another in the middle still carries none.
- **A part's reference is no longer printed on a pin name.** On atmega328-relay
  K1's reference, over the relay, covered U1's "AVCC" under the chip. A reference whose
  place covers a printed pin name now moves to another side of its part, as it already
  did off another reference.
- **A turned symbol's ground and supply symbols sit on its pins.** On a sheet drawn by hand,
  a part turned with R had each ground, supply and net name at its pins drawn where the pin
  would be unturned, beside the body. They now start at the pin as it is drawn.
- **Renaming a part no longer takes its wires off the sheet.** On a sheet drawn by hand,
  giving R1 another reference left every wire drawn to it naming R1, so the wires stopped
  being drawn and the pins were labelled with their net's name instead. The wires now follow
  the new reference, in the same undo step as the rename.
- **Two nets are no longer drawn as one wire on the sheet drawn for you.** Two pins of
  different nets facing each other across a gap between parts at the same height each ran
  out to a line of their own, and where the left pin's line was the further one the two runs
  lay along each other: the NE555 example drew DISCH and OUT as one wire from R1 to R3. Five
  of the seven example sheets had such a pair. Now the right pin's run takes a line past the
  other's, which widened three of them by one grid step.
- **A part's value is no longer printed over its own lead.** A symbol turned on the sheet,
  like a resistor stood upright, has a lead leaving the bottom of its body, and its value
  was printed across it. Now the value moves to the right of the lead.
- **The guide's summary no longer calls a note a warning.** The first board's overview
  ended "1 warning" on a guide with nothing left out: the stock board's edge fingers, which
  the exported guide already listed as information. The summary now counts what the guide
  left out as warnings and everything else as notes, by the rule the export uses.
- **A short made through a plated hole is said at that hole.** Copper of one net on one
  face and of another on the other face, soldered into the same hole with no pin in it, are
  one piece of copper through the hole's plating. The board-against-circuit check called
  that a solder bridge and named the net's first hole, which could be nowhere near it. Now
  it names the hole or holes whose plating joins the nets, and says to take one of the two
  out of that hole and measure again before applying power.
- **Column letters and row numbers keep clear of the board's edge.** The ruler's labels, and
  the legend's letters and numbers echoed outside the board, were placed a fixed number of
  millimetres off the outline, so the gap changed with the zoom; they now stand six screen
  pixels clear at every zoom.
- **The letters said again outside the board make room in a small board panel.** Zoomed
  out, every letter a part hides was said, one per hole, so a run like M N O P Q ran
  together, and the letters above a part printed just outside the board touched its
  reference. They now thin out as the ruler does at that zoom, and a letter gives way to a
  reference it would touch; at an editing zoom nothing changes.
- **No two references are printed in one place on the board.** They are settled one at a
  time, the ones over a body first and then by reference: a reference whose place is
  another's moves to another side of its body, clear of the pin names, the notes and the
  legend, and nothing else moves.
- **A fit shows the whole sheet, and zooming out from it never zooms in.** A sheet too small
  for the zoom-out limit was fitted with its edge cut off; it is now fitted whole. Zooming out
  from a fit that was already below the limit did nothing but zoom in; it now does nothing, and
  zooming in from there still works.
- **A group of one in the Library says "1 part".** The Add a Part dialog draws its tree the
  way the Library does.
- **A Board Designer nobody closed no longer crashes the run at exit.** Its axes buttons
  were lambdas holding it, so it outlived the application.

## [0.25.0] - 2026-11-18

### Added

- **A wire drawn between two nets joins them.** On the sheet, a wire from a pin on one net
  to a pin on another was refused, so once two pins were wired nothing more could be drawn
  between them. Now it joins the two nets, as a label with another net's name already did:
  the net that says more stays -- a supply or ground over a signal, a chosen name over an
  automatic N3 -- and the undo label and the status line say what joined what ("Wire R2.1
  to R3.1, joining N1 into RESET"). One Ctrl+Z separates them again. A supply and its
  ground are still refused, and moving the end of a drawn wire onto another net's pin
  still is: that is about where a wire goes, not about the circuit.
- **Home is one click away once a board is open.** Home › in the header, File ▸ Home or
  Alt+Home. The board stays open, and Continue or Esc on Home goes back to it.
- **3D Play rings the two end holes of a wire or solder run while it is laid**: an amber
  ring on the first and last hole from the first frame, pulsing until the run has landed,
  then fading over a fifth of a second while Play moves on to the next step.
- **A label with another net's name joins that net.** Labelling a wire or a pin VCC or GND
  is how most schematics put it on VCC or GND, and on a wire that was already on a net the
  label refused ("disconnect it first"). Now the wire's whole net joins the one named, as
  one step that one Ctrl+Z separates again, and the status line says which pins went ("N1
  joined VCC: R1.1, U1.4 are on VCC now."). Copper already laid for the net that joined
  stays where it is and belongs to the net it joined; where the board does not yet connect
  the two, it shows as a link still to wire, and the board check says so. A supply and its
  ground are never joined this way: labelling a VCC wire GND is refused as the short it
  would be, saying how to move a single pin instead.
- **A first circuit is guided while it is drawn.** A resistor, capacitor, inductor, diode,
  crystal or pot with no value is a new circuit-check warning, `value-missing`, and the
  Circuit step asks for it: Next reads "Set the Values" and a click puts the first in
  Properties with the cursor in its Value, the status line saying what to type ("Type the
  value of R1 and press Enter: 470, 10k, 100nF."). A chip, a module, a connector, a switch or an LED
  is never asked. While the circuit is being drawn -- nobody has gone on from its step and no
  part is on a board -- a pin connected to nothing and a missing value are "still to do" in
  the findings, in the plain colour, uncounted and not ringed on the sheet, and the step
  stays on "Connect the Pins", naming the parts left to join. Going on without them says the
  parts by name and makes them the problem; nothing is refused. A short, a reversed part or
  two supplies on one net is red at once, as before. From the first wire of a half-drawn
  blinker the step used to be red with a ring on every part, and once the chip had ground
  Next went on to "Choose a Board" with three parts on no net.
- **The Library finds what a beginner types.** A value with its unit -- `10uF`, `100n`,
  `4k7`, `330 ohm`, `470Ω`, `100µH` -- finds the parts that take it, the one made for the value
  first: an electrolytic for 10 µF, a ceramic or film capacitor for 100 nF, the resistors and
  pots for 10k. A part number or a bare number is not read as a value, so `LM350` and `555`
  still find the parts they name. "Capacitor" shows each family, ceramic, film and
  electrolytic, where it listed one ceramic disc after another. The words a Turkish beginner
  types find parts and packages, with or without their marks: kapasitör, kondansatör,
  direnç, potansiyometre, buton, röle, sensör, transistör, diyot, kristal, ekran, entegre.
  And a part whose own name holds what was typed comes first: "soil moisture" gives
  SparkFun's sensor before the generic board that lists it among its aliases. A value typed
  this way becomes the value of the part it places, on the board and on the sheet, in the
  same undo step, so the Circuit step does not ask for it again; it goes only on a package
  that kind of value is fitted on, and a part with a value of its own (a 1N4007) keeps it.
- **Copper moves under the hand, like a part.** In the Select tool a press on copper picks
  it up at once, with no click to select it first: on an end -- anywhere on its pad, a part's
  pin included -- it moves that end; on a wire's or a jumper's corner, the corner; on a
  straight stretch, it slides the stretch sideways along the grid, the stretches beside it
  stretching to meet it and a leg put in from an end where needed, so the ends stay on their
  pads. A solder run slid is soldered on its new pads, and goes red before it is let go
  where it would short, as drawing does. Each drag is one undo step and Esc puts it back; a
  press let go where it went down still only selects. The cursor says what a press would
  pick up: a cross for an end or a corner, a two-headed arrow for a stretch, the four-way
  arrow for a part, which is now moved by its body.
- **Install and Restart, on Windows.** When a newer release is out, the header shows an
  "Update 0.25.0" pill and Home opens with a card at the top saying which version it is and
  what changed, with the one button that does what comes next. While Home is in front, its
  update card is the only notice: it shows the download's progress, the file once it is
  downloaded and checked, and a failed or refused install with the button to try again; the
  strip across the window comes back when you leave Home. On a copy installed with the
  Windows installer, once the download's checksum has matched, the strip offers Install and
  Restart: it asks about unsaved work as closing the window does, checks the file again,
  runs the installer silently behind Windows' own administrator prompt, and the installer
  opens the new version when it is done. Saying no at the prompt leaves the window open and
  the download kept, to try again. macOS, the AppImage and a copy unzipped somewhere else
  still stop at the verified download, and a `pip` install, which gets no download, is told
  to update with `pip install -U perfboard-studio`. The release notes are read in a dialog
  in the window, where they used to open on GitHub, and `PERFBOARD_STUDIO_RELEASES_URL`
  points the check at another feed for trying the flow.
- **Play lowers each part into its holes, and lays the copper.** In the 3D view's build
  playback each part drops in from about 15 mm above the board over 700 ms, easing down,
  and its solder appears when it lands; a solder run or a wire is drawn from its first hole
  to its last, 30 ms a millimetre, so a two-hole link is a flick and a long wire is not a
  crawl. Step forward does the same, and any new input -- a step, the slider, Pause, an
  edit -- finishes a drop still running. A board of 40 steps plays as smoothly as one of 4.
- **A wire on the schematic can be selected and cut.** A click on a wire used to select its
  net and nothing else, so no wire could be deleted. It now selects the wire, drawn thick
  with its corners, on a frozen sheet and on the drawn-for-you sheet the examples open on
  (Delete freezes it first, as drawing a wire does). Delete cuts the wire with its
  branches, and a pin it was the only wire to leaves the net; the status line says which
  ("R3.2 left GND"). A pin still joined by other wires stays, a two-pin net cut in its
  only wire is dropped, and Ctrl+Z brings it all back. Right-click ▸ Remove Line Only
  still takes the line alone.
- **Wires on the schematic follow a moved symbol, and are laid again where the move would
  spoil them.** A wire whose end moved used to slide its two end segments and keep its
  middle, so a long drag left it doubling back over itself, through a symbol or along
  another net's line. Now such a wire is laid again round the symbols, and a wire the move
  leaves clean keeps the corners it was drawn with. The drag shows the wires the drop
  saves, and the move stores them, so the file holds what the screen showed.
- **28 more modules and breakouts in the catalog**, with their pins named from the maker's
  own board files or manual and a check that says what each pin wants. As the header their
  cable plugs into: Adafruit's MPR121 touch sensor, RFM9x LoRa radio, ILI9341 2.8 inch TFT,
  MAX98357 amplifier, TMC2209 stepper driver, CCS811, LSM6DS3, BNO055, AS5600 and QMC5883P,
  TCS34725 colour, MAX31855 thermocouple and HMC5883L compass, MCP4725 DAC, ADXL345
  accelerometer, SHT31-D, AHT20, BH1750 and VL53L0X breakouts; SparkFun's TEMT6000, AD8232
  and MAX30105 boards; the HC-12 433 MHz radio, an FTDI basic header and the PCA9685 servo
  driver. Drawn as themselves on the board: Adafruit's TCA9548A I2C multiplexer on its two
  rows of twelve, and SparkFun's HX711 load cell amplifier on its two five-pin headers. The
  XL6009 boost module goes in off the board, on four wires.
- **A wire on the schematic is drawn corner by corner.** With the wire tool, click a pin or
  a wire, then wherever the wire should turn, then the pin or wire it ends on: it goes
  through every corner clicked, leaving and entering a pin along its lead and landing on a
  wire square, and the preview follows it to the pointer. A click on bare sheet used to call
  the wire off, so a wire went only where the route put it; two clicks with no corner still
  route it round the parts. Backspace takes back the last corner, and Esc or a right-click
  drops the wire, the tool staying armed for the next.
- **A wire on the schematic is reshaped by dragging it.** In Select, drag a corner of a
  drawn wire to move it, or drag anywhere else on the wire to slide that stretch sideways.
  The ends stay on their pins and the wire stays square, so dragging the straight wire
  between two pins down makes a U. Only the drawing changes, never the connection, and one
  undo puts it back. Esc during the drag calls it off.
- **An end of a wire on the schematic can be moved to another pin.** Select the wire, then
  drag one of its ends onto another pin: the wire now ends there, the new pin joins the net
  and the old one leaves it unless another wire still holds it. A branch on the wire
  follows it. A pin already on another net is refused rather than merging two nets, and an
  end let go anywhere but on a pin stays where it was.
- **A label on the schematic names the net it is put on.** The Label tool now takes a click
  on a wire as well as on a pin, and the name box opens on the net's own name. Typing a new
  one on a pin that is already wired renames that net -- N3 labelled GND becomes GND, a
  ground net -- where it used to be refused, because a pin cannot be on two nets. The class
  follows the name by the same rule as a rename in the Nets panel, so a class set by hand
  stays. A name another net already has is still refused rather than merging the two.
- **Cutting the wire in the middle of a fully wired net splits it in two.** A net drawn
  as a chain of wires stayed one net when a wire in the middle was cut, so its two ends
  were still joined by a name nobody wrote and the sheet no longer showed. Where every pin
  of the net is a wire end, the cut now leaves two nets: the larger piece keeps the name,
  the smaller gets the next free one ("N3") with the net's class and current. A net with a
  pin joined by name only stays whole, since the name still joins it. One Ctrl+Z. The status
  line says where the pins went -- "GND split in two: R3.1, R4.1 are now N3" -- as it does
  when a wire's end is moved off a chain.
- **44 more modules, boards and breakouts in the catalog**, with their pins named from the
  maker's own board files or manual and a check that says what each pin wants. As the header
  their cable plugs into: Adafruit's MPR121 touch sensor, RFM9x LoRa radio, ILI9341 2.8 inch
  TFT, MAX98357 amplifier, TMC2209 stepper driver, CCS811, LSM6DS3, BNO055, AS5600 and
  QMC5883P, TCS34725 colour, MAX31855 thermocouple and HMC5883L compass, MCP4725 DAC,
  ADXL345 accelerometer, SHT31-D, AHT20, BH1750, VL53L0X and VL53L1X distance, and APDS9960
  gesture breakouts; SparkFun's TEMT6000, AD8232 and MAX30105 boards; the HC-12 433 MHz
  radio, an FTDI basic header and the PCA9685 servo driver. Drawn as themselves on the
  board: Adafruit's TCA9548A I2C multiplexer on its two rows of twelve, and SparkFun's HX711
  load cell amplifier on its two five-pin headers; and, in 2D and 3D from the makers' own
  board files or drawings and their photos, SparkFun's Pro Micro, Seeed's XIAO RP2040,
  Espressif's ESP32-S3-DevKitC-1, and Adafruit's ADS1115 (the STEMMA QT revision),
  SCD-40/SCD-41 CO2 sensor, DRV8871 motor driver and MAX4466 and MAX9814 microphone
  amplifiers, each microphone with its electret capsule, and 1.14 inch 240x135 TFT with its
  glass; and SparkFun's ACS712 current sensor, thumb joystick and soil moisture sensor, the
  last on its three header pads with its gold probe fingers drawn. The ACS712 and the
  joystick are SparkFun's own boards by name: the ACS712's check says clone boards differ,
  and the joystick's that other thumb-joystick boards order their pins differently. The AI-Thinker ESP32-CAM goes in as its two rows of eight pins: AI-Thinker publishes no
  drawing of them, so their 22.86 mm spacing comes from two community footprints, and its
  check says so. The DFPlayer Mini MP3 player goes in as the sixteen-pin module it is, from
  its datasheet and DFRobot's drawing, drawn as a plain block since nothing measures what
  stands on its board. The XL6009 boost module goes in off the board, on four wires.
- **Copper is drawn by dragging, pad to pad.** With a drawing tool armed, press on a hole,
  drag, and let go on another: a run, a wire or a jumper in one gesture, a corner wherever
  the drag turns, previewed and checked as it goes exactly as clicks are. A press let go
  where it went down is still a click, so drawing corner by corner and finishing with Enter
  works as before, and a press on a part's pad never moves the part.
- **Auto-wire says, in the window, when a net was wired off the face it prefers.** The
  status line names how many, the Problems bar says "1 net off its face" in its neutral
  colour with the drawer closed, and a Faces group in the Problems drawer gives each net's
  reason (its pins on that face are under a part's body, the board has no pads there, or no
  clear way was found), a click lighting the net. It is information, not a problem: the
  badge does not count it and nothing waits on it. Redo Wiring says it too, also when the
  net came back exactly as it was, which is when the reason is most needed.
- **Two-sided wiring in the window.** On a board with pads on the component side, a net's
  Properties has a Face row (Either, Component Side, Solder Side), and its right-click
  menus have the same three under Net Face. A net set to the component side is wired there
  where it can, changing face through a pad with no pin, without any other switch.
  Wiring ▸ Wire on Both Faces lets every net do the same; it is off by default, kept with
  the window rather than the board, and greyed out where there is only one face. The step
  card and Auto-wire's status line count the vias ("3 vias"), and a piece of copper's
  Properties says where it joins the other face.
- **A net's Face row says what Auto-wire did with the face, and why.** Under the Face
  buttons, Properties says what the last Auto-wire or Redo Wiring did with the face the net
  prefers: kept it, or left it because its pins there are under a part's body, because no
  clear way was found, or some of each. The pins it reached beside a body are named, with
  the reason and the guide's word for the offcut ("J2.6 is under the body, so its wire ends
  in the free hole beside it, and a short lead offcut underneath joins that hole to the
  pin"), and the Problems drawer's Faces group says the same sentence with the net named. Copper laid
  before the Face was set stays where it is, since Auto-wire keeps the copper it finds: the
  row says so with **Redo Wiring of** the net under it, setting the Face says so on the
  status line, and an Auto-wire that leaves such a net says "GND is already wired on the
  solder side: Redo Wiring of GND moves it". A net that kept its face is no longer counted
  as one off it, on the status line or the Problems bar. After Redo Wiring of the net in
  front, the row says what the new wiring came to straight away, without clicking away and
  back. The chosen button in a row of choices in Properties (a net's Class and Face, a
  part's rotation) is now marked, as a toolbar's is.
- **Draw on: Solder Side | Component Side.** On a board with pads on both faces, the two
  solder tools show this choice under the banner while they are armed, and lay the run on
  the face it names. It is the solder side at every start and is not kept: it never follows
  the face being looked at, because the window opens on the component side. Turned over to
  the solder side with the component side chosen, the banner says the copper goes on the
  far face. A run is carried on from its end only on its own face, and a run made
  reinforced in its Properties stays on the face it was on. The wires keep their own face:
  a top jumper on top, a bare or insulated wire underneath.
- **A via is marked in 2D and 3D.** Where a solder run on the component side meets copper on
  the solder side in a hole with no lead, the board view draws an amber ring round the hole
  with a pale dot in it, from either face: it is the one hole a builder solders on both sides
  with nothing through it. In 3D it is a flush plug of solder in a copper rim on each face,
  at the holes the engine calls a via. The 1:1 sheet leaves it off, and the window's export
  and `--headless` now build that sheet the same way.
- **What you draw goes on the face you are looking at.** On a board with pads on both
  faces, the drawing tools lay their copper on the face in view, and Ctrl+F turns the
  drawing over with the board. Draw on: Solder Side | Component Side, under the banner
  while a solder tool or Insulated Wire is armed, turns the board to the face picked, as
  Ctrl+F does, and the banner names the face. An insulated wire drawn on the component side is laid as a jumper over the parts,
  corners and all; a bare wire always goes underneath, and the banner says why while the
  component side is in view. A run is carried on from its end only on its own face, and a
  run made reinforced in its Properties stays on the face it was on. A board with pads on
  one face is unchanged.
- **The step card offers "Try every wiring style…"** under the counts of what is worth a
  look in the wiring. Balanced stays the default: measured in the window, trying every
  style took 15 s on atmega328-relay to find the same wiring Balanced lays in 2.5 s. Taken,
  the best style's wiring is offered in place of the nets' copper, as one undo step, or
  it is said that the wiring there is already the best of them.
- **Redo Wiring Without This Wire**, on a wire's right-click menu and in its Properties.
  Redone in any style, a net came back with the same bad wire, because planning is
  deterministic; this wires the net again keeping clear of the holes that wire lay
  across, says so in the question and the status, and says what could not be wired
  without it before anything is applied. One Ctrl+Z puts it back.
- **The wiring says what it costs to build, and where.** Auto-wire used to finish on "No
  problems" and jump to Build over a board whose wires lay across pins 44 times
  (atmega328-relay, auto-wired). With nothing selected, Properties now keeps the wiring in a line ("53 wires, 1.3 m, 85 bends · 5 solder
  traces"), followed by what is worth a look: places a wire lies over a pin, places it lies
  over where other copper ends, wires stacked three or more deep, and rings of wires that no
  order can lay. Each count is a link that selects its wires. The Problems drawer has the same
  counts as a Wiring group, and the bar reads "Wiring to review" instead of "No problems".
  The Build step says how many wires are worth a look first. None of this counts as a problem
  or holds a step back. The numbers are the ones the autowire scoreboard holds the router to
  (`wiringstats`), so a count and the wires it selects cannot disagree.
- **A wire's Properties says what it lies across**, with the pins by name ("3 pins: U1.3, U1.4,
  C2.1 · 2 ends of other copper · 4 crossings · stacked over 2 wires"). It also offers its net's
  wiring: Select All, Redo Wiring and Remove Wiring of the net, as the right-click menu does.
  A finding about copper alone now selects that copper when clicked.
- **One net's wiring can be redone in a style of its own**, from its right-click menu or the
  arrow beside Redo Wiring in Properties. The Wiring Style menu stays as it is. Planning is
  deterministic, so redoing a bad wire in the board's style brought back the same wire. The
  question and the status line now say how much actually changes: how many pieces stay
  exactly where they are, how many are taken up and how many are laid. It used to say only
  "15 removed, 15 planned" over a plan that moved one corner.
- **Wiring ▸ Compare With Before** draws the wiring as it was before the last Auto-wire or
  Redo Wiring, dashed, over today's. Ctrl+Z used to be the only way to compare, and it took
  the new wiring away to do it. Every item in the Wiring menu now has a tooltip saying what it
  does.
- **An agent can wire a net again without one of its wires.** Wiring a net again with the
  same settings lays the same copper back. MCP's `reroute(without=<conductor id>)` wires
  that conductor's net again keeping clear of every hole it ran through or lay across, its
  ends and its net's pins excepted, and returns those holes as `kept_clear`.
- **A solder trace may run on the component side of a double-sided board, and a net may
  say which face it prefers.** This is the document's half of wiring on both faces; the
  checks, auto-wire, the build guide and the window follow. A board with no pads on the
  component side (single-sided, stripboard, a plain or solderless board) refuses one.
  **A file holding a component-side trace does not open in 0.24 or earlier**: they stop
  with `Conductors of kind "solder-trace" must have side "bottom", got "top".` A net's
  preferred face alone is only ignored there, with an "Unknown property" warning.
- **The checks know which face solder is on.** A trace on the component side of a board
  with no pads there is an error (`no-copper-on-face`), and a file holding one still opens
  to say so. A component-side trace under a part's body is reported as copper hidden under a
  part: copper on that face goes in after the parts, so under one it cannot be laid.
- **Auto-wire can lay solder on both faces, and keeps a net on the face it prefers.** The
  engine's router takes `faces="both"` (off by default; the window's switch comes later):
  on a double-sided board a solder trace may run on either face, changing face through a pin
  of its net for free or through an empty hole, a via, at the price of one more joint to
  fill and check. A net's preferred face is a price on every step off it, not a rule, so a
  blocked face is still left; a net that prefers the component side has both faces even
  with `faces` left at `"solder"`, and it alone, since that choice is the more explicit
  one. A plated hole is one piece of copper, so solder on top closes
  the hole underneath too, and two traces cannot cross on opposite faces any more than on
  one: a trace goes on top only for a net that prefers it. What the second face does give
  everyone is room for wire: a wire may go over the component side, along the grid, where it
  lies across no pin and under no part, and so across none of the solder side's joints,
  ends and wires, and never ends at a pin its own part's body covers on top. On
  atmega328-relay one wire of 58 goes over; on arduino-io-shield the one that did ended
  under a header's plastic, so none does. The auto-wire scoreboard gains `--faces`,
  `--prefer NET=top|bottom` and a `via` column.
- **Auto-wire says so when a net is wired off the face it prefers, and why.** A preference
  is a price, so a blocked face is left, and before this nothing said a word: the shield's
  GND set to the component side came back wired entirely underneath, because every GND pin
  on top is under J2's plastic, and the setting looked ignored. Now, when more than half of
  a net's connections have no copper on its face, the plan says "GND prefers the component
  side, but its pins there are under J2, so it is wired on the solder side" (or how many of
  how many, or that the board has no pads there, or that no clear way was found), in
  English and Turkish. A part is named only for the connections whose pins it covers, and
  the rest are counted apart ("1 because its pins there are under J2, 3 because no clear way
  was found for them there"). A pin under a body that was reached from the hole beside it is
  said too ("J1.2 is under the body, so its wire ends in the free hole beside it, and a
  short lead offcut underneath joins that hole to the pin"; "under the bodies" when the
  pins are several parts'), even when the net kept its face, since that is copper on the
  other side.
- **A net set to a face stays there wherever it can, and the setting costs no warning.**
  Auto-wire ranks a connection kept on its net's face ahead of any other, unless it would put
  a pad beside another net's; the style it picks has no more warnings than the others, then
  the fewest connections off the face. A wire over the parts may end in a free hole beside a
  pin its body covers and reach it with a short offcut of bare wire underneath, the way
  ground is run over the parts to a header. On the examples, GND set to the component side
  is on top on 16 of its 54 connections instead of 5, for 64 mm more wire and no warning (2
  before); over every example and test board, with both faces open, 3 warnings instead of
  11, for 429 mm more wire and 185 fewer pads of solder. A board where no net has a face is
  wired exactly as before, which the scoreboard confirms row for row. For the window and
  agents, `autoroute.nets_off_their_face` names a net whose copper is all on the other face,
  as one wired before its face was set is, since Auto-wire keeps the copper it finds.
- **No copper is laid, or asked for, where a part sits on its own pin.** A header's plastic,
  a chip, a terminal block or a switch sits on the board over its pads on the component side,
  so no joint can be made there once it is fitted. Auto-wire never ends or runs copper on the
  component side at such a pin; copper drawn there by hand is reported by the new
  `copper-at-covered-pin` check (an error, or a warning saying to leave the leads long for a
  part that stands on them), and the build guide's step says not to build it as drawn. A
  trace on the component side also pays more for passing beside another net's pin, since it
  is soldered after the parts are in. Auto-wire's style sweep over every example and test
  board, with both faces open and GND preferring the component side, leaves 11 DRC warnings
  (14 before this price, 24 with everything on the solder side); on the example boards
  alone, 2 (13 on the solder side). With the preference made strong (below), 3, and none on
  the examples.
- **The build guide says when to lay the component side's solder and where its vias are.**
  Its runs open phase 7, after the parts, since solder in a hole before its lead keeps the
  lead out, and before the long wires; phase 7's title says so, in both languages, only on
  a board that has some. Each via gets one line on the step that lays the solder side's
  copper into it (fill the hole until the solder shows on top), and one continuity probe
  across it after phase 7, so a hole whose plating did not take is found by itself rather
  than as a net that fails.
- **Agents can wire both faces too.** MCP's `add_solder_trace` takes `side`, `create_net`
  and `update_net` take `preferred_side` (and `clear_preferred_side`), and `autoroute` and
  `reroute` take `faces`; the result names the `vias`, and the `"best"` comparison counts
  each style's `face_changes`. `autoroute`'s and `reroute`'s `face_notes` name a net wired
  mostly off the face it prefers, with the reason and the parts covering its pins, how many
  connections those parts account for (`off_covered`) and the parts whose pins were reached
  from beside them (`reached_beside`).
- **Rails on a stock board's finger strip.** The copper strip down the long sides of the
  stock boards, outside the grid, takes solder now: a rail along it, and a bridge from a hole
  beside it onto its finger, the way ground and power are run on those boards. A finger is
  named by the hole it stands beside and its edge -- `A7/L` is left of A7 -- in every message,
  and the build guide says so in words the first time. Only solder goes on a finger, and only
  on a face it has copper on; a wire still needs a hole. A bridge crosses more bare board
  than solder spans, so it is laid over a wire spine, and DRC warns of one that is not and of
  a rail joined to nothing. Auto-wire reaches a rail of the net it is wiring as it reaches a
  pin, and never another net's. In the window, a right-click on the strip offers Make This
  Strip a Rail…: the net (ground first), the two fingers it runs between and the bridges,
  ticked where the net already reaches the hole beside, laid as one undo step; a rail with
  no bridge is allowed and said to carry nothing. Agents lay one with MCP's new `add_rail`,
  built by the same code, on a board put on with the new `use_stock_board`: a stock board as
  it is sold, its border, strips and corner screws in one undo step, as the window's board
  chooser puts it on (69 tools). The 2D and 3D views draw a rail on its finger's copper,
  which on most stock boards is not one pitch past the last hole: on the 6 x 8 cm board that
  point is the gap between two fingers.

### Changed

- **Copper joined to no pin is a warning.** A run or wire left on empty holes is counted on
  the Problems bar and in the Checks step. Before, it was listed only in the findings' last
  group, under "Matches the circuit: 7 of 7 nets". Every LVS row now goes to its place: a
  click frames its holes and selects its copper or its parts.
- **Measure says what to click and gives the answer in its banner.** Click the first hole,
  then the second. The holes across, mm between centres and steps of solder trace appear
  over the board, not at the far end of the status bar.
- **A sheet drawn for you looks the same after your first edit.** The first change to a
  sheet drawn for you turns it into a hand-drawn one, and that used to redraw it: symbols
  moved onto the grid and their wires were laid again, every ground and supply changed
  shape, and net names moved, 13 of them across four of the examples. The sheet drawn for
  you now keeps every symbol on the grid, draws each ground and supply at its pin as the
  hand-drawn sheet does, and both kinds name a net by one rule, over its longest level run,
  so the first edit moves no symbol, no wire, no rail and no name.
- **A ground points down and a supply up, at its pin.** A ground or supply runs out of its
  pin along the pin's row and turns, down to a ground's bars or up to a supply's bar with
  its name beside it, wherever the pin is on the symbol. They used to run to a lane of their
  own between two rows of parts. The sheets drawn for you come out a fifth to a third wider
  for it, so on a big board more net names wait for a closer zoom: 17 of 39 on
  atmega328-relay in an 820 × 710 panel, where 11 did.
- **The board's tool rail shows every tool.** The two solder traces, then the three wires,
  each on its own button and key, with a hairline between kinds. The conductor groups are
  gone, along with their chevron, right-click and press-and-hold. A tool's name pill now
  also says in a line what it lays. On a solderless breadboard the solder tools and bare
  wire leave the rail, and the empty run's hairline goes with them.
- **Both Faces | This Face in the board's corner pill** switches whether the copper on the
  far face is drawn through the board; before, this was only a tick in View ▸ Show on the
  Board. "This Face" is whichever face is in front, so it turns with Ctrl+F. On a
  solderless breadboard it is not shown, since nothing is ever on the far face. In a view
  too narrow for the whole pill, its Show button gives up its word first and then the
  switch goes; the setting is still in Show ▾ and the View menu.
- **Ctrl+F turns the board over where you can see it**: a quarter-second turn about the
  middle of the view, so which edge went where is plain. A second press lands it at once.
- **On a narrow window the header's search becomes a magnifier**, so the step bar keeps the
  name of the step you are on.
- **Home is laid out anew.** A sidebar holds New Circuit and Open… and lists the page's
  places -- Home, Recent, Examples, Tour -- lighting the one you have scrolled to. The board
  you opened last stands in a banner with its picture, its six steps and what to do next,
  and Continue (or Enter) opens it. Your other boards are a row of picture cards that say
  when each was saved, with Show All for the rest. A first start has the same banner,
  saying what the app does and offering the tour. The page is ruled as a faint blueprint
  grid. None of it holds back the first frame: the last board's checks and every picture
  are worked out once Home is on screen.
- **The circuit check speaks the window's language.** In a Turkish window its findings --
  a value missing, a pin connected to nothing, a chip with no supply or ground, a net with
  one pin, a part drawn the wrong way round -- are said in Turkish in the Problems panel and
  in the tooltip of a ringed pin on the sheet, as the board's checks already were. The check
  itself, Copy All, the MCP server and `--headless` keep the engine's English.
- **A finished board leads with "Ready to build".** With nothing wrong and nothing left to
  wire, the bar under the board says so with a green tick, and the wires worth a look are
  "optional: 4 wires to look at" in the plain colour rather than an orange "Wiring to
  review". The Build step's hint starts with "Ready to build." and offers the look after, and
  in Properties the counts and Try every wiring style… fold under one "Worth a look, if you
  like" link. Before the board is ready they are listed as before.
- **The board question speaks in wiring work.** "Wiring at 108% of the roomy board's cost"
  is now "builds just as well, with 8% more wiring work", or "harder to wire: 31% more
  wiring work". The verdicts are unchanged.
- **The Problems bar says what fits.** At 1366 px it stopped mid-word ("Matches the circuit:
  7 o"); now its facts are said short when they do not fit ("7/8 nets match", "4 to look
  at"), the last are dropped if that is still too long, and the tooltip lists them all.
- **An empty board stops saying "Choose a Board" once one is chosen**, and says that the
  blue button at the top right puts the parts on it.
- **The board's tools can be told apart at a glance.** Connect, Solder Trace, Bare Wire and
  Insulated Wire were each a line between two dots. Now solder is beads along a row of
  pads, a wire is bent from hole to hole, an insulated wire wears a sleeve, a jumper arches
  over a part, and Connect is a dashed link, because it lays no copper. Pointing at a tool,
  on the board or the schematic, names it and its key at once, instead of a tooltip a
  second later. The chevron beside the
  solder and wire buttons lists their tools, each with its key and a line on what it lays.
  The first time a tool is picked, the banner over the board says what it lays.
- **Picking a tool brings its canvas forward.** A board tool armed while the schematic is in
  front brings the Board view forward, and a schematic drawing tool armed from the board
  brings the Sheet forward, so a tool is never armed on a canvas out of sight. C, with
  neither canvas focused, arms connecting on the one in sight.

- **Auto-wire no longer builds a tower of wires.** Lying across another wire's end puts the
  new wire above it, so the router now prices that by how high the wire underneath already
  stands. On atmega328-relay the tallest stack goes from six wires to four, wires lying
  across a pin from 22 to 13 and across another wire's end from 14 to 6, for 9.7 % more
  wire and 9 more bends; the shield and nano-relay lose their last wire across an end. Six
  wires deep had to be soldered in one fixed order and could not be reworked.

- **Trying every wiring style says which one it is wiring, and Cancel stops it.** The
  progress label names the style ("Wiring in “Balanced” (1 of 4)…"); Cancel stops
  between styles and keeps the best of those already wired, and the status line says how
  many it chose from. Cancel used to do nothing until the last style was done.

- **Auto-wire's status line counts what the step card counts.** It said "55 connections
  wired across 24/24 nets, 24 needed an insulated wire or jumper, 2 wiring orders tried"
  beside a card saying "53 wires · 5 solder traces"; it now says the copper just laid in
  the card's words, and keeps the connections left unwired and the pads to measure.

- **Solder and wire have a surface in the 2D view.** Chosen from candidates rendered on both
  faces: a solder run is a lit ridge with a domed joint on every pad, its width following the
  run's buildup (light, normal, heavy); a wired run shows its tinned spine through the solder
  and a stub past each end. A bare wire is a tinned round, an insulated wire a sleeve over a
  tinned core stripped back at each end, and a top jumper is lifted off the board by a shadow
  where it used to be dashed. Copper on the far face keeps its band, now with the spine.
  The 1:1 print is unchanged: flat copper, a dashed jumper, hatching through the board.
- **Copper drawn by hand says what it would do before the click.** The preview turns red at
  the hole where a run would join another net's pad or a wire would cross bare copper, and
  amber where a wire would lie along another wire. The banner names it ("F2: this would join
  LED_A to GND, a short"). The click is still taken, because a short is the checks' to report
  and not the command's to refuse. After the click the status line says what the copper
  joined ("Drew bare wire G6 → F2: on GND", or "not on any net yet") or what it did wrong, with
  Ctrl+Z. The answers come from the predicates DRC and LVS use, so the preview and the checks
  agree.
- **A drawing tool stays armed after each piece of copper.** It used to let go after every
  run and wire, so ten wires took ten presses of W. Esc, another tool, or Enter with nothing
  drawn leaves it.
- **Hand-drawn copper joins the net it meets.** A net used to be claimed only when both ends
  were pins of one net, so a run drawn on from another run's end, or a wire to its own net's
  copper, went in on no net. Redo Wiring then skipped that copper.
- **Copper is deleted without a question,** as labels are. The status line says what went and
  that Ctrl+Z brings it back. Parts still ask.
- **Remove Wiring of a net.** In the Nets panel's menu and on a conductor's right-click menu,
  next to Redo Wiring and Select All of the net: it takes up that net's copper as one undo
  step and lays nothing back.
- **A wire is drawn along the grid.** Two clicks off a row give an L with one corner, the way
  the router lays a wire, where they used to give a diagonal; `/` turns the corner the other
  way. A wire now takes as many corners as it is clicked, like a run, and finishes on Enter, a
  right-click, a double-click or a second click on its last hole. A top jumper is still two
  clicks and straight.
- **A run drawn on from its own end is the same run, longer.** It used to start a second,
  separate run on no net. Extending it is one undo step, and the status line says "Extended".
  Only runs: a wire touches only its ends, so a new wire is started from a wire's end.
- **Copper is reshaped by its handles.** The one conductor selected shows a square on each end,
  and a wire on each corner too. Dragging one moves that end or corner, checked as it moves
  the way a drawn conductor is, and putting it down is one undo step. A run's end dragged back
  over the run shortens it. Esc puts the handle back.
- **A click where copper lies on copper takes the next one each time.** Where a run and a wire
  follow one row, only the top one could be selected, and Delete took the wrong one. The status
  line says "1 of 2 here".
- **The banner counts while copper is drawn.** It shows the ends, the pads a run will solder or
  the length of a wire, the net, and how to finish. On FR-1 and FR-2 a plain run past the
  length the checks warn at adds that Shift+T lays it with a wire inside.

### Fixed

- **No draw ring past the board's edge.** The next click's ring is drawn only over a hole.
- **A wire on a sheet drawn for you can end on another wire's middle.** The T was looked
  for only on wires already drawn by hand, so on an example's sheet the click put a corner
  there and the wire went on. Now the wire takes the T, and one Ctrl+Z puts the sheet drawn
  for you back.
- **Selecting a part on the sheet keeps its supply and ground their own colour.** A lit net
  turned blue, so selecting the regulator turned +5V and GND blue with it. A lit net keeps
  its colour, drawn heavier on a glow of the accent.
- **A net's name on the sheet no longer covers a ground or supply, or runs off the edge.**
  Held at a readable size zoomed out, XTAL1's name covered U1's ground on the ATmega board,
  and RELAY_DRIVE printed as "ELAY_DRIVE" at the left edge. Such a name tries on its wire,
  then under it, and otherwise waits for a closer zoom.
- **The line to a connection still to make points at the nearest copper.** A wire whose end
  was dragged off a pad drew its dashed line from the pad to the far pad the wire still
  reaches. Now it is drawn to the wire's free end, or to the nearest hole along a solder run.
  The count of connections left is unchanged.
- **The Turkish window no longer calls a part without a value worthless.** It was
  "değersiz" on the Circuit step and in the Library's placing hint, which reads as
  "worthless"; it is "değer eksik", a value missing. The check's line for parts not yet on
  the board named them as "the bodies of" the parts, from a field a face note shares, and
  now names the parts. A hole hint said the bare "tıkla" where every status line says
  "tıklayın", the refusal for a pin already on another net said the bare "ayır" where it
  now says "ayırın", and the bar's short "tezgâhta 1" now says one of what.
- **Undo labels count in words.** Where a count could be one, the Undo and Redo labels said
  "(s)": "Delete R1 and its 1 connection(s)", "Add net VCC with 1 pin(s)". Now they say
  "its 1 connection" and "3 pins", for conductors, notes, labels, jumpers, tracks and links
  too, and Auto-wire's own say "Re-route 3 nets", "Autoroute stripboard: 1 cut, 4 links" and
  "Autoroute breadboard: 1 jumper", in both languages.
- **Opening a board no longer gives the parts library half the window.** A window closed
  on Home at its first start saved panels that had never been sized, and every start after
  replayed them. Such a layout is now put back to the opening widths.
- **The Problems bar's count badge shows its number.** It was a coloured sliver as wide as
  its digits, with the count cut off at its rounded ends, at every window size and in both
  languages; it now has room either side of the number.
- **A fitted schematic is clear of the bars over it.** On a 1366 x 768 screen the sheet was
  fitted to the whole panel and ran under the zoom and Arrange bar in its corner, where a
  wire could not be grabbed (C3's, on nano-relay). Fit now leaves the tool rail and that bar
  their room, as the board view always has, by the same measure.
- **Cutting the trunk of a T on the schematic says what went with it.** A branch drawn onto
  a wire goes when that wire is cut, since it would otherwise join nothing; on nano-relay,
  cutting COIL's trunk took the branch from Q1.1 and the whole net with it, and the status
  line named only the pins. It now names the branch and the net: "The branch from Q1.1 went
  with it. COIL is gone: K1.2, D1.2, Q1.1 are on no net now."
- **What the schematic could not draw is said in the window's language.** The line under
  the sheet that lists what it drew differently -- a net with only one pin drawn as a stub, a
  pin not on the sheet, parts parked at the right-hand edge -- was English in a Turkish
  window. It is said in Turkish there now; `--headless` and the MCP server keep the engine's
  English.
- **One Ctrl+Z takes back the first edit of an example sheet.** The first change to a wire
  on a sheet drawn for you -- dragging the middle of a wire on atmega328-relay, say -- turns
  it into a hand-drawn sheet, which then still redrew it. That was its own undo step, so one
  Ctrl+Z took back the edit and left the changed drawing on the screen, and it took a second
  to get the sheet back. The edit and the change to a hand-drawn sheet are now one step, and
  the status line says once that the sheet is drawn by hand from now on.
- **A label on the board is no longer edited by a drag of something else.** A label whose
  offset from its hole was off the quarter-millimetre step it snaps to -- both of the
  nano-relay example's -- counted as moved from the moment it was drawn, so every drag of a
  part wrote it back snapped, and Undo showed an "Edit a label on the board" nobody made.
- **A board the size question offers is never refused once chosen.** Its trial judges each
  board with the copper stripped, so with the parts taken off and the wiring left on, a
  smaller board was offered and then refused over a wire in a bare warning ("Conductor
  cond-133 passes through L23"). The window now says how many conductors, track cuts and
  labels the new board has no room for and takes them up with the board, in one undo step;
  Board ▸ Design the Board asks the same. `board.applyPreset` takes `take_up` for it, and a part the new
  grid strands still refuses the board.
- **Lay the Rail waits for a bridge.** With no bridge ticked the button stayed on, and the
  rail it laid carried nothing and came back from DRC as a warning straight away; the
  default net is often one with no pin beside the fingers, so that was the first thing a
  click did. The button is off until a bridge is ticked, and the dialog says so.
- **Wire on Both Faces says when it laid nothing on the component side.** The router puts a
  net there only where that comes out shorter, and on every example board it never does, so
  turning it on and running Auto-wire gave the same board and not a word. The status line
  now says so, and that a net's Face set to Component Side is what puts a net there.
- **A gap the guide checks at the bench has one name.** Auto-wire's status line said "1 pad
  to measure for isolation", counted from the planner's pads, beside the Problems drawer and
  bar saying "1 to check at the bench", counted from DRC's findings. The line now says the
  drawer's words with the drawer's count.
- **A count is said as words: "1 part", "3 parts", never "3 part(s)".** The undo labels a
  part or a component gives ("Place and arrange 8 parts from the schematic", "Rotate 1
  component", "Paste 2 parts and 1 connection"), the schematic's ("Delete 1 wire on the
  sheet", "Move 3 symbols on the sheet"), an agent's ("Place 3 imported parts", in Turkish
  in a Turkish window), every count the window's status line and questions say, the Parts
  panel's pin counts and the 2D view's measure and drag banner.
- **A board opened while Home is showing comes to the front.** Home's own cards left Home
  first, but the menu bar stays under it, and File ▸ Examples, Open, New Board and the
  command palette opened the board behind Home, which stayed in front with nothing saying
  a board had arrived. Whatever brings a document now takes Home away.
- **Home keeps the menu and the search.** Home took the whole header away, its menu with
  it, so Check for Updates could be reached only by opening an example first. Over Home the
  header now keeps the menu and the search where they are over a board, and leaves out what
  is about a board: its name, the steps, Undo and Redo. Opening something, the language, the
  theme and Help run over Home; any other command, from the menu or the search, brings the
  board back first and runs there, so it no longer changes a board nobody can see.
- **An example drawn but not yet built is pictured on the window's own sheet.** Its card on
  Home showed the print export, a white page glaring on the dark Home and narrower than the
  boards beside it. It now shows the sheet as the window draws it, dark in the dark theme and
  light in the light one, filling the card's picture as a board does. The export is
  unchanged.
- **One word for each face in English.** The Face buttons, the Draw on bar and the face notes
  said "component side" while the status bar, the Flip and 1:1 PDF menu items and the help
  glossary said "parts side". It is "component side" everywhere now, which is what the
  printed sheet already said; the Turkish was already one word.
- **Counts read as words on the wiring path.** "beat 3 other style(s)", "2 out-of-date
  conductor(s) removed first" and four more like them now say "styles", "conductors" or the
  singular, as the rest of the window does.
- **A long banner over the board wraps every time, clear of the tool rail.** Once wrapped
  to the room it came back on the next mouse move as one line cut off at both ends, and it
  lay over the tools down the left.
- **A wired solder run that bends on the far face is a line again.** Seen through the board,
  its spine was drawn with the joints' fill still set, so a run turning a corner on the other
  face showed as a solid triangle over every hole inside the bend.
- **A long rail is named by its fingers.** `solder-trace-too-long` named a rail's ends as
  "(col -1, row 2) to (col -1, row 8)" rather than "A3/L to A9/L", and so was shown in
  English in the Turkish window. MCP's `add_edge_connector` takes `face="both"`, which the
  stock boards' strips are and which it used to refuse.
- **The Bare Wire and Insulated Wire tools say how they draw.** Their tooltips still said
  "Click both ends." from before a wire could turn; they now say to click where it starts and
  wherever it turns, and that Enter, a right-click or a double-click finishes.
- **A finished run no longer says it is stopping.** Closing the progress dialog counted as
  pressing its Cancel, so every Auto-wire, Auto-place and board trial long enough to show it
  said "Stopping, and keeping the best found so far…" as it closed.

- **A line no longer cuts through the Problems list.** A separator handle Qt kept from the
  window's first layout stayed where the views' column ended, and the open drawer's third
  row, "Board check (DRC)", was drawn with a line through it.

- **Copper is no longer asked for under a part turned onto the solder side.** On a
  double-sided board, a header or a chip turned over onto the solder side sits on its own
  pins there, and its leads are soldered on the component side; solder-side copper drawn to
  one of those pins was reported by no check, and the build guide asked for a joint under
  the plastic. `copper-at-covered-pin` now reports it on either face, the guide says not to
  build the step as drawn, and Auto-wire reaches such a pin from the component side. Three
  checks that were shown in English in the Turkish window -- this one and the two rail
  warnings -- are now said in Turkish.
- **joint-under-body no longer flags a DIP's own pins at random.** On a single-sided board,
  a DIP turned onto the solder side was reported as sitting over one row of its own pins at
  some places and turns and not at others, by a rounding error: the edge of its body runs
  exactly along its pin rows. A DIP's pins are beside its body, so it is never flagged; a
  pin header, whose plastic really does sit over its pins, still is.
- **Copper drawn exactly over copper is not laid twice.** A run over pads a run already
  solders, or a wire along exactly another wire's line, went in as a second identical piece
  without a word. The banner now says the copper is already there before Enter, and Enter
  adds nothing and says what it is joined by.
- **Undo names copper by where it runs.** "Undo Reroute conductor cond-8" and "Undo Delete
  bare-wire cond-3" named an id nobody had seen; they now say "Reshape solder trace I6 to L5"
  and "Delete bare wire G6 to F2", and adding copper says "Add bare wire ...": the kind in
  the guide's words in English as in Turkish, where it was its id with the hyphen in it.
- **Picking a net in the Nets panel clears the board's selection.** The selection stayed out
  of sight while Properties showed the net, and Delete removed a run picked a minute before.
- **Redo Wiring of the Selection takes a selected conductor's net.** It asked for a net or a
  part instead.
- **The "Drawing…" hint leaves the status line with the tool.** It used to stay through the
  clicks and selections after a cancel.
- **A board of a system with nothing on it is no longer "ready to build".** With every part
  placed and a board still empty, the step bar said "N/N placed · ready to build" over it. Place
  now says the board is empty, its hint says how parts reach it (Move to Board from another
  board's part, or remove it in Properties), and Next shows that board.
- **The Library's search is cleared when another document opens.** A search typed over the
  last document ("9V") stayed, and the Library opened on the next one showing two parts.
- **Shift+M with the build guide in front keeps the part selected.** The guide rebuilt after
  the edit and showed its current step on the board, which selected that step's part, so
  Properties described a different part from the one just turned over.
- **An example opens with its names in the window's language.** A Turkish window opened the
  two-board example on boards called "Relay driver" and "Supply"; the copy opened now carries
  the names translated, in the strip, the System view, the guide and anything saved from it.
- **Solder is wet tin in the 3D view.** A bright, smooth metal with a sharp highlight instead of
  a broad matte grey, the same shape as before with a slightly fuller joint; a run's width and
  height follow its buildup, and a wired run shows its spine in the waists and past each end,
  as it does in 2D.
- **Auto-wire no longer hands back a board its own checks complain about.** The solder and
  lead-bend styles laid plain solder runs up to 20 pads long where the checks call anything
  past 6 too long (and, on phenolic board, a risk of lifting pads), and the style it picked
  on four of the seven examples was one of those two. Every style now keeps the checks'
  limit and solders a bare-wire spine into a longer run, and the comparison between styles
  counts the warnings and errors each plan would add: a plan that adds an error never
  wins, and each warning weighs half a wire.
- **Wires no longer come down through one another in 3D.** A wire lying across the hole
  another wire ends in was often drawn below it, so the other one came down to its pad
  straight through it: 14 places on atmega328-relay once auto-wired. A wire lying across
  another's end is now always drawn above it, two wires sharing a stretch of one line are
  never drawn at one height, and a board stacks the same before Save and after Open (it
  used to depend on the order the wires were made in). The build guide lays a face's wires
  lowest first, so the one underneath goes in before the one lying over it.
- **Wires are hookup wire in the 3D view.** An insulated wire is a glossy sleeve over a copper
  core stripped two millimetres at each end and bent down into its hole; it stands a little off
  the board with a soft shadow under it, bows up slightly along a long run (a top jumper a
  little more, as a low arc over the parts), and bends wide along its path and tight where it
  turns into the hole. A bare wire is tinned silver. Wires that cross are lifted further apart
  to make room for the bow.
- **Auto-wire no longer lays wires that would have to lie under each other.** A wire laid
  along the grid now goes round the holes where something is soldered -- a pin, or another
  wire's end -- where a free row costs little more, and goes almost any way round rather
  than lie across the end of a wire that already has to lie over it: two such wires can be
  soldered in neither order, and on atmega328-relay and arduino-io-shield they were drawn
  through each other. On every example board, auto-wired, the wires lying across a pin
  fell from 110 to 44 and the tallest stack of wires from 8 to 6.
- **A wire laid across a soldered lead is drawn over its stub.** A lead is trimmed about a
  millimetre past its joint, and a bare wire or a jumper drawn across that hole lay flat
  through it in 3D and in the STEP model. It is now lifted one level clear, on the face the
  lead comes out of.
- **Auto-wire looks at its wires again once they are all laid.** Each wire was routed
  against the board as it stood when its turn came, before the wires after it existed; now
  each is laid once more against all the others and moves where that is cheaper. On the
  example boards, auto-wired the way the window does it, wires lying across a soldered
  joint fell from 44 to 37 and across another wire's end from 29 to 20, and the 555 timer's
  wires cross no joint at all. Auto-wire takes no longer: the router now remembers which
  holes each run of copper lies over instead of working it out again for every wire.
- **"Try every style, keep the best" no longer picks a board with more to measure.** It
  priced a place where solder runs close to another net's pad at a third of a wire, though
  the router itself steers round one as if it were two thirds, and it did not look at bends
  or at what a wire lies across at all. On the NE555 example it chose bent leads with 15 DRC
  warnings over a board with none, to save nine wires. Every one of those is now priced as
  the router prices it. Over the example and test boards the boards it picks carry 24
  warnings where they carried 97 and half the pads soldered along (470 where 955), for more
  wire (192 wires where 144, 4.4 m where 3.3 m). The report and the agent's comparison say
  each style's bends and the joints and wire ends its wires lie across.
- **"Try every style" no longer buys a warning with less wire.** A DRC warning was priced
  as five wires' worth of effort, so a style that saved more than that took it. Plans are
  now compared warnings first, then wires lying across a pin or another wire's end, then
  connections off a net's face, and only then effort, on every board rather than only where
  a net prefers a face. After the four styles one more plan is tried: the least-work one,
  with the nets it was warned about wired again in the same style, clear of the pads that
  warned. When it wins it takes its style's place, and the status line's tooltip adds how
  many nets were laid again. Over the example and test boards the warnings it leaves fall
  from 24 to 3 and no board gets worse, for about 0.9 m more wire, and the sweep takes no
  longer. Most of the wire is the relay board's supply, which goes from bent leads with 12
  warnings and 139 soldered pads to a balanced plan with none and 5.

## [0.24.0] - 2026-11-10

### Added

- **Several boards in one document, joined by cables.** A circuit built on a supply board
  and a controller board is one document with one design: the Board menu's Add Board adds
  a board, and from then on a strip over the Board panel picks the board in front, each
  by its name and stock size, with **System** first. Every edit, undo step, DRC run and
  render acts on the board in front; the circuit, the sheet, the Parts list, ERC and LVS
  read every board. A board nobody named is called by its place ("Board 2"), and the window
  reopens a file on the board it was left on. **Add Cable** takes a connector at each end and
  pairs the wires by net; what is not certain is left unpaired and named (a net with no
  counterpart, or a net on two pins of one connector), and the cable goes in as one undo step.
  **Move to Board** moves a placed part to another board in one step, from its right-click
  menu or by dragging its symbol from the schematic onto the board in front: the copper that
  ran to it comes off with it, so nothing is left ending in an empty hole, a cable fitted to it
  follows, and the status line names the board that needs wiring again, with Show to take you
  there.
- **System view.** Every board side by side with the cables between them, each wire in the
  colour it is cut in. A cable leaves each board by the edge nearest its connector and
  runs round the boards, never over them, its wires side by side; a double-click opens a
  board. With System in front the 3D panel shows every board in the same row, and the
  cables run from pin to pin, out of a DuPont shell over a pin header and out of a
  side-entry terminal's mouth. A cable hangs under its own weight and is drawn as long as
  it is; one shorter than its ends are apart in the row is drawn taut, and the status line
  says so -- as information, since the row is not where the boards will sit. Properties shows
  the system there: its name, its boards and cables, Add Board and Add Cable. A click on a
  board, in the view or in 3D, shows its name, size and contents, with Open and Remove Board;
  a click on a cable shows its reference, its two ends, each wire pin to pin in its colour, its
  length and a note, with Remove Cable, and what is picked is tinted in 3D. On a board of
  several, Properties' Name is that board's own, and the header says which board is in front,
  or System, beside the document's name. A board added with nothing on it says how parts reach
  it: from the Library or the schematic, or by Move to Board.
- **The system is checked as one circuit, and the harness is built last.** LVS joins the
  boards' copper through the cable wires. A net split across two boards that no wire carries
  is an open, said with the boards it crosses. A cable wired across is said as itself, by its
  wires' colours ("W1's red and black wires are swapped"), rather than as a short and two
  opens, and the System view draws it red. A finding on one board is said with the board's name
  before it, in Turkish as in English ("Supply üzerinde: …"). Once every board is built, each
  cable is a step under "9. Harness" in the build guide: what to cut (each wire to the cable's
  length plus stripped ends, in its net's colour and gauge), where each end goes by board,
  connector and pin, and the checks before power (continuity end to end, isolation between
  neighbouring wires on different nets). The cut list gets a row per cable wire, and the HTML
  and JSON exports a harness section, each only when there is a cable. A board's own checks
  measure only the pins on that board: +12V on two boards is checked on each up to its
  connector, and the harness checks the cable, where the guide used to chain a probe through a
  pin on the other board.
- **MCP: several boards.** `select_board` puts a board in front and every board tool acts
  on it; `add_board`, `rename_board`, `remove_board`, `move_to_board`, `add_cable`,
  `remove_cable` and `get_system_info` (what each board holds, what each cable carries,
  and the system's LVS). 67 tools, each in `docs/MCP.md` with its reason.
- **An example of two boards: `examples/relay-and-supply.perf`.** The Nano relay driver and
  the LM317 supply drawn as one schematic and built on two stock boards, cable W1
  carrying +12V and GND from one to the other: each board sized, placed and routed on its
  own, LVS clean across both through the cable, and a guide for each board ending with the
  harness. Its `.net` is the KiCad export of the whole schematic.
  Home shows both boards in its picture and counts the parts on both, and it opens on
  System.
- **A part can go on the solder side, turned over.** A part has a face, and on the solder
  side its body is below the board and its pins are reflected, both set by one command and
  one undo step (`component.setSide`, and `component.setSideMany` for a group). Before
  this, mirroring a part reflected its pins and left its body standing on the component side
  in 3D, in DRC, in the STEP export and in the guide. Now bodies are compared only with bodies
  on their own face, the 3D view and the STEP model hang the part below the board, the router
  lays no copper under it, and the guide fits it at the end of phase 7, over copper already
  laid. Two new DRC rules: `copper-under-body` warns of a trace, a wire or another part's
  joint hidden under a body on its face, and `joint-under-body` names a part on the solder
  side of a single-sided board whose joints are under its own body -- an error for a part
  seated on the board, such as a chip, and a warning for one standing on its leads, saying
  to leave them long. A part is turned over in its own holes: one whose pins lie in a
  line -- a resistor, a header, a TO-92, a terminal block -- keeps every pin where it was,
  and a two-row part such as a DIP swaps its rows, which the status line says needs its
  wiring redone, naming how many of the parts changed holes. A solderless breadboard has no
  solder side, and refuses it. Saved files keep their bytes: the face is written only for a part on the solder side, and 0.23
  opens such a file with the part mirrored on the component side.
  In the window, Edit > Move to Solder Side (Shift+M) turns the selected parts over, and
  says Move to Component Side when they are all under the board; Properties has a Face row
  for it. A part placed while the board is turned over (Ctrl+F) goes on the solder side. On
  the board, a part under it is a hatched shadow from above and the part itself from below,
  its value reading the right way; the guide's row and its bench picture say the solder side.
- **The 9 V battery clip, the AA holder and the DC barrel jack are drawn as themselves on the
  schematic.** A part can now declare itself a `battery` or a `jack` (leads named + and -). The
  sheet draws a battery as two cells with the long plate on the plus and a mark over each lead,
  and a jack as the centre pin reaching into the cup of the sleeve with the plus and minus
  marked, drawn for this project rather than taken from a symbol library, instead of a box with
  two tiny pin names; a part with unnamed leads stays a box and the sheet's notes say why.
- **A CR2032 coin cell holder, Keystone 1067 (vertical, through-hole)**, from Keystone's
  drawing: its two contact pins 7.6 mm apart (3 pitches here) with the body at the drawing's
  size, drawn as a cell. The drawing's side view gives the body's depth as .531 in and 3.6 mm;
  the note says which was taken and why, and that the holder's third, mounting leg has no hole
  on the 2.54 mm grid and is not drawn.
- **Adafruit's INA219 current sensor, both revisions, drawn as themselves.** The STEMMA QT
  board and the original with four holes each go in on their six-pin header, VCC GND SCL
  SDA VIN- VIN+, and carry the chip, the 0.1 ohm shunt and the blue terminal block where
  Adafruit's board files put them, the STEMMA QT one with a socket on each side. The
  original is also found as "INA219 module" and "CJMCU-219", and its check says a clone
  usually keeps the header order but is to be measured. Three new kinds of part on a module
  make it: a screw terminal block, a STEMMA QT / Qwiic socket and a SOT-23-8.
- **The NodeMCU DevKit 1.0, drawn as itself.** The 0.9 inch board with the ESP-12E goes
  in on its two rows of fifteen, named as its silkscreen has them, with the regulator,
  the tantalum, the CP2102, the micro-USB socket and the RST and FLASH buttons where the
  NodeMCU team's own Gerbers put them. Its check says which pins set how it boots, that
  the SD pins are the module's flash, and that LoLin's wider "V3" is another board.
- **Adafruit's BME280 and BMP280 breakouts, drawn as themselves.** The original board the
  two share and the BMP280's STEMMA QT board go in on their seven-pin header, VIN 3Vo GND
  SCK SDO SDI CS, with the sensor, the regulator and the level shifter where Adafruit's
  board files put them. Their check says how the pins serve I2C and SPI and which address
  SDO picks.
- **The 30-pin ESP32 DevKit V1, drawn as itself.** The DOIT board and its clones go in on
  their two rows of fifteen, 1.0 inch apart, named as the silkscreen has them, with the
  WROOM-32, the USB bridge, the regulator, the micro-USB socket and the BOOT and EN buttons
  where a photograph of one, straightened on its own pads, puts them. Its check says the
  clones keep the pins and move the parts, and that the 38-pin DevKitC is another board.
- **Sensor-kit boards, as wired headers.** The Joy-IT KY boards: the three-pin ones as one
  header, S, + and -, for KY-001, 002, 003, 004, 006, 010, 012, 015, 017, 018, 020, 021, 022,
  031, 033, 035 and 039 (the manual numbers some of them S + - and the rest - + S, so the check
  says to wire by the printed labels); the four-pin ones with a comparator, D0, + , - and A0,
  for KY-024, 025, 026, 028, 036, 037 and 038 (the digital pin is the comparator's, set with
  the trimmer, and the manual reports the analog one as inverted); the KY-009 RGB LED module,
  GND, G, R, B, and the KY-016, GND, R, G, B, red and green the other way round, so each has
  its own entry; the KY-011 and KY-029 two-colour LEDs, G, R and GND, with the manual's series
  resistors; the KY-053 ADS1115 converter, VDD, GND, SCL, SDA, ADDR, ALRT and A0 to A3; and
  the KY-051 voltage translator, VCCb, VCCa, B1 to B4, A1 to A4, OE and GND on a 2 x 6 header
  (VCCb is not to be lower than VCCa). Each is found by its KY number or its name, and only the
  pin names and order come from the manual. Soil moisture, rain, MQ-2 and water level boards
  share those headers' pins and are found by name too -- "soil moisture", "FC-28", "MQ-2",
  "gas sensor", "rain sensor", "water level" and their Turkish names ("toprak nem sensörü",
  "yağmur sensörü", "gaz sensörü", "su seviye sensörü") -- each check saying the other orders the
  boards print.
- **Kit boards with no published drawing, as wired headers, drawn with no body rather than one
  invented.** The ULN2003 stepper driver sold with the 28BYJ-48 motor, a six-pin header
  (IN1 IN2 IN3 IN4 - +) with the motor's cable plugging in; the L298N dual H-bridge of every
  robot kit, ENA, IN1 to IN4 and ENB in the order a seller's labelled photograph gives them,
  its check saying the motors and the supply are on the board's own screw terminals and to join
  its ground to yours; and the RC522 RFID reader, its eight header pins numbered from the VCC
  end as a seller's photograph prints them and components101's drawing agrees, its check saying
  to feed it 3.3 V, that SDA is the SPI chip select, and that sellers also print the row from
  the other end.
- **The DS1307 Tiny RTC board**, as a 7-pin header from iarduino's datasheet photo: SQ DS SCL SDA VCC GND BAT, with DS said to be the main supply's plus through 3.3 kOhm, not a signal.
- **TP4056 charger (with protection), MT3608 boost and AMS1117-3.3 modules**, off the board on their pads' wires, each pad named as its source prints it: the TP4056's OUT pair is the protected one and is not the same wire as B-, the MT3608's output must stay above its input, and the AMS1117's reversed input shorts it.
- **The 1.8 in ST7735 TFT, Nokia 5110 LCD and TTP223 touch boards**, as 8-, 8- and 3-pin headers from LCDWiki, microcontrollerslab.com and AZ-Delivery, each with its supply and logic levels as the page gives them.
- **The SW-520D tilt switch**, the ball switch every starter kit holds, from Bailin's datasheet:
  drawn at the largest it can be (5.5 across, 11.9 long), its 2.4 mm leads against the board's
  2.54 mm holes worked out in the part's note -- each ends 0.07 mm off its hole, inside what a
  0.6 mm lead has to spare in a 1 mm one -- and its summary says it conducts within about 45
  degrees of upright, with the warning that sellers disagree on which way up it does.
- **The MF52 NTC thermistor**, the epoxy bead in the kits, from APR's drawing: its two wires
  go into holes the drawing's tolerance allows (2.5 +-0.5 mm against 2.54), the bead is
  drawn at the most the datasheet allows, 3.8 across and 2.5 thick, and 9.5 mm high -- a
  ceiling, because the drawing prints no bead length and nothing about how high it is left,
  which the part's note says. Its second variant, with a thinner bead, prints no thickness
  and is not drawn.
- **The RV09 potentiometer**, the 9 mm pot of the kits, from the Alps RK09K drawing its
  clones follow -- an assumption its note says out loud. It is drawn at its two lugs, 10.6 mm
  across, with the shaft 20 mm above the board; and its check says to snip the lugs off flush,
  because at 3.8 mm against the pins' 3.2 they would hold the frame 0.6 mm off the board and
  keep the pins out of the holes. Its 2.5 mm pin pitch against the board's 2.54 is worked
  out the way the JST XH's is.
- **The EC11 rotary encoder**, bare, from the Alps drawing: its three encoder pins A, C, B
  on the grid, the courtyard still the whole part -- 12.5 mm across the pegs, 14.5 mm out to
  the push switch's D and E -- because those, the pegs, and the pins are not on any hole: D
  and E fall 0.74 mm off a row of holes and the pegs are as long as the pins. The check says
  to snip them and wire the switch by hand, and points at the KY-040 for an encoder that
  presses ready to plug in.
- **The build guide says what to do to a part before it goes in**, when the part needs
  something done: the RV09's step says to snip its lugs off flush (3.8 mm against the pins'
  3.2), the EC11's to snip its pegs and the switch's D and E, and the SW-520D's that its
  leads, 0.07 mm off their holes, go in with no bending. One sentence each, with the figures
  the footprint carries, in English and Turkish.
- **The 4N35 optocoupler**, the one in the official Arduino kit: a PC817 with its base
  brought out, pins named as Vishay's datasheet names them in its top view, and a note that
  pin 3 is not connected and the base can be left open.
- **The TMP36 temperature sensor**, the analog one in the official Arduino kit, pinned from
  Analog Devices' datasheet, which draws its TO-92 from below -- the check says so, and that
  it reads 500 mV at 0 degrees so the offset is subtracted before dividing by 10.
- **Two crystals, each named for the can a kit owner holds.** The low HC-49/S (HC-49/US), the
  one beside an ATmega on a perfboard, is drawn from Abracon's drawing at its maxima (11.5 x
  5.0 x 3.5 mm), its 4.88 mm legs against the 5.08 mm of two holes worked out in the note. The
  tall HC-49/U, 13.46 mm, is the footprint the registry already drew, now with an entry of its
  own whose note says no maker drawing was found; each entry sends the owner of the other can
  to the other.
- **The 130-size DC motor**, the one in the Arduino kit and every toy, as two wires to a part
  off the board: no body is drawn, because no drawing of the kit ones was found. Its note
  gives Pololu's figures for the Tamiya FA-130 (150 mA unloaded, 2100 mA stalled at 3 V),
  and its check says not to drive it from a pin and to put a diode across it.
- **The piezo disc, as two wires to a part off the board**: Murata's 7BB-27-4 as the sized
  example, red and black leads with the catalog's own words that it marks no polarity. The
  check says a bare disc wants a tone and not DC, and gives Murata's series resistor and the
  warning against pressing on its middle. Found as "piezo disc" or "7BB", not as "piezo", which
  stays with the buzzers.
- **The SS-12D00 slide switch**, drawn from the Vimex drawing: 8.5 x 3.5 mm, 3.5 mm to the top
  of the frame, three pins 2.5 mm apart (0.04 mm off the grid at each end, worked out in the
  note like the RV09's). The lever's height is not on that drawing, so it is not in the body
  and the note says `component-too-tall` cannot see it.
- **The glass reed switch**, from Standex-Meder's KSK-1A66 datasheet: a 14.0 x 2.2 mm capsule
  with its two legs eight pitches (20.32 mm) apart, so each lead has 3.16 mm clear of the
  glass. The check says to bend the leads at least 2 mm from the glass and to test the switch
  with a magnet after soldering, because Standex-Meder says bending changes its sensitivity.

### Changed

- **Breaking for an MCP caller: `mirror_component` is replaced by `set_component_side`.**
  `mirror_component` left a part's body on the component side; `set_component_side(ref,
  "bottom")` turns the part over. `place_component` and `place_parts` take `side`, and a
  component's summary says it. The tool count stays at 67.

### Fixed

- **The first board reads as a path, not a pile of settings.** With nothing selected,
  Properties opened on the board's settings -- a height limit, the clearance between bodies,
  pads per hole, mounting holes -- while somebody new was about to draw their first circuit.
  It now shows the step the work is at, what to do in one sentence, and the step's own action on
  a button; Board Settings… under it opens what was there before, and Rename Board and a
  mounting hole picked on the board still go straight to it. After Place on the Board and
  Auto-wire, the part last added on the sheet is no longer left selected and described as if it
  were what had just been done. The board question says what it did in one line -- the smallest
  stock board your parts fit on was picked, and another can be -- with the paragraph on how that
  board was judged as its tooltip, and the board chosen is shown at once rather than first at
  Place. The step bar ends: once the guide has been opened on a board with nothing wrong it says
  it is ready to build, Next no longer offers Save the Board… again after it was cancelled
  (saving is still in the File menu and on Ctrl+S), and on a system it says "2 boards" and counts
  them all, where it had said the first board's size and the connections and findings of the board
  in front, so a second board with nothing wired read "all wired".
- **The copper on the far side shows through the board.** Auto-wire lays its wires on
  the solder side, under the board, and from the parts side they were drawn hatched at
  half strength over white pads -- a first board looked as if nothing had happened. On
  screen the far side is now a dimmed solid band with a dark edge, the way a PCB tool
  shows its back layer, and Auto-wire's status line says how many went to the face not in
  view and that Ctrl+F turns the board over. View > Show on the Board > Copper on the Far
  Side turns it off, except a selected wire and a lit net. The 1:1 PDF keeps the hatch.
- **Sizes, names and empty fields say what they are.** A board that is no stock board is said
  in holes: its size was "60 × 40" with no unit in the step bar, the status bar, the board
  question and the board strip, and beside "5 x 7 cm" it read as millimetres; it is now "60 × 40
  holes" everywhere. The Name field of a system, a board or a cable showed the end of a name
  longer than the panel ("lay Driver and Its Supply") and now shows the start. A resistor's empty
  value field offered "10k, 100nF, NE555…"; it now says "e.g. 470, 10k", and a capacitor's and an
  inductor's give their own examples.
- **The installers carry the walkthrough example.** `ne555-blinker`, the circuit drawn and
  not yet built, is a project folder, and the installers packed only the files directly in
  `examples/`: from Windows, macOS and Linux alike, Home had no walkthrough to offer first and
  the tour said this copy had no examples. A source install was never affected. Every
  installer is now checked for every example, file for file, as it is for the 3D meshes.
- **A board saved on Windows is the same file it is everywhere else.** Saving, autosave and
  its `.bak`, the crash-recovery record, a project folder's board and the MCP server's
  `save_document` wrote every line ending as CRLF on Windows, so a board saved on two
  machines differed on every line, and a save never matched the bytes the document
  serializes to. A `.perf` is now LF on every platform. Exports are unchanged.
- **A part's name no longer prints over the board's own printed addresses.** On a board
  that prints its column letters and row numbers, a part on the first row had its name
  over the letters above it -- LED1 hid the "F" on the NE555 board. It now goes under
  the part where that is clear; where neither place is, the name still prints and the
  letter under it is left out at that zoom. A note written on the board still takes
  precedence over a part's name, as before.
- **Two supply symbols on the sheet no longer stack into one.** Where two pins in one
  channel both go to ground, the layout hung one ground symbol just under the other's
  bars, a track to the side -- C2's and LED1's on the NE555 read as one smudge of six
  bars -- and two supplies did the same upwards. Such a pair now has an empty track
  between them, and a net name keeps out of a symbol's whole box rather than just its
  bars, so "OUT" no longer prints against U1's ground.
- **The window opens about 80 ms sooner.** 0.23 had come to take longer to appear than
  0.22 did, and what it spent was breadth: a little in many places. The Build Guide's panel
  is now built the first time it is shown, the help texts when help is first asked for, the
  board designer when it first opens, and Home shows its examples a moment after it is up.
  Typing a comma into a number field still gives a decimal point -- each field takes care of
  that itself now, instead of a check on every event the application handles. Measured on
  the frozen build, fifteen starts each, interleaved: the window's median 885 ms to 806 ms,
  and the process's CPU time 859 ms to 797 ms.

## [0.23.0] - 2026-11-09

### Added

- **A new window, built around the steps a board goes through.** One slim header holds ☰
  with every menu behind it (Alt opens it; Alt+F and the other menu letters still work), the
  board's name and whether it is saved ("Not saved" saves it in one click), the six steps
  with the one to do saying where it stands, undo and redo, and the button that does the
  next step -- in the order of the work: Auto-wire, then the problems that are left one at a
  time with Next Problem, and on a checked breadboard Take It to Perfboard…. Board,
  Schematic, 3D and Build Guide are tabs over one canvas, and a tab dragged aside stands
  beside the others. The library, the design's parts and its nets are three tabs of one
  sidebar. Problems fold into a drawer under the canvas: a badge that counts only what is
  wrong, how many connections are left to wire with Auto-wire beside it, how many places to
  check at the bench (a narrow solder gap the build guide turns into a check, listed in a
  group of its own), how many nets match the circuit, and the board's side and size; a click
  or Ctrl+7 opens the list, and what Auto-wire could not do is listed there with its reason,
  where a box used to list it and had to be closed first. The board's tools float down its
  left and what it shows, Flip, zoom and Fit sit in its corner, and the schematic's the same
  way; the three wire tools share one button and the two solder tools another (hold it or
  right-click it for the rest), and J is Jumper Over the Parts. Selected parts get a small
  bar above them -- Rotate, Mirror, Lock, Auto-wire the Selection, Delete and the
  right-click menu -- that follows them as the view moves. The menus are the steps: File,
  Edit, Circuit, Board, Wiring, View, Help, with the exports in one Export submenu and no
  two entries of a menu sharing an Alt letter, in English or Turkish.

- **Properties: what is selected is edited where it is, with no OK.** A panel down the
  right, always open, shows the board when nothing is selected -- its name, what it is, the
  height limit and the body clearance -- and otherwise whatever is: a part (reference,
  value, package, pin 1's hole, rotation, mirrored, locked, pin names, note), several parts
  at once (a value typed once goes to all of them as one undo step, and the lock shows all,
  none or some), a part drawn on the schematic and not placed yet, the part about to be
  placed (its value is the value each part placed from it gets), a net (name, class, current
  and voltage, pins), a board label, a caption on the schematic, a wire or a trace (a bare
  wire becomes insulated or a jumper, a solder trace reinforced, on the same holes and net),
  and a mounting hole or an edge connector (address, offset, diameter and screw head; edge,
  first hole and fingers). Each field is one undo step when Enter is pressed or the field is
  left, Esc puts it back, and a refusal is said under the field rather than in a box. F2
  puts the keyboard in a part's reference and a double-click in its value. Change… beside a
  package opens the library in a popup that says, as you move through it, where pin 1 and
  the last pin land and which lead bends go; a part on a package the library has since
  replaced says so, with Use the Current Package beside it. New Net, Add Label and the
  schematic's Text tool make the thing at once and put the keyboard in its name or words.

- **The build guide is worked at the bench, one step at a time.** The Build Guide panel
  shows the step in front of you large: the board as it stands at that step, zoomed onto the
  step's holes and seen from the side it is done on, what goes in and which way round, and
  the phase's checks to tick, with big Back and "Done, next" buttons. On a stripboard each
  track cut is a step of its own, first. The list is still there as Overview, the cut list
  and the track cuts are a click away, and ticks are kept once, so the bench and the list
  always agree. Its own controls -- Next Step to Do, Clear Progress, Export -- sit in its
  corner. The last step's button says "Done ✓", and after it the build has an end: whether
  every step is ticked, with a button to the first that is not, the checks not ticked yet
  under their phases -- the last phase's short tests, VCC against GND among them, have no
  step of their own and appear nowhere else on the bench -- and Save and Export the Guide.
  Nothing is ticked there on the builder's behalf.

- **Design the board from one you can buy.** Board ▸ Design the Board… -- and Change… on the
  board in Properties, the board's right-click, and Other Board in the board chooser --
  starts from a real board family: green double-sided with an edge connector and corner
  holes, brown phenolic, the solderless breadboard in its 830, 400 and 170 sizes and a
  wide-channel one for an ESP32, or the solderable breadboard. It changes the size, the grid
  and the pads, the edge connector, the mounting holes, the printing and the colour, with
  the board drawn as you go and only the settings that mean something for that kind of
  board; Save as My Board keeps it to start from next time, and Use This Board puts it on as
  one undo step. It opens on the board you have, and using it unchanged changes nothing. A
  board now says what it looks like and is drawn so, in 2D, in 3D and in the STEP model: its
  solder mask (green, blue, black, red, purple, white or none) and its pads' finish (HASL,
  lead-free HASL, bare copper or ENIG gold), the words it is printed with (its size, a batch
  code, a maker's name) along any edge, its letters and numbers on one edge or both, and an
  edge strip that can stand in the border outside the grid, with stadium or square pads.
  View ▸ Board Colour's first entry is As the Board Says. Agents get the same through
  `set_board`'s `mask` and `finish`, `add_edge_connector`'s `outside`, and
  `update_board_feature`.

- **Home, a one-minute tour, and help where the question is.** On a start with nothing open,
  Home is the whole window, in place of the welcome dialog: draw your first circuit, open an
  example, open a file or import from KiCad, or take the tour. The tour opens the circuit
  that is drawn and not yet built and lights the button that does the next step, one
  sentence a stop; it never presses anything itself and never starts on its own. F1 shows a
  card for whatever is under the pointer, in plain words with its technical name beside it,
  Shift+F1 is What's This, Help ▸ Glossary explains the window's and the guide's words in
  English and Turkish, and the keyboard shortcuts card is Ctrl+/. An empty panel says what
  will be there and how it gets there.

- **Ctrl+K finds any command, part or net.** The header's search opens it too. It lists
  every menu entry in its own words with the menu it lives in and its key, and finds a
  command by what it does as well as its name ("perfboard" finds New Board from This
  Design); a part's reference selects it on the board and puts the view on it, and a net's
  name selects it in Nets. Go to Part (Ctrl+G) is the palette on the parts.

- **Parts on the board look like the parts in your hand.** Every package KiCad has a model
  of is drawn from that model seen from straight above -- a DIP narrower than its rows with
  its notch, a terminal block's screws, each pin of a header, an electrolytic's can --
  traced off the same meshes the 3D view draws (`python tools/make_topviews.py` rebuilds
  them, under the meshes' licence). Polarity reads at a glance in 2D and in 3D alike: an
  electrolytic's minus stripe, an LED's flat side and a diode's band. The modules nobody
  publishes a drawing of are measured on photographs and drawn as themselves: the ESP-01,
  the nRF24L01+, the 0.96 inch SSD1306 OLED on its header, the GY-521, and the HC-SR04
  standing on its header with its transducers looking out across the board. The parts that
  were grey boxes are drawn from KiCad's models of them, in their colours: the 16 x 2 LCD
  and the 7-segment displays, the PC817 and the MAX7219 as DIPs like the others, the Songle
  relay's blue case with its value on top, the 3296W trimmer with its brass screw, the RGB
  LED's milky dome, the GL5528, the TSOP38238 and the DHT11 (the DHT22 is its case at its
  own size, white), and the 12 mm buzzers round, with the "+" the real can has on its top
  beside its + leg. A board saved with one of the old blocks opens as it was, and Problems
  says "Older package" until it is chosen again. The 1:1 print draws the same outlines,
  flat.

- **More of the parts a kit is built from, by name.** The A3144 hall switch and the SS49E
  linear hall sensor ("hall" and "magnet" find them); the TCRT5000 reflective IR sensor, its
  blue LED over A and K and its black phototransistor over C and E as Vishay lays them out,
  its legs bent from 5.5 mm to the 0.1 in grid; the HC-SR501 PIR sensor drawn as itself, its
  board, holes and lens measured; the SparkFun Arduino Pro Mini 328 on two female strips 0.6
  inch apart, named as its silkscreen has them, with the ATmega328P on its corner, the
  resonator, the regulator, the reset button and its LEDs where SparkFun's board file puts
  them; SparkFun's bidirectional Logic Level Converter, HV1 to HV4 and LV1 to LV4 with each
  side's supply and GND in two rows of six 0.4 inch apart, its four BSS138s and eight 10k
  resistors where SparkFun's board file puts them; and the wire-to-board headers a perfboard
  takes, JST XH from 2 to 4 pins (top and side entry) and Molex KK 254 from 2 to 16, pin 1
  marked in both views. Each check says what the part needs: the TCRT5000's clips are for
  2.5 mm holes, four XH pins are as many as go into a 1.0 mm-drilled board, the Pro Mini's
  A4 to A7 are pads inside its rows, off the grid, to be wired on their own, and the level
  converter's says which supply goes to which side and that its 10k pull-ups set how fast an
  edge rises. Search "JST PH", "ZH", "SH" or "VH" and the Library says why those do not go
  into a 0.1 in board's holes, with what does under it.
- **Parts that live off the board are wired to it, by name.** The panel potentiometer every
  kit has goes on the board as the three pads its wires land in, named CCW, W and CW; its
  check says which tag is which from the shaft, and which wires to swap if it turns the
  wrong way. Fifteen modules that plug in on a cable go on as the header the cable plugs
  into, the pins named as the module names them and the value what it is sold as: the KY-023
  joystick, the KY-040 encoder, the LCD1602 with its I2C backpack, the DS3231 clock
  (ZS-042), the MAX7219 8 x 8 matrix, the TM1637 display, a WS2812B strip, a micro SD
  module, the HC-05 (ZS-040) and HC-06 Bluetooth modules, a MAX485 RS-485 module, the
  GY-BMP280, GY-BME280 and GY-BME280-3.3 by the names printed on them, and the 1-channel 5 V
  relay module. Properties says it plugs in on its cable, and the build guide says it is not
  on the board and gives its leads pin by pin, once -- as it does now for the 4x4 keypad and
  the hobby servo. Each check says what the module needs: a divider into the Bluetooth
  module's 3.3 V RXD, which sensor board has no regulator, and for the relay, that what it
  switches stays on its own screw terminals, because mains is not a perfboard job.

- **A light theme, and a cleaner dark one.** View ▸ Theme offers Dark (the default) and
  Light, applied at the next start like the language; `PERFBOARD_STUDIO_THEME=light` picks
  it for one run. The window is styled as one application, so on Windows the tabs, search
  fields, check boxes and spin boxes no longer draw as light Windows 11 controls in a dark
  window. Access keys are underlined once Alt is pressed. The board itself is not themed.
- **A tangled hand-wired sheet is offered Arrange.** The sheet's Arrange button says its name
  now, and a sheet wired by hand that Arrange would redraw much shorter -- the NE555 drawn
  part by part, 1437 mm of wire, comes out at 457 mm with power and ground as rail symbols
  -- gets one line over it, once per document: what Arrange does, that the symbols move and
  every connection stays, and the button.
- **What moved in 0.23, for somebody who knew 0.22.** The first start after upgrading shows
  a card, once and never to somebody new: Board Setup, Part Properties, the toolbar, the
  Route menu and the menu bar, each with where it is now and a link that shows it, and
  Ctrl+K for a command that cannot be found. Help ▸ What Moved in 0.23 brings it back.

### Changed

- **A breadboard's jumpers to the rails come down short, and stay out from under chips.**
  A jumper passing under a part was priced the same whatever the part, so one from a pin
  to its rail went round every resistor in its column and landed up to 28 columns along
  the rail -- the long diagonal on the 555 in the README. A short jumper under a part
  standing on its leads is now cheap, and one under a part sitting on the board (a chip,
  a relay, an electrolytic, a header) still costs the full price: the longest rail jumper
  on the examples is 18 columns instead of 28, and a third fewer go under seated parts.

- **The stock boards are the boards in the photographs.** Every board in the chooser is
  landscape, with its letters along the long edge; its edge strip stands outside the grid,
  so no row is lost to it; its corner holes sit bare in the border with every pad kept; the
  row numbers are printed between the grid and the strip, and the green board says
  "5cmX7cm". Grid counts follow the suppliers' listings (2 x 8 is 28 x 6, 6 x 8 is 27 x 22,
  7 x 9 is 31 x 26, 9 x 15 is 52 x 34, the phenolic 5 x 7 24 x 18), the phenolic boards have
  their corner holes, the green mask is brighter, a phenolic board's rings and strip pads
  are its pale bare copper, and on a board with no mask the letters are that copper too.
  Documents you already have keep the board they were saved on. The examples were rebuilt on
  the new boards.

- **The board looks like a board with parts on it.** Parts stand on the board with a contact
  shadow and are lit from the top left; a DIP carries its value on its top as the chip does;
  references are outlined letters instead of a dark pill beside every part; pin names sit on
  light chips, and a module's two rows of names each stay on their own side; copper on the
  far face is quieter; every pad is tin, as on the board in your hand. Chosen from rendered
  looks. The 1:1 print is unchanged.

- **The schematic reads at the size it opens at.** Wires are 0.4 mm and symbols 0.5 mm where
  they were hairlines, a symbol's body is tinted, a net's name sits on a flag in the net's
  colour, and only every fifth grid line is drawn. Each net class is one colour on the sheet
  and on the board (power orange, signal blue, ground grey). A net reaching a chip of 12
  pins or more is a short named stub at each pin, the way a schematic draws a chip, where it
  was a wire round it. The schematic's commands are in the Circuit menu.

- **Working on the board and the sheet.** Shift or Ctrl adds a part or a symbol to the
  selection and takes it back out, on both, and Edit ▸ Select All (Ctrl+A) selects
  everything. Turning, flipping, locking or deleting several parts is one undo step, and a
  locked part refuses the group by name. R, Shift+R and M turn the part about to be placed,
  under the pointer. A solder trace is drawn in runs: a click is where it turns, and `/`
  turns the corner the other way. A dragged part's outline turns red where it cannot land --
  a used hole, past the edge, a hole with no pad -- with a line saying where it is going and
  what is in the way. A part under the pointer is outlined and the Connect and drawing tools
  ring the pin they would take. Dragging from a pin on the sheet draws a wire, and C arms
  Connect on whichever of the two has the keyboard. Holding Space pans in every tool, a
  trackpad that says it is one pans with two fingers, Ctrl+wheel or a pinch zooms, and View
  ▸ Mouse Wheel ▸ Scrolls makes every wheel pan.

- **Add Part is the Library.** Circuit ▸ Add Part and Home's first door bring the sheet
  forward with the keyboard in the Library's search; Enter or a double-click puts the part
  on the sheet and shows it in Properties, ready for the next. What a search finds best
  comes first, in the Library and in the package picker -- a name that starts with what you
  typed, then a word match, then a summary that only mentions it -- in English and in
  Turkish. A package group named like a catalog group says it is the package ("LED
  packages"), and says on hover what a package is; the board's own parts are "This board".
  A search that finds nothing says so, and names Custom Part… for a part the library does
  not have.

- **The window says what its tools do.** Autoroute is Auto-wire, Auto-place is Rearrange,
  Spine is a reinforced solder trace, Ratsnest is Missing Connections, the ERC / DRC / LVS
  panel is Problems (Circuit check (ERC), Board check (DRC), Matches circuit (LVS)), the
  Parts panel is the Library and the Part List is Parts, Verify is Checks, a footprint is a
  package, and the sheet's Wire tool is Connect, as the board's is. A dialog's button says
  what it does -- Create Board, Use This Board, Create Project, Move the Parts -- and a
  destructive answer (Delete, Don't Save, Discard It) is outlined in red while Enter stays
  on the safe one. Counts are said in real plurals in the dialogs, the planners' summaries
  ("13 connections wired across 7/7 nets") and the guide's ("24 steps across 8 phases, 39
  checks"). Every number, in a field too, is written with a decimal point, and a comma typed
  is taken as the point it means. Undo and Redo say what they took back and put back. In
  Turkish the window and the guide speak to the builder as "siz", command names keep the
  bare form, routing is "kablolama", and each thing has one word: kılıf, ped, parça yüzü,
  montaj rehberi, izoleli tel. Rule ids, the engine's messages and the MCP tools keep their
  names.

- **New Board starts a blank design**, as New Project does, and the Board step chooses the
  board. Redoing the wiring of nets whose parts moved is asked once, with the count of what
  goes.

### Removed

- **The dialogs Properties and the designer replaced**: Part Properties, Edit a Part, Rename
  Part, Rename Board, Board Label, Board Features, Board Setup, the net dialog, Add a Part
  and Go to Part -- and the welcome dialog, which is Home. The toolbar row, the step bar's
  row and the status bar's six counts are the header and the Problems drawer.

### Fixed

- **Nothing on the board or the sheet reads as something it is not.** Zoomed out, J2's name
  on the Nano relay board landed on the "LOAD" written above it and read "LOJ2D"; a name
  that would print on a label now goes under its part, or is left to Properties. A 5 mm LED
  read as an "8": its leads under the dome were full rings, and a check left for the bench
  drew two red rings over it. The leads are small marks now, the + lead the bright one, and
  a bench check's rings are dim and under the parts until the finding is picked in the
  Problems drawer. And Arrange the Sheet drew a supply's bar a tenth of a grid from the wire
  beside it, where it read as joined; every bar keeps about a millimetre clear, and a
  supply's name that would print across a wire moves beside its bar.

- **Modules are drawn the way round they are, as boards.** The GY-521 was its own mirror
  image -- its board below the header with VCC on the left, so a module laid over the
  outline put each pin in its mirror's hole -- and a drawing is now turned to fit its board,
  never mirrored. A module's chips showed pin 1 on one side in 2D and the other in 3D; each
  corner is read off the photograph, board or drawing the module was measured on, and where
  the source shows no dot none is drawn. 3D drew a module's pads on their edges, a white
  mushroom on every pin of a Nano or an SMD adapter, and its print in strokes that lost
  Turkish letters ("ALT YÜZ" lost its Ü); the pads lie flat and the print is the 2D view's
  lettering. And a module's board has square corners, as a board cut from a panel does.
- **Parts are the size of the real packages.** The library's bodies were often smaller than
  the parts they stand for -- a 1/4 W resistor 5 mm long where a 0207 is 6.5, a 5 mm LED 5
  mm across where its flange is 6.15, a TO-92 4.5 × 3.7 where it is 5.21 × 4.19 -- so DRC
  passed parts that touch on the bench. Every body is now the datasheet's maximum, or
  KiCad's model where that is larger; a TO-92, a TO-220 and a screw terminal stand behind
  their pin row as the real ones do, and a DIP's courtyard holds its whole body -- the
  PC817's and the MAX7219's at Sharp's and Maxim's datasheet maximum -- while the HC-SR04's
  package reaches as far as its transducers do. A board DRC passed before may show an
  overlap or an edge warning now: the parts always touched.
- **The 5-hole axial resistor was a different resistor in 3D**: KiCad's 9 mm DIN0309 for a
  0207 body, 2.7 mm longer than the body DRC measured. It is the 0207 now.
- **Place on the Board on a breadboard** placed nothing itself and could come back without
  nano-relay's relay. Every chip now straddles the groove, no clip holds two nets, and every
  example goes onto an 830 breadboard whole and wires clean.
- **A wire drawn on the schematic went straight through the parts in its way**, so the sheet
  looked shorted; it goes round every symbol now, the shortest way with the fewest corners.
  It never runs along another net's wire or ends on one in a T, which would read as joined,
  and keeps off the parts' names and values. Zoomed out, the sheet's labels no longer
  print over one another, and a big chip's pin names wait until they fit.
- **Go to Part went to R10 for "R1"** when R10 to R19 came first in the document.
- **Escape did not call off a drag**: let go after it, and the part, the label or the rubber
  band went where the pointer was. It now puts everything back.
- **About named one licence.** The 3D part models are KiCad's, under CC-BY-SA 4.0; it names
  both, and prints the version once.
- **The findings panel's circuit row was English in a Turkish window** ("0 error(s) · 0
  warning(s)"). A string the window shows with no Turkish now fails a test.
- **Exporting the guide of a board with edge fingers said "The guide has gaps"**, the
  shipped NE555 example's among them, about fingers that are part of the board rather than
  a step left out. That note is now in the details of the box that says what was written;
  a real gap -- a net not wired, a part with no footprint -- still stops on its warning.
  The exported HTML guide says it the same way: the fingers in a plain note box, the
  warning box kept for what the guide does not cover.
- **A wire is the same colour on a board just built and on the same board opened from its
  file.** The signal colours were counted over the nets in the order the board happened to
  hold them, which is the order they were made in, while a `.perf` stores them sorted by id
  -- so on a board with more than nine nets, a cut list and step images produced before
  saving could call a wire brown that the reopened board drew blue. The guide, the 2D view,
  the 3D view and the STEP export now count in the file's order, so every board already
  opened from a file keeps the colours it had.

## [0.22.0] - 2026-10-28

### Added

- **Parts can be judged by their bodies instead of their courtyards.** A courtyard pads
  every part by half a pitch, so two TO-92s two rows apart, bodies 1.4 mm apart and easy
  to fit, were an overlap error. Board Features ▸ Measure between bodies sets a body
  clearance for the design: two parts are then in each other's way only when their real
  bodies are closer than it (a can measured as the circle it is), or when a lead goes into
  a hole under another part's body. DRC and Auto-place both use it, MCP's
  `set_body_clearance` sets it, and it goes with the design to a new board. It is off by
  default, and a board without it is judged and saved exactly as before.
  (suggested by @vindavs, #12)

- **An agent's `optimize_placement` runs in worker processes, as Place on the Board
  does.** The same plan, in the time of the slowest restart: atmega328-relay 8.2 → 2.3 s
  and nano-relay 2.8 → 1.1 s with four workers, through the server's own session, pool
  start included (the NE555 example is 0.5 s either way). On stdio the server's stdout
  is its protocol, so every worker sends its streams to the null device before it runs
  anything, and the release's stdio check now places a board with two workers in its
  session and fails unless the answer says they did it -- on the source and on every
  bundle. It also found that on Windows a worker could not start under the server at
  all: the server always has a read waiting on its stdin, and a new process handed that
  handle queued behind it, so every placement waited 20 s and fell back to one process.
  Workers are now started with NUL for stdin. A server whose workers will not start
  places in one process and says so, as the window does.

- **A board that prints its own numbering is drawn as it prints it.** Real boards do not
  all count the way the addresses do: an 8 × 12 cm board prints A–Z and then A–P again
  along its long edge and A–Z then 1–4 along the short one, and a Protopatch prints
  numbers both ways with every fifth hole marked. A board's legend can now say so, per
  axis -- the runs it prints, how often it marks a hole, how many digits a number has --
  and the 2D view, the 1:1 print and the 3D board show exactly that, with the editor's
  ruler back beside them, since it is then the one thing on screen saying the addresses.
  Board Setup ▸ Advanced asks it under "Addresses printed on the board" -- "A-Z, A-P",
  how often a hole is marked, how many digits -- and says in its own words why OK is held
  off while what is typed could not be printed; it also stopped putting a legend printed
  on one face, along one edge, back to both faces and four edges on every OK. The hole
  under the pointer says its printed name beside its address ("AA7, printed A·G").
  Every address the tool speaks stays its own, because a run that repeats cannot name a
  hole: the build guide's first step says once how the two line up ("AA–AP are printed
  A–P"), in English and Turkish, and asks which corner the board's own numbering starts
  in. It is kept in the file as `board.labels.columns` / `rows`, left out when a board
  prints the addresses, and a legend no board could print (a run counting backwards,
  letters to numbers) is refused by `board.set` and by the loader in the same words.
  (suggested by @vindavs, #13)

- **A note on each part.** Why a part is there, in your own words ("10R keeps the doorbell
  speaker under 190 mA"), kept with the board. Write it in Part Properties, which keeps it
  editable on a locked part, or in the sheet's Edit a Part. It shows when the pointer rests
  on the part, and the build guide prints it at that part's step. Copy and paste, taking a
  part off the board and placing it again all keep it, and MCP's `update_part(note=...)`
  sets it. A board with no notes saves exactly as before.
  (suggested by @vindavs, #10)

- **A Part List, in a tab behind Nets.** The Parts panel is the library, so finding R17 on
  a board of forty parts meant Go to Part by name, and the parts still waiting in the
  design were on the sheet and nowhere else. View ▸ Show Part List (Ctrl+8) lists every
  part in the document with its value, its package, the hole it stands on and whether it
  is turned, mirrored or locked, sorted by any column (R2 before R10) and filtered as you
  type. A click on a placed part selects it and centres the board on it, a part selected
  on the board is marked in the list, and a part still only in the design, greyed, opens
  the sheet with its symbol selected. In Turkish the library's own switch now says
  "Parçaları Göster", the name of its panel, and the list's says "Parça Listesini
  Göster". (suggested by @vindavs, #9)

- **Add a Part stays open for the next part.** A 555 blinker is six parts and it was six
  trips through a dialog that closed after each, with the Next button offering "Connect the
  Pins" from the first part on. Add (or Enter) puts the part in the design, says so in the
  dialog and readies the next one with a fresh reference; Done closes it. Each part is its
  own undo step, and a refusal is said in the dialog rather than behind it.

- **Change Part, for a part already on the board.** A 5 mm LED that should have been 3 mm,
  or a resistor on a wider span, used to mean delete it, add another and wire it again. Edit
  ▸ Change Part, the board's right-click menu and a button beside the package in Part
  Properties now open the sheet's Edit a Part on it: the whole library, the same rules about
  what a value brings, and one undo step that keeps its reference, its nets and the hole pin 1
  is in. The dialog says before OK that the lead bends bent to the old pins go with them, and
  a locked part says why it cannot change instead of being refused afterwards.

- **A net joined at a supply pin is named after it.** Wiring a 555's VCC to a resistor
  made a net called "N1" of the signal class, so the sheet drew no rail glyph, the guide wired
  it in no colour and the router laid no ground first. A pin called GND, VCC, VSS or V- now
  names the net it starts, with the class its name says (VSS is ground, V- and VEE a negative
  rail); a pin whose name is already a net's joins that net instead of making a second one;
  and an automatically named net takes the name when such a pin joins it. On the sheet and
  with the board's Connect tool alike, in one undo step. Two different supplies wired together
  name nothing.

- **The Next button goes on past the build guide.** It said "Open the Build Guide" for
  ever, and pressed with the guide open it raised the guide it was looking at, while the
  board the whole walk had produced sat untitled. Once the guide is in front it saves a board
  that has no file, takes a checked breadboard on to perfboard (File ▸ New Board from This
  Design, which nobody found from the steps), and otherwise exports the guide for the bench.

- **ERC says when nothing brings power onto the board.** A 555 blinker drawn pin to pin,
  with VCC and GND joined and no battery clip or terminal anywhere, passed every check and
  the guide wrote its build. `no-power-entry` is a warning: a chip or module has a supply pin
  wired (or a net is of the power or ground class), and no connector -- a pin header, a screw
  terminal, a battery clip's or a jack's pads -- and no module has a pin on any of those nets.
  Whether the way in reaches both rails, or comes through a regulator, is not judged. None of
  the shipped examples is touched by it.

- **A way to bring power onto the board, a servo header and a buzzer.** "battery", "9V",
  "jack", "pil" and "power" used to find nothing, so a first circuit drawn from scratch had
  no way to be fed. The catalog has a new group, Power in: a 9 V battery clip and an AA
  holder on their leads, a 5.5 x 2.1 mm panel jack wired from its centre pin and sleeve,
  and a screw terminal and a header named + and -. Under Connectors, a servo header (PWM,
  + in the middle, -, as an SG90's plug), and under Sound, a 12 mm active buzzer whose
  check says how to tell it from a passive one.

- **A trimmer, an LDR, a passive buzzer, an inductor and a 4x4 keypad**, the parts the
  findability sweep found missing that a beginner's first projects use: the Bourns 3296W
  (drawn as a pot, its wiper in the middle, its check saying how to read "103"), the GL5528
  photoresistor, a 12 mm passive buzzer whose check says it is silent on DC, Bourns'
  78F101J 100 uH choke, and the membrane keypad on the header its ribbon plugs onto,
  numbered as Parallax's datasheet numbers it. "trimmer", "ldr", "speaker", "inductor" and
  "keypad" find them, and so do "trimpot", "ışık sensörü", "hoparlör", "bobin" and "tuş
  takımı".

- **The HC-SR04 and the 0.96 inch OLED.** The HC-SR04 is pinned as ElecFreaks prints it and
  stands on its edge as the real one does. The OLED is in a new Displays group TWICE, named
  by the order its pins are printed in -- "(GND VCC SCL SDA)" and "(VCC GND SCL SDA)" --
  because it is sold both ways and the wrong one kills it; the check says to read the
  board in hand. "oled", "ultrasonic" and "sonar" find them.

- **The 16x2 character LCD and the TSOP38238 IR receiver.** The LCD is pinned as KiCad's
  Winstar WC1602A symbol numbers it and is as large and as tall as KiCad's model of it; its
  check says how VO sets the contrast and that a few modules put the backlight first. The
  receiver is Vishay's OUT, GND, VS. "lcd", "1602", "infrared" and "remote" find them.

- **LEDs, plain and RGB, under a new LEDs group.** The plain 3 mm and 5 mm LED (A,
  K, from Kingbright's drawings) come first, so "LED" and Enter still takes an ordinary LED.
  The four-legged RGB LED is a new generated footprint, `led-5mm-rgb` (`led-<D>mm[-rgb]`):
  the 1.27 mm legs bent out to holes one apart, pin 1 red, pin 2 the common leg. Makers
  disagree about green and blue, so there are four entries, each with its leg order in its
  name: common cathode (R K G B, Young Sun's, which SparkFun sells), common anode (R A G B,
  Fedy's, which Adafruit sells), and Kingbright's two (R K B G, R A B G). The build guide
  sends the builder to the LONGEST leg for an RGB LED's common pin, and names the red leg.
  On a two-legged LED, "K" means the short lead with the flat on the rim; read that way, it
  would have pointed at the wrong leg.

- **Kingbright's 0.56 inch 7-segment displays.** The SA56-11 (common anode) and
  SC56-11 (common cathode) single digits, and the CA56-12 and CC56-12 four-digit ones,
  pinned from Kingbright's circuit diagrams, segments lower case as printed. A 7-segment
  display is numbered like a DIP but is a block, not a chip, so `box-` gained `-ccw`. It
  numbers two columns down one and back up the other, exactly as `dip_footprint` and KiCad's
  Display_7Segment:CA56-12EWA do: `box-2x5-p6-r1-19.05x12.7x8-ccw` is one digit.

- **Seventeen DIP classics from TI's datasheets.** The 74HC00, 04, 08, 14, 32, 86,
  138 and 4051; the CD4011B, 4013B, 4060B, 4066B and 4093B; the NE5532, LM741, LM339 and
  LM311. Every pin was checked against KiCad's symbol for the same part, and where the
  names differ the pins do not. The 74HC138 is named as TI names it and KiCad as NXP does;
  on the CD4060B, ST's naming moves the bar from pin 10 to pin 9. The 4000-series gates are
  named gate by gate as the 74HC ones are, because TI's letters A to M put an output called
  J beside inputs A and B. A test pins the one difference a builder would trip over: the
  CD4011's outputs are on pins 3, 4, 10 and 11, the 74HC00's on 3, 6, 8 and 11.

- **The GY-521 MPU-6050 board.** Its eight pins are named as every GY-521 prints
  them (VCC GND SCL SDA XDA XCL AD0 INT). Nobody publishes a drawing of the board, so its
  21.2 x 16.4 mm is the sellers' figure, and `check` says the header's place and the height
  are estimates. The HC-SR501 PIR stays out: no maker drawing exists, and the boards and the
  tutorials give its three pins in opposite orders.

- **The Songle SRD relay, as it is.** `relay-srd` is the SRD-05VDC-SL-C and its family on
  the holes nearest its legs, which are not on the 2.54 mm grid: COM alone between the coil
  legs at one end, the contacts at the other, numbered as KiCad's SANYOU SRD (1 COM, 2 and
  5 the coil, 3 NO, 4 NC) and measured off Songle's own drilling drawing. The body stands
  where the bends are least, and the catalog's SRD-05VDC-SL-C says how far each leg bends
  -- 0.5 mm for COM, 0.9 for a coil leg, 1.1 for a contact leg -- and to check NC with a
  meter. "relay" finds it, under a Relays group. `relay-spdt`, a grid of no particular
  relay with COM between the contacts, no longer calls itself Songle-style.
  The SRD-12VDC-SL-C joins the catalog beside the 5 V one, on the same footprint.

- **The LM2596 buck module is in the catalog**, drawn as itself -- its two cans, inductor,
  regulator and trimmer -- because the layout it was missing was already there, keyed on a
  name nothing could choose. IN+, IN-, OUT+ and OUT- are named, and its check says what a
  seller's page does not: the pads are not on the grid, set the output before connecting
  anything, and the input capacitor is the real voltage limit.

- **Pololu's DRV8833 dual motor driver carrier**, drawn as itself from Pololu's own top-view
  pinout picture -- the QFN, the reverse-protection MOSFET and its diode, the capacitors and
  resistors -- with its names printed over the parts, as Pololu prints them on the back.
  Its check says VMM is an output after the protection MOSFET, and that AISEN and BISEN are
  joined to GND until their traces are cut.

- **SparkFun's dual TB6612FNG motor driver**, drawn as itself on its red board: the
  SSOP-24, its two decoupling capacitors and its tantalum, every position read off
  SparkFun's own Eagle board and named from the nets of its two header rows. Its check says
  what stops people: STBY is pulled low inside the chip, so neither motor turns until it is
  driven high. The 2D and 3D views now draw any gull-wing chip from one table of legs, so
  the SSOP-24 is the TSSOP-28's code with twelve legs a side.

- **The nRF24L01+ radio and the ESP-01 are in the catalog**, pinned from KiCad's breakout
  symbol and from Ai-Thinker's manual, whose figure and table agree pin for pin. Nobody
  publishes a drawing of the parts on either board, so both are drawn as the plain block --
  the room they take, claiming nothing about what stands on them -- and the module-art test
  names them as the two exceptions, failing if either gains a layout.

- **Eight more parts in the catalog, each pinned from its datasheet**: the ATtiny85, the
  LD1117V33 3.3 V regulator (pinned GND, OUT, IN -- not like a 7805, and its check says so),
  the TL072 and LM324 op-amps, the LM386 audio amplifier, the ULN2803A, the MAX7219 LED
  driver (a 24-pin DIP, generated) and the DS1307 clock. Every pin was checked against
  KiCad 10's symbol for the same part as well. The TL072 names its rails V+ and V-, so ERC
  holds its negative rail to a net without asking it to be ground.

- **And nine more**: the BC337 and BC327 (800 mA), the MCP1700 3.3 V regulator for a
  battery-fed board (GND, IN, OUT -- not like a 78L05), the 24LC256 EEPROM, the 74HC165
  shift-in register, the CD4017 counter, the PCF8574 and MCP23017 I/O expanders and the
  MCP3008 ADC. Each from its datasheet and checked pin for pin against KiCad 10, and each
  check says what catches people: the CD4017's Q0 is pin 3, the 74HC165's output to read
  is pin 9 and not the inverted one on 7, the MCP23017's RESET has no pull-up.

- **The examples' chips have their pin names.** The NE555 on the front page was a box of
  numbered pins on the sheet, and ERC had nothing to check it by, because an example that
  names its footprints never asked the catalog what its parts are. It asks now, as an
  import does, and takes the answer only when the catalog's package is the example's: the
  NE555, the LM317, the ATmega328P, the L7805, the BC547 and the diodes are named, and so
  is the NE555 in the blinker project, and ERC finds nothing wrong with any of them. No
  part moved and no wire changed.

- **The examples' connectors and buttons say what they are for.** Where the netlist has a
  library's name for a part because nobody typed a value -- "Conn_01x02", "SW_Push",
  "Arduino_Nano_v3.x" -- the board now says "DC IN", "BUTTON", "Arduino Nano". The `.net`
  files stay exactly as a schematic tool exports them.

- **The installers carry the MCP server, and `--mcp` starts it.** The Windows, Linux and
  macOS bundles have packed the server all along with no way to run it -- `python -m
  perfboard_studio.mcp` needs a Python an installer does not give you. An MCP client can
  now be pointed at the installed application: `perfboard-studio-cli.exe --mcp` on
  Windows, the AppImage or the app's own binary with `--mcp` elsewhere, and `--mcp
  board.perf` opens a board as `perfboard-studio-mcp board.perf` does. On stdio a single
  stray byte on stdout breaks the protocol, so a test holds a whole session through the
  window's own entry point to nothing else on stdout, and every release runs the same
  check on the built bundle.

- **Draft winget and Scoop manifests**, in `packaging/winget/` and `packaging/scoop/`, for
  0.21.0. Not published: `packaging/README.md` says what checking and submitting them
  takes, and that whether to is the owner's call.

- **Part values on the board (suggested by @vindavs, #11).** View ▸ Show Part Values prints
  each part's value after its reference, "R1 10k", "U1 NE555", on the reference's own
  plate, in the board view and on the 1:1 print, so a board can be checked against the
  build at a glance. It stands where the reference does, over the body and never on a pin
  row or a pin name. Off by default, and kept with the window's other view settings.

### Changed

- **A part under a module's board is judged by how tall it is.** A module on female headers
  holds its own board 8.5 mm up, and a resistor lying under it, between the header rows,
  was an overlap error because the two outlines overlap seen from above. Now a part that
  is low enough for the room under the board (its seat less 1.5 mm, for the parts on a
  module's underside), clear of the header strips and on the module's side of the board is
  not an overlap. DRC warns instead (`under-module`): fit it first, because it cannot be
  reached once the module is on. The build guide says so at that part's step. Auto-place
  counts the same warning and keeps parts out from under a module, unless you put one
  there and lock both. A part that is too tall, or that stands on a header strip, is still
  an overlap. (suggested by @vindavs, #12)

- **The release dry run rehearses the commit about to be tagged.** `release.yml`'s
  dispatch takes a `version` and then makes the checks a tag makes -- `version.py`, no
  `.dev` suffix, a changelog section -- before building anything, and
  `docs/RELEASING.md` now pushes the release commit before dispatching it, where it used
  to dry-run the tree as it was before the release was committed. Nothing a dispatch
  runs publishes: every step that does needs a tag ref.

- **The Windows installer is about 58 MB instead of 103, and installs 275 MB instead of
  507.** The bundle packed all of VTK for the thirteen modules the 3D view uses -- VTK-m,
  HDF5, NetCDF, volume rendering, the web exporter -- and, from Qt and the MCP server's
  dependencies, things the application never loads: Qt's software OpenGL, the on-screen
  keyboard and the Qt Quick under it, the PDF image plugin, Pillow, the `cryptography`
  package and a copy of mypy. They are gone, and so are Qt's dialog translations for the
  thirty languages the window cannot be switched to. Measured on a Windows build of this
  tree, before and after, both installers compiled by makensis 3.11: 103.4 MB became
  57.8 MB, 1,637 installed files became 1,077, and the built
  application -- with the change below -- starts in 1.1 s instead of 1.8 and draws the 3D
  view and the guide's step pictures exactly as a source run does. The AppImage and the
  disk image are built from the same spec and lose the same VTK and Python parts; their
  new sizes are not measured yet.

- **The window opens in about half the time.** It imported the 3D view -- VTK and numpy --
  at start, for a panel that starts shut; it now imports it when the panel is first opened,
  or a 3D picture is first asked for. Time from launch to a window on screen, from source
  on a desktop: 1.2 s became 0.65 s. A test holds a window start to importing nothing 3D,
  and another holds every method that draws in 3D to importing the view itself, which is
  the one mistake here the type checker cannot see.

- **The 3D view loads VTK in a third of the time.** It imported the whole of VTK -- forty
  modules, from the web exporter to volume rendering -- to draw with thirteen, and that
  was 425 of the 560 ms the window spent importing before it could show anything. It
  imports the thirteen now, in about 165 ms. A test renders a board in a process that
  never imports the rest and compares the picture with one that does: on the machine it
  was written on they are identical to the byte.

- **Choosing a board takes a seventh less time.** Each board trial routed the winning
  placement again after the placer had already routed exactly that board to choose it. A
  trial now takes the placer's route when its document is that same document, and routes
  afresh when it is not. Every example's chosen board, every verdict and every placed part
  are byte for byte what they were, over seeds 0 to 3. Measured under the team's heavy-job
  lock, four seeds summed, before and after: atmega328-relay 129.8 → 115.2 s, nano-relay
  60.9 → 49.9, ne555-blinker 44.1 → 36.5, lm317-supply 40.0 → 33.8, arduino-io-shield
  23.3 → 21.7, lpb1-booster 16.3 → 13.5, ne555-astable 12.7 → 10.8.

- **And a further tenth, by the placer remembering what it has worked out.** 45 % of the
  placer's questions about whether two parts overlap or run hot were ones it had answered
  before: the same two parts at the same two spots, as parts move away and back. One
  planning run now keeps those answers, and nothing outlives it. The same proof, and the
  same measurement, after the change above and then with this one too: atmega328-relay
  115.2 → 108.4 s, nano-relay 49.9 → 48.5, ne555-blinker 36.5 → 31.0, lm317-supply 33.8 →
  28.8, arduino-io-shield 21.7 → 19.0, lpb1-booster 13.5 → 12.1, ne555-astable 10.8 → 9.5.
  Choosing a board takes 21 % less time than it did: 327 s became 257 for all of them.
- **Place on the Board, choosing a board and Auto-place use up to four processor cores.**
  A placement is four independent searches, each from its own fixed seed, and a few
  independent routes that judge them; they now run side by side in worker processes and
  take the time of the slowest instead of the sum. The answer cannot change: on every
  example at seeds 0 to 3, every chosen board, every verdict and every placed part is byte
  for byte what one process gives. Choosing a board on all seven examples, alternated run
  by run with the one-process build under the team's heavy-job lock, the pool's own start
  included: 84.1 s became 28.4 -- atmega328-relay 36.3 → 12.8 s, nano-relay 15.5 → 5.2,
  ne555-blinker 10.5 → 3.3, lm317-supply 9.1 → 3.0, arduino-io-shield 5.4 → 1.7,
  lpb1-booster 3.9 → 1.4, ne555-astable 3.4 → 1.0. Cancel still keeps the best found so
  far: every worker hands back where it had got to. A machine with two cores or fewer
  places in one process as before, and `PERFBOARD_STUDIO_PLANNER_WORKERS` sets the number.
  Where the workers cannot start at all, the first placement waits at most 20 s for them
  and then runs in one process, and so does every placement after it until the window is
  closed; every release checks the workers start from the Windows, Linux and macOS
  bundles. A worker that dies -- an antivirus, the out-of-memory killer, Task Manager --
  costs that run's jobs being done again in the window's own process, the same placement,
  and the next placement gets new workers; it never leaves a placement waiting.

- **New Project asks a name and a place, and the board comes second.** It asked which
  board before there was a circuit to try on one, and then the Board step asked again: a
  breadboard chosen twice, and a perfboard size picked blind where step 2 would have tried
  every stock size with the circuit laid out on it. The board question has an Other Board
  button now -- a breadboard, a stripboard or any size, through Board Setup -- which is
  where a project's board is chosen.

- **DRC and LVS findings are said in Turkish in a Turkish window.** The findings panel
  was the one place a Turkish window still read English sentence after sentence: "Pin 1 of
  X7 (net 'GND') is not connected to anything...". Every finding the checkers write -- 47
  sentences and the words they are built from -- is now said in the window's language, with
  its copper named by its ends and its parts by their references. The findings themselves
  are unchanged: MCP, the headless run and the goldens read the English as they did. A
  finding no sentence recognises is shown in English, whole, rather than half-translated.

- **A catalog search reads a word the way a person types it.** "LM358N", "NE555P",
  "SN74HC595N", "L7805CV" and "ATtiny85-20PU" find the part whose number they carry, with a
  package letter, a maker's prefix or an ordering code on it, and "LM350" still does not
  find the LM35. Hyphens and spaces no longer count, so "opamp" finds the op-amp and "5v
  regulator" the 7805. A part can carry aliases for words its summary does not say:
  "stepper" and "28BYJ-48" find the ULN2003A, "motor driver" the L293D. Parts the words
  NAME come before parts whose summary merely mentions them, so "switch" lists the push
  buttons ahead of the 2N2222A. The Parts panel and `list_catalog` search one way, through
  `catalog.part_matches` -- the panel used to look for the whole text as one piece, so "op
  amp" found nothing there.

- **Eight more searches find their part**, from a sweep of 130 things a beginner types in
  English and Turkish: "voltage regulator" and "voltaj regülatörü" find the regulators,
  "microcontroller" and "mikrodenetleyici" the ATtiny85 and ATmega328P, "terminal block"
  the power terminal, "batarya" the batteries, "adaptör" the DC jack, "kızılötesi" the IR
  receiver, "anahtar" the push buttons. And a name is named only from the start of a word,
  so "led" no longer ranks an OLED as named.

- **In Turkish, a catalog part named for what it is is named in Turkish**: "Tact buton 6×6
  mm" beside the package row "Tact buton, 4 pin", where it said "Tactile switch 6x6 mm",
  and the Turkish name finds it. A part number is printed as it is on the part.

- **The README opens with the window in motion, and three steps.** The picture at the top of
  both READMEs is now the application itself taking the 555 blinker example from the sheet
  to its build guide: the welcome screen, the board dialog with every stock size tried,
  placing, routing, the guide. `tools/make_workflow_demo.py` drives the real window
  offscreen and writes it in either language, and `docs/RELEASING.md` re-records both after
  a version bump. The still it replaced moved down beside the solder side. Above it, three
  steps: download it, draw a circuit or open an example, and press the button at the end of
  the step bar until the build guide opens. The two install links moved into the first step.
  In both languages.

- **The architecture notes are `docs/ARCHITECTURE.md` now, and `CLAUDE.md` is a fifth of
  the size.** CLAUDE.md is loaded whole into every agent session and had grown a section
  per feature to 159 000 characters. It keeps the commands, the gates and the rules every
  change has to keep -- the immutable document, the pure engine, the differential proof,
  conductors, hole addressing, layering and i18n -- and ends with every other section
  listed by what somebody is about to touch. The sections moved word for word.
  `tests/test_docs.py` fails on a section that list does not name, and on CLAUDE.md
  growing past 40 000 characters.

- **What placing and routing say on the status bar no longer ends in milliseconds.** "6/6
  nets routed… (91 ms)": how long the router took is a number for whoever tunes it, not
  for somebody reading whether their board is wired, which is why the DRC count lost its
  milliseconds to a tooltip earlier. The question before applying a placement lost its
  milliseconds too.

- **The status bar says what was done as done.** After every edit it showed the edit's
  undo label, which is an order: "Use a 2 x 8 cm board", and in Turkish "2 x 8 cm kart
  kullan", which read as the application telling somebody which board to use. It says
  "Done: Use a 2 x 8 cm board" now ("Yapıldı: …"), and the Edit menu keeps the label as it
  was, where Undo offers to take it back. After Place on the Board it says "Ctrl+Shift+A
  tries another arrangement" instead of arranging "from a different seed", the placer's
  word for it.

- **The step bar counts in words, and the Turkish findings lost their brackets.** The bar
  said "10 part(s) · 7 net(s)" and "0 error(s) · 18 warning(s)" all the time; it says "1
  part", "10 parts" now. In Turkish, which says "parça" after any number, nothing changed
  there, but four findings read "pin(ler)ini … parça(lar)ı": they are said so that no
  suffix is needed, as "'GND' netinin bağlandığı BT1, C1 henüz kartta yerleştirilmedi
  (pinler: BT1.2, C1.2)".

- **The schematic's text can be read where the sheet opens.** A typical sheet opens at 3 to
  5 px/mm, where its pin names were drawn 6 px tall and its references 8, so nothing on it
  could be read without zooming in first. The smallest sizes are now 11 px for a
  reference, 10 for a value or a net label and 9 for a pin name, chosen from sheets
  rendered side by side. Zoomed in, text is its sheet size as before. The exported SVG,
  PDF and PNG are unchanged.

- **A check in the build guide panel is marked as a measurement, not as passed.** Every
  check -- "I11 ↔ K11 must be open", "LED1.1 ↔ R3.2" -- was a green tick before anything had
  been measured, the mark and the colour the window gives a clean board. It is an ohm sign
  in blue now, in bold when it must pass before power goes on. Chosen from candidates
  rendered side by side.

- **Other Board can be chosen while the boards are being tried.** Choosing a board tries the
  circuit on every stock perfboard first, which is 8.6 s on the 555 blinker, and only then
  showed the dialog that has Other Board. Anybody holding a stripboard or a breadboard sat
  through every perfboard trial and threw the verdicts away. The trial's own progress
  dialog has an "Other Board…" link now: it stops the trial and goes straight to Board
  Setup.

- **A cancelled board trial says so on the status bar**, and after how many boards. The bar
  kept whatever it said before, over a question that showed only the boards tried so far.

### Fixed

- **The nano-relay example, and any KiCad netlist with a relay on a SANYOU SRD footprint,
  was wired wrong for the real relay.** Such a relay was guessed onto `relay-spdt`, so the
  netlist's pin 1 -- COM, in KiCad's numbering -- landed on a hole `relay-spdt` gives a
  COIL leg, its NC on the hole for COM, and the copper was laid for that -- wrong for a real
  SRD, whose legs are not where those holes are either. If you built the nano-relay example,
  or a board imported this way, check
  the relay's wiring against its datasheet. `Relay_SPDT_SANYOU_SRD_Series_Form_C` now maps
  to `relay-srd`, the measured footprint, numbered as KiCad numbers it. The nano-relay
  example is rebuilt on it: the real relay is larger, so it moved from a 6 x 8 cm board to
  7 x 9 cm and every part was placed again; it routes with no DRC error or warning, and ERC
  finds nothing.

- **The board view, the guide's step pictures and the 1:1 print drew a round LED's flat on
  the anode.** The flat on a real LED marks the cathode, so anyone who oriented an LED by
  the picture or the print put it in backwards. If you built a board that way, turn the
  LED round: it lights only one way. The flat was cut beside pin 1, and an LED's pin 1 is
  its anode; the 3D view always had it right. A two-leg LED's flat is now on the lead it
  calls K; an LED with more legs keeps it beside pin 1, as the makers' drawings of RGB
  LEDs have it.

- **The window's build guide never said to cut a stripboard's tracks.** The exported guide
  has always had a table of them, but the Build Guide panel listed only the steps and the
  checks, so the cuts were in it only as "I11 ↔ K11 must be open", and Next Step to Do went
  straight past them to the first part. A stripboard built from the panel kept every strip
  whole, with every part on a strip joined to its neighbours. If you built one from the
  panel, check it against the exported guide's "Cut these tracks first" table before
  powering it. The cuts are the first rows of Preparation now,
  "Cut these tracks first": ticked and remembered like steps, the first place Next Step to
  Do stops, and picking one shows the hole on the board. The guide's summary counts them
  ("9 track(s) to cut"). A check in the panel says how to measure it when hovered, and
  shows where the probes go when picked.

- **The build guide says what a lead's name means on the part it is on.** A pin called A
  or K was read as an LED's lead wherever it was. A catalog 1N4148 was "Cathode (short
  lead, flat on the rim)", though a diode has neither; a 6N137, a 74HC165 or a MAX485 was
  told "Anode (long lead)" and never where its notch goes. A tactile switch and the
  LCD 1602's backlight got the same LED wording. Now an LED keeps its long lead and flat, an
  electrolytic its long lead and stripe, a diode its band, and a TL431 is oriented leg by
  leg. Anything else with a + or a - (a buzzer, a battery, a servo plug) is told which lead
  is which and nothing more. `tests/test_guide.py::test_a_lead_name_means_what_the_part_is`.

- **A value typed over a catalog part takes that part's pinout with it.** Changing a
  BC547 to a 2N3904 in Part Properties kept the BC547's C-B-E under a transistor that is
  E-B-C, and nothing downstream could tell: the sheet, the guide and ERC all read the names
  the part carries. The names a value brought now follow the value -- in Part Properties and
  in the sheet's Edit a Part alike -- and the dialog says so under the names. Names somebody
  typed are still theirs; the dialog says what the catalog has instead of overwriting them.
  Part Properties also gives an unnamed part the catalog's names when its value is one, as
  Add a Part always did.

- **The installers carry KiCad's package models.** Every Windows, Linux and macOS
  installer since 0.12.0 shipped without the meshes the 3D view draws real packages from,
  so it drew the generated block for every part -- a DIP as a slab, an electrolytic as a
  plain can -- while a `pip` install drew the real ones. The meshes are data, not code, and
  the build only ever collected code. They are in the bundle now with their licence and
  notice, and the release checks every bundle for every one of them, as it already checked
  the wheel.

- **A link on stripboard joins the strips it is soldered into.** A link ending in a free
  hole -- the usual way to link two strips -- was read as joining nothing, because only
  what touched the copper side counted, and a link is fitted from the other side. So LVS
  could call a board that works open, and could miss a short a link really makes. A
  link's end now counts as soldered to its strip, as a lead does. If LVS passed a
  stripboard of yours that has hand-drawn links, run it again.

- **Autoroute on stripboard links strips through free holes, and round the parts where it
  can.** Every link ran from one pin's hole to another's, so each end shared a hole with a
  lead, and a link between two of a chip's pins ran under the chip: one Autoroute of the
  NE555 blinker on a 5 x 7 cm stripboard gave 18 `jumper-under-body` warnings. A link now
  goes into a free hole of each strip, and under a part only where no pair of free holes
  keeps it out, so the same board gives 8, and the six finished examples auto-placed on
  stripboard go from 132 to 32. A strip with no free hole left is still linked at a pin.

- **The nano-relay example's "12V IN" no longer covers J1.** Board labels in the examples
  were kept clear of every part's body but not of its printed reference, so this one sat on
  "J1" in 2D and under the terminal in 3D. They keep clear of the reference now; no other
  example's label moved.

- **A component-side jumper ending on a pad joins whatever is soldered to that pad
  underneath.** A jumper's end passes through the hole and is soldered underneath exactly
  like a component lead, but only a lead was counted as joining a hole's two sides. A
  jumper mending a crossing -- trace up to the obstacle, a jumper over the top, trace on
  -- read as joining nothing, so LVS could call a working board open and could miss a
  short made through such a pad. A jumper's end now joins its pad's two sides as a pin
  does, except where the hole has no copper (a bore, an undrilled finger, a cut). This
  reverses the original engine's own rule, "keeps a top-jumper from connecting the bottom
  side except through a pin"; none of the fifteen reference boards holds such a pad, and
  a test now says so. If LVS passed a board of yours with hand-drawn jumpers, run it again.

- **Enter in Add a Part takes the part the filter names.** The catalog is listed first and
  searched by what a part does as well as by its name, so typing "LED" and pressing Enter
  added a MAX7219, an LED display driver with 24 pins. Enter now takes the first row whose
  name has what was typed as a word, or the start of one -- "LED" is inside "OLED" too, and
  "ATtiny" still names the ATtiny85 -- the one where the word comes EARLIEST ("header" takes
  a pin header, not "Power in, 2-pin header"); when no name has it, a catalog part named by an
  alias or its kind ("anahtar", "pil"); and the first match only when nothing names one.

- **The part list counts sizes as numbers.** "LED, 10 mm" sorted before 3 mm and 5 mm, so
  typing "LED" and pressing Enter added a 10 mm LED; a 1x10 header stood between the 1x1 and
  the 1x2. The Parts panel and Add a Part now list sizes smallest first.

- **Work still ahead is not shown as wrong.** A part still in the design was listed in red
  under LVS from the moment it was drawn, and the status bar's LVS count turned red the
  moment a placement landed, because every net is open until it is wired. Both now follow
  the step bar's rule: an open is the wiring's news until the wiring is done, and a part not
  yet placed is the placement's.
  Pins nothing is wired to yet are not warnings yet either: a board just placed has every pin
  of every net touching nothing, and DRC says so pin by pin: Verify read "17 warning(s)" on a
  six-part board before any wiring existed, and the status bar went amber with it. Until the
  wiring is done they are its news, as an open is; after it, a pin still touching nothing is
  counted like any other warning. The findings panel still lists them.

- **The findings panel no longer calls pins waiting for their wiring violations.** With an
  NE555 placed and not yet routed, the status bar and the step bar read "DRC 0 err / 0
  warn" while the panel's DRC group said "28 violation(s)" over "Pin connected to nothing
  (warning)" in amber. While connections are left to route, those pins are counted apart
  ("0 violation(s) · 28 pin(s) not wired yet"), titled "Pin not wired yet", dimmed in the
  colour the status bar gives the connections left to route, and listed after anything
  actually wrong. LVS's "Net not wired yet" and "Part not on the board" are dimmed the
  same way, and so, while there is wiring left, is "Open: a net in pieces" -- red until
  now, beside the bar's dimmed LVS count -- and on stripboard a short, by the status bar's
  own rule. Once the last connection is routed, a pin still touching nothing is a warning
  in amber again.

- **Save As, Open and Import start where your boards are.** They started in the folder the
  process was launched from, which from the Start menu is the folder the application is
  installed in: the first board anybody saved was proposed as `board.perf` beside the
  program, or refused under Program Files. They now start beside the board open, else beside
  the board opened last, else in Documents, and an unsaved board is proposed under its own
  name -- an example opened untitled keeps the example's.

- **A refusal is said in words, in the window's language.** Joining two pins that are on
  different nets, a reference already taken, a part moved off the board or a locked one
  moved: the status bar said "[two-nets] U1.8 is on N1 and U1.1 is on N6...", the engine's
  code in front of an English sentence, in a Turkish window as well. The code is gone from
  every refused edit the window reports, and the refusals a person meets are translated. A
  file that will not open still names its code, which is what a bug report needs.

- **The findings panel names copper by where it runs.** A DRC or LVS finding about a wire
  said "Solder trace cond-21 passes through C13" or "Top jumper cond-14 (d27 to c33) ...
  [axis-aligned bounding-box check]": an id nothing at the bench can look up, and the
  checker talking about its own method. The panel says "Solder trace C10–C14" and leaves the
  bracket out. The findings themselves are unchanged -- MCP, the headless run and the goldens
  read them as they were -- this is how the window shows them.

- **A silent install answers its own questions.** The Windows installer's two message
  boxes, "Perfboard Studio appears to be running" and "Cannot write to the installation
  folder", named no answer for a silent run (`/S`, which is how a package manager runs it),
  and NSIS's documentation names exactly that as what stops a silent install. Under `/S`
  they now cancel and the installer exits with an error, so an upgrade over a copy that is
  still open fails and says so rather than waiting.

- **The MCP server tells a client its own version.** It answered `initialize` with the
  version of the `mcp` library it is built on, so a client listed "perfboard-studio
  1.29.0", a release that does not exist. It reports this release's version now.

- **The docs said things that were no longer so.** Both READMEs counted 54 MCP tools -- once
  in figures and once in words -- and ~4250 tests; there are 57 and ~5000. `docs/MCP.md`'s
  count was already held to the server, and `tests/test_docs.py` now holds every count of
  tools in either README to `docs/MCP.md`. CONTRIBUTING's clone command named a repository
  that does not exist (`perfboard_studio`, with an underscore), counted ~2070 tests in under
  a minute, and said the three-platform test matrix ran on `main` only; it runs on every
  push. Both READMEs now say what ERC, the catalog, Add a Part and Change Part do.

- **New Project asks where the project goes starting from your Documents folder.** Every
  other file dialog already started there, but New Project's started in the home folder,
  so the first project of anybody who had never made one went in beside AppData. After
  that it still starts where the last project went.

- **The references on the 1:1 print can be read.** They were drawn at the editor's 12
  pixels, and on a 600 dpi page that is half a millimetre, beside pin names printed at
  0.9 mm. On paper they are 1.1 mm tall now, on the same dark plate as on screen.

- **A board set up from the File menu counts as chosen.** Only the Board step marked a board
  chosen, so after a stripboard was set up by hand through File ▸ Board Setup, Place on the
  Board asked "Which board is this going on?" all over again. A board set up and accepted
  is chosen from either door now. A board change Board Setup refuses is also said in the
  window's language, not as the engine's English with its code in brackets.

## [0.21.0] - 2026-10-21

### Added

- **A resistor or a diode can stand on end.** `axial-1h-6.3x2.5-v` is a quarter-watt
  resistor stood over pin 1 with its other lead bent back over the top into the next hole,
  and `-v2` stands it over pin 2 -- the way a part is fitted where a board has no room to
  lay it down. It is that part everywhere, not only in the picture: its body is over the
  one hole in DRC, the placer and both views; it is as tall as KiCad's own model of it (9.5
  mm for the DIN0207, measured), so a height limit catches it where the lying one fits; the
  guide fits it with the small bodies and says which hole it stands over, which way to bend
  the lead, and for a diode which end is up; the STEP file stands it upright. KiCad's
  `R_Axial_..._Vertical` and `D_..._Vertical_AnodeUp` / `_CathodeUp` footprints import as
  one, and Custom Part ▸ Axial asks how it is mounted. The guide fits one with the bodies
  as tall as it stands -- a DIN0207 among the LEDs, a long power resistor later, with the
  electrolytics or the tall parts. The 3D view draws the DIN0204, DIN0207 and DIN0309
  resistors and the DO-35 and DO-41 diodes from KiCad's own `_Vertical` models, at both
  pitches and over either pin, each exactly as tall as DRC measures it -- so an imported
  lying DO-35 is now `axial-<n>h-4x2-pol`, KiCad's 4.0 mm body rather than 3.5. (thanks
  @vindavs)

- **A breadboard can have a wide channel**, for the modules too wide for the 0.3 inch one:
  an ESP32 devkit's pins are 1000 mil apart and on an ordinary board leave no hole free
  beside any of them. Board Setup ▸ Channel offers 600, 700, 900 and 1000 mil, and an agent
  asks with `set_board(channel_mil=…)`. The pattern is the one printed wide bodies have --
  measured off lhm0's wide-mcu-breadboard, hole for hole -- with the ordinary clips and the
  rails three pitches outside the strips, so it is still the board's shape: one row of grid
  per 100 mil, and nothing new in the file. **Narrow part** keeps the 300 mil channel for
  the first columns, with their strips moved in to meet it, so a DIP still fits beside the
  module, as lhm0's "flex" bodies do -- offered by name in the Channel list, "900 mil flex"
  and "1000 mil flex"; that one is written to the file, and only when it is set. On the
  1000 mil flex board the real narrow part is half a pitch off the grid the rest is on, so
  it is drawn 1.27 mm high; every clip, name and connection is exact. Place on the Board
  puts the module across the wide channel and Autoroute wires it as any breadboard; both
  views draw the groove as wide as the channel, and the print where the strips are.
  (thanks @RespawnDespair)

- **Breadboard jumpers can be laid along the grid.** Route ▸ Lay Wires Along the Grid, and
  `wires="grid"` for an agent's `autoroute` and `reroute`, now shape a breadboard's jumpers
  the way the pre-bent kits are made: along a row and down a column, an L, or a U or a Z
  round a part rather than under it -- where straight jumpers fan out across the board at
  every angle. Each takes a lane of its own where one is close, because two jumpers down
  one row hide each other from above. They may cross, as they do on the plastic. The cut
  list and the guide cut each one to the length it runs, corners included. On a real
  830-point board the 46 jumpers that had 28 parts standing over them as chords have 2
  along the grid. (thanks @RespawnDespair)

- **An agent can bend a wire, take copper back and mirror a part.** `add_wire` takes
  `via`, the holes a wire bends at on its way, and it and `add_solder_trace` return the
  new conductor's `id`. `delete_conductors` takes copper off by id, all or none, as one
  undo step -- before it, `undo` was the only way back from a wire an agent had laid --
  and `mirror_component` puts a part on the solder side, as `mirrored` on
  `place_component` and each `place_parts` entry does. `get_board_info` lists every
  conductor as `{id, kind, net, side, path}` and a `run_drc` violation names the
  `components` and `conductor_ids` it is about, so an id can be found to begin with. A
  placed part's value needed nothing new: `update_part(ref, value=...)` already set it,
  and says so now. 57 tools. A path that names one hole twice in a row is refused
  (`repeated-hole`) rather than stored as a bend that is not there. (thanks @vindavs)

### Fixed

- **A top jumper drawn by hand runs over the component side.** The drawing tool left it on
  the solder side, so on a perfboard the 3D view drew it under the board and DRC judged it
  against the solder side's copper, while Autoroute and an agent's `add_wire` laid the
  same jumper on top. All three ask one rule now.

- **A click on the board picks what is under the pointer.** A part answered clicks over its
  padded courtyard and a strip for a reference label it no longer paints -- 13 mm tall on a
  2 mm resistor -- so with parts two rows apart a click on one selected its neighbour, and
  59-81% of the holes on the shipped examples sat inside some part's hit area. A part is
  now picked by its body and the pads its pins stand in (18-37% of the holes). Copper on the
  face being looked at is drawn, and picked, above the parts: from the solder side most of
  the solder-side copper on the examples could not be clicked at all (37 of atmega328-relay's
  59 runs), and now at most two per board cannot, each lying under another wire along its
  whole length. A right-click on such copper offers the copper and a double-click there no
  longer opens the part underneath; from the solder side the lead ends are still painted
  over the joints that land on them. A part's printed reference still picks it, measured
  at the zoom it is printed at. (thanks @vindavs)

- **A wire an agent lays on a solderless breadboard goes on top.** `add_wire` left every
  wire on the default bottom side, so on a solderless breadboard each one was a
  `not-on-breadboard` error the moment it was laid, `top-jumper` included. It follows the
  window's rule now: a top jumper runs over the component side, and so does every wire on
  a solderless breadboard. (thanks @vindavs)

- **A TO-92 shows which way round it goes in 2D.** It was drawn as an ellipse at every turn,
  so the view a transistor is placed in did not say which way to fit it. It is the D the 3D
  view draws now -- one shape from one helper -- with the flat where KiCad's model has it,
  on the solder-side shadow too, because the flat is moulded rather than printed. The 3D
  view's own D, drawn when the meshes are not installed, had its flat on the wrong side at
  0 and 270 degrees; it follows the part's turn and mirror now. And a mirrored part's
  borrowed package is no longer drawn inside out: reflecting it by the actor reversed every
  face, and two-sided lighting then lit it from within -- a mirrored TO-92 came out at a
  third of the brightness of the same part unmirrored. (thanks @vindavs)

- **Autosave no longer writes over a file somebody else changed.** A window with unsaved
  edits rightly does not reload when its file changes on disk, but autosave then wrote the
  window's board into the file anyway, so a change made by a script, an agent or another
  editor vanished half a minute later without anyone choosing. Autosave now leaves such a
  file alone, keeps the window's edits in the recovery record, and says the file changed on
  disk. (thanks @vindavs)

- **A recovered board is not written over its file until it is saved.** Recovering a board
  after a crash promises to touch nothing on disk until Ctrl+S, but autosave wrote the
  recovered board into the file at its next tick -- with no `.bak`, since there was no
  deliberate save of it to back up -- and marked the window saved. It waits for the save
  now, and the recovery record keeps the work in the meantime.

- **A new board can be made a breadboard in Board Setup.** Choosing either kind of
  breadboard on a fresh document was refused -- "a breadboard has no mounting holes; remove
  them first" -- about the corner bores and finger strips the starter board comes with,
  which nobody had added. Changing the kind of board now takes the old board's fingers and
  bores with it, as choosing another stock size always has, in one undo step.

- **After Place on the Board, Next routes the board.** Every net is open between placing the
  parts and wiring them, and the step bar counted each one as an error: Verify turned red
  the moment a placement landed and Next said "See the Findings" instead of "Autoroute". An
  open now counts once the wiring is done; a short, or a DRC error, still counts at once.

- **The Turkish interface says the rest of it in Turkish**: the status lines after copy,
  paste, duplicate, Go to Part and autoroute (which style won, which conductors went stale),
  the pin-adding and drawing lines (which named the conductor by its id, "solder trace
  wired"), the board's hover tips, the undo labels for placing a symbol and moving several
  parts, the window title of an unnamed board, the reasons a file would not open, the
  gestures on the keyboard-shortcuts card, the mounting holes and fingers in Board
  Features, the files a project save could not write, and the 1:1 PDF's own print. The
  unsaved-changes question starts with a capital and its button says "Kaydetme" rather than
  Qt's "At".

- **Every filter finds a Turkish word whatever its i.** Typing "iletken" or "ısı" found
  nothing, because a capital İ or I does not lower-case to the letter typed; the findings
  filter also finds "hata" and "uyarı" now, as its placeholder says.

- **"1 hole apart", not "1 holes apart"**, in the English build guide.

- **Every other example in the welcome dialog is readable.** Lists and tables were left to
  the platform's light palette, so their alternate rows came out pale grey under light
  text; they take the panels' colours now, and their selection is the trees' blue.

- **Enter in Board Features no longer deletes a mounting hole.** Qt made Remove the dialog's
  default button, so pressing Enter in the hole-diameter box removed whichever feature was
  selected in the list. No button there is the default now.

- **A net of parts not yet placed is not drawn in green.** The Nets panel said "not
  placed" in the colour that means done; it is dimmed now, as anything still to come is.
  Board Setup's size line wraps instead of running off the dialog ("0.64 m"), and the pin
  table in a part's properties is as wide as its heading.

- **Re-route Everything on a stripboard or a breadboard uses that board's planner.** It went
  to the perfboard router, which took a breadboard's jumpers up and laid solder traces and
  bare wire in their place -- nineteen errors and a short on the NE555 -- and replaced a
  stripboard's links with traces along strips already joined. It now takes the links or
  jumpers up and lays them again in one undo step, and the cuts stay. The MCP `reroute`
  does the same. Autoroute after Auto-place on such a board clears the stale jumpers and
  asks about the moved nets first, as the status line said it would, and Preferred
  Connection and Crossings are greyed out there, since its planner reads neither -- as is
  Lay Wires Along the Grid on a stripboard, whose links run across the strips either way.

- **Board Setup with nothing changed leaves the board as it was.** OK rewrote the border to
  the 2 mm a printed legend is given when it is turned on -- on five of the six examples,
  each a stock size that prints its own -- so a dialog nobody used left an undo step, a
  modified title and a slightly bigger board in the 1:1 print, 3D and STEP. On the sheet the
  Box button draws the shape it shows (after Line was picked it said Line and drew a box),
  and its menu has the box on it to go back to; a new net cannot be OK'd without a name.

- **Duplicate and Paste land where the copy fits.** A copy went one hole diagonally off
  its original, which kept the two anchors apart and put the bodies on top of each other:
  every Duplicate was an overlap, a shared pin hole or, on a breadboard, pins in the
  channel, to be dragged away. It now goes to the nearest position where its courtyard is
  clear, every pin has a hole of its own that can take one, and no pin lands in somebody's
  copper.

- **Smaller things the window said wrong.** Auto-place on a design with nothing placed
  said "the board is empty" instead of pointing at Place on the Board; Next Step to Do on a
  guide with no steps said every step was done; on a stripboard the shorts its strips make
  before they are cut turned Verify red ahead of the Autoroute that cuts them; the
  placement summary named a breadboard's holes by the grid; Board Features offered corner
  holes and fingers a breadboard refuses, and eight fingers on a board five holes wide.
  The Language menu names each language in itself -- English, Türkçe -- so somebody who
  cannot read the window's language can still find their own.

- **One Turkish word for each thing.** Wire is "tel" everywhere (it was "kablo" in nine
  places, including the routing style), the schematic "şema", the board "kart", the guide
  "rehber", a stale conductor "eskimiş", an insulated wire "izoleli", a footprint "ayak izi"
  and a column "sütun"; the toolbar's two automatic verbs read alike (Oto Yerleştir, Oto
  Yönlendir). Every " -- " in the interface, in both languages, is the dash the rest of it
  uses.

- **A solderless breadboard's 1:1 PDF is its top alone.** Under it is the adhesive backing,
  and the export wrote a second sheet for a solder side it does not have. The `--headless`
  run and an agent's `export_pdf` write the top alone too; a solderable breadboard keeps
  both sheets, because it is soldered.

- **The planners explain themselves in Turkish.** What the stripboard and breadboard
  planners could not do (two nets in one clip or strip, a signal in a rail, a clip with no
  hole free), why the router gave up on a connection, the moves in Auto-place's
  confirmation and a netlist's skipped nets were English sentences in a Turkish window.
  They are recognised and said in the window's language where they are shown; the engine
  still says them in English, so nothing an agent or a golden reads has moved.

- **A catalog part's hover says how to hold it in Turkish too.** The citation stays as
  written, and the note after it -- "TO-92 legs 1-2-3 left to right, flat face towards
  you", "cathode is the banded end" -- is said in the window's language, for the 39 parts
  that end in one.

- **The welcome window offers a KiCad netlist as the side door it is.** It was a button as
  large as Draw a New Circuit, which said the circuit came in from KiCad as often as it is
  drawn here. It is a small link at the foot of the Start column now, and still in the File
  menu and on a drop.

- **A status message cut short is whole on hover.** The counts on the right of the status
  bar take their room first, so on a 1366 px screen an autoroute report lost its last
  clause to them.

- **An agent's `autoroute` on a stripboard or a breadboard clears stale copper first**, as
  the window's does and as it always did on perfboard, and says how much it removed.
  (thanks @RespawnDespair)

- **An unused lead in a breadboard clip was a party to nothing.** Moving a header into the
  clips of a chip's unused pins joined them to its signals, and neither LVS (which asks
  only about declared nets) nor the planner nor the placer counted it. On a breadboard a
  pin no net declares is now a net of its own in a clip -- `cannot-separate` from the
  planner, a conflict to the placer -- and Optimize Placement ranks shorted clips ahead of
  everything else there, legality included, so a board whose parts already overlap no
  longer loses to any legal arrangement however many clips it shorts.
  (thanks @RespawnDespair)

- **The ATmega328 relay board and the Arduino I/O shield no longer hold their button down.**
  Both examples stood their push button on `sw-tactile`, whose pins 1 and 2 are one node,
  while their netlists -- KiCad's `SW_PUSH_6mm`, pins 1 and 2 the switched pair -- put
  RESET (and D5) on pin 1 and GND on pin 2: a reset held down for ever. They use the button
  as made, `sw-tactile-6x6`, as an imported netlist and the catalog already did. The shield
  moved from a 2 x 8 cm board to a 3 x 7 cm one to take it.

## [0.20.0] - 2026-10-19

### Added

- **The circuit is checked as it is drawn, before any board is.** ERC reads what each part
  calls its pins and says what cannot work: a chip with a supply pin connected to nothing
  (for a module, no ground), a VCC on a ground net or a GND on a power net, an electrolytic
  or an LED drawn the wrong way round, and a net naming a pin the part does not have. It
  also warns about a second supply pin left open, a wired NC pin, a net that reaches only one
  pin, a part connected to nothing and a net naming a part nobody has. A part placed from the
  catalog arrives with its pins named, so it is checked in full; a part whose pins nobody
  named is not guessed at. A DS18B20 with its supply tied to ground, a clamp diode from
  ground to a rail and an electrolytic on a negative rail are all left alone, and none of
  the examples has a finding.

- **Where it shows.** On the schematic, where the circuit is being drawn: every pin a finding
  is about is ringed, red for an error and a dashed amber for a warning, and hovering it says
  what is wrong. The findings panel is ERC / DRC / LVS, with the circuit's group first
  and open whenever it has an error; a finding about a part not yet on the board points at
  it on the sheet. The status bar counts it beside DRC and LVS. While the circuit has an
  error the Circuit step is marked as the problem and Next opens what is wrong, so a board
  is not chosen for a circuit that cannot work. The build guide warns when it is describing
  one, in both languages, and `--headless` prints every finding.

- **`run_erc` for an agent**, and an `erc` count in `get_status`: the one check that means
  anything on a design with nothing placed, which is when an agent drawing a circuit asks.

- **A solderable breadboard is a board type**: the breadboard's holes and strips in copper,
  as BusBoard's SB830 and Adafruit's Perma-Proto are, in the same three lengths. Its holes
  are named as a breadboard's (`e12`, `T+12`), its five-hole strips and rails join what a
  breadboard's clips join, and Place on the Board and Autoroute plan it as they plan a
  breadboard -- but it is soldered: the build guide is a soldering guide with an iron, a lead
  goes through and is trimmed, it takes a mounting hole, and solder on it is not an error.
  Board Setup asks its size and its border, which is where makers differ; the border starts
  at the half-size Perma-Proto's, 81 × 51 mm. Both views draw it as copper where the pattern
  has holes, with the breadboard's print in silkscreen, and the STEP model is drilled only
  there.

- **File ▸ Same Layout on a Solderable Breadboard** is what such a board is bought for: a
  circuit that works on the breadboard goes onto it hole for hole, every part and jumper
  where it was, as a new document -- the breadboard's own file stays as it was. An agent does
  the same with `set_board(board_type="solderable-breadboard")`.

### Fixed

- **A stripboard seen from underneath in 3D has its holes again.** Each strip was drawn as
  one solid bar standing just over the pads, so from the solder side -- the side a strip is
  checked from -- every strip was a plain bar with no pad and no hole anywhere along it. A
  strip is now holed at every hole and sits behind its pads, and on a solderable breadboard
  each rail's copper carries on across the columns its holes skip.

- **Autoroute on a breadboard it has already wired adds nothing.** It used to fit a second
  jumper across the rail pair every time it was run again: the ground's one island touched
  both rails through the bridge already there, and that read as two rails needing one.

## [0.19.0] - 2026-10-16

### Added

- **A solderless breadboard is a board type.** File ▸ Board Setup ▸ Type ▸ Breadboard, in
  the three sizes they are sold in: full (830 points), half (400) and mini (170, no rails).
  The pattern is the real one -- five holes to a clip up each half of a column, a groove down
  the middle for a DIP to straddle, and on the larger two a + and a − rail along each long
  edge -- and it is the board's shape rather than anything new in the file, so a `.perf` from
  an earlier release opens exactly as it did. Two parts of different nets in one clip are a
  short, and LVS says so; a pin where the board has no hole is a DRC error.

- **Every hole on a breadboard is named as the board prints it**: `e12`, the row letter and
  then the column, and `T+12` or `B-3` for a hole on a rail. The guide, DRC, LVS, the
  router's explanations, the window and the MCP server all say it that way, and an agent
  addresses a breadboard's holes the same way.

- **Place on the Board and Autoroute work on one.** The placer keeps two nets out of one
  clip, puts a chip across the groove because nowhere else separates its pins, and keeps
  everything but ground off a − rail and everything but power off a + rail. Autoroute plans
  jumpers into free holes -- one lead to a hole -- runs ground and power down the rails with a
  short jumper from each clip that needs them, bridges a rail pair once at the end of the
  board when both halves carry a net, and reports anything it cannot do. All six examples
  place and wire on a full-size breadboard with LVS clean.

- **It looks like one, in both views and in STEP**: white plastic with square openings, the
  groove, a blue line beside each ground rail and a red one beside each power rail, and the
  column numbers and row letters it prints. Leads go into the plastic and stop there; nothing
  is soldered underneath.

- **Its build guide is a building guide.** No iron, no solder and no flux on the bench --
  unless a chip has to go onto its adapter first -- and solid-core wire, because a stranded
  end frays in a clip. The jumpers go in first, flat on the plastic, cut to their length and
  two 6 mm stripped ends; then the flat parts; then each IC across the groove, pin 1 named by
  the hole; then everything else, shortest first. Each continuity check comes once the parts
  it probes are in. In Turkish too.

- **File ▸ New Board from This Design** takes the circuit to another board as a new
  document -- every part back in the design, the nets and the schematic carried, nothing of
  the old board's -- and asks which board to put it on. A circuit tried on a breadboard goes
  on to perfboard this way, and the breadboard's own file stays as it was.

## [0.18.0] - 2026-10-16

### Added

- **A part on the panel is wired to the board, not placed on it.** A pot, a jack, a
  footswitch, a DC socket or a bezel LED that lives in the enclosure is taken off the board
  with **Mount on the Panel**, on its right-click menu on the board or on the schematic. On
  the board it becomes the row of pads its wires land in -- where its pins were when they
  stood in a row, so the copper already laid still reaches them -- and it keeps everything its
  package used to say: an LED its A and K, a pot its symbol on the sheet. One undo step takes
  it back. Such a part can also be asked for directly as `wire-<n>`, with `-p<step>` for pads
  further apart and `-l<mm>` for how long each wire is cut, or from **Custom Part**; KiCad's
  `SolderWire` and `SolderWirePad` footprints import as one, and a KiCad potentiometer
  symbol on one stays a potentiometer.

- **The build guide wires it in with the long wires** (phase 7): which pad goes to which lug
  of the part, named as the part names it, and over which edge of the board the wires leave.
  Every wire is on the cut list, in its net's colour and gauge, cut to the length the part
  gives or marked "cut to fit"; the bench list counts them with the hookup wire. A continuity
  check on a net that reaches the part waits until its wires are in, rather than failing
  before they are.

- **Both views draw the wires leaving, and the same wires.** Each runs from its pad over the
  nearest edge in its net's colour, dressed like an insulated wire on the board, with its
  tinned end showing at the pad; in 2D it fades out past the edge on its way to the panel, and
  in 3D it rises out of the pad and drops away past the edge. A row of pads pointing at its
  edge is laid in lanes side by side, rather than every wire on top of the one in front.

- **Every such wire says where it goes.** It carries a marker just past the edge, as a
  harness wire does -- "RV1·2", or "J1·T" once the jack's leads are named -- in both views:
  printed on the wire in 2D, on a white sleeve in 3D. The part's tooltip lists each wire with
  its pad, the lead at the other end, its net and its colour, and the guide's step says the
  same of each one: "H24 to RV1 pin 1 — GND, black wire". A part off the board no longer
  prints its pin names beside its pads, where they lay on top of its own wires, and other
  parts' names stop short of those wires.

- **Two more symbols a part can declare**: a potentiometer, and an LED once its leads are
  named A and K. In the part's properties, and as `potentiometer` and `led` for an agent.

- **A surface-mount chip goes on the board on a DIP adapter.** A SOIC, SSOP, TSSOP or MSOP
  is soldered onto a small adapter board that stands on two rows of header pins, numbered as
  the DIP of the same pin count -- so the netlist drawn for the SOIC lands on the board
  without a pin moving. Asked for as `adp-soic-8`, `adp-tssop-20` and so on, or from
  **Custom Part**. The board is the size the makers sell (rows 0.3 inch apart for eight pins
  and 0.6 above, half a pitch of board round the holes), and the part is as tall as the chip
  on it or the header's tails, whichever stands higher. Both views draw the chip on its
  adapter, legs and pin-1 dot included.

- **A KiCad netlist's SOIC, SSOP, TSSOP and MSOP footprints import on an adapter** instead
  of being refused as surface-mount, and a part the catalog knows keeps its pin names in the
  smaller package: an LM358 in a SOIC-8 is the catalog's LM358. A footprint with an exposed
  pad, a SOT-23 or a QFN is still refused, because no DIP adapter brings it out pin for pin.

- **Three more parts in the catalog**: the DHT11 and DHT22 humidity and temperature
  sensors, pinned from Aosong's datasheets, and Pololu's A4988 stepper motor driver carrier.
  The carrier is drawn as what is on it in both views -- the chip, the sense resistors, the
  capacitor and the current-limit trimmer, from Pololu's own photograph -- but only for a
  part named Pololu: the StepStick boards sold as "A4988" share its pins and not its parts,
  and keep the plain block.

- **Pololu's DRV8825 carrier and the Seeed XIAO ESP32C3 in the catalog**, each drawn as what
  is on it: the DRV8825's chip across the lower half of its purple board, the XIAO's USB-C
  socket, shield can, buttons and antenna socket -- placed from Seeed's own board file. On
  these two, and on the A4988, the real parts stand where the names beside the pins would
  go (their makers print the names on the back), so the names are printed over the parts on
  the same dark tag the names on the board wear, and every part is where it really is.

- **The build guide has the chips soldered onto their adapters first**, in phase 0 while the
  bench is clear and the legs can still be reached, and then fits each adapter as the DIP it
  stands in for: a socket in phase 2 if there is one, the adapter with the other ICs at the
  end. The bench list counts the header pins and asks for a magnifier.

### Changed

- **The phenolic board is a quieter orange.** Still the hue of the boards in the photographs
  it was measured from, at less saturation: a whole board of flat orange was the loudest thing
  in the window, and an orange film capacitor all but disappeared into it.
- **`update_part` takes `off_board`**, which is Mount on the Panel for an agent, on the board
  or in the design. Any other new footprint for a part already on the board is still refused.

## [0.17.0] - 2026-10-12

### Added

- **The board view draws a module as what is on it too**, from above, for every module the
  3D view knows: the WROOM's can and antenna, the Nano's chip on its corner, the USB socket,
  the buttons, the cans of a buck module. The dark block across the middle said nothing about
  which way round a module was -- an ESP32 devkit's antenna end and its USB end looked the
  same -- and the pin names stopped short of parts this view did not show; now they stop at
  parts both views show, in the same colours.

- **A module's board is the colour its maker makes it**: a Raspberry Pi Pico is green and the
  Espressif devkits black, in the board view, the 3D view and the STEP export alike. Every
  other module keeps the blue most of them are made on.

- **The build guide keeps your place.** Each step in the Build Guide panel has a tick, and a
  ticked step is remembered for that board: the phase headings and the summary count what
  is done, and **Next Step to Do** picks the first step without a tick -- shown on the
  board, and in 3D when the 3D view is open -- which is where somebody coming back to the
  bench left off. The ticks live in the application's settings, not in the board file, so
  ticking one off does not mark the board modified or join the undo stack; a board saved
  under a new name takes them with it, and **Clear Progress** takes them all off, asking
  first.

- **A click in the 3D view selects what it lands on.** A part clicked there is selected on
  the board, which scrolls to it, and on the schematic, and the Build Guide goes to the step
  that fits it; a wire or a solder run clicked lights its net everywhere, as clicking a wire
  on the schematic does; a click on the bare board puts the selection down. What is selected
  anywhere -- on the board, on the schematic, in the Nets panel -- is tinted in 3D, so the
  three views side by side show one selection. Dragging still turns the camera: only a
  press and release in the same place counts as a click.

- **The 3D view steps through the build one step at a time, as well as playing it.** Two
  arrows either side of Play go back and forward a step -- and so do the left and right arrow
  keys while the 3D view has the focus (only then, because on the board they nudge parts).
  Playing is for watching the build go by; somebody following it at the bench wants the next
  step when they have done this one, and dragging the slider a pixel at a time on a 40-step
  board was the only way to ask for it. A step asked for stops the playing, and the Build
  Guide beside the view moves to the same step, as the view already followed a step picked
  in the guide.

### Changed

- **Board, Schematic and 3D stand side by side.** The 3D view used to open split off to the
  right of the board as a strip about 190 px wide -- it is shut on every start, so the
  window's opening proportions never reached it -- with the build guide stacked behind it
  as a tab, both their names cut short. Now a view opened takes its place beside the others
  and the middle is shared out equally between them; one closed gives its room back. The
  window opens on the board, the schematic and the 3D view come up beside it when they are
  asked for, and the build guide stands down the right, given room to be read when it opens.
  Because this is a new opening layout, a panel arrangement saved by an earlier version is
  set aside once and the window opens on the new one.
- **The Board, Schematic, 3D and Guide buttons are at the start of the toolbar, as
  switches.** They sat at the far end of the row, where they read as one more tool rather
  than as what is on screen; now each opens or closes its panel and is lit while it is
  open. Ctrl+1 to Ctrl+4 still only ever bring a view forward.
- **The 3D view carries its own tools.** Exploded View and Reset Camera are on a bar across
  the top of the 3D panel, as the schematic panel carries its own; they lived in the View
  menu, three menus away from the view they work on, and they are still there too.
- **The Turkish interface calls the 3D view one thing.** The toolbar button, the workflow
  bar and four tooltips said "3B" while every menu, dialog and the README said "3D"; it is
  "3D" throughout now.
- **An LM2596 buck module and an SN65HVD230 CAN breakout are drawn as what is on them.** A
  module's id carries its board and the height of its tallest part and nothing else, so in
  3D every module was its blue board with one dark block standing on it. A module whose value
  names one of these two -- `LM2596`, `SN65HVD230`, `VP230`, `CJMCU-230` -- now shows its
  parts at their datasheet sizes: the buck its two cans, the D2PAK regulator with its legs,
  the shielded inductor, the Schottky diode and the blue multi-turn trimmer with its brass
  screw; the breakout its SO-8 chip with its legs and marking, its 0805 resistors and
  capacitors and its silkscreen. The layout turns with the part and follows the pins' names
  (an LM2596 described with IN on the right has its regulator on the right), stays on the
  module's own board and clear of the pin names printed on it, and no part stands taller
  than the id says -- the height DRC measures. A value nobody wrote a layout for, or a board
  of another size, keeps the block, and the STEP export is still the envelope. Every module
  also shows the tinned pad each of its pins comes up through.
- **The five modules in the catalog are drawn as what is on them too** -- the ones most
  boards will carry. The ESP32-DevKitC is its WROOM-32 with the shield can and the antenna
  past the board, the regulator, the USB bridge, EN and Boot either side of the micro-USB
  socket; the ESP32-C3-DevKitM-1 its C3-MINI-1, the RGB LED and Boot and RST; the Arduino
  Nano its ATmega328P turned on its corner, the reset button, the four LEDs, the mini-USB
  socket and the unfitted ICSP holes; the Raspberry Pi Pico its RP2040, the flash and
  crystal, BOOTSEL and the green LED; the WEMOS D1 mini its ESP-12F and the reset button in
  its side. Positions come from the makers' own drawings -- Espressif's dimension drawings,
  Arduino's datasheet -- and from KiCad's models of the Pico, the D1 mini and the radio
  modules, measured rather than eyeballed. A module described with its pins the other way
  round is turned by their names, so the USB socket stays at the USB end, and a Nano Every,
  a Pico W or an ESP32-S3 DevKitC on the same footprint keeps the block rather than being
  drawn as a board it is not. The README's close-up of `nano-relay` is redrawn, with the
  Nano on it.
- **A module's pin names stop at the first part standing in their way**, in both views. A
  WROOM can is 18 mm wide between pin rows 25.4 mm apart, so no fixed strip beside the pins
  could be kept clear on a real devkit; the names now run until they meet a part, which is
  how the module's own silkscreen is printed, and every layout leaves each name room to be
  read. Where a real board puts a small part closer to its pins than that, the part is drawn
  a fraction of a millimetre in, and the layout says which. A module drawn as the block
  prints its names exactly as before.
- **A vertical terminal is drawn as KiCad's header with a screw plug standing in it.** It was
  one green block with the wire openings and the screw heads side by side on its top, which
  is no part anybody sells. The header is now KiCad's own Phoenix MSTBVA model -- the open
  pocket, the locking lip and its notches, the ends past the pins -- cut into ways like the
  side-entry block, so a header of any length is drawn. The plug is drawn from Phoenix's MSTB
  2,5/..-ST-5,08 sizes and stands IN it: its foot down in the pocket, its body resting on
  the rim with no gap between. On a vertical header the plug stands on end, so the wires go
  in from above -- each entry a real hole with a funnelled mouth and the clamp's metal cage
  down in it, straight over its pin as the 2D view draws it -- and the screws are in its
  side, slotted heads in round pockets, on the face a side-entry terminal's mouth would be
  on. Each way is its own cap with a groove between, the back carries grip ribs, and the
  edges are broken. The nylon and the metal are the side-entry block's, so the two kinds
  look like one family. The plug is narrower than Phoenix's 15 mm so it stays inside the
  footprint's 12 mm, which DRC and the placer measure; neither moved.

## [0.16.0] - 2026-10-06

### Added

- **The board leaves as a STEP model, to draw its enclosure round.** *File ▸ Export 3D
  Model (STEP)…* writes the finished board as solids a mechanical CAD program can measure
  and cut a box round: the board at its real size with every drilled hole and mounting bore
  through it, every part as the room it takes -- the very outline and height DRC's
  overhang and too-tall rules measure, a cylinder for a can, a barrel lying along its leads
  for a resistor -- every lead down through its hole and a millimetre past the solder
  side, and every wire along its path on the face it is laid on, as thick as the gauge the
  cut list prints plus its sleeve, lifted over whatever it crosses as the 3D view lifts it.
  Each part is its own named component (Board, R1, U1..., and Wires) in the colour the 3D
  view gives it. Written by the application itself (ISO 10303-21, AP214), so it needs no
  graphics driver and no new dependency; checked against OpenCASCADE, the kernel FreeCAD
  and KiCad read STEP with. A project save writes `-board.step` beside the other outputs,
  and the headless run writes `board.step`. Copper and solder traces are left out, as
  KiCad's own STEP export leaves copper out by default: an enclosure needs the room, not
  the solder.
- **`export_step`, the MCP server's 54th tool**, writes the same STEP model for an agent:
  asked to design the case, or only whether the board fits the one it has, it can now hand
  the board to the program the case is drawn in. It takes a file path and is refused
  without one, like every tool that writes, and needs neither Qt nor GL.

## [0.15.0] - 2026-10-06

### Added

- **Every wire in the build guide is drawn at 1:1, to cut and bend it on.** Each wire step
  shows the wire twice: bent to its shape over the board's holes -- a solid ring where it
  goes down through the board, a dashed one at each corner, the copper-coloured ends to
  strip -- and straight, with every mark's distance from the left-hand tip. Both are drawn
  as seen from the face the wire lies on, because a bent wire turned over is its own mirror
  image, and each tip is named by the hole it goes into. The guide ends with all of them at
  real size beside a 50 mm ruler: print at 100 %, check the ruler, cut, mark and bend. Tip
  to tip each drawing is exactly the cut list's length, because both come from the same
  numbers. A point a hand-laid wire runs straight through is not marked as a bend, and a
  shape too wide for an A4 page is turned a quarter -- a turn, never a flip. The guide's
  JSON gains each conductor step's `side`.

### Changed

- **The build guide's pictures come in close on what each step is about.** They were framed
  on the whole board, so on a 9 × 15 cm board a resistor was a few pixels of highlight and
  the picture said nothing a builder could act on. Each step is now framed on its own part
  or conductor with at least 30 mm round it to count holes from -- centred even at the
  edge, where the edge itself is the landmark -- and seen from the same direction as every
  other step on that face, so the pages still read as one board being built. A subject
  that needs the whole board gets the whole board.

- **The board question builds your circuit on the boards before it suggests one.** It used to
  lay the circuit out quickly on every stock size and suggest the first it filled to a third
  or less -- a rule set by looking at where the examples sat on the boards that same rule
  had picked for them, and a board and a half too big: the 24-part `atmega328-relay` was sent
  to 9 × 15 cm, most of it bare, and it builds just as cleanly on 7 × 9. Now the circuit is
  placed, wired and checked on that roomy board and on each size below it, and the suggestion
  is the smallest that builds as well -- every part placed, every connection made, no DRC
  error, no placement warning the roomy board does not have, and at most 20% dearer to wire.
  Each tried board in the dialog shows the placement it was judged by and what was found
  ("builds as well, at 104% of its wiring cost", "warns: Too close to a mounting hole"); the
  progress dialog names each board as it is tried, and Cancel keeps the answer so far. It
  takes a few seconds on a small circuit and about half a minute on a 24-part one -- once per
  design, since the answer is remembered until the design changes.

- **The examples moved onto the boards the application recommends for them**, placed exactly
  as the window places them. The sizes used to be written into the build script by hand,
  and each placement was the cheapest of a sweep of seeds -- a little better than anybody
  pressing the same buttons would get. Now the script asks the Board step's own question and
  commits the placement that board was judged by, at seed 0:

  | | was | now |
  |---|---|---|
  | atmega328-relay | 9 × 15 cm | 7 × 9 cm |
  | nano-relay | 9 × 15 cm | 6 × 8 cm |
  | lpb1-booster | 7 × 9 cm | 5 × 7 cm |
  | lm317-supply | 6 × 8 cm | 4 × 6 cm |
  | arduino-io-shield | 5 × 7 cm | 2 × 8 cm |
  | ne555-astable | 4 × 6 cm | 2 × 8 cm |
  | ne555-blinker (suggested) | 6 × 8 cm | 2 × 8 cm |

  The README's pictures of nano-relay and the assembly animation are redrawn from them, and
  the animation lays a board taller than it is wide across its frame rather than upright.

- **Place on the Board after choosing a board puts down exactly what the dialog showed**,
  at once. The board was tried with the circuit placed on it, so that placement is committed
  rather than worked out a second time, which took as long again and could come out
  different from the picture just approved. An edit in between makes it place afresh.

- **Auto-place keeps parts out from under the corner screws, and keeps a regulator or a
  relay away from the electrolytics as a matter of course.** DRC has always warned about
  both, and the placer only ever priced the second, by millimetres, behind the cost of
  routing -- so on a small board it would hand back a capacitor under a screw head or
  beside the regulator whenever that routed a little cheaper. Both are now counted by the
  same predicate DRC uses and ranked ahead of the routing cost, the way a part hanging off
  the edge or standing in a terminal's wire entry already was, and the summary says when a
  part was moved out from under a screw head or a hot pair moved apart. It matters most on
  the smaller stock boards, where the corners are where the room runs out first: measured
  on the examples, it is what separated a board one size down from the one they had room
  on. None of the fifteen golden fixtures has a mounting hole or a part that runs hot, and
  all of their placements came out byte for byte the same.

### Fixed

- **The board's tools left the toolbar when the 3D view or the build guide was opened.**
  The window kept ONE note of which panel was in front, for two groups of tabs -- the board
  with the schematic, the 3D view with the guide -- so pressing 3D, Build Guide or the step
  bar's "Open the Build Guide" made the board count as behind while it was showing: Delete,
  Rotate, Autoroute and the drawing tools disappeared until its tab was clicked, and a
  schematic in front stopped redrawing after edits the same way. Each group now keeps its
  own, and opening a panel in one says nothing about the other.
- **The schematic could hang the window by fitting itself for ever.** The sheet is drawn
  with a small margin round it, so fitting the sheet left that margin overflowing; a scroll
  bar came in, which made the panel smaller, which fitted the sheet again, which took the
  bar away -- over 8000 fits in 50 ms in a small panel, and no frame drawn. A paste that
  widened the sheet was enough to start it. A fitted sheet now shows no scroll bars at all;
  zooming or panning brings them back. A sheet that grows while it is fitted -- a paste, a
  new part parked past the edge -- is fitted again, rather than left with the new part
  off the edge of a view nothing can scroll.
- **The welcome window's "Draw a New Circuit" button lost its style.** Its stylesheet ended
  in one brace too many, Qt refused the whole of it, and every start printed "Could not
  parse stylesheet" three times. A test now reads the source for that mistake's shape --
  a plain string glued onto an f-string, still holding a doubled brace -- and this was the
  only one.
- **Opening the 3D view hung the window on macOS with Qt 6.10 or newer.** Every frame the
  panel drew asked Qt for another, so the window stopped answering the moment the panel
  opened. On that combination the panel no longer paints on screen itself; everywhere else
  it is drawn exactly as before.
- **The build guide gave bare wire its net's insulation colour.** A ground run of bare wire
  was "Cut 30 mm of black AWG 24", the cut list's colour column had red and orange in it
  for wires with no insulation at all, and the bench list asked for hookup wire in colours
  only the bare runs had been given. Bare wire is now "tinned copper", and the bench list
  asks for hookup wire and bare wire on two lines, each with its own gauges and length.
- **A wire given its own colour was cut from the net's.** A document can colour a wire
  itself, and the board view drew that colour while the build guide's cut list, step and
  bench list named the net's -- the screen said blue and the bench was told black. The
  guide now names the colour the wire was given: a stocked name as it is, a hex as the
  stocked colour it would be called ("#ffa500" is orange), any other word as written. The
  3D view read only "#rrggbb" and drew a wire called "red" in its net's colour; it now
  reads the colour exactly as the board view does, and a colour neither can read falls
  back to the net's in both instead of the board view painting it black.
- **Place on the Board left parts off a board that had room for them.** It laid the design
  out in lanes with a hole between parts and a row between lanes, and whatever the lanes had
  no room for stayed in the design with a count in the status bar -- a 24-part circuit on a
  7 × 9 cm board came back five parts short. Those parts are now put down where they overlap
  least and the placer works them clear; only a board that really is too small leaves any
  behind, and it says which.
- **The board-size question counted the finger strips as room.** Each stock board was laid
  out as a bare grid, so the two edge strips a board is sold with -- holes nothing can be
  soldered into -- and the pads its corner screws take were counted as space for parts, and
  a board could be called a fit that placing on it would then fall short on. They are
  reserved now, as they are when the design is placed for real.
- **DRC measured a screw head from the wrong point when the hole was moved off its grid
  position.** It took the nearest point of a part towards the hole's grid address and then
  measured from where the screw actually is, which agree only while the offset is zero: a
  head standing over the middle of a part could be measured to its far corner and pass.
  Every stock board's corner holes sit on the grid, so no board shipped with the tool was
  affected.
- **The Turkish README said the whole project was Apache-2.0.** Since 0.12.0 the 3D package
  meshes borrowed from KiCad are CC-BY-SA 4.0, and the English README's licence section
  says so and answers the two questions people have about it; the Turkish one was never
  given that paragraph. It has it now, and a test compares the two READMEs from here on —
  the same headings, code blocks, table rows and inline code, which is what a paragraph
  added in one language only looks like from outside. That test is what found it.
- **The Turkish README's "İki yüz" jump link went nowhere.** It pointed at `#iki-yuz`, and
  the heading's real anchor began with a dot nobody can see: GitHub lower-cases "İ" to "i"
  plus a combining dot and keeps both. The heading is now "Her iki yüz", which is what the
  English says anyway.
- **`docs/prior-art.md` said KiCad library data would be recorded there if it were ever
  bundled**, in every release since 0.12.0 bundled it. The record is there now: what was
  borrowed (the 3D shapes, not the footprints), where it lives, under which licence, and
  what the release checks about it.
- **`docs/RELEASING.md` announced four steps above a list of six.**
- **Both READMEs described PLAN.md as "kept as written"**, which is the very note PLAN.md
  retired when it became a living plan.

## [0.14.0] - 2026-09-30

### Added

- **A step bar: Circuit, Board, Placement, Wiring, Check, Build — and Next.** The window
  had every tool and no order: nothing said the circuit comes first, that a board is
  chosen before the parts go on it, that routing joins them, that DRC says it can be built,
  or that the guide and the 3D view are what it is built from. A row under the toolbar now
  shows the six steps, where this board stands on each ("8 parts · 7 nets", "5 x 7 cm",
  "8/8 on the board", "3 connections left", "0 errors · 1 warning"), and a Next button that
  does whichever is next — a DRC error or an open net first. Pressing a step goes where it
  is done. Choosing the board is a step of its own.

- **Boards chosen by looking at them.** The question of which stock board a circuit goes
  on is now a grid of pictures, each board with the circuit actually arranged on it, the
  suggested one starred and the too-small ones greyed; and New Board and Board Setup draw
  the chosen product — finger strips, corner holes, printed legend — beside the questions,
  redrawn as the size changes. The pictures are drawn by the board view itself.

- **A welcome that has somewhere to begin.** Draw a New Circuit, the shipped examples by
  name with what each one is ("11 parts on a 6 x 8 cm board", the drawn-but-not-built one
  first), Import a KiCad Netlist, and the six steps named once.

- **A wire on the sheet can be dragged from pin to pin**, as well as clicked at both ends.
  A drag used to take the first pin and do nothing when let go -- the gesture everybody
  tries first. The pin under the pointer is ringed before the click, and a pin is a target
  of at least eight pixels at any zoom (it was 1.2 mm: five pixels on a fitted sheet).

- **Ground and power from a pin's right-click.** A pin on nothing offers the sheet's rails
  by name, and GND and +5V when there are none — where it used to take the Label tool and
  typing the name.

- **`part.addMany`**: several parts into the design as one undo step, all or nothing.

- **The build guide in Turkish.** The guide is what this application is for — the thing a
  person follows with an iron in their hand — and it was English in a Turkish window: every
  step, every check, the cut list, the parts list and the page they are printed from. It is
  now written in the window's language: "D1 1N4007 — I32 → E32, 4 delik ara", "Katot —
  bantlı uç — I32 deliğine", "K32 ↔ L32 açık devre olmalı", down to the column headings of
  the CSVs and the progress counter on the page. The panel, the exported files and a saved
  project's outputs agree, `--headless --lang tr` writes it too, and an agent asks for it
  with `language` on `generate_guide`. English is unchanged, word for word. The
  translation lives in the engine (`phrasebook.py`) because the sentences are built from
  the board rather than looked up, and a test builds every board in the repository in both
  languages and searches the Turkish for English left in it. Part names are said the same
  way in the Parts panel and the guide, from one table.

- **Route ▸ Crossings: routing with no wire at all.** The engine could always be told what
  a solder trace does where it meets something it may not cross, and nothing let anybody
  tell it. A short jumper over the crossing stays the default; "one wire for the whole
  connection" and "never use wire" are the other two. The last uses solder traces only,
  whatever connection is preferred, and names each connection a trace cannot make rather
  than laying wire nobody asked for. It is remembered with the other routing choices, and
  an agent asks for the same thing with `crossings` on `autoroute` and `reroute`.

- **File ▸ Open Example.** The examples ship with the application and nothing in the
  window pointed at them. They open as new, untitled boards — the file lives inside the
  application, so saving over it would change the example for everybody — and the empty
  board's hint mentions them when there are any.

- **Wires laid along the grid.** Every wire the router laid was one straight run between
  its two ends, so a routed board was a cat's cradle of diagonals crossing each other, and
  a straight bare wire could pass 0.2 mm from another net's pad. Route ▸ *Lay Wires Along
  the Grid* (on by default) runs them square to the rows and columns of holes with as few
  bends as the board allows, keeps a bare wire off every pin, joint and run of copper, and
  keeps wires from lying on top of one another. On the shipped examples, stripped and
  routed again: no diagonal wire, nothing unrouted, no short, no DRC error, for about a
  fifth more wire. The engine's default stays straight, so every golden route is
  unchanged; `RouterOptions.wire_path` chooses. The MCP server's `autoroute` and `reroute`
  take the same choice as `wires` and default to the grid too, so an agent's board comes
  out like a person's.

- **DRC: `wire-over-joint`.** A bare wire or a bent lead lying across a pin of another net,
  or across the soldered end of an insulated wire, is a short at the bench that neither the
  netlist nor LVS can see, because a wire is joined only at its two ends. The router already
  refused to lay one; a wire drawn by hand, or a part moved under an existing one, now gets
  an error. Six of the fifteen golden fixtures carry one, which the original engine never
  checked, so the rule joins `PYTHON_ONLY_RULES` and is pinned there.

### Changed

- **A netlist is imported into the design, not onto whatever board is open.** Its parts
  used to land on the board after a question, beside what they connect to — skipping the
  choice of board and leaving a first-pass placement nobody would keep. They now arrive in
  the design with their values and pin names, the sheet comes forward, and Choose a Board
  and Place on the Board take them from there.

- **Add a Part offers the catalog first**, from the Parts panel's own tree: typing 555
  finds the NE555 and gives it its value, its pin names and U as its letter, where it used
  to list sixty-one packages with a crystal first and Y1 in the reference box. A value that
  names a catalog part in the chosen package brings its pinout too.

- **The board's tools are on the toolbar only while the board is in front.** With the
  sheet in front the bar offered solder-trace and jumper tools, and a Rotate and a Mirror
  that acted on the board's selection beside the sheet's own.

- **A net is classed by its name** until somebody picks a class: GND typed in New Net, a
  pin labelled GND, or N3 renamed GND is a ground net and drawn as ground symbols, where it
  used to be a signal wired to every part.

- **References on the board sit over their part, on a plate**, instead of at the corner of
  the courtyard across the next row's pads -- and over every part, so a crowded board no
  longer prints "X12" as "X1" with the next part across the rest.

- **The schematic keeps its lanes out of the text.** Every row has room above for its
  references and below for its values, so no trunk runs through "NE555" or "10nF"; net
  names are placed clear of each other and of the parts' text; every power glyph says which
  supply it is; and the panel draws text at the size the layout left room for, re-fitting
  the sheet as the panel finds its size until somebody zooms (it used to fit once, while
  the panel was still small, and stay there).

- **What just happened is said in the window's language.** A command describes itself in
  English -- that sentence is the undo label, the journal line and what an agent reads -- so
  a Turkish window's status bar said "Add J1 PWR to the schematic" and its Edit menu "Geri
  Al Place and arrange 8 part(s)". Every sentence the commands, the planners and the
  window's own labels produce is now recognised where it is shown and said in Turkish
  ("Şemaya J1 PWR ekle", "7/7 nette 14 bağlantı yönlendirildi"), a conductor in the guide's
  own words. A test runs a session of nearly every command and fails on any sentence that
  comes back untranslated.

- **Qt's own buttons speak the window's language**: OK, Cancel, Close, Yes and No are
  Tamam, İptal, Kapat, Evet and Hayır in Turkish.

- **The example boards are routed the way Ctrl+R routes, and the README shows the
  application as it is.** `tools/build_examples.py` routed with the engine's default, which
  lays each wire as one straight run because that is what every golden route records — so
  the first boards a stranger opened from File ▸ Open Example were the cat's cradle of
  diagonal wire the window itself stopped producing when wires were laid along the grid.
  All six are rebuilt with the window's settings and the current router: no diagonal wire,
  every net closed, no DRC error, LVS clean. Three carry one R5' warning each, a trace laid
  beside another net's pin, which the guide turns into a check. The README's pictures and
  the assembly animation are regenerated from them, so they show wires along the grid and
  solder drawn as solder.

- **The potentiometer and the relay look like the parts in the bag** in 3D. Neither has a
  borrowed model, and the generated bodies were a blue disc with a peg on it and a plain
  box. The potentiometer now has its steel cover crimped over the housing, a threaded
  bushing and a knurled shaft with a screwdriver slot; the relay a case with rounded
  corners standing on its feet. Both carry their value in print, as the real ones do —
  across the relay's top, stamped into the potentiometer's cover.

- **Solder and wire look like solder and wire in 3D.** A run of solder was a round grey
  tube with bulges, a wire's end a ball on its pad, an insulated wire a coloured pipe with a
  mitre at every corner, and the leads came out of bare rings as if nothing had been
  soldered. A run is now a low bright ridge swelling into a dome on each pad; every lead on
  the solder side and both ends of every wire sit in a cone of solder, with the trimmed
  lead standing proud of it; an insulated wire is stripped at each end over its tinned
  core; and wire is bent round its corners and down into its holes.

- **Solder traces go straight instead of in staircases.** Nothing in the search priced a
  bend, so a trace that stepped one hole across and one hole down, over and over, cost
  exactly what an L of the same length did — 77 one-hole steps in the solder-first routing
  of the examples. In the Solder and Lead-bend styles a bend now costs a hole's worth, and
  a hop over an obstacle 16 rather than 10, so straightening does not simply buy jumpers.
  Over the examples and the NE555, solder style: bends 273 → 186, trace length 1306 → 1335
  holes, jumpers 46 → 49, nothing left unrouted; lead-bend: bends 238 → 142, length 1127 →
  1024 holes, jumpers 46 → 41. Lead-bend also puts solder before wire as it always said it
  did, where it had left the two to the cost table. Balanced routing, and every golden
  route, are unchanged.

- **Solder-first routing lays far fewer jumpers.** The planner routed ground and power
  first, and for a builder committed to solder that rail is a wall: a trace cannot cross a
  trace, so every signal beyond it hopped over with a piece of wire. A builder who chose
  the Solder or Lead-bend style — or allows no wire at all — is now also given the plans
  two other net orders produce, and the one cheapest to build wins. Over the examples and
  fixtures, 60 jumpers become 51 (NE555 4 → 1, lpb1-booster 5 → 2), and with no wire
  allowed 34 connections left for the builder become 27. No board comes out worse;
  Balanced and Wire routing, and auto-place, are exactly as they were.

- **Every export asks where it goes.** The build guide, the schematic, the 1:1 PDF and
  the 3D snapshot wrote fixed names beside the board — or into whatever folder the
  application started in, for a board never saved — and replaced what was there without
  a word, behind menu items whose "…" promised a question. Each now opens the save
  dialog beside the board with the name it used to write, so accepting it does what the
  menu always did; its companion files go beside the one chosen, and a board with no
  file yet starts where the last export went.

- **The findings panel says what is wrong in words.** A rule's row read
  "component-body-overlap (error)"; it reads "Parts overlap (error)" now — translated —
  with the rule's id in the tooltip and still matched by the filter, and LVS's kinds
  likewise. A test reads every rule id out of `drc.py` so a new one cannot appear untitled.
  The DRC, LVS and to-route counts on the status bar open the panel that explains them,
  and the DRC count no longer carries its run time, which is in its tooltip.

- **Routing takes a third less time, and auto-place two fifths less**, with every route
  and placement exactly what it was. The trace searches' open list is a heap that pops exactly
  the node the original's linear scan did (lowest f, then earliest pushed); a document's
  physical nets are remembered for the last one asked about; the autorouter asks for the
  ratsnest of the one net it is routing instead of the whole board's, after every
  connection it lays; and whether a trace may pass a hole is worked out once per route.
  The placer no longer scores the pairs of parts nowhere near each other, whose every term
  is exactly zero — three million evaluations per placement of a large board. Measured on
  one machine against the code before the first of these changes: `atmega328-relay` autoroute
  1.75 → 1.16 s and auto-place 16.4 → 9.4 s, `nano-relay` 0.63 → 0.40 s and 6.1 → 3.8 s.

- **The Turkish interface has one word for routing.** "Route" and "Trace" were both
  "Yol" — a menu and a drawing tool named alike — the Autoroute button read "Oto-yol"
  (a motorway), and the rest said "route et" half in English. Routing is now
  "yönlendirmek" and a trace a "lehim yolu" throughout, and the Turkish menu bar has a
  letter each: three menus shared Alt+Y and two shared Alt+Z. `tests/test_i18n.py` holds
  both.

### Fixed

- **A reopened board no longer refuses its next part.** Ids were counted back out of a
  loaded document for components, copper, cuts and nets only: a board saved with a part in
  its design refused the next Add a Part as a duplicate of "part-1", and every new board --
  which opens with its corner holes -- refused its first extra mounting hole. Every kind of
  generated id is counted now.

- **The build guide panel said where twice and showed neither.** Each step read "R1 240 —
  J21 → J18, 3 holes apart" beside a Where column saying "J21 → J18, 3 holes apart" again,
  and in a dock a few hundred pixels wide what was left of it was "R1…" and a phase called
  "1. Lowes…". A step is now one line — the part or the connection first, its holes once —
  with phase headings in full, and the panel, its summary and the 3D caption speak the
  window's language: "GND · çıplak tel — C14 → B10" under "6. Lehim yüzü".

- **The Parts panel named its packages by their ids.** Below "Transistors" and "Diodes"
  came "axial cylinder", "box film" and "to92", in both languages and in alphabetical order
  of the id, and every part under them was named in English in a Turkish window. The
  groups are named as the catalog's are — "Axial resistors and diodes", "Film capacitors"
  — in the order parts go on a board, and a part's name is shown in the window's language
  wherever the window shows one: "Direnç (eksenel, 3 delik açıklık)". The engine's names
  do not change (they are in the footprint golden); the panel recognises the engine's
  phrasings, and a test fails on a library part named in words it does not recognise.
  The filter finds a part by either name.

- **`--headless --lang tr board.perf` looked for a board called "tr".** The window's
  command line was fixed for exactly this once, and the headless run kept its own copy of
  the old rule — every argument not starting with `--` — so the language's value became
  the document. It reads the command line the way the window does now.

- **The build guide counted a wire's corners as pads.** A wire laid along the grid keeps its
  bends in its path, and the step card called each one a pad — "bare wire · 25.4 mm · 4
  pads" for a wire soldered at two ends, which reads as two more joints to make on a wire
  that would short whatever it lay across there. A wire now has two pads however often it
  turns, and its corners are listed as its Path, which is what they are.

- **A ground symbol could be drawn inside a power symbol on the schematic.** Where a
  ground rail from the row above and a power rail from the row below met at one point of a
  channel, the lane above went to whichever net's id sorted first — ground, usually — and
  the two glyphs, pointing at each other a lane apart and a column across, drew their bars
  into each other: stacked lines that read as a battery. It happened on five sheets,
  `nano-relay` among them. Power takes the upper lane now, so both point away, and a test
  holds every glyph on every sheet clear of every other.

- **A window a little too narrow for the toolbar lost every word on it.** The toolbar
  needs 1536 px with its words in English and 1624 in Turkish, and the rule was all the
  words or none — so on a 1920 screen at 125 % a Turkish window dropped them all to be 90
  px short, and Trace, Spine, Bare and Insulated, which are one drawing differing only in
  what runs between the pads, became four identical pictures. The words now go one button
  at a time, the pictures everybody reads first (save, undo, delete), the views next to
  last and the conductor tools last of all: at 1536 px only six buttons lose theirs, and
  at 1280 px the four conductor tools still have their names.

- **Ten explanations were English in the Turkish window.** The Draw menu's five tools and
  the five routing styles explain themselves on hover, and the tables they came from
  handed the text over as a variable, which the catalogue's check reads past. They are
  translated, and a new test builds the window in both languages and compares every menu
  tooltip somebody wrote, however it was built.

- **A part dragged onto the board had no shadow where it would land.** Dragging from the
  Parts panel or the sheet showed only the list's icon, at a fixed size and centred on the
  pointer, while the drop puts the part's first pin in the hole under the pointer — so the
  picture was neither where the part landed nor its size. The board now draws the part at
  its real size and way round, in the holes it will take and red where it cannot go, and
  the picture travels beside the pointer instead of over it.

- **Pressing Autoroute or Auto-place a second time did nothing.** Autoroute on a finished
  board said there was nothing to route, so changing the connection style or the crossings
  and pressing it again changed nothing; it now plans the board's routing again with the
  settings as they are — asking first, because it rips copper up — and says so when that
  comes out exactly as it is. Auto-place searched from the same seed every time and found
  the same answer; every press now searches from a new one, the seed is still shown with
  the result, and an unchanged result stays on the status line instead of timing out.

- **Moving a part on the schematic took every wire off the sheet.** The first move fixes
  the sheet's layout so nothing else jumps, and a fixed sheet draws only the wires
  somebody drew — none — so every connection turned into a net label and read as cut,
  though the circuit was untouched. The layout's wires now come along as drawn wires in the
  same undo step, line for line with their dots, and a moved symbol drags the ends of its
  wires with it. A drawn net is named once over its longest run, as the laid-out sheet
  names it.

- **The schematic panel drew every label in the opposite corner.** The drawing says
  which end of a label's text is at its point, and the SVG export reads it that way;
  the panel handed the same words to a text helper that aligns inside a box centred on
  the point, where they mean the reverse. So net names sat left of and below their
  point — across the wires the layout had kept clear of them, and off the sheet's left
  edge ("XTAL1" read "TAL1") — references hung under their symbols, values stood over
  them and pin numbers were on the wrong side of their leads. The panel and the export
  now put every label in the same place.

- **A net name with no room above its wire went back to where the wire branches.** When
  no step along a run cleared the band above it, the name returned to the run's left-hand
  end — where the branches drop to the pins — with a wire through it. It now tries the
  band below the run, taken only with a clearance's worth of nothing under the text as
  well (so it cannot read as another run's name, or sit underlined on a rail glyph), and
  failing that stays above where the fewest wires cross it. On `nano-relay` BASE and
  LED_ON come clear; nothing else on the shipped boards moves.

- **The HC-49 crystal's footprint was a third of its length.** It had the can as
  4.65 × 3.5 mm — its thickness along the leads and a height across them — where an
  HC-49/U is 11.05 × 4.65 mm on the board, so on `atmega328-relay` the crystal stood on
  one of U1's pins and DRC said nothing (the 3D view, drawing the real part, showed it).
  The footprint is the real size now, recorded as a divergence from the original engine's
  golden with a test of its geometry, and the example's crystal moved two holes clear
  with its four connections re-routed.

- **A 9 mm resistor (`r-axial-6`) was drawn with a 6.3 mm body in 3D**, while KiCad's 9 mm
  model at its own pitch sat unused. It has that model now; `r-axial-5` keeps the 9 mm one
  because KiCad draws nothing shorter at 12.70 mm, and a test holds every axial model's
  barrel to its footprint's length, that one exception named.

- **An electrolytic's minus stripe was shaded as dull khaki metal in 3D**, because the
  model converter took its colour for the can's aluminium top. It is print on the sleeve
  now, in the colour the 2D view draws it; the minus signs KiCad prints down it keep
  theirs. A polarised borrowed part's mark is its biggest printed piece — a diode's band,
  a can's stripe — so the rule that fixed the diode's double band covers both.

- **Bare metal clipped to a flat white slab in 3D** — a crystal can, a TO-220's tab —
  seen from the side. The render now ends in an exponential tone curve, exposed so the
  board's overall colour does not move; an HC-49 close-up went from 17 861 clipped
  pixels to none.

- **The window did not fit a laptop screen.** The status bar's labels each insisted on
  their full width, which made the window's minimum wider than 1280 px; the toolbar with
  its words is wider still, so the view switches went behind the overflow arrow; and the
  Parts and Nets panels came up about 170 px wide, with no room for a net's name. The
  labels may now clip, the toolbar drops its words when they do not fit (every button
  keeps its name in its tooltip), and the side panels keep 240 px.

- **About thirty messages stayed English in the Turkish interface.** They were built as
  f-strings, which the catalogue scan never reads — "Cannot place there", "Nothing to
  route", the unrouted-connections report, the auto-place confirmation, the export
  errors, the About box. They are translated now, the auto-place confirmation says what
  was done rather than "router cost 812 (seed 0)", and `tests/test_i18n.py` reads every
  argument that reaches the status bar or a message box for English no `t()` touches.

- **Selecting a net lit its ratsnest and nothing else.** On a finished board there is
  no ratsnest left, so choosing GND in the Nets panel changed nothing anybody could see.
  The net's copper now glows in the ratsnest's highlight colour, on either face, judged by
  what the copper actually joins — a wire drawn by hand carries no net, and it lights up
  if it lands on the net's pins.

- **Exporting the build guide or saving a project froze the window.** The 3D picture for
  every step was drawn behind a wait cursor, on the belief that it took under a second;
  `atmega328-relay`'s 83 steps take about forty, and Windows calls a window that has not
  answered for five "Not Responding". A dialog now counts the pictures as they are drawn,
  and *Skip the Pictures* writes the guide without them — never with only some.
  Exporting the schematic, which takes seconds, shows a wait cursor instead of nothing,
  and the 3D panel redraws after the last edit of a burst rather than after every one
  (a third of a second each on `atmega328-relay`, so a held arrow key lagged behind).

- **Pressing Board on the toolbar closed the board.** The Board, Schematic and 3D buttons,
  and Ctrl+1–4, were the panels' own open/close switches, lit while a panel was open
  rather than in front. The board and the sheet start stacked in one tab group, so both
  were lit, and pressing Board to get to the board put it away. They now bring their view
  forward and never close it; opening and closing a view is View ▸ Panels, where a check
  mark says which are open.

- **Copper on the far face was hard to follow in 2D.** On the component side -- the side
  the editor opens on, and so most of the copper on most boards -- a run was drawn only as
  thin hatch strokes over a busy grid of pads, and zoomed out it thinned to nothing. A faint
  solid band now goes under the hatch, so the run reads as one length of copper while the
  hatch still says "on the other side".

- **The router could short two nets through a wire's soldered end.** An insulated wire is
  soldered down at both ends, but it does not block the copper plane, so nothing marked
  those holes as taken. Where two insulated hops met on an empty pad, the next net's solder
  trace ran straight through it: routing `atmega328-relay` solder-first tied +5V to XTAL1 at
  L19. LVS reported the short and DRC did not. The router now treats every wire end like a
  pin — a trace may not run through one and a bare wire or a bent lead may not lie across
  one — and no golden route moves. The random-netlist property test, which only ever asked
  the default style (the one that never hops), now runs all four.

- **The 3D view cut the board off.** The camera fitted a bounding sphere, zoomed in by a
  fixed 1.35 and then tilted, in a window it had not been given yet, so every portrait board
  lost its near edge off the bottom of the frame and its far edge off the top when flipped
  (`atmega328-relay`'s corners landed at y −87…914 in a 950 px picture). It now fits what is
  drawn, after the tilt, to nine tenths of the window's own shape: the panel on its first
  real resize, the offscreen render and the guide's step images once their window has a
  size.

- **An LED's flat stood on its anode in 3D.** KiCad numbers the cathode pin 1 and puts the
  flange's flat on it; this application numbers the anode pin 1. The three LED meshes are
  now converted turned end for end (`tools/import_kicad_models.py`, re-run against KiCad
  10), and `tests/test_model_leads.py` measures which side the flat is on.

- **Diodes had two cathode bands in 3D**: the borrowed mesh's own, and one more printed at
  the very end of the barrel. The mesh's band is kept, where the real part has it, and
  painted in the colour the 2D view draws it.

- **The underside legend labelled the wrong columns in 3D.** It was reflected about the
  hole span on top of the camera turning the board over, so it was mirrored twice: column A
  carried "AH". Each glyph is now reflected about its own centre and stays under the hole
  it names — and a one-edge legend stays on the same physical edge as in the 2D view.

- **Pin headers had nothing on the solder side in 3D.** The borrowed pin is cut at the
  board surface like every model, and the part of it that goes through the board was the
  one thing a header did not get.

- **R did nothing while the schematic panel was open and a part was selected on the
  board.** The board's Rotate and the sheet's Turn were both shortcuts on R, and Qt answers
  two live shortcuts on one key by firing neither. R now belongs to the board window-wide,
  and the sheet takes it back while it has the keyboard — R and Shift+R turn its selected
  symbols either way.

- **A board opened after a blank launch came up as its schematic.** The blank launch puts
  the sheet in front, the session remembered it, and nothing put the board back. A board
  with parts on it now opens on the board; a design with nothing placed opens on the sheet.

- **Auto-place said "~-64 mm less connection length"** when the estimate had grown. The
  winner is chosen on what the board costs to build, not on straight-line length, so the
  estimate can rise; it is now worded by its sign.

- **Re-route asked with Yes under Enter**, and it is the one question that rips up
  copper. It goes through the same box as every other destructive question now — Cancel
  under Enter, the verb on the button — and its text is translated.

- **The empty board's hint gave the Parts panel's key for the Schematic** (Ctrl+5, not
  Ctrl+2), and a test now holds the hint to the action's real shortcut.

- **A header's pin marks had an invisible outline in 2D**: `"#00000060"` is read by Qt as
  `#AARRGGBB`, a fully transparent blue. A test now refuses an eight-digit colour string
  anywhere in the interface.

- **The Undo button grew with the command it named** — "Undo Autoroute 7 nets (14
  connections)" — and pushed every button after it along the toolbar. The button keeps
  its one word; the menu and the tooltip still name the command.

- **Borrowed parts were shaded in flat facets** — an LED's dome, a can's side — because the
  meshes carry no normals. They are computed once per mesh when it is read, with a feature
  angle that keeps real edges sharp.

## [0.13.0] - 2026-09-26

### Added

- **An example that is a real part list: `examples/nano-relay`.** An Arduino Nano switching
  a 12 V relay through a BC547, fed by a 7805, with a push button and an LED -- imported
  from its KiCad netlist exactly as *File ▸ Import KiCad Netlist* does, with no footprint
  named for it: the catalog's parts by their values, the rest by their KiCad footprints, the
  Nano's and the LED's pins renumbered by name. It is on the README's new *Real parts*
  pictures, and `tools/build_examples.py` builds it through the importer, so it is the
  end-to-end check of that path too. The other examples were rebuilt with this release's
  placer; `tools/screenshots.py` now takes its pictures with a settings store of its own
  rather than the user's, which it used to rearrange.

- **A T on the sheet.** A drawn wire went from a pin to a pin and nowhere else, so a net
  reaching four pins was three wires from pin to pin -- nothing like the one run with
  branches off it that a person draws. The wire tool now takes a drawn wire as either click:
  a pin and then a wire, or a wire and then a pin, and the pin branches off it in a T, with
  a dot where it lands and its last run across the wire rather than along it. A T can land
  on a T. The circuit is still `doc.nets`: a T joins its pin to the net of the wire it lands
  on, exactly as a wire to one of that wire's pins would. It is stored as the wire it is
  plus the far end of the wire it lands on (`SheetWire.tap`, written only when set, so
  every sheet drawn before is byte for byte what it was), and where it lands is laid back
  onto that wire each time the sheet is drawn -- a symbol drags only the end runs of its
  wires, so a T in the middle of one stays where it was put. Rubbing a wire out takes the
  T's off it with it, in one undo step; a T whose wire is no longer drawn (its net lost an
  end) goes to its pin instead.

- **A KiCad netlist's parts arrive as what they are.** The importer kept the nets and threw
  away everything else a netlist says about a component, and guessed each part from its
  reference letter and pin count: a 7805 in a TO-220 ("U1", three pins) became a DIP-8,
  every electrolytic a disc capacitor, and every part came with no value. Now
  `parsers.kicad_parts` reads, in order: the value against the catalog ("BC547B", "L7805CV",
  "NE555P" -- with the part's pin names and symbol, when the KiCad footprint is the same
  package); the KiCad footprint name, which KiCad writes as the package's measurements
  (resistors and diodes by span and body, electrolytics and discs by can and lead spacing,
  DIPs, headers, IDC, Phoenix and bornier terminals, LEDs, TO-92, TO-220, HC-49); and only
  then the old guess. A surface-mount footprint, a relay, a push button and a module are
  not mapped and say why. The parts are placed beside what they connect to
  (`placer.arrange`) rather than in a grid in reference order, with their values, as one
  undo step. Over MCP, `import_netlist` returns `suggested_parts` and `notes`, and
  `place_missing=true` places them.
- **Which leg is which, from the schematic's pin names.** A netlist's pin numbers are the
  symbol's, and they are not always the part's: KiCad's LED is pin 1 = cathode where this
  library's is pin 1 = anode, and a generic `Q_NPN_EBC` given "BC547" as its value is pin 1 =
  emitter where a BC547's pin 1 is its collector. Taken at its numbers, either netlist wires
  a board for a part that does not exist, and no check can see it, because the netlist is
  what every check is measured against. The netlist now carries each pin's name
  (`pinfunction`, which the parser used to drop); where every named pin matches exactly one
  pin of the real part, the import renumbers it to the part's own numbers and says so, and
  a transistor or diode whose names cannot be settled is reported instead. An LED with no
  names in the netlist is read by KiCad's own numbering of its footprint. A module comes
  through the same way: KiCad numbers an Arduino Nano, a Pico or a D1 mini down one side
  and up the other, the catalog's are numbered across their rows, and every pin is found by
  its name -- KiCad's overbar markup off (`~{RESET}` is RESET), a Pico's `GPIO26_ADC0` read
  as its silkscreen's GP26, and a name on several pins (two GNDs) matched in order when
  every one of them is in the same net, and never otherwise. A part that has no
  catalog entry but three or more named pins -- a 2N5088, an IC -- gets the schematic's
  names printed beside its pins.

- **Labels written on the board.** A perfboard has no silkscreen; what a builder writes on
  one with a marker -- "MOTOR 24V" beside the terminal that takes it, "CAN ->" where the
  chain goes -- is now part of the board: *Edit ▸ Add Label…*, or *Add Label Here…* on a
  right-click, dragged into place, double-clicked to change, Delete to remove. A label is
  on the top or the solder side, turns by 90°, is printed on the 1:1 sheet and in the
  guide's pictures, and in 3D is drawn by Qt so a Turkish "ALT YÜZ" or an arrow comes out
  whole (VTK's vector text knows ASCII only). Stored as `boardNotes`, addressed like a
  mounting hole -- a hole and millimetres off it -- and omitted when there are none, so no
  existing board changes by a byte. Nothing derives anything from a label: DRC, LVS and
  the router ignore it. *View ▸ Show Labels on the Board* hides them; over MCP,
  `add_board_label` (the 53rd tool) and `remove_board_feature`. A label stays on the board:
  a drag stops at its edge, and one whose offset would carry it past the substrate -- on
  adding, editing, or narrowing the border under it -- is refused (`off-board`,
  `would-strand-label`).

- **A push button as made: `sw-tactile-6x6` and `sw-tactile-12x12`.** A 6 x 6 mm button's
  legs stand 6.5 x 4.5 mm apart -- three holes by two on a perfboard, across the gutter on a
  breadboard -- and the registry's `sw-tactile` is two holes by one, which no such button
  is. Which legs are which matters more: the pair straight across is one strip of metal,
  the pair down one side is what pressing it joins, and `sw-tactile` calls the pair its
  pins 1 and 2 stand on one node -- so a KiCad switch guessed onto it was a button pressed
  for ever. The new ones are numbered as KiCad's `SW_PUSH` footprints are (pins 1 and 2 the
  switched pair, 3 and 4 joined inside to them, named A B A B), have KiCad's models on
  their holes, are in the catalog under *Switches*, and are what a netlist's `SW_PUSH_6mm`
  and `SW_PUSH-12mm`, and a guessed `SW`, now become. `sw-tactile` is unchanged, for the
  boards that have it.
- **Real parts by name: the catalog.** The library is sixty-one packages, and a package is
  not a part -- a TO-92 is a BC547 or a 2N7000 or a 78L05, and which leg is the base is the
  fact the board depends on. `perfboard_studio.catalog` lists 60 parts a perfboard is
  actually built from -- bipolar and MOSFET transistors, regulators and references, diodes
  and zeners, a PTC, sensors, DIP ICs, push buttons and five dev boards -- each with its
  package, what its datasheet calls every lead, its symbol, its value and its reference
  letter, and
  `source` saying whose datasheet that is. They head the Parts panel, grouped by kind and
  found by what they are ("p-channel", "esp32"); picking one places it with all of that
  filled in, dragged or clicked, on the board or the sheet. Nothing in the document refers
  back: what lands is an ordinary part, so a board opens the same anywhere. Over MCP,
  `list_catalog` lists them and `place_component` / `add_part` take `part="bc547"`. In
  Turkish, what each part is and what to check on it are in Turkish, and the filter finds
  a part in either language ("regülatör" or "regulator"); the datasheet citations stay as
  written.
- **A module on header pins: `mod-<cols>x<rows>-p<c>-r<r>-<W>x<D>x<T>-s<seat>[-o<X>x<Y>]`.**
  A devkit or a breakout is a board of its own standing on its pins, and `box-` described
  it as a solid block from the board up. The new `module-board` archetype knows its pins,
  its own board, how high that sits -- 8.5 mm in a female header, 2.5 mm soldered on its
  own pins -- and the height of what is on it. 3D draws the board on its header strips
  with its pins through it; the guide says to solder the headers and plug the module in
  last. The catalog's ESP32-DevKitC V4 is measured from Espressif's own DXF; the
  ESP32-C3-DevKitM-1, Arduino Nano, Raspberry Pi Pico and WEMOS D1 mini from KiCad's
  footprints. *Custom Part…* has a module family that takes the pin names too.
- **Pin names on the board, and a switch for them.** A part's pin names are printed beside
  its pins in 2D and 3D: on a module's own board as its silkscreen is, and on this board
  just outside anything else -- a DIP's down either side, a terminal's behind it rather
  than across its mouth -- on a dark tag, since white ink across white pad rings cannot
  be read. Only names a part declares are printed off a module. *View ▸ Show Pin Names*
  turns them off for a crowded board being placed or routed.
  The names are laid out for the whole board, not part by part: on the first real board two
  terminals stood side by side and each one's names ran under the other's body. A name now
  stops at whatever is in its way -- a body, a terminal's mouth, a screw head, a label, the
  board's edge, another name. A part with its pins in one row prints them on its other side
  when that is clear; a name short of room is narrowed, down to 60 % of its width; one with
  none is left off, and the part's tooltip lists it. Both views ask
  `bodies.lay_out_pin_names`, so they print and leave off the same names, and 3D draws each
  one with Qt, as it does a board label, so "GİRİŞ" keeps its dots.

- **A screw terminal whose wires go in from above: `screw-terminal-<n>-v`.** The pluggable
  block on a vertical (180°) header — what is sold as a "dik klemens" — pinned exactly like
  `screw-terminal-<n>`, so one swaps for the other without moving a pin. It has no side
  mouth, so `terminal-entry-blocked` and `terminal-entry-faces-in` say nothing about it and
  the placer does not pull it to an edge: it is the right part for the middle of a board,
  where the first real board had a side-entry terminal facing its neighbour. The header is
  measured from KiCad's Phoenix MSTBVA 2,5/N-G-5,08 model (N × 5.08 + 2.0 mm long, 8.6 mm
  deep, 12 mm tall); the plug is not in KiCad's library, so the mated 12 × 22 mm is an
  estimate and says so. Offered in *Custom Part…*; the guide says the wires come from above.

- **Screw terminals of every length are drawn as the real part.** Only the 2- and 3-way
  blocks had a KiCad model; a 4-way or a 6-way — generated ids no single model could be
  named for — was a flat box with its openings and screws painted on, and on the first
  real board it looked it. A Phoenix MKDS-1,5 block turns out to be a repetition, like a
  header: an end plate with the first way, identical middle ways, a last way. Three slices
  of the 3-way model, placed one at a pin, match KiCad's own 2- to 16-way models colour by
  colour — 38 KB for every length, where the thirteen models would have been 1.5 MB. A
  build without them draws the generated block exactly as before.

- **A board has a name now, and it is not "untitled".** Nothing in the application could
  set the document's name: every board the window or the MCP server created was called
  "untitled" for good, and that is the title every build guide, exported schematic and
  project folder went out with. A board nobody has named takes its file's name the first
  time it is saved; *File ▸ Rename Board…* names it anything else; `new_document` and
  `save_document` on the MCP server take a `name`. The rename is a command
  (`document.rename`), so it undoes like any other edit — and a name somebody chose is
  never overwritten by the first-save rule.

- **A custom part's body can sit off its pins.** `box-6x1-p1-r1-16x14.5x7-o0x6` is a
  16 x 14.5 mm breakout whose six pins run along one edge: its body is 6 mm down the rows
  from the pins' centre. Until now `box-` centred every body on its pins, so a module with
  its header on one edge could only be described as reaching as far past the header on the
  side it does not use as on the side it does — a CAN transceiver board on the first real
  board laid out with this tool had to be written as 16 x 29 mm to be safe. The offset is
  signed, moves the body and the courtyard, turns with the part, and is what DRC, the placer
  and both views measure. Zero is not written, so every existing id names the same part and
  no fixture moves. The custom-part dialog has two fields for it.

- **IDC box headers: `idc-2x3` to `idc-2x32`.** A 2xN header in a shroud, numbered exactly
  as `hdr-2xN` is — a straight ribbon cable with both ends keyed joins pin N to pin N --
  with the key slot in the long wall beside the pin-1 row, drawn in 2D and cut in 3D, because
  the slot is what the cable's red stripe is lined up against. Wurth WR-BHD 61201621621's
  outline: the pin span plus 10.2 mm long, 9.0 mm wide, 9.1 mm tall, a 4.5 mm slot. The
  guide says where the key goes; the placer wants it at an edge like any connector. It is a
  new body archetype, `box-header`, and a generated id rather than a library part, so the
  61-part registry and its golden are untouched.

- **A part can say what it is and what it calls its leads.** Two optional fields on every
  part, placed or not: `pinNames` (pin number to the datasheet's name for it) and `symbol`
  (`npn`, `pnp`, `nmos`, `pmos`, `zener`, `fuse`). They are set in the part's properties —
  a symbol list and a table with a row per footprint pin — and by `add_part`,
  `update_part` and `place_component` on the MCP server. What they change:

  - **The schematic draws the real symbol.** A TO-220 declared `pmos` with its leads named
    G, D and S is a P-channel MOSFET with its source on top; a TO-92 declared `npn` with
    B, C and E is a transistor; a DO-35 declared `zener` has the bent bar; a disc declared
    `fuse` is a fuse and not a ceramic capacitor. The package numbers are printed on the
    leads, because the symbol says G and the board says pin 1.
  - **A module's box reads like its datasheet.** A named pin prints its name inside the
    body and its number on the lead outside, and the box widens to fit the longest name —
    an ESP32 devkit's 38 pins read `3V3`, `EN`, `IO21` instead of 1 to 38.
  - **The guide orients a three-legged part leg by leg** — "G (gate) in P1; D (drain) in
    Q1; S (source) in R1" instead of "check the package outline against the board" — and
    its probes name the pin: "Probe J1 pin 1 (24V-L) and R3 pin 1."

  **The registry's refusal stands; only the claim has moved.** A TO-92 is still a box
  until somebody says otherwise, because BC547 and 2N3904 share the outline and disagree
  about the base. The pinout is a fact about the PART, and the part is now somewhere it
  can be written down by the one person who knows it. A declaration is also not taken on
  trust: a transistor is drawn only when exactly its three leads are named B/C/E or
  G/D/S, and a zener only when something says which lead is the cathode. Otherwise the
  part is drawn as its package draws it, and the sheet's notes say why.

  Both fields are omitted from the file when empty, so every existing board and all
  fifteen golden fixtures serialize to exactly the bytes they did, and
  `DOCUMENT_FORMAT_VERSION` has still never moved. Copy and paste carry them.

- **DRC says when a part's body hangs past the edge of the board**
  (`component-overhangs-edge`, a warning). `component-off-board` only ever asked about PIN
  holes, so a TO-220 on row 1 — all three pins in holes, the body standing a millimetre past
  the substrate — was clean, and the placer had put one exactly there on the first real
  board laid out with this tool and called the placement legal. The rule measures the real
  BODY, not the courtyard: the courtyard is padded by half a pitch, and by that measure
  every resistor on the outermost row reaches a full millimetre over the edge. It measures
  against the substrate, printed border included, not the hole grid. A quarter of a
  millimetre is tolerated, because laid on the edge row a DO-41 reaches 0.08 mm past the
  board and a 3 mm LED 0.23 mm; the parts that genuinely hang over clear it by a margin, a
  TO-92 by 0.58 mm and a TO-220 by 1.03. A warning rather than an error, because a part can
  be meant to overhang — a TO-220 reaching a heatsink off the edge is a real layout.

  **The placer prices the same predicate**, so Optimize Placement no longer leaves a body
  over the edge that DRC then names, and says `n part(s) brought back over the board` when
  it clears one. Both read one body (`footprints.body_extent`, which the 2D and 3D views now
  draw from too), one set of edges (`geometry.substrate_edges_mm`) and one verdict
  (`geometry.hangs_over_edge`); a test sweeps all 61 footprints at every rotation, mirrored
  and not, against all four edges and holds the two to the same count. A placement with a
  part over the edge is still `legal` — that word means "breaks no DRC error", and this is a
  warning — but it costs more than any wire a part could save by standing there.

  The rule found one on a shipped example: `lpb1-booster`'s C3, a 6.3 mm electrolytic on
  column A, stands 1.2 mm past the left edge.

- **A wire on a net that declares a current is measured now.** DRC's `current-capacity`
  rule used to look at solder traces only, so a 14 A motor rail carried by a length of
  AWG 24 was a clean board. PLAN.md §5.2 rule 6 always said "the wire's cross-section or
  the solder trace's"; the wire half is here, under the same rule id. A gauge is allowed
  10 A/mm² of copper — the top of the range DRC already quoted for hookup wire in free air,
  and below every figure of the usual chassis-wiring table — and the finding names the
  gauge that would do.

- **`wire-too-thick-for-hole`**, a new warning: a wire whose copper is wider than the
  board's holes. AWG 18 is 1.02 mm and most perfboard is drilled 1.0 mm, so the heavy wire
  a heavy current asks for is exactly the one that will not go through the board. The step
  in the build guide says the same thing where the builder has the wire in hand, and says
  to lap-solder it onto the pad instead.

- **The autorouter writes the gauge onto the wires it lays for a net that declares a
  current**, so the file says what was planned — and when that net is later declared to
  carry more, `current-capacity` notices the wire has been outgrown. A net that declares
  nothing is routed exactly as before, with no gauge stored.

  One module, `wiregauge.py`, answers what a gauge is, what it carries and which one to
  cut, and DRC, the router and the build guide all ask it — so the cut list cannot name a
  wire the design-rule check would reject.

- **A screw terminal knows which way its wires go in.** It takes them through one long
  face, and it used to be a box centred on its pins: a terminal with its mouth pressed
  against a capacitor looked exactly like one that could be wired. The face is MEASURED
  from the KiCad Phoenix MKDS mesh the terminals are drawn with — the openings sit on its
  -y face, which is this frame's +y — and every consumer reads it from one place
  (`footprints.wire_entry`, `footprints.entry_corridor`):

  - **`terminal-entry-blocked`**, a new warning: another part's body stands within 8 mm of
    the mouth, across the terminal's width. One finding per terminal, naming every part in
    the way. A mouth facing into the board over clear space in the MIDDLE of a board is
    deliberately not reported — a cable can cross a board, and nothing here knows where it
    goes.
  - **`terminal-entry-faces-in`**, a new warning: a terminal standing ON an edge — its body
    within two holes of it — with its mouth facing away from that edge. A terminal goes to
    an edge because its wires come from outside; facing in from there, every one of them
    doubles back over the board. On the first real board four terminals of six stood on an
    edge facing in, over clear board, and nothing said so. Two holes and not one because one
    of those four sat a hole and 0.3 mm in. A terminal in a corner may face either edge.
  - **The placer** prices exactly those (terminal, obstacle) pairs, and — as a preference no
    rule holds — how much board lies between each mouth and the edge it faces, which is
    what turns a terminal round. The arrangement puts each terminal's mouth out of the edge
    it is placed on.
  - **Choosing between anneals, what DRC warns cannot be built now outranks what it costs
    to route**, for bodies over the edge, blocked mouths and terminals facing in from an
    edge. The routed cost alone
    kept whatever board routed cheapest: on the first real board laid out with this tool
    the annealer cleared both blocked terminals, that arrangement routed for 812 against
    the original's 726, and the original — two terminals nobody could push a wire into —
    came back as "nothing cheaper to build".
  - **The guide** says which edge each terminal's wires come in from, and **both views** draw
    the openings on the entry face — the generated body too, for the four-way and wider
    blocks KiCad ships no mesh for.

  No golden fixture has a screw terminal, so no recorded finding, placement or render
  moves. The project example's "connectors are on the edge" check now measures from the
  part's courtyard, as the placer's own `edge` term does: measured from the anchor, a
  three-pin header lying across the right-hand edge read as two holes in.

### Fixed

- **Four borrowed 3D models stood beside their holes.** The TO-92 was KiCad's
  `TO-92_Inline`, whose legs are 1.27 mm apart, on a footprint whose legs are 2.54 mm apart:
  its middle leg came down between two holes and the case sat a hole to one side. The 3-hole
  disc capacitor's legs stood 1.3 mm beside both its holes, the tactile switch's missed by
  up to 2 mm, and the relay's model (a CUI SR5) had another pinout than `relay-spdt`
  altogether. The TO-92 is now KiCad's `TO-92_Inline_Wide` — the same part with its legs bent
  out to the grid; the disc capacitor, the tactile switch and the radial electrolytics have
  their legs bent onto the holes by the converter, as whoever fits them bends them
  (`splay` in `tools/import_kicad_models.py`); and the relay is drawn as its generated box,
  which is its own footprint's size, because no KiCad relay has its on-grid pinout.
  `tests/test_model_leads.py` measures every lead of every shipped mesh against its hole —
  on the old meshes it fails for exactly these eight.

- **Generated screw terminals were drawn with blotches in 3D.** A terminal with no borrowed
  model — four ways and up — had its screw heads' tops exactly in the block's top face and
  its wire openings 0.02 mm proud of the front, and the depth buffer cannot tell either from
  coplanar with the view's near plane pulled in: grey and white patches that moved as the
  board turned. Both now stand 0.15 mm proud.

- **`perfboard-studio --lang tr board.perf` opens the board.** The spelling the README
  gives took `tr` for a file to open and exited with "Cannot open tr"; only `--lang=tr`
  worked with a file after it. The value after `--lang` is no longer read as a path.

- **The build guide printed AWG 18 for any current from 5 A up** — for 5 A and for 50 A
  alike, because its table stopped there. Past about 8 A it now names the gauge the current
  needs (AWG 16 to AWG 10). Below that nothing it prints has changed.

- **The cut list ignored a gauge the document stored.** A wire saved as AWG 18 was printed
  as whatever the net's current suggested, AWG 24 for a net that declared none. It prints
  the stored gauge now, which is also the gauge DRC measures.

- **The 3D view, the guide's step images and Save Project are fast again on a machine
  without a graphics card** — a virtual machine, a remote desktop, an old laptop. Before
  its first frame, every 3D view filled two lighting tables at sizes meant for a
  photographed environment, and this room is 64 pixels of smooth gradient; the step images
  also used a view per face, and each one filled the tables again. Both tables are now
  sized for the room and the step images come from one view. On the macOS CI runner, which
  draws with Apple's software renderer, one guide's 33 step images went from 820 s to 30 s;
  on Linux's software OpenGL the first frame is 1.4 s instead of 12.7. The picture is the
  same — within 3 levels in 255 on any pixel.

- **A component-side step image after a solder-side one had slightly different lighting**
  from the same step drawn on its own, up to 23 levels in 255. Drawing the solder side made
  the component side's view work its lighting out again. One view for both faces cannot.

## [0.12.0] - 2026-09-11

### Added

- **The schematic is an editor now.** Symbols are dragged where you want them, turned a
  quarter at a time and flipped; wires are drawn from pin to pin by hand; a pin can be
  joined to a net by NAME instead, with a label at the pin, which is how every schematic
  ever drawn handles a reset line reaching six parts; and text, boxes, lines and circles can
  be put on the drawing. Parts are dragged onto the sheet out of the Parts panel, and
  `Delete` takes what is selected out of the design. The sheet's own toolbar carries the
  tools; `Escape` always comes back to the pointer; the middle button pans in every tool.

  **PLAN.md D3 is reversed on purpose, and only half of it.** D3 declined to write a
  geometric schematic editor because that is a year of work whose output this tool already
  accepts from KiCad. What it did not weigh is that a tool which can capture a circuit and
  cannot DRAW one sends people back to KiCad anyway. So there are two kinds of sheet and the
  document decides which: with `doc.sheet` empty the whole drawing is derived exactly as
  before — symbols in cells, wires in the channels between them, no wire able to cross a
  symbol — and that is still what every imported netlist, every fresh document and every
  press of `Arrange` produces. The moment anything is moved, turned or wired, every symbol
  gets a position of its own in one command, and from then on the sheet is the drawing
  somebody made.

  **The netlist is still the one answer to what is connected.** A drawn wire carries no net
  id: which net it belongs to is whichever net holds both of its ends, looked up every time.
  That is what makes a wire left over from a connection somebody has since removed stop
  being drawn instead of quietly asserting a join that no longer exists — and it is what
  keeps LVS, the router, the placer, the build guide and the board from having to learn
  anything about geometry.

  Arrow keys nudge the selection one grid square, through the same command a drag ends in,
  so it undoes as one thing. A selection survives the redraw every command causes — turning
  a symbol twice takes one click on it.

  Right-clicking a wire offers **Rub Out This Wire**, which takes the line off the sheet
  and leaves the pins connected — the net says so by name instead. It is a separate entry
  from Delete Net on purpose: deleting the picture of a join is not the same decision as
  taking a pin off one.

  `.perf` files are untouched by all of this unless somebody draws on the sheet: `sheet`,
  `sheetWires` and `sheetNotes` are omitted when empty, so all fifteen golden fixtures
  serialize to exactly the bytes they did before and `DOCUMENT_FORMAT_VERSION` has still
  never moved.

- **Parts are dragged out of the Parts panel onto the board.** Picking a part and then
  clicking where it goes is still the way to put down a run of them — five 10k resistors,
  one after another, without going back to the list — and it was the ONLY way, which is the
  problem: dragging is what everybody tries first, and there was nothing to discover that it
  was not supported. The row simply did nothing. The drop goes through the same arming the
  list has always used, so the next free reference, the typed value and the "this hole is
  already taken" warning are all the ones that were already there, and the part stays armed
  afterwards.

- **The board is a panel now, and so is the schematic.** Everything else in the window
  could be moved, floated, stacked or closed; the two views this application exists for
  were the one pair nailed down — a central widget with a tab beside it — so "board on the
  left, sheet on the right" was not something anybody could ask for, and wanting both at
  once meant a second window built by a button. They are dock widgets like the 3D view and
  the build guide: side by side is a drag, a window of its own is the title bar's float
  button, stacked is a drag onto the other one, and Qt remembers whatever it was left as.
  The toolbar carries a button per panel beside 3D, and `View ▸ Reset the Panel Layout`
  puts everything back where a new installation opens it.

  The panel shortcuts are renumbered around the four views of the design: `Ctrl+1` Board,
  `Ctrl+2` Schematic, `Ctrl+3` 3D, `Ctrl+4` Build Guide, then `Ctrl+5` Parts, `Ctrl+6` Nets
  and `Ctrl+7` DRC / LVS. Saved window layouts from before this are ignored once, on
  purpose: `restoreState` puts back the docks it knows and leaves the ones it has never
  heard of wherever the constructor put them, which landed the two new panels off the side
  of the window.

- **A tactile switch is drawn as a pushbutton and a relay as a coil and a contact block**,
  instead of both being boxes with numbered pins. Both shapes come from what the PACKAGE
  says about itself — a 6 mm switch's four legs are two bonded pairs, and a relay's winding
  is the pair of pins along one side — read off the footprint's own geometry rather than
  assumed. The relay deliberately stops there: which contact is common is a fact about the
  part and not the package, so the contacts stay numbered leads out of a block. A TO-92 and
  a TO-220 stay boxes for the same reason, and there is now a test saying so for each.

- **Right-click the sheet to edit the circuit.** A symbol offers its properties, a rename
  that carries every net it is wired into, a duplicate, and either `Remove from the Design`
  or `Take off the Board` depending on which of the two it is in; a pin under the pointer
  offers to come off its net, named in full — `Disconnect U1.3 from VOUT`; a wire offers its
  net's name, its class, the full net dialog and delete. All of it existed already, in a
  tree of twenty net names or behind a dialog with three fields — except taking one pin off
  a net, which had no door on the sheet at all. A symbol somebody has dragged also offers to
  go back to the layout on its own, without undoing an afternoon of other drags.

- **The Part Properties dialog no longer apologises for a bug that was fixed.** It said
  renaming a part takes it off the nets that name it and to rename before importing a
  netlist rather than after; `rename_in_nets` has carried the wiring for some time.

- **A symbol can be dragged to another cell on the sheet**, and it stays there. The
  drawing is still derived: what the document carries is a CELL per part, not millimetres,
  so the layout keeps every position and keeps its guarantee that no wire crosses a symbol —
  which is what lets this exist without reversing PLAN.md D3. Positioning one symbol leaves
  every other one exactly where it was, `Arrange the Sheet` hands the whole lot back to the
  layout in one step, and a document nobody has rearranged serializes to exactly the bytes
  it did before, so all fifteen golden fixtures are untouched and the format version has not
  moved.

- **Drag a symbol onto the board to place that one part.** "Place on the Board" moves the
  whole design; until now there was no way to put down a single part from the sheet at all
  — double-clicking a symbol opened its properties. Dropping one whose part is already on
  the board moves it instead, because that is the only thing the gesture can mean. Dragging
  onto the Board tab switches to it and lets the drag carry on, so it works whether the
  sheet is a tab or a window of its own.

- **A fifth, much larger example: `atmega328-relay`.** An ATmega328 with a 7805, a
  crystal, a relay and four connectors — 24 parts, 24 nets, 52 conductors and a 76-step
  guide with 104 checkpoints, on a 9 × 15 cm board. The four existing examples are between
  8 and 12 parts, which is the size at which everything works; this is the size at which
  the interesting rules all fire at once, and it is what the placer, the router and the
  build guide now have to keep working against.

- **`geometry.unusable_holes`** — every hole nothing can be soldered into, which is a
  mounting bore that has taken the pad or an edge-connector finger that is solid copper
  with no bore. One fact with three consumers that were not allowed to disagree and did:
  DRC reported a pin or a run on one as an error while the placer and the router happily
  produced them.

- **A project is a folder, and the board inside it is still an ordinary `.perf`.**
  `File ▸ New Project…` names the board, asks what it is built on, makes the directory and
  saves it immediately — so it has somewhere to autosave to, somewhere to put a build guide
  and something to put in the recent list from the first minute rather than from whenever
  it was first saved. `File ▸ Save Pro&ject` (Ctrl+Alt+S) writes the board and rewrites
  everything generated from it — the 1:1 sheets, the schematic as SVG/PDF/PNG, the build
  guide, the bill of materials, the cut list — into `outputs/` beside it. `File ▸ Open
  Project…` opens the board inside one, and refuses a folder with two boards in it rather
  than guessing which was meant.

  Not an archive, not a manifest, not a new format. The byte-for-byte `.perf` does not
  move, the document still opens in a text editor and an agent's file tools, and throwing
  the folder away loses nothing but files the tool can write again. `project.py` decides
  what a project contains without a filesystem and `ui/project.py` has the disk, the same
  split as `recovery.py`/`ui/autosave.py`.

- **A welcome dialog offers the way back to last night's board**, over a window that is
  already up rather than instead of one. Everything on it was already reachable; none of
  it was reachable in the two seconds after a launch, which is when it is wanted. Skipped
  entirely on a document that has anything in it — one opened from the command line, or
  handed back by crash recovery — and it has a checkbox that means what it says.

- **The schematic panel opens by itself on a document with nothing in it**, and the
  board's empty hint now leads with the circuit rather than with the Parts panel. The
  order this application recommends is the order every EDA tool works in — draw the
  circuit, then put it on a board — and a panel that has to be found in a menu before the
  recommendation makes sense is a recommendation nobody reads. Only on a document with no
  parts, no components, no nets and no copper, so it never overrules a saved layout.

- **"Place on the Board" suggests a stock board size first**, while the board is still
  empty and the answer is still free. Every size offered is one a supplier stocks
  (`geometry.STANDARD_PRESETS`) and every row was measured by laying the circuit out on
  that board for real, so "fits, 18% full" means it has been fitted. The recommendation is
  the smallest board with room left to WIRE it, everything larger is offered, and so is
  the board the user already has — somebody with a 7 × 9 in a drawer is not helped by
  being told to buy the 5 × 7.

- **A first arrangement built from the netlist** (`placer.arrange`), and half the
  annealer's restarts now begin from it. Every restart used to start from the placement
  the document already had, so the search only sampled basins around wherever the parts
  happened to be. The arrangement orders parts by connectivity — the best-connected part
  first, then whichever unplaced part is most tied to those already down — puts the
  connectors on the edges before anything else can take the room, and packs the rest into
  lanes with a hole of board between parts and a clear row between lanes. Ground and
  power nets that reach three or more parts are left out of the connectivity graph, the
  same call `schematic.py` makes when it draws them as rail glyphs rather than wires: a
  rail touching everything makes everything adjacent and the ordering degenerates to the
  alphabet.

  Doing nothing is now a candidate in its own right, routed alongside the rest, because
  a constructive placement is not descended from the user's board and nothing else would
  stop it being worse than one.

- **`placer.suggest_boards`** answers which stock board a circuit needs, by arranging the
  circuit on each one rather than by adding up footprint areas — a design is limited by
  the shape of its biggest part and the lanes it packs into, not by the sum of its parts.
  The sizes come from `geometry.STANDARD_PRESETS`, so every suggestion is a board a
  supplier actually stocks, and only the family the user is already on is offered.

### Changed

- **The DRC / LVS panel opens under the board rather than across the bottom of the
  window**, which is a layout fact rather than a preference. A window whose central widget
  is capped to nothing — which is what gives the panels the whole of it — hands every
  leftover pixel of height to the bottom dock area: a findings list with four rows in it
  opened 556 px tall and squeezed the board into 302, and no `resizeDocks`, size hint or
  size policy would take it back. It also puts the findings directly under the thing they
  are findings about.

- **The schematic panel's tools are a toolbar**, not a row of nine push buttons. That row
  gave the panel a minimum width of 1362 px — a panel inherits its minimum from whatever is
  in it — so the window could not be made narrower than the row and nothing in the layout
  could be resized at all.

- **The update strip is a panel across the top of the window** rather than a band inside
  the central widget, which is where the board used to be.

- **`PERFBOARD_STUDIO_SIMPLE_3D=1` turns off image-based lighting and contact shadows.**
  They are the only two things in the 3D view that ask a graphics driver for anything
  unusual, and VTK ends the process rather than raising when one cannot oblige — so there
  is now a way to run without them. Parts keep their materials and their real shapes.

- **Through-hole parts are drawn as the real packages**, borrowed from KiCad's model
  library: a TO-220 with its tab and bolt hole, a DIP with gull-wing leads and a moulded
  notch, an electrolytic with its crimped rim and relief cross, a screw terminal with slots
  in its screws, a tactile switch, a relay, a crystal can. Only the shape above the board is
  borrowed — the leads through the holes are still drawn from your board's own thickness,
  the body still takes its colour from this project's table so the 2D and 3D views agree,
  and a resistor still gets its colour code printed on the borrowed barrel. Every part
  without a model draws exactly as it did, which is most of the library and all of the
  custom parts.

  **These meshes are the one part of the distribution that is not Apache-2.0.** They are
  CC-BY-SA 4.0, derived from KiCad's packages3D library, and they carry their own licence
  and notice in `src/perfboard_studio/ui/models/`. KiCad's exception means a board you
  design is unaffected; a fork keeps that directory intact. `tools/import_kicad_models.py`
  rebuilds them from a KiCad installation.

- **The 3D view now shades parts as materials rather than as highlights.** Everything on
  the board was lit by a hand-picked specular value and an exponent, which describe a
  highlight and say nothing about what a thing is made of — so a metal can was a grey
  plastic case with a brighter dot on it, and the whole board read as painted card. Each
  material is now a metallic/roughness pair named once: moulded epoxy, glossy nylon,
  ceramic, an electrolytic's printed sleeve, tinned copper, solder, bare steel, a plated
  pin, silkscreen ink, solder mask, raw laminate. Colours reach the shader as albedo rather
  than as sRGB, which is what stops dark parts washing out. Lighting gained a room to
  reflect — generated in code, not shipped, so there is still no asset library and no
  licence inherited — and contact shadows, so a part sits on the board instead of hovering
  over it. Moulded cases have their edges broken, the way a part out of an
  injection tool does, so there is somewhere for a highlight to run; cylinders got enough
  sides to stop showing facets.

- **The sheet folds thin columns together instead of drawing a strip.** BFS depth is not
  a constraint, it is a hint — the half of that sentence the layout already acted on split a
  layer too TALL, and a real circuit produces the opposite: a signal chain twelve hops deep
  and one part wide at every hop. The ATmega example came out 462 × 284 mm with 24 symbols
  on it and six of its twelve columns holding a single part; it is 292 × 279 mm now, and
  the six sheets in this repository lost a fifth of their total area between them.

- **The schematic is a view over the whole workspace, not a dock down the side**, and it
  detaches into a window of its own so a sheet and a board can sit side by side on a second
  monitor. It was a panel on the right edge — a whole circuit in a third of the window, with
  the other two thirds showing a board nobody was looking at while they drew. Ctrl+5 brings
  it to the front wherever it is.

- **The sheet is drawn on a grid**, at the layout's own 2.54 mm pitch, so the squares mean
  something. A schematic without one is a drawing floating in the dark: nothing says how big
  the sheet is, nothing says whether two symbols line up, and a pan has no landmarks.

- **Every example ships on a board a supplier stocks**, in the exact advertised size, with
  the finger strips and corner screw holes it is sold with — and on the size this
  application's own board suggestion would have picked for that circuit. They were on grids
  nobody sells (32 × 22, 30 × 20, 24 × 18), which taught two wrong things at once: that
  perfboard comes in whatever size you like, and that the fingers a real board arrives with
  are somebody else's problem.

- **The `.perf` file type reads the same in both languages.** "Perfboard Studio kartı" put
  a Turkish suffix on an English product noun; a file-type description sits beside "PNG
  image" in a file manager and is read as part of the product's name, which is the same
  call the application's own catalogue makes about "Perfboard Studio" itself.

- **Autosave writes the document itself, not only a crash-recovery record**
  (`File ▸ Autosave to the &File`, on by default). This is the one thing the application
  does to somebody's file without being told to, so it is hedged three ways and each one
  is load-bearing: never on a board with no path — that board is exactly what the recovery
  record is for, and it keeps doing that job; the file's last **deliberately** saved
  contents are copied to a `.bak` first and only once per save, because a backup refreshed
  every tick would mean that half a minute after a mistake there was nothing left to go
  back to; and if the backup cannot be written, nothing is.

- **"Place on the Board" arranges the design instead of dropping it in a grid.** The
  argument for the grid was real — working out where parts go is the one step of this
  application somebody most wants to watch and re-run, and hiding it inside a button hides
  it. What it missed is that the grid is not a neutral starting point: it is ordered by
  REFERENCE, which is to say by nothing at all, and a board laid out by the alphabet is a
  worse first sight of your own circuit than a second of waiting. Ctrl+Shift+A is still
  there to do it again from another seed.

  Still one undo step: the optimised anchors are worked out on a preview document and
  committed as a single `part.place`. Parts already on the board are locked while it runs
  — putting a design on the board is not the moment to rearrange what somebody has already
  positioned.

- **Auto-place puts connectors on the edge of the board, and lines the rest of the parts
  up into lanes.** Two things were wrong with the arrangement it produced, and the first
  one made boards that cannot be used: the edge term measured the ANCHOR hole, which is
  pin 1, so a four-pin header lying towards the edge and the same header lying away from
  it scored identically — and on the NE555 fixture the header came out of a full search
  seven holes inside the board, where nothing can be plugged into it. It is now measured
  from the part's courtyard to the outer edge of the SUBSTRATE, which is the physical
  question ("how much board is between this connector and the outside"), and it accounts
  for the printed border the way `heat-proximity` already accounts for a body being
  somewhere other than its anchor.

  The second is that nothing had ever asked the parts to line up. `alignment` prices the
  pins of one NET, so a board could have every net tidy and still look scattered. The new
  `lanes` term counts the distinct rows — or columns, whichever is fewer — that parts
  start on, maintained incrementally beside the collision and strip-conflict counters.
  Its weight is set where the measurement says the curve turns: over ten fixtures and
  three seeds, alignment is essentially FREE up to 1.5 (1030.2 → 1030.9 of routed cost
  for 6.20 → 4.57 lanes) and starts being bought with wire past it.

  Together, over the same ten fixtures: connectors ended 3.89 → **1.82** holes from the
  edge, lanes 5.93 → **4.63**, and the routed cost of the boards produced went up by
  1.5%. No new DRC errors and no connection that could not be routed.

### Fixed

- **A `sheet` written while positions were cells is dropped with a warning rather than
  refusing to open the document.** A cell means nothing without the layout that produced
  it, so it cannot be converted; what is lost is where somebody dragged one symbol, and
  what replaces it is the derived sheet they had before they dragged it.

- **A symbol could not be dragged at all.** The sheet documented the gesture in three
  places — drag one to another cell, drag one onto the board to place that one part — and
  the view never recorded a press or called the method that starts the drag. Both halves
  were unreachable from the first commit that described them. The pointer now carries a
  picture of the symbol it is dragging, drawn by the sheet itself so it cannot disagree
  with what is on screen.

- **Autoplace could never move anything on a board that had already been routed.** It
  scored each arrangement by routing it — but the board you have keeps its copper, so the
  router found nothing left to do and priced it at almost nothing, while every alternative
  had to be routed from scratch. On the ATmega example with one part shoved into a corner
  the comparison was 119 against 936. Arrangements are now all costed from a bare board,
  which is the only way the question "what would this cost to build" has one answer.

- **"Placement unchanged" now says what it compared** — what the board you have would cost
  to build against the best arrangement found — instead of leaving you to guess whether the
  button worked.

- **Moving a part and then autorouting could kill the application.** Not reliably — about
  half the time, and only in a real window. `_run_planner` runs the placer and the router
  on a worker thread while the UI thread pumps Qt, and Python's cyclic garbage collector
  runs on whichever thread happens to trip its threshold: on the worker, where it would
  finalise Qt wrappers the UI thread was painting with at that moment. The collector is now
  held off for the length of a planner run and swept once when it finishes.

- **The placer and the router keep off holes with no pad.** It surfaced the moment the
  shipped examples were moved onto the boards suppliers actually sell: a 6 × 8 cm board
  comes with a finger strip down two of its edges, a board edge is exactly where the
  placer's `edge` term pulls connectors, and the result was five DRC errors on a board the
  tool had just laid out and routed. A pin on one now costs what a collision costs and
  makes the placement illegal; a solder trace will not pass through one, and a route to one
  is refused with a reason rather than searched for.

- **The Windows installer removes the ProgID left behind by the rename.** A machine that
  had a build from before "Perfboard Studio" still had `PerfStudio.Board` answering for
  `.perf`, so the shell went on calling a board a "PerfStudio kartı" two releases after
  nothing was called that. The installer now deletes it, and the uninstaller takes the
  extension back from it too.

- **A part mounted on the solder side is arranged with its pins where they actually
  are.** The first cut of the arrangement ignored `mirrored`, which put a mirrored DIP-8
  a column off the board and another one on top of its neighbour.

## [0.11.0] - 2026-09-08

### Changed

- **The application is called Perfboard Studio; its package and command are
  `perfboard-studio` and its Python module is `perfboard_studio`.** It was PerfStudio
  through ten releases. Two things were wrong with that name, and the second is the one
  that decided it. The first is how it reads: one letter separates "perf" from "perv",
  and not every eye lands on the right one. The second is what the abbreviation already
  means in software — "perf" is *performance*. It is the name of Linux's profiler, and
  AMD shipped a graphics profiler called **GPU PerfStudio** for years. PLAN.md §12 picked
  "perf" *for* open-source discoverability, and discoverability is exactly what it cost:
  a search for "perfstudio" lands among profiling tools, not among perfboard.

  **The identifier is `perfboard-studio` rather than the bare `perfboard`**, and that is
  a second decision rather than a longer spelling of the first. `perfboard` is the name
  of the board, not of this program; taking the generic word as a package name confuses
  the product with the material it works on. It is also a word this repository writes in
  prose on nearly every page, which would have made the name impossible to change again
  without reading every line by hand.

  What it means for an existing install:

  - `uv tool install perfboard-studio`, or `pipx install perfboard-studio`. The old
    `perfstudio` distribution is not renamed in place — PyPI has no such operation — so
    it stays where it is and stops at v0.10.0.
  - The command is `perfboard-studio` and the MCP server is `perfboard-studio-mcp`. A
    client configured with `python -m perfstudio.mcp` has to be pointed at
    `python -m perfboard_studio.mcp`.
  - The environment variables are `PERFBOARD_STUDIO_LANG`, `PERFBOARD_STUDIO_DOCUMENT`,
    `PERFBOARD_STUDIO_LOG` and the three `PERFBOARD_STUDIO_BLESS_*`.
  - The window's stored settings are keyed on the application name, so the first start
    after upgrading comes up with the default layout, the default board colour and an
    empty recent-files list. Nothing on disk is lost; the old keys are simply not read.

  **The document format did not move.** `DOCUMENT_FORMAT_VERSION` is still 1, the
  extension is still `.perf` — it was always short for *perfboard*, never for the
  application — and every golden fixture in `tools/diffcheck/golden/` is byte-identical
  across the rename. A board written by v0.10.0 opens in this build unchanged, and the
  differential proof against the TypeScript engine is untouched.

- **The board is the board people actually buy, checked against a photograph of one.**
  Somebody held a 5 × 7 cm double-sided board up against the screen and asked whether it
  matched. The geometry did — 70 × 50 mm, the grid, the four corner screw holes in the
  border, the finger strips down both short edges — and two things did not:
  - **The pads are TINNED, not gold.** `_GOLD` claimed to be "what the green, blue and
    black prototyping boards are finished with", and on the photograph they are plainly
    not: the pads there are neutral and light, at a blue/red ratio of about 1.0 where
    gold's is 0.4. It is HASL — hot-air levelled solder over copper. `_TINNED` replaces it
    for every masked scheme, kept warmer and lighter than the grey a solder run is drawn
    in, because those two are nearly the same metal on a real board and telling them apart
    is what this application is for. The 2D render signatures were re-blessed after
    reading the diff: ink coverage identical to three decimals, every cell moved about ten
    levels — a colour change and not a geometry one, which is exactly what it should be.
  - The legend was taken off the green board in the same pass and **put straight back**:
    the 400-pixel product shot resolved no printing, a photograph of the same product at a
    usable size shows the column letters plainly along the border under the bottom row,
    beside the part number and "5X7CM". A thumbnail too small to resolve a print is
    evidence that the print cannot be SEEN, not that the board has none — which is now
    written at `board_from_preset` and in the test, because the same mistake is available
    to anyone reading the same photograph.
- **The corner screw hole is AT the corner position, centred, and the pad it replaces is
  gone.** It used to be pushed as far diagonally into the printed border as it would fit,
  to spare that pad — and one offset was used for both axes, so on a 5 x 7, whose two
  borders are 3.41 and 5.79 mm, the bore ended up 0.20 mm from one edge of the board and
  floating 2.6 mm from the other, with the corner pad jammed against it. Nothing was
  centred in anything, and it is the corner somebody looking at the board looks at first.
  - The board is manufactured with a screw hole at that position INSTEAD of a pad, so the
    pad is consumed — through `consumed_holes`, which DRC, both renderers and the guide
    already read, with no special case for corners.
  - **A board whose border is too thin to hold a screw steps the hole one position inward**
    rather than drilling a notch out of its own edge: `CORNER_HOLE_WEB_MM` is 1 mm of board
    and the corner position leaves 0.31 mm of it on the 20 x 30 and 0.88 mm on the 7 x 9.
    Both are now measured by a test rather than left to the eye. It also means every
    double-sided preset gets its four screw holes; the six largest boards used to get none
    at all, because the old arithmetic gave up and returned zero.
  - The finger strip already trimmed itself clear of the screws, but by taking the run
    from the first clear finger to the last — which assumed the obstruction is always at an
    END. An inset screw obstructs one in the middle, and first-to-last quietly put it back;
    it takes the longest contiguous clear run now.
- **A mounting bore takes the copper it is drilled through, including a finger.** A hole
  put one position in from the corner — which is what Board Features offers by default —
  reaches the edge-connector strip, and the finger it went through was still drawn intact
  in both views: a 3.2 mm hole sitting on top of a contact the board no longer has. A bore
  does not distinguish between the two shapes of copper it destroys, so
  `geometry.surviving_finger_holes` answers that for both renderers the way
  `consumed_holes` already answered it for a round pad.
- **The printed legend is not printed into a hole.** Ink goes ON the substrate and a bore
  takes the substrate away, so a letter under one is not faint, it is absent — which is
  what a real board shows. `geometry.printed_label_is_clear` is asked by the 2D legend and
  the 3D one, in the same units, because a legend that agreed with the board in one view
  and not the other is the disagreement this pair keeps producing.
- **The board in 3D has holes in it.** Which sounds like a statement of the obvious and
  was not true: the substrate was one solid cube and every hole on it was faked by laying
  a dark cylinder over the top. A dark disc on green reads as a mark printed on the board,
  not as something you can push a lead through — and it was worst on a mounting bore,
  which has no copper ring around it to explain the darkness, so a screw hole read as a
  sticker. The plate is punched now: both faces, every hole, and the wall of the bore
  visible inside it.
  - **Affordably, which is why the fake existed.** A boolean subtraction per hole is
    nearly two thousand of them on a 945-hole board, and that argument still holds. This
    is neither: a face is ONE TILE — a pitch square with its hole taken out — glyphed at
    every hole, so both faces of any board cost one source and two actors. The tiles are
    exactly a pitch across, so neighbours share an edge and the surface is watertight;
    what is left between the outermost tiles and the board's edge is the printed border,
    drawn as rectangles, and a bore in it is cut out of them.
  - **A mounting bore takes whole tiles and lays one patch over them**, and the tiles it
    takes are exactly the holes `geometry.consumed_holes` reports the copper gone from —
    one bore, one answer, in the renderer and in DRC. It was also being drawn at its hole
    ADDRESS rather than at `mounting_hole_centre_mm`, so every corner hole appeared back
    on the grid in the middle of four pads that are perfectly intact. CLAUDE.md has said
    not to do that since the feature was written.
  - An edge-connector finger keeps a solid tile: it is a contact with no bore, and
    drilling through it is what made a finger look like a long pad.
- **The parts look like the parts.** Every model was looked at on its own, close up, which
  is how most of these were found: at the whole-board zoom a wrong shape reads as a small
  coloured blob and nothing more.
  - A **resistor** was a flat-ended tube; it has the moulded shoulder at each end now,
    with the barrel shortened by what the domes add back so the part still measures the
    length its footprint says it does.
  - A **film capacitor** was a plain orange brick. The dipped case is a slab with
    half-round ends, so it is one now.
  - A **disc ceramic** was a coin with a sharp rim; the dipped case is a lens, thicker in
    the middle, and that is the same one solid.
  - A **TO-92** was a squashed cylinder — which is an ellipse, so it has two flats and
    marks nothing. It is the D-shaped case now, with the flat facing its row of pins, and
    getting a transistor round the wrong way is the classic way to spend an evening.
  - A **TO-220**'s tab was a slab the width of the package sitting on top of it. The tab
    is sheet metal the plastic is moulded around: thin, flush with the back face, and with
    the bolt hole through it — the side a heatsink goes on.
  - An **HC-49 crystal** was a flat-topped tube. It has the pressed cap and the welded lip
    at its base, which is also what says which way up it goes.
  - A **DIP**'s pins are flat blades rather than round wire, it has the semicircular notch
    at the pin-1 end as well as the dot, and the dot is a dimple rather than a headlamp:
    at a tenth of the package in the accent colour it read as a component of its own.
  - An **electrolytic** gained the crimped rim and the vent scored into its top. It had
    been given a WHITE top — and two of them on a board then read as screw heads, which is
    exactly what the first person to see it called them.
- **The 2D and the 3D board draw the same board.** Three things had them disagreeing, and
  all three were the 2D view or the renderer being wrong rather than a difference of
  opinion:
  - **A corner mounting hole was drawn on the grid in 2D.** `MountingHoleItem` read the
    hole ADDRESS and ignored the offset — the very thing CLAUDE.md says to go through
    `mounting_hole_centre_mm` for — so a bore that sits in the printed border was drawn a
    whole pad's width away from where 3D and DRC both put it. `view2d.mm_to_screen` is the
    mapping it needed: the same reflection `hole_to_screen` applies, for the things that
    are not on the grid.
  - **A bore in the border blinded the hole beside it.** The patch of plate laid over a
    mounting bore takes whole tiles, and it was grown OUT to tile edges — so a corner bore
    that touches no tile at all swallowed its neighbour, leaving a pad drawn over solid
    board with no hole through it. The patch now takes the tiles the bore actually reaches
    and, for whatever of it lies outside the tiled grid, a rectangle clipped so it cannot
    reach a tile the bore never touched.
  - **The copper was clipping.** VTK's default specular POWER is 1.0, which is not a
    highlight — it adds the specular term flat across the whole surface. A pad carrying
    0.4 of it rendered a fifth brighter than its own colour and blew out: measured at
    (255, 255, 125) against the `#c8a951` the 2D view paints from the same table, which
    also flattened the shading off the metal and made the board a grid of flat yellow
    rings. `COPPER_SPECULAR_POWER` is on the pads, the strips and the fingers now, and
    `test_the_board_s_copper_is_never_blown_out` renders a board and counts the clipped
    pixels.
- **A part is now the height its footprint says it is, and that is measured.** VTK applies
  an actor's scale BEFORE its orientation, and the turn that stands a cylinder up maps the
  source's own z onto world y — so a scale written to flatten the width of an upright can
  flattened its LENGTH instead. The crystal came out a quarter short with its cap floating
  in the air above it, and the render looked like a part, just not that part.
  `test_every_part_stands_exactly_as_tall_as_its_footprint_says` measures every archetype
  against the number the height-limit rule works from.
- **No mesh library, and that is still the decision.** The only comprehensive set of
  through-hole models is KiCad's, under CC-BY-SA-4.0: a share-alike licence in a
  repository that is Apache-2.0, for assets that would then have to be shipped, versioned
  and kept in step with the footprints. PLAN.md D6 declined it and the reason has not
  changed — and there is a second one now, which is that `bodies.py` derives the 2D
  footprint and the 3D solid from the same `BodySpec`, so a mesh would be a third
  description of a part free to disagree with both.

- **The repository page describes the project, and says where everything is.** Three
  things had drifted apart from what is actually here.
  - **GitHub's language bar read 14% TypeScript, HTML, NSIS and JavaScript.** All of it
    came from things nobody installs: `packages/` (the retired reference engine),
    `prototypes/` (the Qt spike `ui/` came out of), `tools/bench-3d` (the M0 WebGL
    harness for the Tauri architecture that was not taken) and the golden fixtures. They
    are `linguist-vendored` in `.gitattributes` now — **not** `linguist-generated`, which
    would collapse them in a diff, and a readable golden diff is the point of the
    goldens. Only the statistics change.
  - **Both READMEs now say where the rest of the documentation is.** They linked
    `PLAN.md` four times without mentioning it is written in Turkish, and never linked
    the changelog, the security policy or the code of conduct at all. One table names all
    nine, with what each is for; a nav line under the status callout links to the install
    commands, which were 110 lines down the page.
  - **`prototypes/` and `tools/bench-3d` say what they are.** A visitor clicking into
    either found a working application built on an architecture this project does not
    use, with nothing to say it was a spike.
- **Both READMEs open the way `cycloidgen`'s does, because they came from one hand.**
  The other Medinstech desktop application had already settled a house style and this one
  had never been held next to it: the Medinstech wordmark linking to the site, with a
  light and a dark variant behind a `<picture>`; a centred title, one-line positioning
  and a centred description; four `flat-square` shields in the brand's `#0d00ff`, two of
  them live (the workflow's status, the latest release) rather than hand-written text
  that goes stale; a centred row of jumps with the two that matter in bold; then the
  screenshot and a caption saying what to look at in it. The old `## What it does` is
  gone — its paragraph IS the centred description now and its three numbered points are
  six bullets, which is the shape the other page states its case in.
  - A **`Jump to`** line under them, and in the Turkish file one heading needed an
    explicit ASCII anchor: GitHub lowercases `İ` to `i` plus a COMBINING DOT ABOVE, so
    the automatic anchor for `İki yüz` holds a character nobody can see and nobody would
    type correctly.
- **The card GitHub unfurls a link into is the product.** It was the generic
  auto-generated one. `tools/make_social_preview.py` draws
  `docs/images/social-preview.png` from `ui/theme.py`'s colours and the editor
  screenshot, so it cannot become a picture of an older version of either. It is
  committed even though GitHub will not take it from a commit — there is no API to set a
  social preview — because "which image is up there?" should still be answerable from the
  tree.
- **The installers come first, and `pip install` is no longer the headline.** It is a
  desktop application and the three platform builds — none of which had been downloaded
  once — were a paragraph below a `pip install perfboard-studio` that does not work for most of
  the people this is for: an Intel Mac's system Python is 3.9, and Debian, Ubuntu and
  Fedora refuse a system-wide `pip install` outright under PEP 668. The releases table
  is the first thing under **Running it** now, and PyPI is a subsection under it, spelled
  `uv tool install` / `pipx install` — an application in an environment of its own, which
  is the shape of thing this is. It is still the right answer for the two platforms with
  no build, an Intel Mac and Linux on ARM, and that is what the section says it is for.

### Fixed

- **Every lead now goes down its hole and out the other side.** A part in the 3D view
  hovered over the holes it is meant to be soldered into: an axial lead ran horizontally
  to the pin position and stopped there in mid-air, a radial capacitor had no legs at all,
  and a DIP had no pins — it was a black block resting on the board. The lead turns down
  at the pin, disappears into the hole (the bore is opaque, as a board is) and reappears
  trimmed on the solder side, which is the only evidence that face has that anything came
  through it. Every archetype, because the omission was per-builder, and a DIP's pins run
  down the OUTSIDE of its two long sides the way the real package's do.
  - One instanced actor per component, not one per pin: a 2×20 header has forty, and the
    pad grid is instanced for exactly this reason.
  - `_upright_cylinder` hands the glyph its polydata rather than a pipeline connection.
    A connection holds a RAW pointer back to the source that produced it, and the source
    there is a local — connecting one segfaults the interpreter outright, which is how
    this was found rather than reasoned about.
- **The holes read as holes rather than as buttons.** The dark bore stood 0.10 mm PROUD of
  the copper at both faces, so at any grazing angle — which is most of them, since this
  view is orbited — every hole showed a black cap above its own pad, occluding the pads on
  the rows behind it. A board of 700 holes read as a grid of black buttons. The bore now
  stops just short of the copper on both faces (`BORE_UNDER_PAD_MM`), so the ring is the
  topmost thing at every hole. Mounting bores use the same span, because a screw hole
  drawn to a different depth from the grid around it reads as a different kind of thing.
  - `pad_z` and the new `bore_span_z` are pure and asserted directly, as the pad plane
    already was: what a photograph shows and no test could see is exactly what needs one.

- **`pnpm build` works from a clean clone.** The root `tsconfig.json` that `tsc -b` looks
  for was never committed, so the command failed with `TS6053: File 'tsconfig.json' not
  found` — and `pnpm build && node tools/diffcheck/generate.mjs` is the documented way to
  regenerate the golden fixtures this Python engine is proved byte-for-byte against. The
  solution file compiles nothing itself; it names the four packages, in whatever order
  their own `references` imply. `tools/bench-3d` is deliberately not among them: it is
  `composite: false` and `noEmit`, which a solution build cannot reference. Verified by
  regenerating every fixture and finding the tree unchanged.
- **The MCP recipe in both READMEs was two unrelated halves.** `pip install -e ".[mcp]"`
  installs a clone in editable mode; `uvx --from "perfboard-studio[mcp]"` fetches from PyPI and
  ignores it entirely. Printed as consecutive lines of one block they read as a two-step
  setup where either alone is the whole thing — which is what `docs/MCP.md` says, and now
  what the READMEs say too.
- **Three stale numbers.** Both READMEs announced **v0.9.0** as the current release with
  v0.10.0 on PyPI and the releases page, and counted "~2070 tests" against 2084.
  `PLAN.md`'s front matter still read "planlama tamamlandı, geliştirme başlamadı" and
  called the name temporary, and its §11 put the MCP tool count at 50 where §13 and
  `docs/MCP.md` say 51 — `test_mcp.py` reads §13's capitalised spelling, so §11's escaped
  the check written for exactly this.

- **A net name is no longer drawn on the wire it names.** `Label.at` for a net was the
  trunk's y and the trunk's left end, so the baseline WAS the wire: the line ran through
  every descender and the branch dropping into that end ran up through the first letter.
  Measured across every board in the repository, **41 of 41 net names were drawn on a
  wire** — VIN, VOUT and ADJ on the LM317 sheet, OUT, THRESH, DISCH and CTRL on the NE555
  one. References, values and pin numbers were already clear; this was the whole defect
  and it was in every sheet the tool has ever produced.
  - The name now sits in a band above the run, and it is the BAND that carries the
    guarantee rather than any search: `NET_LABEL_CLEARANCE_MM + NET_LABEL_MM` is shorter
    than `TRACK_PITCH_MM`, so it cannot reach the lane above, and its own trunk is below
    it. No horizontal run can be in it — which is the reading that matters, since text and
    a horizontal wire lie ALONG each other rather than crossing, and a line drawn through
    a word is the one overlap that makes it unreadable. Same shape of rule as
    `RAIL_GLYPH_MM`'s, and cheap for the same reason.
  - What is left is vertical branches, and `_net_label_at` searches for those: it starts
    at the left-hand end of the run, where a reader looks for the name, and only slides
    RIGHT ALONG THE SAME RUN in half grid squares when the band there is occupied — never
    to another wire, never off the run. Twenty-nine of the 41 do not move at all. Three
    end up crossed by another net, and two by a branch of the net they name, which is not
    ambiguous about anything and is left alone.
  - **The size is one fact with two consumers.** The layout has to know how much room a
    name takes in order to keep a wire out of it, and only a renderer knows the real size,
    so `SheetInk.net_mm` reads `schematic.NET_LABEL_MM` rather than naming its own — a
    sheet that drew the name at some other size would be filling a gap that was measured
    for a different piece of text. The panel draws text at a fixed PIXEL size on purpose
    and treats this as the nominal it was always laid out against.
  - The two schematic goldens were re-blessed after reading the diff, and the diff is the
    argument: every net name moved up 0.89 mm and right 0.76 mm, two of them further along
    their own trunk, and **not one symbol, wire, rail or junction moved at all.**
- **A bless run on Windows no longer writes CRLF into the goldens.** `test_guide_golden`
  passed `newline="\n"` and the other three golden writers did not, so re-blessing a
  schematic, an exported sheet or a render signature from this platform rewrote the line
  endings of a file every other platform leaves alone. `.gitattributes` normalises it away
  at commit, which is exactly why it went unnoticed.

- **A BFS layer is a hint about distance, and the sheet was treating it as a constraint.**
  Everything one hop from the root went into one column. On `lm317-supply` ten of the
  eleven parts hang directly off U1, so the sheet came out **129 x 239 mm** — nearly twice
  as tall as it was wide, on a circuit that fits across a page with room to spare. Nothing
  was being respected by that arrangement: a schematic has no precedence order, so a part
  moved one column further out only makes its own wire span one more channel.
  - `_split_tall_layers` caps a layer at about the side of a square —
    `max(3, ceil(sqrt(n)))`, the same arithmetic the loose-parts block already used — and
    chunks the overflow into columns of its own, consecutively in the reference order the
    layer already carries, so R1 stays beside R2.
  - It fires only where a layer was genuinely over-full. **The fourteen random fixtures are
    untouched**; the five real circuits went from a worst aspect of 1.84 to 0.92. LM317 is
    now 185 x 132 mm and the NE555 went from 4 columns by 7 rows to 5 by 4, which reads
    left to right the way a schematic should.
  - The goldens were re-blessed after checking that **every element count is identical** —
    same symbols, wires, rails, junctions and labels, only positions moved.
  - `test_the_pdf_is_a_pdf_and_takes_its_orientation_from_the_sheet` built its tall case
    from `lm317-supply` and its guard fired, correctly, which is why the guard was there.
    It builds both sheets from `SchematicDrawing(width=..., height=...)` now: what is under
    test is `svg_to_pdf` reading a shape and picking a page, so the shape is the input and
    no future layout change can take the tall case away again.
- **A pin no net reaches is marked, so "not connected" reads differently from "not drawn".**
  An unwired pin was a plain lead stopping in mid-air — which is also exactly what a pin
  whose wire the sheet failed to draw would look like, and a reader could not tell them
  apart. Ten of the eleven parts on `arduino-io-shield` have one; the NE555's is U1 pin 4.
  - A **statement of fact, not of intent**, and that is the difference from KiCad's marker
    of the same shape. There somebody places one to say "I meant to leave this open"; here
    nothing is placed by hand, so what this can honestly say is that the netlist does not
    mention the pin.
  - **Not a defect and no note.** Unused pins on a header are the ordinary case, and a
    sheet that added ten notes for one connector would bury the note that matters. LVS is
    where a connection that was supposed to exist gets reported. Drawn in the dim ink for
    the same reason.
  - `schematic.no_connect_arms` owns the two strokes, the same shape as `rail_glyph_bars`:
    the panel and the exported sheet ask rather than each deciding. `NO_CONNECT_MM` is
    small enough that the cross cannot reach the body or the pin next door, which is
    asserted rather than eyeballed.
  - The golden text dump gained a `no-connect` line. A thing that is generated and not
    dumped is a thing that can quietly stop being generated, which is what the goldens are
    for; the NE555 diff was exactly one line.

## [0.10.0] - 2026-09-02

A polish release: nothing new to learn, and a long list of things that were almost right.
Four audits — the window, the three views, the engine's own prose and the loader's
tolerance for bad files — each came back with what they found, and what follows is what
survived being checked.

### Added

- **The three panels that had no way back.** Parts, Nets and DRC / LVS can be closed from
  their title bars, and the only route back was a right-click on the menu bar, which nobody
  finds. View ▸ Show Parts (`Ctrl+1`), Show Nets (`Ctrl+2`) and Show DRC / LVS (`Ctrl+6`)
  join the three toggles the other panels already had.
- **Right-clicking a conductor.** The menu over a trace was the bare-board menu — Paste,
  Connect, Fit — with no way to delete the trace under the pointer. It now selects the
  conductor and offers Copy, Duplicate and Delete, the way a right-click on a part already
  selects the part.
- **`Ctrl+0`, `Ctrl++` and `Ctrl+-` follow the keyboard focus.** Over the schematic panel
  they fit and zoom the sheet, which had a Fit button and no key; over the board they do
  what they always did. The sheet's zoom also gained the board's limits — a few trackpad
  flicks used to leave a blank field or one pin, with nothing but the button to recover.
- **Undo and Redo say what they will do.** The Edit menu read "Undo" and "Redo" and the
  answer was one hover away; it now reads "Undo Move R4 to C7", and Redo — which never
  named anything, because the bus had no way to ask — reads the same. `CommandBus` gained
  `redo_history()` for it.
- **Load warnings are shown, not counted.** Opening a file that was read differently from
  how it was written — a diagonal solder-trace step, an unknown property, a duplicated
  reference — put "(2 warning(s))" in the status bar and nothing else anywhere. They are
  listed in a dialog now. And a duplicated reference IS a warning now: every net node
  names a part by reference, so two R1s is a netlist that cannot say which one it wired.
- **Two DRC rules for the file only a hand can write.** `conductor-off-board` (a conductor
  with a hole outside the grid, the twin of `component-off-board`) and `unknown-footprint`
  (a part whose footprint neither the library nor the id grammar can produce). No command
  can create either state, so both only ever fire on a document edited by hand or written
  by another tool — which is exactly the file that must still open and be told what is
  wrong with it. Both are Python-only (`PYTHON_ONLY_RULES`); the second turned out to fire
  on **eight of the fifteen golden fixtures**, all on one id, `c-disc-1`, which exists in
  neither engine. The fixtures are dumps of the original and are left as they are; the
  rule is excluded from the differential comparison and pinned by its own test.
- **The interface is Turkish where it was still English.** The status bar's DRC, LVS and
  ratsnest fields, the Nets panel's "done", the DRC panel's summaries, the schematic
  panel's summary, the three file dialogs, the progress dialog's five labels, the
  confirmations' bodies, the "select a part first" line and its five verbs, the Board Setup
  material list, and the board's own prose while measuring, picking pins and joining them.
  `tests/test_i18n.py` now also checks the View menu for accelerator clashes, which found
  one in each language.

### Changed

- **A group moved together is one undo step.** Five parts dragged or nudged at once used
  to be five `component.move` commands, so five `Ctrl+Z` presses to put them back — and a
  refusal part-way through left the group torn apart. The scene dispatches one
  `component.moveMany`, which is all-or-nothing: a locked part in the selection refuses the
  whole move and says which part.
- **Every destructive question puts Cancel under Enter.** Delete parts, delete conductors,
  delete a net and reload from disk all used `QMessageBox.question` with no buttons named,
  which puts Yes under Enter — so a confirmation answered by reflex was a deletion. They
  share one box now, `MainWindow._confirm`, whose button carries the verb ("Delete") and
  whose default is Cancel. Tests that used to stub `QMessageBox.question` stub `_confirm`.
- **Deleting a mixed selection deletes all of it.** A rubber band that took a part and the
  two traces on it used to delete the part and keep the traces without a word; the
  question now says the conductors go too, and they do.
- **The loader refuses what `board.set` refuses.** A `.perf` with `"pitch": 0`, no columns,
  or a drill wider than its pad used to load without a word, and then every repaint divided
  by it — in the pure render path, a segfault. Two components sharing an id (a part no edit
  could ever reach, and one the placer refused the whole board over) and a `formatVersion`
  below 1 (no such version has existed) are refused too, with the same codes and paths the
  other load errors carry. `Missing required field "cols"` now says `"board.cols"`, the
  path every neighbouring message already quoted.
- **`CommandBus.dispatch` never raises, as its contract says.** A payload of the wrong
  shape — a dict where a dataclass was expected, a tuple where a `HoleCoord` was — used to
  surface as an `AttributeError` out of the command; it is `{ok: false, code:
  "invalid-payload"}` now, which is what an agent on the far side of the MCP server needs.
  The undo stack is bounded at a thousand entries, where it had no bound at all.
- **Save is enabled only when there is something to save.** `Ctrl+S` on an unmodified
  board rewrote the file — a new modified stamp, a new mtime — for nothing. An untitled
  board can always be saved somewhere, so Save stays live there.
- **The Downloaded strip has a Close button.** Its only button was Hide, which skips that
  version for good — so closing the strip after a successful download told the application
  never to mention the release the user had just fetched. Hide stays on the announcement,
  where it means what it says.
- **`board.set` names every stranded part, and refuses to strand a track cut.** Shrinking a
  board with three parts outside the new size used to name the first, so the refusal
  repeated once per part, each discovered only after the previous one had been moved. A
  cut off the board was kept silently — and if the board was grown again, it broke a strip
  nobody remembered cutting. A component also needs a non-empty reference now; the wiring
  cannot name one without.
- **MCP results mean one thing by `ok`.** `run_lvs` returned `ok: false` when the board
  did not match the schematic, while everywhere else `ok: false` means the call was
  refused; it returns `ok: true` with `matches_schematic` now, and `run_drc` carries
  `ok: true` too. `autoroute` on stripboard returned `cuts: 0` for an empty plan and
  `cuts: [...]` for a committed one; it is always a list, with `cut_count` and
  `link_count` beside it. `export_pdf` with no `directory` wrote two PDFs into the
  server's working directory, against the instructions' own promise that nothing writes to
  disk unless a path is named — it refuses with `no-directory`. Paths accept `~`, and an
  empty path is refused rather than blamed on permissions. The server's instructions now
  list all six connection kinds (not four), give the design-first working order
  `docs/MCP.md` gives, say what `plain` is as a board type, and send an agent to `reroute`
  after `optimize_placement` rather than to `autoroute`, which only adds.
- **The KiCad importer says what it was handed.** A `.kicad_sch` given to it — the
  schematic instead of the netlist exported from it, which is the first-time mistake — got
  "no export form found"; it now says it is a schematic and where the netlist comes from.
  Two nets sharing a `code` (a broken export, but the user's export) used to refuse the
  whole import as a duplicate id; they are imported with a suffix and a warning. A
  component with no footprint is warned about, since it is what forces the host to guess
  one.

### Fixed

- **Measuring, then flipping the board, broke every tool.** The measurement marker is an
  item like the others and a rebuild destroys it, but the mode kept a wrapper for it — so
  the next click, or the next arming of any tool (all of which disarm measuring first),
  raised from `removeItem` and left every board mode unreachable until the window was
  reopened. `test_measuring_survives_a_flip` is the reproduction.
- **Three more things a rebuild lost.** A half-drawn trace kept its path and lost its
  picture, so after a flip or an undo the tool was armed with nothing on the board and
  Enter committed an invisible chain. The placement ghost came back at A1 after every
  placement — at exactly the moment the next part was being lined up. And a conductor
  selected to be deleted was deselected by whatever unrelated command came first, while
  parts had always been re-selected by id.
- **Picking a part mid-trace armed both.** Clicking the Parts panel while a trace was being
  drawn left the ghost following the pointer while every click still extended the trace,
  so the part could never be placed. The board modes are mutually exclusive and placement
  now disarms drawing, as drawing already disarmed placement.
- **The solder side and the keyboard disagreed.** The arrow keys moved a part one column in
  the document, which on the mirrored solder side is a step to the LEFT under `Right`;
  Rotate Clockwise turned the other way there for the same reason; and the placement ghost
  painted a DIP's pins running one way while the placement put them the other. A drag was
  right all along, because it round-trips through `screen_to_hole`. All three now correct
  for the side, and `test_arrow_keys_follow_the_screen_on_the_solder_side` holds it.
- **Flipping the board flips the view and the camera with it.** The scene is mirrored
  about the hole span's midpoint, so a flip while zoomed in on the left edge showed the
  right edge; the viewport centre is mirrored too now. And the 3D panel, whose own
  docstring said the camera turns over "when the board is flipped", stayed on the component
  side — it turns over.
- **The last build step was unreachable on the assembly slider.** With N steps the slider's
  maximum was N, and the maximum means "the finished board", so step N had no position of
  its own: picking it in the Build Guide panel showed the finished board with nothing picked
  out. The range is N+1.
- **Delete was greyed out for a conductor on its own.** Which is the one selection
  conductors were made selectable for. The status bar also said nothing about a
  conductor-only selection while Copy and Duplicate were live for it.
- **Save could not fail.** `Ctrl+S` into a read-only folder or onto a full disk was an
  unhandled traceback with the board still unsaved behind it, and the close guard would
  have treated it as saved. It is a dialog, the close guard is told, and a failed Save As
  does not adopt the path it failed to write.
- **Exports that reported success for files that were never written.** The 1:1 PDF export
  trusted `QPdfWriter`, which reports an unwritable target as a warning on stderr and
  returns; the 3D snapshot trusted `vtkPNGWriter`, which does the same — and the snapshot
  had none of the "is there GL here" guard the guide export has, so on a machine without
  offscreen GL it ended the process with every unsaved edit in it. Both check the file on
  disk; the PDF export offers to open its output like the other two exports.
- **A freshly opened board inherited the previous one's "parts moved" marks.** Net ids are
  document-local — every board has a `net-1` — and the record of which nets were routed for
  a position a part had since left was never cleared on Open, so `Ctrl+R` on a new file
  asked about re-routing nets nobody had touched. Open, New and Recover all forget it now,
  with the schematic selection, the described custom parts and the placement seed.
- **Board Features ▸ Remove with nothing chosen deleted the first row.** Chosen for the
  user. The button follows the selection now.
- **The Cut Track tooltip stuck on "only stripboard".** A board switched to stripboard
  under an open window kept the explanation of why the tool was unavailable on a tool that
  had started working. Reset 3D Camera and Exploded View, which do nothing until the 3D
  panel has been opened, are greyed out until then rather than silently inert.
- **Escape wiped the status bar when there was nothing to leave.** The routing summary is
  posted with no timeout so it can be read, and a reflex Escape cleared it. It clears only
  when a mode was actually left.
- **"Saved …" and "Exported …" never went away.** Both were posted with no timeout, so the
  path of the last save sat in the status bar for the rest of the session. Eight seconds,
  like every comparable message.
- **Menu tooltips were switched on for four menus of twelve.** The explanations written for
  Reload, Board Setup, Board Features, the exports, Measure and the 3D items, and the full
  path behind each recent file, never appeared anywhere. Every menu shows them.
- **The recent-files menu went stale in place.** It was rebuilt on save, open and clear
  only, so a file moved or deleted while the window was up stayed listed and failed when
  picked. It is rebuilt as it opens.
- **The recovery offer and the first-run update question stacked.** Both are scheduled a
  moment after the window appears, and the second opened its modal on top of the first's.
  The update question waits while another dialog is up.
- **A recovery record that would not parse was offered forever.** And stood in front of
  every other record behind it. It is dropped after the failure to open it is reported.
- **The "cannot write the recovery file" warning was wiped within seconds.** It was a status
  message, and the next command's description replaced it — so autosave was dead for the
  rest of the session with nothing on screen saying so. It is a permanent field now, shown
  while the condition lasts and cleared when a write succeeds again.
- **A file change under a running planner swapped the board out from under the plan.**
  The planner pumps the event loop so the window can repaint and offer Cancel, which also
  let the file watcher reload the document mid-plan — and the plan was then committed into
  a different board. The watcher waits for the planner, and so does the close button, whose
  caller would otherwise have dispatched into a window that had already cleared its
  recovery record.
- **A refused net dialog threw away what was typed.** A duplicate name was refused into
  the status bar after the dialog had closed; it is a dialog now, and the form comes back
  filled in.
- **The placement cursor was the only mode cursor.** Drawing, connecting, cutting and
  measuring all left the ordinary arrow over a board where a click no longer selected
  anything; every mode shows the crosshair.
- **Leaving the board cleared nothing.** The status bar kept naming the hole the pointer
  left the board over, and Paste from the menu still landed there. Panning with the middle
  button and zooming from the keyboard also left the ghost and the address on the hole
  that had scrolled away; both re-read what is under a pointer that has not moved.
- **Zoom stopped one notch short of its own limit.** The last wheel step before a bound did
  nothing rather than landing on the bound, and a `fitInView` that landed outside the range
  — two pads framed from a DRC finding in a large viewport — left the wheel dead in both
  directions. Steps are clamped; fits are pulled back inside.
- **Opening a file from the command line did not fit it.** The dialog route fitted the
  board; `perfboard-studio big-board.perf` arrived at a fixed six pixels per millimetre, which is
  a corner of anything bigger than a 7 × 9 cm board.
- **A truncated `.net` was a traceback.** `SExprSyntaxError` was not a `ValueError`, which is
  what both importers catch, so the commonest real breakage escaped the window and the MCP
  server alike. It is a `ValueError` now.
- **Double-clicking a pin while wiring the sheet opened a dialog** over the half-made
  connection. The sheet follows the board's rule: a mode owns the first click of any pair.
- **A download that could not be written was an exception in the event loop.** A disk
  that fills part-way through 300 MB now cancels the transfer, reports why, and removes the
  `.part` file, like every other failure in the updater.
- **The Schematic panel's Remove was enabled for a symbol nothing defines** — one that
  exists only because a net names it — with an explanation of why it could not work as its
  only outcome. The empty panel also said "0 part(s), 0 net(s)" and nothing else; it now
  says what the two buttons under it are for.
- **Tooltips learned the two things people hover for.** A conductor's tooltip names its
  net, and a part's names its hole and rotation.
- **The guide said several things that were not so.** "Cut it to 32 × 22 holes (W × H mm)"
  computed the size from the pitch alone and dropped the printed border, so on a board from
  a preset it was 4 to 9 mm too small. The DIP step said to leave the IC "until phase 8",
  where there is no such step; it now says the socket goes in now and the IC after the
  closing checks. "Put U1 into their sockets" agrees in number and allows for no socket.
  Bare wire was told to be stripped 0 mm. "Flux is not optional on a run this long" was
  appended to two-pad joints. A trapped jumper was named `cond-7`, which nobody at a
  bench can look up; it is named by its ends. The polarity note's dash swallowed the hole
  address. The header spelled the board `32×22 FR4` twelve lines above `32 × 22` and
  `FR-4`. One separator for a part's span (`→`), one spelling for a wire's colour across
  the CSV, the HTML and the JSON (`colour`), one wording for its type. The goldens were
  re-blessed after reading every changed line.
- **DRC, LVS and the router name things by address.** Four DRC rules identified a run only
  by its conductor id; they carry its ends now, and the material is spelled `FR-2` rather
  than the enum's `FR2`. `mOhm` is `mΩ`, as the guide already had it. An LVS short could
  print an internal physical-net id where an address was promised. Router explanations
  are capitalised consistently. The autoroute summary the headless CLI prints used a
  non-ASCII separator four hundred lines below the comment forbidding one; `--headless`
  also pluralises one way throughout, uses the window's own reader (so a directory is one
  line and not a traceback), and says so when it cannot create its output folder.
- **The documentation caught up with the code.** Both READMEs claimed `v0.4.0` and
  forty-four MCP tools (it is `v0.9.0` and fifty-one), recommended the `python -m`
  invocation `docs/MCP.md` warns against, and — in Turkish — gave English menu paths.
  `CONTRIBUTING.md` said ruff was not a gate and counted ~1260 tests; it is, and there are
  ~2070. `examples/README.md` said the FR-2 guide "halves the dwell"; it cuts it from
  three seconds to two.
- **The AppImage build fetches its own runtime.** v0.9.0's release job died on
  `Failed to download runtime: server returned status code 302` twenty minutes after
  the same job had passed on a dry run: an AppImage is a squashfs image behind a small
  runtime, appimagetool downloads that runtime itself at build time, and its fetcher
  does not follow a redirect. `curl -L` does, and `--runtime-file` is the way round that
  appimagetool's own error message names.
  - It also closes a hole the script was already arguing against. `appimagetool` is
    pinned to a release because "whatever was on the server that morning" is not
    something a release can be reproduced from — and the runtime, which is the part that
    ends up INSIDE the artefact, was being pulled from `continuous` by something nobody
    could see. It is a visible input now.

## [0.9.0] - 2026-08-31

### Added

- **The schematic leaves the window: File ▸ Export Schematic…, and the button beside Fit
  the Sheet.** 0.8.0 gave the circuit a picture and left it on the screen — the sheet could
  be looked at and not printed, embedded, attached to a forum post or handed to anyone who
  was not sitting at the machine. Three files land beside the document: `_schematic.svg`,
  `_schematic.pdf` and `_schematic.png`.
  - **One renderer, three formats.** `schematic_export.py` writes the SVG and
    `ui/export_schematic.py` asks Qt to paginate or rasterise *that string* — it draws
    nothing itself. Three writers over one `SchematicDrawing` would be three chances for
    the printed sheet, the emailed PNG and the embedded SVG to disagree about what the
    circuit is, and one export that contradicts another is worse than no export.
  - **The writer is an engine module**, so it is pure and its output is comparable: both
    frozen sheets in `tests/schematic_golden/` now have an `.svg` beside the text dump,
    blessed by the same `PERFBOARD_STUDIO_BLESS_SCHEMATIC=1`, because they describe one drawing
    and blessing half of it would leave the two disagreeing. Every board in the repository
    is checked for well-formed XML and for dropping nothing on the way out — a wire, a
    junction dot or a whole symbol kind quietly not handled still looks like a schematic.
  - **It is not a copy of the panel, and the two differences are the point.** Screen labels
    hold a pixel size, because a reference that shrank to nothing when the sheet was fitted
    would make the fitted view the one view that says nothing; paper labels are millimetres
    of sheet, because paper does not zoom. And the panel is light ink on a dark sheet, which
    is right at midnight and wrong on every printer, so the export is black on white —
    monochrome, because the rail glyphs already say which rail sinks and which sources and a
    photocopier keeps shapes rather than colours. `SheetInk` keeps the three net classes as
    separate fields for a caller who knows its output is a screen.
  - **What they must NOT decide separately is geometry.** The rail glyph's bars moved into
    `schematic.rail_glyph_bars`, which the panel and the writer both call. They sit in room
    the *layout* cleared on the strength of `RAIL_GLYPH_MM`, so a renderer holding its own
    half-width could draw bars through wires the sheet believed it had cleared. The shared
    function also honours the rail's own direction rather than assuming downward — no board
    here produces an upward ground rail, so that is the reading that stays correct rather
    than a bug anybody has seen.
  - **Two Qt traps are written down where they bite.** Qt's SVG support is SVG Tiny 1.2,
    which has no `dominant-baseline` — and Qt is what makes the PDF, so the writer computes
    text baselines itself; an attribute nothing implements is ignored rather than refused,
    and every reference would land on top of its own symbol on paper while the browser
    preview looked perfect. And text painted onto `Format_RGB32` on Windows gets ClearType,
    which draws black text as orange and blue pixels because it exploits one monitor's
    stripe order — fine as a rendering trick, wrong as file contents, since it survives the
    print and the resize. Asking for an alpha channel forces greyscale antialiasing;
    `test_an_exported_png_has_no_subpixel_colour_fringes` measures it, because nothing in
    the code says "no ClearType".
- **Crash recovery.** The window has always refused to reload over unsaved edits, because
  losing somebody's work to a background event is the one outcome that must not happen. The
  process stopping without asking anybody was the other half of that sentence, and until now
  everything since the last Ctrl+S went with it. A modified board is now written to the
  user's own data directory every thirty seconds, and the next start offers it back.
  - **It protects work and never restores any.** The recovered board is offered, the default
    answer is *Decide Later*, and the file on disk is not touched until the user saves — the
    same position `ui/updater.py` takes with an installer it declines to run, and it matters
    more here. What is at risk is somebody's own board, and a restore that guessed wrong
    would put an older document in front of them that they would then save over the good
    one. There is nothing to undo that with, so the decision is theirs.
  - **Two things are checked before anything is offered**, because a crash can land in the
    gap between a save and the deletion that follows it: a record identical to the file means
    nothing was lost and is dropped without a question, and a record OLDER than the file is
    the stale copy and is never offered at all.
  - **Records live in the user's data directory, never beside the board.** A sidecar file
    would be litter in a folder somebody curates, would fail on a read-only or network
    location, and — the case that matters most — has nowhere to go at all for a board that
    was never saved, which is precisely the board with the most to lose.
  - **The write is atomic and cannot raise into the window.** A crash during the write must
    not leave a half-file where the good one was, and a full disk or a locked profile must
    not take the board down *from the code that exists to protect it*; the window says so
    once and carries on. `recovery.py` is pure and `ui/autosave.py` is the host, the same
    split as `updates.py` against `ui/updater.py`, so what a record means is decided by
    functions a test can hand a string to.
- **A part the library does not have: Custom Part…, in the Parts dock and in Add a Part.**
  Sixty-one footprints is a good library and not every part anybody owns, and until now a
  part that was not in it could not be placed at all — the board could not be built, and the
  guide said `unknown-footprint` about a component the user had no route to define. That is
  the likeliest thing to arrive through the "board I could not build" issue template.
  - **The identifier IS the definition, so nothing is stored anywhere.**
    `box-4x2-p1-r3-15x10x8` is not a name that refers to a definition kept elsewhere; it is
    a four-by-two pin grid, three holes between the rows, in a 15 × 10 × 8 mm body, and
    `footprints.py` builds it on demand. The `.perf` format does not move, the fifteen
    golden fixtures are untouched, and a board mailed to a stranger opens with the same part
    on it — no library to install and nothing to go missing. The two alternatives were both
    worse in a way this project has already ruled on: a footprint stored in the document
    reopens the byte-for-byte format for something computable (PLAN.md D6's argument about
    meshes, D3's about symbol positions), and a user library beside the application means a
    board that opens on the machine that drew it and nowhere else, which is exactly the
    failure `unknown-footprint` already describes.
  - **`generic-box` was an archetype nothing built.** It was already coloured by
    `ui/bodies.py`, phased by the guide, drawn as a labelled box on the schematic and
    extruded in 3D — every consumer was ready for a part no generator produced.
    `generic_box_footprint` is that generator, and a rectangle with a grid of leads covers a
    sensor board, a transformer, a seven-segment display and a module nobody has heard of.
    Its pins are numbered row by row, which is what a module's silkscreen does; a DIP goes
    anti-clockwise, and `dip_footprint` is still there for when that is the answer.
  - **One spelling per part, enforced rather than tested for.** Every parse ends by
    rebuilding the id from what it read and refusing anything that does not come back
    identical, so `dip-08` is not a footprint. Without that, a document could hold a part
    whose own id disagrees with the name it is stored under, and two ids could mean one
    part. The same requirement is why the auto-generated ids for the electrolytic, disc and
    film capacitors gained their missing dimension: an id that dropped the can height meant
    two different parts could be handed one id.
  - **The dialog never spells an identifier.** It calls the engine's own generator and shows
    what came back, so there is one description of the grammar and not two — and it refuses
    to close while the engine will not build the part, with the numbers that caused it still
    on screen rather than three steps later as a footprint nothing recognises.
  - **An agent gets told at the moment it needs telling.** Placing an id nothing recognises
    used to say "call list_footprints"; it now returns the whole grammar. An agent that has
    just been told a part does not exist is about to give up on the part, and "describe it by
    its measurements" is not something it could guess from a list of sixty-one names. It is
    in the refusal rather than a tool description because it is a page long and only matters
    once.
- **`render_schematic`, the MCP server's third picture.** `render_2d_view` and
  `render_3d_view` both show COPPER, which is what a circuit was turned *into*; an agent
  that had just called `connect_pins` eleven times had changed the thing this application
  exists to build and no tool would show it. The notes travel back with the image, because
  a pin the netlist names that the footprint does not have is a hole in the design that a
  picture alone would hide. It needs no GL, so it works where `render_3d_view` cannot.
- **`--headless` writes the sheet too.** It is the only place the SVG writer, Qt's SVG
  renderer and a real board meet on all three operating systems: the goldens prove the
  writer says the same thing everywhere, and this proves what it says can still be turned
  into a page.

### Fixed

- **The rule that holds the MCP tool count down had quietly stopped being true, and is now
  measured.** PLAN.md §13's answer to "the tool surface will explode" was never the ~25
  ceiling — it was that every tool is tied to a group and a reason in `docs/MCP.md`.
  Nothing checked it: `reroute` had been registered and never documented, and the count read
  forty-four in `docs/MCP.md` and fifty in PLAN.md while the server had fifty. Three numbers
  in three files is what a rule nobody measures decays into.
  `test_every_tool_is_named_in_the_documentation_and_nothing_else_is` now reads the table
  and both prose counts, in both directions — an undocumented tool is one nobody had to
  argue for, and a documented one that no longer exists sends an agent, the reader that
  document is written for, after something that is not there.

## [0.8.1] - 2026-08-31

### Fixed

- **0.8.0 never reached PyPI.** The upload was refused with a 400 for one string:
  `Topic :: Scientific/Engineering :: Electronic Design Automation` is not a trove
  classifier and `... Electronic Design Automation (EDA)` is. Nothing else about 0.8.0 was
  wrong — the three installers built, published and smoke-tested normally, and are on that
  release — so this carries the same application with the metadata corrected.
  - **The gap that let it through is the interesting part, and it is closed.** Classifiers
    are a closed list PyPI validates against, and NOTHING local validates them: `twine
    check --strict` checks that the long description renders and does not look at
    classifiers at all. So an invented one passes the build, passes `twine check`, and
    passes the release dry run — which gates the publish step off and therefore never
    contacts PyPI. The first thing that can refuse it is the real upload, by which point
    the tag exists.
  - `test_every_classifier_is_one_pypi_actually_has` now checks them against
    `trove_classifiers`, which is the same list PyPI validates against shipped as data, so
    it is the real check rather than an approximation. It runs on every push and locally,
    which is where a release-blocking mistake has to be caught — a check that only runs
    during a release is a check that first runs when it is too late.

## [0.8.0] - 2026-08-31

### Added

- **The circuit has a picture now: View ▸ Show Schematic (`Ctrl+5`).** The board has always
  answered "where does this go" and the ratsnest has always drawn what is still owed, but
  the thing the board is a way of BUILDING — the circuit — existed only as a tree of net
  names in a dock. LVS would say *net VOUT is open* to somebody with no way to look at what
  VOUT is. The new panel draws `doc.nets` as a schematic: symbols, orthogonal wires,
  junction dots, ground and power glyphs, references and values.
  - **It is generated, not stored, and that is the same decision footprints made** (PLAN.md
    D6, and D3 for why this is a view and not an editor). A `.perf` file carries no symbol
    positions and neither does a KiCad netlist, so there is nothing to read; putting them in
    would reopen the byte-for-byte format for something no user edits, and would be a
    schematic editor arriving one dataclass at a time. `schematic.py` is an engine module
    and obeys the engine's rule — no clock, no RNG, no filesystem, no Qt — so the whole
    layout is reachable from a test that hands it a document, and two sheets are frozen
    whole in `tests/schematic_golden/` the way the build guide is.
  - **Ground and power become rail glyphs rather than wires**, which is the single largest
    difference between a readable sheet and a hairball: a GND net touching eleven pins drawn
    as wires is eleven lines crossing everything. The classes were already in the document —
    `Net.net_class`, filled in on import by `parsers.kicad.infer_net_class` — so it costs
    nothing. Rails are also kept out of the layering graph, because a net touching every
    part would otherwise make every part adjacent to every other and collapse the columns:
    the same hairball, arriving by the back door. `SchematicOptions.rail_classes` turns it
    off for a four-part circuit where the glyphs are more ceremony than the sheet needs.
  - **No wire can cross a symbol, and that is a consequence rather than a tuning
    parameter.** Symbols sit in a column/row grid; verticals run only in the channel between
    two columns and horizontal trunks only in the channel between two rows, each channel
    widened to fit the tracks a left-edge sweep assigns it. Rail anchors come out of the same
    track pool as the trunks, so a wire can never be drawn along the bars of a ground symbol
    — a crossing carries no dot and reads correctly, a line lying ON the glyph does not.
    Both properties are measured on all nineteen boards in the repository, not on a chosen
    one, because "holds by construction" is a claim about every input.
  - **A symbol gets its real shape only where the registry knows what each lead IS.** A
    resistor, capacitor, electrolytic, diode, LED, crystal and potentiometer are drawn as
    themselves; polarity comes from the registry's own pin names with pin 1 as the cathode
    for an unnamed polarised part — exactly the rule `guide._polarity_note` follows, and for
    the reason it exists: an LED's pin 1 is its anode and a diode's is its cathode, so a
    convention keyed on pin 1 draws one of the two backwards on the screen and then on the
    bench. A TO-92 has no E/B/C anywhere in this codebase, so it is a labelled box with
    numbered pins. Drawing a transistor symbol would assert a pinout nothing here holds.
  - **Clicking it moves the same selection everything else shares.** A symbol selects that
    part on the board and centres the view on it; double-clicking opens its properties; a
    wire selects its net in the Nets dock, which is what already lights the net up on the
    board. A part named by the netlist and missing from the board is drawn dashed and says
    so rather than selecting nothing. Cross-probing is the whole reason the sheet is in the
    window instead of an exported file.
  - Like the 3D and build-guide panels it fills itself only while open, and a redraw leaves
    the viewpoint alone — the rule `view3d.populate_renderer` follows about the camera, so
    editing one net cannot throw away the part of the sheet you were reading.

- **The circuit can be drawn before the board exists.** The order every other EDA tool
  works in, and the one this application could not do: every route a part had into a
  document ended in `component.place`, which needs a hole — so you had to choose where a
  resistor went before you had finished deciding there was a resistor. Now the schematic
  panel adds parts, wires them and hands the finished design to the board.
  - **`doc.parts` is the design; `doc.components` is the board.** A `SchematicPart` has a
    reference, a value and a footprint, and no anchor. It is a SEPARATE list rather than a
    `ComponentInstance` with an optional anchor, and that is the whole safety of it: DRC,
    occupancy, connectivity, the router, the placer, the guide, the 1:1 PDF and both
    renderers all iterate `doc.components` and are right to assume every entry has a
    position. An optional anchor would have made sixty-odd sites responsible for
    remembering that a part might be nowhere, and the first one to forget would either
    crash or quietly treat the part as sitting at hole A1. The cost is one rule instead —
    **a reference is unique across both lists**, because every net node is a `(ref, pin)`
    pair and two R4s is a netlist that cannot say which one it wired.
  - Six commands: `part.add`, `part.update`, `part.delete`, `part.place` (a whole design in
    one undo step) and `component.unplace`, the inverse. Placing is a MOVE between the two
    lists that keeps the part's id, so a replayed journal still describes one thing.
    `net.connect` needed no change at all — `assert_pins_free` has always said in its
    docstring that it does not check whether a component exists, and this is the workflow
    that was waiting for it.
  - **Removing means two different things and the button knows which.** `part.delete`
    takes the net nodes with it, because a net naming a part the design does not have is
    asking for something nothing has heard of. `component.delete` still does not, because
    off the board is an LVS open the schematic is right to keep asking about. Clicking
    Remove on a placed part unplaces it, since "wrong hole" is what that almost always
    means and deleting the circuit around it would be a much larger answer.
  - **Renaming now carries the wiring**, for a schematic part and a placed component
    alike. It did not before: R1 wired into six nets and relabelled R7 came out the other
    side connected to nothing, and the properties dialog carried a tooltip warning people
    to rename before importing a netlist rather than after. That was a wart, not a
    decision — a reference is the only name a net has for a part. Refused, rather than
    silently merging two parts, when the new reference already has those pins wired.
  - **Joining two pins is one function now** (`view2d.join_pins`), shared by the board's
    connect tool and the sheet's. The board joins pads and the sheet joins symbol pins,
    and the two must not disagree about the cases that are not "make a net": one pin
    already on a rail, both already on the same net, both on different nets — refused,
    because merging two nets is a decision about the circuit rather than about two clicks.
  - The panel gained **Add Part**, **Wire**, **Remove** and **Place on the Board**. Placing
    lands the parts in a grid and says to press Ctrl+Shift+A next rather than quietly
    optimising: arranging a board is a second of annealing and the one step somebody most
    wants to watch and re-run.
  - **The agent surface keeps parity**, which is the rule this project holds itself to:
    `add_part`, `update_part`, `delete_part`, `list_parts`, `place_parts` and
    `unplace_component`, plus `parts_not_placed` in `get_status` — because "the circuit is
    drawn and nothing is placed" and "the board is empty" look identical from a component
    count and call for opposite next moves.
  - **PLAN.md D3 is intact rather than reversed**, and the note under it now says where it
    landed. What D3 declined to write was a *geometric* schematic editor — symbols you drag,
    wire corners you break, sheet coordinates in the file. There are still none of those:
    every sheet is derived from the document by `schematic.py`, so there is no second truth
    to keep in step with the netlist. `.perf` gains one optional `parts` array, omitted when
    empty, and all fifteen golden fixtures are byte-for-byte unchanged.

- **`pip install perfboard-studio`.** The application has been telling people to do this since
  0.7.0 — `ui/updater.py` offers a `pip` install no download at all, on the grounds that
  "its update is `pip install -U perfboard-studio`" — and there was nothing on PyPI to install.
  `release.yml` now builds an sdist and a pure-Python wheel on every tag and every dry
  run, and publishes them by **trusted publishing**, so there is no API token anywhere in
  this repository. The one-time setup on the PyPI side is written down in
  [docs/RELEASING.md](./docs/RELEASING.md#pypi); the environment name in it is not
  optional.
  - **It does not wait for the three installer jobs.** A wheel has different failure modes
    from a PyInstaller bundle, and hanging it off ninety minutes of Qt packing would make a
    broken sdist the last thing anybody heard about. It also means the wheel is still
    published when an installer fails — which is the right way round, since the wheel is
    what a platform with no bundle falls back to. An Intel Mac and an ARM Linux box have an
    install now.
  - **The wheel is installed and run before it is published**, with its dependencies, in a
    clean virtualenv, from a directory that is not the checkout. Nothing else in the
    workflow tests the claim a PyPI release actually makes: the three installers carry
    their own Python and never resolve a dependency.
  - Two checks that only exist because the answers are invisible until published. `twine
    check --strict` — which failed on the first wheel built here, because `pyproject.toml`
    had no `readme` and the project page would have shipped blank. And the wheel's contents
    against `[tool.setuptools.package-data]`, because that list is written out file by file
    on purpose, and a list nothing checks is a glob that stops matching the day an icon is
    renamed.
  - `docs/MCP.md` can now point an agent at `uvx --from "perfboard-studio[mcp]" perfboard-studio-mcp`,
    which needs nothing installed first. The old instructions required a clone, an editable
    install and then the absolute path of the Python that had received it — which the
    document had to warn about, because a bare `python -m perfboard_studio.mcp` finds whichever
    Python is first on `PATH` and that is the usual reason a client reports the server
    exiting immediately.
  - `README.md` carries absolute links now rather than relative ones. That is `readme =
    "README.md"` doing it: PyPI resolves neither images nor links against the repository,
    so the natural form renders there as four broken images and fourteen dead links.
    GitHub renders the absolute form identically, so there is still one README and no
    second copy to drift out of step. `README.tr.md` keeps its relative links — nothing
    packages it.

## [0.7.0] - 2026-08-25

### Added

- **Perfboard Studio can tell you a new version exists, and fetch it.** The last unwritten line
  of PLAN.md §14's launch checklist: the three installers have shipped since 0.4.0 and
  updating meant noticing a release on GitHub and downloading it by hand, which is a thing
  nobody does on a schedule. Help ▸ **Check for Updates** asks now; Help ▸ **Check
  Automatically at Startup** asks once a day as the window opens. What comes back is one
  dismissible strip above the board naming both versions and quoting the changelog's own
  bolded lead-ins — the release notes are built out of `CHANGELOG.md` by `release.yml`, so
  the summary in the strip is the sentence somebody already wrote by hand rather than one
  the application invented.
  - **It does not install anything, and that is the design rather than an unfinished
    edge.** The file is downloaded into the user's Downloads folder, checked against the
    `SHA256SUMS` now attached to every release, and shown to them in their file manager.
    Running it needs elevation on Windows, replacing a bundle inside `/Applications` on
    macOS and overwriting a running AppImage on Linux — and doing that on somebody's
    behalf with an installer nobody has signed (§12, unbought) is a mechanism that is
    indistinguishable from malware and has no way back when it goes wrong. The last click
    is the user's.
  - **Nobody is checked up on before being asked.** A check is a request to GitHub
    carrying the machine's address, so the first run asks, in one sentence with two
    buttons, and remembers the answer — which is why the stored preference has three
    states and not two: "not asked yet" is not "said no". Either answer is a menu item
    away afterwards.
  - **The decisions are separated from the network, the same way the engine is separated
    from the filesystem.** `updates.py` has no I/O in it at all — which release is newer,
    which of the three files suits this machine, when to look again, what the notes say —
    and `ui/updater.py` does the fetching, the hashing and the clock. Fifty tests reach
    every decision by handing a function a string; none of them opens a socket.
  - Four answers here are the kind that are wrong by being plausible, and each is pinned:
    a `.devN` build sorts BELOW the release it is heading for (`version.version_tuple()`
    deliberately says the opposite, and somebody running 0.8.0.dev3 out of a clone should
    be told when 0.8.0 ships); the highest VERSION wins rather than the newest
    publication, because a patch to an old line published later would otherwise be offered
    to everyone as an upgrade; an Intel Mac and an ARM Linux box are offered the release
    notes and no download, because the only assets are arm64 and x86_64 respectively and a
    match on the extension alone hands somebody 300 MB that cannot start; and a response
    that is not a release feed — a hotel wi-fi login page — reads as "could not check",
    never as "you are up to date".
  - A build installed with `pip` is told about the release and sent to the release page
    rather than offered an installer, because its update is `pip install -U` and an
    installer is no use to it.
  - The check runs from `main()` a moment after the window is on screen and never from a
    constructor, which is what keeps a suite that builds a great many windows off the
    network. `test_building_a_window_checks_nothing` asserts it rather than trusting it:
    it is one convenient line away from being untrue at any time.

- **Every release now carries a `SHA256SUMS` file** (`release.yml`), covering all three
  installers. It is what the in-application download verifies against and what the release
  notes tell a person to run by hand. Worth being precise about what it proves: it arrives
  from the same host over the same connection as the installer, so it says the download
  came through intact, not that GitHub handed out the file this project built. That second
  claim needs the code signing §12 has not bought.
  - The job that builds it now runs on a **dry run** as well, with every step that
    publishes gated individually. It was skipped there, which left three globs that must
    each match exactly one file as the only thing in the release path never executed
    anywhere but on the tag — and `docs/RELEASING.md` exists to say that the tag is the
    worst place to meet a first run.

- **The build guide is compared against a known-good one** (`tests/test_guide_golden.py`,
  `tests/guide_golden/`). All four exports of the routed NE555 fixture — JSON, the
  self-contained HTML, the cut list and the BOM — are stored whole and compared whole.
  `test_guide.py` was thorough about the guide *model* and asked the exporters targeted
  questions, and targeted questions can only catch what somebody thought to name: a phase
  that swapped places, a checkpoint that stopped being generated, a sentence that lost its
  polarity warning, a BOM row that vanished when a footprint was renamed. The guide is what
  this application is *for* — the thing a person prints and follows with an iron in their
  hand — and nothing compared one against a known-good one.
  - Not part of the differential proof: the TypeScript engine never had a guide exporter,
    so there is nothing to be differential against. These are our own output, blessed
    deliberately, which is why they sit under `tests/` beside `render_signatures.json`
    rather than in `tools/diffcheck/golden/`.
  - Floats are compared at **12 significant digits**, not bit for bit, for the reason
    `test_footprints.py` records: the JSON emits full-precision lengths through
    `math.hypot`, and macOS arm64's libm disagrees with x86-64's in the last ULP. Twelve
    digits absorbs ten of those and still fails on a tenth of a millimetre. The other three
    formats print to one decimal place and are compared as text.

### Changed

- **The placer knows what a stripboard is.** `striproute.py` has said so in its own
  docstring since it was written — "`placer.py` is the tool for that half, and it does not
  yet score strip alignment" — and the gap showed as the one failure a user could not act
  on: `cannot-separate`, two pins of different nets in neighbouring holes of one strip,
  with no hole between them to put a drill in. The planner reports it and says *move one
  of the parts*; the placer is what moves parts, and it was arranging boards with no idea
  the copper was already joined. Three things changed together, and none of them touches a
  pad-per-hole board — every term is zero there and the arithmetic is bit-for-bit what it
  was:
  - **The pairs the planner would refuse are priced** (`PlacementWeights.strip_conflict`),
    counted by exactly the rule `striproute` refuses them by, from one constant —
    `stripboard.MIN_SEPARABLE_GAP` — that both modules now read. Same shape as
    `heat-proximity` and the placer reading one clearance out of `model.py`: an optimiser
    that packs a board its own planner then declines to wire is worse than no optimiser.
    A pin nobody declared a net for is a party to no pair and still blocks the drill,
    because that is what it physically does and what the planner already assumed.
  - **Alignment counts the strip axis and not the other one.** The term takes the cheaper
    of "one rail along a row" and "one rail along a column", which is right on a board
    where a rail can be run either way and wrong on one where the copper runs the way it
    runs: two pins sharing a column on a horizontal-strip board are joined by nothing, and
    pricing that arrangement as free priced a connection the board does not make.
  - **A candidate stripboard is judged by `plan_stripboard`, not by the autorouter.** The
    winner among restarts is chosen by planning each one and asking what it would cost to
    build — and a stripboard is not routed by `autoroute.py` at all, since its copper is
    subtracted rather than added and a wire on its solder side shorts every strip it
    crosses. It was being ranked by a build nobody was going to follow, which could and did
    outrank the cost function above.
  - The visible effect is the one a stripboard user would ask for first: a three-pin
    inline part — a TO-92, a regulator, a 3-pin header — laid **along** the strips has
    three nets in three neighbouring holes and cannot be wired at all. It now gets turned
    a quarter so its pins land one per strip. Nothing else in the cost function can see
    that: it is the same three pins over the same span, so HPWL, overlap and heat all
    score the two orientations identically.

### Fixed

- **No two conductors are drawn in the same place, and there is a test that measures it.**
  Squinting at a render does not settle whether two solids overlap, so
  `test_no_two_conductors_are_drawn_in_the_same_place` walks the centrelines `view3d`
  builds and the radii it tubes them at and measures segment to segment, across all
  fifteen golden fixtures. Two conductors soldered into one hole are one joint and are
  excluded; anything else closer than the sum of its radii is a bug however good the
  picture looks from the default camera. It found both of the faults nothing else had:
  - **`layer_z` was counted twice.** `stacking_layers` returned a level and `conductor_z`
    added the document's own `layer_z` to it again — so a pair the stacker had deliberately
    separated (one at `layer_z` 1 and stack 0, the other at `layer_z` 0 and stack 1) came
    out at the same height and was drawn straight through. **Four of the fifteen fixtures
    had exactly that pair.** `layer_z` is the stacker's *floor* now, and the level it
    returns is the whole answer.
  - **A wire's descent into its pad swept too far.** The bend was as long as it was deep,
    so a wire coming down two stacking levels ramped nearly four millimetres across the
    board, through whatever was lying under it. Held inside a third of a pitch now, where
    the only other thing is something soldered to the same hole.

- **A solder run is one piece of metal, a wire goes into its holes, and the holes are
  round.** The second pass over the same view, from a camera put close enough to see what
  it was actually drawing.
  - **A run is one surface.** It was a constant tube with a sphere dropped on every pad —
    two primitives meeting in a hard crease all the way round, which is what read as beads
    threaded on a stick. The tube's own radius varies now: **1.2 mm across a joint, 0.72 mm
    across the bridge between two pads**. The narrowing is not decoration — it is what
    makes the joints countable, and counting joints along a run against the real board is
    exactly what somebody following the build guide does. The two end pads keep a solid,
    at precisely the radius the tube already has there, so a tube's flat cap never shows.
  - **A run is IN the surface; a wire is ON it.** Solder wets copper and stands as a
    half-round ridge, so a run's centreline is the pad plane itself. Both used to be a
    radius clear of it, which is why a joint drawn at the run's own height sat behind the
    pad it was made on and slid off it from every oblique angle — which is every angle
    this view is used from. The distinction PLAN.md §8.4 makes a requirement is in the
    geometry now, not only in the colour.
  - **A wire bends down into its pads.** It was a stick floating parallel to the board and
    stopping in mid-air above each hole, so it neither entered the board nor reached what
    it was soldered to — and once a wire could be lifted over another, its ends hung a
    millimetre above the copper. Each end drops to the pad over a short run-in, long enough
    to read as a bend and never more than a fraction of the segment it bends within.
  - **Holes and pads are round.** The bore was a 12-sided cylinder and a perfboard is
    mostly holes, so that one number set how machine-made the whole board looked. 28 and 40
    now; both are one glyphed source instanced at every hole, so the cost is per board.

- **Solder in the 3D view stops looking like grey plumbing.** Three things, and the
  lighting was the biggest of them.
  - **The lights travel with the camera.** They were nailed to world positions, one above
    the board and one below — and the lower one was the deliberately dimmer *fill*, so the
    solder side, the face you turn a board over to inspect, was lit by the weaker lamp at
    an angle unrelated to where you were looking from. A camera light keeps whichever face
    is towards you the lit one, however the board is turned, which is also what somebody
    with a lamp on the bench has. The key is offset up and left rather than dead-on,
    because a headlight flattens the shape of a fillet, which is the thing this view is for.
  - **A run is the size of a run.** The tube was 0.34 mm radius — under half a real solder
    run, and *thinner than the bead drawn at every pad*, which is why the silhouette came
    out as balls threaded on a stick. It is 0.50 now, wide enough to bridge the 0.64 mm
    gap to the next pad and still narrow enough to leave the pad visible; the joint swells
    to 1.3× rather than 1.9×, so a pad reads as a fillet instead of a ball. Insulated wire
    is 0.55, which is 24 AWG over the sleeve. Tubes and beads get 20 facets rather than 10
    and 12, since a joint is what a person zooms in on.
  - **Solder is metal.** A broad soft sheen — rough metal — where it was almost matte and
    unlit from behind, and a little ambient so a fillet turned away from the lamp is still
    a fillet. Still nothing like the tight glint on tinned wire, which is the distinction
    PLAN.md §8.3 requires and a test enforces.
  - `STACK_STEP_MM` follows the radii, so it still clears the widest pair that can cross —
    an insulated wire over a solder run.

- **Conductors stop levitating, and crossings actually clear each other.** Two crossing
  wires used to be drawn intersecting, and the fix for that was an offset per conductor —
  a running index over `doc.conductors`, 0.08 mm a step. It bought neither thing it was
  for: 0.08 mm is a tenth of what two 0.42 mm tubes need before they stop overlapping, so
  crossing wires went on interpenetrating exactly as before, while the offset accumulated
  into **4.47 mm of float on the dense fixture — a board 1.6 mm thick** — carrying the
  solder traces, which are soldered flat *onto* the pads, up with it.
  - `occupancy.stacking_layers` answers the question properly: which conductors actually
    cross which, from `geometry.paths_cross` — the same predicate DRC's
    `conductor-crossing` reads, so a shared endpoint stays the junction it is. A solder
    trace is pinned to level 0 (it *is* the copper; it cannot pass over anything), the two
    faces stack independently, and a board where nothing crosses comes out flat. On the
    NE555 routed solder-first: **6 of 23 conductors lifted, one level**.
  - Only then is a step big enough to work affordable, so `STACK_STEP_MM` is now derived
    from the tube radii rather than guessed. `layer_z` uses the same step, so a level
    somebody assigned by hand lifts a wire clear too.
  - **Solder rests on the copper.** A run sat 0.45 mm below the pad surface against a
    0.34 mm radius — 0.11 mm of daylight between a solder run and the pad it is soldered
    to, visible as a shadow line under every run. The height comes off the pad plane and
    the tube's own radius now, so it is tangent by construction, and one more magic number
    is gone.
  - **2D reads the same levels**, so the wire drawn passing over another there is the one
    drawn over it in 3D — it used to be whichever the scene happened to paint last — and a
    conductor that passes over another gets the dark outline that says so from directly
    above, where two lines at one depth otherwise read as a junction.

- **Two solder runs lying side by side are no longer a finding, and one gap is no longer
  two.** Routed with the solder-first style — the style a perfboard builder picks — the
  NE555 fixture came back with **51 proximity warnings on a board the tool had just routed
  itself**. 30 of those were runs beside runs, and 20 of the 51 were the same physical gap
  named twice, once from each run, because the rule walked each conductor separately.
  - **One physical pair is one finding.** Two pads either side of a 0.6 mm gap are one
    risk. This half is not a judgement call.
  - **A run beside a run is not reported; a run beside a PIN still is.** The gap is the
    same 0.6 mm, so the distinction is about attention rather than millimetres: a run
    beside another run is one you are laying yourself, on the face you are looking at, in
    the same phase — running parallel returns is how dense perfboard is built, and calling
    it out is the tool objecting to ordinary practice. A run passing a pin is a pad
    belonging to a part soldered three phases ago, with a lead through it for solder to
    wick up, that nobody is watching while they drag the iron. On that NE555 board:
    **51 → 17**.
  - The router still *prices* the proximity (`RouterCosts.proximity_risk`), so it steers
    around it where it can; it just no longer complains afterwards about the arrangement
    the chosen style asked for. Golden routes are unchanged.
  - Eight findings across three fixtures change, all named in `DIVERGES_FROM_TYPESCRIPT`
    (renamed from `SHARPER_THAN_TYPESCRIPT`, which now covers both directions) and pinned
    by tests that assert the *reason* — what is standing in the neighbouring hole — not
    just that the finding is gone.
  - The panel's gathering of these into one row per run (0.6.0) was the first answer and
    was a workaround at the wrong layer. It stays, because a run passing a DIP's row of
    pins still produces seven findings about one run, and that is what it is for.

- **The resistance checkpoint asks for a measurement the guide's own tool list can make.**
  Found by reading a generated guide end to end the way somebody holding an iron would,
  which is the dogfood test PLAN.md §11 says M5 does not close without. Every resistance
  checkpoint the four shipped example boards produce lands between **5.1 and 6.4 mΩ** —
  and the guide asks the reader to bring "a multimeter with a continuity buzzer", which
  resolves 0.1 Ω. So the tool printed *"about 6.4 mΩ (accept 3.2–9.6 mΩ)"*, a target and a
  tolerance band both **ten to forty times below one count** of the instrument it had just
  told you to fetch, and hedged it with "use four-wire mode if your meter has it". A
  verification step nobody following the guide could carry out — in the list of
  verification steps that is the entire reason this application exists, and the first thing
  the README claims makes it different.
  - The gate was a pad count; the question is whether the person holding the meter can
    tell a good run from a bad one, so `GuideOptions.meter_resolution_ohm` decides now.
    Below it, the check becomes the one that cheap meter *can* perform and that catches
    exactly the failure the check is for: **it must read as a dead short**, because a cold
    joint or a cracked run reads in ohms — three orders of magnitude away and unmissable
    on anything. The computed value is still quoted, as the context it always was.
  - Above it — a long pure-solder run where a wire spine was declined — the number and the
    band stay, because there the meter can resolve them. Both branches are now tested;
    before, only the unreachable one was.
- **A resistor sitting diagonally off an electrolytic is no longer a DRC error.** Rule 1
  (`component-body-overlap`) compared axis-aligned bounding boxes, and the note in the
  source called what was missing "a true rotated-polygon intersection test" — which
  pointed at a problem this project does not have. A part turns only by a multiple of 90
  degrees, so a rectangular courtyard never leaves the axes: for **53 of the 61** generated
  footprints the box *is* the polygon and the check was already exact. The other 8 are the
  circular courtyards — the electrolytics and the LEDs, a 24-gon from `_circle_outline` —
  where a box is **29% more area**, all of it in the corners. So the entire defect was a
  rectangle clipping the corner of a circle and being reported as an **error** on two
  parts that genuinely clear each other, which is how a findings panel becomes the thing
  people scroll past.
  - Both paths are kept, and deliberately: the boxes still decide for two rectangles,
    because the separating-axis projections multiply by an edge length and scaling can
    collapse two floats that differed — which would move the verdict on a pair overlapping
    by one ULP. The placer packs parts until their courtyards meet, so that pair is not
    hypothetical.
  - `placer` reads the same predicate, out of `geometry.convex_polygons_overlap`, because
    an optimiser that scores an overlap its own checker will not confirm moves parts apart
    to satisfy nobody. Its overlap AREA — the annealer's gradient — is charged only for a
    pair the verdict says overlaps, so it never prices a square millimetre that is not
    there.
  - **One recorded divergence from the TypeScript engine**, and it is the first in that
    direction: `random-02`'s X3 against X6, listed by name in `SHARPER_THAN_TYPESCRIPT` and
    pinned by a test that asserts the geometry — boxes meeting, courtyards clear — rather
    than merely that the finding is gone. Across the 15 fixtures, 41 body-overlap findings
    become 40. Recorded in the test rather than edited into the `.expected.json` files, for
    the same reason `PYTHON_ONLY_RULES` is: those are dumps from the engine this one is a
    port of, and hand-editing one would make the next regeneration silently disagree.

## [0.6.0] - 2026-08-14

### Added

- **A pin on an edge-connector finger is a DRC error** (`edge-connector-conflict`), the
  third member of the family with `mounting-hole-conflict` and `cut-track-conflict` and
  the most absolute of the three: a bore and a cut each destroy the pad and leave a hole,
  but a finger is solid copper that was *never drilled* (`geometry.undrilled_holes`), so a
  through-hole lead cannot be fitted there at all. Nothing checked it, so a part dropped on
  the finger strip was accepted in silence — and the finger strip runs along the board
  edge, which is exactly where a connector or a terminal block gets placed.

### Changed

- **The placement ghost goes red over a hole with no pad.** A mounting bore, an
  edge-connector finger and a cut track all leave a position on the grid with nothing to
  solder a lead into, and DRC has always called each of them an error — but the ghost
  stayed green right up to the click, so the part went down and the only thing that ever
  said so was a line in the DRC panel afterwards. The status line now names it too. The
  placement is still not *refused*: a mounting hole can be added over a part that was
  already there, so refusing would only make the same board harder to reach while leaving
  it reachable.
- **The blank-board guidance appears until you have placed your first part, then stops.**
  It is for the first launch; repeating it on every launch afterwards is the application
  explaining its own front door to somebody who has been through it a hundred times — and
  there was nowhere to click it away, because the block is transparent to the mouse by
  design.

- **Two solder traces running side by side are one row in the findings panel, not
  sixteen.** `solder-trace-proximity` fires once per pad *per trace*, so eight pads of
  perfectly ordinary parallel routing put sixteen copies of one sentence in the panel and
  pushed everything else off the bottom — which is how the most valuable rule in the tool
  became the one people scroll past. Gathered by the run now (`C4–J4 · 8 pads`), with
  every pad still there one level down.
  - The rule itself is unchanged, and deliberately: it is a **warning**, not an error —
    nothing is refused and the board is legal — and DRC's output is compared byte-for-byte
    against the reference implementation this port is proved against
    (`test_matches_typescript_golden_drc`). Grouping in the engine was written, measured
    at 8 findings → 4 on `random-09`, and reverted for that reason. The noise was never in
    the engine; it was in the panel.

- **Auto-place stops turning parts for nothing.** The annealer accepts any move whose
  cost delta is `<= 0`, and a rotation's delta is *exactly* zero for every part the cost
  function cannot tell apart turned — one on no net, or one whose courtyard is square. So
  it turned parts for no reason at all: on the `dense` fixture it turned 11, and 5 of
  those cost 0.00 to turn back. That is not free to whoever is holding the iron — every
  rotation is an orientation to get right at the bench and a polarity line in the build
  guide, and a plan reading "11 turned" describes work the tool did rather than noise it
  made. When the placer has no preference, the user's own orientation is now the one
  kept: across eight fixtures and eight seeds, **parts turned went from 46 to 30 with the
  routed cost identical to the last decimal**.
  - Applied to the WINNER only, after `_pick_best` has chosen, and checked against the
    router. Tidying every candidate *before* the choice changes the boards the router is
    shown and therefore which one wins — measured on `dense`, where doing it that way
    left the mean routed cost 31.5 → 35.9 while the best was unchanged.
  - Letting a rotation nudge the anchor at the same time — the obvious fix for a part
    that can only be turned if it also moves a hole or two — was tried and **measured
    worse**: summed mean routed cost 254.1 → 261.0 at half the rotations nudging, 260.0 at
    a quarter, 262.6 at 0.15, with ne555 losing most of it. That result is written down at
    the proposal site so nobody re-derives it.

## [0.5.0] - 2026-08-14

### Added

- **A part can be given a value** (double-click it, or `F2`). This was the one field on
  the document no human could reach: every part the window placed was created with
  `value=""` and nothing could change it afterwards, while an agent on the MCP server has
  been able to pass one to `place_component` since that server existed. `guide._bom`
  groups on exactly this field, so the tool's own build guide printed "Resistor × 4"
  where it meant "10k × 4".
  - The dialog carries **only what `component.update` carries** — reference, value, lock.
    Rotation is a command of its own, and putting it here would make one press of OK into
    two entries on the undo stack for what the user experienced as one edit.
  - The **Parts panel has a value box** as well, applied to each part as it is placed. A
    board is populated in runs — five 10k resistors, then three 100nF — and naming each
    one afterwards through its own dialog is the same work done once per part instead of
    once per run.
- **Right-click menus** on the board, the Nets panel and the findings panel. There were
  none anywhere: everything a part can be told to do lived in the menu bar at the top of a
  window a metre wide, while the part itself was under the pointer in the middle of the
  board. Every menu is built from the **same `QAction` objects the menu bar holds**, so an
  action greyed out in one place is greyed out in the other. Right-click already means
  "finish" inside a board mode, and the guards for that are described in
  `BoardView.contextMenuEvent`.
- **The window remembers its layout** — geometry, dock sizes and positions, board colour,
  the ratsnest, ruler and hatch toggles, and the preferred connection style. All of it
  reset on every launch, and the cost was paid by whoever used the tool most. The 3D panel
  deliberately still starts closed: restoring it open would build VTK's whole pipeline
  during startup to show a board nobody has looked at yet.
- **The build guide, in the window** (`Ctrl+4`). The soldering order is the thing this
  application is *for*, and the only way to see one was to export four files and go and
  find them — so the order the tool had worked out was invisible while the board was being
  designed, which is when it is worth knowing. Picking a step selects its parts on the 2D
  board, brings its holes into view, and moves the 3D assembly slider with it. Closed by
  default and rebuilt only while open, because building a guide runs DRC and LVS.
- **The export offers to open what it wrote**, rather than ending at a line in the status
  bar naming a file in a directory the user then has to go and find.
- **A language menu** (View ▸ Language). The Turkish catalogue has existed the whole time
  and could be selected only by an environment variable or a command-line flag. Applied at
  the next start, and it says so: every label is translated once as the window is built,
  and the widgets a live rebuild missed would be exactly the ones nobody would notice had
  stayed English.
- **Files can be dropped on the window** — a `.perf` to open it (through the same
  unsaved-work guard the Open menu item uses) or a `.net` to import it. Nothing happened
  before, which reads as the application refusing that kind of file rather than refusing
  drops.
- **The findings panel has a filter box**, like the parts and nets panels. A board
  mid-layout carries a hundred proximity warnings, and "show me the errors" is how anybody
  reads a list that long.

- **Copy, paste and duplicate a block of board** (`Ctrl+C` / `Ctrl+V` / `Ctrl+D`). A
  perfboard project repeats itself in a way a PCB does not — eight identical channels,
  the same RC pair at every op-amp — and until now the only way to build the second one
  was to place every part again by hand.
  - **A block is parts AND the copper between them**, placed by one new command,
    `block.place`. Two commands would put a state on the undo stack nobody chose: the
    parts down with their wiring gone, one `Ctrl+Z` from a board that looks finished and
    is not. The copper is validated against a document the new parts have *already*
    joined, which is what lets a pasted lead bend name the part it is a leg of.
  - **JSON on the system clipboard**, not a variable on the window, so a block crosses
    documents and crosses two running copies of the application — which is the "channel 1
    into that other board" case. It is readable, so a block can be pasted into a bug
    report, for the same reason the project file is diffable.
  - **A copy of R1 is not R1.** Pasted parts get fresh references counted from the board,
    and pasted copper carries **no net claim**: copper that kept `net_id` would tell LVS
    the new block is wired to a schematic that has never heard of it. Unclaimed copper is
    also the one kind rip-up and the stale-conductor cleanup both promise never to touch.
  - Three things are deliberately left behind, and each is reported rather than silent: a
    lead bend whose part was not in the selection (it would be a leg of nothing), the
    lock (a pasted part is one you are still positioning), and copper that the offset
    would have pushed off the board.
  - **Duplicate does not touch the system clipboard.** Duplicating a part is a board
    operation; it has no business throwing away what somebody copied elsewhere.

- **Stripboard is a board type this application can actually design on**, rather than a
  string the data model accepted and nothing understood. `board.type` and `strip_axis`
  have been in `model.py`, `persist.py` and the `.perf` format since the first commit, a
  `cut.add` command has existed the whole time, and **nothing read any of it**: the
  connectivity engine did not know a strip joins the holes along it, so a stripboard
  loaded as a pad-per-hole board with a decorative field set.
  - **A cut destroys the copper AT a hole** (`stripboard.py`). That is how a track is
    actually broken — a spot-face cutter or a drill bit turned by hand in the hole, which
    takes the pad with it. The alternative model, a cut *between* two holes, describes a
    knife scored across the track: a real technique, much harder to do reliably at 2.54 mm
    and much harder to inspect, and one that would leave a cut without an address in an
    application where every message is addressed.
  - **Connectivity gained a fourth rule** beside the three it has always had: on
    stripboard the BOARD joins holes, and nobody soldered those connections. Only holes
    something is soldered into take part — a strip physically joins all thirty holes in
    its row, and registering the twenty-six nobody used would put every empty pad on the
    board into a net, which is exactly what the module's existing note says not to do.
    Gated on the board type, which is why fifteen golden fixtures still reproduce byte
    for byte.
  - **The autorouter for a stripboard subtracts before it adds** (`striproute.py`). Two
    pins of different nets on one strip are shorted by the board itself, so the first
    pass is cuts and the second is links; the links go over the COMPONENT side, because
    the solder side is one sheet of parallel copper and a wire laid across it there shorts
    every strip it crosses. Pins it cannot separate — adjacent, with no hole between them
    to drill — are reported by name rather than routed around, because the fix is to move
    a part and that is the user's decision.
  - **The cuts and the links commit as one command** (`stripboard.apply`). Separately,
    one `Ctrl+Z` leaves a board cut apart with nothing linking it, or linked with nothing
    cut — which is a short across two nets, and a state nobody designed.
  - **DRC reports a pin standing in a cut hole** (`cut-track-conflict`), an error for the
    same reason `mounting-hole-conflict` is: the pad is gone, so the board cannot work
    rather than probably will not.
  - **Both renderers draw the strips**, and the 2D view marks each cut. A stripboard drawn
    as a grid of separate pads is a picture of a different board, on a view whose whole
    job is to be checked against the real one.
  - **The build guide cuts first and measures each one.** The cuts are made from the
    copper side with a drill, and once a part is over a hole there is no way back to it —
    so they are phase 0, and each gets a blocking isolation probe, because a cut that did
    not go all the way through looks exactly like one that did.
  - **Board Setup chooses the type and which way the strips run**, and Draw ▸ Cut Track
    (`X`) makes and un-makes cuts by clicking. Not done: the placer does not yet reward
    putting a net's pins on one strip, which on stripboard is most of the design — said
    here rather than left to be discovered.

- **Something now checks what the render looks like** (PLAN.md §10 asks for visual
  regression). The headless run has always produced PNGs and CI has always kept them as
  artefacts, and the only thing asserted about one was that it began with the PNG magic
  bytes — so a render that lost every pad, drew the board inside out or came out blank
  passed the build, and somebody had to open the artefact and look.
  - **Not a pixel diff.** Antialiasing and Qt's own version move individual pixels across
    platforms and this suite runs on three; a per-pixel golden would fail on macOS for
    reasons that have nothing to do with the board, and a test that fails for the wrong
    reason gets switched off. `tests/test_render_golden.py` compares the **mean colour of
    each cell of a 6 × 6 grid** against a checked-in signature: re-rendering the board
    moves it by 0.0 of 255, rendering the other face by 27.5, and rendering it with every
    part and conductor removed by 22.6 — against a tolerance of 3.
  - The first attempt measured how much of each cell was covered in ink and was nearly
    useless: a perfboard is mostly board, so losing every part moved a cell by 2.6 points
    against a tolerance of 2. That is recorded in the file, because it looked reasonable.

- **The window notices when the file changes underneath it** (PLAN.md §9.3). The project
  file is diffable and agent-friendly precisely so that a session which only *writes
  files* still works — and the window was the one participant that did not notice: the
  board on screen went quietly stale and the next save overwrote everything the agent had
  done.
  - **A window with no unsaved edits reloads itself.** One with unsaved edits does not,
    and says so instead: the file and the window have both moved, and only the person in
    front of it can say which is right. Losing somebody's work to a background event is
    the one outcome that must not happen, so **File ▸ Reload from Disk** (`F5`) is the
    manual way to take the file's version.
  - The viewport is left where it was on a reload — somebody watching an agent work is
    looking at a particular corner of the board — and a save does not trigger one, which
    would have thrown away the window's own undo history for nothing.

- **Five MCP tools for the board itself**: `set_board`, `add_mounting_hole`,
  `add_edge_connector`, `cut_track` and `remove_board_feature`. The asymmetry they fix is
  the argument for them: `get_board_info` reported mounting holes and edge connectors that
  nothing could add, and the only route to a different board size, material or type was
  `new_document`, which throws the work away. One delete covers all three kinds of feature
  because they differ only in which list the id is in. Forty-four tools now, against
  PLAN.md §2's "~25, deliberately narrow" — the cap is a decision somebody has to make on
  purpose, and `tests/test_mcp.py` still makes them make it.

- **Measure the distance between two holes** (View ▸ Measure Distance, `Ctrl+M`). It
  reports three numbers because they answer three different questions: **holes across**
  is what a footprint and the build guide are written in, **mm** is what a lead-bending
  jig and a pair of pliers are set to, and **steps** is how much solder trace it would
  take — a diagonal is two steps of copper, not 1.4, because solder crosses the 0.6 mm
  orthogonal gap and not the 1.7 mm diagonal one. The answer follows the pointer, because
  the question is usually "how far to about there". The one tool in the window that
  changes nothing.

- **Go to Part** (View ▸ Go to Part…, `Ctrl+G`) — filters on reference, value and
  footprint together and centres the view on what it finds. Which of the three somebody
  remembers depends on why they are looking: `R37` from a DRC message, `10k` from the
  schematic, `TO-220` from the pile of parts on the bench. On a dense board there was no
  way to answer "where is R37" except to read the screen until it turned up.

### Changed

- **The Turkish translation is complete.** 216 strings were wrapped in `t()` and roughly
  67 were not — including *every* tooltip and all the tree headers, so `--lang tr` gave
  Turkish menu items with English explanations under them, which is the half a user stops
  to read. `tests/test_i18n.py` now checks the direction it could not see before: a
  user-facing string never wrapped in `t()` is not a missing translation, it is not in the
  system at all, so it moved no number and nothing reported it.
  - The catalogue scanner understands **adjacent string literals** as one key, because a
    tooltip lives in the source as three quoted fragments on three lines. Without that,
    wrapping a tooltip both failed the coverage check *and* reported its own catalogue key
    as stale — which is why the tooltips stayed English.
- **The findings panel keeps your place across an edit.** It rebuilt from `clear()` on
  every command, throwing away the expanded groups and the selected row — so working
  through a rule meant re-expanding it after every attempt to fix what the rule was
  complaining about. Groups are restored **by name**, since a rule that gained a violation
  moves down the tree and one that lost its last disappears. Severity now colours the row
  too, in the colours the status bar already uses for the same counts.
- The Nets panel's **"Left" column is now "To route"**. One English key cannot carry two
  meanings in a catalogue whose keys *are* the English strings, and Board Features already
  has an edge called Left. Saying what the number counts is better English anyway.
- **Autorouting a big board is a third faster**, and the interesting part is which third.
  A 100 × 60 board with 60 parts took **6.8 s**; it takes **4.5 s**. Every golden route
  reproduces byte for byte, which is the only reason to believe the change was safe.
  - **The A\* open list was not the problem**, which was worth measuring before trading
    away the differential proof to fix it. `router.py`'s docstring has always said a
    binary heap would change tie-breaking among equal-f nodes and could silently pick a
    different equal-cost path; a profile put the search loop at under a tenth of the time.
    It stays a linear scan, now with the measurement written beside the reason.
  - **The time was in R5'.** Pricing bridging risk into the search — the thing this
    project is organised around — asked `_has_foreign_neighbour` a million times for about
    two thousand distinct questions per route, rebuilding a set of "our" nets on every one
    of them for a value that cannot change while a search runs. Both are memoised on the
    route context now.
  - **And in building `"37,12"` strings**: 15.8 million calls to `geometry.hole_key`, more
    than the search itself cost. `router.py` keys its own sets on `(col, row)` tuples.
    `hole_key` stays the one encoding for everything that crosses a module boundary —
    occupancy, connectivity, DRC — all of which have golden output that must not move.
  - Two tests pin the properties rather than a stopwatch: a timing assertion is a flaky
    test wearing a useful hat.

- **The headless run is its own module** (`ui/headless.py`). It is a program in its own
  right, it shares nothing with the window but the scene it renders, and being importable
  on its own is what lets a test call it without standing up a `MainWindow`. `main.py`
  loses 228 lines, and starting the GUI no longer imports the CLI.

- **Importing a netlist places its parts in one undo step**, which is what the code doing
  it has claimed in its own docstring since it was written. It dispatched one
  `component.place` per part, so taking back a thirty-part import took thirty presses of
  `Ctrl+Z` and every one of them left a half-imported board. It is one `block.place` now.

- **The build guide is a third of the size it was.** `dense.perf` produced a 6378 KB
  `guide.html`; the same board now produces 2070 KB, and nothing was dropped from it.
  - The step images are **JPEG rather than PNG**. They are photographs of a lit 3D scene
    — smooth shading, no flat colour, no sharp text — which is the exact content PNG
    stores worst: 135.6 KB per image against 47.0 KB at quality 82, measured on the 33
    steps of `dense.perf`. Below about quality 70 the compression starts ringing around
    the thin leader lines in the exploded shots, so 82 is where it stopped rather than at
    the smallest number that still looked fine in a thumbnail.
  - **JPEG and not WebP**, which would have been smaller again: `vtkJPEGWriter` is linked
    into VTK, while Qt's WebP writer is an image-format plugin that has to be collected
    into a PyInstaller bundle — and a missing plugin is a failure on the user's machine,
    not on ours. The guide's whole promise is that it opens anywhere, later.
  - **`guide_export` reads the media type off the bytes** instead of naming PNG in the
    data URI. It is inlined into a file with no network behind it, so a picture announced
    as the wrong type is a broken image in the one place nobody can re-fetch it — and the
    renderer's format has now changed once, which is the argument against agreeing on it
    in two places.

- **The printed guide is legible when the browser is in dark mode.** `@media print` reset
  the body colours but not the palette tokens, and browsers drop background colours when
  they print — so on a dark-mode machine every `.meta` line printed pale grey on white
  paper. The print block now redefines the whole palette. This guide is meant to be taped
  next to the board.

- **Ruff is a gate.** It reported 466 findings and did not block, which is the worst of
  both worlds: a permanently red tick is one nobody reads, so it protects nothing while
  looking like it does.
  - **389 of the 466 were two rules that are wrong for this codebase**, and they are off
    in `pyproject.toml` with the argument written at the switch. `E501` fired 235 times at
    a median of 105 characters, almost all of it prose in a comment or a message string —
    which a formatter cannot split either, and ruff's own guidance is to leave line length
    to the formatter. `RUF001`/`2`/`3` fired 154 times and 137 were the dotless **ı** in
    the Turkish catalogue: not a suspicious lookalike of `i`, but a different letter of the
    language the interface speaks. The rest were `ρ` for resistivity and `×` in "5 × 7 cm".
  - **The other 77 were fixed rather than configured away**, including a `zip` that now
    says `strict=False` where it means it, two nested `if`s that read better as one, and
    an `int(round(...))` that was rounding an int.
  - **Four were fixed by hand because the automatic fix made the code worse.** `RUF005`
    rewrites `[a] + b` as `[*a, *b]`, and on a multi-line constructor call it does that by
    inlining the whole thing onto one 200-character line — which only looked acceptable
    because `E501` had just been switched off. The same edit made by hand is an
    improvement; made by the tool it was vandalism with a green tick.
  - **`UP040` would have broken the application silently, and the suite caught it.**
    Rewriting `X: TypeAlias = Literal[...]` as `type X = Literal[...]` is correct for 32
    of the 33 aliases and wrong for the four that are read at RUN time: `get_args` returns
    an empty tuple for a PEP 695 alias, so `BoardMaterial`, `BodyArchetype` and
    `ConductorKind` stopped listing anything and three completeness tests started
    asserting that an empty set equals an empty set. `RoutingStyle` was worse — MCP
    validates an agent's requested style against `get_args(RoutingStyle)`, so every style
    would have been refused, by a check that raises nothing. All four keep the old
    spelling with the reason written above them.
  - **The linter is pinned to a minor version.** An unbounded dependency took this project
    apart twice this morning; a linter is the same hazard in a smaller way, since rules
    arrive with releases and a gate that fails on a tree nobody touched is a gate people
    switch off.
  - **`ruff format` still is not adopted, and making the linter a gate nearly adopted it
    by accident.** The same job also ran `ruff format --check`, which had been failing
    quietly under `continue-on-error` for as long as it existed; removing that flag turned
    "41 files would be reformatted" into a failed build, deciding the exact question the
    comment beside it says is not being decided. It reports now and does not block. The
    number is worth watching; it is not worth watching from behind a red tick that means
    something else.

- **CI runs all three platforms on every push**, which is what `ci.yml`'s own condition
  said to do on going public: standard runners are free on public repositories, so the
  metered-minutes trade-off it encoded stopped applying. The first full matrix that ran
  under the old rule is the argument for not restricting it again — it found a VTK abort
  on Windows and two footprint goldens off by a ULP on macOS arm64, neither visible on
  Linux, both an ordinary edit away from coming back. "Seen before a release" turns out
  to be a weak property when a release is where they were seen.

### Fixed

- **Exporting a build guide on a machine with no OpenGL killed the application**, and the
  code that was supposed to prevent it could not run. Both export paths wrap the render in
  `except Exception` and fall back to a picture-less guide — the promise that a guide
  without illustrations is still a complete guide — but VTK does not raise when there is
  no context behind an offscreen window. It ends the process. On a virtual machine, a
  remote desktop session or an old driver, **File ▸ Export Build Guide** took the window
  down with every unsaved edit in it, and the handler for exactly that case never
  executed. 0.4.0 shipped with this; the release notes named it as unfixed.
  - **A crash cannot be caught where it happens, so it is spent where it costs nothing.**
    `view3d.offscreen_gl_available()` opens a 16 × 16 offscreen window in a **child
    process** and reports by exit status. One spawn per run, cached — the answer cannot
    change while the application is open — and about 0.9 s.
  - **A frozen build has no separate Python to spawn, so it probes by running itself.**
    `sys.executable` is the application, and `--probe-offscreen-gl` is answered before Qt
    is touched. That is not a documented option and is not meant to be used by hand; it
    exists because the installed build is exactly where this has to keep working, and the
    Windows release job now runs it that way on a runner with no GPU.
  - **Three consumers, one answer**: the MCP `generate_guide`, the GUI's export, and
    `--headless`, which now prints *"3D SKIPPED: no offscreen GL context on this machine"*
    and writes everything else rather than stopping at the first stage that needs a
    graphics driver. The suite asks the same function, so a test skips exactly where the
    application would have declined to render — rather than the two disagreeing about what
    the machine can do.
  - Both CI workflows are held to the exit status again. The Windows steps had been
    allowed to fail while this was outstanding, which meant the one runner most likely to
    show a real Windows fault was the one whose result was being ignored.

- **A machine-wide installer was putting its shortcuts in one person's profile.** Found
  by installing v0.4.0 on a real desktop, which is a thing that had never been done: CI
  unpacks the bundle and asks the binary its version, and the installer around it had only
  ever been *built*. It installs into `$PROGRAMFILES64` under `RequestExecutionLevel
  admin`, and `$SMPROGRAMS` / `$DESKTOP` default to the **current** user — which under
  elevation is whoever answered the UAC prompt. Install for a standard user from an
  administrator account and every shortcut lands in the administrator's profile and none
  in the profile of the person who will use the program. `SetShellVarContext all`, in the
  install and uninstall sections both.
  - **And its uninstall entry was in the 32-bit registry.** `makensis` produces a 32-bit
    installer, so `HKLM\Software` is redirected through WOW64: a 64-bit application in
    `Program Files` was registering itself where 32-bit applications live. Add/Remove
    Programs reads both views so it still appeared, which is why nothing looked wrong —
    but every inventory tool and script that reads the 64-bit view saw nothing.
    `SetRegView 64`.
  - **Both fixes have to look backwards.** Every v0.4.0 install in the world recorded
    itself in the 32-bit view with per-user shortcuts, so the next installer searches both
    registry views for a previous version and clears both shortcut contexts. Without that
    it would find nothing to remove and unpack itself over the bundle it is replacing —
    the exact failure that block exists to prevent.
  - What did work, end to end and on the first try: silent install in 21 s, 522 MB across
    1008 files, the `.perf` association (double-clicking a board opened it in the installed
    build), the Turkish Start-menu entries the machine's locale selected, the full headless
    pipeline out of `Program Files` including 29 rendered step images, and a silent
    uninstall that left nothing behind — no files, no registry keys, no shortcuts.

- **The release ritual's own last step failed the tests that enforce it.**
  [docs/RELEASING.md](./docs/RELEASING.md) step 4 opens the next cycle by putting the
  `.devN` suffix back on and leaving an **empty** `## [Unreleased]` heading — and
  `test_development_builds_have_an_open_unreleased_section` then failed the whole suite,
  because it also demanded that section have entries in it. Nothing has accumulated
  towards a version opened a minute ago; that is what opening one means. The
  contradiction stood through three versions because reaching it requires finishing a
  release, and 0.4.0 is the first release this project has actually completed. The test
  now checks the half that cannot be satisfied by forgetting to write anything down —
  that a development version is not describing a version which already shipped — and the
  release side still refuses a closed section with no entries, and a released build whose
  section is not the newest.

## [0.4.0] - 2026-08-14

### Added

- **Installers, on all three platforms, from one PyInstaller spec.** Pushing a `v*` tag
  builds a Windows installer, a Linux AppImage and a macOS disk image, smoke-tests each
  one by unpacking it and asking the binary inside what version it is, and attaches them
  to the release. Nothing has been tagged yet, so nothing has been published.
  - **The tag is checked against the source rather than trusted.** A `v0.4.0` tag on a
    tree that still says `0.4.0.dev0` publishes an installer that disagrees with its own
    file properties, and nothing downstream would notice — so the workflow refuses that,
    refuses a version that still carries a `.devN` suffix, and refuses one with no
    `CHANGELOG.md` section. The release notes are that section, so the two cannot say
    different things about what shipped.
  - **Nothing is code-signed**, and the release notes say so along with the click-through
    each platform needs. A Windows EV certificate is ~$300/year and Apple notarization
    $99/year (PLAN.md §12). The macOS bundle is signed *ad-hoc*, which is not a trust
    decision — it is the minimum Apple silicon will execute at all.
  - Ubuntu 22.04 and macOS 15 are pinned rather than `-latest`: a PyInstaller bundle
    carries Python and Qt but links against the host's glibc, and glibc is forward
    compatible only, so a 24.04 build would require 2.39 and rule out Debian 12 and every
    enterprise distribution still in service.
  - The Windows installer speaks **English and Turkish**, because the application does,
    and an installer that could only speak English would be the one part of the product
    that does not. All three platforms claim `.perf`, so double-clicking a board opens it.

- **Four example circuits, each shipped as both the netlist and the finished board.**
  There was one netlist and no board. `examples/` now carries the NE555 astable, an LM317
  adjustable supply, a one-transistor guitar booster and an Arduino I/O shield — the
  `.net` a schematic tool exports, and the `.perf` that importing, placing and routing it
  produces.
  - Chosen for what they make the tool say rather than for variety. The LM317 is a
    **TO-220**, so `heat-proximity` has a hot part to measure from, and that board carries
    the set's one `solder-trace-proximity` warning — R5' doing its job and becoming a
    measurement checkpoint. The booster is on **FR-2**, so the guide drops the iron 30 °C
    and `pad-lifting-risk` can fire at all. The shield is two headers, which is where lead
    bends and short traces do nearly all the work.
  - `tests/test_examples.py` asserts on every commit that all four load without warnings,
    round-trip byte-identically, match their schematics under LVS and carry no DRC error.
    A broken example on the front page is worse than no example.

- **An application icon**, drawn in code by `tools/make_assets.py` and committed as a
  `.png` and an `.ico` — because unlike the toolbar, an installer and a `.desktop` entry
  need real files to point at. Every colour comes from `ui/boardcolors`, so the mark is
  the same green and the same gold as the board in the editor.

- **A demo animation of the build order** (`tools/make_demo.py`), generated by playing the
  guide back through `document_at_step` — the same function behind the 3D panel's assembly
  slider, so it cannot show an order the guide does not actually prescribe.

- **Copper on the face you are not looking at is hatched.** `View ▸ Hatch Copper on the Far
  Side`, on by default. The board is opaque: a solder-side trace drawn solid while you are
  looking at the component side says *this is in front of you*, which is exactly the
  misreading `_paint_body_shadow` already exists to prevent for part bodies — and the one
  that gets a board soldered on the wrong face. A conductor and a part now say "I am on the
  other side" the same way, in the one visual word this application already had for it.
  - **Stroked into a fillable shape rather than dashed.** A dash already means a top jumper
    in `CONDUCTOR_STYLE`, and giving one mark two meanings costs more than it saves. The
    outline around the hatch is what keeps a run traceable end to end at low zoom, where a
    0.9 mm trace is a few pixels wide and hatching alone cannot read.
  - **The joints stay solid.** Where a conductor is soldered down does not change with the
    face you look from — the hole goes through the board — and it is what someone counts
    pads against while tracing a run. A test pins that a hatched trace still marks every
    hole it contacts.
  - The hatch brush carries the inverse of the painter transform, so it holds its spacing on
    screen while the board zooms instead of turning solid zoomed in and vanishing zoomed out
    — the same correction the body shadow needs, for the same reason.
  - Off is a real option, not a concession: someone tracing a dense solder side may simply
    want to see it plainly. On is the default because the default has to be the reading that
    cannot mislead.

- **The router can try every style and keep the best.** `Route ▸ Preferred Connection ▸
  Try each and keep the best`, `style: "best"` over MCP. Picking a routing style meant
  guessing — before seeing a single route — whether this particular board comes out better
  with solder or with wire. Planning is pure and a plan is cheap, so the tool can stop
  guessing and measure: it routes the board once per style and keeps the one that is least
  work to build. Costs about two ordinary routes (607 ms against 273 ms on the NE555
  fixture), because `balanced`'s own rip-up passes are the slow ones.
  - **It does not compare costs, and that is the whole trick.** Each style's plan carries a
    `total_cost` quoted in that style's own currency: the `wire` table prices a solder step
    at 4 and an insulated wire at 6, so its plans are cheap *by its own definition of
    cheap*, and `min(total_cost)` would pick wire on every board ever. The comparison is on
    physical facts instead — traces, wires, millimetres of wire, holes at R5' bridging
    risk — which mean the same thing whichever table produced them. A test asserts
    `score_plan` never mentions `total_cost`.
  - **An unrouted connection is a gate, not a term.** A plan that leaves one can never win
    on being tidier elsewhere, however large the gap: PLAN.md §13 names "it routed most of
    it and left four connections" as the trap every previous perfboard autorouter fell into.
  - **A wire costs more to build than a trace**, and by a fixed amount before a single
    millimetre exists — measure, cut, strip, tin, dress, solder twice. The first version of
    this scoring priced them the same, which undercharges the one primitive with real
    preparation behind it and makes every comparison meaningless.
  - **Every loser is kept and reported**, with its measurements, in the status bar's tooltip
    and in `comparison` over MCP. The winner is chosen on an exchange rate between wires and
    bridging risk that the user is entitled to disagree with, and they cannot disagree with
    numbers they were never shown — so all four styles stay pickable by hand.
  - Ties fall to the earlier style tried, so `balanced` keeps its place and the sweep
    reduces to today's behaviour when nothing beats it. On both the NE555 and dense
    fixtures, nothing does.
  - Headless prints the whole table, so a change to any cost table shows up in CI as a
    different winner rather than as a silently different board.

- **Resistors wear their colour code, in both views.** A resistor is the commonest part on
  almost any board and every one of them was an anonymous beige blob — so *"is the 10k in
  the right place"* could not be answered by looking, which is the one job the 3D view has.
  The bands are decoded from `ComponentInstance.value`, which is already in the document,
  so nothing new is stored and the bands cannot disagree with the netlist.
  - **It never guesses.** A wrong band is worse than no band: somebody would read it and
    fit the wrong part. The parser understands the way schematics actually write a
    resistance — `470`, `470R`, `4R7`, `10k`, `4k7`, `2.2k`, `2M2`, `1kΩ`, where the unit
    letter stands in for the decimal point — and returns nothing at all for anything else.
    `100nF`, `10uH`, `2A`, `NE555` and dense.perf's placeholder `v12` all decode to no
    bands rather than to a plausible resistance, and that is the load-bearing test.
  - **A diode is not a resistor**, though they share the `axial-cylinder` archetype. A
    polarized axial body keeps its cathode stripe and is never banded, the same split
    `style_for` already makes.
  - Both views read `bodies.resistor_bands`, so the editor and the 3D view cannot print
    different parts. The library icons still draw three generic bands, and correctly: that
    list shows footprints, which have no value to decode — it is a picture of *a resistor*,
    where the board is a picture of *a 10k*.

- **Parts are lit like the material they are made of.** `BodyStyle.metallic` and
  `BodyStyle.lens` were documented as shading hints for both renderers and read by almost
  neither — the HC-49 crystal, the one part in the registry that is literally a metal can,
  hardcoded its own metal shading while carrying the flag that says so, and no LED was ever
  lit as a lens. Two sources of truth for one fact, in the module that exists to prevent
  exactly that. `bodies.surface_for` is now the single answer, and both views ask it.
  - The 2D view gained a highlight swept across the short axis of a body, because that is
    the direction a cylinder curves in. A flat fill is what made every part read as a
    sticker printed on the board rather than an object standing on it.
  - A LED now looks lit, a crystal can looks like metal, and a DIP still looks like matte
    plastic — which is most of what makes a rendered board look like a board.

- **A solder run reads as copper again.** Each joint gained a thin darker rim and, close
  in, a small highlight off its top-left. At 2.54 mm pitch a run of beads brighter than the
  trace beneath them merged into one lumpy caterpillar, so the eye read a necklace rather
  than a length of copper soldered down at every pad. Each joint is individually countable
  now — which is what somebody tracing the run against the real board is doing — while the
  trace itself carries the line. The bead-per-pad distinction is untouched: it still comes
  from `model.contacts_every_path_hole`, and a wire still gets a fillet at its two ends and
  nothing in between.

- **Two clicks join two pins.** `Net ▸ Connect Two Pins` (C, and the first button on the
  toolbar) is the netlist reduced to what a person is actually doing: pointing at two legs
  and saying *those* go together. Click one pin, click another, and they end up on the
  same net — an existing one if either pin is already on it, or a new one named `N1` for
  you if neither is. Declaring a net, filling it and then routing it is still the honest
  model, and it was also four steps deep in two menus before a single pin could be joined
  to anything.
  - It produces exactly the documents the long way round does: one command per pair, on
    the same bus, undoing one pair at a time.
  - **Both pins already on different nets is refused**, naming both. Merging two nets is a
    change to the circuit, and not one a two-click tool may make on its own.
  - The tool stays armed, because a board is a list of connections rather than one, and a
    refused pair clears the half-made connection — otherwise the next click joins something
    the user has stopped thinking about.

- **The parts library has pictures of the parts.** Sixty-one footprints were sixty-one
  lines of grey text, which is a poor way to answer the question people bring to that
  panel: *which of these is the fat blue one with a stripe*. Every row now carries a small
  colour drawing — a beige resistor with bands, a dark blue electrolytic with its polarity
  stripe, a black DIP with its pin-1 notch, a red LED with one lead longer than the other.
  - **The colours are not chosen here.** Every one comes from `bodies.style_for`, the same
    fill, edge and accent the 2D board and the 3D view draw that part with, so picking a
    part from the list and finding it on the board is recognition rather than reading. A
    second palette would have drifted from the first the moment either was touched.
  - The view is per archetype and deliberately not the board's top-down one: a resistor is
    recognised side-on by its bands and a DIP from above by its notch. This list is about
    the part in the drawer; the board beside it is what shows the footprint.
  - A test fails if the model gains an archetype this cannot draw, because a blank row in
    a list of pictures reads as breakage rather than as a missing icon.

- **A toolbar with pictures on it.** Every tool is now on the bar — connect, new net, all
  five conductor kinds, auto-place, autoroute, rotate, mirror, delete, flip, ratsnest, 3D,
  fit — each with an icon and a short label under it. The old bar was eleven identical grey
  rectangles of text that had to be read left to right every time, which is how the tools
  ended up being hunted for in the menus, which is the thing a toolbar exists to prevent.
  - **The icons are drawn in code** (`ui/icons.py`), from the same palette as the rest of
    the chrome, so they cannot fall out of step with the window and there is no asset
    directory, resource system or licence to track.
  - **The four conductor icons share one drawing** and differ only in what runs between the
    two pads — a solid bar for solder, a thin line for bare wire, a sleeved line for
    insulated, an arc that lifts off the board for a top jumper. That difference is what
    this application is about, so it is what the icons are built around.
  - Buttons carry a short label and menus keep the full wording (Qt draws `iconText` on a
    toolbar and `text` in a menu), without which sixteen tools at menu length run off the
    end of a 1600 px window and half of them end up behind an overflow arrow.

- **The window now says what state it is in.** Placing, drawing and picking pins each arm
  a mode in which a click means something other than what it usually means, and the only
  place any of them said so was the status bar — the bottom edge of a window a metre wide,
  while the cursor is in the middle of the board. A mode nobody can see is
  indistinguishable from an application that has stopped responding to clicks.
  - **A banner over the board** names the armed mode and both ways out of it ("Adding pins
    to GND: U1.8, C2.2 · Enter or right-click finishes, Esc cancels"). It is derived from
    the scene on every change rather than remembered, so it cannot disagree with what the
    next click will actually do, and it is transparent to the mouse — an overlay that ate
    the click it was describing would be worse than no overlay.
  - **An empty board says what to do with itself.** The application opens on a blank
    5 × 7, and every route, check and export needs something on it first; a blank viewport
    under a full menu bar is the one screen where a person cannot tell a tool that is ready
    from one that is broken. It withdraws as soon as a part lands or a mode is armed.

- **Recent files, and a toolbar you can save and undo from.** `File ▸ Open Recent` keeps
  the last eight boards across runs, skipping any that have since moved — a perfboard
  project is worked on across evenings, and hunting the same file out of a tree every time
  was friction the application was adding for no reason. Save, Undo and Redo joined the
  toolbar, and **undo and redo now grey out** when there is nothing behind or ahead: the
  bus has always known, the window simply never asked, so an undo at the bottom of the
  stack looked exactly like one that worked. Undo's tooltip names the command it would
  take back.

- **`Help ▸ Keyboard Shortcuts…` (F1), read off the real menus.** A hand-kept shortcut card
  goes stale the first time an action moves, and a stale card teaches something that no
  longer works, so this one is generated from the menus themselves and cannot describe a
  binding the application does not have. It also lists the board gestures — middle-drag to
  pan, right-click to finish a run, arrows to nudge a part a hole at a time — which are on
  no menu at all and were previously discoverable only by reading the source. A test fails
  if two actions ever claim one binding.

- **Panel ergonomics.** A filter box on the Nets panel that matches pins as well as names,
  because half the time the question is "what is U1.3 on" rather than "where is GND"; full
  part names in a tooltip where the dock elides them; a wider parts column and a shorter
  DRC panel, which was opening a quarter of the window tall to show four rows of a clean
  board.

- **A netlist you can write yourself, without KiCad.** `netlist.import` was the only way
  a net could ever enter a document, which quietly made a schematic capture package a
  prerequisite for the whole tool: with no net there is no ratsnest, and so nothing for
  autoroute to route, nothing for LVS to check and no continuity tests in the build
  guide. Nobody opens KiCad to wire four parts on a scrap of perfboard. Five commands —
  `net.add`, `net.update`, `net.delete`, `net.connect`, `net.disconnect` — put the same
  intent in by hand, and import still replaces the netlist wholesale because that is
  what re-exporting a schematic means.
  - **You click the pins, rather than typing their names.** "New Net…" asks for a name
    and a class and then arms a mode over the board: every click adds the pin in that
    hole, right-click or Enter finishes, and the whole session lands on the history as
    one `net.connect`. On a perfboard a pin *is* a hole you can point at, so a dialog
    listing "U1.8, U1.7, C2.2" would ask the user to do a translation the board is
    already doing for them. Every refusal the command would make is made per click
    instead — an empty hole, a pin already listed, a pin another net holds — because a
    session that collects five pins and then bounces the batch for something done four
    clicks ago is worse than no help at all.
  - **The Nets panel became an editor.** Each net now lists its pins as rows underneath
    it, which is what makes a pin selectable and so removable; expansion survives the
    rebuild that follows every command, so a net opened to take a pin off does not shut
    as the pin comes off.
  - **A pin belongs to exactly one net**, so claiming one another net holds is refused
    and the message names the holder, rather than the pin being silently moved out of a
    net the command never mentioned. A pin naming a part that is not on the board yet is
    *allowed*: declaring the circuit and then placing what it asks for is a real order of
    work, it is what importing a netlist does, and the ratsnest already reports those as
    unresolved pins.
  - **Deleting a net leaves its copper alone** and releases the `net_id` claim on it in
    the same step — a reference to a net that is gone is exactly what commands exist to
    prevent. That copper becomes indistinguishable from hand-drawn work, which is
    precisely what re-route and the stale-conductor sweep both promise never to touch:
    with the intent gone there is nothing left to route it against.
  - **`current_a` and `voltage_v` finally have a way in.** No netlist format carries
    them, so DRC's current-capacity rule, its creepage rule and the wire gauge on the
    build guide's cut list have been silent since they were written. The net dialog and
    `update_net` are their only route into a document.
  - **Five MCP tools** (`create_net`, `connect_pins`, `disconnect_pins`, `update_net`,
    `delete_net`), which is the largest single addition the server has taken and is
    argued at length in its module docstring: an agent could place parts, draw copper and
    route, but could not state the intent all three are measured against.

- **The last two DRC rules, which are the two a top-down view cannot see.** PLAN.md
  §5.2's table had eleven rows and nine of them were implemented; the missing pair
  (rule 8, height and envelope, and rule 9, heat proximity) were both missing for the
  same reason, which is that from directly above — every view a 2D editor can offer — a
  20 mm TO-220 and a 2.3 mm resistor look identical. This is PLAN.md §8.4's first
  functional justification for having a third dimension at all, and it is now a rule
  rather than a picture.
  - **`heat-proximity`**: a TO-220 or a relay sitting within 12 mm of an electrolytic,
    which loses roughly half its rated life for every 10 °C it runs hotter. The
    placement optimiser has priced this since it was written and DRC said nothing, so
    auto-place moved parts apart for a reason the user was never told, and a board
    placed by hand got no warning at all. Which parts run hot, which mind, and how close
    is too close now live in `model.py` and both modules read them.
  - **Measured between bodies, not anchors** — and the placer was changed to match. An
    anchor is pin 1, which on a TO-220 is one end of a 10 mm tab and on a DIP is a
    corner. Rotating a TO-220 180° swings its body to the other side of an anchor that
    has not moved, and the old measure reported the same distance for two placements
    that differ by a centimetre in the only way that matters. There is now one number
    with two consumers, and a test that fails if they drift apart.
  - **`component-too-tall`**, against a `heightLimitMm` the document now carries — the
    clear height inside the case, set from **File → Board Features…**, from the
    `height-limit.set` command, or from MCP. Silent until one is declared, which is the
    honest default: with no case chosen there is nothing to be too tall for. The build
    guide's own note stops guessing when the real number exists — it used to say "10 mm
    or over, check it clears anything meant to go over the board", and now says what
    will not fit.
  - **`jumper-under-body`**, a top-side jumper that has to run beneath a part. The
    router has always refused to lay one and asks `occupancy.body_covers` to decide;
    DRC did not know the rule existed, so **moving a part on top of an existing jumper
    was completely silent** — the copper was legal when it was laid and nothing looked
    at it again. A warning rather than an error, because it is buildable: a wire
    threaded under a DIP socket is ordinary practice. What it is not is buildable in any
    order, which turned out to matter — see below.
  - Only holes strictly *between* a jumper's ends count. For a DIP, an electrolytic or a
    TO-92 the body's bounding box covers its own pin holes, so counting the ends would
    flag every jumper that lands on a part. That makes the rule a strict subset of the
    router's guard, which is the right direction: DRC never objects to copper the router
    was willing to lay.
- **`check_heights`** and **`set_height_limit`** on the MCP server, taking it to 33
  tools. `check_heights` is named in PLAN.md §9.2 and answers what neither render tool
  can: how tall the build stands, tallest part first, whether or not a limit is set —
  because "what decides the enclosure height" is a question worth asking before there is
  an enclosure. Parts whose footprint is unknown are named rather than skipped, so an
  empty `over_limit` cannot be read as "everything was measured".

- **The board can now be described as the ones people actually buy** — three features
  that a bare grid of round pads cannot express, added together because each of them
  changes what the other layers say.
  - **Oblong pads** (`board.padShape` / `padLength` / `padAxis`). Not cosmetic: the R5'
    bridging risk this whole tool is organised around is a function of the gap between
    one pad's edge and the next, and an oblong pad has **two** such gaps. At 2.54 mm
    pitch a 2.25 × 1.9 mm pad leaves 0.29 mm down a column and 0.64 mm along a row — so
    a solder trace one way is easy to make *and easy to make by accident*, and the other
    way is neither. `geometry.copper_gap_mm` measures it per pair, DRC's proximity
    message quotes the direction it found, and the build guide's preparation phase says
    which way the board favours before a single joint is made.
  - **The addresses printed on the board** (`board.labels`), the `A`..`Z` / `01`..`22`
    legend these boards carry. It is the same address space the guide, DRC and the MCP
    tools already speak, so a builder reads "C7" off the copper instead of counting holes
    from a corner — and the guide's phase 0 stops telling them to mark A1, because the
    board already has. Drawn in 2D, in 3D and on the 1:1 PDF that gets taped to the board.
    Printed row numbers may be zero-padded (`rowDigits`), which is typography and not a
    different numbering: `A07` is still rejected as an address.
  - **Mounting holes and edge-connector fingers** (`mountingHoles`, `edgeConnectors`),
    with `mounting-hole.add` / `.addMany` / `.delete` and `edge-connector.add` / `.delete`
    on the same bus as everything else, and a **File → Board Features…** dialog.
    Four corner holes go in as one command, so one Ctrl+Z does not leave three drilled.
- **`board.borderXMm` / `borderYMm`**, substrate beyond the usual half pitch. It exists
  because the legend has to be printed *somewhere*: half a pitch past the outer holes
  leaves 0.32 mm of bare board at 2.54 mm pitch with 1.9 mm pads, which is not room for a
  character, and the boards being modelled are physically wider at the edge for exactly
  that reason. **Two numbers, not one**: a 5 x 7 cm board carries about 2.1 mm at the
  sides and 4.5 mm top and bottom, and a single figure puts the 1:1 printout millimetres
  out on one axis — on the printout that gets taped onto the board.
  `geometry.board_edge_margin_mm` is the one place that says how much substrate is
  outside the grid; `hole_span_mm` is deliberately untouched, so mirroring to the solder
  side still lands hole 0 on hole *cols-1*.
- **The boards you can actually buy**, as presets: `2 x 8` through `20 x 30 cm` in the
  two families they are sold in, picked from **File → Board Setup…**. Perfboard is bought
  as "a 5 by 7" and never as a hole count, so the preset is keyed on the advertised size
  and the grid is what fits inside the printed border — which is why a 4 x 6 is 20 x 14
  and not the 15 x 23 that dividing by the pitch suggests. The border is then *solved*
  from the two, so the outline is the advertised size to the tenth of a millimetre.
  - **A preset is a product, not a grid size.** The green double-sided board arrives with
    its printed legend, oblong finger strips down the two edges that have room for them,
    and a screw hole in each corner sitting in the border; the orange phenolic one
    arrives with none of that, copper on one face and round pads throughout. Applying one
    is a single `board.applyPreset` — board, fingers and corner holes are one decision,
    and four commands would put four entries in the history and leave a board describable
    as a product nobody sells partway down the undo stack.
  - Which two edges carry the fingers is **derived from the border**, not named: the
    answer flips with the aspect ratio, and a named pair puts the strip down the cramped
    side of a portrait board.
- **Single-sided boards** (`board.singleSided`) — the cheap brown/orange phenolic kind.
  Copper on the solder side only: the component side is bare substrate with drilled holes
  and nothing to solder to, which is most of what makes those boards look and behave
  differently from the double-sided FR-4 ones. Both renderers draw the holes on that face
  and no pads, rather than the blank slab that skipping the grid entirely would give.
- **`edgeConnector.insetMm`**, bare substrate between a finger's outer end and the board
  edge. Zero is a true card edge, where reaching the edge is the point; anything else is
  what the prototyping boards do — the elongated pads stop short, and the strip left
  outside them is where the row numbers are printed. Without it the fingers swallow the
  whole border and the legend has nowhere to go, which is exactly what the first attempt
  did.
- **`mountingHole.offsetXMm` / `offsetYMm`**, so a corner hole can sit in the border
  instead of on the grid. That is where every real board puts them: the copper is
  untouched and the screws go outside it. Pinned to a grid position, a mounting hole
  reports four pads destroyed that are perfectly intact. Still addressed by the nearest
  hole, so "the hole outside A1" is something a builder can still find.
- Two DRC rules for mounting holes. **`mounting-hole-conflict`** is an *error*, and the
  only rule in the file that is: every other one describes a board that will probably
  fail, while this one describes a board that cannot work — there is no pad there to
  solder to. A 3.2 mm bore reaches 1.6 mm out and the neighbouring pad's near edge is
  1.59 mm away, so an M3 hole takes the copper off its four orthogonal neighbours as well
  as its own, which is not something anyone notices before the iron is hot.
  **`mounting-hole-clearance`** is a warning: the board is buildable, the screw just
  cannot be fitted without pressing on a part.
- `scenetext.draw_physical_label`, the exact opposite of `draw_label` and needed
  alongside it. An annotation this program adds should hold its size as the board zooms;
  ink printed on the board should not, and has to come out 1.2 mm on the 1:1 export. Both
  exist because asking for a millimetre-sized font directly gets a fraction of a point,
  which some font engines decline to draw at all while reporting no error.

- **The placement optimiser** (PLAN.md §6.3, `placer.py`): seeded simulated annealing
  over translate/rotate/swap, with a cost of HPWL + rail alignability + courtyard
  overlap + pin collisions + off-board pins + edge-seeking connectors + heat proximity.
  Deterministic — same document and seed, same board. Reachable from **Place →
  Auto-place Board** (Ctrl+Shift+A), which shows what it found and what it bought before
  moving anything, and **Try Another Arrangement**, which advances the seed.
  - Candidates are chosen by **routing** each one rather than by trusting HPWL. Measuring
    is what settled it: on NE555 one candidate with 152 mm of HPWL routes for 191 while
    another with 145 mm routes for 209, because half-perimeter cannot see that a shorter
    net crosses three others. The cheap heuristic searches, the expensive truth decides.
  - On the fixtures: NE555 5 → 3 insulated wires (routing cost 202 → 151); the same
    circuit from a grid import 7 → 3 with 2 unroutable connections becoming 0; `dense`
    3 → 0 and its 6 courtyard overlaps cleared; `sparse` 2 → 0.
- `component.moveMany`, so a whole placement is one undo step — the counterpart of
  `conductor.addMany`. All-or-nothing, and it refuses a locked part, an off-board anchor
  or the same component twice.
- Headless mode reports a dry-run placement, so CI has a number that moves when either
  the placer or the router changes.
- **The soldering guide** (PLAN.md §7, milestone M5, `guide.py` + `guide_export.py`) —
  the thing the project exists to produce. Nine phases in build order, a step per part
  with its hole addresses, lead-bend pitch and orientation, a step per connection with
  its path, length and estimated resistance, a wire cut list, a spine list and a BOM.
  **File → Export Build Guide** (Ctrl+B) writes four files; headless mode writes them too.
  - **Verification checkpoints**, which is the part no competing tool has. Continuity
    comes from the schematic's own nets and lands in the phase that finishes each net.
    Isolation comes from DRC: every R5′ proximity warning — a solder trace running
    0.6 mm from another net's pad — becomes a specific probe, so the risk the tool
    predicted and the measurement the user performs come off one list. Long runs get an
    end-to-end resistance expectation computed from the same model DRC prints.
  - Polarity is read from the registry's **pin names**, not from a convention about
    pin 1, because no one convention covers an electrolytic (pin 1 is `+`), an LED
    (pin 1 is the anode) and a diode (pin 1 is the cathode) at once.
  - The HTML is one self-contained offline file with tickable steps and progress in
    `localStorage` — no CDN, no fonts, no network, so it still opens from a USB stick on
    a phone in five years.
  - Anything the guide cannot cover — no netlist, an unknown footprint, an open net, a
    DRC error — is reported as a warning rather than producing a quietly shorter guide.
- `drc.trace_electrical` is public, so the guide and DRC rule 9 quote one resistance
  model rather than two.
- **The MCP server** (PLAN.md §9, milestone M6, `perfboard_studio.mcp`): 31 tools over stdio or
  streamable HTTP, driving the same command bus the GUI does, so an agent's edits undo
  the same way and land in the same journal. `python -m perfboard_studio.mcp`, or
  `perfboard-studio-mcp`. Setup and the full tool list are in [docs/MCP.md](./docs/MCP.md).
  - Holes are addressed as `C7` everywhere — there are no raw coordinates in the API,
    and a test enforces it.
  - A refused command comes back as data with a code, not as an exception; only
    malformed input raises, and the message names what would have worked.
  - `BoardSession` holds every operation and imports no MCP at all, so the tools are
    tested by calling them — a test that stands up a stdio server tests the transport.
  - `examples/ne555-astable.net` ships as something to import, and the end-to-end test
    takes a blank board through import → place → optimise → route → verify → guide with
    7/7 nets matched, 0 opens, 0 shorts, 0 DRC errors and no guide warnings.

- **Rip-up and re-route** (`autoroute.plan_reroute`, `conductor.replace`,
  **Route → Re-route Everything** / **Re-route Nets of Selection** (Ctrl+Alt+R), and the
  `reroute` MCP tool). Autoroute only *adds*, which is right for finishing a board and
  wrong after a part has moved: the copper laid for the old position still joins the
  right pins, so it is neither stale nor floating nor redundant, and routing again puts
  more copper beside it. Measured on the NE555 fixture — 14 conductors routed fresh, 16
  after moving one resistor and autorouting again, none of them removable without
  disconnecting something, and 14 again after a re-route. Ctrl+R now notices when a net's
  parts have moved since it was routed and offers to re-route it instead.

- **Nothing is lost by closing the window.** There was no `closeEvent` and no notion of
  a modified document, so the X button silently discarded the work. Save / Discard /
  Cancel on close, open and new, a bullet in the title bar, and **File → New Board**,
  which did not exist at all — the only way to start a board was to quit and relaunch.
- **File → Board Setup** — the first thing anywhere able to reach `board.set`, which was
  unreachable from the GUI and MCP alike, so the grid was frozen at 60×40 FR-4 unless
  you hand-edited JSON. The material matters: it sets the iron temperature and dwell the
  build guide gives, and DRC's pad-lifting rule only fires on FR-2/FR-1 — the cheap
  phenolic most perfboard is actually sold as.
- **A Draw menu**, reaching `conductor.add`, which had existed since the first commit
  with nothing able to call it: on a perfboard tool there was no way to run a wire or lay
  a solder trace by hand. A wire is two clicks; a trace is a chain ending in Enter. The
  preview refuses a diagonal step on a trace visibly rather than ignoring the click.
- **Conductors are selectable and deletable.** Before this a single bad route could only
  be removed by undoing the whole autoroute or re-routing the entire board.
- The hole under the cursor is in the status bar. Every DRC message, guide step and MCP
  argument says "C7", and there was no way to tell which hole the pointer was on.
- **A Turkish interface** (`ui/i18n.py`): `perfboard-studio --lang tr`, `PERFBOARD_STUDIO_LANG=tr`,
  or the system locale. A dict rather than Qt Linguist, so there is no build step and no
  binary catalogue, and every key is the English string — a translation cannot attach to
  the wrong message and English is never "missing". `tests/test_i18n.py` fails if the
  catalogue names a string the interface no longer has (the way translation files
  normally rot), if a translation drops its `&` accelerator, or if two items in one menu
  claim the same one — which is how it caught **Aç** and **Ayarları** both claiming `A`
  in the File menu. Hole addresses, rule ids and every engine message stay untranslated
  on purpose: the addresses are the tool's vocabulary, and the engine's strings are
  compared byte for byte against the reference implementation.
- **The exploded view** (PLAN.md D7, milestone M4), **View → Exploded View** in the 3D
  panel. Every part rises off the board with a **leader line down to each hole it drops
  into**, which is not decoration: a plain vertical lift is ambiguous, and measurably so.
  From the standard three-quarter viewpoint a part over the middle of the board projects
  onto the board and reads as sitting on it, while an identical part near an edge reads
  as floating — the same lift meaning two different things depending only on where the
  part happens to be. The lines settle it at any lift, and they answer the question the
  view exists to ask, which is not "what is on this board" but "which holes does *this*
  one go in". The camera is left alone, as everywhere else in this view.
- **The board part-way through being built** (`guide.document_at_step`,
  `guide.step_focus`). One function that knows what "partly built" means, because the two
  things that need it must agree: an assembly animation is these documents played in
  sequence, and a step image is one of them with the step's own part picked out. Worked
  out separately they would drift, and a board would end up drawn with a part the step
  beside it has not asked for yet.
  - Build order, not document order and not the order the router produced: lowest part
    first, jumpers before whatever stands on them.
  - The board, its mechanical features and the schematic intent never change — they are
    what you started with. Only the parts and the copper arrive over time, one per step,
    and the last step is the document itself rather than a reconstruction of it.
  - The index is clamped at both ends, so a caller rendering a "before" frame and a
    "done" frame needs no special cases. A part the guide could not write a step for
    never appears at any index: a picture must not show a part in a hole the guide
    declined to name.
- **`view3d.render_offscreen` takes `exploded_mm` and `highlight`**, so one call is one
  step card's illustration. Highlighting dims the other parts and the copper and never
  the board — a step card says which holes a part goes in, and a reader who cannot see
  the holes has been handed the answer with the question rubbed out.
- **CI** (PLAN.md §14), on every push and pull request. This project's central claim is
  that the Python engine reproduces the retired TypeScript one byte for byte, and until
  now nothing checked that except somebody remembering to. Three jobs:
  - **tests** on Linux, Windows and macOS, on the Python floor `pyproject` promises and
    on the next version up. `fail-fast` is off so every platform reports: a rendering
    fault is usually specific to one of them, which is the whole reason the matrix
    exists. Linux installs the X, GL and dbus libraries Qt and VTK link against, and runs
    under `xvfb` — Qt's offscreen platform is not the same thing as a GL context, and the
    build guide's step images need a real one.
  - **Linux on every push; the whole matrix on `main`, on tags, and on request.** The
    repository is private, so runner minutes are metered, and not evenly: Windows bills
    at 2× and macOS at 10×. The full matrix everywhere costs upwards of sixty billed
    minutes per push, which for a thirty-second test suite is an allowance spent
    re-proving that Windows survived a docstring edit. A platform-specific fault still
    cannot reach a release without being seen, which is the property worth paying for.
  - **`mypy --strict src`**, and `src` deliberately: the engine is strict-clean and must
    stay that way, while the tests are not and never have been. Gating on something
    already broken teaches everyone to ignore the red tick.
  - The **headless run** on a golden fixture, which is the only thing that exercises 2D,
    3D and the PDF export against a real board rather than against assertions about them.
    What it drew is uploaded as an artifact.
  - **`ruff` reports and does not block, and the reason is written into the workflow.**
    `ruff check src tests` finds a few hundred things — overwhelmingly `E501` on message
    strings and `RUF001` on the Turkish catalogue's dotless *i* — and `ruff format` would
    rewrite 40 of the 57 files. Both are worth settling. Neither is worth settling by
    surprise inside a CI change, because the answer decides whether every line of blame
    in this repository points at a reformat.
- **Assembly playback in the 3D panel** (PLAN.md D7, closing milestone M4): a slider and
  a Play button under the view. Drag back and the parts and copper come off in reverse
  build order; press Play and the board assembles itself a step at a time, with the step
  being done picked out and named in the caption beside it.
  - **There is no "animation mode".** The slider's maximum is the finished board, which
    is where it sits, so an untouched panel behaves exactly as it did before. A mode
    would mean a way to be stuck in one, and a second thing to remember to turn off
    before the view means what it looks like it means.
  - The slider counts **things fitted**, not steps done, so its two ends are the two
    states anybody actually asks for: a bare board at 0 and a finished one at the top.
    `assembly_step_for` is a plain function for that arithmetic, because the first
    version returned -1 at both ends and drew a complete board at the position that means
    nothing has been fitted yet.
  - It returns to the end on every edit. A position part-way through a build that no
    longer exists is not a position: adding a part renumbers everything after it, so
    holding the index would quietly show a different moment than the one being looked at.
  - The camera is left alone throughout, as everywhere else in this view.
- **The build guide has pictures** (PLAN.md §7.2), one per step: the board as it stands
  at that point with the thing that step asks for picked out of it. Written by
  **File → Export Build Guide**, by headless mode, and by the MCP `generate_guide`.
  22 renders in about half a second on the NE555 fixture, because one render window is
  re-actored per step rather than stood up again for each.
  - **Photographed from the side the work is done on.** Almost every connection is made
    on the solder side, and shot from the component side it is behind 1.6 mm of board:
    the first version produced fourteen pictures of a board with nothing happening in
    them. There are two cameras now, and a step is shot from the face the builder is
    actually looking at when they do it.
  - **Tinted, not merely brightened.** The subject was first given its own colour with
    the light turned up, which is invisible when the subject is a black DIP and
    everything around it has been dimmed to near-black. A step image cannot depend on the
    part happening to be a light colour.
  - Within a face the camera frames the finished board once and is then left alone, so
    flipping through the guide reads as one board being built rather than a series of
    unrelated photographs.
  - `guide_export.guide_to_html` takes **raw PNG bytes** and base64s them into the
    document itself. Not paths and not URLs: a caller cannot hand it a link, so the
    finished guide cannot acquire a dependency on a server or on the folder it was
    written into. It still opens from a USB stick in five years, which is the whole
    reason that file has no CDN, no fonts and no network. Headless prints the resulting
    size, because that is the property that would quietly stop being true.
  - A guide with no pictures is still a complete guide. On an install where VTK will not
    load, MCP reports `step_images: 0` and writes every word of it anyway.

### Changed

- **A routing style is now a commitment, not a weighting.** Picking `Solder trace where
  possible` used to mean "solder where solder happens to be cheapest", and the difference
  showed: on the NE555 fixture the default table turned a clean five-pad trace into a
  10 mm bare wire because *one* pad sat next to another net. `RouterOptions.prefer` makes
  the menu item mean what it says — every strategy in the family the builder committed to
  outranks every strategy outside it, whatever the two cost, and cost only decides within
  the family. Wire is reached when a trace physically cannot make the connection, not when
  it scores badly.
  - **Two numbers in the default cost table are why this was needed**, and they are worth
    writing down because they are not obvious: `proximity_risk` is 12 a hole while
    `bare_wire_fixed` is 8, so a single risky pad costs more than an entire wire; and
    `bare_wire_per_mm` at 0.15 works out to 0.38 per pad against `solder_trace_step`'s
    1.0, so wire is 2.6× cheaper per unit distance and wins every long run outright. The
    table is unchanged — the commitment sits above it — so all the golden routes stand.
  - NE555 with `solder`: all 14 connections are traces (7 plain, 6 hopped over a crossing,
    1 spined) and not one is a wire. Nothing is left unrouted, and LVS and DRC still pass
    for every style.
  - **A hopped trace counts as solder.** It is a solder run with a two-hole jumper where it
    had to cross something; classing it as wire would make a preference for solder reject
    the one mechanism that gets solder past an obstacle, leaving the whole connection to be
    a wire — more wire, not less.
  - **A rail is a solder concept**, so committing to wire no longer comes back with solder
    rails in it. This is the one place a commitment has to be honoured outside
    `route_connection`'s candidate sort, because `_rail_net` reaches past `result.best` to
    pick a strategy that contacts every pad it passes.
  - `balanced` alone makes no commitment, and that is what balanced means. It is also what
    every golden route is produced with, so that branch stays a no-op.

- **The document format version stays at 1**, and that is a deliberate call rather than
  an oversight. Every field above is omitted from the JSON when it holds its default, so
  a board using none of them serializes to the bytes a build predating them wrote — all
  15 golden fixtures still round-trip byte for byte, and an older build opens such a file
  unchanged. The rule in this project is that the format version moves when an older file
  needs *migrating in order to load*, and none does. The cost is that a build predating
  these features will silently drop them from a file that does use them; the migration
  seam in `persist.py` is where that would be addressed if it ever bites. `heightLimitMm`
  follows the same rule, and a hand-edited zero or negative loads with a warning and is
  dropped rather than reporting every part on the board as too tall.
- **`jumper-under-body` joins `conductor-crossing` in `PYTHON_ONLY_RULES`**, and for a
  stronger reason: the TypeScript engine has no counterpart to disagree with, so no
  fixture records anything for it and the expected files cannot be regenerated to include
  it. It fires 15 times across 6 of the 15 fixtures — `dense` earns 6 on its own, because
  `cond-12` is a 29-hole top jumper straight across row 18 of a board that already has
  six overlapping bodies, and it runs over a header, a TO-92 and an LED on the way. A
  test pins those counts, so the divergence stays an improvement rather than becoming a
  hole in the proof. `heat-proximity` and `component-too-tall` fire nowhere in the
  fixtures — none carries a TO-220, a relay or a height limit — so the golden DRC data is
  untouched by them.
- **The editor's ruler stands down when the board prints its own addresses.** Drawing
  both put the same twenty-four letters on screen twice, a few millimetres apart and in
  two different styles, which reads as a rendering fault rather than as two features. The
  ruler is for boards that carry no addresses; **View → Show Hole Addresses** is greyed
  out with a reason on boards that do, and comes back when the board is flipped to a face
  the legend cannot be read from.
- **The printed legend goes on all four edges**, letters top and bottom and numbers down
  both sides, with the numbers turned on their side as the real boards set them — the
  strip beside a row is narrow across and a whole pitch deep, so a turned number fits
  where an upright one has to shrink.
- **An edge-connector finger is now the pad, not a layer over it.** The grid no longer
  draws a round pad underneath one, which is what made the fingers look like something
  laid on top of the board. `geometry.holes_without_grid_pad` is the single answer to
  "this hole has no ordinary pad", for either reason (a bore took the copper, or a finger
  is the copper) and for either face.
- **DRC's proximity rule measures the gap per pair instead of once per board.** The
  number was `pitch - padDiameter`, which is right for round pads and wrong for every
  other case — it cannot see that an oblong pad's neighbour is half as far away one way
  as the other, or that a pad widened into a connector finger has less clearance than the
  pad it replaced. Round-pad boards report exactly what they did before.
- **The 2D view is seven times faster on a large board**: a 100×60 grid (6000 holes) went
  from 112 ms a frame (8.9 fps) to 16 ms (62 fps), by rasterising one pad and blitting
  it. Two approaches that did not work are recorded in `PadGridItem` — one even-odd path
  for every ring took 5.8 seconds, and disabling antialiasing bought half as much while
  making the board look cheap.
- **Auto-place and autoroute run off the UI thread**, with a progress dialog that appears
  only if the work outlasts a grace period, and a Cancel that asks the placer to stop and
  return its best result so far rather than discarding it.
- **Conductors are drawn at physical widths.** They were set for legibility alone, which
  made every solder trace wider than the pads it joins and turned a routed board into a
  diagram of coloured bars with a board somewhere underneath. Solder beads now sit inside
  the pad, a wired trace shows its copper spine as a core, and bare wire is half a
  millimetre.
- **Red is no longer a conductor colour.** It is the error and R5′ risk colour, and it
  was also every insulated wire, so a completely correct board looked alarming and a real
  risk had nothing to stand out against. Insulated wire takes its **net's** colour
  instead — the same convention the build guide's cut list prints, so the screen and the
  list someone works from cannot disagree about which wire is which.
- The solder side hatches each part's footprint, so it is clear something is on the other
  side without drawing a body as seen from above — which is how a board gets soldered
  backwards. The hatch deliberately carries no cathode band, pin-1 notch or tab: those
  are moulded into the top of a part and cannot be seen from below.

### Fixed

- **The MCP server did not import at all against the current SDK.** `pyproject` asked for
  `mcp>=1.0` with no upper bound, so a fresh install resolved to `mcp` 2.0.0 — which
  removes `mcp.server.fastmcp`, the decorator API every one of the 39 tools is bound with.
  `python -m perfboard_studio.mcp` died on the import. Capped at `<2`: 1.29.0 still ships
  fastmcp and deprecates nothing.
  - **A development machine could not have noticed.** `pip install -e ".[mcp]"` leaves an
    already-satisfied requirement alone, so a tree that installed 1.x weeks ago keeps it
    and stays green — while every CI runner, every packaging job and every new user starts
    from nothing and gets 2.0.0. The local suite and a fresh clone were testing two
    different dependency sets, which is exactly the failure an unbounded range invites.
  - Lifting the cap means porting the tool surface to the 2.x API. That is a change with
    its own verification attached, not a version bump, so it is not being done on the way
    out of the door.

- **No installer could be built on any platform, and the reason was older than the SDK
  break above.** `perfboard-studio.spec` collects the MCP package with
  `collect_submodules("mcp")`, which *imports* every module it walks — including
  `mcp.cli`, a Typer front end that does `print(...); sys.exit(1)` at import time when
  typer is absent. So the collecting child process exits, PyInstaller reports *"Child
  process call to _collect_submodules() failed"*, and all three bundles die before a byte
  is packed. `mcp.cli` is excluded now; nothing in this application invokes the SDK's
  command line, and the 19 `fastmcp` modules that matter are untouched.
  - This is present in `mcp` 1.x as well as 2.x, so capping the version did not fix it
    and would not have. It built on the machine it was written on because that machine
    happened to have typer pulled in by something unrelated — the same class of fault as
    the cap above, found the same way, and the reason both are in this release rather
    than in the first bug report from somebody who downloaded nothing.

- **The macOS bundle could not be built at all**, on a line that has never run anywhere
  else. `perfboard-studio.spec` builds the `.icns` by scaling the mark to each size Finder
  wants, and passed the aspect and transformation modes as the bare integers `1` and `1`
  with the enum names in a comment beside them. PySide6 6.10 refuses an int where an enum
  is declared — *"QImage.scaled called with wrong argument values"* — and that branch runs
  on macOS alone, so the machine this was written on could not have executed it. The enums
  are passed by name now, which is also what the comment said all along.

- **Two footprints failed their golden comparison on macOS arm64, and the bound was
  measuring at the wrong scale.** A circle vertex is `centre + radius * cos(theta)`, and
  the ULP bound the test allows for a trig disagreement was counted on the vertex — which
  is right until that addition cancels, and on a circle it cancels somewhere by
  construction. `led-3mm` vertex 8 is `1.27 + (-1.385)`: one ULP at the scale the
  arithmetic is done at is **sixteen** ULPs at the scale of the 0.115 that survives it.
  The observed failures were exactly 16 ULPs there and 4 on `c-elec-d10-p3`, matching each
  vertex's own cancellation factor to the digit — a second libm disagreeing by the
  smallest amount a libm can, not a formula difference. The bound is now applied at the
  scale the terms are added at, where the error is actually made, and it still rejects a
  divergence of a nanometre.

- **The suite aborted rather than failed on a machine with no OpenGL.** VTK does not
  decline when there is no context behind an offscreen window — it takes the interpreter
  down, so on GitHub's Windows runners `win.Render()` in `render_step_images` ended the
  pytest process with an access violation and every test after it was not reported at all.
  `tests/test_gl.py` now asks the question in a child process, where a crash is an answer
  rather than the end of the session, and the five tests that put a board through VTK
  skip when it says no. Qt's offscreen platform plugin is not a GL context, which is the
  same reason the Linux job runs under xvfb.
  - **Which five is not left to whoever remembers.** Marking them by hand found three and
    missed two, at a full CI round each, because a test reaches the renderer through
    `on_export_guide` or `generate_guide(directory)` without naming it. A test now reads
    the sources and fails if a test function calls one of those and is not marked — worth
    a static check rather than a convention, since the cost of missing one is not a red
    test but a run that stops reporting partway through.
  - The frozen bundle's smoke test on that runner is no longer held to its exit status
    either, and the reason is written into both workflows. Everything the check exists for
    still happens before the 3D stage — the app starts, opens a document, renders 2D,
    writes the 1:1 PDF, runs DRC and LVS — and a missing `out_2d.png` still fails the job.
  - **What this does not fix**: `generate_guide` catches an exception from the render and
    writes a picture-less guide, which is the right behaviour and is unreachable when the
    failure is an abort rather than an exception. Surviving that means rendering in a
    subprocess, which is a change to the application rather than to its tests.

- **Escape did not cancel placing a part.** Reported. It was bound to the Draw menu's stop
  entry, which cancelled drawing, pin-picking and connecting — and not placement. Worse,
  being a *window* shortcut it fires before the board scene sees the key at all, so the
  scene's own Escape handling for placement was unreachable in the running application:
  a part armed from the parts list could not be cancelled from the keyboard by any route,
  while the hint under that very list said "Esc cancels" the whole time. Leaving a mode is
  now one method on the scene that disarms all four, called by both the shortcut and the
  key handler, so the two cannot cancel different sets of things. The menu entry says what
  it now does — "Stop the Current Tool" rather than "Stop Drawing". Four regression tests
  press a real Escape from the focus a user actually has, because a test that called the
  handler directly would have passed against the broken build.

- **The menus could be destroyed out from under the menu bar.** `QMenuBar.addMenu` hands
  PySide a `QMenu` that Python believes it owns, and every menu in this window was held
  only by a local variable inside the builder — so a garbage collection was free to delete
  the real menu and leave the bar holding an action that pointed at freed memory. It
  survived this long because nothing had ever walked the menus after building them; the
  shortcut card is the first thing that does, and it found a destroyed `QMenu` on its
  first run. Every menu is now referenced by the window, and a test collects garbage and
  checks they are all still there.

- **Quit had no working shortcut on Windows.** `QKeySequence.StandardKey.Quit` resolves
  there to a key almost no keyboard has (it reports itself as "Exit"), so the binding was
  effectively absent — and the new shortcut card printed it, which is how it was noticed.
  It is Ctrl+Q now, which Qt maps to Cmd+Q on macOS.

- **The pertinax board was still wrong in three more ways**, all corrected against the
  board in a user's hand rather than against a guess.
  - **Its finger strips were missing entirely.** The preset gave them only to the green
    board. Both families have them.
  - **They go across the SHORT edges.** The edges used to be derived from which *border*
    was wider, which gives the right answer on the green boards and the wrong one on the
    phenolic: its two borders are 2.14 mm and 1.98 mm, so a tenth of a millimetre decided
    which way a strip of contacts ran. `preset_strip_edges` asks the board's proportions
    now — a strip belongs across the narrow end, not down the length.
  - **A finger has no hole through it** (`geometry.undrilled_holes`). It is a solid
    contact soldered to from the surface, which is the whole difference between a finger
    and a pad. Both renderers were drilling them: the grid drills every position it has,
    and 2D then punched the bore back through the finger on top, on the stated reasoning
    that "the finger is copper laid over the pad". It is not laid over the pad; it *is*
    the pad.
  - And they are **solder-side only** on a single-sided board. `face: "both"` had put a
    strip of contacts on the bare phenolic face, where the board has nothing but
    substrate.
- **A corner screw hole was drilled through the end of the finger strip.** The strips ran
  the full width of the board and the corner holes went in independently, so nothing
  reconciled them: measured at 0.21 mm of overlap on the 2 × 8 and 6 × 8 presets, on a
  board the program produced before anybody had touched it. A bore removes copper, so
  that is a destroyed contact. The strip is trimmed to clear them now, and
  `preset_edge_connectors` asks `preset_mounting_holes` itself rather than leaving two
  features to be combined by a caller with no way to know they interfere.
  - **Clearance, not merely not-overlapping.** Trimming to first contact left 0.01 mm of
    board between copper and drill on the 5 × 7 and 0.09 mm on the 4 × 6, which is not a
    gap — a hole drilled that close breaks out into the pad. `FINGER_BORE_CLEARANCE_MM`
    is 0.3 mm and every preset now clears by at least 2.3 mm.
  - The 5 × 7 was clear by luck of the arithmetic before any of this, which is why it
    looked fine: it is the board that gets rendered when something is being checked.
- **A phenolic board wore FR-4's gold pads.** `BoardScheme` described the substrate and
  the silkscreen but not the copper, so one global gold served every board. The finish is
  one of the two things you notice first: a plated FR-4 board is yellow, a cheap phenolic
  board's pads are **bare copper**. The copper is part of the scheme now.
  - **The values are measured, not chosen.** Sampled off photographs of the boards: the
    substrate lands at `#c67a3f`, `#c17c58` and `#bb7441` across three of them, and the
    pads at hue 25-28° with saturation around 0.35 — warm, so copper rather than tin, and
    much paler than a first guess at "pink-brown" had them.
  - That same measurement caught a wrong turn in this changelog. The substrate was
    briefly changed to a mid-brown, on the reasoning that pertinax is the colour of
    cardboard. It is not; it is orange, near enough to what was there before, and the
    boards say so. It is the one colour in that file anybody can check.
- **The orange pertinax board had no printed addresses, and it should have.** The preset
  gave a legend to the green double-sided board and withheld it from the phenolic one, on
  the reasoning that the phenolic board is the stripped-down product — no fingers, no
  corner holes, copper on one face. That was wrong about the one thing it is not stripped
  of: these boards carry the same `A`..`Z` / `01`..`NN` print, and it is the cheapest
  marking on a board to apply.
  - It is not a cosmetic miss, which is why it was worth chasing. With no legend the 2D
    editor falls back to **its own ruler** — drawn outside the board, sized in screen
    pixels — so the addresses existed on the screen and not on the board in your hand,
    and they were absent from the 3D view and the 1:1 printout altogether. The board on
    screen stopped being the board you are holding, which is the one thing this view has
    to get right.
  - There was room all along: the 5 × 7 phenolic preset leaves 2.46 mm and 2.30 mm of
    bare substrate outside the outer pads, so the legend prints at the full 1.15 mm cap
    height a real board uses, with nothing clipped.
  - `test_every_preset_prints_its_own_addresses` now holds it for **every** preset in
    both families, rather than two tests pinning the old answer for one family each.
- **The application opened on a board nobody sells.** With no file to open, and behind
  **File → New Board**, it used `DEFAULT_BOARD` — a bare 60 × 40 grid with a zero border.
  A zero border leaves nowhere to print an address, so the very first board a user saw
  had no legend and fell back to the editor's ruler, and the 3D view and the 1:1 printout
  showed no addresses at all because neither has a ruler to fall back on. It now opens on
  the 5 × 7 cm double-sided board via `commands.create_starter_document`, as a **product**
  — printed legend, a finger strip down each of the two edges with room for one, and a
  screw hole in each corner. `DEFAULT_BOARD` stays exactly as it was: a bare grid is the
  right *engine* default and the wrong thing to open an application on.
  - Built directly rather than dispatched as `board.applyPreset`, so a new document does
    not open with an undo step already on its stack.
  - **File → New Board** now applies a chosen preset's fingers and corner holes too. It
    read `dialog.board()` and ignored `dialog.preset_features()`, so picking a preset
    there produced the grid and none of the product — the half-applied state
    `board.applyPreset` exists to make unreachable.
- **Column letters were printed underneath the connector fingers.** The legend's position
  was measured out from the grid pad, which is correct until the copper on that edge is
  an elongated finger reaching most of the way to the board edge. Ink is drawn under
  copper, so the letters did not come out faint — they did not come out at all, and the
  board showed row numbers and no letters. Both renderers now measure **in from the board
  edge**, which is the same answer on a plain board and the right one on a board with
  fingers; `legend_strip_mm` already reported the correct width there and this is the
  position to match it. The existing border test could not catch it: its band runs from
  the grid pad to the board edge, and the middle of a finger is inside that band.
- **The 3D legend read backwards on the underside.** Both faces were built from one set
  of glyphs at two different depths, so turning the board over showed every address
  mirrored — on the view whose whole job is checking the solder side. The bottom face is
  now reflected about the hole span, the same axis `view2d.hole_to_screen` mirrors about,
  so `A` still sits on the hole it names. 2D deliberately does the opposite for the face
  it is seeing *through* the board, and the two are not in conflict: 3D is looking at ink
  directly, 2D is looking at it through 1.6 mm of phenolic.

- **The build guide scheduled top jumpers after the parts they run under**, which is an
  order nobody can follow. Jumpers sit in phase 7 because they are usually soldered to
  pins already fitted, and that is still right for almost all of them — but by phase 7 a
  part standing over a jumper is on the board and the wire has nowhere to go. The ones
  `jumper-under-body` flags now move to phase 1, where PLAN.md §7.1 puts top-side
  jumpers in the first place, and the part standing over one gets a note saying to check
  it is down and lying flat first. Both read the same rule result, so the order and the
  note cannot disagree.

- `bodies.polarity_pin_offset`'s docstring claimed pin 1 is "the cathode of a diode or
  LED", which the registry contradicts for the LED (its pin 1 is named `A`). The drawing
  was right; the sentence a reader would have believed was not.

- Versioning. `perfboard_studio.__version__` is single-sourced from `version.py`, the wheel's
  version is derived from it rather than repeated in `pyproject.toml`, and this file
  exists. `perfboard-studio --version` prints the app version, the document format version and
  the Python/PySide6 it is running on, which is what a bug report should quote.
- The version is in the window title and in **Help → About**, so a screenshot says which
  build produced it.

## [0.3.0] - 2026-08-11

The release where the application became usable by someone who did not write it: parts
can be added, netlists imported, and the router stopped producing boards that cannot
physically exist.

### Added

- **Parts dock** over the 61-footprint registry, with a ghost under the cursor showing
  the real body at real size and the holes it will occupy. Five engine capabilities —
  the footprint registry, `component.place`, the netlist parser, `netlist.import` and
  `component.rotate` — had been reachable only from Python until now.
- **File → Import KiCad Netlist**, which is how connections get defined at all
  (PLAN.md D3: netlist import and visual editing, deliberately not a schematic editor).
  The import offers a first-pass grid placement, inferring each footprint from the
  reference letter and the pin count the netlist itself reveals.
- Rotate, mirror, lock, delete and arrow-key nudge, all dispatched through the command
  bus, so one Ctrl+Z undoes each and an agent driving the same board sees them
  identically. References count up from the board rather than from a counter, so undo,
  delete and reload cannot desynchronise them.
- **Ratsnest** computed over physical groups rather than schematic pins, so it shrinks
  as work is done instead of re-proposing connections that are already routed.
- **Autoroute** (`autoroute.py`): criticality ordering, the rail/bus strategy of
  PLAN.md §6.2 for high-fan-out nets, and rip-up & reroute. Two strategies compete per
  net and the cheaper one wins.
- `RouterOptions.crossing_policy`: when a crossing is unavoidable, `hop` runs a solder
  trace up to the obstacle with one short insulated jumper over it (the default, and
  what a person actually does), `wire` runs one insulated wire end to end, and `refuse`
  reports what solder cannot reach as unrouted rather than inventing a wire.
- DRC rule `conductor-crossing`, and detection of **stale conductors** — copper left
  behind by a moved part — cleared before routing under its own undo entry.
- `conductor.addMany` / `conductor.deleteMany`, so a whole routing plan is one undo step.
- 15 parametric body archetypes, generated from the registry's real dimensions and
  shared between the 2D and 3D views from one table (PLAN.md D6: parametric, no mesh
  library, no share-alike licence in an Apache-2.0 project). Diode cathode bands,
  electrolytic polarity stripes, DIP pin-1 notch, LED cathode flat, TO-220 metal tab.
- A dark theme, a toolbar, a Nets dock and hole-address rulers — the address language
  every DRC message and the build guide will speak.

### Changed

- Bodies are drawn from the registry's dimensions instead of the **courtyard**, which is
  a padded DRC boundary and not the part: `r-axial-3`'s courtyard is 10.16 mm around a
  5 mm resistor.
- The 2D solder side shows pads, cut lead ends and solder-side conductors rather than
  mirrored component bodies. Turn a board over and the parts are on the far face; that
  is the side where a misreading gets soldered in.
- Ruler and reference labels are sized in screen pixels, holding their size while the
  board zooms.
- DRC rule 4 compares conductor **geometry** (`geometry.segments_touch`) rather than hole
  lists. Two wires at an angle cross in the middle of a cell and share no hole, which is
  the ordinary case for point-to-point wiring, so the commonest defect had been invisible.

### Fixed

- The 3D camera reset on every command, so any rotation vanished the moment you did
  anything; and "Reset Camera" did not reset, because `ResetCamera` preserves view
  direction and the tilt is relative.
- Moving a part left its old copper behind and autoroute added more beside it.
- Component references were drawn near-black on dark green FR4, so no part was labelled.
- The bus id generator restarted at zero, so the first edit to a loaded document was
  refused as a duplicate id.
- LVS crashed formatting a message about an off-board pin, using the strict hole encoder
  in three places — it crashed on exactly the defect it exists to report.
- Two Qt "internal C++ object already deleted" crashes: `scene.clear()` emits
  `selectionChanged`, and a loop that dispatches rebuilds the scene under itself.
- Selection was lost on every scene rebuild, so pressing rotate twice rotated once.
- Qt's offscreen platform ships no font database on Windows, so every headless label
  rendered as a missing-glyph box while looking perfect in the GUI.

### Notes

- The crossing fix diverges from the reference TypeScript engine on 3 of the 45 golden
  routes, because that engine has the same blind spot. Each divergence is recorded in
  `INTENTIONAL_ROUTE_DIVERGENCES` with its reason and asserted individually, so the
  differential proof stays strict everywhere else and a divergence appearing anywhere
  new fails the suite. Same for DRC's `PYTHON_ONLY_RULES`.
- 715 tests, `mypy --strict` clean across 25 modules.

## [0.2.0] - 2026-08-07

### Added

- **The desktop application.** The Qt prototype promoted into `src/perfboard_studio/ui/` and
  wired to the real engine: the scene is built from the real model and persistence
  layer, and the prototype's parallel `board_model` is gone rather than kept alongside.
- Dragging a part mutates nothing. It computes a snapped, uncommitted anchor, and on
  release one call dispatches `component.move` through the real `CommandBus` — which is
  what makes Ctrl+Z work without the UI implementing undo at all.
- DRC and LVS run after every successful command, with counts in the status bar, a dock
  listing violations by rule, and red rings on the holes a solder trace runs too close
  to another net. DRC measures 1.0 ms on the sixteen-component fixture.
- VTK 3D viewport, and an exact **1:1 PDF export**: a ten-hole span at 300 dpi lands on
  300.000 px against 300.000 expected, on both the component-side and the mirrored
  solder-side sheet.
- Headless mode (`--headless`), which renders 2D/3D/PDF to files, runs DRC and LVS and
  prints timings with no display — how the visual output is exercised in CI.

### Fixed

- `commands.py` formatted its off-board refusal with the strict `coord_to_hole_ref`,
  which rejects negative columns by design, so dragging a part off the *left* edge
  raised out of `dispatch` instead of returning `ok=False`. `dispatch()`'s contract is
  that it never raises for bad input, and the CLI and MCP server depend on that.

## [0.1.0] - 2026-08-07

The engine, in Python, proved rather than merely tested.

### Added

- Document model, command bus with undo/redo, geometry, connectivity (union-find),
  footprint registry, occupancy index, router, DRC, LVS, `.perf` persistence and the
  KiCad netlist parser.
- **The differential proof.** `tools/diffcheck/generate.mjs` runs the reference
  TypeScript engine over fifteen boards and freezes its full output: physical nets,
  every DRC violation, the LVS result, the continuity and isolation checklists and the
  routes it chose. The Python port reproduces it — connectivity on all fifteen, all 45
  golden routes to six decimal places, all fifteen DRC and LVS cases, and `.perf`
  round-trips byte-identically.
- `mypy --strict` clean across the package.

### Fixed

- Three cross-runtime traps that a passing test suite cannot catch, each found by
  comparing against the original implementation rather than by trusting a green suite:
  `JSON.stringify(1.0)` is `"1"` while `json.dumps(1.0)` is `"1.0"`, so `persist.py`
  reimplements the ECMA-262 `Number::toString` algorithm; V8 and CPython disagree by one
  ULP on `sin`/`cos` at π/4; and JavaScript's `Math.round` sends a half toward positive
  infinity while Python's `round()` uses banker's rounding, which matters because the
  router samples holes along a wire run and those samples land exactly on `.5` routinely.
- A defect in the fixture generator itself: it ran the engine over the in-memory
  document, whose components sit in id-creation order, but wrote the `.perf` sorted by
  id. Below ten components those orders coincide, which is why fourteen cases looked
  fine. Every proof built on it was being verified against an ordering that cannot occur.
- The S-expression tokenizer tested whitespace with `ch in " \t\n"`, and in Python an
  empty string is a substring of everything, so end-of-input looked like whitespace and
  the scanner spun forever.

## Before 0.1.0

Version numbers start at 0.1.0, the point where the Python engine first reproduced the
reference output. Before it: the original TypeScript engine under `packages/`, kept as
the reference the port is proved against (`19999da`, `b31764a`, `3d83fde`), and a
throwaway Qt/VTK prototype that settled the desktop stack question (`2c7daa6`).

The 0.1.0–0.3.0 entries above were reconstructed from the commit history when versioning
was introduced during 0.4.0 development, so they are accurate but were not written at
release time. Their compare links point at commits rather than tags for the same reason;
from v0.4.0 onwards every release is tagged.

[Unreleased]: https://github.com/medinstech/perfboard-studio/compare/v0.35.0...HEAD
[0.35.0]: https://github.com/medinstech/perfboard-studio/compare/v0.34.0...v0.35.0
[0.34.0]: https://github.com/medinstech/perfboard-studio/compare/v0.33.1...v0.34.0
[0.33.1]: https://github.com/medinstech/perfboard-studio/compare/v0.33.0...v0.33.1
[0.33.0]: https://github.com/medinstech/perfboard-studio/compare/v0.32.0...v0.33.0
[0.32.0]: https://github.com/medinstech/perfboard-studio/compare/v0.31.0...v0.32.0
[0.31.0]: https://github.com/medinstech/perfboard-studio/compare/v0.30.0...v0.31.0
[0.30.0]: https://github.com/medinstech/perfboard-studio/compare/v0.29.0...v0.30.0
[0.29.0]: https://github.com/medinstech/perfboard-studio/compare/v0.28.0...v0.29.0
[0.28.0]: https://github.com/medinstech/perfboard-studio/compare/v0.27.0...v0.28.0
[0.27.0]: https://github.com/medinstech/perfboard-studio/compare/v0.26.0...v0.27.0
[0.26.0]: https://github.com/medinstech/perfboard-studio/compare/v0.25.0...v0.26.0
[0.25.0]: https://github.com/medinstech/perfboard-studio/compare/v0.24.0...v0.25.0
[0.24.0]: https://github.com/medinstech/perfboard-studio/compare/v0.23.0...v0.24.0
[0.23.0]: https://github.com/medinstech/perfboard-studio/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/medinstech/perfboard-studio/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/medinstech/perfboard-studio/compare/v0.20.0...v0.21.0
[0.20.0]: https://github.com/medinstech/perfboard-studio/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/medinstech/perfboard-studio/compare/v0.18.0...v0.19.0
[0.18.0]: https://github.com/medinstech/perfboard-studio/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/medinstech/perfboard-studio/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/medinstech/perfboard-studio/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/medinstech/perfboard-studio/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/medinstech/perfboard-studio/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/medinstech/perfboard-studio/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/medinstech/perfboard-studio/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/medinstech/perfboard-studio/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/medinstech/perfboard-studio/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/medinstech/perfboard-studio/compare/v0.8.1...v0.9.0
[0.8.1]: https://github.com/medinstech/perfboard-studio/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/medinstech/perfboard-studio/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/medinstech/perfboard-studio/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/medinstech/perfboard-studio/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/medinstech/perfboard-studio/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/medinstech/perfboard-studio/compare/e36ac8c...v0.4.0
[0.3.0]: https://github.com/medinstech/perfboard-studio/compare/e66e3f8...e36ac8c
[0.2.0]: https://github.com/medinstech/perfboard-studio/compare/11cb8af...e66e3f8
[0.1.0]: https://github.com/medinstech/perfboard-studio/compare/2c7daa6...11cb8af
