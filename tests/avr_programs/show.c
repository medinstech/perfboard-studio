/* Four seven-segment digits with common cathodes, lit in turn for two milliseconds each: a to
 * g and the point on D2 to D9, the digits on D10 to D13. They say 12.34. */
#include <avr/io.h>
#include <util/delay.h>

static const unsigned char said[4] = {0x06, 0x5B | 0x80, 0x4F, 0x66};

int main(void) {
    DDRD = 0xFC;
    DDRB = 0x3F;
    for (;;) {
        for (unsigned char k = 0; k < 4; k++) {
            unsigned char lit = said[k];
            PORTB = 0x3C;
            PORTD = lit << 2;
            PORTB = (0x3C & ~(4 << k)) | (lit >> 6);
            _delay_ms(2);
        }
    }
}
