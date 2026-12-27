/* A pulse and a distance: a MAX30105 at 0x57 and a VL53L1X at 0x29, asked as their makers' libraries
 * ask them. The TWI goes at 400 kHz and the lines at 115200 baud, 8N1:
 *   I, then one infrared count in eight, in hexadecimal: 100 samples a second, averaged of 400;
 *   B, then how many milliseconds there were between this beat and the last, by the samples;
 *   L, then how far away the VL53L1X says something is, in millimetres, each time it has looked:
 *   FFFF is no answer, and 0000 nothing in sight. */
#include <avr/io.h>
#include <util/delay.h>

static void put(char c) {
    while (!(UCSR0A & _BV(UDRE0))) {}
    UDR0 = c;
}

static void line(char what, uint32_t value, uint8_t digits) {
    put(what);
    while (digits--) put("0123456789ABCDEF"[value >> (4 * digits) & 15]);
    put('\n');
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

/* Up to two bytes to a register, whose own number is one byte or two. */
static uint8_t tell(uint8_t who, uint16_t at, uint8_t count, uint16_t value) {
    uint8_t there;
    bus(_BV(TWSTA));
    there = send(who << 1) == 0x18;
    if (there) {
        if (who == 0x29) send(at >> 8);
        send(at);
        if (count > 1) send(value >> 8);
        if (count) send(value);
    }
    stop();
    return there;
}

static uint32_t ask(uint8_t who, uint16_t at, uint8_t count) {
    uint32_t out = 0;
    if (!tell(who, at, 0, 0)) return 0xFFFFFFFF;
    bus(_BV(TWSTA));
    send(who << 1 | 1);
    while (count--) {
        bus(count ? _BV(TWEA) : 0);
        out = out << 8 | TWDR;
    }
    stop();
    return out;
}

int main(void) {
    int32_t slow = 0;
    uint16_t since = 0;
    uint8_t low = 0, seen = 0;
    UCSR0A = _BV(U2X0);
    UBRR0L = 16;
    UCSR0B = _BV(TXEN0);
    TWBR = 12;
    _delay_ms(2);
    if (ask(0x57, 0xFF, 1) == 0x15) {
        tell(0x57, 0x09, 1, 0x40);
        while (ask(0x57, 0x09, 1) & 0x40) {}
        tell(0x57, 0x08, 1, 0x50); /* four to a sample, over and over */
        tell(0x57, 0x09, 1, 0x03); /* red and infrared */
        tell(0x57, 0x0A, 1, 0x2F); /* 4096 nA, 400 a second, 18 bits */
        tell(0x57, 0x0C, 1, 0x1F);
        tell(0x57, 0x0D, 1, 0x1F);
        tell(0x57, 0x04, 1, 0);
        tell(0x57, 0x05, 1, 0);
        tell(0x57, 0x06, 1, 0);
    }
    if (ask(0x29, 0x10F, 2) == 0xEACC) {
        tell(0x29, 0x00, 1, 0);
        _delay_us(100);
        tell(0x29, 0x00, 1, 1);
        while (!(ask(0x29, 0xE5, 1) & 1)) {}
        tell(0x29, 0x87, 1, 0x40);
    } else {
        line('L', 0xFFFF, 4);
    }
    for (;;) {
        uint8_t new = ask(0x57, 0x04, 1) - ask(0x57, 0x06, 1);
        for (new &= 31; new; new--) {
            int32_t is;
            ask(0x57, 0x07, 3);
            /* The bytes go on from where the last ones ended, whoever else is told where to read. */
            bus(_BV(TWSTA));
            send(0x57 << 1 | 1);
            is = 0;
            for (uint8_t k = 0; k < 3; k++) {
                bus(k < 2 ? _BV(TWEA) : 0);
                is = is << 8 | TWDR;
            }
            stop();
            if (!(seen++ & 7)) line('I', is, 5);
            /* A finger that comes or goes is no beat. */
            if (is - slow > 20000 || slow - is > 20000) slow = is;
            slow += (is - slow) / 32;
            since++;
            if (is < slow - 150) {
                low = 1;
            } else if (low && is > slow) {
                line('B', since * 10, 4);
                low = since = 0;
            }
        }
        if (!(ask(0x29, 0x31, 1) & 1)) {
            line('L', ask(0x29, 0x89, 1) == 9 ? ask(0x29, 0x96, 2) : 0, 4);
            tell(0x29, 0x86, 1, 1);
        }
        _delay_ms(4);
    }
}
