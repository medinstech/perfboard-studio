/* "12.34" on the digits of a MAX7219: DIN on D12, CLK on D11, LOAD on D10. It has the chip make
 * the figures itself (code B), four digits of them, half as bright as they go. */
#include <avr/io.h>

#define LOAD _BV(PB2)
#define CLK _BV(PB3)
#define DIN _BV(PB4)

static void tell(uint8_t where, uint8_t what) {
    uint16_t word = (uint16_t)where << 8 | what;
    uint8_t k;
    PORTB &= ~LOAD;
    for (k = 0; k < 16; k++, word <<= 1) {
        PORTB &= ~CLK;
        if (word & 0x8000) PORTB |= DIN;
        else PORTB &= ~DIN;
        PORTB |= CLK;
    }
    PORTB &= ~CLK;
    PORTB |= LOAD;
}

int main(void) {
    static const uint8_t said[4] = {1, 2 | 0x80, 3, 4};
    uint8_t k;
    DDRB = LOAD | CLK | DIN;
    tell(15, 0);
    tell(9, 0x0F);
    tell(10, 7);
    tell(11, 3);
    for (k = 0; k < 4; k++) tell(k + 1, said[k]);
    tell(12, 1);
    for (;;) {}
}
