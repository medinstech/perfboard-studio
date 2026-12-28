/* A 128 by 64 display at 0x3C, drawn twice. First as an SH1106 is: the page and the column before
 * each row, and the row number as its bytes. A tenth of a second later as an SSD1306 is: its window
 * once, and then all 1024 bytes in one go. */
#include <avr/io.h>
#include <util/delay.h>
#include <util/twi.h>

static void wait(unsigned char what) {
    TWCR = _BV(TWINT) | _BV(TWEN) | what;
    while (!(TWCR & _BV(TWINT))) {}
}

static void put(unsigned char value) {
    TWDR = value;
    wait(0);
}

static void begin(unsigned char control) {
    wait(_BV(TWSTA));
    put(0x3C << 1);
    put(control);
}

static void stop(void) { TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO); }

static void tell(const unsigned char *what, unsigned char many) {
    begin(0x00);
    while (many--) put(*what++);
    stop();
}

int main(void) {
    static const unsigned char start[] = {0xAE, 0x8D, 0x14, 0xA1, 0xC8, 0xAF};
    static const unsigned char window[] = {0x20, 0x00, 0x22, 0, 7, 0x21, 0, 127};
    TWBR = 12;
    tell(start, sizeof start);
    for (unsigned char page = 0; page < 8; page++) {
        unsigned char at[] = {0xB0 | page, 0x02, 0x10};
        tell(at, sizeof at);
        begin(0x40);
        for (unsigned char k = 0; k < 128; k++) put(page + 1);
        stop();
    }
    _delay_ms(100);
    tell(window, sizeof window);
    begin(0x40);
    for (unsigned int k = 0; k < 1024; k++) put(0xFF);
    stop();
    for (;;) {}
}
