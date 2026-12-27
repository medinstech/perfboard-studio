/* Eight WS2812B on D6, each bit timed by its instructions: red, green, blue, white, a dim red
 * and three dark ones, sent twice as a strip is refreshed. */
#include <avr/interrupt.h>
#include <avr/io.h>
#include <util/delay.h>

static void send(unsigned char value) {
    for (unsigned char k = 0; k < 8; k++, value <<= 1) {
        if (value & 0x80) {
            PORTD |= _BV(PD6);
            __builtin_avr_delay_cycles(8); /* 0.8 us with choosing it */
            PORTD &= ~_BV(PD6);
        } else {
            PORTD |= _BV(PD6);
            __builtin_avr_delay_cycles(1); /* 0.4 us with choosing it */
            PORTD &= ~_BV(PD6);
            __builtin_avr_delay_cycles(6);
        }
    }
}

int main(void) {
    static const unsigned char colours[8][3] = {
        {0, 255, 0}, {255, 0, 0}, {0, 0, 255}, {255, 255, 255}, {0, 20, 0},
    };
    DDRD = _BV(PD6);
    _delay_ms(2);
    for (unsigned char times = 0; times < 2; times++) {
        for (unsigned char k = 0; k < 8; k++)
            for (unsigned char c = 0; c < 3; c++) send(colours[k][c]);
        _delay_us(300);
    }
    for (;;) {}
}
