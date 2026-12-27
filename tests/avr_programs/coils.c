/* A 28BYJ-48 on its ULN2003 board, IN1 to IN4 on PB0 to PB3 (D8 to D11), the way Arduino's Stepper
 * library drives four pins: two coils at a time, the pins written one after another. 128 steps one
 * way, which is 22.5 degrees, a rest, and 64 back. PD2 at ground gives the pins in the order IN1,
 * IN2, IN3, IN4, which that library cannot turn this motor with; PD3 at ground steps every 0.8 ms
 * where the motor needs 2. */
#include <avr/io.h>
#include <util/delay.h>

static const unsigned char steps[4] = {0x5, 0x6, 0xA, 0x9};
static const unsigned char right[4] = {0, 2, 1, 3};

static void put(unsigned char step) {
    for (unsigned char k = 0; k < 4; k++) {
        unsigned char pin = PIND & _BV(PD2) ? right[k] : k;
        if (steps[step & 3] >> k & 1) PORTB |= _BV(pin); else PORTB &= ~_BV(pin);
        _delay_us(4);
    }
    if (PIND & _BV(PD3)) _delay_us(2500); else _delay_us(800);
}

int main(void) {
    unsigned char at = 0;
    DDRB = 0x0F;
    PORTD = _BV(PD2) | _BV(PD3);
    _delay_ms(1);
    put(at);
    for (unsigned char k = 0; k < 128; k++) put(++at);
    PORTB = 0;
    _delay_ms(20);
    put(at);
    for (unsigned char k = 0; k < 64; k++) put(--at);
    PORTB = 0;
    for (;;) {}
}
