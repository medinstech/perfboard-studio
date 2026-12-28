"""A program that does what a circuit is for, once a controller is in it.

The board's own test (``firmware``, ``boardtester``) tries every part and says what it answers. It
does not make three LEDs a traffic light. This looks at what is on a controller's pins, and where
that is a circuit somebody builds for a purpose it has the program: as a sketch to take further
(:func:`job_sketch`), and in the ready program of the simulator (``boardtester.job_program``), which
has the same functions built in and is told which one and on which pins.

A circuit is known by its parts and its wires, not by the name of a ready circuit, so the same three
LEDs drawn by hand are a traffic light too. Every function is one look round: it returns when there
is nothing to do, and goes on where a sensor says nothing.

Pure, like the rest of the engine.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from copy import copy
from dataclasses import dataclass, replace

from .firmware import (
    ON_SPI,
    McuReport,
    PinMapping,
    is_ground_net,
    programming_comment,
    sketch_comment,
    wire_lines,
)
from .leadwiring import kind_of
from .ledcolour import led_colour
from .model import PerfDocument
from .system import circuit_parts
from .testcode import I2C_KINDS, Device, DeviceKind, helpers, setup_lines, state_lines

#: The keypad lock's, and how near something is before the alarm sounds.
CODE = "1234"
NEAR_CM = 100
#: From where a fan runs, and two degrees below that it stops.
WARM_C = 28
#: And how near is near enough for a car.
STOP_CM = 30
#: And how near a robot lets something come before it turns away.
AVOID_CM = 25
#: How wet soil is before the pump rests, in hundredths of what the sensor can say.
WET_PERCENT = 45
#: How long a pump fills a tank for before something must be wrong, in seconds.
FILL_S = 60

#: What each does, by its id, and what to try while it runs. The window says both in its language;
#: the fields are ``Job.fields``.
JOB_NAMES: Mapping[str, str] = {
    "traffic-light": "Run the traffic light",
    "keypad-lock": "Run the door lock",
    "card-gate": "Run the gate",
    "plant-watering": "Run the plant watering",
    "motion-lamp": "Run the motion lamp",
    "parking-aid": "Run the parking sensor",
    "distance-alarm": "Run the distance alarm",
    "distance-shake": "Feel how near it is",
    "warm-fan": "Run the fan when it is warm",
    "thermometer": "Run the thermometer",
    "knob-servo": "Turn the servo with the knob",
    "knob-servos": "Turn each servo with its own knob",
    "button-switch": "Switch it with the button",
    "running-light": "Run the lights",
    "stopwatch": "Run the stopwatch",
    "scrolling-text": "Scroll the words",
    "rainbow-strip": "Run the rainbow",
    "clock": "Run the clock",
    "thermostat": "Run the thermostat",
    "reaction-game": "Play the reaction game",
    "remote-lamp": "Run the lamp on the remote",
    "dark-lamp": "Run the lamp for the dark",
    "robot-avoid": "Drive the robot",
    "robot-drive": "Drive the robot",
    "stepper-turn": "Turn the stepper motor",
    "music-player": "Play the music",
    "knob-dimmer": "Set it with the knob",
    "level-bar": "Show how much with the lights",
    "power-meter": "Run the power meter",
    "hot-thermometer": "Run the oven thermometer",
    "door-alarm": "Run the door alarm",
    "tank-filler": "Fill the tank",
    "doorbell": "Run the doorbell",
    "dice": "Roll the dice",
    "pulse-meter": "Measure your pulse",
    "door-opener": "Open the door with the button",
    "temperature-logger": "Log the temperature",
    "phone-lamp": "Run the lamp from the phone",
    "phone-robot": "Drive the robot from the phone",
    "phone-relays": "Switch the relays from the phone",
}
JOB_HINTS: Mapping[str, str] = {
    "traffic-light": "Red, then green, then yellow, over and over.",
    "traffic-light-button": "Hold {button} while it is green: it turns red sooner.",
    "keypad-lock": "Type {code} on {keypad}: {lock} opens for three seconds.",
    "card-gate": "Hold a card to {reader}: the first one it sees is the one that opens the gate.",
    "plant-watering": "The pump runs for two seconds at a time while {sensor} finds the soil dry. Make it wet, and it stops.",
    "motion-lamp": "Let {sensor} see somebody: {lamp} is on for as long as it does.",
    "parking-aid": "Bring something nearer to {sensor}: yellow from {near} cm and red from {stop} cm, and it beeps faster.",
    "distance-alarm": "Bring something nearer than {near} cm to {sensor}: the nearer it is, the faster it beeps.",
    "thermometer": "Change the temperature at {sensor}: {display} follows within two seconds.",
    "knob-servo": "Turn {knob}: {servo} turns with it.",
    "knob-servos": "Turn {knob}: {servo} turns with it. Every other knob has a servo of its own.",
    "button-switch": "Press {button}: {load} goes on, and off at the next press.",
    "running-light": "The LEDs light one after another.",
    "level-bar": "Turn {sensor}: the further it is turned, the more of the LEDs light.",
    "level-bar-sensor": "The more {sensor} senses, the more of the LEDs light.",
    "running-light-button": "The LEDs light one after another. Hold {button} and all of them are on.",
    "scrolling-text": "HELLO runs across {display}. Type other words in the serial monitor and send them.",
    "stopwatch": "The display shows the minutes and the seconds since it started.",
    "stopwatch-button": "The display shows the minutes and the seconds. Press {button} and it starts again from zero.",
    "rainbow-strip": "A rainbow runs along {strip}.",
    "rainbow-strip-knob": "A rainbow runs along {strip}. {knob} sets how bright it is.",
    "clock": "The display shows the time {clock} keeps and how warm it is.",
    "clock-button": "The display shows the time {clock} keeps and how warm it is. Hold {button} to set it: slowly at first, then ten minutes at a time.",
    "distance-shake": "Bring something nearer than {near} cm to {sensor}: the nearer it is, the faster {motor} shakes.",
    "warm-fan": "Warm {sensor} above {warm} °C: {fan} runs until it is two degrees cooler.",
    "thermostat": "Turn {knob} above the temperature at {sensor}: {heater} goes on, and off when it is warm enough.",
    "reaction-game": "Press {button} as soon as {light} is on, and not before. The display shows how fast you were.",
    "remote-lamp": "Press a key of a remote control in front of {eye}: {lamp} goes on, and off at the next key.",
    "dark-lamp": "Make it dark at {sensor}: {lamp} goes on. {knob} sets how dark that is.",
    "robot-avoid": "The robot drives on until {sensor} sees something nearer than {near} cm, then it backs off and turns.",
    "robot-drive": "Forwards, a turn each way and back, over and over.",
    "stepper-turn": "A whole turn one way and a whole turn back, starting and stopping gently.",
    "music-player": "{player} plays one track after another.",
    "music-player-button": "{player} plays one track after another. Press {button} for the next one.",
    "knob-dimmer": "Turn {knob}: {load} gets brighter or dimmer with it.",
    "knob-dimmer-motor": "Turn {knob}: {load} turns faster or slower with it.",
    "hot-thermometer": "Turn up the heat at {sensor}: {display} follows. It says when no thermocouple is on it.",
    "power-meter": "{display} shows the voltage and the current that {sensor} measures, twice a second.",
    "door-alarm": "It beeps while the door at {door} is open. Shut it, and it is quiet.",
    "tank-filler": "The pump runs until {float} says that the tank is full. After {seconds} seconds it stops in any case.",
    "doorbell": "Press {button}: {bell} plays two notes, and again at the next press.",
    "dice": "Press {button}: a die rolls on {display} and stops on one to six.",
    "pulse-meter": "Lay a finger on {sensor} and keep it still: {display} draws each heartbeat and counts them.",
    "door-opener": "Press {button}: {lock} opens for three seconds and locks again.",
    "temperature-logger": "{sensor} is read every ten seconds, and a line for it goes into log.csv on the card in {card}.",
    "phone-lamp": "Send 1 from the phone connected to {air}: {lamp} goes on. A 0 switches it off.",
    "phone-robot": "Send F, B, L or R from the phone connected to {air}: the robot goes that way for a second. S stops it.",
    "phone-relays": "Send 1 from the phone connected to {air}: the first relay of {relays} goes on, and off at the "
                    "next 1. Each of the others has its own number, and a 0 switches them all off.",
}

_TRAFFIC = """\
// Red, red and yellow, green, yellow. Whoever presses the button waits for two seconds of green at most.
void trafficLight(int red, int yellow, int green, int button) {
  Serial.println(F("red"));
  digitalWrite(red, HIGH);
  delay(4000);
  digitalWrite(yellow, HIGH);
  delay(1000);
  Serial.println(F("green"));
  digitalWrite(red, LOW);
  digitalWrite(yellow, LOW);
  digitalWrite(green, HIGH);
  bool waits = false;
  for (unsigned long began = millis(); millis() - began < (waits ? 2000 : 8000); delay(1)) {
    if (button >= 0 && !waits && digitalRead(button) == LOW) {
      waits = true;
      Serial.println(F("somebody wants to cross"));
    }
  }
  Serial.println(F("yellow"));
  digitalWrite(green, LOW);
  digitalWrite(yellow, HIGH);
  delay(2000);
  digitalWrite(yellow, LOW);
}
"""
_LOCK = f"""\
const char CODE[] = "{CODE}";

// With every row low a key anywhere pulls its column, so nothing is stirred while none is held.
bool anyKey(const int *rows, const int *columns) {{
  for (int r = 0; r < 4; r++) {{
    digitalWrite(rows[r], LOW);
    pinMode(rows[r], OUTPUT);
  }}
  bool held = false;
  for (int c = 0; c < 4; c++) held = held || digitalRead(columns[c]) == LOW;
  return held;
}}

// The key that is held, or 0: one row is low at a time, and the column says which key of it.
char keyDown(const int *rows, const int *columns) {{
  char held = 0;
  if (!anyKey(rows, columns)) return held;
  for (int r = 0; r < 4; r++) {{
    for (int k = 0; k < 4; k++) pinMode(rows[k], k == r ? OUTPUT : INPUT_PULLUP);
    digitalWrite(rows[r], LOW);
    delayMicroseconds(20);
    for (int c = 0; c < 4; c++) {{
      if (digitalRead(columns[c]) == LOW) held = "123A456B789C*0#D"[r * 4 + c];
    }}
  }}
  anyKey(rows, columns);
  return held;
}}

// Four keys, a star for each on the display, and the lock opens for three seconds if they are CODE.
void keypadLock(const int *rows, const int *columns, int lock, int on) {{
  static byte typed = 0;
  static bool right = true, asked = false;
  if (!asked) {{
    asked = true;
    tryLcd("Code:");
    Serial.println(F("type the code"));
  }}
  char key = keyDown(rows, columns);
  if (key == 0) {{
    delay(5);
    return;
  }}
  right = right && key == CODE[typed];
  typed++;
  char stars[] = "Code: ****";
  stars[6 + typed] = 0;
  tryLcd(stars);
  delay(20);
  while (anyKey(rows, columns)) delay(5);
  delay(20);
  if (typed < 4) return;
  tryLcd(right ? "Open" : "Wrong code");
  Serial.println(right ? F("open") : F("wrong code"));
  if (right) digitalWrite(lock, on);
  delay(3000);
  digitalWrite(lock, !on);
  typed = 0;
  right = true;
  asked = false;
}}
"""
_GATE = """\
// The first card it sees after it starts is the one it opens for.
void cardGate(int cs, int rst, int servo) {
  static bool awake = false, any = false;
  static byte known[4];
  byte number[5];
  if (!awake) {
    turnServo(servo, 1000);
    awake = wakeCardReader(cs, rst);
    Serial.println(awake ? F("hold a card to the reader") : F("the card reader does not answer"));
    if (!awake) delay(1000);
    return;
  }
  if (!readCard(cs, number)) {
    delay(50);
    return;
  }
  bool same = true;
  for (byte i = 0; i < 4; i++) {
    if (!any) known[i] = number[i];
    same = same && known[i] == number[i];
  }
  if (!any) Serial.println(F("this card opens the gate from now on"));
  any = true;
  Serial.println(same ? F("open") : F("not this card"));
  if (same) turnServo(servo, 2000);
  delay(2000);
  if (same) turnServo(servo, 1000);
}
"""
_WATER = f"""\
// Dry soil conducts less and reads lower. Two seconds of water, and then time to soak in.
void waterPlant(int sensor, int pump, int on, int full) {{
  int wet = analogRead(sensor) * 100L / full;
  Serial.print(F("soil "));
  Serial.print(wet);
  Serial.println(wet < {WET_PERCENT} ? F(" %: watering") : F(" %"));
  if (wet < {WET_PERCENT}) {{
    digitalWrite(pump, on);
    delay(2000);
    digitalWrite(pump, !on);
  }}
  delay(3000);
}}
"""
_MOTION = """\
// The sensor stays high for a while after somebody moved: turn its own knob for how long.
void motionLamp(int sensor, int lamp, int on) {
  static int was = -1;
  int now = digitalRead(sensor);
  if (now != was) {
    was = now;
    digitalWrite(lamp, now ? on : !on);
    Serial.println(now ? F("somebody is here") : F("nobody is here"));
  }
  delay(10);
}
"""
_CHIRP = f"""\
// A twentieth of a second at 2 kHz, for a buzzer that needs a tone and for one that does not.
void chirp(int buzzer, int on) {{
  for (int i = 0; i < 100; i++) {{
    digitalWrite(buzzer, on);
    delayMicroseconds(250);
    digitalWrite(buzzer, !on);
    delayMicroseconds(250);
  }}
}}

// The nearer something is the shorter the pause between two beeps, and past {NEAR_CM} cm there are none.
float distanceAlarm(int trig, int echo, int buzzer, int on) {{
  float cm = distanceCm(trig, echo);
  if (cm > 0) {{
    Serial.print(cm);
    Serial.println(F(" cm"));
  }} else {{
    Serial.println(F("no echo"));
  }}
  if (cm > 0 && cm < {NEAR_CM}) {{
    chirp(buzzer, on);
    delay(50 + cm * 5);
  }} else {{
    delay(300);
  }}
  return cm;
}}
"""
_PARKING = f"""\
// Green while there is room, yellow from {NEAR_CM} cm and red from {STOP_CM}.
void parkingAid(int trig, int echo, int red, int yellow, int green, int buzzer, int on) {{
  float cm = distanceAlarm(trig, echo, buzzer, on);
  bool near = cm > 0 && cm < {NEAR_CM}, stop = cm > 0 && cm < {STOP_CM};
  digitalWrite(red, stop);
  digitalWrite(yellow, near && !stop);
  digitalWrite(green, !near);
}}
"""
_FIGURES = """\
// A number of tenths and what it is of, as "-3.5 C". Gives the end of it.
char *figures(char *to, int tenths, char unit) {
  char back[6];
  byte count = 0;
  int left = tenths < 0 ? -tenths : tenths;
  if (tenths < 0) *to++ = '-';
  do {
    back[count++] = '0' + left % 10;
    left /= 10;
  } while (left || count < 2);
  while (count > 1) *to++ = back[--count];
  *to++ = '.';
  *to++ = back[0];
  *to++ = ' ';
  *to++ = unit;
  *to = 0;
  return to;
}

// The temperature and the damp of the air as a DHT has them, in tenths.
bool readAir(int pin, bool eleven, int &warmth, int &damp) {
  byte data[5];
  if (!readDht(pin, data)) {
    Serial.println(F("the sensor does not answer"));
    delay(2000);
    return false;
  }
  warmth = eleven ? data[2] * 10 : ((data[2] & 127) << 8 | data[3]) * (data[2] & 128 ? -1 : 1);
  damp = eleven ? data[0] * 10 : data[0] << 8 | data[1];
  return true;
}
"""
_OLED_LINE = """\
// A line on the display in letters three times their size, over three of its eight rows.
void oledLine(byte at, byte row, const char *words) {
  static const char LETTERS[] = "0123456789-.C%VABPM ";
  static const byte SHAPES[][5] = {
    {0x3E, 0x51, 0x49, 0x45, 0x3E}, {0x00, 0x42, 0x7F, 0x40, 0x00}, {0x42, 0x61, 0x51, 0x49, 0x46},
    {0x21, 0x41, 0x45, 0x4B, 0x31}, {0x18, 0x14, 0x12, 0x7F, 0x10}, {0x27, 0x45, 0x45, 0x45, 0x39},
    {0x3C, 0x4A, 0x49, 0x49, 0x30}, {0x01, 0x71, 0x09, 0x05, 0x03}, {0x36, 0x49, 0x49, 0x49, 0x36},
    {0x06, 0x49, 0x49, 0x29, 0x1E}, {0x08, 0x08, 0x08, 0x08, 0x08}, {0x00, 0x60, 0x60, 0x00, 0x00},
    {0x3E, 0x41, 0x41, 0x41, 0x22}, {0x23, 0x13, 0x08, 0x64, 0x62}, {0x1F, 0x20, 0x40, 0x20, 0x1F},
    {0x7E, 0x11, 0x11, 0x11, 0x7E}, {0x7F, 0x49, 0x49, 0x49, 0x36}, {0x7F, 0x09, 0x09, 0x09, 0x06},
    {0x7F, 0x02, 0x0C, 0x02, 0x7F}, {0x00, 0x00, 0x00, 0x00, 0x00}};
  byte count = 0;
  while (words[count]) count++;
  for (byte third = 0; third < 3; third++) {
    oledAt(at, row + third, 0);
    for (byte sent = 0; sent < 128; sent += 16) {
      Wire.beginTransmission(at);
      Wire.write(byte(0x40));
      for (byte x = sent; x < sent + 16; x++) {
        byte dots = 0, letter = 0;
        if (x / 18 < count && x % 18 < 15) {
          while (LETTERS[letter] && LETTERS[letter] != words[x / 18]) letter++;
          for (byte bit = 0; bit < 8; bit++) dots |= (SHAPES[letter][x % 18 / 3] >> (third * 8 + bit) / 3 & 1) << bit;
        }
        Wire.write(dots);
      }
      Wire.endTransmission();
    }
  }
}
"""
_OLED_FIGURES = """\
// Two lines on a small display, every two seconds.
void showAir(int pin, bool eleven) {
  static byte at = 0;
  int warmth, damp;
  if (!readAir(pin, eleven, warmth, damp)) return;
  if (at == 0) {
    at = wakeOled();
    if (at) oledLine(at, 3, "");
    if (at) oledLine(at, 5, "");
  }
  if (at == 0) Serial.println(F("the display does not answer"));
  char words[12];
  figures(words, warmth, 'C');
  Serial.println(warmth / 10.0);
  if (at) oledLine(at, 0, words);
  figures(words, damp, '%');
  if (at) oledLine(at, 4, words);
  delay(2000);
}
"""
_LCD_FIGURES = """\
// Both on one line of a character display, every two seconds.
void showAir(int pin, bool eleven) {
  int warmth, damp;
  if (!readAir(pin, eleven, warmth, damp)) return;
  char words[20];
  char *end = figures(words, warmth, 'C');
  *end++ = ' ';
  *end++ = ' ';
  figures(end, damp, '%');
  Serial.println(warmth / 10.0);
  if (tryLcd(words) == 0) Serial.println(F("the display does not answer"));
  delay(2000);
}
"""
_HOT_FIGURES = """\
// One line on a small display, twice a second: a MAX6675 needs a quarter of that to measure.
void showHot(int clock, int out, int select, bool below) {
  static byte at = 0;
  if (at == 0) {
    at = wakeOled();
    if (at) oledLine(at, 0, "");
    if (at) oledLine(at, 5, "");
    if (at == 0) Serial.println(F("the display does not answer"));
    delay(250);  // The chip measures once before it has anything to say.
  }
  float celsius;
  byte there = readHot(clock, out, select, below, celsius);
  char words[12] = "---";
  if (there == 2) {
    char *end = figures(words, celsius * 10, 'C');
    if (end > words + 7) end[-2] = 'C', end[-1] = 0;  // Seven letters are all the line has.
    Serial.println(celsius);
  } else {
    Serial.println(there ? F("no thermocouple") : F("the sensor does not answer"));
  }
  if (at) oledLine(at, 3, words);
  delay(500);
}
"""
_POWER = """\
// One of an INA219's figures: 1 is the voltage over its shunt, 2 the one behind it.
bool readPower(byte from, int16_t &figure) {
  Wire.beginTransmission(0x40);
  Wire.write(from);
  Wire.endTransmission();
  if (Wire.requestFrom(byte(0x40), byte(2)) < 2) return false;
  figure = Wire.read() << 8;
  figure |= Wire.read();
  return true;
}

// So many hundredths or thousandths and what they are of, as "12.34 V".
void decimals(char *to, long parts, byte places, char unit) {
  char back[12];
  byte count = 0;
  if (parts < 0) *to++ = '-';
  parts = parts < 0 ? -parts : parts;
  do {
    back[count++] = '0' + parts % 10;
    parts /= 10;
  } while (parts || count <= places);
  while (count) {
    if (count == places) *to++ = '.';
    *to++ = back[--count];
  }
  *to++ = ' ';
  *to++ = unit;
  *to = 0;
}

// Its shunt is 0.1 ohm, so ten thousandths of a volt over it are a tenth of an ampere through it.
void powerMeter() {
  static byte at = 0;
  int16_t volts, amps;
  if (!readPower(2, volts) || !readPower(1, amps)) {
    Serial.println(F("the current sensor does not answer"));
    delay(2000);
    return;
  }
  if (at == 0) {
    at = wakeOled();
    if (at == 0) Serial.println(F("the display does not answer"));
    if (at) oledLine(at, 3, "");
    if (at) oledLine(at, 5, "");
  }
  char words[14];
  decimals(words, ((uint16_t(volts) >> 3) * 4L + 5) / 10, 2, 'V');
  Serial.print(words);
  Serial.print(' ');
  if (at) oledLine(at, 0, words);
  decimals(words, (amps + (amps < 0 ? -5 : 5)) / 10, 3, 'A');
  Serial.println(words);
  if (at) oledLine(at, 4, words);
  delay(500);
}
"""
_LCD_LINE = """\
// One of the two lines of a display that is awake, over what stands there.
void lcdLine(byte at, byte row, const char *words) {
  lcdByte(at, row ? 0xC0 : 0x80, false);
  for (byte i = 0; i < 16; i++) lcdByte(at, *words ? *words++ : ' ', true);
}
"""
_READ_CLOCK = """\
// So many bytes out of a DS3231, which keeps its time where it is told to begin.
bool readClock(byte from, byte *to, byte count) {
  Wire.beginTransmission(0x68);
  Wire.write(from);
  Wire.endTransmission();
  if (Wire.requestFrom(byte(0x68), count) < count) return false;
  while (count--) *to++ = Wire.read();
  return true;
}
"""
_CLOCK = """\
// One more, as a clock counts: two figures, each in half of a byte.
byte oneMore(byte figures) {
  return (figures & 15) == 9 ? figures + 7 : figures + 1;
}

// The time on one line and how warm the clock is on the other. While the button is held the
// minutes go on, and after twenty of them ten at a time.
void showClock(int button) {
  static byte at = 0, was = 0xFF, held = 0;
  byte now[3], warm[2];
  if (at == 0) {
    at = tryLcd("");
    if (at == 0) Serial.println(F("the display does not answer"));
  }
  if (!readClock(0, now, 3) || !readClock(0x11, warm, 2)) {
    Serial.println(F("the clock does not answer"));
    delay(2000);
    return;
  }
  if (now[2] & 0x40) {  // Set before to count twelve hours, with a bit for the afternoon.
    bool late = now[2] & 0x20;
    now[2] &= 0x1F;
    if (now[2] == 0x12) now[2] = 0;
    for (byte i = 0; late && i < 12; i++) now[2] = oneMore(now[2]);
  }
  if (button < 0 || digitalRead(button) != LOW) {
    held = 0;
  } else {
    now[0] = 0;
    if (held < 20) held++;
    for (byte i = held < 20 ? 1 : 10; i; i--) {
      now[1] = oneMore(now[1]);
      if (now[1] < 0x60) continue;
      now[1] = 0;
      now[2] = oneMore(now[2]);
      if (now[2] == 0x24) now[2] = 0;
    }
    Wire.beginTransmission(0x68);
    Wire.write(byte(0));
    Wire.write(now, 3);
    Wire.endTransmission();
    was = 0xFF;
  }
  if (now[0] != was) {
    was = now[0];
    char words[12] = "00:00:00";
    for (byte i = 0; i < 3; i++) {
      words[6 - i * 3] += now[i] >> 4;
      words[7 - i * 3] += now[i] & 15;
    }
    Serial.println(words);
    if (at) lcdLine(at, 0, words);
    figures(words, (signed char)warm[0] * 10 + (warm[1] >> 6) * 5 / 2, 'C');
    if (at) lcdLine(at, 1, words);
  }
  delay(100);
}
"""
#: In a sketch alone: the ready program was compiled long before anybody runs it.
_SET_CLOCK = """\
// A DS3231 that has been without power and its cell is set to when this sketch was compiled,
// which it is given as "Dec 27 2026" and "21:05:00".
void setClock(const char *day, const char *hour) {
  byte lost;
  if (!readClock(0x0F, &lost, 1) || !(lost & 0x80)) return;
  byte month = 1;
  for (const char *at = "JanFebMarAprMayJunJulAugSepOctNovDec"; month < 12 && strncmp(at, day, 3); at += 3) month++;
  Wire.beginTransmission(0x68);
  Wire.write(byte(0));
  for (int i = 6; i >= 0; i -= 3) Wire.write(byte((hour[i] - '0') << 4 | (hour[i + 1] - '0')));
  Wire.write(byte(1));
  Wire.write(byte((day[4] & 15) << 4 | (day[5] - '0')));
  Wire.write(byte(month + month / 10 * 6));
  Wire.write(byte((day[9] - '0') << 4 | (day[10] - '0')));
  Wire.endTransmission();
  Wire.beginTransmission(0x68);
  Wire.write(byte(0x0F));
  Wire.write(byte(0));
  Wire.endTransmission();
}
"""
_LOGGER = """\
// A line on the card every ten seconds, in log.csv: when, how warm and how damp it was. The card is
// begun anew for each: that is how one that was taken out is missed, and another can take its place.
void logAir(int pin, int cs, bool eleven) {
  static byte was = 0xFF;
  byte now[7];
  if (!readClock(0, now, 7)) {
    Serial.println(F("the clock does not answer"));
    delay(2000);
    return;
  }
  if (now[0] == was || (was != 0xFF && (now[0] & 15))) {
    delay(100);
    return;
  }
  int warmth, damp;
  if (!readAir(pin, eleven, warmth, damp)) return;
  if (SD.begin(cs)) {
    bool fresh = !SD.exists("/log.csv");
#ifdef FILE_APPEND
    File file = SD.open("/log.csv", FILE_APPEND);  // An ESP32 begins a file anew with the other one.
#else
    File file = SD.open("/log.csv", FILE_WRITE);
#endif
    if (file) {
      char line[40] = "2000-00-00 00:00:00,";
      const byte from[] = {6, 5, 4, 2, 1, 0};
      for (byte i = 0; i < 6; i++) {
        byte figures = now[from[i]] & (from[i] == 5 ? 0x1F : 0x7F);
        line[2 + i * 3] = '0' + (figures >> 4);
        line[3 + i * 3] = '0' + (figures & 15);
      }
      char *end = figures(line + 20, warmth, 'C') - 2;  // Their units are in the first line.
      *end++ = ',';
      *(figures(end, damp, '%') - 2) = 0;
      if (fresh) file.println("time,temperature C,humidity %");
      file.println(line);
      file.close();
      SD.end();
      Serial.println(line);
      was = now[0];
      return;
    }
  }
  SD.end();
  Serial.println(F("no card to write to"));
  delay(2000);
}
"""
_SHAKE = f"""\
// A motor that shakes, for hands and not for ears: the nearer something is the shorter the pause between
// two shakes, and past {NEAR_CM} cm there are none.
void shakeNear(int trig, int echo, int motor, int on) {{
  float cm = distanceCm(trig, echo);
  if (cm > 0) {{
    Serial.print(cm);
    Serial.println(F(" cm"));
  }} else {{
    Serial.println(F("no echo"));
  }}
  if (cm > 0 && cm < {NEAR_CM}) {{
    // Shorter than this it only begins to turn.
    digitalWrite(motor, on);
    delay(150);
    digitalWrite(motor, !on);
    delay(50 + cm * 5);
  }} else {{
    delay(200);
  }}
}}
"""
_WARM_FAN = f"""\
// The fan runs from {WARM_C} C and stops two degrees below that, so that it does not start and stop all the time.
// With no answer from the sensor it runs: too cool does less harm than too hot.
void fanWhenWarm(int pin, int fan, int on, bool eleven) {{
  static bool runs = false;
  int warmth, damp;
  bool heard = readAir(pin, eleven, warmth, damp);
  if (heard ? warmth >= {WARM_C} * 10 || (runs && warmth > {WARM_C - 2} * 10) : true) {{
    if (!runs) Serial.println(F("the fan is on"));
    runs = true;
  }} else {{
    if (runs) Serial.println(F("the fan is off"));
    runs = false;
  }}
  digitalWrite(fan, runs ? on : !on);
  delay(2000);
}}
"""
_THERMOSTAT = """\
// The heater goes on below what the knob asks for, 5 to 30 C by halves, and off above it, a third of a degree
// either way so that its relay is left in peace. With no answer from the sensor it is off.
void thermostat(int pin, int knob, int heater, int on, bool eleven, int full) {
  static byte at = 0;
  static bool heats = false;
  int warmth, damp, wanted = 50 + (analogRead(knob) * 50L + full / 2) / full * 5;
  if (!readAir(pin, eleven, warmth, damp)) {
    heats = false;
    digitalWrite(heater, !on);
    return;
  }
  if (heats ? warmth > wanted + 3 : warmth < wanted - 3) {
    heats = !heats;
    digitalWrite(heater, heats ? on : !on);
    Serial.println(heats ? F("heating") : F("warm enough"));
  }
  if (at == 0) {
    at = tryLcd("");
    if (at == 0) Serial.println(F("the display does not answer"));
  }
  char words[16] = "Now ";
  figures(words + 4, warmth, 'C');
  if (at) lcdLine(at, 0, words);
  words[0] = 'S';
  words[1] = 'e';
  words[2] = 't';
  figures(words + 4, wanted, 'C');
  if (at) lcdLine(at, 1, words);
  delay(2000);
}
"""
_REACTION = """\
// The light goes on after a while nobody can tell beforehand, and the time until the button counts.
void reactionGame(int light, int button, int on) {
  static byte at = 0;
  static int best = 0;
  if (at == 0) {
    at = tryLcd("");
    if (at == 0) Serial.println(F("the display does not answer"));
  }
  while (digitalRead(button) == LOW) delay(10);
  Serial.println(F("wait for the light"));
  if (at) lcdLine(at, 0, "Wait for the LED");
  for (int wait = 1500 + millis() * 7 % 3000; wait; wait--) {
    delay(1);
    if (digitalRead(button) != LOW) continue;
    Serial.println(F("too soon"));
    if (at) lcdLine(at, 0, "Too soon!");
    delay(1500);
    return;
  }
  digitalWrite(light, on);
  unsigned long from = millis();
  int took = 0;
  while (digitalRead(button) != LOW && took < 5000) {
    delay(1);
    took = millis() - from;
  }
  digitalWrite(light, !on);
  if (took >= 5000) return;
  if (best == 0 || took < best) best = took;
  char words[16];
  itoa(took, words, 10);
  strcat(words, " ms");
  Serial.println(words);
  if (at) lcdLine(at, 0, words);
  strcpy(words, "Best ");
  itoa(best, words + 5, 10);
  strcat(words, " ms");
  if (at) lcdLine(at, 1, words);
  delay(2500);
}
"""
_REMOTE = """\
// Any key of any remote control switches it over. A held key says itself again nine times a second:
// it counts as one until there has been quiet for a fifth of a second.
void remoteLamp(int eye, int lamp, int on) {
  static bool lit = false;
  if (digitalRead(eye) != LOW) return;
  delayMicroseconds(500);  // Sunlight and lamps make it blink for less than that.
  if (digitalRead(eye) != LOW) return;
  lit = !lit;
  digitalWrite(lamp, lit ? on : !on);
  Serial.println(lit ? F("switched on") : F("switched off"));
  for (unsigned long last = millis(); millis() - last < 200;)
    if (digitalRead(eye) == LOW) last = millis();
}
"""
_DARK = """\
// On below the light the knob asks for and off above it, with room between so that it does not flicker.
void darkLamp(int sensor, int knob, int lamp, int on, int full) {
  static bool lit = false;
  // Half of the range is a lit room already: the knob has the darker half to itself.
  int light = analogRead(sensor), wanted = analogRead(knob) / 2;
  if (lit ? light > wanted + full / 40 : light < wanted - full / 40) {
    lit = !lit;
    digitalWrite(lamp, lit ? on : !on);
    Serial.println(lit ? F("it is dark") : F("it is light"));
  }
  delay(200);
}
"""
_RAINBOW = """\
// Red into green into blue and round again, along sixty LEDs. A third of what they can do at the most,
// which a USB socket can still feed: all of them at their whitest take more than three amperes.
void rainbow(int strip, int knob, int full) {
  static int start = 0;
  byte colours[180];
  int bright = knob < 0 ? 40 : analogRead(knob) / (full / 85);
  for (byte at = 0; at < 60; at++) {
    int place = (start + at * 32) % 768;
    byte more = (place % 256) * bright >> 8, less = bright - more, third = place / 256;
    byte red = third == 0 ? less : third == 2 ? more : 0;
    byte green = third == 0 ? more : third == 1 ? less : 0;
    colours[at * 3] = green;
    colours[at * 3 + 1] = red;
    colours[at * 3 + 2] = bright - red - green;
  }
  sendStrip(strip, colours, 180);
  start = (start + 12) % 768;
  delay(25);
}
"""
_KNOB = """\
// One pulse for every look at the knob, which is how a servo is told where to turn.
void knobServo(int knob, int servo, int full) {
  int us = 600 + analogRead(knob) * 1800L / full;  // nearly all it can turn
  digitalWrite(servo, HIGH);
  delayMicroseconds(us);
  digitalWrite(servo, LOW);
  delay(18);
}
"""
_KNOBS_SERVOS = """\
// One servo after another, so that no two of them are waited for at once: a servo asks for a pulse of
// 600 to 2400 millionths of a second some fifty times a second, and the length says how far to turn.
void turnServos(const int knobs[], const int servos[], byte count, int full) {
  for (byte i = 0; i < count; i++) {
    int us = 600 + analogRead(knobs[i]) * 1800L / full;
    digitalWrite(servos[i], HIGH);
    delayMicroseconds(us);
    digitalWrite(servos[i], LOW);
  }
  delay(count < 6 ? 18 - 2 * count : 6);
}
"""
_DIMMER = """\
// On for as much of every five thousandths of a second as the knob says: too fast to be seen, and a motor
// feels it as less voltage. By hand and not with analogWrite(), so that any pin will do.
void knobDimmer(int knob, int load, int on, int full) {
  int us = analogRead(knob) * 5000L / full;
  for (byte i = 0; i < 4; i++) {
    if (us > 20) digitalWrite(load, on);
    delayMicroseconds(us + 1);
    if (us < 4980) digitalWrite(load, !on);
    delayMicroseconds(5001 - us);
  }
}
"""
_SWITCH = """\
// A press switches it over. The contacts of a button bounce for a few thousandths of a second.
void buttonSwitch(int button, int load, int lamp, int loadOn, int lampOn) {
  static bool on = false, was = false;
  bool pressed = digitalRead(button) == LOW;
  if (pressed != was) {
    was = pressed;
    if (pressed) {
      on = !on;
      digitalWrite(load, on ? loadOn : !loadOn);
      digitalWrite(lamp, on ? lampOn : !lampOn);
      Serial.println(on ? F("switched on") : F("switched off"));
    }
    delay(30);
  }
  delay(5);
}
"""
_OPENER = """\
// Open for three seconds at each press: a solenoid lock gets too hot left on.
void doorOpener(int button, int lock, int on) {
  static bool was = false;
  bool pressed = digitalRead(button) == LOW;
  if (pressed && !was) {
    digitalWrite(lock, on);
    Serial.println(F("open"));
    delay(3000);
    digitalWrite(lock, !on);
    Serial.println(F("locked"));
  }
  was = digitalRead(button) == LOW;
  delay(10);
}
"""
_LIGHTS = """\
// One after another, and all of them while the button is held.
void runningLight(const int *leds, int count, int on, int button) {
  static int at = 0;
  bool all = button >= 0 && digitalRead(button) == LOW;
  for (int i = 0; i < count; i++) digitalWrite(leds[i], all || i == at ? on : !on);
  at = (at + 1) % count;
  delay(120);
}
"""

_LEVEL = """\
// As many of the lights as the sensor's share of the whole scale, from none to all of them.
void showLevel(int sensor, const int *leds, int count, int on, int full) {
  static int was = -1;
  int lit = (analogRead(sensor) * (long)count + full / 2) / full;
  for (int i = 0; i < count; i++) digitalWrite(leds[i], i < lit ? on : !on);
  if (lit != was) {
    Serial.print(lit);
    Serial.println(F(" lit"));
  }
  was = lit;
  delay(20);
}
"""

_SHIFTED = """\
// One light up the eight outputs of a shift register and down again, and all of them while the button is held.
void shiftLights(int data, int clock, int latch, int button) {
  static int at = 0;
  bool all = button >= 0 && digitalRead(button) == LOW;
  digitalWrite(latch, LOW);
  shiftOut(data, clock, MSBFIRST, all ? 0xFF : 1 << (at < 8 ? at : 14 - at));
  digitalWrite(latch, HIGH);
  at = (at + 1) % 14;
  delay(100);
}
"""
_STOPWATCH = """\
// Minutes and seconds on a MAX7219 with four digits, the first of them on its DIG0.
void stopwatch(int din, int load, int clk, int button) {
  static unsigned long from = 0;
  static long shown = -1;
  if (button >= 0 && digitalRead(button) == LOW) from = millis();
  long seconds = (millis() - from) / 1000;
  if (seconds != shown) {
    shown = seconds;
    Serial.print(seconds / 60);
    Serial.print(seconds % 60 < 10 ? F(":0") : F(":"));
    Serial.println(seconds % 60);
    // No test, figures instead of dots, not at its brightest, four digits, switched on.
    const byte wake[] = {0x0F, 0, 0x09, 0x0F, 0x0A, 3, 0x0B, 3, 0x0C, 1};
    for (int i = 0; i < 10; i += 2) max7219Send(din, load, clk, wake[i], wake[i + 1], 1);
    int left = seconds / 60 % 100 * 100 + seconds % 60;
    for (byte digit = 4; digit > 0; digit--) {
      max7219Send(din, load, clk, digit, left % 10 | (digit == 2 ? 0x80 : 0), 1);
      left /= 10;
    }
  }
  delay(10);
}
"""

_SCROLLED = """\
// The letters from the space to the wave and then the ones of MARKED, each five columns from the left, the
// lowest bit on top.
const byte FONT[] PROGMEM = {
  0x00,0x00,0x00,0x00,0x00, 0x00,0x00,0x5f,0x00,0x00, 0x00,0x07,0x00,0x07,0x00,
  0x14,0x7f,0x14,0x7f,0x14, 0x24,0x2a,0x7f,0x2a,0x12, 0x23,0x13,0x08,0x64,0x62,
  0x36,0x49,0x55,0x22,0x50, 0x00,0x05,0x03,0x00,0x00, 0x00,0x1c,0x22,0x41,0x00,
  0x00,0x41,0x22,0x1c,0x00, 0x14,0x08,0x3e,0x08,0x14, 0x08,0x08,0x3e,0x08,0x08,
  0x00,0x50,0x30,0x00,0x00, 0x08,0x08,0x08,0x08,0x08, 0x00,0x60,0x60,0x00,0x00,
  0x20,0x10,0x08,0x04,0x02, 0x3e,0x51,0x49,0x45,0x3e, 0x00,0x42,0x7f,0x40,0x00,
  0x42,0x61,0x51,0x49,0x46, 0x21,0x41,0x45,0x4b,0x31, 0x18,0x14,0x12,0x7f,0x10,
  0x27,0x45,0x45,0x45,0x39, 0x3c,0x4a,0x49,0x49,0x30, 0x01,0x71,0x09,0x05,0x03,
  0x36,0x49,0x49,0x49,0x36, 0x06,0x49,0x49,0x29,0x1e, 0x00,0x36,0x36,0x00,0x00,
  0x00,0x56,0x36,0x00,0x00, 0x08,0x14,0x22,0x41,0x00, 0x14,0x14,0x14,0x14,0x14,
  0x00,0x41,0x22,0x14,0x08, 0x02,0x01,0x51,0x09,0x06, 0x32,0x49,0x79,0x41,0x3e,
  0x7e,0x11,0x11,0x11,0x7e, 0x7f,0x49,0x49,0x49,0x36, 0x3e,0x41,0x41,0x41,0x22,
  0x7f,0x41,0x41,0x22,0x1c, 0x7f,0x49,0x49,0x49,0x41, 0x7f,0x09,0x09,0x09,0x01,
  0x3e,0x41,0x49,0x49,0x7a, 0x7f,0x08,0x08,0x08,0x7f, 0x00,0x41,0x7f,0x41,0x00,
  0x20,0x40,0x41,0x3f,0x01, 0x7f,0x08,0x14,0x22,0x41, 0x7f,0x40,0x40,0x40,0x40,
  0x7f,0x02,0x0c,0x02,0x7f, 0x7f,0x04,0x08,0x10,0x7f, 0x3e,0x41,0x41,0x41,0x3e,
  0x7f,0x09,0x09,0x09,0x06, 0x3e,0x41,0x51,0x21,0x5e, 0x7f,0x09,0x19,0x29,0x46,
  0x46,0x49,0x49,0x49,0x31, 0x01,0x01,0x7f,0x01,0x01, 0x3f,0x40,0x40,0x40,0x3f,
  0x1f,0x20,0x40,0x20,0x1f, 0x3f,0x40,0x38,0x40,0x3f, 0x63,0x14,0x08,0x14,0x63,
  0x07,0x08,0x70,0x08,0x07, 0x61,0x51,0x49,0x45,0x43, 0x00,0x7f,0x41,0x41,0x00,
  0x02,0x04,0x08,0x10,0x20, 0x00,0x41,0x41,0x7f,0x00, 0x04,0x02,0x01,0x02,0x04,
  0x40,0x40,0x40,0x40,0x40, 0x00,0x01,0x02,0x04,0x00, 0x20,0x54,0x54,0x54,0x78,
  0x7f,0x48,0x44,0x44,0x38, 0x38,0x44,0x44,0x44,0x20, 0x38,0x44,0x44,0x48,0x7f,
  0x38,0x54,0x54,0x54,0x18, 0x08,0x7e,0x09,0x01,0x02, 0x0c,0x52,0x52,0x52,0x3e,
  0x7f,0x08,0x04,0x04,0x78, 0x00,0x44,0x7d,0x40,0x00, 0x20,0x40,0x44,0x3d,0x00,
  0x7f,0x10,0x28,0x44,0x00, 0x00,0x41,0x7f,0x40,0x00, 0x7c,0x04,0x18,0x04,0x78,
  0x7c,0x08,0x04,0x04,0x78, 0x38,0x44,0x44,0x44,0x38, 0x7c,0x14,0x14,0x14,0x08,
  0x08,0x14,0x14,0x18,0x7c, 0x7c,0x08,0x04,0x04,0x08, 0x48,0x54,0x54,0x54,0x20,
  0x04,0x3f,0x44,0x40,0x20, 0x3c,0x40,0x40,0x20,0x7c, 0x1c,0x20,0x40,0x20,0x1c,
  0x3c,0x40,0x30,0x40,0x3c, 0x44,0x28,0x10,0x28,0x44, 0x0c,0x50,0x50,0x50,0x3c,
  0x44,0x64,0x54,0x4c,0x44, 0x00,0x08,0x36,0x41,0x00, 0x00,0x00,0x7f,0x00,0x00,
  0x00,0x41,0x36,0x08,0x00, 0x08,0x04,0x08,0x10,0x08,
  0x38,0x44,0xc4,0x44,0x20, 0x3e,0x41,0xc1,0x41,0x22, 0x18,0xa5,0xa6,0xa5,0x7c,
  0x38,0x45,0x46,0x55,0x34, 0x00,0x44,0x7c,0x40,0x00, 0x00,0x44,0x7d,0x44,0x00,
  0x38,0x45,0x44,0x45,0x38, 0x3d,0x42,0x42,0x42,0x3d, 0x48,0x54,0xd4,0x54,0x20,
  0x46,0x49,0xc9,0x49,0x31, 0x3c,0x41,0x40,0x21,0x7c, 0x3d,0x40,0x40,0x40,0x3d,
};
// These come as two bytes each. In a text here they are the numbers 1 to 12.
const char MARKED[] PROGMEM = "çÇğĞıİöÖşŞüÜ";

byte markedLetter(byte first, byte second) {
  for (byte i = 0; i < 24; i += 2) {
    if (byte(pgm_read_byte(MARKED + i)) == first && byte(pgm_read_byte(MARKED + i + 1)) == second) return i / 2 + 1;
  }
  return 0;
}

// Column x of a text, a blank one after each letter and wherever there is none.
byte columnOf(const char *text, int x) {
  if (x < 0 || x >= int(strlen(text)) * 6 || x % 6 == 5) return 0;
  char letter = text[x / 6];
  return pgm_read_byte(FONT + (letter < ' ' ? 94 + letter : letter - ' ') * 5 + x % 6);
}

// Words that run from right to left over four matrices in a row, each on a MAX7219. Its input is at
// the right, so what is sent first goes on to the left end; the highest bit is a matrix's left column.
void scrollWords(int din, int cs, int clk) {
  static char text[61] = "HELLO", typed[61];
  static byte many = 0, first = 0;
  static int at = 0;
  // Others, typed in the serial monitor and sent with Enter.
  while (Serial.available()) {
    byte one = Serial.read(), made = one & 0x80 ? markedLetter(first, one) : one >= ' ' && one <= '~' ? one : 0;
    first = one;
    if (made && many < 60) typed[many++] = made;
    if (one != '\\n' || many == 0) continue;
    typed[many] = 0;
    strcpy(text, typed);
    many = at = 0;
    for (char *letter = text; *letter; letter++) {
      if (*letter >= ' ') Serial.print(*letter);
      for (byte i = 0; *letter < ' ' && i < 2; i++) Serial.print(char(pgm_read_byte(MARKED + *letter * 2 - 2 + i)));
    }
    Serial.println(F(""));
  }
  if (at == 0) {
    // No test, dots instead of figures, dim, eight rows, switched on.
    const byte wake[] = {0x0F, 0, 0x09, 0, 0x0A, 1, 0x0B, 7, 0x0C, 1};
    for (int i = 0; i < 10; i += 2) max7219Send(din, cs, clk, wake[i], wake[i + 1], 4);
  }
  byte columns[32];
  for (int x = 0; x < 32; x++) columns[x] = columnOf(text, at - 32 + x);
  for (byte row = 0; row < 8; row++) {
    digitalWrite(cs, LOW);
    for (byte x = 0; x < 32; x += 8) {
      byte dots = 0;
      for (byte i = 0; i < 8; i++) dots = dots << 1 | (columns[x + i] >> row & 1);
      shiftOut(din, clk, MSBFIRST, row + 1);
      shiftOut(din, clk, MSBFIRST, dots);
    }
    digitalWrite(cs, HIGH);
  }
  at = (at + 1) % (int(strlen(text)) * 6 + 32);
  delay(35);
}
"""

_WHEELS = """\
// Each wheel forwards for 1 and backwards for -1. One that turns the wrong way round has the
// two wires of its motor the other way about.
void wheels(int leftA, int leftB, int rightA, int rightB, int left, int right) {
  digitalWrite(leftA, left > 0);
  digitalWrite(leftB, left < 0);
  digitalWrite(rightA, right > 0);
  digitalWrite(rightB, right < 0);
}

// Standing still first: a motor thrown from one way straight into the other takes many times its current.
// With both of its inputs high a driver brakes it, and with both low it would run on.
void rest(int leftA, int leftB, int rightA, int rightB) {
  digitalWrite(leftA, HIGH);
  digitalWrite(leftB, HIGH);
  digitalWrite(rightA, HIGH);
  digitalWrite(rightB, HIGH);
  delay(300);
}
"""
_DRIVE = """\
// Forwards, left, forwards, right and back: enough to see that every wheel does what it should.
void driveRobot(int leftA, int leftB, int rightA, int rightB) {
  static const char WAYS[] = "flfrb";
  for (byte i = 0; WAYS[i]; i++) {
    char way = WAYS[i];
    Serial.println(way == 'f' ? F("forwards") : way == 'l' ? F("turning left") : way == 'r' ? F("turning right") :
                   F("backwards"));
    wheels(leftA, leftB, rightA, rightB, way == 'l' || way == 'b' ? -1 : 1, way == 'r' || way == 'b' ? -1 : 1);
    delay(way == 'l' || way == 'r' ? 500 : 1500);
    rest(leftA, leftB, rightA, rightB);
  }
}
"""
_HEAR = """\
// A letter from the phone through its Bluetooth module, at the 9600 baud that is sold with, or 0 where
// none has begun within a fiftieth of a second. Each bit is looked at in its middle.
char hearPhone(int from) {
  for (unsigned long began = millis(); digitalRead(from) == HIGH;)
    if (millis() - began > 20) return 0;
  noInterrupts();
  delayMicroseconds(150);
  byte heard = 0;
  for (byte bit = 0; bit < 8; bit++) {
    heard |= digitalRead(from) << bit;
    delayMicroseconds(100);
  }
  interrupts();
  return heard;
}
"""
_PHONE_LAMP = """\
// A 1 from the phone switches it on and a 0 off, and the phone is told that it has been done.
void phoneLamp(int to, int from, int lamp, int on) {
  char letter = hearPhone(from);
  if (letter != '0' && letter != '1') return;
  bool lit = letter == '1';
  digitalWrite(lamp, lit ? on : !on);
  Serial.println(lit ? F("switched on") : F("switched off"));
  sayThrough(to, lit ? "on\\r\\n" : "off\\r\\n");
}
"""
_PHONE_RELAYS = """\
// A number from the phone switches the relay of that number over, and a 0 switches every one off.
// A relay on one of these boards is on while its pin is low. The phone is told what has been done.
void phoneRelays(int to, int from, const int relays[], int count) {
  int which = hearPhone(from) - '0';
  if (which < 0 || which > count) return;
  char said[] = "0 off\\r\\n";
  said[0] += which;
  for (int i = 0; i < count; i++) {
    if (which != 0 && i != which - 1) continue;
    bool on = which != 0 && digitalRead(relays[i]) == HIGH;
    digitalWrite(relays[i], on ? LOW : HIGH);
    if (on) strcpy(said + 2, "on\\r\\n");
  }
  sayThrough(to, said);
  if (which == 0) {
    Serial.println(F("all relays off"));
    return;
  }
  Serial.print(F("relay "));
  Serial.print(said);
}
"""
_PHONE_ROBOT = """\
// F, B, L and R drive it and S stops it: what most apps for driving a car over Bluetooth send. It goes
// on for a second after each, so that one whose phone is out of reach stops by itself.
void phoneRobot(int leftA, int leftB, int rightA, int rightB, int from) {
  static char way = 'S';
  static unsigned long heard = 0;
  char letter = hearPhone(from) & ~32;  // A small letter is as good.
  if (letter == 0 && way != 'S' && millis() - heard > 1000) letter = 'S';
  if (letter == 0 || !strchr("FBLRS", letter)) return;
  heard = millis();
  if (letter == way) return;
  if (way != 'S') rest(leftA, leftB, rightA, rightB);
  way = letter;
  if (way != 'S') wheels(leftA, leftB, rightA, rightB, way == 'L' || way == 'B' ? -1 : 1, way == 'R' || way == 'B' ? -1 : 1);
  Serial.println(way == 'F' ? F("forwards") : way == 'L' ? F("turning left") : way == 'R' ? F("turning right") :
                 way == 'B' ? F("backwards") : F("stopped"));
}
"""
_AVOID = f"""\
// On until something is nearer than {AVOID_CM} cm, and then back a little and away from it.
void avoidingRobot(int leftA, int leftB, int rightA, int rightB, int trig, int echo) {{
  static bool drives = false;
  float cm = distanceCm(trig, echo);
  if (!(cm > 0 && cm < {AVOID_CM})) {{
    if (!drives) Serial.println(F("forwards"));
    drives = true;
    wheels(leftA, leftB, rightA, rightB, 1, 1);
    delay(50);
    return;
  }}
  drives = false;
  Serial.println(F("something is in the way"));
  rest(leftA, leftB, rightA, rightB);
  wheels(leftA, leftB, rightA, rightB, -1, -1);
  delay(500);
  rest(leftA, leftB, rightA, rightB);
  wheels(leftA, leftB, rightA, rightB, 1, -1);
  delay(450);
  rest(leftA, leftB, rightA, rightB);
}}
"""
_STEPS = """\
// 200 steps are a whole turn of most motors, and a driver that divides each step wants as many more. A motor
// told to be fast at once only hums, so the first fifty get quicker and the last fifty slower.
void turnStepper(int step, int direction) {
  static bool back = false;
  Serial.println(back ? F("the other way round") : F("one way round"));
  digitalWrite(direction, back ? LOW : HIGH);
  for (int i = 0; i < 200; i++) {
    int gently = i < 50 ? 50 - i : i > 150 ? i - 150 : 0;
    digitalWrite(step, HIGH);
    delayMicroseconds(500);
    digitalWrite(step, LOW);
    delayMicroseconds(1000 + gently * 70);
  }
  back = !back;
  delay(1000);
}
"""
_MUSIC = """\
// The player says something of its own only when a track is over: then, and at a press, comes the next one.
void playMusic(int to, int from, int button) {
  static bool plays = false, was = false;
  if (!plays) {
    plays = tryPlayer(to, from);
    Serial.println(plays ? F("playing") : F("the player does not answer"));
    if (!plays) delay(1000);
    return;
  }
  bool pressed = button >= 0 && digitalRead(button) == LOW, over = false;
  for (byte i = 0; i < 40 && !over; i++) {
    over = digitalRead(from) == LOW;
    delayMicroseconds(250);
  }
  if (over || (pressed && !was)) {
    delay(100);
    tellPlayer(to, from, 0x01, 0);
    Serial.println(F("next track"));
  }
  was = pressed;
}
"""

_DOOR = """\
// The contact is closed while the door is shut, so a cut wire sounds it too.
void doorAlarm(int door, int buzzer, int on) {
  static int was = -1;
  int open = digitalRead(door) == HIGH;
  if (open != was) {
    was = open;
    Serial.println(open ? F("the door is open") : F("the door is shut"));
  }
  if (!open) {
    delay(10);
    return;
  }
  chirp(buzzer, on);
  delay(250);
}
"""
_FILL = f"""\
// The float closes its contact when the water lifts it. A pump that runs for {FILL_S} seconds and
// never sees that has a cut wire or an empty well: it stops, until the controller starts again.
void fillTank(int lifted, int pump, int on) {{
  static int was = -1;
  static unsigned long began;
  static bool given_up = false;
  int full = digitalRead(lifted) == LOW;
  if (given_up) return;
  if (full != was) {{
    was = full;
    began = millis();
    digitalWrite(pump, full ? !on : on);
    Serial.println(full ? F("the tank is full") : F("filling"));
    delay(1000);
  }} else if (!full && millis() - began > {FILL_S}000UL) {{
    given_up = true;
    digitalWrite(pump, !on);
    Serial.println(F("stopped: the tank never got full"));
  }}
  delay(10);
}}
"""

_BELL = """\
// One note, by hand: ``half`` is half of its wave, in millionths of a second.
void note(int buzzer, int on, int half, int ms) {
  for (long left = ms * 500L / half; left > 0; left--) {
    digitalWrite(buzzer, on);
    delayMicroseconds(half);
    digitalWrite(buzzer, !on);
    delayMicroseconds(half);
  }
}

// An E and the C below it, once for each press.
void doorbell(int button, int buzzer, int on) {
  static bool was = false;
  bool pressed = digitalRead(button) == LOW;
  if (pressed && !was) {
    Serial.println(F("ding dong"));
    note(buzzer, on, 758, 350);
    note(buzzer, on, 956, 600);
  }
  was = pressed;
  delay(10);
}
"""

_DICE = """\
// A white die of 56 x 56 dots in the middle of the display, with its black pips. 0 leaves it dark.
void drawDie(byte at, byte pips) {
  // Which of the nine places have a pip, from the corner at the top left.
  static const int PLACES[] = {0, 0x10, 0x101, 0x111, 0x145, 0x155, 0x16D};
  for (int sent = 0; sent < 1024; sent++) {
    if (sent % 128 == 0) oledAt(at, sent / 128, 0);
    if (sent % 16 == 0) {
      Wire.beginTransmission(at);
      Wire.write(byte(0x40));
    }
    int x = sent % 128 - 36;
    byte dots = 0;
    for (byte bit = 0; pips && x >= 0 && x < 56 && bit < 8; bit++) {
      int y = sent / 128 * 8 + bit - 4;
      if (y < 0 || y > 55 || (x < 28 ? x : 55 - x) + (y < 28 ? y : 55 - y) < 5) continue;
      byte across = x < 20 ? 0 : x < 36 ? 1 : 2, down = y < 20 ? 0 : y < 36 ? 1 : 2;
      int dx = x - 12 - across * 16, dy = y - 12 - down * 16;
      if (dx * dx + dy * dy > 28 || !(PLACES[pips] >> (down * 3 + across) & 1)) dots |= 1 << bit;
    }
    Wire.write(dots);
    if (sent % 16 == 15) Wire.endTransmission();
  }
}

// No hand can tell which thousandth of a second it presses in, so that is the chance in it.
void rollDice(int button) {
  static byte at = 0;
  static bool was = false;
  if (at == 0) {
    at = wakeOled();
    if (at) drawDie(at, 1);
    else {
      Serial.println(F("the display does not answer"));
      delay(2000);
    }
  }
  bool pressed = digitalRead(button) == LOW;
  if (pressed && !was) {
    static const byte ROLL[] = {3, 1, 4, 2, 5, 0};
    byte chance = millis() % 6;
    for (byte turn = 0; turn < 6; turn++) {
      if (at) drawDie(at, (chance + ROLL[turn]) % 6 + 1);
      delay(turn * 25);
    }
    Serial.println(chance + 1);
  }
  was = pressed;
  delay(5);
}
"""

_PULSE = """\
// One of a MAX30102's or a MAX30105's registers, told and asked.
void pulseSet(byte at, byte value) {
  Wire.beginTransmission(0x57);
  Wire.write(at);
  Wire.write(value);
  Wire.endTransmission();
}

int pulseAsk(byte at) {
  Wire.beginTransmission(0x57);
  Wire.write(at);
  Wire.endTransmission();
  return Wire.requestFrom(byte(0x57), byte(1)) < 1 ? -1 : Wire.read();
}

// A column of the line the heart draws on the lower half of the display. 255 leaves it dark.
void trace(byte at, byte x, byte from, byte to) {
  for (byte row = 0; row < 4; row++) {
    oledAt(at, row + 4, x);
    byte dots = 0;
    for (byte bit = 0; bit < 8; bit++) {
      byte y = row * 8 + bit;
      if (from != 255 && y >= (from < to ? from : to) && y <= (from < to ? to : from) + 1) dots |= 1 << bit;
    }
    Wire.beginTransmission(at);
    Wire.write(byte(0x40));
    Wire.write(dots);
    Wire.endTransmission();
  }
}

// A finger gives back a little less light at each beat. Fifty looks a second, and 50 000 is a finger.
void pulseMeter() {
  static byte at = 0, x = 0, was = 16, looks = 0, beats = 0;
  static bool ready = false, finger = true, low = false;
  static long middle = 0, deep = 3200;  // How far down a beat goes, in sixteenths.
  static int since = 0, between[4];
  if (!ready) {
    if (pulseAsk(0xFF) != 0x15) {
      Serial.println(F("the pulse sensor does not answer"));
      delay(2000);
      return;
    }
    pulseSet(0x09, 0x40);
    delay(20);
    static const byte HOW[] = {0x08, 0x70, 0x09, 0x03, 0x0A, 0x2F, 0x0C, 0x1F, 0x0D, 0x1F, 0x04, 0, 0x05, 0, 0x06, 0};
    for (byte i = 0; i < sizeof HOW; i += 2) pulseSet(HOW[i], HOW[i + 1]);
    at = wakeOled();
    if (at == 0) Serial.println(F("the display does not answer"));
    if (at) oledLine(at, 3, "");
    if (at) oledLine(at, 5, "");
    ready = true;
  }
  for (byte waiting = (pulseAsk(0x04) - pulseAsk(0x06)) & 31; waiting; waiting--) {
    Wire.beginTransmission(0x57);
    Wire.write(byte(0x07));
    Wire.endTransmission();
    if (Wire.requestFrom(byte(0x57), byte(6)) < 6) return;
    long red = 0, light = 0;
    for (byte i = 0; i < 3; i++) red = red << 8 | byte(Wire.read());
    for (byte i = 0; i < 3; i++) light = light << 8 | byte(Wire.read());
    if (light < 50000 || red == 0) {
      if (finger) Serial.println(F("lay a finger on the sensor"));
      if (finger && at) oledLine(at, 0, "--- BPM");
      finger = false;
      continue;
    }
    long off = light - middle;
    // One that has just come, or has moved, begins anew.
    if (!finger || off > 5000 || off < -5000) {
      finger = true;
      middle = light;
      deep = 3200;
      since = off = beats = 0;
      low = false;
    }
    middle += off / 16;
    if (deep > 1000) deep -= deep / 100;
    if (-off * 16 > deep) deep = -off * 16;
    if (since < 1000) since++;
    if (low && off > 0) low = false;
    if (!low && off * 32 < -deep && since > 15) {
      low = true;
      // The first beat has none before it to count from.
      if (beats) between[(beats - 1) % 4] = since;
      if (beats) {
        byte count = beats < 4 ? beats : 4;
        int sum = 0;
        for (byte i = 0; i < count; i++) sum += between[i];
        char words[12];
        itoa((3000L * count + sum / 2) / sum, words, 10);
        strcat(words, " BPM");
        Serial.println(words);
        if (at) oledLine(at, 0, words);
      }
      beats = beats < 200 ? beats + 1 : 197;
      since = 0;
    }
    if (looks++ % 2 == 0 && at) {
      int y = 16 + off * 224 / deep;
      byte now = y < 0 ? 0 : y > 30 ? 30 : y;
      trace(at, x, was, now);
      trace(at, (x + 6) % 128, 255, 0);
      was = now;
      x = (x + 1) % 128;
    }
  }
  delay(15);
}
"""

#: The functions of each way to do a job, and what the first of them called is called. The ready
#: program knows a way by its place here, from 1 up.
WAYS: Mapping[str, tuple[tuple[str, ...], str]] = {
    "traffic-light": ((_TRAFFIC,), "trafficLight"),
    "keypad-lock": ((_LOCK,), "keypadLock"),
    "card-gate": ((_GATE,), "cardGate"),
    "plant-watering": ((_WATER,), "waterPlant"),
    "motion-lamp": ((_MOTION,), "motionLamp"),
    "distance-alarm": ((_CHIRP,), "distanceAlarm"),
    "parking-aid": ((_CHIRP, _PARKING), "parkingAid"),
    "thermometer-oled": ((_FIGURES, _OLED_LINE, _OLED_FIGURES), "showAir"),
    "thermometer-lcd": ((_FIGURES, _LCD_FIGURES), "showAir"),
    "knob-servo": ((_KNOB,), "knobServo"),
    "button-switch": ((_SWITCH,), "buttonSwitch"),
    "running-light": ((_LIGHTS,), "runningLight"),
    "shift-lights": ((_SHIFTED,), "shiftLights"),
    "stopwatch": ((_STOPWATCH,), "stopwatch"),
    "reaction-game": ((_LCD_LINE, _REACTION), "reactionGame"),
    "remote-lamp": ((_REMOTE,), "remoteLamp"),
    "dark-lamp": ((_DARK,), "darkLamp"),
    "rainbow-strip": ((_RAINBOW,), "rainbow"),
    "clock": ((_FIGURES, _LCD_LINE, _READ_CLOCK, _CLOCK), "showClock"),
    "thermostat": ((_FIGURES, _LCD_LINE, _THERMOSTAT), "thermostat"),
    "robot-drive": ((_WHEELS, _DRIVE), "driveRobot"),
    "robot-avoid": ((_WHEELS, _AVOID), "avoidingRobot"),
    "stepper-turn": ((_STEPS,), "turnStepper"),
    "music-player": ((_MUSIC,), "playMusic"),
    "knob-dimmer": ((_DIMMER,), "knobDimmer"),
    "power-meter": ((_OLED_LINE, _POWER), "powerMeter"),
    "door-alarm": ((_CHIRP, _DOOR), "doorAlarm"),
    "tank-filler": ((_FILL,), "fillTank"),
    "doorbell": ((_BELL,), "doorbell"),
    "dice": ((_DICE,), "rollDice"),
    "pulse-meter": ((_OLED_LINE, _PULSE), "pulseMeter"),
    "door-opener": ((_OPENER,), "doorOpener"),
    "temperature-logger": ((_FIGURES, _READ_CLOCK, _LOGGER), "logAir"),
    "phone-lamp": ((_HEAR, _PHONE_LAMP), "phoneLamp"),
    "phone-robot": ((_WHEELS, _HEAR, _PHONE_ROBOT), "phoneRobot"),
    "hot-thermometer": ((_FIGURES, _OLED_LINE, _HOT_FIGURES), "showHot"),
    "knob-servos": ((_KNOBS_SERVOS,), "turnServos"),
    "phone-relays": ((_HEAR, _PHONE_RELAYS), "phoneRelays"),
    "scrolling-text": ((_SCROLLED,), "scrollWords"),
    "distance-shake": ((_SHAKE,), "shakeNear"),
    "warm-fan": ((_FIGURES, _WARM_FAN), "fanWhenWarm"),
    "level-bar": ((_LEVEL,), "showLevel"),
}
_SOIL = frozenset({"sparkfun-soil-moisture", "sparkfun-soil-moisture-cable"})
_LIGHT = frozenset({"gl5528"})
_KNOBS = frozenset({"pot-panel", "bourns-3296w", "rv09-pot"})
_SET = frozenset({"dip-switch-4", "dip-switch-8"})
#: What reads higher the more there is of it, wired as ``leadwiring`` and the ready circuits have it.
_LEVELS = _KNOBS | _SOIL | _LIGHT | {"ntc-mf52"}
#: One function of a sketch with the comment over it, and what it is called.
_FUNCTION = re.compile(r"(?:^//[^\n]*\n)*^\w[\w ]*[ *&](\w+)\([^;]*?\) \{\n.*?^\}\n", re.MULTILINE | re.DOTALL)


@dataclass(frozen=True, slots=True)
class Job:
    """What one circuit is for, and which pins do it."""

    #: Its id, one of ``JOB_NAMES``, and which of ``WAYS`` does it here.
    id: str
    way: str
    #: One of ``JOB_HINTS``, and what goes in its fields.
    hint: str
    fields: tuple[tuple[str, str], ...]
    #: The constants of its pins, in the order its function takes them.
    pins: tuple[str, ...]
    #: What follows them: whether a pin is on when it is high.
    levels: tuple[int, ...]
    devices: tuple[Device, ...]
    #: Pins that are left alone low: written high before they are made outputs.
    rests_high: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return JOB_NAMES[self.id]

    @property
    def tail(self) -> str:
        """What the name of its sketch ends in."""
        return self.id.replace("-", "_")

    def says(self, template: str | None = None) -> str:
        """What to try, in English or in ``template``, which is that sentence translated."""
        return (template if template is not None else JOB_HINTS[self.hint]).format(**dict(self.fields))


class _Board:
    """What is on one controller's pins, by what it is."""

    def __init__(self, doc: PerfDocument, report: McuReport, *, shared: bool = False) -> None:
        self.report = report
        self.nets = doc.nets
        self.parts = {part.ref: part for part in circuit_parts(doc)}
        #: Whether what else is there may be another circuit's, with a job of its own.
        self.shared = shared

    def only(self, *kinds: DeviceKind) -> bool:
        """Whether nothing of another kind is there, whose circuit this then is."""
        return self.shared or all(one.kind in kinds for one in self.report.devices)

    def two_parts(self) -> bool:
        """Whether a button and one device are all there is."""
        return self.shared or (len(self.report.devices) <= 1 and len(
            # A board that prints SDA on a pin has that said of it, and it is the device's all the same.
            [pin for pin in self.report.pins if pin.role != "gpio" and not pin.role.startswith("bus-")]) <= 1)

    def without(self, job: Job) -> _Board:
        """The same with what ``job`` works taken off the pins."""
        rest = copy(self)
        used = {ref for _field, ref in job.fields} | {one.ref for one in job.devices}
        rest.report = replace(
            self.report, devices=tuple(one for one in self.report.devices if one.ref not in used),
            pins=tuple(pin for pin in self.report.pins
                       if pin.macro_name not in job.pins and used.isdisjoint(pin.connected_refs)))
        return rest

    def idle(self) -> bool:
        """Whether nothing is left on the pins for a job to work."""
        return not self.report.devices and all(pin.role not in ("led", "relay", "button") for pin in self.report.pins)

    def device(self, *kinds: DeviceKind) -> Device | None:
        return next((one for one in self.report.devices if one.kind in kinds), None)

    def part(self, kind: DeviceKind, ids: frozenset[str]) -> Device | None:
        return next((one for one in self.report.devices
                     if one.kind == kind and one.ref in self.parts and kind_of(self.parts[one.ref]) in ids), None)

    def pin(self, role: str) -> PinMapping | None:
        # A DIP switch is set and left: none of what is pressed or held here is meant for one.
        return next((pin for pin in self.report.pins if pin.role == role and pin.connected_refs and not (
            pin.connected_refs[-1] in self.parts and kind_of(self.parts[pin.connected_refs[-1]]) in _SET)), None)

    def led(self, colour: str) -> PinMapping | None:
        return next((pin for pin in self.report.pins if pin.role == "led" and not pin.active_low and any(
            led_colour(self.parts[ref].value) == colour for ref in pin.connected_refs if ref in self.parts)), None)

    def lights(self) -> tuple[str, ...]:
        """The pins of a red, a yellow and a green LED, or nothing where one is missing."""
        found = [pin.macro_name for colour in ("red", "yellow", "green") if (pin := self.led(colour)) is not None]
        return tuple(found) if len(found) == 3 else ()

    def switched(self) -> tuple[str, str, bool, tuple[Device, ...]] | None:
        """What a pin turns on and off: its name, the pin, whether that is low for on, and its device."""
        # A board of several is what many things are switched with.
        boards = sorted((one for one in self.report.devices if one.kind == "relay-module"), key=lambda one: len(one.constants))
        if boards:
            board = boards[0]
            return board.ref, board.constants[0], True, (board,)  # Most of them pull in on a LOW.
        if (module := self.part("motor", _MODULES)) is not None:
            return module.ref, module.constants[0], False, (module,)
        pin = self.pin("relay")
        if pin is not None and self.solenoid("solenoid-valve-12v") is pin:
            return None  # What lets water through is no lamp and no lock.
        return None if pin is None else (pin.connected_refs[-1], pin.macro_name, pin.active_low, ())

    def solenoid(self, id_: str) -> PinMapping | None:
        """The pin that a transistor switches this solenoid with."""
        return next((pin for pin in self.report.pins if pin.role == "relay" and pin.connected_refs[-1] in self.parts
                     and kind_of(self.parts[pin.connected_refs[-1]]) == id_), None)

    def pump(self) -> tuple[str, bool, tuple[Device, ...]] | None:
        """What brings water: the pin of a motor or a valve, whether that is low for on, and its device."""
        if (motor := self.part("motor", _PUMPS)) is not None:
            return motor.constants[0], motor.active_low, (motor,)
        valve = self.solenoid("solenoid-valve-12v")
        return None if valve is None else (valve.macro_name, valve.active_low, ())


def _traffic(board: _Board) -> Job | None:
    found = board.lights()
    if not found or not board.only("contact", "buzzer"):
        return None  # With a sensor beside them, three lights say something of what it measures.
    button = board.pin("button")
    if button is None or not button.active_low:
        return Job("traffic-light", "traffic-light", "traffic-light", (), found, (), ())
    return Job("traffic-light", "traffic-light", "traffic-light-button", (("button", button.connected_refs[-1]),),
               (*found, button.macro_name), (), ())


def _lock(board: _Board) -> Job | None:
    keypad, display, lock = board.device("keypad"), board.device("lcd"), board.switched()
    if keypad is None or display is None or lock is None:
        return None
    ref, pin, low, more = lock
    return Job("keypad-lock", "keypad-lock", "keypad-lock", (("code", CODE), ("keypad", keypad.ref), ("lock", ref)),
               (*keypad.constants, pin), (not low,), (keypad, display, *more), (pin,) if low else ())


def _gate(board: _Board) -> Job | None:
    reader, servo = board.device("rfid"), board.device("servo")
    if reader is None or servo is None:
        return None
    return Job("card-gate", "card-gate", "card-gate", (("reader", reader.ref),),
               (*reader.constants[3:], servo.constants[0]), (), (reader, servo))


def _water(board: _Board) -> Job | None:
    soil, pump = board.part("analog", _SOIL), board.pump()
    if soil is None or pump is None:
        return None
    return Job("plant-watering", "plant-watering", "plant-watering", (("sensor", soil.ref),),
               (soil.constants[0], pump[0]), (not pump[1],), (soil, *pump[2]))


def _motion(board: _Board) -> Job | None:
    sensor, lamp = board.part("digital", frozenset({"hc-sr501"})), board.switched()
    if sensor is None or lamp is None:
        return None
    ref, pin, low, more = lamp
    return Job("motion-lamp", "motion-lamp", "motion-lamp", (("sensor", sensor.ref), ("lamp", ref)),
               (sensor.constants[0], pin), (not low,), (sensor, *more), (pin,) if low else ())


def _parking(board: _Board) -> Job | None:
    sensor, buzzer, lights = board.device("distance"), board.device("buzzer"), board.lights()
    if sensor is None or buzzer is None or not lights:
        return None
    return Job("parking-aid", "parking-aid", "parking-aid",
               (("sensor", sensor.ref), ("near", str(NEAR_CM)), ("stop", str(STOP_CM))),
               (*sensor.constants, *lights, buzzer.constants[0]), (not buzzer.active_low,), (sensor, buzzer))


def _alarm(board: _Board) -> Job | None:
    sensor, buzzer = board.device("distance"), board.device("buzzer")
    if sensor is None or buzzer is None:
        return None
    return Job("distance-alarm", "distance-alarm", "distance-alarm", (("near", str(NEAR_CM)), ("sensor", sensor.ref)),
               (*sensor.constants, buzzer.constants[0]), (not buzzer.active_low,), (sensor, buzzer))


def _shake(board: _Board) -> Job | None:
    sensor, motor = board.device("distance"), board.part("motor", frozenset({"vibration-motor"}))
    if sensor is None or motor is None:
        return None
    return Job("distance-shake", "distance-shake", "distance-shake",
               (("near", str(NEAR_CM)), ("sensor", sensor.ref), ("motor", motor.ref)),
               (*sensor.constants, motor.constants[0]), (not motor.active_low,), (sensor, motor))


def _warm(board: _Board) -> Job | None:
    sensor, fan = board.device("dht"), board.part("motor", _FANS)
    if sensor is None or fan is None:
        return None
    return Job("warm-fan", "warm-fan", "warm-fan", (("warm", str(WARM_C)), ("sensor", sensor.ref), ("fan", fan.ref)),
               (sensor.constants[0], fan.constants[0]), (not fan.active_low, "11" in sensor.name), (sensor, fan))


def _contact(board: _Board, ids: frozenset[str]) -> Device | None:
    """A contact that joins its pin to ground when it closes: the pin holds itself up until then."""
    found = board.part("contact", ids)
    return found if found is not None and any(
        is_ground_net(net) and any(node.component_ref == found.ref for node in net.nodes) for net in board.nets) else None


def _door(board: _Board) -> Job | None:
    door, buzzer = _contact(board, frozenset({"door-contact", "reed-switch-glass"})), board.device("buzzer")
    if door is None or buzzer is None:
        return None
    return Job("door-alarm", "door-alarm", "door-alarm", (("door", door.ref),),
               (door.constants[0], buzzer.constants[0]), (not buzzer.active_low,), (door, buzzer))


def _pulse(board: _Board) -> Job | None:
    sensor, display = board.part("i2c", frozenset({"sparkfun-max30105"})), board.device("oled")
    if sensor is None or display is None or not board.only("i2c", "oled", "contact"):
        return None
    return Job("pulse-meter", "pulse-meter", "pulse-meter", (("sensor", sensor.ref), ("display", display.ref)),
               (), (), (sensor, display))


def _bell(board: _Board) -> Job | None:
    button, bell = board.pin("button"), board.device("buzzer")
    if button is None or bell is None or not button.active_low or not board.two_parts():
        return None  # Beside anything else, a button and a buzzer are for that.
    return Job("doorbell", "doorbell", "doorbell", (("button", button.connected_refs[-1]), ("bell", bell.ref)),
               (button.macro_name, bell.constants[0]), (not bell.active_low,), (bell,))


def _dice(board: _Board) -> Job | None:
    button, display = board.pin("button"), board.device("oled")
    if button is None or display is None or not button.active_low or not board.two_parts():
        return None
    return Job("dice", "dice", "dice", (("button", button.connected_refs[-1]), ("display", display.ref)),
               (button.macro_name,), (), (display,))


def _fill(board: _Board) -> Job | None:
    level, pump = _contact(board, frozenset({"float-switch"})), board.pump()
    if level is None or pump is None:
        return None
    return Job("tank-filler", "tank-filler", "tank-filler", (("float", level.ref), ("seconds", str(FILL_S))),
               (level.constants[0], pump[0]), (not pump[1],), (level, *pump[2]))


def _thermostat(board: _Board) -> Job | None:
    sensor, knob, heater, display = (
        board.device("dht"), board.part("analog", _KNOBS), board.switched(), board.device("lcd"))
    if sensor is None or knob is None or heater is None or display is None:
        return None
    ref, pin, low, more = heater
    return Job("thermostat", "thermostat", "thermostat", (("knob", knob.ref), ("sensor", sensor.ref), ("heater", ref)),
               (sensor.constants[0], knob.constants[0], pin), (not low, "11" in sensor.name),
               (sensor, knob, display, *more), (pin,) if low else ())


def _reaction(board: _Board) -> Job | None:
    light, button, display = board.pin("led"), board.pin("button"), board.device("lcd")
    if light is None or button is None or display is None or not button.active_low or not board.only(
            "lcd", "contact"):
        return None
    return Job("reaction-game", "reaction-game", "reaction-game",
               (("button", button.connected_refs[-1]), ("light", light.connected_refs[-1])),
               (light.macro_name, button.macro_name), (not light.active_low,), (display,))


def _remote(board: _Board) -> Job | None:
    eye, lamp = board.device("remote"), board.switched()
    if eye is None or lamp is None:
        return None
    ref, pin, low, more = lamp
    return Job("remote-lamp", "remote-lamp", "remote-lamp", (("eye", eye.ref), ("lamp", ref)),
               (eye.constants[0], pin), (not low,), (eye, *more), (pin,) if low else ())


#: Motors that move water or could, and the ones that move air.
_PUMPS = frozenset({"water-pump-3v", "dc-motor-130"})
#: A transistor on a board of its own, for whatever is on its terminals.
_MODULES = frozenset({"irf520-module"})
_FANS = frozenset({"fan-5v", "fan-12v"})
#: What a phone connects to.
_BLUETOOTH = frozenset({"hc-05", "hc-06"})


def _phone(board: _Board) -> Job | None:
    """Something to switch or to drive, and a phone to do it from."""
    air = board.part("air", _BLUETOOTH)
    if air is None:
        return None
    driver, lamp = board.device("bridge"), board.switched()
    if driver is not None and len(driver.constants) >= 4 and board.only("bridge", "air", "contact"):
        return Job("phone-robot", "phone-robot", "phone-robot", (("air", air.ref),),
                   (*driver.constants[:4], air.constants[1]), (), (driver, air))
    relays = next((one for one in board.report.devices if one.kind == "relay-module" and len(one.constants) > 1), None)
    if relays is not None:
        return Job("phone-relays", "phone-relays", "phone-relays", (("air", air.ref), ("relays", relays.ref)),
                   (*air.constants, *relays.constants), (), (air, relays), relays.constants)
    if lamp is None:
        return None
    ref, pin, low, more = lamp
    return Job("phone-lamp", "phone-lamp", "phone-lamp", (("air", air.ref), ("lamp", ref)),
               (*air.constants, pin), (not low,), (air, *more), (pin,) if low else ())


def _dark(board: _Board) -> Job | None:
    sensor, knob, lamp = board.part("analog", _LIGHT), board.part("analog", _KNOBS), board.switched()
    if sensor is None or knob is None or lamp is None or any(
            is_ground_net(net) and node.component_ref == sensor.ref for net in board.nets for node in net.nodes):
        return None  # With its resistor above it, it reads higher in the dark.
    ref, pin, low, more = lamp
    return Job("dark-lamp", "dark-lamp", "dark-lamp", (("sensor", sensor.ref), ("lamp", ref), ("knob", knob.ref)),
               (sensor.constants[0], knob.constants[0], pin), (not low,), (sensor, knob, *more), (pin,) if low else ())


def _rainbow(board: _Board) -> Job | None:
    strip, knob = board.device("strip"), board.part("analog", _KNOBS)
    if strip is None or board.report.family not in ("avr-arduino", "esp32"):
        return None  # Its bits are timed for these two.
    if knob is None:
        return Job("rainbow-strip", "rainbow-strip", "rainbow-strip", (("strip", strip.ref),), strip.constants, (), (strip,))
    return Job("rainbow-strip", "rainbow-strip", "rainbow-strip-knob", (("strip", strip.ref), ("knob", knob.ref)),
               (strip.constants[0], knob.constants[0]), (), (strip, knob))


def _clock(board: _Board) -> Job | None:
    clock, display = board.part("i2c", frozenset({"ds3231-rtc"})), board.device("lcd")
    if clock is None or display is None or not board.only("i2c", "lcd", "contact"):
        return None
    button = board.pin("button")
    if button is None or not button.active_low:
        return Job("clock", "clock", "clock", (("clock", clock.ref),), (), (), (clock, display))
    return Job("clock", "clock", "clock-button", (("clock", clock.ref), ("button", button.connected_refs[-1])),
               (button.macro_name,), (), (clock, display))


def _thermometer(board: _Board) -> Job | None:
    sensor, display = board.device("dht"), board.device("oled", "lcd")
    if sensor is None or display is None:
        return None
    return Job("thermometer", f"thermometer-{display.kind}", "thermometer",
               (("sensor", sensor.ref), ("display", display.ref)),
               (sensor.constants[0],), ("11" in sensor.name,), (sensor, display))


def _hot(board: _Board) -> Job | None:
    sensor, display = board.device("max6675", "max31855"), board.device("oled")
    if sensor is None or display is None:
        return None
    return Job("hot-thermometer", "hot-thermometer", "hot-thermometer", (("sensor", sensor.ref), ("display", display.ref)),
               sensor.constants, (sensor.kind == "max31855",), (sensor, display))


def _logger(board: _Board) -> Job | None:
    sensor, card = board.device("dht"), board.device("sd")
    clock = board.part("i2c", frozenset({"ds3231-rtc"}))
    if sensor is None or card is None or clock is None:
        return None
    return Job("temperature-logger", "temperature-logger", "temperature-logger", (("sensor", sensor.ref), ("card", card.ref)),
               (sensor.constants[0], card.constants[3]), ("11" in sensor.name,), (sensor, clock, card))


def _knobs(board: _Board) -> Job | None:
    """Two servos or more, each with a knob: the first with the first, by their names."""
    def named(kind: DeviceKind) -> list[Device]:
        return sorted((one for one in board.report.devices if one.kind == kind and (
            kind == "servo" or (one.ref in board.parts and kind_of(board.parts[one.ref]) in _KNOBS))),
            key=lambda one: (len(one.ref), one.ref))
    pairs = list(zip(named("analog"), named("servo"), strict=False))[:8]
    if len(pairs) < 2:
        return None
    knobs, servos = zip(*pairs, strict=True)
    return Job("knob-servos", "knob-servos", "knob-servos", (("knob", knobs[0].ref), ("servo", servos[0].ref)),
               tuple(one.constants[0] for one in (*knobs, *servos)), (), (*knobs, *servos))


def _knob(board: _Board) -> Job | None:
    knob, servo = board.part("analog", _KNOBS), board.device("servo")
    if knob is None or servo is None:
        return None
    return Job("knob-servo", "knob-servo", "knob-servo", (("knob", knob.ref), ("servo", servo.ref)),
               (knob.constants[0], servo.constants[0]), (), (knob, servo))


def _opener(board: _Board) -> Job | None:
    button, lock = board.pin("button"), board.solenoid("solenoid-lock-12v")
    if button is None or lock is None or not button.active_low or not board.only("contact"):
        return None  # A keypad or a card reader opens it another way.
    return Job("door-opener", "door-opener", "door-opener",
               (("button", button.connected_refs[-1]), ("lock", lock.connected_refs[-1])),
               (button.macro_name, lock.macro_name), (not lock.active_low,), ())


def _switch(board: _Board) -> Job | None:
    button, load = board.pin("button"), board.switched()
    if button is None or load is None or not button.active_low:
        return None
    ref, pin, low, more = load
    if (lock := board.solenoid("solenoid-lock-12v")) is not None and lock.macro_name == pin:
        return None  # Left open, a lock's coil burns.
    # Where there is no LED to say so, the pin itself is written twice.
    lamp = board.pin("led")
    shown, dark = (pin, low) if lamp is None else (lamp.macro_name, lamp.active_low)
    return Job("button-switch", "button-switch", "button-switch", (("button", button.connected_refs[-1]), ("load", ref)),
               (button.macro_name, pin, shown), (not low, not dark), more, (pin,) if low else ())


def _row(board: _Board) -> list[PinMapping]:
    """The LEDs in their order, where there are enough of them to be a row and all light alike."""
    lights = sorted((pin for pin in board.report.pins if pin.role == "led"),
                    key=lambda pin: (len(pin.connected_refs[-1]), pin.connected_refs[-1], len(pin.macro_name), pin.macro_name))
    return lights if 3 <= len(lights) <= 12 and len({pin.active_low for pin in lights}) == 1 else []


def _level(board: _Board) -> Job | None:
    """A row of lights that says how much of something there is."""
    lights, sensor = _row(board), board.part("analog", _LEVELS)
    if not lights or sensor is None or not board.only("analog") or (board.pin("button") is not None and not board.shared):
        return None
    turned = board.part("analog", _KNOBS) is sensor
    return Job("level-bar", "level-bar", "level-bar" if turned else "level-bar-sensor", (("sensor", sensor.ref),),
               (sensor.constants[0], *(pin.macro_name for pin in lights)), (not lights[0].active_low,), (sensor,))


def _running(board: _Board) -> Job | None:
    lights = _row(board)
    if not lights or not board.only("contact"):
        return None
    button, low = board.pin("button"), lights[0].active_low
    if button is not None and not button.active_low:
        button = None
    pins = tuple(pin.macro_name for pin in lights)
    if button is None:
        return Job("running-light", "running-light", "running-light", (), pins, (not low,), ())
    return Job("running-light", "running-light", "running-light-button", (("button", button.connected_refs[-1]),),
               (*pins, button.macro_name), (not low,), ())


def _with_button(board: _Board, id_: str, way: str, device: Device) -> Job:
    """A job on one device that a button has a say in, where there is one."""
    button = board.pin("button")
    if button is None or not button.active_low:
        return Job(id_, way, id_, (), device.constants, (), (device,))
    return Job(id_, way, f"{id_}-button", (("button", button.connected_refs[-1]),),
               (*device.constants, button.macro_name), (), (device,))


def _shifted(board: _Board) -> Job | None:
    register = board.device("shift")
    if register is None or not board.only("shift", "contact"):
        return None
    lit = [part for part in board.parts.values() if led_colour(part.value) is not None or part.symbol == "led"]
    on_pins = {ref for pin in board.report.pins if pin.role == "led" for ref in pin.connected_refs}
    if len([part for part in lit if part.ref not in on_pins]) < 3:
        return None
    return _with_button(board, "running-light", "shift-lights", register)


def _stopwatch(board: _Board) -> Job | None:
    digits = board.part("max7219", frozenset({"max7219"}))
    if digits is None or not board.only("max7219", "contact"):
        return None
    return _with_button(board, "stopwatch", "stopwatch", digits)


def _scrolled(board: _Board) -> Job | None:
    """Four matrices in a row are for words. Of the single ones not all have the same dot first."""
    rows = board.part("max7219", frozenset({"max7219-matrix-4"}))
    if rows is None or not board.only("max7219", "contact"):
        return None
    return Job("scrolling-text", "scrolling-text", "scrolling-text", (("display", rows.ref),), rows.constants, (), (rows,))


def _robot(board: _Board) -> Job | None:
    """Two motors on one driver are a car's two sides."""
    driver, eye = board.device("bridge"), board.device("distance")
    if driver is None or len(driver.constants) < 4 or not board.only("bridge", "distance", "contact"):
        return None
    if eye is None:
        return Job("robot-drive", "robot-drive", "robot-drive", (), driver.constants[:4], (), (driver,))
    return Job("robot-avoid", "robot-avoid", "robot-avoid", (("sensor", eye.ref), ("near", str(AVOID_CM))),
               (*driver.constants[:4], *eye.constants), (), (driver, eye))


def _steps(board: _Board) -> Job | None:
    driver = board.device("stepper")
    if driver is None or not board.only("stepper", "contact"):
        return None
    return Job("stepper-turn", "stepper-turn", "stepper-turn", (), driver.constants, (), (driver,))


def _music(board: _Board) -> Job | None:
    player = board.device("player")
    if player is None or not board.only("player", "contact"):
        return None
    button = board.pin("button")
    if button is None or not button.active_low:
        return Job("music-player", "music-player", "music-player", (("player", player.ref),), player.constants, (), (player,))
    return Job("music-player", "music-player", "music-player-button",
               (("player", player.ref), ("button", button.connected_refs[-1])),
               (*player.constants, button.macro_name), (), (player,))


def _dimmer(board: _Board) -> Job | None:
    """A knob and the one thing there is to set with it."""
    knob, motor = board.part("analog", _KNOBS), board.device("motor")
    if motor is not None and board.part("motor", _FANS) is motor:
        return None  # What is inside a fan of two wires is for a steady supply.
    lamps = [pin for pin in board.report.pins if pin.role == "led"]
    if knob is None or len(lamps) + (motor is not None) != 1 or (
            board.pin("button") is not None and not board.shared) or not board.only("analog", "motor", "contact"):
        return None
    if motor is not None:
        return Job("knob-dimmer", "knob-dimmer", "knob-dimmer-motor", (("knob", knob.ref), ("load", motor.ref)),
                   (knob.constants[0], motor.constants[0]), (not motor.active_low,), (knob, motor))
    return Job("knob-dimmer", "knob-dimmer", "knob-dimmer", (("knob", knob.ref), ("load", lamps[0].connected_refs[-1])),
               (knob.constants[0], lamps[0].macro_name), (not lamps[0].active_low,), (knob,))


def _power(board: _Board) -> Job | None:
    meter, display = board.part("i2c", frozenset({"adafruit-ina219", "adafruit-ina219-stemma-qt"})), board.device("oled")
    if meter is None or display is None or not board.only("i2c", "oled", "contact"):
        return None
    return Job("power-meter", "power-meter", "power-meter", (("display", display.ref), ("sensor", meter.ref)),
               (), (), (meter, display))


#: In the order they are looked for: the ones of more parts first.
_LOOKED_FOR: tuple[Callable[[_Board], Job | None], ...] = (
    _lock, _gate, _traffic, _parking, _water, _motion, _alarm, _shake, _thermostat, _warm, _logger, _thermometer, _hot, _clock, _reaction,
    _phone, _remote, _dark, _knobs, _knob, _opener, _switch, _rainbow, _level, _running, _shifted, _stopwatch, _scrolled, _robot, _steps, _music,
    _dimmer, _power, _door, _fill, _bell, _dice, _pulse)


#: How many circuits on one controller are told apart.
_MOST_JOBS = 3


def find_jobs(doc: PerfDocument, report: McuReport) -> tuple[Job, ...]:
    """What the circuits on this controller's pins are for, no part in two of them: the fewest jobs
    that leave nothing on the pins without one, or where there are none such, one after the other
    whatever is known for what it is."""
    if report.family == "attiny":
        return ()  # No serial port to speak on, and none of these fits on its pins.
    board = _Board(doc, report)
    found: list[Job] = []
    rest = board
    while (job := next((job for look in _LOOKED_FOR if (job := look(rest)) is not None), None)) is not None:
        found.append(job)
        rest = rest.without(job)
    if rest.idle():
        return tuple(found)
    board.shared = True
    for many in range(2, _MOST_JOBS + 1):
        if (all_of_it := _covering(board, many)) is not None:
            return all_of_it
    return tuple(found)


def _covering(board: _Board, many: int) -> tuple[Job, ...] | None:
    """``many`` jobs that between them work all there is on the pins."""
    if many == 0:
        return () if board.idle() else None
    alone = copy(board)
    alone.shared = False
    tried: list[Job] = []
    for look in _LOOKED_FOR:
        for job in (look(board), look(alone)):
            if job is None or job in tried:
                continue
            tried.append(job)
            if (others := _covering(board.without(job), many - 1)) is not None:
                return (job, *others)
    return None


def find_job(doc: PerfDocument, report: McuReport) -> Job | None:
    """What the circuit on this controller's pins is for, or None where nothing here says."""
    return next(iter(find_jobs(doc, report)), None)


def job_sketch(job: Job, report: McuReport, doc_name: str = "") -> str:
    """The job as an Arduino sketch: whole, with no library but what comes with the Arduino IDE."""
    code, called = WAYS[job.way]
    lines = [
        f"// {job.name}: generated by Perfboard Studio",
        f"// Board: {sketch_comment(doc_name) or sketch_comment(report.name)}",
        f"// MCU: {report.ref} ({sketch_comment(report.name)}) — {sketch_comment(report.board_hint)}",
        f"// Programming: {programming_comment(report)}",
        f"// {sketch_comment(job.says())}", "",
    ]
    on_wires = any(one.kind in I2C_KINDS for one in job.devices)
    lines += ["#include <Wire.h>", ""] if on_wires else []
    lines += ["#include <SPI.h>", ""] if any(one.kind in ON_SPI for one in job.devices) else []
    lines += ["#include <SD.h>", ""] if job.way == "temperature-logger" else []
    lines += [f"const int {pin.macro_name:<20} = {pin.code_pin:<4}; // {sketch_comment(pin.summary)}"
              for pin in report.pins]
    if arrays := [line for line in state_lines(job.devices) if line.startswith("const")]:
        lines += ["", *arrays]
    if job.way in ("running-light", "level-bar"):
        lines += ["", f"const int LEDS[] = {{{', '.join(_leds(job, report))}}};"]
    if job.way == "knob-servos":
        half = len(job.pins) // 2
        lines += ["", f"const int KNOBS[] = {{{', '.join(job.pins[:half])}}};",
                  f"const int SERVOS[] = {{{', '.join(job.pins[half:])}}};"]
    if job.way == "phone-relays":
        lines += ["", f"const int RELAYS[] = {{{', '.join(job.pins[2:])}}};"]
    lines += ["", _called("\n".join((*helpers(job.devices), *code)), called).rstrip("\n")]
    sets = any("readClock(" in part for part in code)
    lines += ["", _SET_CLOCK.rstrip("\n")] if sets else []
    lines += ["", "void setup() {", "  Serial.begin(115200);"]
    lines += [f"  {line}" for line in wire_lines(report, list(job.devices))] if on_wires else []
    lines += ["  setClock(__DATE__, __TIME__);"] if sets else []
    lines += [f"  digitalWrite({pin}, HIGH);" for pin in job.rests_high]
    devices = {name for one in job.devices for name in one.constants}
    for pin in report.pins:
        if pin.macro_name in job.pins and pin.macro_name not in devices and pin.direction != "ANALOG":
            lines.append(f"  pinMode({pin.macro_name}, {pin.direction});")
    lines += [f"  {line}" for line in setup_lines(job.devices)]
    # Once more: an ESP32 leaves a pin that is no output yet as it was.
    lines += [f"  digitalWrite({pin}, HIGH);" for pin in job.rests_high]
    lines += ["}", "", "void loop() {", f"  {called}({', '.join(_given(job, report))});", "}", ""]
    return "\n".join(lines)


def _leds(job: Job, report: McuReport) -> list[str]:
    lit = {pin.macro_name for pin in report.pins if pin.role == "led"}
    return [name for name in job.pins if name in lit]


def _called(code: str, first: str) -> str:
    """``code`` without the functions that ``first`` has no need of: the parts' own tests."""
    while spare := next((one for one in _FUNCTION.finditer(code) if one[1] != first and len(
            re.findall(rf"\b{one[1]}\(", code)) == 1), None):
        code = code[:spare.start()] + code[spare.end():].lstrip("\n")
    return code


def _given(job: Job, report: McuReport) -> list[str]:
    """What its function is called with, as a sketch has it."""
    pins = list(job.pins)
    if job.way == "keypad-lock":
        keypad = next(one for one in job.devices if one.kind == "keypad")
        rows, columns = (line.split()[2].split("[")[0] for line in state_lines([keypad]))
        pins = [rows, columns, pins[-1]]
    if job.way == "running-light":
        lights = _leds(job, report)
        return ["LEDS", str(len(lights)), "HIGH" if job.levels[0] else "LOW", *(job.pins[len(lights):] or ["-1"])]
    if job.way == "level-bar":
        return [pins[0], "LEDS", str(len(pins) - 1), "HIGH" if job.levels[0] else "LOW",
                str(4095 if report.family == "esp32" else 1023)]
    if job.way == "phone-relays":
        return [*pins[:2], "RELAYS", str(len(pins) - 2)]
    if job.way == "knob-servos":
        return ["KNOBS", "SERVOS", str(len(pins) // 2), str(4095 if report.family == "esp32" else 1023)]
    if job.way in ("traffic-light", "shift-lights", "stopwatch") and len(pins) == 3:
        pins.append("-1")  # No button.
    if (job.way == "clock" and not pins) or (job.way == "rainbow-strip" and len(pins) == 1) or (
            job.way == "music-player" and len(pins) == 2):
        pins.append("-1")
    if job.way == "thermostat":
        on, eleven = job.levels
        pins += ["HIGH" if on else "LOW", "true" if eleven else "false"]
        return [*pins, str(4095 if report.family == "esp32" else 1023)]
    if job.way == "warm-fan":
        return [*pins, "HIGH" if job.levels[0] else "LOW", "true" if job.levels[1] else "false"]
    levels = [("true" if level else "false") if job.id in ("thermometer", "temperature-logger", "hot-thermometer") else "HIGH" if level else "LOW" for level in job.levels]
    full = [str(4095 if report.family == "esp32" else 1023)] if job.way in ("plant-watering", "knob-servo", "dark-lamp", "knob-dimmer", "rainbow-strip") else []
    return [*pins, *levels, *full]


def all_functions() -> list[str]:
    """Every one of them, for the ready program, where two ways to show a thermometer's figures
    cannot have one name."""
    out: list[str] = []
    for way, (code, called) in WAYS.items():
        for part in code:
            own = part.replace("void showAir(", "void showAirOn" + ("Oled(" if way.endswith("oled") else "Lcd("))
            if own not in out:
                out.append(own)
        assert called
    return out


__all__ = [
    "AVOID_CM", "CODE", "FILL_S", "JOB_HINTS", "JOB_NAMES", "NEAR_CM", "STOP_CM", "WARM_C", "WAYS", "WET_PERCENT", "Job", "all_functions", "find_job", "find_jobs",
    "job_sketch"]
