/* What an MCP23017 at 0x20, a PCF8574 at 0x21, an ADS1115 at 0x48 and an MCP3008 on D10 to D13
 * hear and see, on the serial port in hex. GPB0 and P0 go up and down, and GPA0 (pulled up by the
 * chip) and P1 are read after each; then the first input of the one ADC and of the other. */
#include <avr/io.h>
#include <stdlib.h>

static void bus(unsigned char what) {
    TWCR = _BV(TWINT) | _BV(TWEN) | what;
    while (!(TWCR & _BV(TWINT))) {}
}

static void put(unsigned char value) {
    TWDR = value;
    bus(0);
}

static void stop(void) { TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO); }

static void tell(unsigned char address, const unsigned char *data, unsigned char count) {
    bus(_BV(TWSTA));
    put(address << 1);
    while (count--) put(*data++);
    stop();
}

static unsigned char ask(unsigned char address, unsigned char last) {
    if (address) {
        bus(_BV(TWSTA));
        put(address << 1 | 1);
    }
    bus(last ? 0 : _BV(TWEA));
    unsigned char got = TWDR;
    if (last) stop();
    return got;
}

static void say(unsigned int value, char after) {
    char text[6];
    utoa(value, text, 16);
    for (char *at = text;; at++) {
        while (!(UCSR0A & _BV(UDRE0))) {}
        UDR0 = *at ? *at : after;
        if (!*at) return;
    }
}

static unsigned char swap(unsigned char value) {
    SPDR = value;
    while (!(SPSR & _BV(SPIF))) {}
    return SPDR;
}

int main(void) {
    UBRR0 = 0;
    UCSR0B = _BV(TXEN0);
    TWBR = 12;
    tell(0x20, (unsigned char[]){0x01, 0xFE}, 2); /* IODIRB: GPB0 an output */
    tell(0x20, (unsigned char[]){0x0C, 0xFF}, 2); /* GPPUA */
    for (unsigned char k = 0; k < 4; k++) {
        tell(0x20, (unsigned char[]){0x13, k & 1}, 2);
        tell(0x21, (unsigned char[]){0xFE | (k & 1)}, 1);
        tell(0x20, (unsigned char[]){0x12}, 1);
        say(ask(0x20, 1), ' ');
        say(ask(0x21, 1), '\n');
    }
    tell(0x48, (unsigned char[]){0x01, 0xC3, 0x83}, 3); /* A0 alone, 4.096 V, once */
    tell(0x48, (unsigned char[]){0x00}, 1);
    unsigned int high = ask(0x48, 0);
    say(high << 8 | ask(0, 1), '\n');
    DDRB = _BV(2) | _BV(3) | _BV(5);
    PORTB = _BV(2);
    SPCR = _BV(SPE) | _BV(MSTR) | _BV(SPR0);
    PORTB = 0;
    swap(1);
    high = swap(0x80) & 3;
    say(high << 8 | swap(0), '\n');
    PORTB = _BV(2);
    for (;;) {}
}
