/* A PCA9685 at 0x40 on an ATmega328P's I2C, told as its maker's datasheet has it. First it says on
 * the serial port who answers, as an address scanner does: "@40 @70 ". Then it makes the chip go
 * at 50 Hz and puts a pulse of 1.5 ms on output 0, one of 2.4 ms on output 1, and has output 15
 * up half of the time. */
#include <avr/io.h>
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
static void say(char c) { while (!(UCSR0A & _BV(UDRE0))) {} UDR0 = c; }

static void put(unsigned char output, unsigned int off) {
    unsigned char five[5] = {6 + 4 * output, 0, 0, off, off >> 8};
    tell(0x40, five, 5);
}

int main(void) {
    static const unsigned char SLEEP[2] = {0, 0x10}, SPEED[2] = {0xFE, 121}, WAKE[2] = {0, 0x20},
                               AGAIN[2] = {0, 0xA0};
    UBRR0 = 0;
    UCSR0B = _BV(TXEN0);
    TWBR = 12; /* 400 kHz */
    for (unsigned char address = 8; address < 120; address++) {
        call(address << 1);
        if ((TWSR & 0xF8) == TW_MT_SLA_ACK) {
            say('@');
            say("0123456789ABCDEF"[address >> 4]);
            say("0123456789ABCDEF"[address & 15]);
            say(' ');
        }
        over();
    }
    tell(0x40, SLEEP, 2);
    tell(0x40, SPEED, 2);
    tell(0x40, WAKE, 2);
    _delay_us(500);
    tell(0x40, AGAIN, 2);
    put(0, 307);
    put(1, 492);
    put(15, 2048);
    for (;;) {}
}
