"""python3 watchdog.py show|off: the second watchdog on the Tegra chip, set to 180 s by the starter.

Register use as in the kernel's drivers/watchdog/tegra_wdt.c. The starter uses timer 5 and watchdog 1; the kernel's own
driver uses others.
"""

import mmap
import os
import sys

TIMERS = 0x60005000
TIMER = 0x60
CONFIG, STATUS, COMMAND, UNLOCK = 0x120, 0x124, 0x128, 0x12C
DISABLE, PATTERN = 2, 0xC45A


def main(what: str) -> None:
    file = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
    registers = mmap.mmap(file, 0x1000, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=TIMERS)
    words = memoryview(registers).cast("I")  # one access of 32 bits each, as the chip wants it
    if what == "off":
        words[UNLOCK // 4] = PATTERN
        words[COMMAND // 4] = DISABLE
        words[TIMER // 4] = 0
    print(*(f"{name}={words[at // 4]:#x}" for name, at in (("timer", TIMER), ("config", CONFIG), ("status", STATUS))))


if __name__ == "__main__":
    if sys.argv[1:] not in (["show"], ["off"]):
        sys.exit(__doc__)
    main(sys.argv[1])
