"""Time stands still while anybody works or a message is on its way, and goes on at once when all wait."""

import asyncio
import ctypes
import errno
import os
import select
import signal
import socket
import struct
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


def _outside() -> dict[str, str]:
    """The environment for a program with the real clock."""
    return {name: value for name, value in os.environ.items() if name not in ("LD_PRELOAD", "SIMULATED_TIME")}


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


def test_rust_waits_by_this_clock() -> None:
    """Its library asks the kernel itself to wait for a change of a number: until a moment, or for so long."""
    system, number, futex = (
        ctypes.CDLL(None, use_errno=True),
        ctypes.c_int(7),
        202 if os.uname().machine == "x86_64" else 98,
    )
    private, until, wakes = 128, 9, 1

    def wait(kind: int, nanoseconds: int) -> tuple[int, int]:
        end = (ctypes.c_long * 2)(*divmod(nanoseconds, 10**9))
        return system.syscall(futex, ctypes.byref(number), kind | private, 7, end, None, -1), ctypes.get_errno()

    for kind, end in ((until, time.monotonic_ns() + 1000 * 10**9), (0, 1000 * 10**9)):
        begun = time.monotonic()
        assert wait(kind, end) == (-1, errno.ETIMEDOUT)
        assert time.monotonic() - begun == pytest.approx(1000, abs=0.1)

    wake = threading.Timer(5, lambda: system.syscall(futex, ctypes.byref(number), wakes | private, 1))
    begun = time.monotonic()
    wake.start()
    assert wait(until, time.monotonic_ns() + 1000 * 10**9)[0] == 0
    assert time.monotonic() - begun == pytest.approx(5, abs=0.1)
    wake.join()


def test_a_moment_comes_for_a_program_that_refuses_all_signals() -> None:
    code = "import signal, time; signal.pthread_sigmask(signal.SIG_SETMASK, signal.valid_signals()); time.sleep(5)"
    begun = time.monotonic()
    subprocess.run([sys.executable, "-c", code], check=True, timeout=HANG)
    assert 5 <= time.monotonic() - begun < 5.1


def test_a_library_that_begins_before_the_program_has_the_clock_already() -> None:
    time.sleep(1000)  # now both clocks differ
    begun = time.monotonic()
    early = {"LD_PRELOAD": f"{os.environ['LD_PRELOAD']}:{PROGRAM.parent / 'libbegins_early.so'}"}
    told = subprocess.run(["true"], env=os.environ | early, capture_output=True, check=True, timeout=HANG).stdout
    assert begun < float(told) < time.monotonic()


def test_a_program_in_a_name_space_of_its_own_notes_the_numbers_of_this_computer() -> None:
    """In there its child is number 2 or so. Out here that is a stranger, whose end would be the end of this run."""
    code = (
        "import os, sys, time; begun = time.monotonic(); "
        "child = os.posix_spawn(sys.executable, [sys.executable, '-c', 'import time; time.sleep(1000)'], os.environ); "
        "os.waitpid(child, 0); assert child < 9; print(time.monotonic() - begun)"
    )
    apart = ["unshare", "--map-root-user", "--pid", "--fork"]
    command = [str(PROGRAM), *apart, sys.executable, "-c", code]
    done = subprocess.run(command, env=_outside(), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert 1000 <= float(done.stdout) < 1001


def test_a_program_that_was_not_started_below_it_is_left_alone() -> None:
    code = (
        "import os, struct, sys, time; list = open(os.environ['SIMULATED_TIME'], 'r+b', 0); "
        "list.seek(28 + 4 * 200); list.write(struct.pack('i', int(sys.argv[1]))); time.sleep(5)"
    )
    with subprocess.Popen(["cat"], stdin=subprocess.PIPE, env=_outside()) as stranger:
        command = [str(PROGRAM), sys.executable, "-c", code, str(stranger.pid)]
        done = subprocess.run(command, env=_outside(), capture_output=True, text=True)
        assert done.returncode == 0 and f"the program {stranger.pid} is none of ours" in done.stderr
        assert stranger.poll() is None
        assert stranger.stdin
        stranger.stdin.close()
        assert stranger.wait() == 0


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


# A moment long past is noted and gone again, without a pause. The parent of this program has the real clock, so the
# conductor does not know it, and does not wait until it sleeps.
COMES_AND_GOES = """
import mmap, os, sys
if child := os.fork():
    print(child, flush=True)
    os._exit(0)
os.close(1)  # else who asked would wait for more
with open(sys.argv[1], "r+b") as shared:
    until = memoryview(mmap.mmap(shared.fileno(), 0))[int(sys.argv[2]) :][:8].cast("q")
for _ in range(1_000_000):
    until[0] = 1
    until[0] = 2**63 - 1  # never
until[0] = 1  # else who waits now would do so for ever
"""


def test_a_wait_that_reached_its_moment_leaves_no_error() -> None:
    """Python looks for an error of `select` in the place for errors, not in the answer, and would ask once more."""
    system = ctypes.CDLL(None, use_errno=True)
    ctypes.set_errno(0)
    assert system.poll(None, 0, 5) == 0
    assert ctypes.get_errno() == 0


def test_a_wait_that_something_real_ends_does_not_move_the_time() -> None:
    """A timer of the kernel or the graphics card may end a wait while the conductor is about to do so. Once it then
    took "never" for the moment to go to, and the clock stood at its last number for the rest of the run."""
    seen: list[float] = []
    program: list[Path] = []
    begun = time.monotonic()

    def wait() -> None:  # alone: the moment of somebody else would put the clock right again
        while not (program and not program[0].exists()):
            select.select([], [], [], 0.001)
            seen.append(time.monotonic() - begun)

    waiting = threading.Thread(target=wait, daemon=True)
    waiting.start()
    time.sleep(0.0105)  # now it waits
    name = os.environ["SIMULATED_TIME"]
    entry = struct.pack("ii", waiting.native_id or 0, os.getpid())  # Wait in shared.hpp; then comes its moment
    place = Path(name).read_bytes().index(entry) + len(entry)
    seen.clear()
    command = [sys.executable, "-c", COMES_AND_GOES, name, str(place)]
    told = subprocess.run(command, env=_outside(), stdout=subprocess.PIPE, check=True).stdout
    program.append(Path(f"/proc/{int(told)}"))
    waiting.join()
    assert min(seen) >= 0 and max(seen) < 1000


def test_a_moment_comes_while_another_one_holds_the_lock_and_sleeps() -> None:
    """Who waits for a condition needs its lock to go on, and may sleep once more until he gets it."""
    system = ctypes.CDLL(None)
    lock, condition = ctypes.create_string_buffer(64), ctypes.create_string_buffer(64)  # zeros: as at their beginning
    found: list[tuple[int, float]] = []
    begun = time.monotonic()

    def wait() -> None:
        system.pthread_mutex_lock(lock)
        end = time.monotonic_ns() + 1_000_000_000
        moment = (ctypes.c_long * 2)(*divmod(end, 1_000_000_000))
        answer = system.pthread_cond_clockwait(condition, lock, time.CLOCK_MONOTONIC, moment)
        found.append((answer, time.monotonic() - begun))
        system.pthread_mutex_unlock(lock)

    waiting = threading.Thread(target=wait, daemon=True)
    waiting.start()
    time.sleep(0.5)
    system.pthread_mutex_lock(lock)
    time.sleep(1)
    system.pthread_mutex_unlock(lock)
    waiting.join(HANG)
    assert found == [(errno.ETIMEDOUT, pytest.approx(1.5, abs=0.01))]


@pytest.mark.parametrize("clock", [time.CLOCK_MONOTONIC, time.CLOCK_REALTIME])
def test_who_waits_for_a_lock_until_a_moment_waits_by_this_clock(clock: int) -> None:
    """As Fast DDS does for memory that programs share. By the real clock its moment would be over, or years away."""
    system = ctypes.CDLL(None)
    lock = ctypes.create_string_buffer(64)
    held = threading.Event()
    found: list[tuple[int, int]] = []

    def hold() -> None:
        system.pthread_mutex_lock(lock)
        held.set()
        time.sleep(3)
        system.pthread_mutex_unlock(lock)

    holder = threading.Thread(target=hold)
    holder.start()
    held.wait()
    begun = time.monotonic()
    for seconds in (2, 1000):
        moment = (ctypes.c_long * 2)(*divmod(time.clock_gettime_ns(clock) + seconds * 10**9, 10**9))
        named = system.pthread_mutex_clocklock, (lock, clock, moment)
        function, given = (system.pthread_mutex_timedlock, (lock, moment)) if clock == time.CLOCK_REALTIME else named
        found.append((function(*given), round(time.monotonic() - begun)))
    holder.join()
    assert found == [(errno.ETIMEDOUT, 2), (0, 3)]


ENDS = """
import os, pathlib, subprocess, sys
NAMED = "import os, pathlib, time; pathlib.Path('/proc/self/comm').write_text(%r); %s; time.sleep(1e6)"
WRITES = "ours, theirs = os.openpty(); os.write(theirs, b'!')"
command = [sys.executable, "-c", NAMED % (sys.argv[1], WRITES if sys.argv[2] == "terminal" else "pass")]
print(subprocess.run(command).returncode)
"""


@pytest.mark.parametrize("asked", ["call", "terminal"])
@pytest.mark.parametrize("name", ["ends", "hidden"])
def test_a_program_that_ends_while_it_is_looked_at_is_not_taken_for_a_hidden_one(name: str, asked: str) -> None:
    """The kernel refuses to tell about either. Once that ended a whole run, after hours of programs that end."""
    command = [str(PROGRAM), sys.executable, "-c", ENDS, name, asked]
    between = _outside() | {"LD_PRELOAD": str(PROGRAM.with_name("libends_between.so"))}
    done = subprocess.run(command, env=between, capture_output=True, text=True, check=False)
    if name == "ends":
        assert (done.returncode, done.stdout, done.stderr) == (0, f"{-signal.SIGKILL}\n", "")
    else:
        assert done.returncode == 125
        assert "does not let us see" in done.stderr and "hidden" in done.stderr


def test_a_program_that_the_kernel_is_striking_off_its_list_is_not_taken_for_a_stranger() -> None:
    """It says then that nobody started it. Once that ended three runs, among thousands of programs."""
    code = (
        "import os, pathlib, time; pathlib.Path('/proc/self/comm').write_text('struck'); child = os.fork(); "
        "child or time.sleep(1e6); print(os.waitpid(child, 0)[1])"
    )
    between = _outside() | {"LD_PRELOAD": str(PROGRAM.with_name("libends_between.so"))}
    done = subprocess.run([str(PROGRAM), sys.executable, "-c", code], env=between, capture_output=True, text=True)
    assert (done.returncode, done.stdout, done.stderr) == (0, f"{int(signal.SIGKILL)}\n", "")


BESIDE = """
import time
ours = time.monotonic()
time.sleep(0.5)
sum(range(3_000_000))  # work: our clock waits for it
time.sleep(0.5)
print(time.monotonic() - ours, float(open("/proc/uptime").read().split()[0]))
"""


def test_beside_the_real_clock_it_waits_and_is_never_ahead() -> None:
    command = [str(PROGRAM), "--beside-real", sys.executable, "-c", BESIDE]
    # From before its start: what it is behind since then, because a slow computer needs long for that, it may catch up.
    begun = float(Path("/proc/uptime").read_text().split()[0])
    said = subprocess.run(command, env=_outside(), capture_output=True, text=True, check=True).stdout
    ours, now = map(float, said.split())
    assert ours == pytest.approx(1.0, abs=0.001)
    assert now - begun >= ours - 0.01
