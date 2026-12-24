/* PB5 (D13) changes every 100 ms, counted by a 1 ms timer interrupt, and says so. */
#include <avr/interrupt.h>
#include <avr/io.h>

static volatile uint16_t ms;

ISR(TIMER1_COMPA_vect) { ms++; }

static void say(char c) {
    while (!(UCSR0A & _BV(UDRE0))) {}
    UDR0 = c;
}

int main(void) {
    uint8_t n = 0;
    DDRB = _BV(PB5);
    UBRR0L = 103; /* 9600 baud at 16 MHz */
    UCSR0B = _BV(TXEN0);
    OCR1A = 1999; /* before the clock: at 0 it would match at once */
    TCCR1B = _BV(WGM12) | _BV(CS11);
    TIMSK1 = _BV(OCIE1A);
    sei();
    for (uint16_t next = 100;; next += 100) {
        uint16_t now;
        do {
            cli();
            now = ms;
            sei();
        } while (now < next);
        PINB = _BV(PB5);
        say('0' + n);
        n = (n + 1) % 10;
    }
}
