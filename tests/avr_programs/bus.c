/* Two displays on I2C: "Hi" on a character display behind a PCF8574 at 0x27, and one lit dot
 * column on an SSD1306 at 0x3C. Then the PCF8574 is read back, and what each address answered
 * goes out on the serial port. */
#include <avr/io.h>
#include <stdlib.h>
#include <util/delay.h>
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

static void put(unsigned char value) {
    TWDR = value;
    wait(0);
}

static void stop(void) { TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO); }

static void say(unsigned char value) {
    char text[6];
    utoa(value, text, 16);
    for (char *at = text;; at++) {
        while (!(UCSR0A & _BV(UDRE0))) {}
        UDR0 = *at ? *at : '\n';
        if (!*at) return;
    }
}

static void half(unsigned char bits, unsigned char letter) {
    call(0x27, 0);
    put(bits << 4 | 0x08 | 0x04 | letter);
    put(bits << 4 | 0x08 | letter);
    stop();
    _delay_us(50);
}

static void send(unsigned char value, unsigned char letter) {
    half(value >> 4, letter);
    half(value & 15, letter);
}

int main(void) {
    static const unsigned char start[] = {0x00, 0x8D, 0x14, 0xA1, 0xC8, 0x20, 0x00, 0x21, 0, 127,
                                          0x22, 0, 7, 0xAF};
    UBRR0L = 8;
    UCSR0B = _BV(TXEN0);
    TWBR = 12;
    say(call(0x27, 0));
    stop();
    say(call(0x3C, 0));
    for (unsigned char k = 0; k < sizeof start; k++) put(start[k]);
    stop();
    call(0x3C, 0);
    put(0x40);
    put(0xFF);
    stop();
    say(call(0x50, 0));
    stop();
    half(2, 0);
    send(0x28, 0);
    send(0x0C, 0);
    send('H', 1);
    send('i', 1);
    say(call(0x27, 1));
    say(wait(0));
    say(TWDR);
    stop();
    for (;;) {}
}
