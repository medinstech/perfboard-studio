/* As much of the Arduino language as the smoke test's code uses, for an ATmega328P at 16 MHz.
 *
 * The board tester runs in the simulator with no compiler and ships with the application, so it
 * is built with this and not with the Arduino core, which is LGPL-2.1. See
 * tools/build_board_tester.py. */
#pragma once
#include <avr/interrupt.h>
#include <avr/io.h>
#include <avr/pgmspace.h>
#include <stdlib.h>
#include <string.h>
#include <util/delay.h>
#include <util/twi.h>

#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define INPUT_PULLUP 2
#define MSBFIRST 1
#define HEX 16
#define noInterrupts() cli()
#define interrupts() sei()

typedef uint8_t byte;
class __FlashStringHelper;
#define F(words) reinterpret_cast<const __FlashStringHelper *>(PSTR(words))

static volatile uint8_t *_port(uint8_t pin) { return pin < 8 ? &PORTD : pin < 14 ? &PORTB : &PORTC; }
static uint8_t _bit(uint8_t pin) { return 1 << (pin < 8 ? pin : pin < 14 ? pin - 8 : pin - 14); }

#define digitalPinToPort(pin) (pin)
#define portOutputRegister(pin) _port(pin)
#define digitalPinToBitMask(pin) _bit(pin)

static void digitalWrite(uint8_t pin, uint8_t level) {
    uint8_t held = SREG;
    cli();
    if (level) *_port(pin) |= _bit(pin);
    else *_port(pin) &= ~_bit(pin);
    SREG = held;
}

/* DDRx is one below PORTx, and PINx one below that. */
static void pinMode(uint8_t pin, uint8_t way) {
    if (way != OUTPUT) *(_port(pin) - 1) &= ~_bit(pin);
    if (way != OUTPUT) digitalWrite(pin, way == INPUT_PULLUP);
    if (way == OUTPUT) *(_port(pin) - 1) |= _bit(pin);
}

static uint8_t digitalRead(uint8_t pin) { return (*(_port(pin) - 2) & _bit(pin)) != 0; }

static int analogRead(uint8_t pin) {
    ADMUX = _BV(REFS0) | (pin - 14);
    ADCSRA = _BV(ADEN) | _BV(ADSC) | 7;
    while (ADCSRA & _BV(ADSC)) {}
    return ADC;
}

static volatile unsigned long _halves;
ISR(TIMER2_COMPA_vect) { _halves++; }

static unsigned long millis() {
    cli();
    unsigned long now = _halves;
    sei();
    return now;
}

static void delay(unsigned long ms) {
    while (ms--) _delay_ms(1);
}

/* Four cycles a turn, four turns a microsecond at 16 MHz: a serial wire timed by hand needs it true. */
static void delayMicroseconds(unsigned int us) {
    if (us) _delay_loop_2(us * 4);
}

/* Half a microsecond a tick, and it goes round after 32 ms: limit is under that. */
static unsigned long pulseIn(uint8_t pin, uint8_t level, unsigned long limit) {
    volatile uint8_t *in = _port(pin) - 2;
    uint8_t bit = _bit(pin), high = level ? bit : 0;
    TCCR1A = 0;
    TCCR1B = _BV(CS11);
    TCNT1 = 0;
    while ((*in & bit) == high)
        if (TCNT1 / 2 >= limit) return 0;
    while ((*in & bit) != high)
        if (TCNT1 / 2 >= limit) return 0;
    TCNT1 = 0;
    while ((*in & bit) == high)
        if (TCNT1 / 2 >= limit) return 0;
    return TCNT1 / 2;
}

static void shiftOut(uint8_t data, uint8_t clock, uint8_t, uint8_t value) {
    for (uint8_t i = 0; i < 8; i++, value <<= 1) {
        digitalWrite(data, value & 128);
        digitalWrite(clock, HIGH);
        digitalWrite(clock, LOW);
    }
}

/* What came in and nobody has read yet: the last 64 of it. */
static volatile uint8_t _heard[64], _came, _read;
#if JOBS
ISR(USART_RX_vect) { _heard[_came++ & 63] = UDR0; }
#endif

struct SerialPort {
    void begin() {
        UCSR0A = _BV(U2X0);
        UBRR0 = 16;
        UCSR0B = _BV(TXEN0);
#if JOBS
        UCSR0B = _BV(TXEN0) | _BV(RXEN0) | _BV(RXCIE0);
        sei();
#endif
    }
    uint8_t available() { return _came - _read; }
    int read() {
        return available() ? _heard[_read++ & 63] : -1;
    }
    void put(char one) {
        while (!(UCSR0A & _BV(UDRE0))) {}
        UDR0 = one;
    }
    void print(const __FlashStringHelper *words) {
        for (const char *at = reinterpret_cast<const char *>(words); char one = pgm_read_byte(at); at++) put(one);
    }
    void print(char one) { put(one); }
    void print(const char *words) { while (*words) put(*words++); }
    void print(long number, uint8_t base = 10) {
        char digits[12];
        uint8_t n = 0;
        if (number < 0) put('-'), number = -number;
        do digits[n++] = "0123456789ABCDEF"[number % base];
        while (number /= base);
        while (n) put(digits[--n]);
    }
    void print(int number, uint8_t base = 10) { print(long(number), base); }
    void print(double number) {
        if (number < 0) put('-'), number = -number;
        long hundredths = number * 100 + 0.5;
        print(hundredths / 100);
        put('.');
        put('0' + hundredths / 10 % 10);
        put('0' + hundredths % 10);
    }
    void flush() {}  /* It never leaves anything for later. */
    template <typename T> void println(T what) { print(what); put('\r'); put('\n'); }
    template <typename T> void println(T what, uint8_t base) { print(what, base); put('\r'); put('\n'); }
};
static SerialPort Serial;

struct TwoWire {
    bool well;
    void begin() {
        PORTC |= _BV(4) | _BV(5);
        TWBR = 72;
        TWCR = _BV(TWEN);
    }
    uint8_t go(uint8_t what) {
        TWCR = _BV(TWINT) | _BV(TWEN) | what;
        for (uint16_t n = 0; !(TWCR & _BV(TWINT)); n++)
            if (n > 20000) { TWCR = 0; TWCR = _BV(TWEN); return 0; }
        return TW_STATUS;
    }
    void beginTransmission(uint8_t address) {
        uint8_t said = go(_BV(TWSTA));
        well = said == TW_START || said == TW_REP_START;
        TWDR = address << 1;
        well = well && go(0) == TW_MT_SLA_ACK;
    }
    void write(uint8_t one) {
        TWDR = one;
        well = well && go(0) == TW_MT_DATA_ACK;
    }
    void write(const uint8_t *bytes, uint8_t count) { while (count--) write(*bytes++); }
    uint8_t endTransmission() {
        TWCR = _BV(TWINT) | _BV(TWEN) | _BV(TWSTO);
        for (uint16_t n = 0; (TWCR & _BV(TWSTO)) && n < 20000; n++) {}
        return well ? 0 : 2;
    }
    uint8_t got[8], count, next;
    /* As many as asked for, up to the eight there is room for, and none where nobody answers. */
    uint8_t requestFrom(uint8_t address, uint8_t many) {
        uint8_t said = go(_BV(TWSTA));
        count = next = 0;
        TWDR = address << 1 | 1;
        if ((said == TW_START || said == TW_REP_START) && go(0) == TW_MR_SLA_ACK)
            while (count < many && count < 8) {
                go(count + 1 < many ? _BV(TWEA) : 0);
                got[count++] = TWDR;
            }
        well = count;
        endTransmission();
        return count;
    }
    int read() { return next < count ? got[next++] : -1; }
};
static TwoWire Wire;

#define SPI_MODE0 0
struct SPISettings {
    SPISettings(uint32_t, uint8_t, uint8_t) {}
};

/* Highest bit first, at a quarter of the clock, as the core's is made to be here. */
struct SpiPort {
    void begin() {
        if (!(DDRB & _BV(2))) PORTB |= _BV(2);
        DDRB |= _BV(2);
        SPCR = _BV(SPE) | _BV(MSTR);
        DDRB |= _BV(3) | _BV(5);
    }
    void end() { SPCR = 0; }
    void beginTransaction(SPISettings) {}
    void endTransaction() {}
    uint8_t transfer(uint8_t one) {
        SPDR = one;
        while (!(SPSR & _BV(SPIF))) {}
        return SPDR;
    }
};
static SpiPort SPI;

/* As much of the SD library as a program here asks for: see tester.cpp. */
#define FILE_WRITE 1
struct File {
    uint32_t size, last;
    operator bool() const;
    void print(const char *words);
    void println(const char *words);
    void close();
};
struct SdPort {
    uint8_t cs;
    bool lost;
    bool begin(uint8_t pin);
    void end() {}
    bool exists(const char *name);
    File open(const char *name, uint8_t how);
};
static SdPort SD;

void setup();
void loop();

int main() {
    TCCR2A = _BV(WGM21);
    TCCR2B = _BV(CS22);
    OCR2A = 249;
    TIMSK2 = _BV(OCIE2A);
    sei();
    setup();
    for (;;) loop();
}
