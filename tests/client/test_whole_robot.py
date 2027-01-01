"""The Python client and the assistant's tools against the whole simulated robot: guard, gait, web program, sensors."""

import asyncio
import contextlib
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import time
from collections.abc import AsyncGenerator, Iterator
from pathlib import Path

import httpx
import pytest
from mcp_types import TextContent
from websockets.asyncio.client import connect

from hexodus import ConnectionLost, HeldByOther, OutOfLimits, Robot, State, Stopped
from mcp import Client
from patience import HANG, meanwhile, pause, until
from rospider_os import paths
from rospider_os.mcp.tools import make_server
from rospider_os.sim import Simulation

EXAMPLES = Path(__file__).parents[2] / "client/examples"
ASSISTANT = "the-key-of-the-assistant-in-this-test"


EVERYWHERE = ["first_ten_lines", "stream_limb", "walk_and_point", "any_robot", "color_and_depth", "new_sensor"]


def _missing() -> str:
    try:
        paths.guard_program()
    except FileNotFoundError as missing:
        return str(missing)
    return "" if importlib.util.find_spec("rospider_os.motion.__main__") else "the walking program is missing"


pytestmark = [pytest.mark.slow, pytest.mark.skipif(bool(_missing()), reason=_missing())]


@pytest.fixture
def sim(monkeypatch: pytest.MonkeyPatch) -> Iterator[Simulation]:
    simulation = Simulation()
    key = simulation.folder / "etc/secrets/web/assistant-key"
    key.write_text(hashlib.sha256(ASSISTANT.encode()).hexdigest() + "\n", encoding="ascii")
    with simulation as robot:
        for name in ("HEXODUS_ADDRESS", "HEXODUS_KEY"):
            monkeypatch.setenv(name, robot.env[name])
        until(lambda: "motion_missing" not in {w["code"] for w in robot.witness.state["warnings"]})
        yield robot


@pytest.mark.parametrize("name", EVERYWHERE)
def test_example(sim: Simulation, tmp_path: Path, name: str) -> None:
    command = [sys.executable, str(EXAMPLES / f"{name}.py")]
    done = subprocess.run(command, env=sim.env, cwd=tmp_path, capture_output=True, text=True, timeout=HANG, check=False)
    assert done.returncode == 0, done.stderr


def test_a_program_records_a_video(sim: Simulation, tmp_path: Path) -> None:
    with Robot() as robot:
        begun, name = time.monotonic(), robot.record_video(seconds=20)
        pause(sim.witness, 3)
        robot.end_video()
        [video] = robot.media()
        assert (video.name, video.kind) == (name, "video")
        assert video.seconds is not None and 2 < video.seconds < time.monotonic() - begun + 0.1
        robot.download(name, str(tmp_path / "video.webm"))
        assert (tmp_path / "video.webm").stat().st_size == video.bytes


def test_a_program_closes_a_gripper_that_it_finds_too_far_open() -> None:
    """Opened by hand while the motors were off. As a target the guard refuses that angle."""
    with Simulation(physics=False, programs={"guard", "motion", "web"}) as sim:
        servos = sim.hardware.body.servos
        i = servos.names.index("gripper")
        with sim.hardware.lock:
            servos.angle[i] = servos.wanted[i] = 1.22
        with Robot(sim.env["HEXODUS_ADDRESS"], key=sim.env["HEXODUS_KEY"]) as robot:
            until(lambda: robot.state().joints.measured[i] > 1.2)
            closed, opened = robot.description.joints["gripper"].opening or (0, 0)
            with robot.control("closes it") as c:
                c.arm()
                with pytest.raises(OutOfLimits):
                    c.move_joints({"gripper": 1.0}, seconds=1)
                c.gripper(0.5)
            until(lambda: robot.state().joints.measured[i] == pytest.approx((closed + opened) / 2, abs=0.03))


def test_a_program_drives(sim: Simulation) -> None:
    with Robot() as robot, robot.control("whole robot") as c:
        c.arm()
        c.stand()
        assert robot.state().posture == "standing"
        way = c.walk(forward=0.1, seconds=3)
        assert way.commanded[0] == pytest.approx(0.3, abs=0.03)
        assert way.estimated[0] == pytest.approx(0.3, abs=0.08)
        for gait, does in robot.description.gaits.items():
            way = c.walk(forward=0.15, steps=2, gait=gait)
            assert way.speed.forward == pytest.approx(does.max_speed.forward)
        c.pose(roll=0.05)
        c.move_joints({"limb_yaw": 0.5}, seconds=1)
        place = list(robot.description.joints).index("limb_yaw")
        assert robot.state().joints.commanded[place] == pytest.approx(0.5, abs=0.001)
        with pytest.raises(OutOfLimits):
            c.pose(roll=2)
        assert not c.gripper(0.5)
        assert robot.camera.frame("color", "depth").color.any()
        assert robot.lidar.scan().ranges.size
        with Robot() as second, pytest.raises(HeldByOther):
            second.control("another")

        def soon() -> None:
            until(lambda: sim.witness.state["status"] == "moving")
            pause(sim.witness, 0.5)
            robot.stop("enough")

        with meanwhile(soon), pytest.raises(Stopped) as stopped:
            c.walk(forward=0.1, seconds=10)
        assert stopped.value.reason == "enough"
    with Robot() as robot, pytest.raises(Stopped):
        robot.control("again")


def test_one_program_right_after_another(sim: Simulation) -> None:
    """After a walk the limb may fall for a while when the servos let go. The simulated board fails the run when the
    next program's arming pulls it back."""
    with Robot() as robot:
        for seconds in (0.12, 0.2, 0.0):  # as the start of a program takes
            with robot.control("walk") as c:
                c.arm()
                c.stand()
                c.walk(forward=0.1, seconds=5)
                c.lie_down()
            pause(sim.witness, seconds)


def test_a_guard_that_dies(sim: Simulation) -> None:
    with Robot() as robot, robot.control("dies") as c:
        c.arm()
        sim.kill("guard")
        with pytest.raises(ConnectionLost):  # the next order after it was noticed
            until(c.drive)

    def after() -> State | None:
        with contextlib.suppress(ConnectionLost), Robot() as robot:  # until the guard has started again
            return robot.state()
        return None

    assert until(after).holder is None


@contextlib.asynccontextmanager
async def page_that_allows(sim: Simulation) -> AsyncGenerator[None]:
    """A signed-in page of the owner, who says yes to the assistant."""
    own = {"Origin": sim.address}
    async with httpx.AsyncClient(base_url=sim.address, headers=own, timeout=HANG) as http:
        answer = await http.post("/api/v1/login", json={"password": sim.password, "name": "Laptop"})
        answer.raise_for_status()
        own["Cookie"] = "; ".join(f"{name}={value}" for name, value in http.cookies.items())

    visible = '{"t":"visible","v":1,"id":1,"visible":true}'
    noticed = asyncio.Event()

    async def stay() -> None:
        while True:  # a page that has been silent for 3 s counts as gone
            await page.send(visible)
            await asyncio.sleep(1)

    async def answer_it() -> None:
        seen = 0
        async for text in page:
            message = json.loads(text)
            seen = max(seen, message.get("round", 0))
            if message.get("id") == 1:
                assert message["ok"]
                noticed.set()
            if message.get("what") == "asked":
                yes = {"t": "allow_assistant", "v": 1, "id": 2, "seen": seen, "client": message["client"]}
                await page.send(json.dumps(yes))

    async with connect(
        sim.address.replace("http", "ws") + "/api/v1/live",
        additional_headers=own,
        open_timeout=HANG,
        ping_interval=None,
    ) as page:
        await page.send('{"t":"hello","v":1}')
        tasks = [asyncio.create_task(answer_it()), asyncio.create_task(stay())]
        await asyncio.wait_for(noticed.wait(), HANG)
        yield
        for task in tasks:
            task.cancel()


async def test_the_assistant_walks(sim: Simulation, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEXODUS_KEY", ASSISTANT)

    async def call(name: str, **arguments: object) -> str:
        result = await assistant.call_tool(name, arguments)
        text = "\n".join(part.text for part in result.content if isinstance(part, TextContent))
        return f"refused: {text}" if result.is_error else text

    async with Client(make_server()) as assistant:
        assert "State: watching" in await call("get_state")
        assert "not_allowed" in await call("request_control", reason="nobody sees this")
        async with page_that_allows(sim):
            text = await call("look_around")
            assert "own legs" in text
            assert min(map(float, re.findall(r"([\d.]+) m$", text, re.MULTILINE))) > 0.3, text
            assert "The owner allowed it" in await call("request_control", reason="to the door")
            assert "The robot stands." in await call("posture", to="stand")
            text = await call("move", forward=0.1, seconds=3)
            way = re.search(r"not noticed: ([\d.]+) m forward", text)
            assert way, text
            assert float(way[1]) == pytest.approx(0.3, abs=0.08)
            # From rest with a second of sound before, and by an angle: the walking program ends both.
            text = await call("move", forward=0.1, meters=0.2)
            assert text.startswith("Walked 0.2 meters") and "Measured with the lidar: 0.20 m forward" in text, text
            assert "turned 45 degrees" in await call("move", turn=20, degrees=45)
            assert "s ago" in await call("take_picture")
            assert "behind: not known" in await call("look_around")
            assert "The robot lies" in await call("posture", to="lie_down")
            assert "Call request_control first" in await call("move", forward=0.1)
            assert "latched" in await call("stop", reason="a cat\nahead")
            assert "still stopped" in await call("get_state")
