/* What a sketch does with an ultrasonic distance sensor, TRIG on D9 and ECHO on D10: asks,
 * times the answer and sends the microseconds, ten times a second. */
#include <avr/io.h>
#include <stdlib.h>
#include <util/delay.h>

static void say(const char *text) {
    for (; *text; text++) {
        while (!(UCSR0A & _BV(UDRE0))) {}
        UDR0 = *text;
    }
}

int main(void) {
    char text[8];
    DDRB = _BV(PB1);
    UBRR0L = 8; /* 115200 baud */
    UCSR0B = _BV(TXEN0);
    TCCR1B = _BV(CS11); /* half a microsecond a tick */
    for (;;) {
        PORTB |= _BV(PB1);
        _delay_us(10);
        PORTB &= ~_BV(PB1);
        while (!(PINB & _BV(PB2))) {}
        TCNT1 = 0;
        while (PINB & _BV(PB2)) {}
        say(utoa(TCNT1 / 2, text, 10));
        say("\n");
        _delay_ms(100);
    }
}
