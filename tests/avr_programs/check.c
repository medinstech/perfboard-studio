/* Tries the chip piece by piece and says what it found, a line to each. Meant for a board with
 * D11 joined to D12 (SPI to itself) and D4 joined to D5 and D2. */
#include <avr/eeprom.h>
#include <avr/interrupt.h>
#include <avr/io.h>
#include <avr/pgmspace.h>
#include <avr/sleep.h>
#include <avr/wdt.h>
#include <math.h>
#include <stdlib.h>
#include <util/delay.h>

static volatile uint8_t edges, changes, woke;

ISR(INT0_vect) { edges++; }
ISR(PCINT2_vect) { changes++; }
ISR(WDT_vect) { woke++; }

static void say(const char *s) {
    for (; *s; s++) {
        while (!(UCSR0A & _BV(UDRE0))) {}
        UDR0 = *s;
    }
}

static void line(PGM_P name, long value) {
    char text[14];
    for (char c; (c = pgm_read_byte(name)); name++) {
        char one[2] = {c, 0};
        say(one);
    }
    say(ltoa(value, text, 10));
    say("\n");
}
#define LINE(name, value) line(PSTR(name " "), value)

static uint8_t spi(uint8_t out) {
    SPDR = out;
    while (!(SPSR & _BV(SPIF))) {}
    return SPDR;
}

int main(void) {
    volatile long a = 123456789, b = -1234;
    volatile double x = 2;
    uint8_t same = 0;

    UBRR0L = 16; /* 115200 baud, near enough */
    UCSR0A = _BV(U2X0);
    UCSR0B = _BV(TXEN0);

    LINE("divide", a / b);
    LINE("remainder", a % b);
    LINE("multiply", (long)((int)1234 * (long)b));
    LINE("float", (long)(sqrt(x) * sin(1.0) * 1e6));

    eeprom_write_byte((uint8_t *)5, 42);
    LINE("eeprom", eeprom_read_byte((uint8_t *)5) * 1000L + eeprom_read_byte((uint8_t *)6));

    DDRB = _BV(PB3) | _BV(PB5) | _BV(PB2);
    SPCR = _BV(SPE) | _BV(MSTR);
    LINE("spi", spi(0xA5) * 1000L + spi(0x3C));
    SPCR = 0;

    DDRD = _BV(PD4);
    EICRA = _BV(ISC01) | _BV(ISC00); /* rising */
    EIMSK = _BV(INT0);
    PCMSK2 = _BV(PD5);
    PCICR = _BV(PCIE2);
    sei();
    for (uint8_t k = 0; k < 20; k++) {
        PIND = _BV(PD4);
        __asm__("nop"); /* the pin's own synchroniser */
        same += !(PIND & _BV(PD4)) == !(PIND & _BV(PD5));
        _delay_us(200);
    }
    LINE("read back", same);
    LINE("rising", edges);
    LINE("changes", changes);

    TCCR2B = _BV(CS22); /* 4 us a tick */
    TCNT2 = 0;
    _delay_us(400);
    LINE("timer", TCNT2);

    cli();
    wdt_reset();
    WDTCSR = _BV(WDCE) | _BV(WDE);
    WDTCSR = _BV(WDIE) | _BV(WDP0); /* 32 ms, an interrupt */
    set_sleep_mode(SLEEP_MODE_PWR_DOWN);
    sleep_enable();
    while (!(UCSR0A & _BV(TXC0))) {}
    sei();
    sleep_cpu();
    wdt_disable();
    LINE("woke", woke);
    for (;;) {}
}
