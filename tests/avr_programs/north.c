/* What a program does with a BNO055 at 0x28, in the order Adafruit's library does it: it asks who is
 * there, starts it over and asks again until it is back, sets it to work out how it is turned, and
 * then reads that. The TWI goes at 400 kHz and the lines at 115200 baud, 8N1:
 *   R, then for how many milliseconds nobody answered;
 *   E, then the heading, the roll and the pitch as six bytes, every 50 ms. */
#include <avr/io.h>
#include <util/delay.h>

static void put(char c) {
    while (!(UCSR0A & _BV(UDRE0))) {}
    UDR0 = c;
}

static void hex(uint16_t value) {
    for (uint8_t k = 4; k--;) put("0123456789ABCDEF"[value >> (4 * k) & 15]);
}

static uint8_t bus(uint8_t how) {
    TWCR = _BV(TWINT) | _BV(TWEN) | how;
    while (!(TWCR & _BV(TWINT))) {}
    return TWSR & 0xF8;
}

static uint8_t send(uint8_t value) {
    TWDR = value;
    return bus(0);
}

static void stop(void) {
    TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO);
    _delay_us(5);
}

static void tell(uint8_t at, uint8_t value) {
    bus(_BV(TWSTA));
    if (send(0x28 << 1) == 0x18) {
        send(at);
        send(value);
    }
    stop();
}

static uint8_t ask(uint8_t at, uint8_t *to, uint8_t count) {
    bus(_BV(TWSTA));
    if (send(0x28 << 1) != 0x18) {
        stop();
        return 0;
    }
    send(at);
    bus(_BV(TWSTA));
    send(0x28 << 1 | 1);
    while (count--) {
        bus(count ? _BV(TWEA) : 0);
        *to++ = TWDR;
    }
    stop();
    return 1;
}

int main(void) {
    uint8_t said[6];
    uint16_t gone = 30;
    UCSR0A = _BV(U2X0);
    UBRR0L = 16;
    UCSR0B = _BV(TXEN0);
    TWBR = 12;
    while (!ask(0x00, said, 1) || said[0] != 0xA0) {}
    tell(0x3D, 0x00);
    _delay_ms(30);
    tell(0x3F, 0x20);
    _delay_ms(30);
    while (!ask(0x00, said, 1) || said[0] != 0xA0) {
        _delay_ms(10);
        gone += 10;
    }
    put('R');
    hex(gone);
    put('\n');
    _delay_ms(50);
    tell(0x3E, 0x00);
    tell(0x07, 0x00);
    tell(0x3F, 0x00);
    _delay_ms(10);
    tell(0x3D, 0x0C);
    for (;;) {
        _delay_ms(50);
        put('E');
        if (ask(0x1A, said, 6))
            for (uint8_t k = 0; k < 6; k += 2) hex(said[k] | said[k + 1] << 8);
        put('\n');
    }
}
