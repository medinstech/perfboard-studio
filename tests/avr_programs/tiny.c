/* For an ATtiny85 at 8 MHz: what its programs do that an ATmega328P's do not. It is a master on
 * I2C by the USI, with SDA on PB0 and SCL on PB2, the way Atmel's note AVR310 describes it, and
 * keeps what it finds in its EEPROM, a byte each:
 *   0  0 where 0x68 answered its address and register 0, 1 where nobody did;
 *   1  its registers 0 to 6;
 *   8  0 where 0x20 took a byte of 0x0F, and 9 the same for 0x33;
 *   10 what 0x20 then reads;
 *   11 the upper eight bits of what is on PB3, by the ADC.
 * Then PB1 is a quarter of a PWM by the first timer and PB4 three quarters by the second, for
 * 40 ms by the first timer's overflows, and the chip sleeps with its clocks stopped until PB3
 * moves. Each time it does, PB4 is turned over. */
#include <avr/eeprom.h>
#include <avr/interrupt.h>
#include <avr/io.h>
#include <avr/sleep.h>
#include <util/delay.h>

#define SDA _BV(PB0)
#define SCL _BV(PB2)
#define HOW (_BV(USIWM1) | _BV(USICS1) | _BV(USICLK))

static volatile uint8_t overflows;

ISR(TIMER0_OVF_vect) { overflows++; }
ISR(PCINT0_vect) { PINB = _BV(PB4); }

static uint8_t clock(uint8_t ticks) {
    uint8_t came;
    USISR = _BV(USISIF) | _BV(USIOIF) | _BV(USIPF) | _BV(USIDC) | (16 - ticks);
    do {
        _delay_us(5);
        USICR = HOW | _BV(USITC);
        while (!(PINB & SCL)) {}
        _delay_us(4);
        USICR = HOW | _BV(USITC);
    } while (!(USISR & _BV(USIOIF)));
    _delay_us(5);
    came = USIDR;
    USIDR = 0xFF;
    DDRB |= SDA;
    return came;
}

static uint8_t start(uint8_t what) {
    PORTB |= SCL;
    while (!(PINB & SCL)) {}
    _delay_us(5);
    PORTB &= ~SDA;
    _delay_us(4);
    PORTB &= ~SCL;
    PORTB |= SDA;
    if (!(USISR & _BV(USISIF))) return 2;
    USIDR = what;
    clock(16);
    DDRB &= ~SDA;
    return clock(2) & 1;
}

static uint8_t give(uint8_t what) {
    PORTB &= ~SCL;
    USIDR = what;
    clock(16);
    DDRB &= ~SDA;
    return clock(2) & 1;
}

static uint8_t take(uint8_t last) {
    uint8_t came;
    DDRB &= ~SDA;
    came = clock(16);
    USIDR = last ? 0xFF : 0x00;
    clock(2);
    return came;
}

static void stop(void) {
    PORTB &= ~SDA;
    PORTB |= SCL;
    while (!(PINB & SCL)) {}
    _delay_us(4);
    PORTB |= SDA;
    _delay_us(5);
}

int main(void) {
    uint8_t found[12];
    PORTB = SDA | SCL;
    USIDR = 0xFF;
    USICR = HOW;
    USISR = 0xF0;
    DDRB = SDA | SCL;
    _delay_ms(2);

    found[0] = start(0x68 << 1);
    found[0] |= give(0x00);
    start(0x68 << 1 | 1);
    for (uint8_t k = 0; k < 7; k++) found[1 + k] = take(k == 6);
    stop();
    found[8] = start(0x20 << 1);
    found[8] |= give(0x0F);
    stop();
    found[9] = start(0x33 << 1);
    stop();
    _delay_ms(3);
    start(0x20 << 1 | 1);
    found[10] = take(1);
    stop();

    ADMUX = _BV(ADLAR) | 3;
    ADCSRA = _BV(ADEN) | _BV(ADPS2) | _BV(ADPS1);
    ADCSRA |= _BV(ADSC);
    while (ADCSRA & _BV(ADSC)) {}
    found[11] = ADCH;
    ADCSRA = 0;
    eeprom_write_block(found, 0, sizeof found);

    DDRB |= _BV(PB1) | _BV(PB4);
    OCR0B = 63;
    TCCR0A = _BV(COM0B1) | _BV(WGM01) | _BV(WGM00);
    TCCR0B = _BV(CS01);
    TIMSK = _BV(TOIE0);
    OCR1C = 199;
    OCR1B = 149;
    GTCCR = _BV(PWM1B) | _BV(COM1B1);
    TCCR1 = _BV(CTC1) | _BV(CS12);
    sei();
    while (overflows < 156) {}

    TCCR0A = TCCR0B = TIMSK = GTCCR = TCCR1 = 0;
    PORTB &= ~(_BV(PB1) | _BV(PB4));
    PCMSK = _BV(PCINT3);
    GIMSK = _BV(PCIE);
    set_sleep_mode(SLEEP_MODE_PWR_DOWN);
    for (;;) sleep_mode();
}
