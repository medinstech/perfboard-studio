"""Parts people look for that the library does not have, and which of its own do that job.

"S9013" is in every kit a beginner buys and "AO3400" in every parts list, and both found nothing
at all: an empty list says that the program cannot do it, where a part it has does the same.
``catalog.not_offered`` asks here last. A table and a lookup, over nothing.
"""

from __future__ import annotations

import re

SAME = ("It is not in the Library, and these do the same job. If you have that one itself, compare its pins with the ones "
        "drawn here first.")
SMALL = "It is a surface-mount part, too small for this board's holes. These do its job."
LARGE = "It is made for more current than a board like this one carries. These do its job for less."
WIDER = ("It has the same pins with a larger glass. Draw one of these: the program is told the size, 20 letters in 4 rows.")
MAINS = ("It works on mains voltage, and that does not belong on a perfboard. A ready-made relay module keeps it away from "
         "your circuit.")
MADE = ("A transformer stays off the board: its low voltage side comes in on a terminal. One of the ready circuits makes "
        "5 V of it.")
UNO = "An Arduino Uno does not go into a board's holes. A Nano has the same chip and runs the same program."
DELAYED = ("Its kind of delay chip is no longer made and is often sold as a copy. This one delays too, with a circuit of its "
           "own: draw that and not the old one's.")
GERMANIUM = ("Germanium transistors are no longer made, and are sold used and unlike one another. Silicon ones work in their "
             "place with other resistors, and sound harder.")
FACED = "Make it yourself: an LED and a photoresistor face to face in a piece of black tubing are one."
TURNED = "This motor stays off the board. One of these drivers turns it, and its wires go to the driver's pins."

#: (the names somebody types, why not, the catalog ids that do it). A name is letters and digits
#: only. One with a digit in it is found with the letters a maker puts after it too: "BC546B".
_TABLE: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    # Transistors.
    ("bc546 bc107 bc108 bc109", SAME, ("bc547",)),
    ("ac125 ac126 ac128 ac188 oc44 oc71 oc72 oc75 oc76 oc81 2n404 2n1308 nkt275 germanium germaniumtransistor germanyum "
     "germanyumtransistor", GERMANIUM, ("2n3906", "2n5088")),
    ("2n5458 2n5459 2n5484 2n5485 2n5486 2n3819 bf244 bf245 j310 j309 2sk30 2sk117 2sk170 2sk246 k30a k117 k170",
     SAME, ("2n5457", "mpf102", "j201")),
    ("j111 j112", SAME, ("j113",)),
    ("j202", SAME, ("j201", "2n5457")),
    ("bc556 bc559", SAME, ("bc557", "bc558")),
    ("bc639", SAME, ("bc337",)),
    ("s9014 ss9014 c9014 s9018 ss9018", SAME, ("bc547", "2n3904")),
    ("s9015 ss9015", SAME, ("bc557", "2n3906")),
    ("s9013 ss9013", SAME, ("s8050", "bc337")),
    ("s9012 ss9012", SAME, ("s8550", "bc327")),
    ("tip142", SAME, ("tip122",)),
    ("irf530", SAME, ("irf540n",)),
    ("irfz34", SAME, ("irfz44n",)),
    ("irlz34 irlz24 irl540 irl530 irlb8721", SAME, ("irlz44n",)),
    ("ao3400 si2302 2n7002", SMALL, ("irlz44n", "2n7000")),
    ("ao3401 si2301", SMALL, ("irf9540n",)),
    ("2n3055 tip3055", LARGE, ("tip41c", "irlz44n")),
    # Diodes.
    ("1n4002 1n4003 1n4005 1n4006", SAME, ("1n4007",)),
    ("1n5400 1n5401 1n5402 1n5404 1n5406", SAME, ("1n5408",)),
    ("fr107 fr207", SAME, ("uf4007",)),
    ("1n914 ba282 ba283", SAME, ("1n4148",)),
    ("1n5817 1n5818", SAME, ("1n5819",)),
    ("1n5820 1n5821", SAME, ("1n5822",)),
    ("ss34", SMALL, ("1n5822",)),
    ("bat41 bat42 bat43 bat46 bat48 1n34 1n60 1n270 oa90 oa91 oa95 aa113 germaniumdiode germanyumdiyot", SAME, ("bat85",)),
    ("vactrol vtl5c3 vtl5c1 nsl32 nsl32sr3 ldropto", FACED, ("led-5mm", "gl5528")),
    ("bpw34 bpw21 photodiode fotodiyot fototransistor", SAME, ("gl5528", "sparkfun-temt6000")),
    # Supplies.
    ("7806 7815 7818 7824", SAME, ("lm317t",)),
    ("lm338 lm350", LARGE, ("lm317t", "lm2596-module")),
    ("ld33v", SAME, ("ld1117v33",)),
    ("mcp1702 ht7333 ht7833", SAME, ("mcp1700-3302", "ld1117v33")),
    ("mp1584 mini360 xl4015", SAME, ("lm2596-module",)),
    ("mikrousb", SAME, ("usb-c-panel",)),
    ("trafo transformer transformator", MADE, ("power-terminal-2", "db107")),
    ("triyak triac diyak diac tristor thyristor bt136 bt137 bta16 moc3021 moc3041 moc3063 varistor ssr solidstaterelay katihalrolesi", MAINS,
     ("relay-module-1ch", "relay-module-2ch")),
    # Chips.
    ("tl062 lf353 4558 rc4558 jrc4558 njm4558 lm4558 ba4558 4559 rc4559", SAME, ("tl072", "tl082")),
    ("mn3007 mn3207 mn3005 mn3205 mn3008 mn3101 mn3102 bl3207 bl3102 v3207 v3102 v3205 mn3009 sad1024 bbd",
     DELAYED, ("pt2399",)),
    ("tl064", SAME, ("tl074",)),
    ("opa2134 opa2604", SAME, ("ne5532", "tl072")),
    ("tda2030 tda2050 lm1875", LARGE, ("lm386", "adafruit-max98357")),
    ("cd4049", SAME, ("cd4069", "74hc04")),
    ("cd4050", SAME, ("sparkfun-logic-level-converter",)),
    ("lf351 op07 ca3140 lm308 op27 opa134", SAME, ("tl071", "tl081")),
    ("ne5534 lm833", SAME, ("ne5532",)),
    ("lm2904 lm1458 mcp6002 mcp602", SAME, ("lm358",)),
    ("lm2902", SAME, ("lm324",)),
    ("lm2903", SAME, ("lm393",)),
    ("lm2901", SAME, ("lm339",)),
    ("pam8403 tda2822", SAME, ("lm386", "adafruit-max98357")),
    ("6n138 6n139", SAME, ("6n137", "pc817")),
    ("tlp521 el817 ltv817", SAME, ("pc817",)),
    ("4n36 4n37 cny17", SAME, ("4n35",)),
    ("cd4020 cd4024", SAME, ("cd4040",)),
    ("24c02 24c04 24c08 24c16 24c32 24c64 at24c02 at24c04 at24c08 at24c16 at24c32 at24c64", SAME, ("24lc256",)),
    ("pcf8591", SAME, ("adafruit-ads1115", "mcp3008")),
    ("pcf8575", SAME, ("mcp23017", "pcf8574")),
    ("ds1302 pcf8563 pcf8523", SAME, ("ds3231-rtc", "ds1307-tiny-rtc")),
    # Boards and modules.
    ("arduinouno uno unor3 arduinounor3", UNO, ("arduino-nano",)),
    ("leonardo arduinoleonardo", SAME, ("sparkfun-pro-micro",)),
    ("nanoevery nano33 nano33iot nano33ble", SAME, ("arduino-nano",)),
    ("rp2040zero", SAME, ("seeed-xiao-rp2040", "raspberry-pi-pico")),
    ("esp32c3supermini c3supermini", SAME, ("seeed-xiao-esp32c3", "esp32-c3-devkitm-1")),
    ("blackpill", SAME, ("blue-pill",)),
    ("digispark", SAME, ("attiny85",)),
    ("tmc2208 tmc2225 tmc2130", SAME, ("adafruit-tmc2209", "pololu-a4988")),
    ("l9110 mx1508", SAME, ("pololu-drv8833", "sparkfun-tb6612fng")),
    ("nema17 nema23", TURNED, ("pololu-a4988", "adafruit-tmc2209")),
    ("jgb37 jga25 n20motor ga12n20", TURNED, ("sparkfun-tb6612fng", "pololu-drv8833")),
    ("reduktorlumotor dislimotor gearmotor gearedmotor sarimotor", SAME, ("dc-motor-130",)),
    ("tm1638", SAME, ("tm1637-display", "max7219-matrix")),
    ("lcd2004 2004a 20x4", WIDER, ("lcd-1602-i2c", "lcd-1602")),
    ("ht16k33", SAME, ("max7219-matrix",)),
    ("sh1107 ssd1309", SAME, ("sh1106-i2c-vcc-gnd", "ssd1306-i2c-gnd-vcc")),
    ("sk6812 apa102", SAME, ("ws2812b-strip",)),
    ("keypad4x3 4x3 keypad3x4 3x4", SAME, ("keypad-4x4",)),
    ("ttp229", SAME, ("adafruit-mpr121", "keypad-4x4")),
    ("pn532", SAME, ("rc522-module",)),
    ("sx1278 sx1276 ra02", SAME, ("adafruit-rfm9x-lora",)),
    ("inmp441 ics43434", SAME, ("adafruit-max9814", "adafruit-max4466")),
    # Sensors.
    ("jsnsr04t us100 rcwl1601 sr04t", SAME, ("hc-sr04",)),
    ("rcwl0516 rcwl", SAME, ("hc-sr501",)),
    ("dht21 am2301", SAME, ("dht22",)),
    ("sht30 sht35 sht21 htu21 si7021", SAME, ("adafruit-sht31", "adafruit-aht20")),
    ("scd30 mhz19", SAME, ("adafruit-scd4x",)),
    ("bmp180 bmp085", SAME, ("gy-bmp280", "adafruit-bmp280")),
    ("bme680 bme688", SAME, ("gy-bme280", "adafruit-ccs811")),
    ("ina226 ina260", SAME, ("adafruit-ina219",)),
    ("veml7700 tsl2561 tsl2591 max44009", SAME, ("adafruit-bh1750",)),
    ("mpu9250 mpu6500 icm20948", SAME, ("gy-521", "adafruit-bno055")),
    ("adxl335", SAME, ("adafruit-adxl345",)),
)

_BY_NAME: dict[str, tuple[str, tuple[str, ...]]] = {
    name: (why, ids) for names, why, ids in _TABLE for name in names.split()}
NAMES: tuple[str, ...] = tuple(_BY_NAME)
REASONS: frozenset[str] = frozenset(why for _, why, _ in _TABLE)
_LETTERS = str.maketrans("ığüşöçâîû", "igusocaiu")


def instead_of(query: str) -> tuple[str, tuple[str, ...]] | None:
    """Why the library has nothing called ``query`` and what to take for it: the whole of what
    is typed, or a word of it with a number in it ("S9013 transistor")."""
    typed = query.replace("İ", "i").lower().translate(_LETTERS)
    words = [word for word in (re.sub(r"[\W_]+", "", one) for one in typed.split()) if re.search(r"\d", word)]
    for name in (re.sub(r"[\W_]+", "", typed), *words):
        if name in _BY_NAME:
            return _BY_NAME[name]
        bare = re.sub(r"[a-z]{1,3}$", "", name)
        if re.search(r"\d", bare) and bare in _BY_NAME:
            return _BY_NAME[bare]
    return None
