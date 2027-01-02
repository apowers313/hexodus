"""A recording of everything: what is in it, what a power cut leaves, a slow card, and its end."""

import asyncio
import json
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
from mcap.reader import make_reader
from tests.recorder.test_media import PLENTY, jpeg

from hexodus.wire import clock
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.sensors import Part
from hexodus_robot import paths, settings
from hexodus_robot.paths import TREE
from hexodus_robot.recorder import everything as module
from hexodus_robot.recorder import store, viewer
from hexodus_robot.recorder.__main__ import TAIL, Recorder
from hexodus_robot.recorder.everything import Damaged, Everything, Recording, complete
from hexodus_robot.recorder.media import Media
from hexodus_robot.recorder.store import Item, Store
from hexodus_robot.transport import SensorServer
from patience import happens as until

EXAMPLES: dict[str, dict[str, Any]] = {
    e["name"]: e["message"]
    for e in json.loads((TREE / "contracts/examples/guard.out.json").read_text())["examples"]
    if e["error"] is None
}
HELLO, STATE = EXAMPLES["hello"], EXAMPLES["state with everything"]
TOPICS = viewer.schemas(["scan"])
DEPTH = bytes(range(200)) * 24  # 60 x 40 distances of 16 bits
COLOR = jpeg((20, 60, 200), (60, 40))
LENS = {"fx": 50.0, "fy": 50.0, "cx": 30.0, "cy": 20.0, "distortion": [0.0]}


def line(message: dict[str, Any], **more: Any) -> bytes:
    return json.dumps(message | {"now": clock.now()} | more).encode() + b"\n"


def part(_: None, kind: str, form: str) -> tuple[Part, bytes]:
    data = DEPTH if kind == "depth" else COLOR
    about = {"kind": kind, "as": form, "bytes": len(data), "width": 60, "height": 40, "lens": LENS}
    return Part.model_validate(about), data


def read(path: Path) -> dict[str, list[tuple[Any, bytes]]]:
    """Topic -> messages with their data."""
    found: dict[str, list[tuple[Any, bytes]]] = {}
    with path.open("rb") as file:
        for _, channel, message in make_reader(file, validate_crcs=True).iter_messages():
            found.setdefault(channel.topic, []).append((message, message.data))
    return found


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("RUN", "ETC", "VAR"):
        (tmp_path / name).mkdir()
        monkeypatch.setenv(f"HEXODUS_{name}", str(tmp_path / name))
    settings.join_and_store()
    monkeypatch.setattr(module, "FLUSH", 0.05)
    return tmp_path


@pytest.fixture
async def camera(folder: Path) -> AsyncGenerator[SensorServer[None]]:
    path = paths.sensor_socket("camera.sock")
    server = SensorServer[None](path, "camera_color", {"color": ("jpeg",), "depth": ("raw",)}, part)
    await server.start()
    yield server
    await server.close()


class Robot:
    """Recorder and media as the program puts them together."""

    def __init__(self, folder: Path) -> None:
        self.room = PLENTY
        camera = ("camera", paths.sensor_socket("camera.sock"), ["color", "depth"])
        self.everything = Everything(TOPICS, camera, lambda: self.room)
        self.store = Store(folder / "VAR/recordings", 2**30, TOPICS)
        self.recorder = Recorder(self.store, self.everything)
        self.media = Media(paths.media_dir(), camera[1], lambda: self.room, self.everything)
        self.media.start()
        self.recorder.line(line(HELLO))

    @property
    def now(self) -> Any:
        found = self.media.recording()
        assert found.recording, found.last
        return found.recording

    @property
    def file(self) -> Path:
        [path] = paths.media_dir().glob("recording-*.mcap")
        return path


@pytest.fixture
async def robot(folder: Path, camera: SensorServer[None]) -> AsyncGenerator[Robot]:
    robot = Robot(folder)
    yield robot
    await robot.media.close()


async def test_everything_is_in_one_file_on_one_clock_with_the_motors_off(
    robot: Robot, camera: SensorServer[None]
) -> None:
    await robot.media.record(None)
    limp = STATE | {"force": "limp", "status": "not_known"}  # the control board says nothing
    taken: list[float] = []
    for n in range(5):
        robot.recorder.line(line(limp, round=n))
        taken.append(clock.now())
        camera.publish(None, taken[-1])
        await until(lambda n=n: robot.now.pictures == n + 1)
    robot.recorder.line(line({"t": "event", "round": 9, "what": "stopped", "by": {"kind": "page", "name": "Desktop"}}))
    await until(lambda: robot.now.bytes)
    done = await robot.media.end_recording()
    assert done.recording is None
    assert done.last
    assert done.last.why == "asked"

    found = read(robot.file)
    offset = None
    with robot.file.open("rb") as file:
        about = {m.name: m.metadata for m in make_reader(file).iter_metadata()}
    offset = float(about["clock"]["offset"])
    assert json.loads(about["about"]["json"])["robot"]["title"]
    assert json.loads(about["settings"]["json"])["owner"]["robot"] == "rospider"
    assert [json.loads(data)["round"] for _, data in found["/state"]] == [0, 1, 2, 3, 4]
    assert len(found["/hello"]) == len(found["/event"]) == 1
    for topic in ("/camera", "/camera/color", "/camera/depth"):
        assert [m.log_time / 1e9 - offset for m, _ in found[topic]] == pytest.approx(taken, abs=1e-5), topic
    for (_, about_it), (_, color), (_, depth) in zip(
        *(found[f"/camera{t}"] for t in ("", "/color", "/depth")), strict=True
    ):
        parts = {p["kind"]: p for p in json.loads(about_it)["parts"]}
        assert parts["color"]["lens"] == LENS  # in each, though the camera says it once
        assert viewer.picture_data(color, parts["color"]["bytes"]) == COLOR
        assert viewer.picture_data(depth, parts["depth"]["bytes"]) == DEPTH
    [file_about] = [f for f in robot.media.files() if f.kind == "recording"]
    assert file_about.seconds is not None
    assert not [item for item in robot.recorder._items if item.topic == "/state"]  # pyright: ignore[reportPrivateUsage] # the ring rests as before


async def test_a_picture_reads_as_ros_says(robot: Robot) -> None:
    """By hand, as ROS 2 would read it: every number begins at a multiple of its size."""
    about, data = part(None, "depth", "raw")
    message = viewer.picture(about, data, "camera_color", 12.5)[4:]
    assert message[:8] == (12).to_bytes(4, "little") + (500_000_000).to_bytes(4, "little")
    assert message[8:25] == b"\x0d\0\0\0camera_color\0"
    assert message[28:36] == b"\x28\0\0\0\x3c\0\0\0"  # height, width
    assert message[36:46] == b"\x06\0\0\0" + b"16UC1\0"
    assert message[48:56] == b"\x78\0\0\0" + len(data).to_bytes(4, "little")  # 120 bytes in a row
    assert message[56:] == data


async def test_it_ends_by_itself(robot: Robot, camera: SensorServer[None]) -> None:
    for room, seconds, why in ((PLENTY, 0.2, "time"), (0, None, "no_space")):
        robot.room = PLENTY
        await robot.media.record(seconds)
        robot.room = room
        await until(lambda: not robot.media.recording().recording)
        last = robot.media.recording().last
        assert last
        assert last.why == why
        assert store.length(paths.media_dir() / last.name) is not None
    with pytest.raises(Refusal) as refused:
        await robot.media.record(None)
    assert refused.value.code == "no_space"


async def test_one_at_a_time_and_none_is_deleted_while_it_is_made(robot: Robot) -> None:
    await robot.media.record(None)
    for asked in (robot.media.record(None), robot.media.delete(robot.file.name)):
        with pytest.raises(Refusal) as refused:
            await asked
        assert refused.value.code == "busy"
    await robot.media.end_recording()
    await robot.media.delete(robot.file.name)
    assert not robot.media.files()


async def test_a_camera_that_drops_out_leaves_a_gap(robot: Robot, camera: SensorServer[None]) -> None:
    await robot.media.record(None)
    camera.publish(None, clock.now())
    await until(lambda: robot.now.pictures == 1)
    camera.fail("sensor_missing")
    await until(lambda: robot.now.waiting)
    robot.recorder.line(line(STATE, round=77))
    for _ in range(3):  # two of them pass while nobody asks
        camera.publish(None, clock.now())
    await until(lambda: robot.now.pictures == 2)
    assert not robot.now.waiting
    assert robot.now.missed == 2
    await robot.media.end_recording()
    assert json.loads(read(robot.file)["/state"][0][1])["round"] == 77


async def test_lidar_is_asked_for_while_everything_is_recorded(robot: Robot) -> None:
    limp = line(STATE | {"force": "limp"})
    active = robot.recorder._active  # pyright: ignore[reportPrivateUsage]
    robot.recorder.line(limp)
    assert not active.is_set()
    await robot.media.record(None)
    robot.recorder.line(limp)
    assert active.is_set()
    await robot.media.end_recording()
    robot.recorder.line(limp)
    assert not active.is_set()
    assert TAIL


# ---------------------------------------------------------------- a power cut


def made(path: Path, flushes: int, camera: bool = True) -> tuple[bytes, list[int]]:
    """A recording that nobody finished, and where each part ends that was brought to the card."""
    recording = Recording(path, 60)
    recording.open(TOPICS, "camera" if camera else None, Item("/hello", clock.now(), line(HELLO)))
    ends = [path.stat().st_size]
    for _ in range(flushes):
        recording.add(Item("/state", clock.now(), line(STATE)))
        recording.add(Item("/scan", clock.now(), b"{}"))
        recording.flush()
        ends.append(path.stat().st_size)
    data = path.read_bytes()
    recording.close()
    return data, ends


def test_a_power_cut_costs_what_was_not_yet_on_the_card(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def nothing(_: int) -> None: ...

    path = folder / "a.mcap"
    data, (_, one, two) = made(path, 2)
    whole = path.read_bytes()
    monkeypatch.setattr(module.os, "fsync", nothing)
    for cut in range(one, two + 1, 5):
        for rest in (b"", bytes(two - cut)):
            path.write_bytes(data[:cut] + rest)
            n = 2 if path.read_bytes()[:two] == data else 1  # the last bytes are zeros anyway
            assert complete(path) == 1 + 2 * n, cut
            assert {topic: len(m) for topic, m in read(path).items()} == {"/hello": 1, "/state": n, "/scan": n}
    for end in range(two, len(whole), 97):  # also while its end was being written
        path.write_bytes(whole[:end])
        assert complete(path) == 5
        assert len(read(path)["/state"]) == 2
        with path.open("rb") as file:
            reader = make_reader(file)
            summary = reader.get_summary()
            assert summary
            assert summary.statistics
            assert summary.statistics.message_count == 5
            assert {m.name for m in reader.iter_metadata()} == {"hexodus", "clock", "about", "settings"}


@pytest.mark.parametrize("content", [b"", bytes(500), b"something else entirely", b"\x89MCAP0\r\n"])
def test_without_a_message_it_is_no_recording(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "a.mcap"
    path.write_bytes(content)
    with pytest.raises(Damaged):
        complete(path)


async def test_the_next_start_finishes_what_was_cut_off(folder: Path) -> None:
    paths.media_dir().mkdir(parents=True)
    path = paths.media_dir() / "recording-000003-20270102T101500Z.mcap"
    data, _ = made(path, 2)
    path.write_bytes(data)
    (paths.media_dir() / "recording-000004-no-date.mcap").write_bytes(bytes(9))
    robot = Robot(folder)
    [file] = robot.media.files()
    assert file.name == path.name
    assert file.seconds is not None


def test_recordings_of_everything_take_nothing_from_the_ring(folder: Path) -> None:
    """Else the ring would throw away minutes to make room for itself."""
    ring = Store(folder / "VAR/recordings", 1000, TOPICS, free=lambda _: 10**12)
    ring.start()
    before = ring.room()
    paths.media_dir().mkdir(parents=True)
    (paths.media_dir() / "recording-000001-no-date.mcap").write_bytes(bytes(5000))
    assert ring.room() == before


async def test_a_card_that_fails_ends_it_and_says_so(robot: Robot, monkeypatch: pytest.MonkeyPatch) -> None:
    await robot.media.record(None)

    def fails(_: int) -> None:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(module.os, "fsync", fails)
    await until(lambda: not robot.media.recording().recording)
    last = robot.media.recording().last
    assert last
    assert last.why == "failed"
    await asyncio.sleep(0)
