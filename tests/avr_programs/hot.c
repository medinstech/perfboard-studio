/* What a program does with a MAX6675: CS on D10, SCK on D13 and SO on D12, clocked by hand in the
 * order the usual libraries do: the clock goes down, the line is read, the clock goes up and is
 * left there, so that it is low before the first look and high before every other. At 115200 baud, 8N1, a line for each look:
 *   T, then the sixteen bits in hexadecimal.
 * It looks four times a quarter of a second apart, and then every 50 ms, which is too often. */
#include <avr/io.h>
#include <util/delay.h>

static void put(char c) {
    while (!(UCSR0A & _BV(UDRE0))) {}
    UDR0 = c;
}

int main(void) {
    UCSR0A = _BV(U2X0);
    UBRR0L = 16;
    UCSR0B = _BV(TXEN0);
    PORTB = _BV(PB2);
    DDRB = _BV(PB2) | _BV(PB5);
    for (uint8_t looks = 0;; looks += looks < 4) {
        uint16_t bits = 0;
        if (looks < 4) _delay_ms(250);
        else _delay_ms(50);
        PORTB &= ~_BV(PB2);
        _delay_us(10);
        for (uint8_t k = 0; k < 16; k++) {
            PORTB &= ~_BV(PB5);
            _delay_us(5);
            bits = bits << 1 | !!(PINB & _BV(PB4));
            PORTB |= _BV(PB5);
            _delay_us(5);
        }
        PORTB |= _BV(PB2);
        put('T');
        for (uint8_t k = 4; k--;) put("0123456789ABCDEF"[bits >> (4 * k) & 15]);
        put('\n');
    }
}
