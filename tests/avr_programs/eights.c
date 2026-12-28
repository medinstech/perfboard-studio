/* What an MCP23008 at 0x20, an MCP3208 on D10 to D13 and an MCP41010 with its own select on D9 do,
 * on the serial port in hex. GP0 goes up and down and GP1 (pulled up by the chip) is read after each;
 * then the first input of the ADC, and the second with the potentiometer at 0x40 and at 0xFF. */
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

static void tell(unsigned char at, unsigned char value) {
    bus(_BV(TWSTA));
    put(0x20 << 1);
    put(at);
    put(value);
    stop();
}

static unsigned char ask(unsigned char at) {
    bus(_BV(TWSTA));
    put(0x20 << 1);
    put(at);
    bus(_BV(TWSTA));
    put(0x20 << 1 | 1);
    bus(0);
    unsigned char got = TWDR;
    stop();
    return got;
}

static void say(unsigned int value) {
    char text[6];
    utoa(value, text, 16);
    for (char *at = text;; at++) {
        while (!(UCSR0A & _BV(UDRE0))) {}
        UDR0 = *at ? *at : '\n';
        if (!*at) return;
    }
}

static unsigned char swap(unsigned char value) {
    SPDR = value;
    while (!(SPSR & _BV(SPIF))) {}
    return SPDR;
}

static unsigned int measure(unsigned char input) {
    PORTB &= ~_BV(PB2);
    swap(0x06 | input >> 2);
    unsigned int high = swap(input << 6) & 0x0F;
    unsigned int low = swap(0);
    PORTB |= _BV(PB2);
    return high << 8 | low;
}

static void turn(unsigned char to) {
    PORTB &= ~_BV(PB1);
    swap(0x11);
    swap(to);
    PORTB |= _BV(PB1);
}

int main(void) {
    UBRR0 = 0;
    UCSR0B = _BV(TXEN0);
    TWBR = 12;
    tell(0x00, 0xFE); /* IODIR: GP0 an output */
    tell(0x06, 0xFF); /* GPPU */
    for (unsigned char k = 0; k < 4; k++) {
        tell(0x09, k & 1);
        say(ask(0x09));
    }
    PORTB = _BV(PB2) | _BV(PB1);
    DDRB = _BV(PB1) | _BV(PB2) | _BV(PB3) | _BV(PB5);
    SPCR = _BV(SPE) | _BV(MSTR) | _BV(SPR0);
    say(measure(0));
    say(measure(1));
    turn(0x40);
    say(measure(1));
    turn(0xFF);
    say(measure(1));
    for (;;) {}
}
