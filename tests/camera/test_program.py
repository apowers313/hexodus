"""hexodus-camera itself, asked over its socket."""

import asyncio
import io
import itertools
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest
from PIL import Image

from hexodus.wire import clock
from hexodus.wire.lines import Lines
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.sensors import LibraryFacts, SensorRequest
from hexodus.wire.sensors import SensorReader
from hexodus_robot.compute import FEATURE
from hexodus_robot.paths import TREE, guard_program
from patience import HANG, happens, until

BUILT = Path(os.environ.get("HEXODUS_CAMERA", TREE / "build/dev/camera/hexodus-camera"))
pytestmark = pytest.mark.skipif(
    "HEXODUS_CAMERA" not in os.environ and not BUILT.is_file(), reason="not built; run: tools/check cpp"
)
SIZE = (64, 48)
LENS = {"fx": 50.0, "fy": 51.0, "cx": 31.5, "cy": 23.5, "distortion": [0.1, 0.0, 0.0, 0.0, 0.0]}
DEPTH_LENS = LENS | {"distortion": [0.0] * 5}  # depth lies where a lens without distortion would show it


class Camera:
    def __init__(self, folder: Path, source: str, *arguments: str, mode: str = "auto", **environment: str) -> None:
        self.socket, self.log = folder / "camera.sock", folder / "log"
        settings = folder / "settings.json"
        settings.write_text(json.dumps({"owner": {"camera": {"mode": mode}}}))
        robot = str(TREE / "robots/rospider/robot.json")
        files = ("--robot", robot, "--settings", str(settings), "--run", str(folder))
        self.command = [str(BUILT), "--source", source, *files, *arguments]
        self.environment = os.environ | environment
        self.start()

    def start(self) -> None:
        self.socket.unlink(missing_ok=True)
        with self.log.open("a") as log:
            self.process = subprocess.Popen(self.command, stderr=log, env=self.environment)
        until(self.socket.exists, self.log.read_text)

    def end(self) -> int:
        self.process.send_signal(signal.SIGTERM)
        return self.process.wait(HANG)

    async def reader(self) -> SensorReader:
        async def connected() -> SensorReader | None:
            try:
                return await SensorReader.connect(self.socket)
            except ConnectionRefusedError:  # the file is there a moment before anybody listens
                assert self.process.poll() is None, self.log.read_text()
                return None

        return await happens(connected)


type Start = Callable[..., Camera]


@pytest.fixture
def start(tmp_path: Path) -> Iterator[Start]:
    started: list[Camera] = []

    def make(source: str, *arguments: str, **more: str) -> Camera:
        started.append(Camera(tmp_path, source, *arguments, **more))
        return started[-1]

    yield make
    for camera in started:
        if camera.process.poll() is None:
            camera.process.kill()
            camera.process.wait()


def picture(number: int) -> npt.NDArray[np.uint8]:
    """Soft colors with a bright square whose place tells the number."""
    y, x = np.mgrid[0 : SIZE[1], 0 : SIZE[0]]
    color = np.stack((x * 2, y * 2, x + y), axis=-1).astype(np.uint8)
    color[18:30, 18 + 4 * number : 26 + 4 * number] = 250
    return color


def depth(number: int) -> npt.NDArray[np.uint16]:
    y, x = np.mgrid[0 : SIZE[1], 0 : SIZE[0]]
    return np.where(x < 5, 0, 300 + 257 * number + x * 40 + y).astype("<u2")


def number_of(millimeters: npt.NDArray[np.uint16]) -> int:
    return (int(millimeters[0, 5]) - 500) // 257


@pytest.fixture
def recording(tmp_path: Path) -> Path:
    folder = tmp_path / "recording"
    folder.mkdir()
    (folder / "recording.json").write_text(json.dumps({"format": 1, "rate": 20.0, "lens": LENS}))
    for number in range(3):
        Image.fromarray(picture(number)).save(folder / f"{number:06}.jpg", quality=95, subsampling="4:2:0")
        depth(number).tofile(folder / f"{number:06}.depth")
    return folder


def ask(want: dict[str, str], **more: Any) -> SensorRequest:
    return SensorRequest.model_validate({"want": want, "wait_ms": 5000, **more})


async def refused(reader: SensorReader, request: SensorRequest) -> str:
    with pytest.raises(Refusal) as refusal:
        await reader.ask(request)
    return refusal.value.code


async def test_all_kinds_of_one_exposure(start: Start, recording: Path) -> None:
    reader = await start("recorded", "--path", str(recording)).reader()
    want = {"color": "raw", "gray": "raw", "depth": "raw", "features": "table"}
    seen: set[int] = set()
    after = 0
    for turn in range(6):
        answer = await reader.ask(ask(want, after=after))
        item, after = answer.item, answer.item.number
        assert item.frame == "camera_color"
        assert item.taken <= item.now <= clock.now()
        assert [part.kind for part in item.parts] == list(want)  # in the order asked
        color, gray, far, found = item.parts
        assert (color.width, color.height, color.bytes, gray.bytes) == (*SIZE, 64 * 48 * 3, 64 * 48)
        assert [part.lens is not None for part in item.parts] == [turn == 0, turn == 0, turn == 0, False]
        if color.lens and gray.lens and far.lens:
            assert color.lens.model_dump() == gray.lens.model_dump() == LENS
            assert far.lens.model_dump() == DEPTH_LENS
        rgb = np.frombuffer(answer.data[0], np.uint8).reshape(48, 64, 3)
        brightness = np.frombuffer(answer.data[1], np.uint8).reshape(48, 64)
        millimeters = np.frombuffer(answer.data[2], "<u2").reshape(48, 64)
        number = number_of(millimeters)
        seen.add(number)
        assert np.array_equal(millimeters, depth(number))
        assert np.abs(rgb.astype(int) - picture(number)).mean() < 4  # the same exposure as the depth
        luma = np.asarray(Image.fromarray(picture(number)).convert("L")).astype(int)
        assert np.abs(brightness - luma).mean() < 3
        assert found.columns and [c.name for c in found.columns] == list(FEATURE.names or ())
        table = np.frombuffer(answer.data[3], FEATURE)
        assert len(table) == found.rows and len(table) >= 2 and found.by in ("cpu", "cuda")
        assert np.abs(table["x"] - (21.5 + 4 * number)).max() < 9
    assert seen == {0, 1, 2}
    await reader.close()


async def test_jpeg_and_png(start: Start, recording: Path) -> None:
    reader = await start("recorded", "--path", str(recording)).reader()
    answer = await reader.ask(ask({"depth": "png", "color": "jpeg", "gray": "raw"}))
    far = np.asarray(Image.open(io.BytesIO(answer.data[0])))
    number = number_of(far)
    assert np.array_equal(far, depth(number))
    jpeg = Image.open(io.BytesIO(answer.data[1]))
    assert (jpeg.format, jpeg.size, jpeg.mode) == ("JPEG", SIZE, "RGB")
    assert np.abs(np.asarray(jpeg).astype(int) - picture(number)).mean() < 5
    await reader.close()


async def test_readers_share_a_picture_and_never_get_an_old_one(start: Start, recording: Path) -> None:
    camera = start("recorded", "--path", str(recording))
    readers = [await camera.reader() for _ in range(3)]
    first = await readers[0].ask(ask({"color": "jpeg"}))
    answers = await asyncio.gather(*(r.ask(ask({"color": "jpeg"}, after=first.item.number)) for r in readers))
    assert len({a.item.number for a in answers}) == 1
    assert len({a.data[0] for a in answers}) == 1
    # This one is slow: while it does nothing, another sees more than five. It gets the newest, not the next.
    newest = answers[1].item.number
    while newest <= answers[0].item.number + 5:
        newest = (await readers[1].ask(ask({"color": "jpeg"}, after=newest))).item.number
    slow = await readers[0].ask(ask({"color": "jpeg"}, after=answers[0].item.number))
    assert slow.item.number >= newest
    moment = clock.now()
    later = await readers[0].ask(ask({"color": "jpeg"}, taken_after=moment))
    assert later.item.taken > moment
    # A number from before a restart of the program.
    assert (await readers[0].ask(ask({"color": "jpeg"}, after=10**9))).item.number > 0
    assert await refused(readers[0], ask({"color": "jpeg"}, taken_after=clock.now() + 60, wait_ms=100)) == "no_data"
    for reader in readers:
        await reader.close()


async def test_a_reader_that_stops_reading_delays_nobody(start: Start, recording: Path) -> None:
    camera = start("recorded", "--path", str(recording))
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stuck:
        stuck.connect(str(camera.socket))
        stuck.setblocking(False)
        reader = await camera.reader()
        # Asks again and again and never reads an answer, until its requests are no longer taken. Then the other one
        # gets ten pictures, and there is still no room for a request.
        requests, rest = ask({"color": "raw", "depth": "raw"}).to_line() * 100, b""
        after = pictures = 0
        while pictures < 10:
            try:
                rest = rest or requests
                rest = rest[stuck.send(rest) :]
                pictures = 0
            except BlockingIOError:
                answer = await asyncio.wait_for(reader.ask(ask({"gray": "raw"}, after=after)), HANG)
                after, pictures = answer.item.number, pictures + 1
        await reader.close()


async def test_wrong_requests(start: Start, recording: Path) -> None:
    camera = start("recorded", "--path", str(recording))
    reader = await camera.reader()
    assert await refused(reader, ask({"color": "png"})) == "not_supported"
    assert await refused(reader, ask({"scan": "raw"})) == "not_supported"
    assert (await reader.ask(ask({"gray": "raw"}))).data  # the connection stays open
    lines = await Lines.connect(camera.socket)
    for bad in (b"{", b"[]", b'{"want":{}}', b"\xff\xfe"):
        await lines.send(bad + b"\n")
        assert json.loads(await lines.read() or b"")["error"] == "bad_message"
    await lines.send(b'{"want":{"gray":"raw"}' + b" " * 5000)
    assert json.loads(await lines.read() or b"")["error"] == "bad_message"
    assert await lines.read() is None  # closed
    await lines.close()
    await reader.close()


async def test_a_17th_connection_is_refused(start: Start, recording: Path) -> None:
    camera = start("recorded", "--path", str(recording))
    many = [await Lines.connect(camera.socket) for _ in range(16)]
    await many[-1].send(ask({"gray": "raw"}).to_line())
    assert b"number" in (await many[-1].read() or b"")
    extra = await Lines.connect(camera.socket)
    assert json.loads(await extra.read() or b"")["error"] == "busy"
    assert await extra.read() is None
    await many.pop().close()

    async def room() -> SensorReader | None:
        reader = await camera.reader()
        try:
            assert (await reader.ask(ask({"gray": "raw"}))).data
            return reader
        except Refusal as refusal:  # the program has not seen yet that one has gone
            assert refusal.code == "busy"
            await reader.close()
            return None

    reader = await happens(room)
    for lines in (*many, extra):
        await lines.close()
    await reader.close()


async def test_switched_off_in_the_settings(start: Start, recording: Path) -> None:
    camera = start("recorded", "--path", str(recording), mode="off")
    reader = await camera.reader()
    assert await refused(reader, ask({"color": "jpeg"})) == "switched_off"
    await reader.close()
    assert camera.end() == 0
    assert not camera.socket.exists()


async def test_a_damaged_recording_is_named(start: Start, recording: Path) -> None:
    (recording / "000000.depth").write_bytes(b"123")
    camera = start("recorded", "--path", str(recording))
    reader = await camera.reader()
    with pytest.raises(Refusal, match=r"000000\.depth.*another size") as refusal:
        await reader.ask(ask({"color": "jpeg"}))
    assert refusal.value.code == "sensor_missing"
    await reader.close()


async def test_without_the_camera_library(start: Start, tmp_path: Path) -> None:
    camera = start("aurora930", "--path", str(tmp_path / "nothing"))
    reader = await camera.reader()
    assert await refused(reader, ask({"color": "jpeg"})) == "not_installed"
    await reader.close()
    assert camera.end() == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root may read everything")
async def test_a_library_folder_that_may_not_be_read(start: Start, tmp_path: Path) -> None:
    locked = tmp_path / "locked"
    locked.mkdir(mode=0)
    camera = start("aurora930", "--path", str(locked / "camera"))
    reader = await camera.reader()
    try:
        with pytest.raises(Refusal, match=r"libhexodus_camera_aurora930\.so.*Permission denied") as refusal:
            await reader.ask(ask({"gray": "raw"}))
        assert refusal.value.code == "not_installed"
    finally:
        locked.chmod(0o700)
    await reader.close()
    assert camera.end() == 0


async def _soon(reader: SensorReader, request: SensorRequest) -> bytes:
    """The first part of an answer, once the camera is there."""

    async def answered() -> bytes | None:
        try:
            return (await reader.ask(request)).data[0]
        except Refusal as refusal:
            assert refusal.code == "sensor_missing"
            return None

    return await happens(answered)


async def _gone(reader: SensorReader) -> None:
    """Returns when the camera is missing. Before that the last pictures come, and then none for a while."""

    async def missing() -> bool:
        try:
            await reader.ask(ask({"gray": "raw"}, taken_after=clock.now()))
        except Refusal as refusal:
            assert refusal.code in ("no_data", "sensor_missing")
            return refusal.code == "sensor_missing"
        return False

    await happens(missing)


async def test_the_adapter_and_a_camera_that_comes_and_goes(start: Start, tmp_path: Path) -> None:
    state = tmp_path / "camera"
    state.write_text("missing")
    camera = start("aurora930", "--path", str(BUILT.parent / "adapter"), CAMERA_STAND_IN=str(tmp_path))
    reader = await camera.reader()
    assert await refused(reader, ask({"depth": "raw"})) == "sensor_missing"
    state.write_text("works")
    assert set(np.frombuffer(await _soon(reader, ask({"depth": "raw"})), "<u2")) == {1234}
    item = (await reader.ask(ask({"gray": "raw"}))).item
    assert item.library == LibraryFacts(rgb_exposure=1234, capture_timestamp=2**64 - 1)
    lens = item.parts[0].lens
    assert lens and lens.distortion == [0.1, 0.2, 0.3, 0.4, 0.5]
    state.write_text("silent")  # the library works, but no pictures come: 5 s
    await _gone(reader)
    state.write_text("works")
    assert await _soon(reader, ask({"depth": "raw"}))
    await reader.close()
    assert camera.end() == 0
    log = camera.log.read_text()
    assert log.count("stand-in: start") == log.count("stand-in: stop") == log.count("stand-in: close") >= 2


async def test_nobody_waits_while_the_graphics_processor_opens(start: Start, recording: Path, tmp_path: Path) -> None:
    slow, opens = str(BUILT.parents[1] / "compute/cuda-slow"), tmp_path / "opens"
    camera = start("recorded", "--path", str(recording), LD_LIBRARY_PATH=slow, CUDA_STAND_IN_OPENS_WITH=str(opens))
    pictures, features = await camera.reader(), await camera.reader()
    assert await refused(features, ask({"features": "table"}, wait_ms=500)) == "no_data"
    computed = asyncio.create_task(features.ask(ask({"features": "table", "depth": "raw"}, wait_ms=9000)))
    after = 0
    for _ in range(6):  # who had to wait for the opening got none
        after = (await pictures.ask(ask({"gray": "raw"}, after=after))).item.number
    assert not computed.done()
    opens.touch()
    item = (await computed).item
    assert item.number >= after  # not of the set with which the opening began
    assert "Features are computed by cuda" in camera.log.read_text()
    # Without `after` a reader does not get what was computed long before it asked.
    paused = clock.now()
    for _ in range(10):
        after = (await pictures.ask(ask({"gray": "raw"}, after=after))).item.number
    assert (await features.ask(ask({"features": "table"}))).item.taken > paused
    await pictures.close()
    await features.close()


async def test_the_lens_comes_with_the_first_answer_that_succeeds(start: Start, recording: Path) -> None:
    failing = str(BUILT.parent / "compute-fails-once")
    camera = start("recorded", "--path", str(recording), LD_LIBRARY_PATH=failing)
    reader = await camera.reader()
    request = ask({"color": "jpeg", "features": "table"})
    with pytest.raises(Refusal, match="the stand-in failed") as refusal:
        await reader.ask(request)
    assert refusal.value.code == "internal"
    later = ask({"color": "jpeg", "features": "table"}, taken_after=clock.now())  # not the picture that failed
    lens = (await reader.ask(later)).item.parts[0].lens
    assert lens and lens.model_dump() == LENS
    assert (await reader.ask(request)).item.parts[0].lens is None
    await reader.close()


@pytest.mark.slow
async def test_a_graphics_processor_that_hangs_while_it_opens(start: Start, recording: Path) -> None:
    slow = str(BUILT.parents[1] / "compute/cuda-slow")
    begin = time.monotonic()
    camera = start("recorded", "--path", str(recording), LD_LIBRARY_PATH=slow, CUDA_STAND_IN_OPENS_WITH="/nowhere")
    reader = await camera.reader()
    with pytest.raises(ConnectionError):  # 20 s, then the program ends itself
        while True:
            assert await refused(reader, ask({"features": "table"})) == "no_data"
    assert time.monotonic() - begin > 15
    await reader.close()
    assert camera.process.wait(HANG) == 1
    assert len((camera.socket.parent / "camera-gpu-hung").read_text().splitlines()) == 1


@pytest.mark.slow
async def test_a_graphics_processor_that_hangs(start: Start, recording: Path) -> None:
    hanging = str(BUILT.parents[1] / "compute/cuda-hangs")
    camera = start("recorded", "--path", str(recording), LD_LIBRARY_PATH=hanging)
    for _ in range(2):
        reader = await camera.reader()
        assert (await reader.ask(ask({"color": "jpeg"}))).data
        with pytest.raises(ConnectionError):  # 5 s, then the program ends itself
            while True:
                assert await refused(reader, ask({"features": "table"}, wait_ms=9000)) == "no_data"
        await reader.close()
        assert camera.process.wait(HANG) == 1
        camera.start()  # as systemd does
    reader = await camera.reader()
    answer = await reader.ask(ask({"features": "table"}))
    assert answer.item.parts[0].by == "cpu"
    assert "hung twice" in camera.log.read_text()
    await reader.close()


async def test_the_simulator_sends_pictures(start: Start, tmp_path: Path) -> None:
    """The lines and bytes of src/hexodus_robot/sim/README.md, in pieces of any size."""
    camera = start("simulated", "--path", str(tmp_path))
    reader = await camera.reader()
    assert await refused(reader, ask({"color": "raw"})) == "sensor_missing"
    y = np.arange(64 * 48, dtype=np.uint16).astype(np.uint8)
    stop = threading.Event()

    def simulator() -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(tmp_path / "camera-sim.sock"))
            listener.listen(1)
            link, _ = listener.accept()
            with link:
                for number in itertools.count():
                    if stop.is_set():
                        return
                    about = {"taken": clock.now(), "width": 64, "height": 48, "color": 4608, "depth": 6144}
                    line = json.dumps(about | {"lens": LENS, "new": True}).encode() + b"\n"
                    data = line + y.tobytes() + b"\x80" * 1536 + depth(number % 5).tobytes()
                    for piece in (data[:100], data[100:500], data[500:5000], data[5000:]):
                        link.sendall(piece)
                        time.sleep(0.002)

    thread = threading.Thread(target=simulator, daemon=True)
    thread.start()
    await _soon(reader, ask({"gray": "raw"}))
    after = 0
    for _ in range(20):
        answer = await reader.ask(ask({"gray": "raw", "depth": "raw", "color": "raw"}, after=after))
        after = answer.item.number
        assert answer.data[0] == y.tobytes()
        far = np.frombuffer(answer.data[1], "<u2").reshape(48, 64)
        assert np.array_equal(far, depth(number_of(far)))
        assert answer.data[2] == y.repeat(3).tobytes()  # gray, so red, green and blue are the brightness
    stop.set()
    await asyncio.to_thread(thread.join)
    await _gone(reader)
    await reader.close()


@pytest.mark.slow
async def test_a_recording_of_the_robot_can_be_played(start: Start, tmp_path: Path) -> None:
    """The whole way: simulated robot, this program, web, Python client, example program, and this program again."""
    from hexodus_robot.sim import Simulation

    try:
        guard_program()
    except FileNotFoundError as missing:
        pytest.skip(str(missing))
    with Simulation() as robot:
        example = [sys.executable, str(TREE / "client/examples/record_pictures.py")]
        environment = os.environ | robot.env
        await asyncio.to_thread(subprocess.run, example, cwd=tmp_path, env=environment, check=True, timeout=HANG)
        assert "hexodus-camera" in (robot.logs / "camera.log").read_text()  # not its stand-in
    folder = tmp_path / "recording"
    stored = {(folder / f"{number:06}.depth").read_bytes() for number in range(50)}
    reader = await start("recorded", "--path", str(folder)).reader()
    answer = await reader.ask(ask({"color": "raw", "depth": "raw", "features": "table"}))
    assert answer.data[1] in stored
    assert answer.item.parts[0].lens
    assert answer.item.parts[0].lens.model_dump() == json.loads((folder / "recording.json").read_text())["lens"]
    await reader.close()


@pytest.fixture
async def systemd(tmp_path: Path) -> AsyncIterator[tuple[str, list[bytes]]]:
    heard: list[bytes] = []
    loop = asyncio.get_running_loop()
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as listener:
        listener.bind(str(tmp_path / "notify"))
        listener.setblocking(False)
        loop.add_reader(listener, lambda: heard.append(listener.recv(100)))
        yield str(tmp_path / "notify"), heard
        loop.remove_reader(listener)


async def test_systemd_is_told(start: Start, recording: Path, systemd: tuple[str, list[bytes]]) -> None:
    address, heard = systemd
    camera = start("recorded", "--path", str(recording), NOTIFY_SOCKET=address)
    await happens(lambda: heard.count(b"WATCHDOG=1") >= 2)  # nobody asks anything
    assert heard[0] == b"READY=1"
    assert await asyncio.to_thread(camera.end) == 0
    await happens(lambda: heard[-1] == b"STOPPING=1")
    assert "The camera is started" not in camera.log.read_text()  # it was left alone


@pytest.mark.parametrize("arguments", [[], ["--source"], ["--source", "webcam"], ["--port", "x"]])
def test_wrong_use(arguments: list[str]) -> None:
    ended = subprocess.run([BUILT, *arguments], capture_output=True, text=True, timeout=HANG)
    assert ended.returncode == 2
    assert "Usage" in ended.stderr
