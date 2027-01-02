"""Time stands still while anybody works or a message is on its way, and goes on at once when all wait."""

import asyncio
import os
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import tty
from pathlib import Path

import pytest
from _pytest import timing

from patience import HANG
from session import PROGRAM

SOON = 1e-4  # seconds: real programs and the kernel need longer than this for every answer below
ANSWERS = "import os, sys\nwhile data := os.read({0}, 100): sum(range(20_000)); os.write({1}, data)"


def _ends(kind: str) -> tuple[int, int]:
    """Two ends of a line of this kind."""
    if kind == "terminal":
        ours, theirs = os.openpty()
        tty.setraw(theirs)
        return ours, theirs
    if kind == "unix":
        pair = socket.socketpair()
    else:
        with socket.create_server(("127.0.0.1", 0)) as listener:
            near = socket.create_connection(listener.getsockname())
            pair = near, listener.accept()[0]
            near.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return pair[0].detach(), pair[1].detach()


@pytest.mark.parametrize("kind", ["terminal", "unix", "network"])
def test_an_answer_is_never_overtaken_by_the_time(kind: str) -> None:
    ours, theirs = _ends(kind)
    command = [sys.executable, "-c", ANSWERS.format(theirs, theirs)]
    with subprocess.Popen(command, pass_fds=[theirs]) as program:
        try:
            for i in range(1000):
                os.write(ours, b"%d" % i)
                assert select.select([ours], [], [], SOON)[0], f"answer {i} came too late"
                assert os.read(ours, 100) == b"%d" % i
        finally:
            program.kill()
    os.close(ours)
    os.close(theirs)


def test_starting_a_program_takes_no_time() -> None:
    for _ in range(20):
        begun = time.monotonic()
        with subprocess.Popen([sys.executable, "-c", "print(1)"], stdout=subprocess.PIPE) as program:
            assert program.stdout
            assert select.select([program.stdout], [], [], 0.05)[0]
        passed = time.monotonic() - begun
        assert passed < 0.05


def test_all_ways_to_wait_end_at_their_moment() -> None:
    lock = threading.Lock()
    lock.acquire()

    async def loop() -> None:
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(1000):
                await asyncio.Event().wait()

    for wait in (
        lambda: time.sleep(1000),
        lambda: select.select([], [], [], 1000),
        lambda: select.poll().poll(1_000_000),
        lambda: lock.acquire(timeout=1000),
        lambda: asyncio.run(loop()),
        lambda: subprocess.run(["sleep", "1000"], check=True),
    ):
        begun, wall = time.monotonic(), time.time()
        wait()
        assert time.monotonic() - begun == pytest.approx(1000, abs=0.1)
        assert time.time() - wall == pytest.approx(1000, abs=0.1)


def test_pytest_tells_real_seconds() -> None:
    """Else its --durations and "passed in" hide what is slow."""
    begun = timing.perf_counter()
    time.sleep(1e6)
    assert timing.perf_counter() - begun < HANG


def test_time_goes_on_past_a_program_that_was_stopped() -> None:
    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"]) as program:
        time.sleep(1)  # it sleeps now
        os.kill(program.pid, signal.SIGSTOP)
        time.sleep(100)
        assert program.poll() is None
        begun = time.monotonic()
        os.kill(program.pid, signal.SIGCONT)
        assert program.wait() == 0
        assert time.monotonic() - begun == pytest.approx(0, abs=0.1)


def test_nobody_is_overlooked_while_others_end() -> None:
    """The kernel's list of threads may lack one that lives while another one ends."""
    slept: list[float] = []

    def sleeper() -> None:
        for _ in range(2000):
            begun = time.monotonic()
            time.sleep(0.001)
            slept.append(time.monotonic() - begun)

    def short() -> None:
        for _ in range(50):
            threads = [threading.Thread(target=time.sleep, args=(0.001 * i,)) for i in range(20)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

    # The one that is overlooked is behind those that end.
    threads = [threading.Thread(target=run, daemon=True) for run in (short, short, sleeper, sleeper)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(1000)
        assert not thread.is_alive()
    assert max(slept) < 0.01


BESIDE = """
import time
ours = time.monotonic()
time.sleep(0.5)
sum(range(3_000_000))  # work: our clock waits for it
time.sleep(0.5)
print(time.monotonic() - ours, float(open("/proc/uptime").read().split()[0]))
"""


def test_beside_the_real_clock_it_waits_and_is_never_ahead() -> None:
    outside = {name: value for name, value in os.environ.items() if name not in ("LD_PRELOAD", "SIMULATED_TIME")}
    command = [str(PROGRAM), "--beside-real", sys.executable, "-c", BESIDE]
    # From before its start: what it is behind since then, because a slow computer needs long for that, it may catch up.
    begun = float(Path("/proc/uptime").read_text().split()[0])
    said = subprocess.run(command, env=outside, capture_output=True, text=True, check=True).stdout
    ours, now = map(float, said.split())
    assert ours == pytest.approx(1.0, abs=0.001)
    assert now - begun >= ours - 0.01
