"""The recorder as it is started, between a made-up guard and a made-up lidar; and what viewers can read."""

import asyncio
import contextlib
import itertools
import json
import signal
import sys
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from mcap.reader import make_reader

from hexodus.wire import clock
from hexodus.wire.lines import Lines
from hexodus.wire.messages import parse
from hexodus.wire.messages.sensors import Part
from hexodus_robot import settings
from hexodus_robot.paths import TREE
from hexodus_robot.recorder import viewer
from hexodus_robot.recorder.__main__ import TAIL, Recorder
from hexodus_robot.recorder.store import Item, Store
from hexodus_robot.transport import LineServer, SensorServer
from patience import HANG
from patience import happens as until

EXAMPLES: dict[str, dict[str, Any]] = {
    e["name"]: e["message"]
    for e in json.loads((TREE / "contracts/examples/guard.out.json").read_text())["examples"]
    if e["error"] is None
}
HELLO, STATE = EXAMPLES["hello"], EXAMPLES["state with everything"]
BLOCKED = {"t": "event", "round": 9, "what": "stopped", "by": {"kind": "guard", "name": "guard"}}


def line(message: dict[str, Any], **more: Any) -> bytes:
    return json.dumps(message | {"now": clock.now()} | more).encode() + b"\n"


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("RUN", "ETC", "VAR"):
        (tmp_path / name).mkdir()
        monkeypatch.setenv(f"HEXODUS_{name}", str(tmp_path / name))
    settings.join_and_store()
    return tmp_path


@contextlib.asynccontextmanager
async def guard(path: Path, say: Callable[[Lines], Awaitable[None]]) -> AsyncGenerator[None]:
    async def handle(lines: Lines) -> None:
        hello = await lines.read()
        assert hello
        assert parse("watch.sock.in", hello).name == "recorder"
        await lines.send(line(HELLO))
        await say(lines)

    server = LineServer(path, handle, 4096)
    await server.start()
    try:
        yield
    finally:
        await server.close()


@contextlib.asynccontextmanager
async def lidar(path: Path) -> AsyncGenerator[list[float]]:
    """Gives when each scan was taken. The next one comes when somebody has asked for it, so none may be missing."""
    values = np.array([[1.25, np.nan, 2.0], [200, np.nan, 7]], "<f4").tobytes()
    part = {"kind": "scan", "as": "raw", "bytes": 24, "count": 3, "first_angle": 3.0, "step": -0.5, "seconds": 0.1}
    server = SensorServer[bytes](path, "lidar_link", {"scan": ("raw",)}, lambda v, _k, _f: (Part(**part), v))  # pyright: ignore[reportArgumentType]
    await server.start()
    taken: list[float] = []

    async def turn() -> None:
        while True:
            taken.append(clock.now())
            server.publish(values, taken[-1])
            await until(lambda: server.last_request > taken[-1])
            await asyncio.sleep(0.1)

    task = asyncio.create_task(turn())
    try:
        yield taken
    finally:
        task.cancel()
        await server.close()


async def record(enough: asyncio.Event) -> None:
    """Starts the recorder, ends it in good order when there was enough to record."""
    process = await asyncio.create_subprocess_exec(sys.executable, "-m", "hexodus_robot.recorder")
    try:
        await asyncio.wait_for(enough.wait(), HANG)
        process.send_signal(signal.SIGTERM)
        assert await asyncio.wait_for(process.wait(), HANG) == 0
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


def read(folder: Path) -> dict[str, list[dict[str, Any]]]:
    found: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(folder.glob("*.mcap")):
        with path.open("rb") as file:
            for _, channel, message in make_reader(file).iter_messages():
                about = {"log_time": message.log_time / 1e9}
                found.setdefault(channel.topic, []).append(json.loads(message.data) | about)
    return found


async def test_a_fault_while_standing(folder: Path) -> None:
    enough, begun, faults = asyncio.Event(), time.time(), folder / "VAR/recordings/faults"

    async def say(lines: Lines) -> None:
        for n in itertools.count():
            await lines.send(line(STATE, round=n))
            if n == 60:
                await lines.send(line(BLOCKED, reason="joint_blocked", part="lf_hip"))
            if n >= 180 and any(faults.iterdir()):
                enough.set()
            await asyncio.sleep(0.03)

    async with guard(folder / "RUN/guard/watch.sock", say), lidar(folder / "RUN/sensors/lidar/lidar.sock") as turns:
        await record(enough)
    found = read(folder / "VAR/recordings")
    rounds = [m["round"] for m in found["/state"]]
    assert rounds == list(range(len(rounds)))
    assert len(rounds) >= 180  # all that came before the recorder was told to end
    assert found["/state"][0]["measured"] == STATE["measured"]
    assert found["/hello"][0]["joints"] == HELLO["joints"]
    assert found["/event"][0]["part"] == "lf_hip"
    assert begun - 1 < found["/state"][-1]["log_time"] < time.time() + 1
    scans = found["/scan"]
    assert len(scans) >= len(turns) - 2 > 0  # the last may come after the end
    assert scans[0]["ranges"] == [1.25, None, 2.0]
    assert scans[0]["intensities"] == [200, None, 7]
    assert (scans[0]["start_angle"], scans[0]["end_angle"]) == (3.0, 2.0)
    assert scans[0]["timestamp"]["sec"] == pytest.approx(scans[0]["log_time"], abs=1.1)
    [fault] = (folder / "VAR/recordings/faults").iterdir()
    assert fault.name.endswith("-joint_blocked")
    assert read(fault)["/event"][0]["reason"] == "joint_blocked"


async def test_events_alone_while_every_servo_is_limp(folder: Path) -> None:
    enough = asyncio.Event()

    async def say(lines: Lines) -> None:
        await lines.send(b"something else\n")
        for n in itertools.count():
            await lines.send(line(STATE, round=n, force="limp"))
            if n == 9:
                await lines.send(line(EXAMPLES["event control_ended"]))
            if n == 120:
                enough.set()
            await asyncio.sleep(0.03)

    async with guard(folder / "RUN/guard/watch.sock", say), lidar(folder / "RUN/sensors/lidar/lidar.sock"):
        await record(enough)
    found = read(folder / "VAR/recordings")
    assert set(found) == {"/hello", "/event"}
    assert not list((folder / "VAR/recordings/faults").iterdir())


async def test_the_guard_starts_again(folder: Path) -> None:
    enough, times = asyncio.Event(), itertools.count(1)

    async def say(lines: Lines) -> None:
        if next(times) == 3:
            enough.set()
        await lines.send(line(EXAMPLES["event stopped"]))

    async with guard(folder / "RUN/guard/watch.sock", say):
        await record(enough)
    found = read(folder / "VAR/recordings")
    assert len(found["/event"]) >= 2
    assert not list((folder / "VAR/recordings/faults").iterdir())  # a person's Stop is no fault


async def test_a_guard_that_hangs_is_left_and_sought_again(folder: Path) -> None:
    enough, times = asyncio.Event(), itertools.count(1)

    async def say(lines: Lines) -> None:
        if next(times) == 2:
            enough.set()
        while await lines.read() is not None:  # it listens, and says no more
            pass

    async with guard(folder / "RUN/guard/watch.sock", say):
        await record(enough)


class _Kept(Store):
    """Remembers instead of writing."""

    def __init__(self) -> None:
        self.works = True
        self.aside: list[str] = []

    def write(self, items: Iterable[Item], now: float) -> bool:
        return self.works and bool(list(items))

    def set_aside(self, reason: str, now: float) -> None:
        self.aside.append(reason)


@pytest.mark.parametrize("works", [True, False])
def test_a_fault_is_set_aside_only_when_it_was_written(works: bool) -> None:
    store = _Kept()
    store.works = works
    recorder = Recorder(store)
    recorder.line(line(BLOCKED, reason="joint_blocked", part="lf_hip"))
    recorder._write(*recorder._take())  # pyright: ignore[reportPrivateUsage]
    assert store.aside == (["joint_blocked"] if works else [])


def test_one_minute_more_after_the_last_servo_let_go() -> None:
    recorder = Recorder(_Kept())
    for now, force in ((100, "holding"), (101, "limp"), (100 + TAIL - 1, "not_known"), (100 + TAIL + 1, "limp")):
        recorder.line(line(STATE, now=now, force=force))
    kept = [json.loads(item.data)["now"] for item in recorder._items]  # pyright: ignore[reportPrivateUsage]
    assert kept == [100, 101, 159]


@pytest.mark.parametrize(
    ("event", "fault"),
    [
        ({"what": "stopped", "by": {"kind": "guard", "name": "guard"}, "reason": "tilted"}, True),
        ({"what": "stopped", "by": {"kind": "page", "name": "Laptop"}, "reason": "page_stop"}, False),
        ({"what": "stopped", "by": {"kind": "button", "name": "K1"}, "reason": "robot_button"}, False),
        ({"what": "lying_down", "by": {"kind": "guard", "name": "guard"}, "reason": "hot"}, True),
        ({"what": "lying_down", "by": {"kind": "guard", "name": "guard"}, "reason": "nobody"}, False),
        ({"what": "something_new"}, False),
    ],
)
def test_what_a_fault_is(event: dict[str, Any], fault: bool) -> None:
    recorder = Recorder(_Kept())
    recorder.line(line({"t": "event", "round": 1} | event))
    assert bool(recorder._faults) is fault  # pyright: ignore[reportPrivateUsage]


def test_the_stored_contract_is_the_one_in_force() -> None:
    """If this fails: tools/dev python -m hexodus_robot.recorder.viewer"""
    assert (TREE / "contracts/recording.json").read_text(encoding="ascii") == viewer.contract()


def test_schemas_use_only_what_viewers_understand() -> None:
    def check(schema: dict[str, Any], *, in_list: bool = False) -> None:
        assert set(schema) <= {"type", "properties", "items", "minimum"}
        match schema["type"]:
            case "object":
                for field in schema["properties"].values():
                    check(field)
            case "array":
                assert not in_list
                check(schema["items"], in_list=True)
            case other:
                assert other in ("string", "number", "integer", "boolean")

    found = viewer.schemas(["scan"])
    assert set(found) == {"/scan", "/hello", "/state", "/event"}
    for _, text in found.values():
        check(json.loads(text))
    assert found["/scan"][0] == "foxglove.LaserScan"
    state = json.loads(found["/state"][1])["properties"]
    assert {"status", "measured", "battery", "warnings", "moved", "last_stop", "wish"} <= set(state)
    assert "imu" not in state  # a list of lists: kept in the file, shown as raw data
