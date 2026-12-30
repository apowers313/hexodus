"""Sensors that hang, lie, vanish and come back while the robot walks; a new sensor; a card that is full."""

import contextlib
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from tests.guard.test_program import Page
from websockets.sync.client import connect

from rospider_os import paths
from rospider_os.sim import Simulation
from rospider_os.sim import lidar as sim_lidar

WANT = {"camera": {"color": "jpeg"}, "scan": {"scan": "raw"}}
WALK = [0.1, 0.0, 0.2]
PROGRAM = {"camera": "camera", "scan": "lidar"}


def _built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


pytestmark = pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")


class Reader(threading.Thread):
    """Asks one sensor through the web program, again and again. It must get an answer to everything it asks."""

    def __init__(self, robot: Simulation, name: str) -> None:
        super().__init__(daemon=True)
        self.answers: list[tuple[float, str]] = []  # when, and the error, or nothing
        self.longest = 0.0
        self.broken: BaseException | None = None
        self._robot, self._name, self._end = robot, name, threading.Event()

    def run(self) -> None:
        address = self._robot.address.replace("http", "ws") + f"/api/v1/sensors/{self._name}"
        try:
            with connect(address, additional_headers={"Authorization": f"Bearer {self._robot.key}"}) as socket:
                after: dict[str, Any] = {}
                while not self._end.is_set():
                    asked = time.monotonic()
                    socket.send(json.dumps({"want": WANT[self._name], "wait_ms": 1000} | after))
                    answer = json.loads(socket.recv(timeout=15))
                    for part in answer.get("parts", []):
                        assert len(socket.recv(timeout=5)) == part["bytes"]
                    self.longest = max(self.longest, time.monotonic() - asked)
                    self.answers.append((time.monotonic(), answer.get("error", "")))
                    if "number" in answer:
                        after = {"after": answer["number"]}
                    else:
                        after = {}
                        time.sleep(0.1)
        except BaseException as problem:
            self.broken = problem

    def good(self, since: float) -> bool:
        return sum(1 for when, error in self.answers if when > since and not error) >= 5

    def close(self) -> None:
        self._end.set()
        self.join()
        if self.broken:
            raise self.broken


type Trouble = Callable[[Simulation], contextlib.AbstractContextManager[object]]


@contextlib.contextmanager
def _hung(robot: Simulation) -> Generator[None]:
    pids = [robot.programs[name].pid or 0 for name in PROGRAM.values()]
    assert all(pids)
    for pid in pids:
        os.kill(pid, signal.SIGSTOP)
    yield
    for pid in pids:
        os.kill(pid, signal.SIGCONT)


@contextlib.contextmanager
def _killed(robot: Simulation) -> Generator[None]:
    for name in PROGRAM.values():
        robot.kill(name)
    yield


@contextlib.contextmanager
def _silent(robot: Simulation) -> Generator[None]:
    for fault in ("lidar-silent", "camera-missing"):
        robot.hardware.fault(fault)
    yield
    for fault in ("lidar-silent", "camera-missing"):
        robot.hardware.clear(fault)


@contextlib.contextmanager
def _changed(robot: Simulation, change: Callable[[bytes], bytes]) -> Generator[None]:
    """What the lidar sends, changed on its line."""
    lidar = robot.hardware.lidar
    assert lidar
    run = lidar.run
    lidar.run = lambda until: change(run(until))  # type: ignore[method-assign]
    yield
    lidar.run = run  # type: ignore[method-assign]


def _corrupt(robot: Simulation) -> contextlib.AbstractContextManager[None]:
    pick = random.Random(7)

    def change(data: bytes) -> bytes:
        noisy = bytes(b ^ pick.randrange(256) if pick.random() < 0.1 else b for b in data)
        return noisy + pick.randbytes(pick.randrange(20))

    return _changed(robot, change)


def _slow(robot: Simulation) -> contextlib.AbstractContextManager[None]:
    """Everything late, and in heaps."""
    heap, sent = bytearray(), [time.monotonic()]

    def change(data: bytes) -> bytes:
        heap.extend(data)
        if time.monotonic() - sent[0] < 0.7:
            return b""
        sent[0] = time.monotonic()
        out = bytes(heap)
        heap.clear()
        return out

    return _changed(robot, change)


@contextlib.contextmanager
def _clock_jumps(robot: Simulation) -> Generator[None]:
    """The lidar's own clock jumps by a random time, several times a second."""
    build, pick, jump = sim_lidar.lidar_packet, random.Random(7), [0]

    def packet(speed: float, start: float, end: float, points: Any, milliseconds: int) -> bytes:
        if pick.random() < 0.01:
            jump[0] = pick.randrange(30000)
        return build(speed, start, end, points, milliseconds + jump[0])

    sim_lidar.lidar_packet = packet
    yield
    sim_lidar.lidar_packet = build


@pytest.mark.parametrize(
    ("trouble", "seconds", "fails"),
    [
        pytest.param(_killed, 1, set[str](), id="killed"),
        pytest.param(_hung, 6, {"camera", "scan"}, id="hung", marks=pytest.mark.slow),
        pytest.param(_silent, 8, {"camera", "scan"}, id="silent", marks=pytest.mark.slow),
        pytest.param(_corrupt, 8, set[str](), id="corrupt", marks=pytest.mark.slow),
        pytest.param(_slow, 6, set[str](), id="slow", marks=pytest.mark.slow),
        pytest.param(_clock_jumps, 6, set[str](), id="clock", marks=pytest.mark.slow),
    ],
)
def test_a_sensor_in_trouble_disturbs_nothing_else(trouble: Trouble, seconds: float, fails: set[str]) -> None:
    with Simulation() as robot, contextlib.closing(Page(robot)) as page:
        readers = {name: Reader(robot, name) for name in WANT}
        try:
            for reader in readers.values():
                reader.start()
            page.stand_up()
            page.until(lambda: all(r.broken or r.good(0) for r in readers.values()), 20)
            began = time.monotonic()
            with trouble(robot):
                page.until(lambda: time.monotonic() > began + seconds, seconds + 1, velocity=WALK)
                assert page.state["status"] == "moving"
            over = time.monotonic()
            for name, reader in readers.items():  # the lidar back within 10 seconds, the camera within 30
                page.until(lambda r=reader: r.broken or r.good(over), 30 if name == "camera" else 10, velocity=WALK)
            for name in fails:
                assert any(error for when, error in readers[name].answers if began < when < over + 1), name
            page.until(lambda: page.state["status"] == "ready", velocity=[0.0, 0.0, 0.0])
        finally:
            for reader in readers.values():
                reader.close()
        assert max(r.longest for r in readers.values()) < 5
        counters = page.state["counters"]
        assert counters["plans_missed"] < 3 and counters["plans_refused"] == 0, counters
        assert not [e for e in robot.witness.events if e["what"] == "stopped"]
        for name, program in robot.programs.items():
            assert "Traceback" not in (robot.logs / f"{name}.log").read_text(), name
            assert program.starts == 1 + (trouble is _killed and name in PROGRAM.values()), name


NEW = """
[[sensor]]
name = "sonar"
title = "Echo sounder"
kinds = ["scan"]
socket = "sonar.sock"
frame = "lidar_link"
rate = 5.0
"""

SONAR = """
import asyncio
from pathlib import Path
from rospider_os import clock, paths
from rospider_os.messages.sensors import Part
from rospider_os.transport import SensorServer

def render(_, kind, form):
    return Part.model_validate({"kind": kind, "as": form, "bytes": 8, "count": 1, "first_angle": 0.0, "step": 1.0,
                                "seconds": 0.0}), bytes(8)

async def main():
    server = SensorServer(paths.sensor_socket("sonar.sock"), "lidar_link", {"scan": ("raw",)}, render)
    await server.start()
    while True:
        server.publish(None, clock.now())
        await asyncio.sleep(0.2)

asyncio.run(main())
"""


def test_a_new_sensor_is_a_program_and_an_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Q28. Nothing else changes, and all else starts and works while the new program is missing."""
    ours = paths.robot_dir("rospider")
    for name in ("robot.toml", "robot.urdf"):
        shutil.copy(ours / name, tmp_path)
    path = tmp_path / "robot.toml"
    text = path.read_text()
    path.write_text(text.replace("\n[power.lipo-3s]", NEW + "\n[power.lipo-3s]", 1))
    monkeypatch.setitem(WANT, "sonar", {"scan": "raw"})
    with Simulation(path, physics=False, programs={"guard", "motion", "web"}) as robot:
        reader = Reader(robot, "sonar")
        reader.start()
        with contextlib.closing(Page(robot)) as page:
            page.stand_up()
        assert reader.answers and all(error for _, error in reader.answers)
        with subprocess.Popen([sys.executable, "-c", SONAR], env=robot.env) as sonar:
            try:
                end = time.monotonic() + 10
                while not reader.good(0) and time.monotonic() < end:
                    time.sleep(0.05)
                assert reader.good(0), reader.answers[-5:]
            finally:
                sonar.kill()
        reader.close()
    assert "sonar" not in text


FULL = """
import json, random, sys
from pathlib import Path
from mcap.reader import make_reader
from rospider_os.recorder.store import Item, Store

card = Path(sys.argv[1])
photos = card / "photos"
photos.write_bytes(bytes(2_000_000))
now, number, written = 100.0, 0, []

def store():
    new = Store(card / "recordings", 1 << 30, {"/state": ("s", b"{}")}, free=lambda _: 10**12)
    new.start()
    return new

def write(into, times):
    global now, number
    for _ in range(times):
        number += 60
        items = [Item("/state", now, json.dumps({"n": i, "x": random.randbytes(300).hex()}).encode())
                 for i in range(number - 60, number)]
        now += 2
        written.append((into.write(items, now), number - 60))

first = store()
write(first, 60)
first.close()
assert written[0][0] and not written[-1][0], "the card was not full"
photos.unlink()
second = store()
write(second, 5)
second.close()
assert all(ok for ok, _ in written[-5:])
found = []
for path in sorted((card / "recordings").glob("*.mcap")):
    with path.open("rb") as file:
        found += [json.loads(m.data)["n"] for _, _, m in make_reader(file, validate_crcs=True).iter_messages()]
lost = [n for ok, n in written if ok and n not in found]
assert found == sorted(set(found)) and len(lost) <= 1, lost
print("read", len(found), "messages")
"""


def test_a_card_that_is_really_full(tmp_path: Path) -> None:
    """A small file system in memory, in a name space of our own, which needs no rights."""
    inside = ["unshare", "--user", "--map-root-user", "--mount"]
    if not shutil.which("unshare") or subprocess.run([*inside, "true"], capture_output=True, check=False).returncode:
        pytest.skip("this computer allows no name spaces to users")
    script = 'mount -t tmpfs -o size=3m tmpfs "$1" && exec "$2" -c "$3" "$1"'
    done = subprocess.run(
        [*inside, "sh", "-c", script, "sh", tmp_path, sys.executable, FULL],
        capture_output=True, text=True, check=False, timeout=30,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert "No space left on device" in done.stderr and "read" in done.stdout
