/* An nRF24L01+ on an ATmega328P's SPI port, its CSN on PB2 and its CE on PB1: the steps of Nordic's
 * product specification that every library takes. With PD2 left open it sends a number every 20 ms
 * and says on the serial port, at 9600 baud, "s1" where it was answered and "f1" where it was not.
 * With PD2 at ground it listens and says "r1" for a number that came. At the start it says "v" and
 * the CONFIG register it read back. A pin at ground sets it apart from the others: PD3 another
 * channel, PD4 another address, PD5 another speed, PD6 a longer message. */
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
static uint8_t order(uint8_t command) {
    uint8_t status;
    PORTB &= ~_BV(PB2);
    status = spi(command);
    PORTB |= _BV(PB2);
    return status;
}
static void put(uint8_t reg, uint8_t value) {
    PORTB &= ~_BV(PB2);
    spi(0x20 | reg);
    spi(value);
    PORTB |= _BV(PB2);
}
static uint8_t get(uint8_t reg) {
    uint8_t value;
    PORTB &= ~_BV(PB2);
    spi(reg);
    value = spi(0xFF);
    PORTB |= _BV(PB2);
    return value;
}
static void address(uint8_t reg, uint8_t last) {
    PORTB &= ~_BV(PB2);
    spi(0x20 | reg);
    spi(last);
    for (uint8_t k = 0; k < 4; k++) spi("node"[k]);
    PORTB |= _BV(PB2);
}

int main(void) {
    uint8_t listens, size, to;
    UBRR0 = 103;
    UCSR0B = _BV(TXEN0);
    PORTD = 0x7C;
    DDRB = _BV(PB1) | _BV(PB2) | _BV(PB3) | _BV(PB5);
    PORTB = _BV(PB2);
    SPCR = _BV(SPE) | _BV(MSTR);
    _delay_ms(5);
    listens = !(PIND & _BV(PD2));
    to = PIND & _BV(PD4) ? '1' : '2';
    size = PIND & _BV(PD6) ? 4 : 8;
    put(0x04, 0x5F);
    put(0x06, PIND & _BV(PD5) ? 0x06 : 0x26);
    put(0x05, PIND & _BV(PD3) ? 76 : 90);
    put(0x11, size);
    address(0x0A, to);
    address(0x10, to);
    put(0x07, 0x70);
    order(0xE1);
    order(0xE2);
    put(0x00, listens ? 0x0F : 0x0E);
    _delay_ms(5);
    say('v');
    hex(get(0x00));
    say('\n');
    if (listens) {
        PORTB |= _BV(PB1);
        for (;;) {
            uint8_t first;
            if (get(0x17) & 1) continue;
            PORTB &= ~_BV(PB2);
            spi(0x61);
            first = spi(0xFF);
            for (uint8_t k = 1; k < size; k++) spi(0xFF);
            PORTB |= _BV(PB2);
            put(0x07, 0x40);
            say('r');
            hex(first);
            say('\n');
        }
    }
    for (uint8_t count = 1;; count++) {
        uint8_t status;
        PORTB &= ~_BV(PB2);
        spi(0xA0);
        for (uint8_t k = 0; k < size; k++) spi(count);
        PORTB |= _BV(PB2);
        PORTB |= _BV(PB1);
        do status = order(0xFF); while (!(status & 0x30));
        PORTB &= ~_BV(PB1);
        put(0x07, 0x70);
        if (status & 0x10) order(0xE1);
        say(status & 0x20 ? 's' : 'f');
        hex(count);
        say('\n');
        _delay_ms(20);
    }
}
