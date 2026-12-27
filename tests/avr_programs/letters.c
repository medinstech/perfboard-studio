/* A character display over four wires, as the LiquidCrystal examples have it: RS on D12, E on
 * D11, D4 to D7 on D5 down to D2. A heart of its own, two rows, and then nothing more. */
#include <avr/io.h>
#include <util/delay.h>

static void half(unsigned char bits) {
    PORTD = (PORTD & 0xC3) | (bits & 1 ? 0x20 : 0) | (bits & 2 ? 0x10 : 0)
          | (bits & 4 ? 0x08 : 0) | (bits & 8 ? 0x04 : 0);
    PORTB |= _BV(PB3);
    _delay_us(1);
    PORTB &= ~_BV(PB3);
    _delay_us(50);
}

static void send(unsigned char is_letter, unsigned char value) {
    if (is_letter) PORTB |= _BV(PB4);
    else PORTB &= ~_BV(PB4);
    half(value >> 4);
    half(value);
}

static void write(const char *text) {
    while (*text) send(1, *text++);
}

int main(void) {
    static const unsigned char heart[8] = {0, 10, 31, 31, 14, 4, 0, 0};
    DDRB = _BV(PB3) | _BV(PB4);
    DDRD = 0x3C;
    _delay_ms(50);
    half(3);
    _delay_ms(5);
    half(3);
    half(3);
    half(2);
    send(0, 0x28); /* four wires, two lines */
    send(0, 0x0C); /* on, no cursor */
    send(0, 0x01);
    _delay_ms(2);
    send(0, 0x40);
    for (unsigned char k = 0; k < 8; k++) send(1, heart[k]);
    send(0, 0x80);
    write("Hello, world! ");
    send(1, 0);
    send(0, 0xC0);
    write("23\337C");
    for (;;) {}
}
