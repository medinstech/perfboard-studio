/* A picture on an SPI display: clock on D13, data on D11, CS on D10, D/C on D8, RST on D9.
 *
 * With D2 left high it is an ST7735: a red block of 12 x 6 dots whose corner is at (10, 20), on
 * its side when D3 is low. With D2 low it is a PCD8544: a column of all eight dots at 0, 1 and 2
 * of the third row of text, clocked out by hand where D4 is low and by the SPI port where not. */
#include <avr/io.h>
#include <util/delay.h>

#define DC _BV(PB0)
#define RST _BV(PB1)
#define CS _BV(PB2)
#define DATA _BV(PB3)
#define CLOCK _BV(PB5)

static uint8_t by_hand;

static void byte(uint8_t value) {
    if (!by_hand) {
        SPDR = value;
        while (!(SPSR & _BV(SPIF))) {}
        return;
    }
    for (uint8_t k = 0; k < 8; k++, value <<= 1) {
        PORTB &= ~CLOCK;
        if (value & 0x80) PORTB |= DATA; else PORTB &= ~DATA;
        PORTB |= CLOCK;
    }
    PORTB &= ~CLOCK;
}

static void told(uint8_t command, uint8_t count, const uint8_t *with) {
    PORTB &= ~(CS | DC);
    byte(command);
    PORTB |= DC;
    while (count--) byte(*with++);
    PORTB |= CS;
}

static void window(uint8_t command, uint8_t from, uint8_t to) {
    uint8_t span[4] = {0, from, 0, to};
    told(command, 4, span);
}

int main(void) {
    PORTD = _BV(PD2) | _BV(PD3) | _BV(PD4);
    DDRB = DC | RST | CS | DATA | CLOCK;
    PORTB = CS | RST;
    _delay_us(50);
    by_hand = !(PIND & _BV(PD4));
    if (!by_hand) {
        SPCR = _BV(SPE) | _BV(MSTR);
        SPSR = _BV(SPI2X);
    }
    PORTB &= ~RST;
    _delay_us(20);
    PORTB |= RST;
    if (PIND & _BV(PD2)) {
        uint8_t way = PIND & _BV(PD3) ? 0xC0 : 0xA0, sixteen = 0x05;
        told(0x11, 0, 0);
        told(0x3A, 1, &sixteen);
        told(0x36, 1, &way);
        told(0x29, 0, 0);
        window(0x2A, 10, 21);
        window(0x2B, 20, 25);
        PORTB &= ~(CS | DC);
        byte(0x2C);
        PORTB |= DC;
        for (uint8_t k = 0; k < 12 * 6; k++) { byte(0xF8); byte(0x00); }
        PORTB |= CS;
    } else {
        static const uint8_t begin[] = {0x21, 0xB8, 0x14, 0x20, 0x0C, 0x42, 0x80};
        static const uint8_t bar[] = {0xFF, 0xFF, 0xFF};
        for (uint8_t k = 0; k < sizeof begin; k++) told(begin[k], 0, 0);
        PORTB &= ~CS;
        for (uint8_t k = 0; k < sizeof bar; k++) byte(bar[k]);
        PORTB |= CS;
    }
    for (;;) {}
}
