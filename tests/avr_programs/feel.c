/* What a program does with the sensors of simfeel.py, by the same reads their makers' libraries
 * make. The TWI goes at 400 kHz and the lines at 115200 baud, 8N1, one every 20 ms:
 *   H, then the MAX31855's thirty-two bits in hexadecimal: CS on D10, clocked by hand on D13
 *   with DO on D12;
 *   D, then how far away the VL53L0X says it is, in millimetres, in hexadecimal: one look,
 *   started and waited for as in its datasheet's user manual, over I2C at 0x29. FFFF is no answer. */
#include <avr/io.h>
#include <util/delay.h>

static void put(char c) {
    while (!(UCSR0A & _BV(UDRE0))) {}
    UDR0 = c;
}

static void hex(uint32_t value, uint8_t digits) {
    while (digits--) put("0123456789ABCDEF"[value >> (4 * digits) & 15]);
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

static uint8_t tell(uint8_t at, int16_t value) {
    bus(_BV(TWSTA));
    if (send(0x29 << 1) != 0x18) {
        TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO);
        return 0;
    }
    send(at);
    if (value >= 0) send(value);
    TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO);
    _delay_us(10);
    return 1;
}

static uint16_t ask(uint8_t at, uint8_t two) {
    uint16_t out = 0;
    if (!tell(at, -1)) return 0xFFFF;
    bus(_BV(TWSTA));
    send(0x29 << 1 | 1);
    if (two) {
        bus(_BV(TWEA));
        out = TWDR << 8;
    }
    bus(0);
    out |= TWDR;
    TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO);
    _delay_us(10);
    return out;
}

int main(void) {
    UCSR0A = _BV(U2X0);
    UBRR0L = 16;
    UCSR0B = _BV(TXEN0);
    TWBR = 12;
    DDRB = _BV(PB2) | _BV(PB5);
    PORTB = _BV(PB2);
    for (;;) {
        uint32_t bits = 0;
        PORTB &= ~_BV(PB2);
        _delay_us(1);
        for (uint8_t k = 0; k < 32; k++) {
            bits = bits << 1 | !!(PINB & _BV(PB4));
            PORTB |= _BV(PB5);
            _delay_us(1);
            PORTB &= ~_BV(PB5);
            _delay_us(1);
        }
        PORTB |= _BV(PB2);
        put('H');
        hex(bits, 8);
        put('\n');
        uint16_t far = 0xFFFF;
        if (tell(0x00, 0x01)) {
            while (!(ask(0x13, 0) & 7)) {}
            far = ask(0x1E, 1);
            tell(0x0B, 0x01);
        }
        put('D');
        hex(far, 4);
        put('\n');
        _delay_ms(20);
    }
}
