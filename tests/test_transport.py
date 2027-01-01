"""Lines, sensor sockets, systemd messages."""

import asyncio
import json
import os
import socket
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from patience import HANG, happens, meanwhile, until
from rospider_os import clock
from rospider_os.messages import Refusal
from rospider_os.messages.sensors import Form, Lens, Part, SensorRequest
from rospider_os.transport import (
    BlockingLines,
    Lines,
    LineServer,
    LineTooLong,
    Rate,
    SensorReader,
    SensorServer,
    notify,
)


async def _echo(lines: Lines) -> None:
    while (line := await lines.read()) is not None:
        await lines.send(line + b"\n")


async def test_lines(tmp_path: Path) -> None:
    path = tmp_path / "a.sock"
    path.touch()  # left over
    server = LineServer(path, _echo, limit=100, mode=0o600)
    await server.start()
    assert path.stat().st_mode & 0o777 == 0o600
    client = await Lines.connect(path)
    await client.send(b"one\ntw", b"o\n")
    assert [await client.read(), await client.read()] == [b"one", b"two"]
    await server.close()
    assert await client.read() is None
    assert not path.exists()
    await client.close()


async def test_a_line_that_is_too_long(tmp_path: Path) -> None:
    seen = asyncio.Event()

    async def handle(lines: Lines) -> None:
        with pytest.raises(LineTooLong):
            await lines.read()
        seen.set()

    server = LineServer(tmp_path / "a.sock", handle, limit=100)
    await server.start()
    for data in (b"x" * 5000, b"x" * 150 + b"\n"):
        seen.clear()
        client = await Lines.connect(tmp_path / "a.sock")
        await client.send(data)
        await asyncio.wait_for(seen.wait(), HANG)
        await client.close()
    await server.close()


async def test_seventeenth_connection_is_refused(tmp_path: Path) -> None:
    server = LineServer(tmp_path / "a.sock", _echo, limit=100, refused=b"busy\n")
    await server.start()
    clients = [await Lines.connect(tmp_path / "a.sock") for _ in range(16)]
    for client in clients:
        await client.send(b"x\n")
        assert await client.read() == b"x"
    late = await Lines.connect(tmp_path / "a.sock")
    assert await late.read() == b"busy"
    assert await late.read() is None
    for client in (late, *clients):
        await client.close()
    await server.close()


async def test_offers_are_dropped_while_the_reader_is_slow(tmp_path: Path) -> None:
    result: asyncio.Future[list[bool]] = asyncio.get_running_loop().create_future()

    async def handle(lines: Lines) -> None:
        result.set_result([lines.offer(b"x" * 60000 + b"\n") for _ in range(50)])
        await lines.read()

    server = LineServer(tmp_path / "a.sock", handle, limit=100)
    await server.start()
    client = await Lines.connect(tmp_path / "a.sock")
    sent = await asyncio.wait_for(result, HANG)
    assert sent[0] and not sent[-1]
    for _ in range(sum(sent)):
        line = await client.read()
        assert line and len(line) == 60000
    await client.close()
    await server.close()


async def test_a_program_that_was_held_up_does_not_call_the_other_side_silent(tmp_path: Path) -> None:
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(tmp_path / "late.sock"))
    listener.listen()
    lines = await Lines.connect(tmp_path / "late.sock")
    other, _ = listener.accept()
    with pytest.raises(TimeoutError):
        await lines.read_within(0.01)
    reading = asyncio.create_task(lines.read_within(0.01))
    await asyncio.sleep(0)
    other.sendall(b"here\n")
    begun = time.monotonic()
    until(lambda: time.monotonic() > begun + 0.05)  # the whole program stands still until its time is over
    assert await reading == b"here"
    other.close()
    assert await lines.read_within(HANG) is None
    await lines.close()
    listener.close()


def test_blocking_lines(tmp_path: Path) -> None:
    path = tmp_path / "m.sock"
    with pytest.raises(FileNotFoundError):
        BlockingLines(path)
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(path))
    listener.listen()
    client = BlockingLines(path, limit=100)
    other, _ = listener.accept()
    assert client.wait(0) == []
    with meanwhile(lambda: other.sendall(b"one\ntwo\nthr")):
        assert client.wait(HANG) == [b"one", b"two"]
    start = time.monotonic()
    assert client.wait(0.05) == []
    assert time.monotonic() - start >= 0.05
    other.sendall(b"ee\n")
    assert client.wait(HANG) == [b"three"]
    client.send(b"plan\n")
    assert other.recv(100) == b"plan\n"
    other.sendall(b"x" * 101)
    with pytest.raises(LineTooLong):
        client.wait(HANG)
    other.close()
    listener.close()
    client.close()


def test_rate() -> None:
    rate = Rate(2, 1.0)
    assert [rate.ok(t) for t in (0.0, 0.1, 0.2, 1.0, 1.05, 1.1)] == [True, True, False, True, False, True]


LENS = Lens(fx=1, fy=1, cx=1, cy=1, distortion=[])


class _Camera:
    def __init__(self) -> None:
        self.rendered = 0

    def render(self, item: bytes, kind: str, form: Form) -> tuple[Part, bytes]:
        self.rendered += 1
        data = item if form == "raw" else b"jpeg of " + item
        return Part.model_validate({"kind": kind, "as": form, "bytes": len(data), "lens": LENS}), data


@pytest.fixture
async def sensor(tmp_path: Path) -> AsyncIterator[tuple[SensorServer[bytes], _Camera, SensorReader]]:
    camera = _Camera()
    server = SensorServer(tmp_path / "camera.sock", "camera_color", {"color": ("raw", "jpeg")}, camera.render)
    await server.start()
    reader = await SensorReader.connect(tmp_path / "camera.sock")
    yield server, camera, reader
    await reader.close()
    await server.close()


type Sensor = tuple[SensorServer[bytes], _Camera, SensorReader]


def _want(form: Form = "raw", **more: float) -> SensorRequest:
    return SensorRequest.model_validate({"want": {"color": form}, "wait_ms": 50} | more)


async def test_sensor_item(sensor: Sensor) -> None:
    server, camera, reader = sensor
    server.publish(b"one", clock.now())
    first = await reader.ask(_want())
    assert (first.item.number, first.data, first.item.frame) == (1, [b"one"], "camera_color")
    assert first.item.parts[0].lens == LENS
    second = await reader.ask(_want("jpeg"))
    assert second.data == [b"jpeg of one"]
    assert second.item.parts[0].lens is None
    await reader.ask(_want())
    assert camera.rendered == 2
    assert server.last_request > 0


async def test_sensor_waits_for_a_newer_item(sensor: Sensor) -> None:
    server, _, reader = sensor
    server.publish(b"one", clock.now())
    with pytest.raises(Refusal, match="no_data"):
        await reader.ask(_want(after=1))

    async def answer(request: SensorRequest, *items: tuple[bytes, float]) -> list[bytes]:
        """Each item comes while the request is waiting."""
        asked, task = clock.now(), asyncio.create_task(reader.ask(request))
        await happens(lambda: server.last_request > asked)
        for item, taken in items:
            assert not task.done()
            server.publish(item, taken)
            await asyncio.sleep(0)
        return (await task).data

    assert await answer(_want(after=1, wait_ms=10_000), (b"two", clock.now())) == [b"two"]
    now = clock.now()
    items = (b"too old", now), (b"three", now + 0.001)
    assert await answer(_want(taken_after=now, wait_ms=10_000), *items) == [b"three"]


async def test_sensor_forgets_numbers_of_an_earlier_start(sensor: Sensor) -> None:
    server, _, reader = sensor
    server.publish(b"one", clock.now())
    assert (await reader.ask(_want(after=900))).item.number == 1


async def test_sensor_hands_out_nothing_old(sensor: Sensor) -> None:
    server, _, reader = sensor
    server.publish(b"old", clock.now() - 2)
    with pytest.raises(Refusal, match="no_data"):
        await reader.ask(_want())


async def test_sensor_errors_leave_the_connection_open(sensor: Sensor) -> None:
    server, _, reader = sensor
    server.fail("sensor_missing", "no camera on USB")
    with pytest.raises(Refusal, match="sensor_missing: no camera"):
        await reader.ask(_want())
    with pytest.raises(Refusal, match="not_supported"):
        await reader.ask(SensorRequest(want={"depth": "raw"}))
    server.publish(b"back", clock.now())
    assert (await reader.ask(_want())).data == [b"back"]


async def test_sensor_program_ends(sensor: Sensor) -> None:
    server, _, reader = sensor
    asked, task = clock.now(), asyncio.create_task(reader.ask(_want(wait_ms=10_000)))
    await happens(lambda: server.last_request > asked)
    await server.close()
    with pytest.raises(ConnectionError):
        await task


SCAN = {"kind": "scan", "as": "raw", "bytes": 16, "count": 2, "first_angle": 0.0, "step": 0.1, "seconds": 0.1}
ITEM = {"number": 1, "now": 1.0, "taken": 1.0, "frame": "lidar_link", "parts": [SCAN]}


@pytest.mark.parametrize(
    "sent",
    [
        b"",
        json.dumps(ITEM).encode() + b"\n12345678",  # the rest never comes
        b"\x00\xff noise\n",
        b"x" * 70_000 + b"\n",
        json.dumps(ITEM | {"parts": [SCAN | {"bytes": 15}]}).encode() + b"\n" + b"x" * 15,
        json.dumps(ITEM | {"parts": [SCAN, SCAN]}).encode() + b"\n" + b"x" * 32,
        json.dumps(ITEM | {"parts": [SCAN | {"kind": "color"}]}).encode() + b"\n" + b"x" * 16,
    ],
    ids=["hangs", "half an answer", "noise", "long line", "odd scan", "more parts", "other part"],
)
async def test_a_sensor_program_that_hangs_or_sends_nonsense_counts_as_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sent: bytes
) -> None:
    monkeypatch.setattr("rospider_os.transport.sensors.ANSWER", 0.2)

    async def nonsense(lines: Lines) -> None:
        assert await lines.read()
        await lines.send(sent)
        await lines.read()  # and nothing more

    server = LineServer(tmp_path / "lidar.sock", nonsense, 4096)
    await server.start()
    reader = await SensorReader.connect(tmp_path / "lidar.sock")
    async with asyncio.timeout(HANG):
        with pytest.raises(ConnectionError):
            await reader.ask(SensorRequest(want={"scan": "raw"}, wait_ms=50))
    await reader.close()
    await server.close()


def test_notify(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    assert not notify("READY=1")
    for address, bound in ((str(tmp_path / "n"), str(tmp_path / "n")), (f"@rospider-{os.getpid()}", None)):
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as listener:
            listener.bind(bound or "\0" + address[1:])
            monkeypatch.setenv("NOTIFY_SOCKET", address)
            assert notify("WATCHDOG=1")
            assert listener.recv(100) == b"WATCHDOG=1"


def test_clock() -> None:
    before = time.clock_gettime(time.CLOCK_MONOTONIC)
    assert before <= clock.now() <= time.clock_gettime(time.CLOCK_MONOTONIC)
    assert len(clock.boot_id()) == 36
