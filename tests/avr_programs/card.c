/* A micro SD card on an ATmega328P's SPI port, its CS on PB2, spoken to as the SD Association's
 * specification has it for SPI. It wakes the card, says on the serial port how it answered
 * ("0 1 0 C0": to CMD0, its second word to CMD8, to ACMD41 and to CMD58), makes a file HELLO.TXT
 * of five bytes in the root folder of the empty card by hand, and reads its first block back. */
#include <avr/io.h>
#include <util/delay.h>

/* Where the tables and the files begin on this one card: its partition is at 8192. */
#define TABLE 14494UL
#define ROOT 16384UL

static unsigned char block[512];

static void say(char c) { while (!(UCSR0A & _BV(UDRE0))) {} UDR0 = c; }
static void hex(unsigned char b) {
    say("0123456789ABCDEF"[b >> 4]);
    say("0123456789ABCDEF"[b & 15]);
    say(' ');
}

static unsigned char swap(unsigned char b) { SPDR = b; while (!(SPSR & _BV(SPIF))) {} return SPDR; }
static unsigned char order(unsigned char command, unsigned long argument, unsigned char check) {
    unsigned char back, tries = 0;
    PORTB &= ~_BV(PB2);
    while (swap(0xFF) != 0xFF) {}
    swap(command | 0x40);
    swap(argument >> 24);
    swap(argument >> 16);
    swap(argument >> 8);
    swap(argument);
    swap(check);
    do back = swap(0xFF); while (back & 0x80 && ++tries);
    return back;
}
static void over(void) { PORTB |= _BV(PB2); swap(0xFF); }

static void put(unsigned long where) {
    order(24, where, 0xFF);
    swap(0xFE);
    for (unsigned int k = 0; k < 512; k++) swap(block[k]);
    swap(0xFF);
    swap(0xFF);
    hex(swap(0xFF) & 0x1F);
    while (swap(0xFF) != 0xFF) {}
    over();
}
static void get(unsigned long where) {
    order(17, where, 0xFF);
    while (swap(0xFF) != 0xFE) {}
    for (unsigned int k = 0; k < 512; k++) block[k] = swap(0xFF);
    swap(0xFF);
    swap(0xFF);
    over();
}
static void clear(void) { for (unsigned int k = 0; k < 512; k++) block[k] = 0; }

int main(void) {
    static const char NAME[] = "HELLO   TXT", TEXT[] = "hello";
    unsigned char back;
    UBRR0 = 0;
    UCSR0B = _BV(TXEN0);
    PORTB = _BV(PB2);
    DDRB = _BV(PB2) | _BV(PB3) | _BV(PB5);
    SPCR = _BV(SPE) | _BV(MSTR);
    for (unsigned char k = 0; k < 10; k++) swap(0xFF);
    hex(order(0, 0, 0x95));
    over();
    order(8, 0x1AA, 0x87);
    for (unsigned char k = 0; k < 4; k++) back = swap(0xFF);
    hex(back);
    over();
    do {
        order(55, 0, 0xFF);
        over();
        back = order(41, 0x40000000, 0xFF);
        over();
    } while (back);
    hex(back);
    order(58, 0, 0xFF);
    hex(swap(0xFF));
    over();

    get(TABLE);
    for (unsigned char k = 0; k < 4; k++) block[12 + k] = k < 3 ? 0xFF : 0x0F;
    put(TABLE);
    clear();
    for (unsigned char k = 0; k < 11; k++) block[k] = NAME[k];
    block[11] = 0x20;
    block[26] = 3;
    block[28] = 5;
    put(ROOT);
    clear();
    for (unsigned char k = 0; k < 5; k++) block[k] = TEXT[k];
    put(ROOT + 64);
    clear();
    get(ROOT + 64);
    for (unsigned char k = 0; k < 5; k++) say(block[k]);
    for (;;) {}
}
