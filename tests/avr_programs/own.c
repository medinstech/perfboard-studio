/* For an ATtiny85 at 8 MHz: what the libraries people use with one do, found by running them.
 * It reads which chip it is out of the row beside its flash, as ATTinyCore does to set its
 * oscillator, and looks for the flag of a stop after one, as TinyWireM does. In its EEPROM:
 *   0  the three bytes of its signature;
 *   3  1 where a start raised USISIF and not USIPF;
 *   4  1 where a stop raised USIPF. */
#include <avr/boot.h>
#include <avr/eeprom.h>
#include <avr/io.h>
#include <util/delay.h>

#ifndef SIGRD
#define SIGRD 5  /* avr-libc leaves it out for this chip */
#endif
#define SDA _BV(PB0)
#define SCL _BV(PB2)

int main(void) {
    uint8_t k, how;
    for (k = 0; k < 3; k++) eeprom_write_byte((uint8_t *)(uint16_t)k, boot_signature_byte_get(2 * k));
    PORTB = SDA | SCL;
    DDRB = SDA | SCL;
    USIDR = 0xFF;
    USICR = _BV(USIWM1) | _BV(USICS1) | _BV(USICLK);
    USISR = _BV(USISIF) | _BV(USIOIF) | _BV(USIPF) | _BV(USIDC);
    _delay_us(10);
    PORTB &= ~SDA;
    _delay_us(10);
    how = USISR;
    eeprom_write_byte((uint8_t *)3, (how & _BV(USISIF)) && !(how & _BV(USIPF)));
    PORTB &= ~SCL;
    USISR = _BV(USISIF) | _BV(USIPF);
    _delay_us(10);
    PORTB |= SCL;
    _delay_us(10);
    PORTB |= SDA;
    _delay_us(10);
    eeprom_write_byte((uint8_t *)4, !!(USISR & _BV(USIPF)));
    for (;;) {}
}
