# Programs for the simulated ATmega328P and ATtiny85

What `tests/test_avr.py`, `tests/test_simchip.py`, `tests/test_simpanel.py`,
`tests/test_simwire.py`, `tests/test_simknob.py`, `tests/test_simserial.py`,
`tests/test_simpixels.py`, `tests/test_simi2c.py`, `tests/test_simports.py`,
`tests/test_simremote.py`, `tests/test_simscreens.py`, `tests/test_simboards.py`,
`tests/test_simfeel.py`, `tests/test_attiny.py`, `tests/test_simcards.py`, `tests/test_simplayer.py`, `tests/test_simradio.py`, `tests/test_simair.py`, `tests/test_simuart.py`, `tests/test_simpulse.py`, `tests/test_simorient.py` and `tests/test_simsd.py` run. Each
`.hex` is the `.c` beside it, built with avr-gcc 7.3.0 and avr-libc 2.0.0 as the Arduino AVR
core 1.8.6 installs them:

```sh
avr-gcc -mmcu=atmega328p -DF_CPU=16000000UL -std=gnu11 -Os -Wall -o blink.elf blink.c -lm
avr-objcopy -O ihex -R .eeprom blink.elf blink.hex
```

`tiny.c` and `own.c` are for an ATtiny85, so their first line has `-mmcu=attiny85 -DF_CPU=8000000UL`.

They are plain C on purpose. A sketch built in the Arduino IDE has the Arduino core in it, which
is LGPL-2.1; these have only avr-libc (a modified BSD licence, © its authors, see
<https://github.com/avrdudes/avr-libc/blob/main/LICENSE>) and libgcc (GPL with the GCC Runtime
Library Exception) linked in. The `.c` files are this project's own, under its own licence.

`wait.c` is the exception in one thing: its two assembly blocks are the instructions the core's
`micros` and `delay` compile to, in that order, because that is what the simulator recognises a
wait by. Nothing of the core is linked into `wait.hex`.
