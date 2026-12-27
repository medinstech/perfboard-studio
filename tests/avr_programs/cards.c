/* An RC522 on an ATmega328P's SPI port, its select on PB2 and its reset on PB1: the steps of NXP's
 * MFRC522 datasheet that every library takes. It looks for a card for ever. For each it finds it
 * says its number on the serial port at 9600 baud, opens sector 1 with the factory's key, says how
 * often it has seen this card out of block 4, writes one more there, and sends the card to sleep:
 * "73A15C0E 0". Where a step fails it says "?" and which. At the start it says "v" and the
 * reader's version. */
#include <avr/io.h>
#include <util/delay.h>

static void say(char c) { while (!(UCSR0A & _BV(UDRE0))) {} UDR0 = c; }
static void hex(uint8_t b) {
    say("0123456789ABCDEF"[b >> 4]);
    say("0123456789ABCDEF"[b & 15]);
}

static uint8_t spi(uint8_t b) {
    SPDR = b;
    while (!(SPSR & _BV(SPIF))) {}
    return SPDR;
}
static void put(uint8_t reg, uint8_t value) {
    PORTB &= ~_BV(PB2);
    spi(reg << 1);
    spi(value);
    PORTB |= _BV(PB2);
}
static uint8_t get(uint8_t reg) {
    uint8_t value;
    PORTB &= ~_BV(PB2);
    spi(0x80 | reg << 1);
    value = spi(0);
    PORTB |= _BV(PB2);
    return value;
}

static void crc(uint8_t *data, uint8_t n) {
    put(0x01, 0);
    put(0x05, 0x04);
    put(0x0A, 0x80);
    for (uint8_t k = 0; k < n; k++) put(0x09, data[k]);
    put(0x01, 3);
    while (!(get(0x05) & 4)) {}
    put(0x01, 0);
    data[n] = get(0x22);
    data[n + 1] = get(0x21);
}

/* Says a message and hears the answer into the same place: how many bytes, or 0 for none. */
static uint8_t ask(uint8_t command, uint8_t *data, uint8_t n, uint8_t bits) {
    uint8_t irq;
    put(0x01, 0);
    put(0x04, 0x7F);
    put(0x0A, 0x80);
    PORTB &= ~_BV(PB2);
    spi(0x09 << 1);
    for (uint8_t k = 0; k < n; k++) spi(data[k]);
    PORTB |= _BV(PB2);
    put(0x0D, bits);
    put(0x01, command);
    if (command == 12) put(0x0D, bits | 0x80);
    do irq = get(0x04); while (!(irq & 0x31));
    if (!(irq & 0x30)) return 0;
    if (command == 14) return 1;
    n = get(0x0A);
    PORTB &= ~_BV(PB2);
    spi(0x80 | 0x09 << 1);
    for (uint8_t k = 0; k < n; k++) data[k] = spi(k + 1 < n ? 0x80 | 0x09 << 1 : 0);
    PORTB |= _BV(PB2);
    return n;
}

static uint8_t seen(void) {
    uint8_t m[20], number[5], count;
    m[0] = 0x93; m[1] = 0x20;
    if (ask(12, m, 2, 0) != 5) return 1;
    for (uint8_t k = 0; k < 5; k++) number[k] = m[k];
    for (uint8_t k = 0; k < 4; k++) hex(number[k]);
    m[0] = 0x93; m[1] = 0x70;
    for (uint8_t k = 0; k < 5; k++) m[2 + k] = number[k];
    crc(m, 7);
    if (ask(12, m, 9, 0) != 3 || m[0] != 0x08) return 2;
    m[0] = 0x60; m[1] = 4;
    for (uint8_t k = 0; k < 6; k++) m[2 + k] = 0xFF;
    for (uint8_t k = 0; k < 4; k++) m[8 + k] = number[k];
    if (!ask(14, m, 12, 0) || !(get(0x08) & 8)) return 3;
    m[0] = 0x30; m[1] = 4;
    crc(m, 2);
    if (ask(12, m, 4, 0) != 18) return 4;
    count = m[0];
    say(' ');
    say('0' + count);
    m[0] = 0xA0; m[1] = 4;
    crc(m, 2);
    if (ask(12, m, 4, 0) != 1 || m[0] != 0x0A || (get(0x0C) & 7) != 4) return 5;
    for (uint8_t k = 0; k < 16; k++) m[k] = k ? k : count + 1;
    crc(m, 16);
    if (ask(12, m, 18, 0) != 1 || m[0] != 0x0A) return 6;
    m[0] = 0x50; m[1] = 0;
    crc(m, 2);
    if (ask(12, m, 4, 0)) return 7;
    put(0x08, get(0x08) & ~8);
    return 0;
}

int main(void) {
    UBRR0 = 103;
    UCSR0B = _BV(TXEN0);
    DDRB = _BV(PB1) | _BV(PB2) | _BV(PB3) | _BV(PB5);
    PORTB = _BV(PB2);
    SPCR = _BV(SPE) | _BV(MSTR);
    _delay_ms(1);
    PORTB |= _BV(PB1);
    _delay_ms(5);
    put(0x2A, 0x80);
    put(0x2B, 0xA9);
    put(0x2C, 0x03);
    put(0x2D, 0xE8);
    put(0x15, 0x40);
    put(0x11, 0x3D);
    put(0x14, get(0x14) | 3);
    say('v');
    hex(get(0x37));
    say('\n');
    for (;;) {
        uint8_t m[2] = {0x26}, wrong;
        if (ask(12, m, 1, 7) != 2) continue;
        if ((wrong = seen())) { say('?'); say('0' + wrong); }
        say('\n');
    }
}
