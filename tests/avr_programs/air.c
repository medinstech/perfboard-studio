/* An SCD40 or SCD41 at 0x62 and a CCS811 at 0x5A on an ATmega328P's I2C, by their makers'
 * datasheets. It starts both, and each time one has something new it says it on the serial port:
 * "c800 t2200 h4500" in ppm, hundredths of a degree and of a percent, and "e800 v61" in ppm and
 * ppb. A CCS811 that does not answer with its own number is "e?". */
#include <avr/io.h>
#include <stdlib.h>
#include <util/delay.h>
#include <util/twi.h>

static void wait(unsigned char what) {
    TWCR = _BV(TWINT) | _BV(TWEN) | what;
    while (!(TWCR & _BV(TWINT))) {}
}
static void over(void) { TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO); _delay_us(20); }
static void call(unsigned char said) { wait(_BV(TWSTA)); TWDR = said; wait(0); }
static void tell(unsigned char address, const unsigned char *bytes, unsigned char count) {
    call(address << 1);
    while (count--) { TWDR = *bytes++; wait(0); }
    over();
}
static void hear(unsigned char address, unsigned char *bytes, unsigned char count) {
    call(address << 1 | 1);
    while (count--) { wait(count ? _BV(TWEA) : 0); *bytes++ = TWDR; }
    over();
}
static void order(unsigned int command) {
    unsigned char two[2] = {command >> 8, command};
    tell(0x62, two, 2);
}
static void ask(unsigned char where, unsigned char *bytes, unsigned char count) {
    tell(0x5A, &where, 1);
    hear(0x5A, bytes, count);
}

static void say(char name, unsigned long value, char after) {
    char text[12];
    ultoa(value, text, 10);
    while (!(UCSR0A & _BV(UDRE0))) {}
    UDR0 = name;
    for (char *at = text;; at++) {
        while (!(UCSR0A & _BV(UDRE0))) {}
        UDR0 = *at ? *at : after;
        if (!*at) return;
    }
}

int main(void) {
    unsigned char b[9], smells;
    UBRR0 = 0;
    UCSR0B = _BV(TXEN0);
    TWBR = 72;
    _delay_ms(30);
    order(0x3F86);
    _delay_ms(500);
    order(0x21B1);
    ask(0x20, b, 1);
    smells = b[0] == 0x81;
    if (smells) {
        b[0] = 0xF4;
        tell(0x5A, b, 1);
        _delay_ms(1);
        b[0] = 0x01; b[1] = 0x10;
        tell(0x5A, b, 2);
    } else {
        UDR0 = 'e';
        say('?', 0, '\n');
    }
    for (;;) {
        _delay_ms(100);
        order(0xE4B8);
        _delay_ms(1);
        hear(0x62, b, 3);
        if ((b[0] & 7) || b[1]) {
            order(0xEC05);
            _delay_ms(1);
            hear(0x62, b, 9);
            say('c', b[0] << 8 | b[1], ' ');
            say('t', 17500UL * (unsigned int)(b[3] << 8 | b[4]) / 65535 - 4500, ' ');
            say('h', 10000UL * (unsigned int)(b[6] << 8 | b[7]) / 65535, '\n');
        }
        if (!smells) continue;
        ask(0x00, b, 1);
        if (b[0] & 8) {
            ask(0x02, b, 4);
            say('e', b[0] << 8 | b[1], ' ');
            say('v', b[2] << 8 | b[3], '\n');
        }
    }
}
