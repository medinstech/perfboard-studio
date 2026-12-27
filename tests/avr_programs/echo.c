/* Says "hi" on the ATmega328P's own serial port and then says back whatever comes, small letters
 * made large, for what a module on D0 and D1 hears and says. 9600 baud, or 38400 with PD2 at
 * ground. */
#include <avr/io.h>
#include <util/delay.h>

static void say(char c) { while (!(UCSR0A & _BV(UDRE0))) {} UDR0 = c; }

int main(void) {
    PORTD = _BV(PD2);
    _delay_ms(1);
    UBRR0 = PIND & _BV(PD2) ? 103 : 25;
    UCSR0B = _BV(TXEN0) | _BV(RXEN0);
    _delay_ms(5);
    say('h');
    say('i');
    say('\n');
    for (;;) {
        char c;
        while (!(UCSR0A & _BV(RXC0))) {}
        c = UDR0;
        say(c >= 'a' && c <= 'z' ? c - 32 : c);
    }
}
