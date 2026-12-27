/* The two loops an Arduino spends its time in, written the way its core compiles them: waiting
 * for a millisecond to pass, and looking at a pin that has not changed.
 *
 * PB5 (D13) changes every 5 ms while PD2 (D2) is low, and stays as it is otherwise.
 *
 * `clock_us` is timer 0's count and its overflows made into microseconds, 4 at a time. Its
 * instructions and their order are what the simulator knows a wait by. */
#include <avr/interrupt.h>
#include <avr/io.h>

volatile uint32_t overflows;

ISR(TIMER0_OVF_vect) { overflows++; }

uint32_t clock_us(void) __attribute__((naked, noinline, used));
uint32_t clock_us(void) {
    __asm__ volatile(
        "in r19, 0x3f\n cli\n"
        "lds r24, overflows\n lds r25, overflows+1\n lds r26, overflows+2\n lds r27, overflows+3\n"
        "in r18, 0x26\n sbis 0x15, 0\n rjmp 1f\n cpi r18, 0xff\n breq 1f\n"
        "adiw r24, 1\n adc r26, r1\n adc r27, r1\n"
        "1: out 0x3f, r19\n mov r27, r26\n mov r26, r25\n mov r25, r24\n eor r24, r24\n"
        "movw r22, r24\n movw r24, r26\n"
        "add r22, r18\n adc r23, r1\n adc r24, r1\n adc r25, r1\n ldi r20, 2\n"
        "2: add r22, r22\n adc r23, r23\n adc r24, r24\n adc r25, r25\n dec r20\n brne 2b\n ret\n");
}

static void wait_ms(uint32_t ms) {
    uint32_t start = clock_us();
    __asm__ volatile(
        "1: call clock_us\n"
        "sub r22, %A0\n sbc r23, %B0\n sbc r24, %C0\n sbc r25, %D0\n"
        "cpi r22, 0xe8\n sbci r23, 3\n cpc r24, r1\n cpc r25, r1\n brcs 1b\n"
        "ldi r18, 1\n sub %A1, r18\n sbc %B1, r1\n sbc %C1, r1\n sbc %D1, r1\n"
        "ldi r24, 0xe8\n add %A0, r24\n ldi r24, 3\n adc %B0, r24\n adc %C0, r1\n adc %D0, r1\n"
        "cp %A1, r1\n cpc %B1, r1\n cpc %C1, r1\n cpc %D1, r1\n brne 1b\n"
        : "+l"(start), "+l"(ms)
        :
        : "r18", "r19", "r20", "r21", "r22", "r23", "r24", "r25", "r26", "r27", "cc", "memory");
}

int main(void) {
    DDRB = _BV(PB5);
    PORTD = _BV(PD2);
    TCCR0A = _BV(WGM01) | _BV(WGM00);
    TCCR0B = _BV(CS01) | _BV(CS00);
    TIMSK0 = _BV(TOIE0);
    sei();
    for (;;) {
        while (PIND & _BV(PD2)) {}
        PINB = _BV(PB5);
        wait_ms(5);
    }
}
