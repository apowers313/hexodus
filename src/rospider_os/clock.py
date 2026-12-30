"""The robot's never-jumping clock. All times in messages are on it (section 11.4)."""

import time
from pathlib import Path


def now() -> float:
    """Seconds. The same clock as std::chrono::steady_clock in the guard."""
    return time.monotonic()


def boot_id() -> str:
    """Names this start of the computer; times of two starts are never compared."""
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
