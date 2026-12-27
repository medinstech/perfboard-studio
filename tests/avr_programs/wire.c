/* A DHT11 or DHT22 on D3 and a DS18B20 on D4, read by their datasheets' timing. The bytes
 * each gave go out on the serial port: the five of the first, or "-" for no answer, then the
 * nine of the second before it has measured and after. */
#include <avr/io.h>
#include <stdlib.h>
#include <util/delay.h>

#define DHT _BV(PD3)
#define ONE _BV(PD4)

static void letter(char what) {
    while (!(UCSR0A & _BV(UDRE0))) {}
    UDR0 = what;
}

static void say(const unsigned char *bytes, unsigned char count) {
    char text[4];
    while (count--) {
        utoa(*bytes++, text, 16);
        for (char *at = text; *at; at++) letter(*at);
        letter(count ? ' ' : '\n');
    }
}

static void down(unsigned char pin) { DDRD |= pin; }
static void up(unsigned char pin) { DDRD &= ~pin; }

/* How many microseconds the pin stays as it is, by timer 1 at 2 MHz. */
static unsigned int stays(unsigned char pin, unsigned char high) {
    TCNT1 = 0;
    while (!(PIND & pin) == !high) {
        if (TCNT1 > 2000) return 0;
    }
    return TCNT1 / 2;
}

static void humidity(void) {
    unsigned char bytes[5] = {0};
    down(DHT);
    _delay_ms(20);
    up(DHT);
    _delay_us(5);
    if (!stays(DHT, 1) || !stays(DHT, 0) || !stays(DHT, 1)) {
        letter('-');
        letter('\n');
        return;
    }
    for (unsigned char bit = 0; bit < 40; bit++) {
        stays(DHT, 0);
        bytes[bit / 8] = bytes[bit / 8] << 1 | (stays(DHT, 1) > 45);
    }
    say(bytes, 5);
}

static unsigned char reset(void) {
    down(ONE);
    _delay_us(480);
    up(ONE);
    _delay_us(70);
    unsigned char here = !(PIND & ONE);
    _delay_us(410);
    return here;
}

static unsigned char slot(unsigned char bit) {
    down(ONE);
    _delay_us(3);
    if (bit) up(ONE);
    _delay_us(9);
    unsigned char heard = !!(PIND & ONE);
    _delay_us(50);
    up(ONE);
    _delay_us(5);
    return heard;
}

static unsigned char byte(unsigned char value) {
    unsigned char heard = 0;
    for (unsigned char k = 0; k < 8; k++) heard |= slot(value >> k & 1) << k;
    return heard;
}

static void temperature(void) {
    unsigned char bytes[9];
    if (!reset()) {
        letter('-');
        letter('\n');
        return;
    }
    byte(0xCC);
    byte(0xBE);
    for (unsigned char k = 0; k < 9; k++) bytes[k] = byte(0xFF);
    say(bytes, 9);
}

int main(void) {
    UBRR0 = 0;
    UCSR0B = _BV(TXEN0);
    TCCR1B = _BV(CS11);
    humidity();
    temperature();
    if (reset()) {
        byte(0xCC);
        byte(0x44);
        while (!slot(1)) {}
    }
    temperature();
    for (;;) {}
}
