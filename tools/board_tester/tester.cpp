/* Every part a board has, tried in turn: the smoke test with the board in a table instead of in
 * its code, so that it is built once. perfboard_studio.boardtester writes the table over this one.
 * A table that begins with a JOB does what its circuit is for instead (perfboard_studio.jobs). */

const uint8_t TABLE[1024] PROGMEM = "PSTESTER";

struct Entry {
    byte kind, count, pins[16];
    bool low;
    const __FlashStringHelper *name;
};

/* A kind, how many pins and which, whether it is on while its pin is low, and its name. */
const uint8_t *readEntry(const uint8_t *at, Entry &one) {
    one.kind = pgm_read_byte(at++);
    if (one.kind == 0) return at;
    one.count = pgm_read_byte(at++);
    for (byte i = 0; i < one.count; i++) one.pins[i] = pgm_read_byte(at++);
    one.low = pgm_read_byte(at++);
    one.name = reinterpret_cast<const __FlashStringHelper *>(at);
    while (pgm_read_byte(at++)) {}
    return at;
}

int was[24], turned[24];

void say(const Entry &one, const __FlashStringHelper *what) {
    Serial.print(one.name);
    Serial.println(what);
}

void hold(const Entry &one, int on, int off) {
    digitalWrite(one.pins[0], !one.low);
    delay(on);
    digitalWrite(one.pins[0], one.low);
    delay(off);
}

void setup() {
    Serial.begin();
    bool wires = false, slow = false;
    Entry one;
    for (const uint8_t *at = TABLE + 8; at = readEntry(at, one), one.kind;) {
        switch (one.kind) {
        case LED: case RELAY: case BUZZER: case MOTOR: case SERVO: case RELAY_MODULE: case MAX7219: case SHIFT:
        case STRIP: case LETTERS:
            for (byte i = 0; i < one.count; i++) {
                digitalWrite(one.pins[i], one.low);
                pinMode(one.pins[i], OUTPUT);
            }
            break;
        case TM1637:
            for (byte i = 0; i < 2; i++) {
                digitalWrite(one.pins[i], HIGH);
                pinMode(one.pins[i], OUTPUT);
            }
            break;
        case TFT: case NOKIA:
            for (byte i = 0; i < 5; i++) {
                digitalWrite(one.pins[i], i == 2 || i == 4); /* its select and its reset */
                pinMode(one.pins[i], OUTPUT);
            }
            break;
        case BRIDGE: case STEPPER: case COILS:
            for (byte i = 0; i < one.count; i++) {
                digitalWrite(one.pins[i], one.kind == BRIDGE && i > 3); /* what wakes it, after its inputs */
                pinMode(one.pins[i], OUTPUT);
            }
            break;
        case RADIO:
            for (byte i = 3; i < 5; i++) {
                digitalWrite(one.pins[i], i == 3);
                pinMode(one.pins[i], OUTPUT);
            }
            break;
        case SD: case CHANNELS:
            digitalWrite(one.pins[3], HIGH);
            pinMode(one.pins[3], OUTPUT);
            break;
        case PLAYER:
            digitalWrite(one.pins[0], HIGH);
            pinMode(one.pins[0], OUTPUT);
            break;
        case AIR:
            digitalWrite(one.pins[0], HIGH);
            pinMode(one.pins[0], OUTPUT);
            pinMode(one.pins[1], INPUT_PULLUP);
            break;
        case SCALE:
            pinMode(one.pins[0], INPUT_PULLUP);
            pinMode(one.pins[1], OUTPUT);
            break;
        case RFID:
            for (byte i = 3; i < 5; i++) {
                digitalWrite(one.pins[i], HIGH);
                pinMode(one.pins[i], OUTPUT);
            }
            break;
        case DISTANCE:
            pinMode(one.pins[0], OUTPUT);
            break;
        case DHT11: case DHT22:
            slow = true; /* and pulled up, like these */
        case BUTTON: case CONTACT: case ENCODER: case KEYPAD: case DS18B20: case GPS:
            for (byte i = 0; i < one.count; i++) pinMode(one.pins[i], INPUT_PULLUP);
            break;
        case I2C: case LCD: case OLED:
            wires = true;
            break;
        case JOB:;
        }
    }
    for (byte i = 0; i < 24; i++) was[i] = -1;
    if (wires) Wire.begin();
    if (slow) delay(2000);
}

void sayDht(const Entry &one) {
    byte data[5];
    if (!readDht(one.pins[0], data)) return say(one, F(": no answer"));
    Serial.print(one.name);
    Serial.print(F(": "));
    if (one.kind == DHT11) Serial.print(int(data[2]));
    else Serial.print(((data[2] & 127) << 8 | data[3]) / (data[2] & 128 ? -10.0 : 10.0));
    Serial.print(F(" C, "));
    if (one.kind == DHT11) Serial.print(int(data[0]));
    else Serial.print((data[0] << 8 | data[1]) / 10.0);
    Serial.println(F(" %"));
}

void tryPart(const Entry &one) {
    const byte *pins = one.pins;
    switch (one.kind) {
    case LED: say(one, F(": on")); return hold(one, 350, 150);
    case RELAY: say(one, F(": clicks")); return hold(one, 800, 400);
    case MOTOR: say(one, F(": runs")); return hold(one, 1000, 500);
    case RELAY_MODULE: say(one, F(": clicks")); return hold(one, 800, 800);
    case BUZZER: say(one, F(": beeps")); return beep(pins[0], !one.low);
    case SERVO:
        say(one, F(": turns"));
        turnServo(pins[0], 1000);
        turnServo(pins[0], 2000);
        return turnServo(pins[0], 1500);
    case DHT11: case DHT22: return sayDht(one);
    case DS18B20: {
        float celsius;
        if (!readDs18b20(pins[0], celsius)) return say(one, F(": no answer"));
        Serial.print(one.name);
        Serial.print(F(": "));
        Serial.print(celsius);
        return Serial.println(F(" C"));
    }
    case DISTANCE: {
        float cm = distanceCm(pins[0], pins[1]);
        if (!(cm > 0)) return say(one, F(": no echo"));
        Serial.print(one.name);
        Serial.print(F(": "));
        Serial.print(cm);
        return Serial.println(F(" cm"));
    }
    case ANALOG:
        Serial.print(one.name);
        Serial.print(F(": "));
        return Serial.println(analogRead(pins[0]));
    case I2C: {
        byte at = 0;
        for (byte i = 0; i < one.count && !at; i += 2) at = findI2c(pins[i], pins[i + 1]);
        return sayI2c(one.name, at);
    }
    case LCD: return sayI2c(one.name, tryLcd("Hello!"));
    case OLED: return sayI2c(one.name, tryOled());
    case TM1637: say(one, F(": counts")); return showNumber(pins[0], pins[1], millis() / 1000 % 10000);
    case MAX7219: say(one, F(": every other dot")); return tryMatrix(pins[0], pins[1], pins[2]);
    case TFT: say(one, F(": three stripes of colour")); return tryTft(pins[0], pins[1], pins[2], pins[3], pins[4]);
    case BRIDGE:
        say(one, F(": turns"));
        for (byte i = 0; i < one.count && i < 4; i += 2) turnMotor(pins[i], pins[i + 1]);
        return;
    case STEPPER: say(one, F(": turns")); return stepMotor(pins[0], pins[1]);
    case COILS: say(one, F(": turns")); return turnCoils(pins[0], pins[1], pins[2], pins[3]);
    case RADIO: return say(one, findRadio(pins[3]) ? F(": answers") : F(": no answer"));
    case SD: return say(one, readSd(pins[3]) ? F(": reads its card") : F(": no card answers"));
    case SHIFT: say(one, F(": one output after another")); return tryOutputs(pins[0], pins[1], pins[2]);
    case STRIP: say(one, F(": runs through its colours")); return tryStrip(pins[0]);
    case LETTERS: {
        int wires[6];
        for (byte i = 0; i < 6; i++) wires[i] = pins[i];
        say(one, F(": writes Hello!"));
        return tryLetters(wires, "Hello!");
    }
    case CHANNELS:
        Serial.print(one.name);
        Serial.print(':');
        for (byte channel = 0; channel < 8; channel++) {
            Serial.print(' ');
            Serial.print(readChannel(pins[3], channel));
        }
        return Serial.println(F(""));
    case PLAYER: return say(one, tryPlayer(pins[0], pins[1]) ? F(": plays") : F(": no answer"));
    case GPS: {
        byte heard = hearGps(pins[0]);
        return say(one, heard == 2 ? F(": knows its place") : heard ? F(": looks for satellites") : F(": no answer"));
    }
    case AIR: say(one, F(": says hello")); return sayThrough(pins[0], "Hello!\r\n");
    case SCALE: {
        long weighs;
        if (!readScale(pins[0], pins[1], weighs)) return say(one, F(": no answer"));
        Serial.print(one.name);
        Serial.print(F(": "));
        return Serial.println(weighs);
    }
    case RFID: return say(one, wakeCardReader(pins[3], pins[4]) ? F(": answers") : F(": no answer"));
    case NOKIA: say(one, F(": squares")); return tryNokia(pins[0], pins[1], pins[2], pins[3], pins[4]);
    }
}

void watchPart(const Entry &one) {
    const byte *pins = one.pins;
    switch (one.kind) {
    case BUTTON: case CONTACT: case DIGITAL: return watch(pins[0], was[pins[0]], one.name);
    case ENCODER: return watchTurns(pins[0], pins[1], was[pins[0]], turned[pins[0]], one.name);
    case KEYPAD: {
        int rows[4], columns[4];
        for (byte i = 0; i < 4; i++) rows[i] = pins[i], columns[i] = pins[i + 4];
        return watchKeys(rows, columns);
    }
    case RFID: return watchCards(pins[3], one.name);
    case REMOTE:
        if (digitalRead(pins[0]) == LOW) {
            say(one, F(": hears a remote"));
            delay(200);
        }
    }
}

/* Which way of which job, and its pins and levels as its function takes them. A row of LEDs has
 * the level first and then a button, or 255 for none, as it can be of any length. */
void doJob(const byte *with, byte count) {
    const byte *a = with + 1;
    switch (with[0]) {
    case TRAFFIC_LIGHT: return trafficLight(a[0], a[1], a[2], count > 4 ? a[3] : -1);
    case KEYPAD_LOCK: {
        int rows[4], columns[4];
        for (byte i = 0; i < 4; i++) rows[i] = a[i], columns[i] = a[i + 4];
        return keypadLock(rows, columns, a[8], a[9]);
    }
    case CARD_GATE: return cardGate(a[0], a[1], a[2]);
    case PLANT_WATERING: return waterPlant(a[0], a[1], a[2], 1023);
    case MOTION_LAMP: return motionLamp(a[0], a[1], a[2]);
    case DISTANCE_ALARM: distanceAlarm(a[0], a[1], a[2], a[3]); return;
    case PARKING_AID: return parkingAid(a[0], a[1], a[2], a[3], a[4], a[5], a[6]);
    case THERMOMETER_OLED: return showAirOnOled(a[0], a[1]);
    case THERMOMETER_LCD: return showAirOnLcd(a[0], a[1]);
    case KNOB_SERVO: return knobServo(a[0], a[1], 1023);
    case BUTTON_SWITCH: return buttonSwitch(a[0], a[1], a[2], a[3], a[4]);
    case RUNNING_LIGHT: {
        int leds[12];
        byte lit = count - 3;
        for (byte i = 0; i < lit; i++) leds[i] = a[i + 2];
        return runningLight(leds, lit, a[0], a[1] == 255 ? -1 : a[1]);
    }
    case SHIFT_LIGHTS: return shiftLights(a[0], a[1], a[2], count > 4 ? a[3] : -1);
    case CLOCK: return showClock(count > 1 ? a[0] : -1);
    case THERMOSTAT: return thermostat(a[0], a[1], a[2], a[3], a[4], 1023);
    case REACTION_GAME: return reactionGame(a[0], a[1], a[2]);
    case REMOTE_LAMP: return remoteLamp(a[0], a[1], a[2]);
    case DARK_LAMP: return darkLamp(a[0], a[1], a[2], a[3], 1023);
    case RAINBOW_STRIP: return rainbow(a[0], count > 2 ? a[1] : -1);
    case ROBOT_DRIVE: return driveRobot(a[0], a[1], a[2], a[3]);
    case ROBOT_AVOID: return avoidingRobot(a[0], a[1], a[2], a[3], a[4], a[5]);
    case STEPPER_TURN: return turnStepper(a[0], a[1]);
    case MUSIC_PLAYER: return playMusic(a[0], a[1], count > 3 ? a[2] : -1);
    case KNOB_DIMMER: return knobDimmer(a[0], a[1], a[2], 1023);
    case POWER_METER: return powerMeter();
    case DOOR_ALARM: return doorAlarm(a[0], a[1], a[2]);
    case TANK_FILLER: return fillTank(a[0], a[1], a[2]);
    case DOORBELL: return doorbell(a[0], a[1], a[2]);
    case DICE: return rollDice(a[0]);
    case PULSE_METER: return pulseMeter();
    case DOOR_OPENER: return doorOpener(a[0], a[1], a[2]);
    case STOPWATCH: return stopwatch(a[0], a[1], a[2], count > 4 ? a[3] : -1);
    }
}

void loop() {
    Entry one;
    bool watched = false;
    readEntry(TABLE + 8, one);
    if (one.kind == JOB) return doJob(one.pins, one.count);
    for (const uint8_t *at = TABLE + 8; at = readEntry(at, one), one.kind;) {
        tryPart(one);
        watched |= one.kind >= FIRST_WATCHED;
    }
    if (!watched) return delay(2000);
    /* A millisecond between two looks: no hand is faster, and a simulated wait costs nothing. */
    for (unsigned long began = millis(); millis() - began < 3000; delay(1))
        for (const uint8_t *at = TABLE + 8; at = readEntry(at, one), one.kind;) watchPart(one);
}
