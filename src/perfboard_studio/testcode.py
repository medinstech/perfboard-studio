"""What the smoke-test sketch does with the parts that are more than a pin.

``firmware`` knows a pin by what is on it: an LED is lit, a button read. A DHT22, a distance
sensor or a display answers only when it is asked in its own way, and the way is the part's, not
the board's. This module holds it: which catalogue parts it can try (:func:`devices`), and the
Arduino code that does it (:func:`helpers`, :func:`setup_lines`, :func:`loop_lines`, :func:`watch_lines`).

The code needs no library but Wire, which every Arduino core brings: a test that begins with
"install these five" is one nobody runs. What is left untried the sketch
names, so that silence about a part is never taken for a part that works.

Pure, like ``firmware``, which alone imports it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .catalog import catalog_part_placed_as
from .i2caddress import Answering, lines_of
from .model import ComponentInstance, Footprint, SchematicPart, pin_name_of

type DeviceKind = Literal[
    "dht", "ds18b20", "distance", "buzzer", "motor", "servo", "relay-module", "digital", "contact",
    "analog", "remote", "i2c", "lcd", "oled", "tm1637", "max7219", "keypad", "encoder",
    "tft", "nokia", "rfid", "player", "radio", "bridge", "stepper", "coils",
    "gps", "air", "scale", "sd", "shift", "channels", "strip", "letters",
    "max6675", "max31855",
]


@dataclass(frozen=True, slots=True)
class Wired:
    """One pin of the controller: the constant it is known by in the sketch, whether it can read
    a voltage, and the ``(ref, pin number)`` it reaches."""

    constant: str
    analog: bool
    targets: tuple[tuple[str, str], ...]
    #: Whether a transistor on the way turns the load on, and with a LOW; None for no transistor.
    driver_inverts: bool | None = None


@dataclass(frozen=True, slots=True)
class Device:
    """A part the sketch can try, and the constant each of its pins is known by there."""

    kind: DeviceKind
    ref: str
    name: str
    #: The part's own pin names, in the order its code takes them, and the constants.
    pins: tuple[tuple[str, str], ...]
    #: Where it answers on the I2C wires: first and last of each run of addresses.
    addresses: tuple[tuple[int, int], ...] = ()
    #: On while its pin is LOW: a buzzer from the supply to the pin.
    active_low: bool = False

    @property
    def constants(self) -> tuple[str, ...]:
        return tuple(constant for _pin, constant in self.pins)


#: The parts that are asked something, by catalogue id: how, and with which of their pins.
DEVICE_PINS: Mapping[str, tuple[DeviceKind, tuple[str, ...]]] = {
    "dht11": ("dht", ("DATA",)),
    "dht22": ("dht", ("DATA",)),
    "ds18b20": ("ds18b20", ("DQ",)),
    "hc-sr04": ("distance", ("TRIG", "ECHO")),
    "buzzer-active-12mm": ("buzzer", ("+", "-")),
    "buzzer-passive-12mm": ("buzzer", ("+", "-")),
    "piezo-disc-7bb": ("buzzer", ("Red", "Black")),
    **dict.fromkeys(("dc-motor-130", "vibration-motor", "water-pump-3v"), ("motor", ("A", "B"))),
    **dict.fromkeys(("fan-5v", "fan-12v"), ("motor", ("Black", "Red"))),
    # A transistor on a board of its own: a HIGH is on.
    "irf520-module": ("motor", ("SIG",)),
    "servo-header": ("servo", ("PWM",)),
    "relay-module-1ch": ("relay-module", ("IN",)),
    "relay-module-2ch": ("relay-module", ("IN1", "IN2")),
    "relay-module-4ch": ("relay-module", ("IN1", "IN2", "IN3", "IN4")),
    "hc-sr501": ("digital", ("OUT",)),
    "ttp223-touch": ("digital", ("SIG",)),
    "sensor-board-3pin": ("digital", ("S",)),
    "a3144": ("contact", ("OUT",)),
    "reed-switch-glass": ("contact", ("1", "2")),
    "sw-520d": ("contact", ("1", "2")),
    "door-contact": ("contact", ("1", "2")),
    "float-switch": ("contact", ("1", "2")),
    "limit-switch": ("contact", ("COM", "NC", "NO")),
    "toggle-panel": ("contact", ("COM", "A", "B")),
    "ss-12d00": ("contact", ("COM", "A", "B")),
    "tsop38238": ("remote", ("OUT",)),
    "tm1637-display": ("tm1637", ("CLK", "DIO")),
    "max7219-matrix": ("max7219", ("DIN", "CS", "CLK")),
    "max7219-matrix-4": ("max7219", ("DIN", "CS", "CLK")),
    "max7219": ("max7219", ("DIN", "LOAD", "CLK")),
    "keypad-4x4": ("keypad", ("R1", "R2", "R3", "R4", "C1", "C2", "C3", "C4")),
    "ky-040-encoder": ("encoder", ("CLK", "DT")),
    "ec11-encoder": ("encoder", ("A", "B")),
    "lcd-1602-i2c": ("lcd", ("SDA", "SCL")),
    "ssd1306-i2c-gnd-vcc": ("oled", ("SDA", "SCL")),
    "ssd1306-i2c-vcc-gnd": ("oled", ("SDA", "SCL")),
    "sh1106-i2c-gnd-vcc": ("oled", ("SDA", "SCL")),
    "sh1106-i2c-vcc-gnd": ("oled", ("SDA", "SCL")),
    "st7735-tft-18": ("tft", ("SCK", "SDA", "CS", "A0", "RESET")),
    "adafruit-ili9341-tft": ("tft", ("CLK", "MOSI", "CS", "D/C", "RST")),
    "adafruit-tft-1-14": ("tft", ("SCK", "MOSI", "TFTCS", "DC", "RST")),
    "nokia-5110": ("nokia", ("CLK", "DIN", "CE", "DC", "RST")),
    # A driver's two inputs for each motor, and then what has to be high for them to do anything.
    "sparkfun-tb6612fng": ("bridge", ("AIN1", "AIN2", "BIN1", "BIN2", "PWMA", "PWMB", "STBY")),
    "pololu-drv8833": ("bridge", ("AIN1", "AIN2", "BIN1", "BIN2")),
    "l293d": ("bridge", ("1A", "2A", "3A", "4A", "EN12", "EN34")),
    "l298n-board": ("bridge", ("IN1", "IN2", "IN3", "IN4")),
    "adafruit-drv8871": ("bridge", ("IN1", "IN2")),
    "pololu-a4988": ("stepper", ("STEP", "DIR")),
    "pololu-drv8825": ("stepper", ("STEP", "DIR")),
    "adafruit-tmc2209": ("stepper", ("STEP", "DIR")),
    "uln2003-board": ("coils", ("IN1", "IN2", "IN3", "IN4")),
    "nrf24l01": ("radio", ("SCK", "MOSI", "MISO", "CSN", "CE")),
    "dfplayer-mini": ("player", ("RX", "TX")),
    "gy-neo6mv2": ("gps", ("TX",)),
    "hc-05": ("air", ("RXD", "TXD")),
    "hc-06": ("air", ("RXD", "TXD")),
    "hc-12": ("air", ("RXD", "TXD")),
    "sparkfun-hx711": ("scale", ("DAT", "SCK")),
    "max6675-module": ("max6675", ("SCK", "SO", "CS")),
    "adafruit-max31855": ("max31855", ("CLK", "DO", "CS")),
    "micro-sd-module": ("sd", ("SCK", "MOSI", "MISO", "CS")),
    "mcp3008": ("channels", ("CLK", "DIN", "DOUT", "CS/SHDN")),
    "mcp3208": ("channels", ("CLK", "DIN", "DOUT", "CS/SHDN")),
    "74hc595": ("shift", ("SER", "SRCLK", "RCLK")),
    "ws2812b-strip": ("strip", ("DIN",)),
    "lcd-1602": ("letters", ("RS", "E", "D4", "D5", "D6", "D7")),
    "rc522-module": ("rfid", ("SCK", "MOSI", "MISO", "SDA", "RST")),
    # The pins a voltage is read on.
    "lm35": ("analog", ("VOUT",)),
    "tmp36": ("analog", ("VOUT",)),
    "ss49e": ("analog", ("VOUT",)),
    "gl5528": ("analog", ("1", "2")),
    "ntc-mf52": ("analog", ("1", "2")),
    "tcrt5000": ("analog", ("C",)),
    "pot-panel": ("analog", ("W",)),
    "bourns-3296w": ("analog", ("W",)),
    "rv09-pot": ("analog", ("W",)),
    "sparkfun-temt6000": ("analog", ("SIG",)),
    "sparkfun-soil-moisture": ("analog", ("SIG",)),
    "sparkfun-soil-moisture-cable": ("analog", ("SIG",)),
    "sparkfun-acs712": ("analog", ("VOUT",)),
    "sparkfun-ad8232": ("analog", ("OUTPUT",)),
    "adafruit-max4466": ("analog", ("OUT",)),
    "adafruit-max9814": ("analog", ("OUT",)),
    "ky-023-joystick": ("analog", ("VRx", "VRy")),
    "sparkfun-thumb-joystick": ("analog", ("HORZ", "VERT")),
    "sensor-board-4pin": ("analog", ("A0",)),
}
#: The switch that a stick or a knob is pressed on, and a sensor board's yes-or-no pin.
SECOND_DEVICE: Mapping[str, tuple[DeviceKind, str]] = {
    "ky-023-joystick": ("contact", "SW"),
    "sparkfun-thumb-joystick": ("contact", "SEL"),
    "ky-040-encoder": ("contact", "SW"),
    "sensor-board-4pin": ("digital", "D0"),
}
#: Any one of these pins is enough: a two-lead part is wired by either, and a stick may have
#: only one of its ways read.
_ANY_PIN = frozenset({"analog", "contact", "buzzer", "motor", "relay-module"})
#: The kinds an ATtiny can try: it has no serial port to say what it read.
SILENT_KINDS: frozenset[DeviceKind] = frozenset(
    {"buzzer", "motor", "servo", "relay-module", "tm1637", "max7219", "tft", "nokia", "bridge", "stepper", "coils",
     "shift", "strip", "letters"})
#: Watched all through the pause between two rounds, as a hand is slower than a loop.
WATCHED_KINDS: frozenset[DeviceKind] = frozenset({"contact", "digital", "remote", "keypad", "encoder"})
I2C_KINDS: frozenset[DeviceKind] = frozenset({"i2c", "lcd", "oled"})
PANEL_KINDS: frozenset[DeviceKind] = frozenset({"tft", "nokia"})
#: The addresses a part on the I2C wires can answer at, whichever way its address pins are.
_ADDRESSES: Mapping[str, tuple[tuple[int, int], ...]] = {
    "gy-521": ((0x68, 0x69),),
    "adafruit-mpr121": ((0x5A, 0x5D),),
    "gy-bmp280": ((0x76, 0x77),),
    **dict.fromkeys(("adafruit-bme280", "adafruit-bmp280", "adafruit-bmp280-stemma-qt"), ((0x76, 0x77),)),
    "gy-bme280": ((0x76, 0x77),),
    "gy-bme280-3v3": ((0x76, 0x77),),
    "adafruit-sht31": ((0x44, 0x45),),
    "adafruit-bh1750": ((0x23, 0x23), (0x5C, 0x5C)),
    "adafruit-aht20": ((0x38, 0x38),),
    "adafruit-bno055": ((0x28, 0x29),),
    **dict.fromkeys(("adafruit-ads1115", "ky-053-ads1115"), ((0x48, 0x4B),)),
    # Two address jumpers, each to ground or to the supply.
    **dict.fromkeys(("adafruit-ina219", "adafruit-ina219-stemma-qt"), ((0x40, 0x41), (0x44, 0x45))),
    "adafruit-mcp4725": ((0x62, 0x63),),
    "pca9685-servo-driver": ((0x40, 0x40),),
    "adafruit-scd4x": ((0x62, 0x62),),
    "adafruit-ccs811": ((0x5A, 0x5B),),
    "adafruit-vl53l0x": ((0x29, 0x29),),
    "adafruit-vl53l1x": ((0x29, 0x29),),
    "sparkfun-max30105": ((0x57, 0x57),),
    "adafruit-tca9548a": ((0x70, 0x77),),
    "adafruit-tcs34725": ((0x29, 0x29),),
    "adafruit-adxl345": ((0x53, 0x53), (0x1D, 0x1D)),
    "adafruit-hmc5883l": ((0x1E, 0x1E),),
    "adafruit-qmc5883p": ((0x2C, 0x2C),),
    "adafruit-as5600": ((0x36, 0x36),),
    "adafruit-lsm6ds3": ((0x6A, 0x6B),),
    "adafruit-apds9960": ((0x39, 0x39),),
    "ds1307": ((0x68, 0x68),),
    "ds3231-rtc": ((0x68, 0x68),),
    "ds1307-tiny-rtc": ((0x68, 0x68),),
    "24lc256": ((0x50, 0x57),),
    **dict.fromkeys(("mcp23017", "mcp23008", "pcf8574", "adafruit-pcf8574-qt"), ((0x20, 0x27),)),
}
#: Where the code of a display looks for it. It is told the one address only where something else is
#: at the other, two of them on the same wires, or where its value says that it is at neither.
_LOOKS_AT: Mapping[DeviceKind, tuple[tuple[int, int], ...]] = {
    "lcd": ((0x27, 0x27), (0x3F, 0x3F)), "oled": ((0x3C, 0x3D),)}
#: A PCF8574A is the same chip somewhere else.
_PCF8574A = ((0x38, 0x3F),)


def pin_label(
    ref: str, number: str, parts: Mapping[str, tuple[ComponentInstance | SchematicPart, Footprint]]
) -> str:
    """What a part calls a pin, or its number where it has no name for it."""
    part, footprint = parts[ref]
    pin = next((pin for pin in footprint.pins if pin.number == number), None)
    return (pin_name_of(part, pin) if pin is not None else None) or number


def devices(
    wired: Sequence[Wired], parts: Mapping[str, tuple[ComponentInstance | SchematicPart, Footprint]],
    on_wires: Sequence[Answering] = (),
) -> tuple[Device, ...]:
    """The parts the controller can try, in the order its pins reach them."""
    reached: dict[str, dict[str, Wired]] = {}
    for one in wired:
        for ref, number in one.targets:
            reached.setdefault(ref, {})[pin_label(ref, number, parts).upper()] = one
    found = []
    for ref, pins in reached.items():
        part, footprint = parts[ref]
        known = catalog_part_placed_as(part)
        id_ = known.id if known is not None else ""
        name = part.value.strip() or (known.value if known is not None else "") or footprint.name
        if id_ in SECOND_DEVICE and SECOND_DEVICE[id_][1] in pins:
            also, pin = SECOND_DEVICE[id_]
            found.append(Device(also, ref, f"{name} {pin}", ((pin, pins[pin].constant),)))
        kind: DeviceKind
        if id_ in DEVICE_PINS:
            kind, wanted = DEVICE_PINS[id_]
        elif set(lines_of(id_)) <= pins.keys() and id_ and (lines_of(id_) == ("SDA", "SCL") or "CS" not in pins):
            kind, wanted = "i2c", lines_of(id_)
        else:
            continue
        own = tuple((pin, pins[pin.upper()].constant) for pin in wanted
                    if pin.upper() in pins and (kind != "analog" or pins[pin.upper()].analog))
        first = pins[own[0][0].upper()] if own else None
        if first is None or (kind == "motor" and first.driver_inverts is None and id_ != "irf520-module"):
            continue  # a motor with no transistor is more than a pin can turn
        active_low = kind in ("buzzer", "motor") and (
            first.driver_inverts if first.driver_inverts is not None else own[0][0] in ("-", "Black"))
        # The makers of these say LOW. The one-channel boards are sold both ways round.
        active_low = active_low or id_ in ("relay-module-2ch", "relay-module-4ch")
        if len(own) == len(wanted) or kind in _ANY_PIN:
            runs = _PCF8574A if id_ == "pcf8574" and "8574A" in part.value.upper() else _ADDRESSES.get(id_, ())
            looks_at = _LOOKS_AT.get(kind, runs)
            mine = next((one.address for one in on_wires if one.ref == ref), None)
            if kind in _LOOKS_AT and mine is not None and not any(first <= mine <= last for first, last in looks_at):
                told: tuple[tuple[int, int], ...] = ((mine, mine),)  # where nobody would look for it
            else:
                told = _told_apart(ref, looks_at, on_wires)
            found.append(Device(kind, ref, name, own, told if kind not in _LOOKS_AT or told != looks_at else (), active_low))
    return tuple(found)


def _told_apart(
    ref: str, runs: tuple[tuple[int, int], ...], on_wires: Sequence[Answering]
) -> tuple[tuple[int, int], ...]:
    """The addresses to ask for a part, less those another part on its wires answers at: a clock
    at 0x68 is not the gyroscope that was moved to 0x69."""
    mine = next((one for one in on_wires if one.ref == ref), None)
    others = {one.address for one in on_wires if mine is not None and one.bus == mine.bus and one.ref != ref}
    asked = [at for first, last in runs for at in range(first, last + 1)]
    if mine is None or not others.intersection(asked):
        return runs
    left: list[tuple[int, int]] = []
    for at in asked:
        if at in others and at != mine.address:
            continue
        if left and left[-1][1] == at - 1:
            left[-1] = (left[-1][0], at)
        else:
            left.append((at, at))
    return tuple(left)


# ---------------------------------------------------------------------------
# The code
# ---------------------------------------------------------------------------

_DHT = """\
// A DHT11 or DHT22: pulled low to wake it, and then forty bits, a one longer than a zero.
bool readDht(int pin, byte *data) {
  pinMode(pin, OUTPUT);
  digitalWrite(pin, LOW);
  delay(20);
  pinMode(pin, INPUT_PULLUP);
  if (pulseIn(pin, HIGH, 1000) == 0) return false;
  for (int i = 0; i < 40; i++) {
    unsigned long high = pulseIn(pin, HIGH, 1000);
    if (high == 0) return false;
    data[i / 8] = data[i / 8] << 1 | (high > 45);
  }
  return byte(data[0] + data[1] + data[2] + data[3]) == data[4];
}
"""
_ONE_WIRE = """\
// A DS18B20 alone on its wire: a short low is a one, a long low a zero.
byte oneWire(int pin, byte out) {
  byte in = 0;
  for (int i = 0; i < 8; i++) {
    noInterrupts();
    digitalWrite(pin, LOW);
    pinMode(pin, OUTPUT);
    delayMicroseconds(3);
    if (out >> i & 1) pinMode(pin, INPUT_PULLUP);
    delayMicroseconds(8);
    in |= digitalRead(pin) << i;
    delayMicroseconds(55);
    pinMode(pin, INPUT_PULLUP);
    interrupts();
    delayMicroseconds(5);
  }
  return in;
}

bool wakeOneWire(int pin) {
  digitalWrite(pin, LOW);
  pinMode(pin, OUTPUT);
  delayMicroseconds(500);
  pinMode(pin, INPUT_PULLUP);
  delayMicroseconds(70);
  bool here = digitalRead(pin) == LOW;
  delayMicroseconds(430);
  return here;
}

bool readDs18b20(int pin, float &celsius) {
  if (!wakeOneWire(pin)) return false;
  oneWire(pin, 0xCC);
  oneWire(pin, 0x44);
  delay(750);
  if (!wakeOneWire(pin)) return false;
  oneWire(pin, 0xCC);
  oneWire(pin, 0xBE);
  byte low = oneWire(pin, 0xFF), high = oneWire(pin, 0xFF);
  celsius = int16_t(high << 8 | low) / 16.0;
  return true;
}
"""
_DISTANCE = """\
// An HC-SR04: ten microseconds on TRIG, and ECHO is high for as long as the sound was away.
// It is counted by hand, and what Serial still has to say would shorten it: 26 cm for 29.
float distanceCm(int trig, int echo) {
  Serial.flush();
  digitalWrite(trig, HIGH);
  delayMicroseconds(10);
  digitalWrite(trig, LOW);
  return pulseIn(echo, HIGH, 30000) / 58.0;
}
"""
_BEEP = """\
// A fifth of a second at 2 kHz: a buzzer that needs a tone has one, one that does not sounds too.
void beep(int pin, int on) {
  for (int i = 0; i < 400; i++) {
    digitalWrite(pin, on);
    delayMicroseconds(250);
    digitalWrite(pin, !on);
    delayMicroseconds(250);
  }
}
"""
_SERVO = """\
// Half a second of pulses, which is how a servo is told where to turn: 1000 to 2000 us.
void turnServo(int pin, int us) {
  for (int i = 0; i < 25; i++) {
    digitalWrite(pin, HIGH);
    delayMicroseconds(us);
    digitalWrite(pin, LOW);
    delay(18);
  }
}
"""
WATCH_HELPER = """\
// Says so when an input is not what it was.
void watch(int pin, int &was, const __FlashStringHelper *name) {
  int now = digitalRead(pin);
  if (now == was) return;
  was = now;
  Serial.print(name);
  Serial.println(now ? F(": HIGH") : F(": LOW"));
  delay(20);
}
"""
_FIND = """\
// The first address something answers at, or 0.
byte findI2c(byte first, byte last) {
  for (byte at = first; at <= last; at++) {
    Wire.beginTransmission(at);
    if (Wire.endTransmission() == 0) return at;
  }
  return 0;
}

void sayI2c(const __FlashStringHelper *name, byte at) {
  Serial.print(name);
  if (at == 0) {
    Serial.println(F(": no answer"));
    return;
  }
  Serial.print(F(": answers at 0x"));
  Serial.println(at, HEX);
}
"""
_LCD = """\
// An LCD behind a PCF8574: half a byte at a time, bit 0 RS, bit 2 E, bit 3 the light.
void lcdByte(byte at, byte value, bool letter) {
  for (int half = 4; half >= 0; half -= 4) {
    byte out = (value >> half & 15) << 4 | 8 | letter;
    Wire.beginTransmission(at);
    Wire.write(byte(out | 4));
    Wire.write(out);
    Wire.endTransmission();
    delayMicroseconds(50);
  }
}

// The one at an address, or the one there is.
byte tryLcd(const char *words, byte at = 0) {
  if (at) at = findI2c(at, at);
  else if ((at = findI2c(0x27, 0x27)) == 0) at = findI2c(0x3F, 0x3F);
  if (at == 0) return 0;
  const byte wake[] = {0x33, 0x33, 0x32, 0x28, 0x0C, 0x06, 0x01};
  for (byte one : wake) {
    lcdByte(at, one, false);
    delay(5);
  }
  while (*words) lcdByte(at, *words++, true);
  return at;
}
"""
_OLED = """\
// Where the glass begins: an SH1106 has 132 columns, and 128 of them are behind it from the third on.
byte oledFirst = 0;

// Where the next dots of an SSD1306 or an SH1106 go: one of eight rows and a column, the one way both know.
void oledAt(byte at, byte row, byte x) {
  x += oledFirst;
  const byte where[] = {0x00, byte(0xB0 | row), byte(x & 15), byte(0x10 | x >> 4)};
  Wire.beginTransmission(at);
  Wire.write(where, sizeof where);
  Wire.endTransmission();
}

// One of them, 128 x 64, switched on and ready for its dots: the one at an address, or the one there is.
byte wakeOled(byte at = 0) {
  at = at ? findI2c(at, at) : findI2c(0x3C, 0x3D);
  if (at == 0) return 0;
  const byte wake[] = {0x00, 0xAE, 0xA8, 0x3F, 0x8D, 0x14, 0x20, 0x02, 0xDA, 0x12, 0x81, 0xCF,
                       0xA4, 0xA6, 0xA1, 0xC8, 0xAF};
  Wire.beginTransmission(at);
  Wire.write(wake, sizeof wake);
  Wire.endTransmission();
  return at;
}

// Squares, the other way round every time.
byte tryOled(byte at = 0) {
  static bool others[2];
  at = wakeOled(at);
  bool other = others[at & 1] = !others[at & 1];
  for (int sent = 0; at && sent < 1024; sent += 16) {
    if (sent % 128 == 0) oledAt(at, sent / 128, 0);
    Wire.beginTransmission(at);
    Wire.write(byte(0x40));
    for (int i = sent; i < sent + 16; i++) Wire.write(byte((i / 16 + i / 128 + other) % 2 ? 0xFF : 0x00));
    Wire.endTransmission();
  }
  return at;
}
"""
_TM1637 = """\
// A TM1637: like I2C without an address, and the lowest bit first.
void tm1637Send(int clk, int dio, const byte *bytes, int count) {
  digitalWrite(dio, LOW);
  for (int n = 0; n < count; n++) {
    for (int i = 0; i < 9; i++) {
      delayMicroseconds(5);
      digitalWrite(clk, LOW);
      digitalWrite(dio, i < 8 ? bytes[n] >> i & 1 : LOW);
      delayMicroseconds(5);
      digitalWrite(clk, HIGH);
    }
  }
  digitalWrite(clk, LOW);
  digitalWrite(dio, LOW);
  delayMicroseconds(5);
  digitalWrite(clk, HIGH);
  delayMicroseconds(5);
  digitalWrite(dio, HIGH);
}

void showNumber(int clk, int dio, int number) {
  const byte shapes[] = {0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F};
  byte digits[5] = {0xC0};
  for (int i = 4; i > 0; i--, number /= 10) digits[i] = shapes[number % 10];
  const byte write = 0x40, on = 0x8B;
  tm1637Send(clk, dio, &write, 1);
  tm1637Send(clk, dio, digits, 5);
  tm1637Send(clk, dio, &on, 1);
}
"""
_MAX7219 = """\
// A MAX7219: which row, and its eight dots. In a chain of them each passes on what it is sent
// after its own, so the same said four times reaches every one of up to four.
void max7219Send(int din, int cs, int clk, byte where, byte what, byte chips) {
  digitalWrite(cs, LOW);
  while (chips--) {
    shiftOut(din, clk, MSBFIRST, where);
    shiftOut(din, clk, MSBFIRST, what);
  }
  digitalWrite(cs, HIGH);
}

void tryMatrix(int din, int cs, int clk) {
  static bool other = false;
  other = !other;
  const byte wake[] = {0x0F, 0, 0x09, 0, 0x0A, 3, 0x0B, 7, 0x0C, 1};
  for (int i = 0; i < 10; i += 2) max7219Send(din, cs, clk, wake[i], wake[i + 1], 4);
  for (byte row = 1; row <= 8; row++) max7219Send(din, cs, clk, row, (row + other) % 2 ? 0xAA : 0x55, 4);
}
"""
_PANEL = """\
// A byte to a display on SPI, by hand, so that any pins do: a setting, or a piece of the picture.
void panelSend(int clk, int din, int cs, int dc, bool picture, byte value) {
  digitalWrite(dc, picture);
  digitalWrite(cs, LOW);
  shiftOut(din, clk, MSBFIRST, value);
  digitalWrite(cs, HIGH);
}
"""
_TFT = """\
// A colour display, ST7735, ST7789 or ILI9341: a square of 48 by 48 dots, three stripes of colour in
// another order every time. Which colours they are is up to the display: these chips differ in that.
void tryTft(int clk, int din, int cs, int dc, int rst) {
  static byte turn = 0;
  turn++;
  pinMode(clk, OUTPUT);
  pinMode(din, OUTPUT);
  digitalWrite(rst, LOW);
  delay(10);
  digitalWrite(rst, HIGH);
  delay(120);
  // Awake, sixteen bits to a dot, on, and which dots; what is over 0x100 is a setting's value.
  const int wake[] = {0x11, 0x3A, 0x155, 0x29, 0x2A, 0x100, 0x13C, 0x100, 0x16B,
                      0x2B, 0x100, 0x13C, 0x100, 0x16B, 0x2C};
  for (int one : wake) {
    panelSend(clk, din, cs, dc, one >= 0x100, one & 0xFF);
    if (one == 0x11) delay(120);
  }
  const unsigned int colours[] = {0xF800, 0x07E0, 0x001F};
  for (int row = 0; row < 48; row++) {
    unsigned int colour = colours[(row / 16 + turn) % 3];
    for (int dot = 0; dot < 48; dot++) {
      panelSend(clk, din, cs, dc, true, colour >> 8);
      panelSend(clk, din, cs, dc, true, colour & 0xFF);
    }
  }
}
"""
_NOKIA = """\
// A Nokia 5110's PCD8544, 84 x 48: squares, the other way round every time.
void tryNokia(int clk, int din, int cs, int dc, int rst) {
  static bool other = false;
  other = !other;
  pinMode(clk, OUTPUT);
  pinMode(din, OUTPUT);
  digitalWrite(rst, LOW);
  delay(10);
  digitalWrite(rst, HIGH);
  const byte wake[] = {0x21, 0xB8, 0x14, 0x20, 0x0C, 0x40, 0x80};
  for (byte one : wake) panelSend(clk, din, cs, dc, false, one);
  for (int i = 0; i < 504; i++) panelSend(clk, din, cs, dc, true, (i % 84 / 12 + i / 84 + other) % 2 ? 0xFF : 0x00);
}
"""
_CARDS = """\
// An RC522 on the controller's own SPI: one of its registers, written, or read where value is -1.
byte cardReader(int cs, byte where, int value) {
  SPI.beginTransaction(SPISettings(4000000, MSBFIRST, SPI_MODE0));
  digitalWrite(cs, LOW);
  SPI.transfer(where << 1 | (value < 0 ? 0x80 : 0));
  byte came = SPI.transfer(value < 0 ? 0 : value);
  digitalWrite(cs, HIGH);
  SPI.endTransaction();
  return came;
}

bool wakeCardReader(int cs, int rst) {
  digitalWrite(rst, LOW);
  delay(2);
  digitalWrite(rst, HIGH);
  delay(50);
  SPI.begin();
  // It waits 3 ms for an answer, speaks as these cards do, and its aerial is on.
  const byte wake[] = {0x2A, 0x80, 0x2B, 0xA9, 0x2C, 0, 0x2D, 100, 0x15, 0x40, 0x11, 0x3D, 0x14, 0x83};
  for (byte i = 0; i < sizeof wake; i += 2) cardReader(cs, wake[i], wake[i + 1]);
  byte version = cardReader(cs, 0x37, -1);
  SPI.end();
  return version != 0x00 && version != 0xFF;
}

// Says something to the card in front of it, and how many bytes that answered.
byte askCard(int cs, const byte *said, byte count, byte bits, byte *heard) {
  cardReader(cs, 0x01, 0);
  cardReader(cs, 0x04, 0x7F);
  cardReader(cs, 0x0A, 0x80);
  while (count--) cardReader(cs, 0x09, *said++);
  cardReader(cs, 0x01, 0x0C);
  cardReader(cs, 0x0D, 0x80 | bits);
  byte happened = 0;
  for (unsigned long began = millis(); !(happened & 0x21) && millis() - began < 10;) happened = cardReader(cs, 0x04, -1);
  if (!(happened & 0x20)) return 0;
  byte came = cardReader(cs, 0x0A, -1);
  for (byte i = 0; i < came && i < 5; i++) heard[i] = cardReader(cs, 0x09, -1);
  return came;
}

// Whether a card is there, and the four bytes of its number.
bool readCard(int cs, byte *number) {
  const byte anybody = 0x26, who[] = {0x93, 0x20};
  SPI.begin();
  bool here = askCard(cs, &anybody, 1, 7, number) == 2 && askCard(cs, who, 2, 0, number) == 5;
  SPI.end();
  return here;
}

void watchCards(int cs, const __FlashStringHelper *name) {
  byte number[5];
  if (!readCard(cs, number)) return;
  Serial.print(name);
  Serial.print(F(": card"));
  for (byte i = 0; i < 4; i++) {
    Serial.print(number[i] < 16 ? F(" 0") : F(" "));
    Serial.print(number[i], HEX);
  }
  Serial.println(F(""));
  delay(200);
}
"""
_KEYPAD = """\
// Four rows by four columns: a row is pulled low, and a key held in it pulls its column.
void watchKeys(const int *rows, const int *columns) {
  for (int r = 0; r < 4; r++) {
    pinMode(rows[r], OUTPUT);
    digitalWrite(rows[r], LOW);
    delayMicroseconds(20);
    for (int c = 0; c < 4; c++) {
      if (digitalRead(columns[c]) == LOW) {
        Serial.print(F("key "));
        Serial.println("123A456B789C*0#D"[r * 4 + c]);
        delay(200);
      }
    }
    pinMode(rows[r], INPUT_PULLUP);
  }
}
"""
_ENCODER = """\
// A click is one low on the first pin; the second says which way it went.
void watchTurns(int clk, int dt, int &was, int &turned, const __FlashStringHelper *name) {
  int now = digitalRead(clk);
  if (now == LOW && was == HIGH) {
    turned += digitalRead(dt) == HIGH ? 1 : -1;
    Serial.print(name);
    Serial.print(F(": "));
    Serial.println(turned);
  }
  was = now;
  delay(1);
}
"""
_PLAYER = """\
// A DFPlayer on two pins, at 9600 baud: ten bytes go to it, and where it is there ten come back.
bool tellPlayer(int to, int from, byte what, byte value) {
  int check = -(0xFF + 0x06 + what + 1 + value);
  const byte said[] = {0x7E, 0xFF, 0x06, what, 1, 0, value, byte(check >> 8), byte(check), 0xEF};
  for (byte i = 0; i < sizeof said; i++) {
    unsigned int bits = 0x200 | said[i] << 1;
    noInterrupts();
    for (byte bit = 0; bit < 10; bit++, bits >>= 1) {
      digitalWrite(to, bits & 1);
      delayMicroseconds(101);
    }
    interrupts();
  }
  for (unsigned long began = millis(); digitalRead(from) == HIGH;) {
    if (millis() - began > 200) return false;
  }
  byte came = 0;
  noInterrupts();
  delayMicroseconds(50);
  for (byte bit = 0; bit < 8; bit++) {
    delayMicroseconds(101);
    came |= digitalRead(from) << bit;
  }
  interrupts();
  delay(20);
  return came == 0x7E;
}

// Its first track, two thirds loud. It is a second or two looking at its card when it is switched on.
bool tryPlayer(int to, int from) {
  for (byte i = 0; i < 10; i++) {
    if (tellPlayer(to, from, 0x06, 20)) return tellPlayer(to, from, 0x03, 1);
  }
  return false;
}
"""
_GPS = """\
// What comes in on a pin at 9600 baud: the next byte, or -1 where none begins in that many milliseconds.
int hearByte(int from, unsigned int wait) {
  unsigned long began = millis();
  while (digitalRead(from) == LOW) {
    if (millis() - began > wait) return -1;
  }
  while (digitalRead(from) == HIGH) {
    if (millis() - began > wait) return -1;
  }
  byte came = 0;
  noInterrupts();
  delayMicroseconds(50);
  for (byte bit = 0; bit < 8; bit++) {
    delayMicroseconds(101);
    came |= digitalRead(from) << bit;
  }
  interrupts();
  return came;
}

// A GPS talks by itself, once a second: 2 where it knows its place, 1 where it does not yet, 0 for silence.
byte hearGps(int from) {
  byte heard = 0;
  for (unsigned long began = millis(); millis() - began < 2500;) {
    if (hearByte(from, 1200) != '$') continue;
    heard = 1;
    char said[5];
    for (byte i = 0; i < 5; i++) said[i] = hearByte(from, 20);
    if (said[2] != 'R' || said[3] != 'M' || said[4] != 'C') continue;
    int one = 0;
    for (byte commas = 0; commas < 2 && one >= 0; commas += one == ',') one = hearByte(from, 20);
    return hearByte(from, 20) == 'A' ? 2 : 1;
  }
  return heard;
}
"""
_AIR = """\
// A line through a Bluetooth module or a radio, at the 9600 baud it is sold with. Nothing may come between
// the bits of a letter: what Serial is still printing would make them too long.
void sayThrough(int to, const char *text) {
  for (; *text; text++) {
    unsigned int bits = 0x200 | byte(*text) << 1;
    noInterrupts();
    for (byte bit = 0; bit < 10; bit++, bits >>= 1) {
      digitalWrite(to, bits & 1);
      delayMicroseconds(101);
    }
    interrupts();
  }
}
"""
_SCALE = """\
// An HX711: DAT goes low when it has weighed, and 24 bits come out with SCK. No weight is not nought yet.
bool readScale(int dat, int sck, long &weighs) {
  for (unsigned long began = millis(); digitalRead(dat) == HIGH;) {
    if (millis() - began > 1000) return false;
  }
  weighs = 0;
  for (byte i = 0; i < 25; i++) {
    digitalWrite(sck, HIGH);
    delayMicroseconds(1);
    if (i < 24) weighs = weighs << 1 | digitalRead(dat);
    digitalWrite(sck, LOW);
  }
  if (weighs & 0x800000) weighs -= 0x1000000;
  return true;
}
"""
_HOT = """\
// The first sixteen bits of a thermocouple's amplifier, a quarter of a degree a step. In a MAX6675 (coldest
// is 0) bit 2 says that no thermocouple is on it, in a MAX31855 bit 0. Gives 2 for a temperature, 1 for no
// thermocouple and 0 for no answer.
byte readHot(int clock, int out, int select, bool below, float &celsius) {
  digitalWrite(clock, LOW);
  digitalWrite(select, LOW);
  delayMicroseconds(10);
  unsigned int said = 0;
  for (byte i = 0; i < 16; i++) {
    said = said << 1 | digitalRead(out);
    digitalWrite(clock, HIGH);
    delayMicroseconds(10);
    digitalWrite(clock, LOW);
    delayMicroseconds(10);
  }
  digitalWrite(select, HIGH);
  if (said & (below ? 2 : 0x8002)) return 0;
  if (said & (below ? 1 : 4)) return 1;
  celsius = below ? (int16_t(said) >> 2) * 0.25 : (said >> 3) * 0.25;
  return 2;
}
"""
_SD = """\
// A memory card on the controller's own SPI: what it answers to one command.
byte askSd(int cs, byte command, unsigned long with, byte check) {
  digitalWrite(cs, HIGH);
  SPI.transfer(0xFF);
  digitalWrite(cs, LOW);
  SPI.transfer(0xFF);
  SPI.transfer(0x40 | command);
  for (int shift = 24; shift >= 0; shift -= 8) SPI.transfer(with >> shift);
  SPI.transfer(check);
  byte said = 0xFF;
  for (byte i = 0; i < 10 && (said & 0x80); i++) said = SPI.transfer(0xFF);
  return said;
}

// Wakes the card and reads its first block. Nothing is written to it.
bool readSd(int cs) {
  SPI.begin();
  SPI.beginTransaction(SPISettings(250000, MSBFIRST, SPI_MODE0));
  digitalWrite(cs, HIGH);
  for (byte i = 0; i < 10; i++) SPI.transfer(0xFF);
  byte said = 0xFF;
  for (byte i = 0; i < 10 && said != 1; i++) said = askSd(cs, 0, 0, 0x95);
  bool reads = said == 1;
  if (reads) {
    askSd(cs, 8, 0x1AA, 0x87);
    for (unsigned long began = millis(); said && millis() - began < 1000;) {
      askSd(cs, 55, 0, 0xFF);
      said = askSd(cs, 41, 0x40000000, 0xFF);
    }
    reads = !said && !askSd(cs, 17, 0, 0xFF);
  }
  if (reads) {
    said = 0xFF;
    for (unsigned long began = millis(); said == 0xFF && millis() - began < 300;) said = SPI.transfer(0xFF);
    reads = said == 0xFE;
    for (int i = 0; i < 514; i++) SPI.transfer(0xFF);
  }
  digitalWrite(cs, HIGH);
  SPI.transfer(0xFF);
  SPI.endTransaction();
  SPI.end();
  return reads;
}
"""
_RADIO = """\
// An nRF24L01 on the controller's own SPI: what is written to its first register is read back.
bool findRadio(int csn) {
  byte came = 0;
  delay(100);  // it is that long waking up
  SPI.begin();
  for (byte i = 0; i < 2; i++) {
    SPI.beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE0));
    digitalWrite(csn, LOW);
    SPI.transfer(i ? 0x00 : 0x20);
    came = SPI.transfer(i ? 0x00 : 0x0C);
    digitalWrite(csn, HIGH);
    SPI.endTransaction();
  }
  SPI.end();
  return came == 0x0C;
}
"""
_BRIDGE = """\
// A motor on two inputs of its driver: one way, and then the other.
void turnMotor(int one, int two) {
  for (byte way = 0; way < 2; way++) {
    digitalWrite(way ? two : one, HIGH);
    delay(800);
    digitalWrite(way ? two : one, LOW);
    delay(400);
  }
}
"""
_STEPPER = """\
// 200 steps one way and 200 back: a whole turn of most motors.
void stepMotor(int step, int direction) {
  for (byte way = 0; way < 2; way++) {
    digitalWrite(direction, way ? LOW : HIGH);
    for (int i = 0; i < 200; i++) {
      digitalWrite(step, HIGH);
      delay(1);
      digitalWrite(step, LOW);
      delay(2);
    }
    delay(300);
  }
}
"""
_COILS = """\
// The four coils of a 28BYJ-48, two at a time: a quarter turn, and back.
void turnCoils(int a, int b, int c, int d) {
  const int coils[] = {a, b, c, d};
  for (int i = 0; i < 1024; i++) {
    byte at = i < 512 ? i % 4 : 3 - i % 4;
    for (byte k = 0; k < 4; k++) digitalWrite(coils[k], k == at || k == (at + 1) % 4);
    delay(3);
  }
  for (byte k = 0; k < 4; k++) digitalWrite(coils[k], LOW);
}
"""
_SHIFT = """\
// A shift register's eight outputs, one after another.
void tryOutputs(int data, int clock, int latch) {
  for (int at = 0; at <= 8; at++) {
    digitalWrite(latch, LOW);
    shiftOut(data, clock, MSBFIRST, at < 8 ? 1 << at : 0);
    digitalWrite(latch, HIGH);
    delay(150);
  }
}
"""
_CHANNELS = """\
// One of an MCP3008's eight inputs, from 0 to 1023, on the controller's own SPI. An MCP3208 is asked
// the same way: these are the first ten of its twelve bits.
int readChannel(int cs, byte channel) {
  SPI.begin();
  SPI.beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE0));
  digitalWrite(cs, LOW);
  SPI.transfer(1);
  int reads = (SPI.transfer(0x80 | channel << 4) & 3) << 8;
  reads |= SPI.transfer(0);
  digitalWrite(cs, HIGH);
  SPI.endTransaction();
  SPI.end();
  return reads;
}
"""
_STRIP = """\
// A strip of WS2812B: each LED takes 24 bits, a long HIGH for a one and a short one for a zero, and
// passes the rest on. An AVR times them by its clock's cycles, with nothing to interrupt it.
#if defined(__AVR__)
#if F_CPU >= 16000000L
#define SHORT_WAIT "nop\\n nop\\n nop\\n"
#define LONG_WAIT "nop\\n nop\\n nop\\n nop\\n nop\\n"
#else
#define SHORT_WAIT
#define LONG_WAIT "nop\\n"
#endif
void sendStrip(int pin, const byte *colours, int count) {
  volatile uint8_t *port = portOutputRegister(digitalPinToPort(pin));
  noInterrupts();
  byte high = *port | digitalPinToBitMask(pin), low = *port & ~digitalPinToBitMask(pin);
  while (count--) {
    byte value = *colours++, bits = 8;
    asm volatile(
      "1: st %a2, %3\\n" SHORT_WAIT
      "sbrs %0, 7\\n st %a2, %4\\n lsl %0\\n" LONG_WAIT
      "st %a2, %4\\n" SHORT_WAIT
      "dec %1\\n brne 1b\\n"
      : "+r"(value), "+r"(bits) : "e"(port), "r"(high), "r"(low));
  }
  interrupts();
}
#else
// An ESP32 has a part that sends pulses by itself, here in steps of 0.1 microseconds. Its Arduino core
// calls it another way from version 3 on.
void sendStrip(int pin, const byte *colours, int count) {
  static rmt_data_t pulses[180 * 8];
  int size = min(count, 180) * 8;
  for (int at = 0; at < size; at++) {
    bool one = colours[at / 8] >> (7 - at % 8) & 1;
    pulses[at].level0 = 1;
    pulses[at].duration0 = one ? 8 : 4;
    pulses[at].level1 = 0;
    pulses[at].duration1 = one ? 4 : 8;
  }
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  if (rmtInit(pin, RMT_TX_MODE, RMT_MEM_NUM_BLOCKS_1, 10000000)) rmtWrite(pin, pulses, size, RMT_WAIT_FOR_EVER);
#else
  static rmt_obj_t *senders[64];
  if (!senders[pin]) {
    senders[pin] = rmtInit(pin, RMT_TX_MODE, RMT_MEM_64);
    if (senders[pin]) rmtSetTick(senders[pin], 100);
  }
  if (senders[pin]) rmtWriteBlocking(senders[pin], pulses, size);
#endif
}
#endif

void tryStrip(int pin) {
  byte colours[180];  // Green, red and blue for each of sixty.
  for (byte first = 0; first < 4; first++) {
    for (byte at = 0; at < 180; at++) colours[at] = first < 3 && (at / 3 + first) % 3 == at % 3 ? 40 : 0;
    sendStrip(pin, colours, 180);
    delay(300);
  }
}
"""
_LETTERS = """\
// An LCD told over four of its data wires: half a byte at a time, the upper one first.
void lcdHalf(const int pins[], byte half) {
  for (byte i = 0; i < 4; i++) digitalWrite(pins[2 + i], half >> i & 1);
  digitalWrite(pins[1], HIGH);
  delayMicroseconds(2);
  digitalWrite(pins[1], LOW);
  delayMicroseconds(50);
}

void lcdSend(const int pins[], byte value, bool letter) {
  digitalWrite(pins[0], letter);
  lcdHalf(pins, value >> 4);
  lcdHalf(pins, value & 15);
}

void tryLetters(const int pins[], const char *words) {
  const byte wake[] = {0x33, 0x32, 0x28, 0x0C, 0x06, 0x01};
  for (byte one : wake) {
    lcdSend(pins, one, false);
    delay(5);
  }
  while (*words) lcdSend(pins, *words++, true);
}
"""
_HELPERS: Mapping[DeviceKind, str] = {
    "dht": _DHT, "ds18b20": _ONE_WIRE, "distance": _DISTANCE, "buzzer": _BEEP, "servo": _SERVO,
    "digital": WATCH_HELPER, "contact": WATCH_HELPER, "i2c": _FIND, "lcd": _LCD, "oled": _OLED,
    "tm1637": _TM1637, "max7219": _MAX7219, "keypad": _KEYPAD, "encoder": _ENCODER,
    "tft": _TFT, "nokia": _NOKIA, "rfid": _CARDS, "player": _PLAYER,
    "radio": _RADIO, "bridge": _BRIDGE, "stepper": _STEPPER, "coils": _COILS,
    "gps": _GPS, "air": _AIR, "scale": _SCALE, "max6675": _HOT, "max31855": _HOT, "sd": _SD, "shift": _SHIFT, "channels": _CHANNELS,
    "strip": _STRIP, "letters": _LETTERS,
}


def helpers(found: Sequence[Device]) -> list[str]:
    """The functions the lines below call, each once."""
    used = [_FIND] if any(one.kind in I2C_KINDS for one in found) else []
    used += [_PANEL] if any(one.kind in PANEL_KINDS for one in found) else []
    used += [_HELPERS[one.kind] for one in found if one.kind in _HELPERS]
    return list(dict.fromkeys(used))


def all_helpers() -> list[str]:
    """Every one of them, for the board tester, which is built before there is a board."""
    return [_FIND, _PANEL, *dict.fromkeys(helper for helper in _HELPERS.values() if helper != _FIND)]


def _said(one: Device) -> str:
    """The part's name as the sketch prints it, inside a C string."""
    return " ".join(f"{one.ref} {one.name}".split()).replace("\\", "\\\\").replace('"', '\\"')


def state_lines(found: Sequence[Device]) -> list[str]:
    """What the watched parts are remembered in between two looks."""
    lines = []
    for one in found:
        if one.kind in ("contact", "digital"):
            lines += [f"int was_{pin} = -1;" for pin in one.constants]
        elif one.kind == "encoder":
            lines.append(f"int was_{one.constants[0]} = HIGH, turned_{one.constants[0]} = 0;")
        elif one.kind == "keypad":
            for what, names in (("rows", one.constants[:4]), ("columns", one.constants[4:])):
                lines.append(f"const int {what}_{_ident(one.ref)}[] = {{{', '.join(names)}}};")
    return lines


def _ident(ref: str) -> str:
    return "".join(c if c.isascii() and c.isalnum() else "_" for c in ref)


def _first_column(one: Device) -> int:
    return 2 if "SH1106" in one.name.upper() else 0


def setup_lines(found: Sequence[Device]) -> list[str]:
    lines = []
    for one in found:
        if one.kind == "oled" and _first_column(one):
            lines.append("oledFirst = 2;")
        elif one.kind in ("buzzer", "motor"):
            if one.active_low:
                lines.append(f"digitalWrite({one.constants[0]}, HIGH);")
            lines.append(f"pinMode({one.constants[0]}, OUTPUT);")
        elif one.kind == "relay-module":
            for pin in one.constants:  # High before it is an output, or every relay pulls in at once.
                lines += [f"digitalWrite({pin}, HIGH);"] if one.active_low else []
                lines.append(f"pinMode({pin}, OUTPUT);")
        elif one.kind in ("servo", "max7219", "shift", "strip", "letters"):
            lines += [f"pinMode({pin}, OUTPUT);" for pin in one.constants]
        elif one.kind in PANEL_KINDS:
            _clock, _data, select, _which, reset = one.constants
            for pin in one.constants:
                lines += [f"digitalWrite({pin}, HIGH);"] if pin in (select, reset) else []
                lines.append(f"pinMode({pin}, OUTPUT);")
        elif one.kind in ("bridge", "stepper", "coils"):
            awake = one.constants[4:] if one.kind == "bridge" else ()
            for pin in one.constants:
                lines += [f"digitalWrite({pin}, {'HIGH' if pin in awake else 'LOW'});", f"pinMode({pin}, OUTPUT);"]
        elif one.kind == "radio":
            _clock, _to, _from, select, enable = one.constants
            lines += [f"digitalWrite({select}, HIGH);", f"pinMode({select}, OUTPUT);",
                      f"digitalWrite({enable}, LOW);", f"pinMode({enable}, OUTPUT);"]
        elif one.kind == "rfid":
            lines += [line for pin in one.constants[3:]
                      for line in (f"digitalWrite({pin}, HIGH);", f"pinMode({pin}, OUTPUT);")]
        elif one.kind in ("sd", "channels"):
            lines += [f"digitalWrite({one.constants[3]}, HIGH);", f"pinMode({one.constants[3]}, OUTPUT);"]
        elif one.kind == "player":
            lines += [f"digitalWrite({one.constants[0]}, HIGH);", f"pinMode({one.constants[0]}, OUTPUT);",
                      f"pinMode({one.constants[1]}, INPUT);"]
        elif one.kind == "air":
            lines += [f"digitalWrite({one.constants[0]}, HIGH);", f"pinMode({one.constants[0]}, OUTPUT);",
                      f"pinMode({one.constants[1]}, INPUT_PULLUP);"]
        elif one.kind == "scale":
            lines += [f"pinMode({one.constants[0]}, INPUT_PULLUP);", f"pinMode({one.constants[1]}, OUTPUT);"]
        elif one.kind in ("max6675", "max31855"):
            lines += [f"digitalWrite({one.constants[2]}, HIGH);", f"pinMode({one.constants[2]}, OUTPUT);",
                      f"pinMode({one.constants[0]}, OUTPUT);", f"pinMode({one.constants[1]}, INPUT_PULLUP);"]
        elif one.kind == "tm1637":
            for pin in one.constants:
                lines += [f"digitalWrite({pin}, HIGH);", f"pinMode({pin}, OUTPUT);"]
        elif one.kind == "distance":
            lines += [f"pinMode({one.constants[0]}, OUTPUT);", f"pinMode({one.constants[1]}, INPUT);"]
        elif one.kind in ("digital", "remote"):
            lines.append(f"pinMode({one.constants[0]}, INPUT);")
        elif one.kind in ("contact", "dht", "ds18b20", "encoder", "keypad", "gps"):
            lines += [f"pinMode({pin}, INPUT_PULLUP);" for pin in one.constants]
    if any(one.kind == "dht" for one in found):
        lines.append("delay(2000);  // a DHT answers nothing in its first second or two")
    elif any(one.kind in ("max6675", "max31855") for one in found):
        lines.append("delay(250);  // a thermocouple's amplifier measures once before it has anything to say")
    return list(dict.fromkeys(lines))


def loop_lines(found: Sequence[Device], *, serial: bool = True) -> list[str]:
    """One try of every part that is not only watched."""
    lines: list[str] = []
    for one in found:
        code = _try(one, _said(one), serial=serial)
        if code:
            lines += ["", f"// {_said(one)}".rstrip("\\ "), *code]
    return lines


def _try(one: Device, said: str, *, serial: bool) -> list[str]:
    pins = ", ".join(one.constants)
    on, off = ("LOW", "HIGH") if one.active_low else ("HIGH", "LOW")
    match one.kind:
        case "dht":
            eleven = "11" in one.name
            warmth = "data[2]" if eleven else "((data[2] & 127) << 8 | data[3]) / (data[2] & 128 ? -10.0 : 10.0)"
            wet = "data[0]" if eleven else "(data[0] << 8 | data[1]) / 10.0"
            return [
                "{", "  byte data[5];", f'  Serial.print(F("{said}: "));',
                f"  if (readDht({pins}, data)) {{", f"    Serial.print({warmth});",
                '    Serial.print(F(" C, "));', f"    Serial.print({wet});", '    Serial.println(F(" %"));',
                "  } else {", '    Serial.println(F("no answer"));', "  }", "}",
            ]
        case "ds18b20":
            return [
                "{", "  float celsius;", f'  Serial.print(F("{said}: "));',
                f"  if (readDs18b20({pins}, celsius)) {{", "    Serial.print(celsius);",
                '    Serial.println(F(" C"));', "  } else {", '    Serial.println(F("no answer"));', "  }", "}",
            ]
        case "distance":
            return [
                "{", f"  float cm = distanceCm({pins});", f'  Serial.print(F("{said}: "));',
                "  if (cm > 0) {", "    Serial.print(cm);", '    Serial.println(F(" cm"));',
                "  } else {", '    Serial.println(F("no echo"));', "  }", "}",
            ]
        case "buzzer":
            return [*_announce(f"{said}: beeps", serial), f"beep({one.constants[0]}, {on});"]
        case "motor":
            return [*_announce(f"{said}: runs", serial), f"digitalWrite({one.constants[0]}, {on});", "delay(1000);",
                    f"digitalWrite({one.constants[0]}, {off});", "delay(500);"]
        case "servo":
            return [*_announce(f"{said}: turns", serial), *(f"turnServo({pins}, {us});" for us in (1000, 2000, 1500))]
        case "relay-module":
            # Some boards switch on a LOW and some on a HIGH: it is heard either way.
            return [*_announce(f"{said}: clicks", serial),
                    *(line for pin in one.constants for line in (
                        f"digitalWrite({pin}, {on});", "delay(800);", f"digitalWrite({pin}, {off});", "delay(800);"))]
        case "analog":
            return [line for pin, constant in one.pins for line in (
                f'Serial.print(F("{said}{"" if len(one.pins) == 1 else f" {pin}"}: "));',
                f"Serial.println(analogRead({constant}));")]
        case "i2c":
            looked = ""
            for first, last in one.addresses:
                look = f"findI2c(0x{first:02X}, 0x{last:02X})"
                looked = f"max({looked}, {look})" if looked else look
            return [f'sayI2c(F("{said}"), {looked});'] if looked else []
        case "lcd":
            return [f'sayI2c(F("{said}"), tryLcd("Hello!"{f", 0x{one.addresses[0][0]:02X}" if one.addresses else ""}));']
        case "oled":
            if not one.addresses:
                return [f'sayI2c(F("{said}"), tryOled());']
            return [f"oledFirst = {_first_column(one)};", f'sayI2c(F("{said}"), tryOled(0x{one.addresses[0][0]:02X}));']
        case "tm1637":
            return [*_announce(f"{said}: counts", serial), f"showNumber({pins}, millis() / 1000 % 10000);"]
        case "max7219":
            return [*_announce(f"{said}: every other dot", serial), f"tryMatrix({pins});"]
        case "tft":
            return [*_announce(f"{said}: three stripes of colour", serial), f"tryTft({pins});"]
        case "nokia":
            return [*_announce(f"{said}: squares", serial), f"tryNokia({pins});"]
        case "bridge":
            return [*_announce(f"{said}: turns", serial),
                    *(f"turnMotor({a}, {b});" for a, b in zip(one.constants[:4:2], one.constants[1:4:2], strict=True))]
        case "stepper":
            return [*_announce(f"{said}: turns", serial), f"stepMotor({pins});"]
        case "coils":
            return [*_announce(f"{said}: turns", serial), f"turnCoils({pins});"]
        case "radio":
            return [f'Serial.print(F("{said}: "));',
                    f'Serial.println(findRadio({one.constants[3]}) ? F("answers") : F("no answer"));']
        case "sd":
            return [f'Serial.print(F("{said}: "));',
                    f'Serial.println(readSd({one.constants[3]}) ? F("reads its card") : F("no card answers"));']
        case "shift":
            return [*_announce(f"{said}: one output after another", serial), f"tryOutputs({pins});"]
        case "strip":
            return [*_announce(f"{said}: runs through its colours", serial), f"tryStrip({pins});"]
        case "letters":
            return ["{", *(f"  {line}" for line in _announce(f"{said}: writes Hello!", serial)),
                    f"  const int pins[] = {{{pins}}};", '  tryLetters(pins, "Hello!");', "}"]
        case "channels":
            return [f'Serial.print(F("{said}:"));', "for (byte channel = 0; channel < 8; channel++) {",
                    "  Serial.print(' ');", f"  Serial.print(readChannel({one.constants[3]}, channel));", "}", "Serial.println();"]
        case "player":
            return [f'Serial.print(F("{said}: "));',
                    f'Serial.println(tryPlayer({pins}) ? F("plays") : F("no answer"));']
        case "gps":
            return ["{", f"  byte heard = hearGps({pins});", f'  Serial.print(F("{said}: "));',
                    '  Serial.println(heard == 2 ? F("knows its place") : heard ? F("looks for satellites") : F("no answer"));', "}"]
        case "air":
            return [*_announce(f"{said}: says hello", serial), f'sayThrough({one.constants[0]}, "Hello!\\r\\n");']
        case "scale":
            return ["{", "  long weighs;", f"  bool there = readScale({pins}, weighs);", f'  Serial.print(F("{said}: "));',
                    "  if (there) Serial.println(weighs);", '  else Serial.println(F("no answer"));', "}"]
        case "max6675" | "max31855":
            below = "true" if one.kind == "max31855" else "false"
            return ["{", "  float celsius;", f"  byte there = readHot({pins}, {below}, celsius);",
                    f'  Serial.print(F("{said}: "));', "  if (there == 2) {", "    Serial.print(celsius);",
                    '    Serial.println(F(" C"));', "  } else {",
                    '    Serial.println(there ? F("no thermocouple") : F("no answer"));', "  }", "}"]
        case "rfid":
            return [f'Serial.print(F("{said}: "));',
                    f'Serial.println(wakeCardReader({", ".join(one.constants[3:])}) ? F("answers") : F("no answer"));']
        case _:
            return []


def _announce(what: str, serial: bool) -> list[str]:
    return [f'Serial.println(F("{what}"));'] if serial else []


def watch_lines(found: Sequence[Device]) -> list[str]:
    """What is looked at over and over in the pause between two rounds."""
    lines = []
    for one in found:
        said, pins = _said(one), one.constants
        if one.kind in ("contact", "digital"):
            for name, pin in one.pins:
                which = "" if len(pins) == 1 else f" {name}"
                lines.append(f'watch({pin}, was_{pin}, F("{said}{which}"));')
        elif one.kind == "remote":
            lines += [f"if (digitalRead({pins[0]}) == LOW) {{", f'  Serial.println(F("{said}: hears a remote"));',
                      "  delay(200);", "}"]
        elif one.kind == "rfid":
            lines.append(f'watchCards({pins[3]}, F("{said}"));')
        elif one.kind == "keypad":
            lines.append(f"watchKeys(rows_{_ident(one.ref)}, columns_{_ident(one.ref)});")
        elif one.kind == "encoder":
            lines.append(f'watchTurns({", ".join(pins)}, was_{pins[0]}, turned_{pins[0]}, F("{said}"));')
    return lines
