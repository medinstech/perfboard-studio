/* A DFPlayer Mini on an ATmega328P: its TX on PB2 and its RX on PB3, 9600 baud worked out in
 * software as SoftwareSerial does, since the chip's own port is for the computer. It waits for the
 * player to say that it is ready, asks for volume 20 and for track 3, both to be confirmed, and
 * then says on the serial port every message that comes: its command and its parameter in hex. When
 * a track is over it plays track 4, once. */
#include <avr/io.h>
#include <util/delay.h>

#define BIT 104.17

static void say(char c) { while (!(UCSR0A & _BV(UDRE0))) {} UDR0 = c; }
static void hex(uint8_t b) {
    say("0123456789ABCDEF"[b >> 4]);
    say("0123456789ABCDEF"[b & 15]);
}

static void put(uint8_t b) {
    PORTB &= ~_BV(PB3);
    _delay_us(BIT);
    for (uint8_t k = 0; k < 8; k++) {
        if (b >> k & 1) PORTB |= _BV(PB3); else PORTB &= ~_BV(PB3);
        _delay_us(BIT);
    }
    PORTB |= _BV(PB3);
    _delay_us(BIT);
}

static uint8_t get(void) {
    uint8_t b = 0;
    while (PINB & _BV(PB2)) {}
    _delay_us(1.5 * BIT);
    for (uint8_t k = 0; k < 8; k++) {
        if (PINB & _BV(PB2)) b |= 1 << k;
        _delay_us(BIT);
    }
    return b;
}

static void tell(uint8_t command, uint8_t parameter) {
    uint8_t m[10] = {0x7E, 0xFF, 6, command, 1, 0, parameter};
    uint16_t sum = 0;
    for (uint8_t k = 1; k < 7; k++) sum -= m[k];
    m[7] = sum >> 8;
    m[8] = sum;
    m[9] = 0xEF;
    for (uint8_t k = 0; k < 10; k++) put(m[k]);
}

static uint8_t hear(void) {
    uint8_t m[10];
    do m[0] = get(); while (m[0] != 0x7E);
    for (uint8_t k = 1; k < 10; k++) m[k] = get();
    hex(m[3]);
    hex(m[6]);
    say('\n');
    return m[3];
}

int main(void) {
    uint8_t again = 1;
    UBRR0 = 103;
    UCSR0B = _BV(TXEN0);
    PORTB = _BV(PB3) | _BV(PB2);
    DDRB = _BV(PB3);
    hear();
    tell(0x06, 20);
    hear();
    tell(0x03, 3);
    for (;;) if (hear() == 0x3D && again) { again = 0; tell(0x03, 4); }
}
