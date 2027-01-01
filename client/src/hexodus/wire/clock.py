"""The robot's never-jumping clock. All times in messages are on it (section 11.4)."""

import ctypes
import math
import time
from pathlib import Path

TIME_ERROR = 5
_was_set = False


def now() -> float:
    """Seconds. The same clock as std::chrono::steady_clock in the guard."""
    return time.monotonic()


def boot_id() -> str:
    """Names this start of the computer; times of two starts are never compared."""
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()


def is_set() -> bool:
    """Whether the wall clock has been set from the network or by hand since the start of this program."""
    global _was_set
    if not _was_set:
        # adjtimex with an empty request only asks. The kernel says TIME_ERROR until somebody has set the clock.
        _was_set = ctypes.CDLL(None).adjtimex(ctypes.create_string_buffer(512)) not in (TIME_ERROR, -1)
    return _was_set


class Offset:
    """How far another computer's never-jumping clock is behind this one's, from the times in the messages it sends.

    The smallest difference seen belongs to the fastest message (section 11.4).
    """

    DRIFT = 1e-4  # seconds a second: two clocks may run apart by this much, so an old smallest one slowly gives way

    def __init__(self) -> None:
        self.seconds, self._at = math.inf, 0.0

    def heard(self, now: float, here: float) -> None:
        """A message with that `now` came when this computer's clock said `here`."""
        self.seconds = min(here - now, self.seconds + (here - self._at) * self.DRIFT)
        self._at = here

    def robot(self, here: float) -> float:
        """The other clock at a moment of this computer's."""
        return here - self.seconds
