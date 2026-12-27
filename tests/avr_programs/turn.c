/* A rotary encoder: CLK on D2, DT on D3 and its button on D4, which has the chip's own pull-up.
 * Each time CLK falls the count goes up or down and is sent; the button sends "push". */
#include <avr/io.h>
#include <stdlib.h>
#include <util/delay.h>

static void say(const char *text) {
    for (;; text++) {
        while (!(UCSR0A & _BV(UDRE0))) {}
        UDR0 = *text ? *text : '\n';
        if (!*text) return;
    }
}

int main(void) {
    char text[7];
    int count = 0;
    UBRR0 = 0;
    UCSR0B = _BV(TXEN0);
    PORTD = _BV(PD4);
    _delay_ms(1);
    unsigned char was = PIND;
    for (;;) {
        unsigned char now = PIND;
        if (was & ~now & _BV(PD2)) say(itoa(now & _BV(PD3) ? ++count : --count, text, 10));
        if (was & ~now & _BV(PD4)) say("push");
        was = now;
        _delay_us(200);
    }
}
