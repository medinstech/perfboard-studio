/* "PERF" on four matrices of 8 x 8 dots, each with a MAX7219 behind the one before it (DIN on D11,
 * CLK on D13, CS on D10): what the last one is to show goes out first. It stands for 200 ms, and
 * is then moved a dot to the left every 40 ms, round and round. */
#include <avr/io.h>
#include <util/delay.h>

static unsigned char shown[8][4] = {
    {0xFC, 0xFE, 0xFC, 0xFE}, {0xC6, 0xC0, 0xC6, 0xC0}, {0xC6, 0xC0, 0xC6, 0xC0}, {0xFC, 0xF8, 0xFC, 0xF8},
    {0xC0, 0xC0, 0xD8, 0xC0}, {0xC0, 0xC0, 0xCC, 0xC0}, {0xC0, 0xFE, 0xC6, 0xC0}, {0, 0, 0, 0},
};

static void out(unsigned char value) {
    SPDR = value;
    while (!(SPSR & _BV(SPIF))) {}
}

static void all(unsigned char where, unsigned char what) {
    PORTB &= ~_BV(PB2);
    for (unsigned char k = 0; k < 4; k++) { out(where); out(what); }
    PORTB |= _BV(PB2);
}

static void show(void) {
    for (unsigned char row = 0; row < 8; row++) {
        PORTB &= ~_BV(PB2);
        for (unsigned char k = 0; k < 4; k++) { out(row + 1); out(shown[row][k]); }
        PORTB |= _BV(PB2);
    }
}

int main(void) {
    DDRB = _BV(PB2) | _BV(PB3) | _BV(PB5);
    PORTB = _BV(PB2);
    SPCR = _BV(SPE) | _BV(MSTR);
    _delay_ms(5);
    all(0x0F, 0); all(0x09, 0); all(0x0B, 7); all(0x0A, 3);
    show();
    all(0x0C, 1);
    _delay_ms(200);
    for (;;) {
        for (unsigned char row = 0; row < 8; row++) {
            unsigned char over = shown[row][0] >> 7;
            for (signed char k = 3; k >= 0; k--) {
                unsigned char next = shown[row][k] >> 7;
                shown[row][k] = shown[row][k] << 1 | over;
                over = next;
            }
        }
        show();
        _delay_ms(40);
    }
}
