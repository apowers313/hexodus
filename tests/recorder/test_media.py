"""Pictures and videos for the owner: the files, what a power cut leaves, a camera that drops out, a full card."""

import asyncio
import contextlib
import io
import os
import signal
import struct
import subprocess
import sys
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from hexodus.wire import clock
from hexodus.wire.lines import Lines
from hexodus.wire.messages import Refusal, parse
from hexodus.wire.messages.sensors import Part
from hexodus_robot import paths, settings
from hexodus_robot.messages.http import LEAST_FREE, MediaFile
from hexodus_robot.recorder import media as module
from hexodus_robot.recorder import webm
from hexodus_robot.recorder.media import Media
from hexodus_robot.recorder.store import NEXT, Store
from hexodus_robot.recorder.webm import Picture
from hexodus_robot.transport import SensorServer
from patience import HANG
from patience import happens as until

VIDEO = paths.video_program()
needs_video = pytest.mark.skipif(VIDEO is None, reason="hexodus-video is not built: tools/check cpp")
PLENTY = 10**9


def jpeg(color: tuple[int, int, int], size: tuple[int, int] = (64, 48)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG", quality=90, subsampling="4:2:0")
    return out.getvalue()


def size_of(path: Path) -> tuple[int, int]:
    with Image.open(path) as picture:
        return picture.size


# ---------------------------------------------------------------- the file


def made(path: Path, clusters: int) -> list[int]:
    """A video that nobody has finished. Returns where each cluster ends."""
    path.write_bytes(webm.head(64, 48))
    ends = [path.stat().st_size]
    for n in range(clusters):
        with path.open("ab") as file:
            file.write(webm.cluster([Picture(n * 2000 + i * 100, b"picture" * 9) for i in range(20)]))
        ends.append(path.stat().st_size)
    return ends


def test_a_video_is_finished_from_what_the_file_holds(tmp_path: Path) -> None:
    path = tmp_path / "a.webm"
    made(path, 3)
    assert webm.seconds(path) is None
    assert webm.complete(path) == 6.0
    assert webm.seconds(path) == 6.0
    once = path.read_bytes()
    assert webm.complete(path) == 6.0
    assert path.read_bytes() == once  # a second time changes nothing


@pytest.mark.parametrize("rest", ["cut", "zeros"])
def test_a_power_cut_costs_at_most_the_last_cluster(tmp_path: Path, rest: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def nothing(_: int) -> None: ...

    monkeypatch.setattr(os, "fsync", nothing)
    path = tmp_path / "a.webm"
    _, one, two = made(path, 2)
    whole = path.read_bytes()
    webm.complete(path)
    finished = path.read_bytes()
    for cut in range(one, two + 1):
        path.write_bytes(whole[:cut] + bytes(two - cut if rest == "zeros" else 0))
        found = webm.complete(path)
        assert found == (4.0 if cut == two else 2.0), cut
    # also while it was being finished
    for cut in range(two, len(finished)):
        path.write_bytes(whole[:two] + finished[two:cut])
        assert webm.complete(path) == 4.0


@pytest.mark.parametrize("content", [b"", b"\0" * 500, b"something else", webm.head(64, 48)])
def test_without_a_picture_it_is_no_video(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "a.webm"
    path.write_bytes(content)
    with pytest.raises(webm.Damaged):
        webm.complete(path)


@needs_video
@pytest.mark.parametrize("color", [(255, 255, 255), (0, 0, 0), (220, 30, 40), (20, 60, 200)])
def test_colors_stay_as_they_are(color: tuple[int, int, int]) -> None:
    """A VP8 picture that stands alone is also a WebP picture, and Pillow reads those."""
    assert VIDEO
    data = jpeg(color)
    damaged = b"k" + struct.pack("<II", 0, 5) + b"12345"
    question = damaged + b"k" + struct.pack("<II", 100, len(data)) + data
    done = subprocess.run([VIDEO], input=question, capture_output=True, check=True, timeout=HANG)
    assert done.stdout[:4] == bytes(4)  # the damaged one is left out, and the program goes on
    (size,) = struct.unpack("<I", done.stdout[4:8])
    frame = done.stdout[8:]
    assert len(frame) == size
    frame += bytes(size % 2)
    webp = b"RIFF" + struct.pack("<I", len(frame) + 12) + b"WEBPVP8 " + struct.pack("<I", size) + frame
    found = Image.open(io.BytesIO(webp)).convert("RGB").getpixel((30, 20))
    assert isinstance(found, tuple)
    assert all(abs(a - b) <= 8 for a, b in zip(found, color, strict=True)), found


# ---------------------------------------------------------------- with a camera


def lasts(media: Media) -> float:
    """Seconds since the video that is made now began."""
    now = media.state().video
    assert now, media.state().last
    return now.seconds


class Camera:
    """Ten pictures a second until somebody pulls the plug."""

    def __init__(self, path: Path) -> None:
        self.plugged, self.missing = True, False
        self.server = SensorServer[bytes](
            path,
            "camera_link",
            {"color": ("jpeg",)},
            lambda v, _k, _f: (Part(**{"kind": "color", "as": "jpeg", "bytes": len(v), "width": 64, "height": 48}), v),  # pyright: ignore[reportArgumentType]
        )

    async def run(self) -> None:
        pictures = [jpeg((n * 20, 90, 200 - n * 20)) for n in range(10)]
        while True:
            for picture in pictures:
                if self.plugged:
                    self.server.publish(picture, clock.now())
                else:
                    self.server.fail("sensor_missing")
                    self.missing = True
                await asyncio.sleep(0.1)


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("RUN", "ETC", "VAR"):
        (tmp_path / name).mkdir()
        monkeypatch.setenv(f"HEXODUS_{name}", str(tmp_path / name))
    settings.join_and_store()
    return tmp_path


@pytest.fixture
async def camera(folder: Path) -> AsyncGenerator[Camera]:
    camera = Camera(paths.sensor_socket("camera.sock"))
    await camera.server.start()
    task = asyncio.create_task(camera.run())
    yield camera
    task.cancel()
    await camera.server.close()


type Make = Callable[..., Media]


@pytest.fixture
async def make(camera: Camera) -> AsyncGenerator[Make]:
    built: list[Media] = []

    def build(room: Callable[[], int] = lambda: PLENTY, **more: Any) -> Media:
        media = Media(paths.media_dir(), paths.sensor_socket("camera.sock"), room, **more)
        media.start()
        built.append(media)
        return media

    yield build
    for media in built:
        await media.close()


def children(name: str) -> list[int]:
    found: list[int] = []
    for process in Path("/proc").glob("[0-9]*"):
        with contextlib.suppress(OSError):
            about, _, rest = (process / "stat").read_text().rpartition(")")
            if about.endswith(f"({name}") and int(rest.split()[1]) == os.getpid():
                found.append(int(process.name))
    return found


async def refused(what: Awaitable[object]) -> str:
    with pytest.raises(Refusal) as refusal:
        await what
    return refusal.value.code


async def test_a_picture_is_kept(make: Make) -> None:
    media = make(clock_set=lambda: True)
    first, second = await media.picture(), await media.picture()
    assert first.kind == "picture"
    assert first.time
    assert first.time.endswith("Z")
    assert first.name.split("-")[1] == "000001"
    path = paths.media_dir() / first.name
    assert path.stat().st_size == first.bytes
    assert size_of(path) == (64, 48)
    found = await media.everything()
    assert [f.name for f in found.files] == [second.name, first.name]
    assert found.room == PLENTY


async def test_the_order_is_right_although_the_clock_was_not_set(make: Make) -> None:
    is_set = False
    media = make(clock_set=lambda: is_set)
    early = await media.picture()
    is_set = True
    late = await media.picture()
    assert early.time is None
    assert early.name == "picture-000001-no-date.jpg"
    assert [f.name for f in media.files()] == [late.name, early.name]


@needs_video
async def test_a_video_ends_when_its_time_is_up(make: Make) -> None:
    media, begun = make(), clock.now()
    state = await media.begin(3)
    assert state.video
    name = state.video.name
    assert (state.video.longest, state.video.waiting) == (3, False)
    assert await refused(media.begin(None)) == "busy"
    assert await refused(media.delete(name)) == "busy"
    [running] = media.files()
    assert running.seconds is None
    await media.picture()  # goes beside it
    await until(lambda: media.state().video is None)
    last = media.state().last
    assert last
    assert (last.name, last.why) == (name, "time")
    video = media.files()[-1]
    assert (video.name, video.kind) == (name, "video")
    assert video.seconds
    assert clock.now() - begun >= 3
    # The camera gives a picture every 0.1 s, and the last one stays as long.
    assert 2.9 < video.seconds < clock.now() - begun + webm.LAST_SHOWN / 1000
    assert size_of(paths.media_dir() / f"{name}.jpg") == (64, 48)
    await media.delete(name)
    assert [f.kind for f in media.files()] == ["picture"]
    assert not list(paths.media_dir().glob("video*"))
    assert await refused(media.delete(name)) == "not_found"


@needs_video
async def test_a_video_ends_when_asked(make: Make) -> None:
    media, begun = make(), clock.now()
    await media.begin(None)
    await until(lambda: lasts(media) > 0.5)
    state = await media.end()
    assert state.video is None
    assert state.last
    assert state.last.why == "asked"
    assert await media.end() == state  # a second time changes nothing
    [video] = media.files()
    assert video.seconds
    assert 0.3 < video.seconds < clock.now() - begun + webm.LAST_SHOWN / 1000


@needs_video
async def test_a_video_goes_on_after_the_camera_was_gone(make: Make, camera: Camera) -> None:
    media = make()
    await media.begin(None)
    await until(lambda: lasts(media) > 0.5)
    camera.plugged = False
    await until(lambda: (v := media.state().video) and v.waiting)
    gone = lasts(media)
    await until(lambda: lasts(media) > gone + 1)
    camera.plugged = True
    await until(lambda: (v := media.state().video) and not v.waiting)
    back = lasts(media)
    await until(lambda: lasts(media) > back + 0.5)
    await media.end()
    [video] = media.files()
    assert video.seconds
    assert video.seconds > 1.9  # the gap counts: the last picture before it stays


@needs_video
async def test_a_full_card_ends_the_video_and_begins_nothing(make: Make) -> None:
    left = PLENTY
    media = make(lambda: left)
    await media.begin(None)
    left = 0
    await until(lambda: media.state().video is None)
    last = media.state().last
    assert last
    assert last.why == "no_space"
    [video] = media.files()
    assert video.seconds
    assert video.seconds >= 2
    assert await refused(media.begin(None)) == "no_space"
    assert await refused(media.picture()) == "no_space"
    assert len(media.files()) == 1


async def test_no_camera_and_no_program(make: Make, camera: Camera, monkeypatch: pytest.MonkeyPatch) -> None:
    media = make()
    monkeypatch.setenv("HEXODUS_VIDEO", "/nowhere/hexodus-video")
    assert await refused(media.begin(None)) == "not_supported"
    camera.plugged = False
    await until(lambda: camera.missing)
    assert await refused(media.picture()) == "sensor_missing"
    await camera.server.close()
    assert await refused(media.picture()) == "sensor_missing"
    assert await refused(Media(paths.media_dir(), None, lambda: PLENTY).picture()) == "not_supported"
    assert media.files() == []


@needs_video
async def test_a_video_program_that_dies_costs_only_the_rest(make: Make) -> None:
    media = make()
    await media.begin(None)
    await until(lambda: lasts(media) > 0.5)
    [program] = children("hexodus-video")
    os.kill(program, signal.SIGKILL)
    await until(lambda: media.state().video is None)
    last = media.state().last
    assert last
    assert last.why == "failed"
    [video] = media.files()
    assert video.seconds


async def test_a_video_program_that_answers_too_late_does_not_keep_the_video_from_ending(
    make: Make, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a computer that stood still for seconds. Its answer is larger than what asyncio takes without a reader, and
    asyncio sees that a program has ended only when all it said was read."""
    late = folder / "late"
    late.write_text("#!/bin/sh\nsleep 0.3\nhead -c 1000000 /dev/zero | tr '\\0' x\nexec sleep 1000\n")
    late.chmod(0o755)
    monkeypatch.setenv("HEXODUS_VIDEO", str(late))
    monkeypatch.setattr(module, "ENCODER", 0.1)
    close = module._Encoder.close  # pyright: ignore[reportPrivateUsage]

    async def after_it_spoke(encoder: Any) -> None:
        await until(lambda: encoder._process.stdout._paused)
        await close(encoder)

    monkeypatch.setattr(module._Encoder, "close", after_it_spoke)  # pyright: ignore[reportPrivateUsage]
    media = make()
    await media.begin(None)
    async with asyncio.timeout(HANG):
        ended = (await media.end()).last
    assert ended and ended.why == "failed"


@needs_video
async def test_the_end_of_the_recorder_during_a_write_writes_nothing_twice(
    make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    written: list[list[int]] = []
    append = module._append  # pyright: ignore[reportPrivateUsage]

    def slow(path: Path, pictures: list[Picture]) -> None:
        written.append([p.at for p in pictures])
        time.sleep(0.5)  # a card
        append(path, pictures)

    monkeypatch.setattr(module, "_append", slow)
    media = make()
    await media.begin(None)
    await until(lambda: written)
    await media.close()
    times = [at for part in written for at in part]
    assert times == sorted(set(times))
    [video] = media.files()
    assert video.seconds == (times[-1] + webm.LAST_SHOWN) / 1000


def test_pictures_leave_room_for_the_recordings_of_the_robot(tmp_path: Path) -> None:
    free = LEAST_FREE + NEXT + 1000
    store = Store(tmp_path, 700, {}, free=lambda _: free)
    assert store.room() == 300  # the ring may still grow by all of its 700
    (tmp_path / "00000001-20261230T141022Z.mcap").write_bytes(bytes(600))
    assert store.room() == 900


# ---------------------------------------------------------------- the program itself


async def ask(message: bytes) -> Any:
    lines = await Lines.connect(paths.recorder_socket())
    try:
        await lines.send(message + b"\n")
        line = await lines.read()
        assert line
        return parse("recorder.sock.out", line)
    finally:
        await lines.close()


@contextlib.asynccontextmanager
async def recorder() -> AsyncGenerator[asyncio.subprocess.Process]:
    process = await asyncio.create_subprocess_exec(sys.executable, "-m", "hexodus_robot.recorder")
    try:
        await until(paths.recorder_socket().exists)
        yield process
    finally:
        if process.returncode is None:
            process.kill()
        await process.wait()


async def listed() -> list[MediaFile]:
    return (await ask(b'{"t":"list"}')).list.files


@needs_video
@pytest.mark.parametrize("ending", [signal.SIGKILL, signal.SIGTERM])
async def test_a_video_can_be_read_up_to_the_end_of_the_recorder(camera: Camera, ending: signal.Signals) -> None:
    async with recorder() as process:
        assert (await ask(b'{"t":"video"}')).video.video

        async def long_enough() -> bool:
            now = (await ask(b'{"t":"video_state"}')).video.video
            return now.seconds > 5

        await until(long_enough)
        process.send_signal(ending)
        await asyncio.wait_for(process.wait(), HANG)
    paths.recorder_socket().unlink(missing_ok=True)
    async with recorder():
        [video] = await listed()
        assert video.seconds
        assert video.seconds > (2.5 if ending == signal.SIGKILL else 4)
        assert (await ask(b'{"t":"video_state"}')).video.video is None  # nothing resumes by itself


async def test_only_what_is_known_is_answered(camera: Camera) -> None:
    async with recorder():
        for wrong in (b"list", b'{"t":"delete","name":"../00000001-20261230T211405Z.mcap"}'):
            answer = await ask(wrong)
            assert (answer.t, answer.error) == ("refused", "bad_message")
        assert (await ask(b'{"t":"picture"}')).file.kind == "picture"


async def test_other_accounts_are_not_answered(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_welcome", lambda: {os.getuid() + 1})
    task = asyncio.create_task(module.serve(Media(paths.media_dir(), None, lambda: PLENTY)))
    try:
        await until(paths.recorder_socket().exists)
        lines = await Lines.connect(paths.recorder_socket())
        with contextlib.suppress(ConnectionError):
            await lines.send(b'{"t":"list"}\n')
        assert await lines.read() is None
        await lines.close()
    finally:
        task.cancel()
        await asyncio.wait([task])
