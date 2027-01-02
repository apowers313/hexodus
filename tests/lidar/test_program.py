"""The lidar program as it is started, on a pseudo terminal in place of the serial line."""

import asyncio
import contextlib
import os
import pty
import signal
import struct
import sys
import tty
from collections.abc import AsyncGenerator
from pathlib import Path

import numpy as np
import pytest

from hexodus.wire import clock
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.sensors import SensorRequest
from hexodus.wire.sensors import Answer, SensorReader
from hexodus_robot import settings
from hexodus_robot.lidar.turns import checksum
from patience import HANG, happens

SCAN = SensorRequest(want={"scan": "raw"}, wait_ms=3000)


@pytest.fixture
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("RUN", "ETC", "VAR"):
        (tmp_path / name).mkdir()
        monkeypatch.setenv(f"HEXODUS_{name}", str(tmp_path / name))
    settings.join_and_store()
    return tmp_path / "RUN"


@contextlib.asynccontextmanager
async def program(port: Path) -> AsyncGenerator[asyncio.subprocess.Process]:
    process = await asyncio.create_subprocess_exec(sys.executable, "-m", "hexodus_robot.lidar", "--port", str(port))
    try:
        yield process
    finally:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()


async def turn_head(line: int) -> None:
    """Ten turns a second, 500 points each, everything 1.5 m away."""
    packet, start = 0, clock.now()
    while True:
        while packet * 12 / 5000 < clock.now() - start:
            first = packet * 12 * 72 % 36000
            stamp = int(packet * 2.4) % 30000
            values = (3600, first, *(12 * [1500, 80]), (first + 11 * 72) % 36000, stamp)
            body = struct.pack("<2sHH" + 12 * "HB" + "HH", b"\x54\x2c", *values)
            os.write(line, body + bytes([checksum(body)]))
            packet += 1
        await asyncio.sleep(0.005)


async def connect(path: Path) -> SensorReader:
    async def connected() -> SensorReader | None:
        with contextlib.suppress(OSError):
            return await SensorReader.connect(path)
        return None

    return await happens(connected)


async def test_scans_a_lost_port_and_an_orderly_end(folders: Path, tmp_path: Path) -> None:
    device = tmp_path / "lidar"
    async with program(device) as process:
        reader = await connect(folders / "sensors/lidar/lidar.sock")
        with pytest.raises(Refusal, match="sensor_missing"):  # it has started before the lidar was there
            await reader.ask(SCAN)
        for _ in range(2):  # plugged in, pulled out, plugged in again
            line, far = pty.openpty()
            tty.setraw(line)
            device.unlink(missing_ok=True)
            device.symlink_to(os.ttyname(far))
            os.close(far)
            asked, head = clock.now(), asyncio.create_task(turn_head(line))

            async def answered() -> Answer | None:
                with contextlib.suppress(Refusal):
                    return await reader.ask(SCAN)
                return None

            answer: Answer = await happens(answered)
            [part] = answer.item.parts
            assert answer.item.frame == "lidar_link"
            assert part.count in (499, 500, 501)
            assert part.step is not None and part.step < 0
            assert part.bytes == 8 * part.count
            distances, strengths = np.frombuffer(answer.data[0], "<f4").reshape(2, -1)
            assert np.nanmax(distances) == np.nanmin(distances) == 1.5
            assert np.nanmax(strengths) == 80
            assert np.isnan(distances).sum() == pytest.approx(167, abs=2)  # hidden behind the robot
            assert asked < answer.item.taken < answer.item.now - 0.05  # the middle of the turn, seen after its end
            with pytest.raises(OSError):  # the port is ours alone
                os.close(os.open(device, os.O_RDONLY | os.O_NOCTTY))
            head.cancel()
            os.close(line)

            async def missing() -> bool:
                try:
                    await reader.ask(SCAN)
                except Refusal as refusal:
                    return refusal.code == "sensor_missing"
                return False

            await happens(missing)
        await reader.close()
        process.send_signal(signal.SIGTERM)
        assert await asyncio.wait_for(process.wait(), HANG) == 0
        assert not (folders / "sensors/lidar/lidar.sock").exists()


async def test_a_robot_without_a_lidar(folders: Path) -> None:
    (folders.parent / "ETC/robot.toml").write_text(
        'format = 1\nrobot = "small"\nboard = "laptop"\npower = "bench-supply"\n'
    )
    joined = settings.join_and_store()
    assert joined.owner.robot == "small", joined.refused
    async with program(Path("/dev/null")) as process:
        assert await asyncio.wait_for(process.wait(), HANG) == 0
