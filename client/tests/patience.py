"""Waiting in tests: for something that happens, never for a number of seconds that must be enough."""

import asyncio
import contextlib
import inspect
import threading
import time
from collections.abc import Callable, Generator
from typing import Any

# Seconds after which a test that still waits has failed: the only limit in all tests (tests/test_steady.py). It says
# nothing about the robot and only ends a hang.
HANG = 900.0
ROUND = 1 / 30  # seconds of the guard


def until(done: Callable[[], object], what: Callable[[], object] = str, every: float = 0.01) -> Any:
    """What it found. `every`: more seconds for a question that costs much, such as one to the web program."""
    end = time.monotonic() + HANG
    while not (found := done()):
        assert time.monotonic() < end, f"it did not happen: {what()}"
        time.sleep(every)
    return found


async def happens(done: Callable[[], Any]) -> Any:
    """`until` for tests with a loop of asyncio. `done` may be a coroutine function, too."""
    async with asyncio.timeout(HANG):
        while True:
            found = done()
            if found := await found if inspect.isawaitable(found) else found:
                return found
            await asyncio.sleep(0.01)


def passed(teller: Any, seconds: float) -> Callable[[], bool]:
    """Whether the guard went on for so long since this call, as `teller.state` says. Counted in its rounds: on a
    computer that is late, they are late too, and so is all that the robot does meanwhile."""
    left, last = seconds / ROUND, teller.state.get("round", 0)

    def over() -> bool:
        nonlocal left, last
        now = teller.state.get("round", 0)
        left -= now - last if now >= last else now  # a guard that was started again counts from the beginning
        last = now
        return left <= 0

    return over


def pause(teller: Any, seconds: float) -> None:
    until(passed(teller, seconds))


@contextlib.contextmanager
def meanwhile(do: Callable[[], object]) -> Generator[None]:
    """Beside what the test does. It waits itself for the moment that it needs."""
    thread = threading.Thread(target=do)
    thread.start()
    try:
        yield
    finally:
        thread.join()
