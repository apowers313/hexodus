"""The whole robot in a folder: programs start, start again, and end."""

import asyncio
import contextlib
import io
import socket
import sys
import time
from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image

from hexodus.wire.messages import Refusal
from hexodus.wire.messages.sensors import SensorItem, SensorRequest
from hexodus.wire.sensors import SensorReader
from hexodus_robot.robotfile import load_robot
from hexodus_robot.sim import Simulation, SimulationFailed
from hexodus_robot.sim.run import Program, hold_port
from hexodus_robot.web.door import Door, network_listener
from patience import HANG, happens, until

SMALL = Path(__file__).parents[1] / "robots/small/robot.toml"


def _ask(socket: Path, **want: str) -> tuple[SensorItem, list[bytes]]:
    async def ask() -> tuple[SensorItem, list[bytes]]:
        async def connected() -> SensorReader | None:
            with contextlib.suppress(OSError):
                return await SensorReader.connect(socket)
            return None

        async def answered() -> tuple[SensorItem, list[bytes]] | None:
            with contextlib.suppress(Refusal):  # the sensor starts
                answer = await reader.ask(SensorRequest.model_validate({"want": want, "wait_ms": 1000}))
                return answer.item, answer.data
            return None

        reader = await happens(connected)
        try:
            return await happens(answered)
        finally:
            await reader.close()

    return asyncio.run(ask())


@pytest.mark.parametrize("compiled", [True, False])
def test_sensors_arrive_through_their_programs(compiled: bool) -> None:
    robot = Simulation(programs={"lidar", "camera"})
    if not compiled:  # as in a package from pip
        command = [sys.executable, "-m", "hexodus_robot.sim.pictures"]
        robot.programs["camera"] = Program("camera", command, robot.env, robot.logs / "camera.log")
    with robot:
        item, data = _ask(robot.run / "sensors/lidar/lidar.sock", scan="raw")
        distances = np.frombuffer(data[0], "<f4")[: item.parts[0].count]
        assert item.frame == "lidar_link"
        assert np.nanmin(distances) > 0.02  # the robot itself: the real lidar sees its body from 25 mm on
        assert 1.4 < np.nanmedian(distances) < 3.5
        item, (jpeg, gray, depth) = _ask(
            robot.run / "sensors/camera/camera.sock", color="jpeg", gray="raw", depth="raw"
        )
        assert Image.open(io.BytesIO(jpeg)).size == (640, 400)
        assert len(gray) == 256000 and len(depth) == 512000
        assert item.parts[0].lens and item.parts[0].lens.fx == 422.0

        folder, first = robot.folder, robot.programs["lidar"].pid
        assert first
        robot.kill("lidar")
        until(lambda: robot.programs["lidar"].pid not in (None, first))
        _ask(robot.run / "sensors/lidar/lidar.sock", scan="raw")
        second = robot.programs["lidar"].pid
    assert not folder.exists()
    assert second and not Path(f"/proc/{second}").exists()


def test_the_web_program_knows_key_and_password() -> None:
    with Simulation(physics=False, programs={"web"}) as robot:
        about = httpx.get(
            f"{robot.address}/api/v1/robot", headers={"Authorization": f"Bearer {robot.key}"}, timeout=HANG
        )
        assert about.status_code == 200, about.text
        assert httpx.get(f"{robot.address}/api/v1/robot", timeout=HANG).status_code == 401
        assert (robot.folder / "etc/secrets/web/password").stat().st_mode & 0o077 == 0


def test_no_other_simulator_takes_a_port_before_the_web_program_listens() -> None:
    with hold_port() as ours, socket.socket() as other:
        address: tuple[str, int] = ours.getsockname()
        with pytest.raises(OSError, match="in use"):
            other.bind(address)
        web = network_listener(*address, Door())
        with contextlib.closing(web):
            web.listen()
            socket.create_connection(address, timeout=HANG).close()


def test_a_test_that_breaks_a_rule_fails(tmp_path: Path) -> None:
    robot = Simulation(physics=False, programs=set(), folder=tmp_path)
    with pytest.raises(SimulationFailed, match="nobody had asked where it is") as failure, robot:
        robot.judge.move(time.monotonic(), [(1, 500)], 0.03)
    assert "Logs:" in str(failure.value)


def test_another_robot_from_a_file(tmp_path: Path) -> None:
    robot = Simulation(SMALL, programs=set(), folder=tmp_path)
    assert robot.robot == load_robot("small")
    assert robot.joined.owner.robot == "small"
    assert (tmp_path / "robots/small/robot.json").exists()
    robot.close()
    assert tmp_path.exists()


def test_wrong_settings_and_gaits(tmp_path: Path) -> None:
    with pytest.raises(SimulationFailed, match="walk_speed"):
        Simulation(owner="[limits]\nwalk_speed = 9.0", programs=set())
    with pytest.raises(FileNotFoundError, match="is not a gait"):
        Simulation(gait=tmp_path, programs=set())
