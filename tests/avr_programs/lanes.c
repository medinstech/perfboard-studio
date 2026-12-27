/* Two MCP4725 DACs, both at 0x62, behind a TCA9548A at 0x70: a volt from the one on channel 0 and
 * three from the one on channel 1, of five. With D2 on ground it forgets to choose a channel. The
 * channel the TCA9548A says it is on goes out on the serial port after each. */
#include <avr/io.h>
#include <util/delay.h>

static void wait(unsigned char what) {
    TWCR = _BV(TWINT) | _BV(TWEN) | what;
    while (!(TWCR & _BV(TWINT))) {}
}

static void call(unsigned char address, unsigned char reading) {
    wait(_BV(TWSTA));
    TWDR = address << 1 | reading;
    wait(0);
}

static void put(unsigned char value) {
    TWDR = value;
    wait(0);
}

static void stop(void) {
    TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO);
    _delay_us(20);
}

static void give(unsigned char channel, unsigned int part) {
    if (PIND & _BV(2)) {
        call(0x70, 0);
        put(1 << channel);
        stop();
        call(0x70, 1);
        wait(0);
        UDR0 = '0' + TWDR;
        stop();
    }
    call(0x62, 0);
    put(part >> 8);
    put(part & 255);
    stop();
}

int main(void) {
    UBRR0L = 8;
    UCSR0B = _BV(TXEN0);
    PORTD = _BV(2);
    TWBR = 72;
    for (;;) {
        _delay_ms(5);
        give(0, 819);
        _delay_ms(5);
        give(1, 2458);
    }
}
