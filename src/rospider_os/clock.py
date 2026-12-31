"""The robot's never-jumping clock. All times in messages are on it (section 11.4)."""

import ctypes
import time
from pathlib import Path

TIME_ERROR = 5
_libc = ctypes.CDLL(None)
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
        _was_set = _libc.adjtimex(ctypes.create_string_buffer(512)) not in (TIME_ERROR, -1)
    return _was_set
