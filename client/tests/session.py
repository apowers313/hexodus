"""For all tests: they run in simulated time (tests/simulated_time/README.md)."""

import os
import shlex
import signal
import sys
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from _pytest import timing

PROGRAM = Path(__file__).parents[2] / "build/dev/tests/simulated_time/simulated-time"

REAL = 11  # CLOCK_TAI of Linux, which simulated time leaves alone
# A run that a script started in the background ignores Ctrl-C, and so would every program that a test starts.
signal.signal(signal.SIGINT, signal.default_int_handler)


def _idle(is_so: bool) -> None:
    """While no test is under way it is no wonder that the time stands still: the conductor does not tell it then."""
    if os.environ["SIMULATED_TIME"] == "no":  # these tests keep the real clock
        return
    with Path(os.environ["SIMULATED_TIME"]).open("r+b") as shared:
        shared.write(bytes([is_so]))  # the first thing in tests/simulated_time/shared.hpp


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol() -> Generator[None, object, object]:
    _idle(False)
    try:
        return (yield)
    finally:
        _idle(True)


def pytest_configure(config: pytest.Config) -> None:
    """Starts this run of pytest once more, below the program that moves the time. With `-n` each of the runs side by
    side gets such a program and so a clock of its own: none waits for the work of another."""
    if "SIMULATED_TIME" in os.environ:
        # What pytest says of itself, "passed in 9 s" and --durations, is real: else nobody finds out what is slow.
        timing.perf_counter = lambda: time.clock_gettime(REAL)
        _idle(True)
        return
    if not PROGRAM.is_file():
        raise pytest.UsageError(f"{PROGRAM} is missing: tools/check python builds it, and then runs the tests")
    # Libraries that compute would else start a thread for each processor, and the conductor looks at every thread.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    if config.getoption("tx", None):
        config.option.tx = [f"popen//python={shlex.join([str(PROGRAM), sys.executable])}"] * len(config.option.tx)
        return
    capture: Any = config.pluginmanager.getplugin("capturemanager")
    if capture:
        capture.stop_global_capturing()  # else it would write into the files of this run
    os.execv(PROGRAM, [str(PROGRAM), sys.executable, *sys.orig_argv[1:]])
