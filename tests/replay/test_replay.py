"""A recording in place of a robot: for the web program, for a Python program, paused, and never steered."""

import asyncio
import contextlib
import json
import os
import re
import sys
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from tests.recorder.test_everything import COLOR, DEPTH, HELLO, STATE, TOPICS, part
from tests.recorder.test_everything import folder as folder  # a fixture

from hexodus import aio
from hexodus.errors import Refused, RobotError
from hexodus.wire.messages import parse
from hexodus.wire.messages.guard import State
from hexodus.wire.messages.sensors import SensorItem
from hexodus.wire.sensors import Answer
from hexodus_robot.recorder.everything import Recording
from hexodus_robot.recorder.store import Item, Store
from hexodus_robot.replay.player import moved
from hexodus_robot.replay.recorded import NoRecording, Picture, Recorded
from hexodus_robot.sim.run import hold_port
from patience import HANG, happens

ROUNDS = 90
SCAN: dict[str, Any] = {
    "start_angle": 3.0, "end_angle": 2.0, "ranges": [1.25, None, 2.0], "intensities": [200, None, 7], "seconds": 0.1,
}  # fmt: skip


def made(path: Path) -> Path:
    """Three seconds of a robot that holds its joints a little higher in every round. Its clock is far from ours."""
    recording = Recording(path, 60)
    at = 5000.0
    recording.open(TOPICS, "camera", None)
    recording.add(Item("/hello", at, json.dumps(HELLO | {"now": at}).encode()))
    count = len(HELLO["joints"])
    for n in range(ROUNDS):
        now = at + n / 30
        state = STATE | {"now": now, "round": n, "taken": [now - 0.05] * count, "health_taken": [now - 0.3] * count}
        state |= {"measured": [n / 100] * count, "imu": [[now - 0.01, 0, 0, 0, 0, 0, 9.8]]}
        recording.add(Item("/state", now, json.dumps(state).encode()))
        if n % 3 == 0:
            recording.add(Item("/scan", now, json.dumps(SCAN | {"number": n, "taken": now}).encode()))
            made_of = [part(None, "color", "jpeg"), part(None, "depth", "raw")]
            item = SensorItem(number=n, now=now, taken=now, frame="camera_color", parts=[p for p, _ in made_of])
            recording.picture("camera", Answer(b"", item, [data for _, data in made_of]))
    event = {"t": "event", "now": at + 1, "round": 30, "what": "stopped", "by": {"kind": "page", "name": "Desktop"}}
    recording.add(Item("/event", at + 1, json.dumps(event).encode()))
    recording.close()
    return path


@pytest.fixture
def file(folder: Path) -> Path:
    return made(folder / "recording-000001-no-date.mcap")


def test_what_was_recorded_comes_back(file: Path) -> None:
    with Recorded(file) as recorded:
        assert (recorded.begin, recorded.end) == pytest.approx((5000, 5000 + (ROUNDS - 1) / 30), abs=1e-5)
        moments = list(recorded.moments(recorded.begin))
        states = [m.what.measured[0] for m in moments if isinstance(m.what, State)]
        assert states == [n / 100 for n in range(ROUNDS)]
        pictures = [m.what for m in moments if isinstance(m.what, Picture)]
        assert len(pictures) == ROUNDS / 3
        assert {kind: data for kind, (_, data) in pictures[0].parts.items()} == {"color": COLOR, "depth": DEPTH}
        later = next(m for m in recorded.moments(5001) if isinstance(m.what, State))
        assert later.now == pytest.approx(5001, abs=0.04)


def test_every_time_in_a_state_is_moved() -> None:
    """Whoever adds a time to the state and forgets it here shows it years away."""
    times: list[float] = []

    def look(value: Any) -> None:
        if isinstance(value, dict):
            for inner in value.values():  # pyright: ignore[reportUnknownVariableType]
                look(inner)
        elif isinstance(value, list):
            for inner in value:  # pyright: ignore[reportUnknownVariableType]
                look(inner)
        elif isinstance(value, int | float) and 4000 < value < 9000:
            times.append(value)

    look({k: v for k, v in STATE.items() if k != "round"})
    assert len(times) > 5
    before = len(times)
    times.clear()
    after = json.loads(moved(parse("ros.sock.out", json.dumps(STATE)), 1e6).to_line())
    look({k: v for k, v in after.items() if k != "round"})
    assert before
    assert not times


def test_what_is_no_recording_says_so(folder: Path) -> None:
    for content in (b"", b"something else", b"\x89MCAP0\r\n"):
        (folder / "a.mcap").write_bytes(content)
        with pytest.raises(NoRecording):
            Recorded(folder / "a.mcap")


@contextlib.asynccontextmanager
async def replay(path: Path, *more: str) -> AsyncGenerator[tuple[str, str]]:
    """The program as somebody starts it. Gives its address and the key for programs."""
    env = {k: v for k, v in os.environ.items() if k not in ("HEXODUS_RUN", "HEXODUS_ETC", "HEXODUS_VAR")}
    with hold_port() as held:
        command = [sys.executable, "-m", "hexodus_robot.replay", str(path), "--port", str(held.getsockname()[1]), *more]
        process = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.PIPE, env=env)
        try:
            assert process.stdout
            async with asyncio.timeout(HANG):
                words = (await process.stdout.readline() + await process.stdout.readline()).decode()
            found = re.search(r"HEXODUS_ADDRESS=(\S+) HEXODUS_KEY=(\S+)", words)
            assert found, words
            yield found[1], found[2]
            process.terminate()
            assert await asyncio.wait_for(process.wait(), HANG) == 0
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()


async def connected(address: str, key: str) -> aio.Robot:
    found: list[aio.Robot] = []

    async def try_it() -> bool:
        robot = aio.Robot(address, key=key)
        try:
            await robot.__aenter__()
        except RobotError:
            return False
        found.append(robot)
        return True

    await happens(try_it)
    return found[0]


async def first_joint(robot: aio.Robot, angle: float) -> bool:
    return bool((await robot.state()).joints.measured[0] == angle)


async def test_a_program_sees_a_robot_that_can_be_paused_and_not_steered(file: Path) -> None:
    async with replay(file, "--paused") as (address, key):
        robot = await connected(address, key)
        try:
            assert robot.description.name
            assert (await robot.replay()).paused
            place = await robot.replay(at=1.0)
            assert (place.at, place.paused) == (1.0, True)
            await happens(lambda: first_joint(robot, 0.3))
            async for state in robot.states():  # it stands still, and its rounds go on
                assert state.joints.measured[0] == 0.3
                if state.round > HELLO["round"] + 40:
                    break
            frame = await robot.camera.frame("color", "depth")
            assert frame.depth is not None
            assert np.nan_to_num(frame.depth * 1000) == pytest.approx(
                np.frombuffer(DEPTH, "<u2").reshape(40, 60), rel=1e-3
            )
            with pytest.raises(Refused) as refused:
                async with await robot.control("a test"):
                    pass
            assert refused.value.code == "replay"
            with pytest.raises(Refused, match="not the robot"):
                await robot.stop()
            with pytest.raises(Refused, match="not in the recording"):
                await robot.meters()
            await robot.replay(paused=False)
            await happens(lambda: first_joint(robot, (ROUNDS - 1) / 100))  # to its end
            assert (await robot.replay()).paused
            assert (await robot.replay(paused=False)).at < 1  # once more from the beginning
        finally:
            await robot.__aexit__(None, None, None)


async def test_a_small_recording_of_the_ring_is_played_too(folder: Path) -> None:
    store = Store(folder / "VAR/recordings", 2**30, TOPICS)
    store.start()
    store.head(Item("/hello", 5000, json.dumps(HELLO | {"now": 5000}).encode()))
    for n in range(30):
        now = 5000 + n / 30
        store.write([Item("/state", now, json.dumps(STATE | {"now": now, "round": n}).encode())], now)
    store.close()
    [path] = (folder / "VAR/recordings").glob("*.mcap")
    async with replay(path) as (address, key):
        robot = await connected(address, key)
        assert len((await robot.state()).joints.measured) == len(HELLO["joints"])
        await robot.__aexit__(None, None, None)
