/* The voltage on A0 sets the PWM on D9; a button from D2 to ground lights D13. Every byte
 * that comes in on the serial port goes back out one higher. */
#include <avr/io.h>

int main(void) {
    DDRB = _BV(PB5) | _BV(PB1);
    PORTD = _BV(PD2);
    TCCR1A = _BV(COM1A1) | _BV(WGM10); /* 8-bit fast PWM, 976.6 Hz */
    TCCR1B = _BV(WGM12) | _BV(CS11) | _BV(CS10);
    ADMUX = _BV(REFS0);
    ADCSRA = _BV(ADEN) | 7;
    UBRR0L = 103;
    UCSR0B = _BV(TXEN0) | _BV(RXEN0);
    for (;;) {
        ADCSRA |= _BV(ADSC);
        while (ADCSRA & _BV(ADSC)) {}
        OCR1A = ADC >> 2;
        if (PIND & _BV(PD2)) PORTB &= ~_BV(PB5);
        else PORTB |= _BV(PB5);
        if (UCSR0A & _BV(RXC0)) UDR0 = UDR0 + 1;
    }
}
