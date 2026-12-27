// Room thermometer: how warm and how damp the room is, on a display, and a light when it is
// too damp. For the board in room-thermometer.perf. Load it in the Simulate window, or upload
// it to the Nano. It needs no library: the sensor and the display are both spoken to here.

const int SENSOR = 2;
const int DAMP = 3;        // the blue light
const int TOO_DAMP = 60;   // percent
const int DISPLAY = 0x27;  // the display's I2C address; some are 0x3F

// ---- The DHT22 sensor ----

byte data[5];

// Wait for the sensor's wire to go to a level, but not for ever.
bool waitFor(int level) {
  for (int i = 0; i < 250; i++) {
    if (digitalRead(SENSOR) == level) return true;
    delayMicroseconds(1);
  }
  return false;
}

// Forty bits: a short pulse is a 0 and a long one a 1. The fifth byte is the sum of the others.
bool readSensor() {
  pinMode(SENSOR, OUTPUT);
  digitalWrite(SENSOR, LOW);  // two milliseconds of this wakes it
  delay(2);
  pinMode(SENSOR, INPUT);
  if (!waitFor(LOW) || !waitFor(HIGH) || !waitFor(LOW)) return false;
  for (int bit = 0; bit < 40; bit++) {
    if (!waitFor(HIGH)) return false;
    delayMicroseconds(40);
    data[bit / 8] = data[bit / 8] << 1 | digitalRead(SENSOR);
    if (!waitFor(LOW)) return false;
  }
  return data[4] == (byte)(data[0] + data[1] + data[2] + data[3]);
}

// ---- The display ----

// The chip's own I2C: start, one byte after another, stop.
void busDo(byte what) {
  TWCR = what | _BV(TWINT) | _BV(TWEN);
  for (int i = 0; i < 1000 && !(TWCR & _BV(TWINT)); i++) delayMicroseconds(1);
}

// One byte to the eight pins of the chip on the display's back: its data, light, enable and RS.
void pins(byte value) {
  busDo(_BV(TWSTA));
  TWDR = DISPLAY << 1;
  busDo(0);
  TWDR = value;
  busDo(0);
  TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO);
  delayMicroseconds(20);
}

void half(byte value) {
  pins(value | 0x08 | 0x04);
  pins(value | 0x08);
}

void send(byte value, byte letter) {
  half((value & 0xF0) | letter);
  half((value << 4) | letter);
  delayMicroseconds(50);
}

void startDisplay() {
  TWBR = 72;  // 100 kHz
  delay(50);
  half(0x30);
  delay(5);
  half(0x30);
  delay(1);
  half(0x30);
  half(0x20);     // four wires at a time from here on
  send(0x28, 0);  // two lines
  send(0x0C, 0);  // on, with no cursor
  send(0x01, 0);  // empty
  delay(2);
}

void say(byte line, const char *text) {
  send(0x80 | line * 0x40, 0);
  while (*text) send(*text++, 1);
}

// A number of tenths as "-12.3", always six places wide.
void sayTenths(int tenths) {
  char text[7] = "      ";
  bool below = tenths < 0;
  if (below) tenths = -tenths;
  int at = 5;
  text[at--] = '0' + tenths % 10;
  text[at--] = '.';
  tenths /= 10;
  do {
    text[at--] = '0' + tenths % 10;
    tenths /= 10;
  } while (tenths);
  if (below) text[at] = '-';
  for (at = 0; at < 6; at++) send(text[at], 1);
}

// ---- The thermometer ----

void setup() {
  pinMode(DAMP, OUTPUT);
  startDisplay();
  say(0, "Room thermometer");
  delay(1000);  // the sensor needs a second to wake up
}

void loop() {
  if (readSensor()) {
    int humidity = data[0] << 8 | data[1];
    int warmth = (data[2] & 0x7F) << 8 | data[3];
    if (data[2] & 0x80) warmth = -warmth;
    say(0, "Temp    ");
    sayTenths(warmth);
    send(0xDF, 1);  // the display's own degree sign
    send('C', 1);
    send(' ', 1);
    say(1, "Humidity");
    sayTenths(humidity);
    send('%', 1);
    digitalWrite(DAMP, humidity >= TOO_DAMP * 10);
  } else {
    say(0, "No answer from  ");
    say(1, "the sensor      ");
    digitalWrite(DAMP, LOW);
  }
  delay(2000);  // it measures no more often than this
}
