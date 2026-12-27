/* Who is on the I2C wires: every address that answers, in hex on the serial port, and after it
 * the byte in its register 0. */
#include <avr/io.h>
#include <stdlib.h>
#include <util/twi.h>

static unsigned char wait(unsigned char what) {
    TWCR = _BV(TWINT) | _BV(TWEN) | what;
    while (!(TWCR & _BV(TWINT))) {}
    return TW_STATUS;
}

static unsigned char call(unsigned char address, unsigned char reading) {
    wait(_BV(TWSTA));
    TWDR = address << 1 | reading;
    return wait(0);
}

static void say(unsigned char value, char after) {
    char text[4];
    utoa(value, text, 16);
    for (char *at = text;; at++) {
        while (!(UCSR0A & _BV(UDRE0))) {}
        UDR0 = *at ? *at : after;
        if (!*at) return;
    }
}

int main(void) {
    UBRR0 = 0;
    UCSR0B = _BV(TXEN0);
    TWBR = 12;
    for (unsigned char address = 3; address < 0x78; address++) {
        if (call(address, 0) == TW_MT_SLA_ACK) {
            TWDR = 0;
            wait(0);
            call(address, 1);
            wait(0);
            say(address, ' ');
            say(TWDR, '\n');
        }
        TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO);
    }
    for (;;) {}
}
