/* An infrared receiver on D2: the command of every NEC code it hears, in hex on the serial port,
 * and a + for each time it is told that the key is still down. */
#include <avr/io.h>
#include <stdlib.h>

/* How long D2 stays as it is, in ticks of 4 us, or some 20 ms. */
static unsigned int lasts(unsigned char high) {
    TCNT1 = 0;
    while (!(PIND & _BV(2)) == !high)
        if (TCNT1 > 5000) break;
    return TCNT1;
}

static void put(char c) {
    while (!(UCSR0A & _BV(UDRE0))) {}
    UDR0 = c;
}

int main(void) {
    UBRR0 = 0;
    UCSR0B = _BV(TXEN0);
    TCCR1B = 3;
    for (;;) {
        while (PIND & _BV(2)) {}
        unsigned int mark = lasts(0), space = lasts(1);
        if (mark < 2000 || mark > 2500) continue;
        if (space < 700) {
            put('+');
            continue;
        }
        unsigned long code = 0;
        for (unsigned char k = 0; k < 32; k++) {
            lasts(0);
            code = code >> 1 | (lasts(1) > 280 ? 0x80000000UL : 0);
        }
        char text[4];
        utoa((unsigned char)(code >> 16), text, 16);
        for (char *at = text; *at; at++) put(*at);
        put((unsigned char)(code >> 24) == (unsigned char)~(code >> 16) ? '\n' : '?');
        lasts(0);
    }
}
