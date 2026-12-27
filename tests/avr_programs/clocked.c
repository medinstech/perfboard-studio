/* "12:34" on a TM1637 (CLK on D2, DIO on D3) and an arrow on a MAX7219's 8 x 8 dots (DIN on D12,
 * CLK on D11, CS on D10), each told once. "ack" on the serial port says that the TM1637 held DIO
 * down after every byte. */
#include <avr/io.h>
#include <util/delay.h>

#define CLK _BV(PD2)
#define DIO _BV(PD3)

static unsigned char heard = 1;

/* The TM1637's wires are only ever pulled down or let go of. */
static void down(unsigned char pin) { DDRD |= pin; _delay_us(20); }
static void up(unsigned char pin) { DDRD &= ~pin; _delay_us(20); }
static void start(void) { down(DIO); }
static void stop(void) { down(CLK); down(DIO); up(CLK); up(DIO); }

static void tell(unsigned char value) {
    for (unsigned char k = 0; k < 8; k++, value >>= 1) {
        down(CLK);
        if (value & 1) up(DIO);
        else down(DIO);
        up(CLK);
    }
    down(CLK);
    up(DIO);
    up(CLK);
    if (PIND & DIO) heard = 0;
}

static void put(unsigned char where, unsigned char what) {
    unsigned int both = where << 8 | what;
    PORTB &= ~_BV(PB2);
    for (unsigned char k = 0; k < 16; k++, both <<= 1) {
        if (both & 0x8000) PORTB |= _BV(PB4);
        else PORTB &= ~_BV(PB4);
        PORTB |= _BV(PB3);
        PORTB &= ~_BV(PB3);
    }
    PORTB |= _BV(PB2);
}

int main(void) {
    static const unsigned char digits[4] = {0x06, 0x5B | 0x80, 0x4F, 0x66};
    static const unsigned char arrow[8] = {0x10, 0x18, 0xFC, 0xFE, 0xFC, 0x18, 0x10, 0x00};
    UBRR0 = 0;
    UCSR0B = _BV(TXEN0);
    DDRB = _BV(PB2) | _BV(PB3) | _BV(PB4);
    PORTB = _BV(PB2);
    _delay_ms(5);
    start(); tell(0x40); stop();
    start(); tell(0xC0);
    for (unsigned char k = 0; k < 4; k++) tell(digits[k]);
    stop();
    start(); tell(0x8F); stop();
    put(0x0F, 0); put(0x09, 0); put(0x0B, 7); put(0x0A, 15);
    for (unsigned char k = 0; k < 8; k++) put(k + 1, arrow[k]);
    put(0x0C, 1);
    for (const char *at = heard ? "ack\n" : "no\n"; *at; at++) {
        while (!(UCSR0A & _BV(UDRE0))) {}
        UDR0 = *at;
    }
    for (;;) {}
}
