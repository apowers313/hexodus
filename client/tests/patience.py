"""Waiting in tests: for something that happens, never for a number of seconds that must be enough."""

import time
from collections.abc import Callable

HANG = 60.0  # seconds after which a test that waits has failed. It only ends a hang, however slow the computer is.


def until(done: Callable[[], object], seconds: float = HANG) -> None:
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "it did not happen"
        time.sleep(0.01)
