/* What a program does with the boards beside its chip.
 *
 * D2 pulses 10 steps of a stepper driver, 1 ms apart, with D3 its direction: 8 one way and 2 back.
 * Then for ever: a reading of an HX711, SCK on D4 and DAT on D5, by its data sheet: wait for DAT
 * to go low, 24 pulses and a 25th. Each is sent at 115200 baud as three bytes, the highest first. */
#include <avr/io.h>
#include <util/delay.h>

static void say(uint8_t value) {
    while (!(UCSR0A & _BV(UDRE0))) {}
    UDR0 = value;
}

int main(void) {
    UCSR0A = _BV(U2X0);
    UBRR0L = 16;
    UCSR0B = _BV(TXEN0);
    DDRD = _BV(PD2) | _BV(PD3) | _BV(PD4);
    PORTD |= _BV(PD3);
    _delay_ms(2);
    for (uint8_t k = 0; k < 10; k++) {
        if (k == 8) PORTD &= ~_BV(PD3);
        _delay_us(500);
        PORTD |= _BV(PD2);
        _delay_us(500);
        PORTD &= ~_BV(PD2);
    }
    for (;;) {
        uint32_t reading = 0;
        while (PIND & _BV(PD5)) {}
        for (uint8_t k = 0; k < 25; k++) {
            PORTD |= _BV(PD4);
            _delay_us(1);
            if (k < 24) reading = reading << 1 | !!(PIND & _BV(PD5));
            PORTD &= ~_BV(PD4);
            _delay_us(1);
        }
        say(reading >> 16);
        say(reading >> 8);
        say(reading);
    }
}
