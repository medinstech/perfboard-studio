/* As much of the Arduino language as the sketches in examples/ use, for an ATmega328P at 16 MHz.
 *
 * A sketch built in the Arduino IDE has the Arduino core in it, which is LGPL-2.1. Built with
 * this instead, the .hex beside an example is this project's own code, and the .ino still opens
 * in the IDE as it is. See examples/README.md for the command. */
#pragma once
#include <avr/io.h>
#include <util/delay.h>

#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1

typedef uint8_t byte;

static volatile uint8_t *_port(uint8_t pin) { return pin < 8 ? &PORTD : pin < 14 ? &PORTB : &PORTC; }
static uint8_t _bit(uint8_t pin) { return 1 << (pin < 8 ? pin : pin < 14 ? pin - 8 : pin - 14); }

/* DDRx is one below PORTx, and PINx one below that. */
static void pinMode(uint8_t pin, uint8_t way) {
    if (way == OUTPUT) *(_port(pin) - 1) |= _bit(pin);
    else *(_port(pin) - 1) &= ~_bit(pin);
}

static void digitalWrite(uint8_t pin, uint8_t level) {
    if (level) *_port(pin) |= _bit(pin);
    else *_port(pin) &= ~_bit(pin);
}

static uint8_t digitalRead(uint8_t pin) { return (*(_port(pin) - 2) & _bit(pin)) != 0; }

static void delay(unsigned long ms) {
    while (ms--) _delay_ms(1);
}

static void delayMicroseconds(unsigned int us) {
    while (us--) _delay_us(1);
}

/* How long a pin stays at a level, in microseconds, or 0 when that has not begun and ended
 * within limit. Half a microsecond a tick, and it goes round after 32 ms: limit is under that. */
static unsigned long pulseIn(uint8_t pin, uint8_t level, unsigned long limit) {
    TCCR1A = 0;
    TCCR1B = _BV(CS11);
    TCNT1 = 0;
    while (digitalRead(pin) != level)
        if (TCNT1 / 2 >= limit) return 0;
    TCNT1 = 0;
    while (digitalRead(pin) == level)
        if (TCNT1 / 2 >= limit) return 0;
    return TCNT1 / 2;
}

void setup();
void loop();

int main() {
    setup();
    for (;;) loop();
}
