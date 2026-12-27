/* An MPR121 at 0x5A as its IRQ is meant to be used: started once, and asked which of its pads are
 * touched only while D2 is held low. It says each answer as three digits of hexadecimal and a new
 * line, at 115200 baud, 8N1, with the TWI at 400 kHz. ? is no answer. */
#include <avr/io.h>
#include <util/delay.h>

static void put(char c) {
    while (!(UCSR0A & _BV(UDRE0))) {}
    UDR0 = c;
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
    _delay_us(10);
}

static void tell(uint8_t at, uint8_t value) {
    bus(_BV(TWSTA));
    if (send(0x5A << 1) != 0x18) put('?');
    send(at);
    send(value);
    stop();
}

int main(void) {
    UCSR0A = _BV(U2X0);
    UBRR0 = 16;
    UCSR0B = _BV(TXEN0);
    TWBR = 12;
    PORTD = _BV(2);
    _delay_ms(5);
    tell(0x80, 0x63);
    _delay_ms(1);
    for (uint8_t k = 0; k < 12; k++) {
        tell(0x41 + 2 * k, 12);
        tell(0x42 + 2 * k, 6);
    }
    tell(0x5E, 0x8C);
    for (;;) {
        uint8_t low, high;
        if (PIND & _BV(2)) continue;
        bus(_BV(TWSTA));
        send(0x5A << 1);
        send(0x00);
        bus(_BV(TWSTA));
        send(0x5A << 1 | 1);
        bus(_BV(TWEA));
        low = TWDR;
        bus(0);
        high = TWDR;
        stop();
        put("0123456789ABCDEF"[high & 15]);
        put("0123456789ABCDEF"[low >> 4]);
        put("0123456789ABCDEF"[low & 15]);
        put('\n');
        _delay_ms(1);
    }
}
