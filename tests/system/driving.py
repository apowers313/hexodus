"""Clients of every kind that drive and stop the simulated robot, and an eye on its real joints."""

import contextlib
import json
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator, Iterator
from itertools import count
from pathlib import Path
from typing import Any, Self

import httpx
import numpy as np
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from hexodus.wire import clock
from hexodus.wire.lines import BlockingLines
from patience import HANG
from rospider_os.sim import Simulation

WALK = {"velocity": [0.1, 0.0, 0.0]}
MOVED = 0.012  # radians, almost 3 counts: what a joint may turn and still counts as at rest (Q6)
COMMANDS = {"take", "arm", "stand", "wish", "keep", "lie_down", "clear_stop", "motors_off", "allow_assistant"}


def until(true: Callable[[], object], what: Callable[[], object] = str) -> None:
    end = clock.now() + HANG
    while not true():
        assert clock.now() < end, f"it did not happen: {what()}"
        time.sleep(0.005)


def by_hand(robot: Simulation, pose: dict[str, float]) -> None:
    """Somebody turns limp joints and lets go. With physics they may sink from there."""
    from rospider_os.sim.world import World  # needs MuJoCo, which the rest does without

    body = robot.hardware.body
    with robot.hardware.lock:
        for name, angle in pose.items():
            i = body.servos.names.index(name)
            assert not body.servos.on[i], f"{name} is not limp"
            body.servos.angle[i] = body.servos.wanted[i] = angle
            if isinstance(body, World):
                body.data.joint(name).qpos[0], body.data.joint(name).qvel[0] = angle, 0.0


class Talk:
    """One connection that reads all the time and, while it has control, repeats `keep` or a wish."""

    def __init__(self) -> None:
        self.state: dict[str, Any] = {}
        self.events: list[dict[str, Any]] = []
        self.seen, self.lease, self.number = 0, "", 0
        self.wish: dict[str, Any] = {}  # repeated as long as it stands here
        self.visible = False  # a page that says so again and again
        self.closed = False
        self._ids = count(1)
        self._results: dict[int, dict[str, Any]] = {}

    def _begin(self) -> None:
        self._threads = [threading.Thread(target=work, daemon=True) for work in (self._read, self._repeat)]
        for thread in self._threads:
            thread.start()
        until(lambda: self.state)

    def _send(self, line: str) -> None:
        raise NotImplementedError

    def _lines(self) -> Iterator[str | bytes]:
        raise NotImplementedError

    def _read(self) -> None:
        for line in self._lines():
            message = json.loads(line)
            self.seen = max(self.seen, message.get("round", 0))
            match message["t"]:
                case "hello":
                    self.number = message["client"]
                case "state":
                    self.state = message
                case "event":
                    self.events.append(message)
                    if message["what"] == "control_ended" and message["client"] == self.number:
                        self.lease, self.wish = "", {}
                    if message["what"] == "control_given" and message["client"] == self.number:
                        self.lease = message["lease"]
                case _:
                    if "id" in message:
                        self.lease = message.get("lease", self.lease)
                        self._results[message["id"]] = message
        self.closed = True

    def _repeat(self) -> None:
        while not self.closed:
            with contextlib.suppress(OSError, WebSocketException):
                if self.lease:
                    self.tell("wish" if self.wish else "keep", **self.wish)
                if self.visible:
                    self.tell("visible", visible=True)
            time.sleep(0.05)

    def tell(self, t: str, **more: Any) -> None:
        message = {"t": t, "v": 1} | ({"seen": self.seen} if t in COMMANDS else {})
        if self.lease and t in (COMMANDS | {"release"}) - {"take", "clear_stop", "motors_off", "allow_assistant"}:
            message["lease"] = self.lease
        self._send(json.dumps(message | more))

    def ask(self, t: str, **more: Any) -> dict[str, Any]:
        number = next(self._ids)
        self.tell(t, id=number, **more)
        until(lambda: number in self._results or self.closed, what=lambda: (t, self.state))
        return self._results.pop(number)

    def do(self, t: str, **more: Any) -> dict[str, Any]:
        answer = self.ask(t, **more)
        assert answer["ok"], (t, answer, self.state)
        return answer

    def happened(self, what: str) -> list[dict[str, Any]]:
        return [event for event in self.events if event["what"] == what]

    def becomes(self, **fields: Any) -> None:
        until(
            lambda: all(self.state.get(name) == value for name, value in fields.items()),
            lambda: (fields, {k: v for k, v in self.state.items() if not isinstance(v, list)}),
        )

    # what every test does

    def get_ready(self) -> None:
        if self.state["status"] == "stopped":
            self.do("clear_stop")
        elif not self.lease:
            self.do("take")
        self.do("arm")

    def stand_up(self) -> None:
        self.get_ready()
        self.do("stand")
        self.becomes(status="ready", posture="standing")

    def walk(self, seconds: float = 1.0) -> None:
        self.wish = WALK
        self.becomes(status="moving")
        time.sleep(seconds)

    def lie_down(self) -> None:
        self.do("lie_down")
        self.becomes(force="limp", posture="lying")
        until(lambda: self.state["status"] in ("watching", "stopped"))


class Live(Talk):
    """A page, a program or the assistant, over the web program.

    `port`: that of a cable in between. `cookies`: of a page that signed in before."""

    def __init__(
        self,
        robot: Simulation,
        name: str = "Desktop",
        *,
        key: str = "",
        port: int = 0,
        cookies: httpx.Cookies | None = None,
    ) -> None:
        super().__init__()
        self.headers = {"Origin": robot.address, "Authorization": f"Bearer {key}"}
        self.http = httpx.Client(base_url=f"{robot.address}/api/v1/", headers=self.headers, timeout=HANG)
        if not key:
            del self.headers["Authorization"], self.http.headers["Authorization"]
            if cookies:
                self.http.cookies = cookies
            else:
                self.http.post("login", json={"password": robot.password, "name": name}).raise_for_status()
            self.headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.http.cookies.items())
        self._open = contextlib.ExitStack()
        self._socket = self._open.enter_context(
            connect(
                f"ws://127.0.0.1:{robot.port}/api/v1/live",
                sock=socket.create_connection(("127.0.0.1", port or robot.port)),
                additional_headers=self.headers,
                compression=None,
                proxy=None,
                ping_interval=None,
                close_timeout=1,
            )
        )
        self._socket.send(json.dumps({"t": "hello", "v": 1, "rate": 30} | ({"name": name} if key else {})))
        self._begin()

    def _send(self, line: str) -> None:
        self._socket.send(line)

    def _lines(self) -> Iterator[str | bytes]:
        with contextlib.suppress(WebSocketException, OSError):
            yield from self._socket

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._open.close()
        self.http.close()
        for thread in self._threads:
            thread.join(HANG)


class Ros(Talk):
    """What the bridge is to the guard."""

    def __init__(self, robot: Simulation) -> None:
        super().__init__()
        self._socket = BlockingLines(robot.run / "guard/ros.sock")
        self._send('{"t":"hello","v":1,"name":"hexodus_bridge"}')
        self._begin()

    def _send(self, line: str) -> None:
        self._socket.send(line.encode() + b"\n")

    def _lines(self) -> Iterator[str | bytes]:
        with contextlib.suppress(OSError):
            while not self.closed:
                yield from self._socket.wait(0.1)
        self._socket.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.closed = True
        for thread in self._threads:
            thread.join(HANG)


# ---------------------------------------------------------------- the joints


ROUND = 1 / 30


class Joints(threading.Thread):
    """Looks every few milliseconds at where the simulated joints really are.

    How long something took is counted in rounds of the guard: on a computer that is late, they are late too.
    """

    def __init__(self, robot: Simulation) -> None:
        super().__init__(daemon=True)
        self._servos, self._lock, self._witness = robot.hardware.body.servos, robot.hardware.lock, robot.witness
        self._place = self.angles()
        self.moved = clock.now()  # when a joint moved last, or a look earlier: the last time that is certain
        self.moved_in = 0  # the same as a round of the guard
        self._first: dict[str, int] = {}
        self._end = threading.Event()
        self.start()

    def angles(self) -> Any:
        with self._lock:
            return np.array(self._servos.angle)

    def round(self) -> int:
        return self._witness.state.get("round", 0)

    def run(self) -> None:
        before = clock.now(), self.round()
        while not self._end.wait(0.004):
            now, place = (clock.now(), self.round()), self.angles()
            if np.abs(place - self._place).max() > MOVED:
                (self.moved, self.moved_in), self._place = before, place
            before = now

    def told(self, what: str, since: int) -> int:
        """The round in which the guard said so, not before that one."""

        def found() -> list[int]:
            return [e["round"] for e in list(self._witness.events) if e["what"] == what and e["round"] >= since]

        until(found, lambda: what)
        return found()[0]

    def rest(self, since: int, still: float = 0.4) -> float:
        """Waits until nothing has moved for a while. Returns how long after that round the last joint came to rest, in
        seconds of the guard."""
        until(lambda: (self.round() - max(self.moved_in, since)) * ROUND > still)
        return max(0, self.moved_in - since) * ROUND

    def rest_without_guard(self, since: float, still: float = 0.4) -> float:
        """The same in seconds of the clock, while nobody counts rounds."""
        until(lambda: clock.now() - max(self.moved, since) > still)
        return max(0.0, self.moved - since)

    def stay(self, seconds: float) -> None:
        """Nothing moves for so long."""
        before = self.angles()
        time.sleep(seconds)
        assert np.abs(self.angles() - before).max() <= MOVED, "it moved"

    def close(self) -> None:
        self._end.set()
        self.join()


@contextlib.contextmanager
def watched(robot: Simulation) -> Generator[Joints]:
    joints = Joints(robot)
    try:
        yield joints
    finally:
        joints.close()


# ---------------------------------------------------------------- the network


class Cable:
    """Between a client and the web program. Cut, it carries nothing and closes nothing; mended, all comes at once."""

    def __init__(self, port: int) -> None:
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._listener.getsockname()[1]
        self._to = port
        self.whole = threading.Event()
        self.whole.set()
        self._sockets: list[socket.socket] = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        with contextlib.suppress(OSError):
            while True:
                near, _ = self._listener.accept()
                far = socket.create_connection(("127.0.0.1", self._to))
                self._sockets += [near, far]
                for source, target in ((near, far), (far, near)):
                    threading.Thread(target=self._carry, args=(source, target), daemon=True).start()

    def _carry(self, source: socket.socket, target: socket.socket) -> None:
        with contextlib.suppress(OSError):
            while data := source.recv(65536):
                self.whole.wait()
                target.sendall(data)
            target.shutdown(socket.SHUT_WR)

    def close(self) -> None:
        self.whole.set()
        for one in (self._listener, *self._sockets):
            with contextlib.suppress(OSError):
                one.shutdown(socket.SHUT_RDWR)
            one.close()


# ---------------------------------------------------------------- a client in a process of its own

WALKER = """
import time
from hexodus import Robot
with Robot() as robot, robot.control("walker") as control:
    control.arm()
    control.stand()
    while True:
        control.drive(forward=0.1)
        print("walks", flush=True)
        time.sleep(0.05)
"""


@contextlib.contextmanager
def walker(robot: Simulation) -> Generator[subprocess.Popen[str]]:
    """A program of the owner that walks for ever. It walks when this returns."""
    command = [sys.executable, "-c", WALKER]
    with subprocess.Popen(command, env=robot.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
        try:
            assert process.stdout
            assert process.stdout.readline() == "walks\n", process.stderr and process.stderr.read()
            threading.Thread(target=process.stdout.read, daemon=True).start()
            yield process
        finally:
            process.kill()


# ---------------------------------------------------------------- the wall clock

SHIFT = """
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/time.h>
#include <time.h>
static volatile long long* shift;
__attribute__((constructor)) static void begin(void) {
  int file = open(getenv("HEXODUS_TEST_SHIFT"), O_RDONLY | O_CLOEXEC);
  void* place = mmap(0, 8, PROT_READ, MAP_SHARED, file, 0);
  if (file < 0 || place == MAP_FAILED) abort();
  shift = place;
}
int clock_gettime(clockid_t which, struct timespec* time) {
  static int (*real)(clockid_t, struct timespec*);
  if (!real) real = (int (*)(clockid_t, struct timespec*))dlsym(RTLD_NEXT, "clock_gettime");
  int result = real(which, time);
  if (!result && shift && (which == CLOCK_REALTIME || which == CLOCK_REALTIME_COARSE)) time->tv_sec += *shift;
  return result;
}
int gettimeofday(struct timeval* restrict when, void* restrict zone) {
  (void)zone;
  struct timespec now;
  if (clock_gettime(CLOCK_REALTIME, &now)) return -1;
  when->tv_sec = now.tv_sec;
  when->tv_usec = now.tv_nsec / 1000;
  return 0;
}
time_t time(time_t* where) {
  struct timespec now;
  clock_gettime(CLOCK_REALTIME, &now);
  if (where) *where = now.tv_sec;
  return now.tv_sec;
}
"""


class WallClock:
    """The wall clock that the robot's programs see. The computer's own is left alone."""

    def __init__(self, robot: Simulation, folder: Path) -> None:
        """Before the start of the robot."""
        self._file = folder / "shift"
        self._file.write_bytes(bytes(8))
        library, source = folder / "shift.so", folder / "shift.c"
        source.write_text(SHIFT)
        subprocess.run(["cc", "-shared", "-fPIC", "-O1", "-o", library, source, "-ldl"], check=True)
        robot.env |= {"LD_PRELOAD": str(library), "HEXODUS_TEST_SHIFT": str(self._file)}

    def jump(self, years: float) -> None:
        """So far from the right time, at once."""
        with self._file.open("r+b") as file:
            file.write(int(years * 365 * 86400).to_bytes(8, sys.byteorder, signed=True))
