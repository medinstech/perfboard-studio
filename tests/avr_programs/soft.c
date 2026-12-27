/* I2C by hand on two ordinary pins of an ATmega328P: SDA on PD2 and SCL on PD3, each pulled down
 * or let go of. It writes 0x42 to register 0x0E of whoever is at 0x68, reads it back, calls 0x33,
 * and keeps in its EEPROM what it read, and then a 1 for each of the two that did not answer. */
#include <avr/eeprom.h>
#include <avr/io.h>
#include <util/delay.h>

static void data(uint8_t up) { if (up) DDRD &= ~_BV(PD2); else DDRD |= _BV(PD2); _delay_us(4); }
static void clock(uint8_t up) { if (up) DDRD &= ~_BV(PD3); else DDRD |= _BV(PD3); _delay_us(4); }

static uint8_t bit(uint8_t up) {
    uint8_t seen;
    data(up);
    clock(1);
    seen = PIND >> PD2 & 1;
    clock(0);
    return seen;
}

static void start(void) { data(1); clock(1); data(0); clock(0); }
static void stop(void) { data(0); clock(1); data(1); }

static uint8_t give(uint8_t what) {
    for (uint8_t k = 0; k < 8; k++, what <<= 1) bit(what >> 7);
    return bit(1);
}

int main(void) {
    uint8_t found[3] = {0, 0, 0};
    _delay_ms(2);
    start();
    found[1] = give(0x68 << 1) | give(0x0E) | give(0x42);
    stop();
    start();
    give(0x68 << 1);
    give(0x0E);
    start();
    give(0x68 << 1 | 1);
    for (uint8_t k = 0; k < 8; k++) found[0] = found[0] << 1 | bit(1);
    bit(1);
    stop();
    start();
    found[2] = give(0x33 << 1);
    stop();
    eeprom_write_block(found, 0, sizeof found);
    for (;;) {}
}
