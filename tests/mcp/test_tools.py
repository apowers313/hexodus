"""The assistant's tools on the simulated robot of the library's tests, called as an assistant calls them."""

import asyncio
import base64
import math
import os
import re
import sys
import threading
import time
from collections.abc import AsyncGenerator, Callable, Iterator
from typing import Any

import pytest
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp_types import CallToolResult, ImageContent, TextContent

import patience
from hexodus_robot.mcp import listing
from hexodus_robot.mcp.tools import make_server
from hexodus_robot.paths import TREE
from mcp import Client
from script import KEY, Script
from simulated import PageAtGuard, SimulatedRobot, built


class Owner:
    """In front of an open page: what it answers to a question of the assistant."""

    def __init__(self, robot: SimulatedRobot) -> None:
        self._robot, self._page = robot, robot.page
        self._read = len(self._page.events)
        self.answer: bool | None = True  # None: it thinks
        self.questions: list[str] = []
        self._end = threading.Event()
        self._thread = threading.Thread(target=self._look, daemon=True)
        self._thread.start()

    def _look(self) -> None:
        while not self._end.is_set():
            time.sleep(0.02)
            for event in self._page.events[self._read :]:
                self._read += 1
                if event["what"] == "asked":
                    self.questions.append(event["reason"])
                    if self.answer is not None:
                        self.say(self.answer, event["client"])

    def say(self, yes: bool, client: int) -> None:
        self._page.ask("allow_assistant" if yes else "not_now", client=client)

    def close(self) -> None:
        self._end.set()
        self._thread.join()


@pytest.fixture(scope="module")
def _simulated() -> Iterator[SimulatedRobot]:
    if not built():
        pytest.skip("the guard is not built: tools/check cpp")
    with SimulatedRobot() as robot:
        robot.page.visible = True
        yield robot


@pytest.fixture
def real(_simulated: SimulatedRobot, monkeypatch: pytest.MonkeyPatch) -> SimulatedRobot:
    _simulated.leave()
    monkeypatch.setenv("HEXODUS_ADDRESS", _simulated.sim.address)
    monkeypatch.setenv("HEXODUS_KEY", _simulated.sim.assistant_key)
    return _simulated


@pytest.fixture
def owner(real: SimulatedRobot) -> Iterator[Owner]:
    owner = Owner(real)
    yield owner
    owner.close()


@pytest.fixture
async def tools(owner: Owner) -> AsyncGenerator[Client]:
    """Entered and left in one task: pytest runs the two halves of a fixture in different ones."""
    ready: asyncio.Future[Client] = asyncio.get_running_loop().create_future()
    ended = asyncio.Event()

    async def hold() -> None:
        async with Client(make_server()) as client:
            ready.set_result(client)
            await ended.wait()

    async with asyncio.TaskGroup() as group:
        group.create_task(hold())
        yield await ready
        ended.set()


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Iterator[Script]:
    script = Script()
    with script.serve() as address:
        monkeypatch.setenv("HEXODUS_ADDRESS", address)
        monkeypatch.setenv("HEXODUS_KEY", KEY)
        yield script


async def call(client: Client, name: str, **arguments: Any) -> str:
    result = await client.call_tool(name, arguments)
    assert not result.is_error, _text(result)
    return _text(result)


async def refused(client: Client, name: str, **arguments: Any) -> str:
    result = await client.call_tool(name, arguments)
    assert result.is_error
    return _text(result)


def _text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


async def until(done: Callable[[], object]) -> None:
    await asyncio.to_thread(patience.until, done)


async def test_the_stored_tools_are_the_real_ones() -> None:
    """If this fails: tools/dev python -m hexodus_robot.mcp.listing"""
    assert (TREE / "contracts/tools.json").read_text(encoding="ascii") == await listing.text()


async def test_the_tools_are_those_of_the_architecture(tools: Client) -> None:
    listed = (await tools.list_tools()).tools
    assert {tool.name for tool in listed} == {
        "get_state",
        "get_meters",
        "take_picture",
        "save_picture",
        "record_video",
        "end_video",
        "look_around",
        "request_control",
        "move",
        "posture",
        "shut_down",
        "release_control",
        "stop",
    }
    assert all(tool.description for tool in listed)
    move = next(tool for tool in listed if tool.name == "move")
    assert move.input_schema["properties"]["seconds"]["maximum"] == 10


async def test_state(tools: Client, real: SimulatedRobot) -> None:
    await asyncio.to_thread(real.lie_down)
    text = await call(tools, "get_state")
    assert "State: watching. Posture: lying. Motors: limp." in text
    assert "In control: nobody." in text
    assert "11.6 V" in text
    assert "Tilt of the body: level." in text
    real.press_stop()

    async def stopped() -> str:
        text = await call(tools, "get_state")
        return text if "It is still stopped" in text else ""

    text = await patience.happens(stopped)
    assert "by the page on Desktop. STOP was pressed in a browser. It is still stopped" in text
    assert re.search(r"Not possible now: [^.]*to stand up[^.]*\. The robot is stopped\.", text), text


async def test_state_with_a_warning(tools: Client, real: SimulatedRobot) -> None:
    real.sim.hardware.fault("battery-dip")

    async def warns() -> bool:
        text = await call(tools, "get_state")
        return "Warning: The battery is" in text and bool(re.search(r"Battery: about \d+ percent, \d+\.\d V", text))

    await patience.happens(warns)
    await until(lambda: not real.state["warnings"])


async def test_meters(script: Script) -> None:
    script.pages["meters"] = {"gpu": {"load": 0.4}, "programs": {"guard": {"restarts": 0}}}
    async with Client(make_server()) as tools:
        lines = (await call(tools, "get_meters")).splitlines()
    assert "gpu.load: 0.4" in lines and "programs.guard.restarts: 0" in lines


async def test_picture(tools: Client) -> None:
    result = await tools.call_tool("take_picture", {})
    picture, words = result.content
    assert isinstance(picture, ImageContent)
    assert picture.mime_type == "image/jpeg"
    assert base64.b64decode(picture.data)[:2] == b"\xff\xd8"
    assert isinstance(words, TextContent)
    assert words.text.endswith("s ago.")


async def test_pictures_and_videos_for_the_owner(script: Script) -> None:
    name = "video-000002-no-date.webm"
    script.pages["media/picture"] = {"name": "picture-000001-no-date.jpg", "kind": "picture", "bytes": 4}
    script.pages["video"] = {"video": {"name": name, "seconds": 0, "longest": 30, "waiting": False}}
    script.pages["video/end"] = {}
    async with Client(make_server()) as tools:
        assert "picture-000001" in await call(tools, "save_picture")
        assert "for 30 s" in await call(tools, "record_video", seconds=30)
        assert "1 to 1800 seconds" in await refused(tools, "record_video", seconds=3600)
        script.pages["video"] = "busy"
        assert "busy" in await refused(tools, "record_video", seconds=30)
        await call(tools, "end_video")
        assert script.asked[-1][0] == "video/end"


async def test_look_around(tools: Client) -> None:
    lines = (await call(tools, "look_around")).splitlines()[1:]
    assert len(lines) == 8
    assert "ahead: 2.00 m" in lines
    assert "left: 1.00 m" in lines
    assert "behind: not known" in lines


async def test_a_silent_or_missing_sensor(tools: Client, real: SimulatedRobot) -> None:
    real.sensors.held.add("scan")
    await until(patience.passed(real, 1.2))  # the robot hands out nothing older than a second
    assert "sent nothing" in await refused(tools, "look_around")
    real.sensors.missing["camera"] = "sensor_missing"
    await until(patience.passed(real, 0.2))
    assert "sensor_missing" in await refused(tools, "take_picture")


async def test_a_robot_without_camera_and_lidar(monkeypatch: pytest.MonkeyPatch) -> None:
    with SimulatedRobot(TREE / "tests/robots/small/robot.toml") as small:
        monkeypatch.setenv("HEXODUS_ADDRESS", small.sim.address)
        monkeypatch.setenv("HEXODUS_KEY", small.sim.assistant_key)
        async with Client(make_server()) as client:
            assert "no camera" in await refused(client, "take_picture")
            assert "no lidar" in await refused(client, "look_around")


async def test_nothing_moves_without_permission(tools: Client, real: SimulatedRobot, owner: Owner) -> None:
    for name, arguments in (("move", {"forward": 0.1}), ("posture", {"to": "stand"})):
        assert "request_control" in await refused(tools, name, **arguments)
    owner.answer = False
    assert "not_allowed" in await refused(tools, "request_control", reason="look behind the sofa")
    assert "request_control" in await refused(tools, "move", forward=0.1)
    assert real.status == "watching" and not real.wishes


async def test_with_permission(tools: Client, real: SimulatedRobot, owner: Owner) -> None:
    assert "allowed" in await call(tools, "request_control", reason="look behind the sofa")
    assert owner.questions == ["look behind the sofa"]
    assert await call(tools, "posture", to="stand") == "The robot stands."
    begun, before = time.monotonic(), real.moved
    text = await call(tools, "move", forward=0.1, seconds=1)
    passed = time.monotonic() - begun
    assert passed > 1.9  # a second of sound before
    assert 0.05 < math.dist(before[:2], real.moved[:2]) < 0.1 * (passed - 0.9)  # and it does not count as walking
    assert "slipping feet are not noticed: 0.1" in text or "slipping feet are not noticed: 0.0" in text
    assert "lies" in await call(tools, "posture", to="lie_down")
    assert "request_control" in await refused(tools, "move", forward=0.1)


@pytest.mark.parametrize("seconds", [0, -1, 10.1, 1e9])
async def test_a_move_is_short(tools: Client, real: SimulatedRobot, seconds: float) -> None:
    await call(tools, "request_control", reason="walk")
    assert "at most 10 seconds" in await refused(tools, "move", forward=0.1, seconds=seconds)
    assert real.status == "ready"


async def test_a_move_says_when_it_was_slowed_down(tools: Client) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    assert "too fast" not in await call(tools, "move", forward=0.1, seconds=0.2)
    assert "slowed down to 0.15 m/s forward" in await call(tools, "move", forward=5, seconds=0.2)
    text = await call(tools, "move", forward=0.1, meters=0.02, gait="wave")
    assert "too fast for this gait, so it was slowed down to 0.03 m/s" in text
    text = await call(tools, "move", turn=20, seconds=0.5)
    assert re.search(r"turned ([4-9]|1\d) degrees", text) and "too fast" not in text, "asked and answered in degrees"


async def test_a_move_with_an_end_of_its_own(tools: Client, real: SimulatedRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    text = await call(tools, "move", forward=0.1, meters=0.1)
    assert re.search(r"still\. Measured with the lidar: 0\.(09|1[01]) m forward", text), text
    real.sensors.missing["scan"] = "sensor_missing"
    text = await call(tools, "move", forward=0.1, meters=0.1)
    assert text.startswith("Walked 0.1 meters and stands still.") and (
        "not noticed: 0.10 m forward" in text or "not noticed: 0.09 m" in text
    )
    text = await call(tools, "move", turn=-60, degrees=30)
    assert "Walked 30 degrees" in text and re.search(r"turned -(29|3[0-3]) degrees", text)
    assert "Walked 2 steps" in await call(tools, "move", forward=0.1, steps=2)


async def test_a_move_says_that_it_was_held_up(tools: Client, real: SimulatedRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")

    def late() -> None:
        patience.until(lambda: real.walks)
        patience.pause(real, 1)
        real.hold_up()

    with patience.meanwhile(late):
        text = await call(tools, "move", forward=0.1, seconds=3)
    assert "It was held up once on the way" in text and "why it came less far" in text
    assert "held up" not in await call(tools, "move", forward=0.1, seconds=1)


@pytest.mark.parametrize(
    ("ends", "why"),
    [
        ({"meters": 1}, "At this speed at most 0.95 meters"),
        ({"degrees": 200, "turn": 20}, "At this speed at most 190 degrees"),
        ({"steps": 13}, "at most 12 steps"),
        ({"meters": 0}, "more than 0"),
        ({"degrees": 90}, "give turn"),
        ({"meters": 0.1, "seconds": 1}, "Give one of seconds, meters"),
    ],
)
async def test_a_move_whose_end_makes_no_sense(tools: Client, real: SimulatedRobot, ends: Any, why: str) -> None:
    await call(tools, "request_control", reason="walk")
    assert why in await refused(tools, "move", **({"forward": 0.1 if "turn" not in ends else 0} | ends))
    assert real.status == "ready"


async def test_stop_works_during_a_move(tools: Client, real: SimulatedRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    before = real.moved
    move = asyncio.create_task(refused(tools, "move", forward=0.1, seconds=10))
    await until(lambda: real.walks and real.moved != before)
    assert "latched" in await call(tools, "stop", reason="a cat")
    text = await move
    assert "A person must clear the stop" in text and "a cat" in text and "Until then it had walked about 0.0" in text
    await until(lambda: real.state.get("last_stop", {}).get("reason") == "a cat")


@pytest.mark.parametrize("reason", ["a cat\nahead", "a\tcat", "x" * 201, None, 7])
async def test_stop_is_never_refused(tools: Client, real: SimulatedRobot, reason: object) -> None:
    assert "latched" in await call(tools, "stop", reason=reason)
    await until(lambda: real.status == "stopped")


async def test_a_question_of_two_lines(tools: Client, owner: Owner) -> None:
    assert "allowed it" in await call(tools, "request_control", reason="to the door\nand back")
    assert owner.questions == ["to the door and back"]


async def test_a_permission_that_ends_while_lying_down(tools: Client, real: SimulatedRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    lying = asyncio.create_task(refused(tools, "posture", to="lie_down"))
    await until(lambda: real.state.get("playing") == "lie_down")
    web = PageAtGuard(real.sim)  # the web server does this when no page is open any more
    await asyncio.to_thread(web.do, "end_permission")
    web.close()
    assert "The permission for the assistant ended" in await lying


async def test_a_question_that_is_given_up_gives_no_control(tools: Client, real: SimulatedRobot, owner: Owner) -> None:
    owner.answer, ended = None, len(real.page.happened("ask_ended"))
    asking = asyncio.create_task(tools.call_tool("request_control", {"reason": "walk"}))
    await until(lambda: owner.questions)
    asking.cancel()
    await until(lambda: len(real.page.happened("ask_ended")) > ended)
    owner.say(True, real.page.happened("asked")[-1]["client"])  # the owner allows it too late
    assert real.holder is None
    owner.answer = True
    assert "allowed it" in await call(tools, "request_control", reason="walk after all")


async def test_the_owner_takes_over(tools: Client, real: SimulatedRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    move = asyncio.create_task(refused(tools, "move", forward=0.1, seconds=10))
    await until(lambda: real.walks)
    await asyncio.to_thread(real.take_over)
    text = await move
    assert "by the page on Desktop. A browser took control." in text


async def test_a_move_that_is_given_up_ends(tools: Client, real: SimulatedRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    move = asyncio.create_task(tools.call_tool("move", {"forward": 0.1, "seconds": 10}))
    await until(lambda: real.walks)
    move.cancel()
    await until(lambda: real.status == "watching")


async def test_release(tools: Client, real: SimulatedRobot) -> None:
    assert "not in control" in await call(tools, "release_control")
    await call(tools, "request_control", reason="walk")
    await call(tools, "release_control")
    await until(lambda: real.holder is None)


async def test_the_web_program_restarts(tools: Client, real: SimulatedRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await asyncio.to_thread(real.restart, "web")
    assert "request_control" in await refused(tools, "move", forward=0.1)
    assert "watching" in await call(tools, "get_state")


async def test_no_robot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEXODUS_ADDRESS", "http://127.0.0.1:9")
    monkeypatch.setenv("HEXODUS_KEY", KEY)
    async with Client(make_server()) as client:
        assert "No connection" in await refused(client, "get_state")


async def test_over_standard_input_and_output(real: SimulatedRobot, owner: Owner) -> None:
    """As systemd starts it. When the assistant goes away in mid-walk, the walk ends at once."""
    command = StdioServerParameters(command=sys.executable, args=["-m", "hexodus_robot.mcp"], env=dict(os.environ))
    async with Client(stdio_client(command)) as client:
        await call(client, "request_control", reason="walk")
        await call(client, "posture", to="stand")
        move = asyncio.create_task(client.call_tool("move", {"forward": 0.1, "seconds": 10}))
        await until(lambda: real.walks)
    move.cancel()
    await asyncio.gather(move, return_exceptions=True)
    await until(lambda: real.holder is None)
    assert real.last_end in ("closed", "released")


async def test_it_shuts_down_only_with_permission_and_after_lying_down(
    tools: Client, owner: Owner, real: SimulatedRobot
) -> None:
    assert "request_control" in await refused(tools, "shut_down")
    await call(tools, "request_control", reason="The owner wants it off")
    await call(tools, "posture", to="stand")
    said = await call(tools, "shut_down")
    assert 'display says "Safe to switch off", turn off the power switch' in said
    assert "Only somebody at the robot can turn it on again" in said
    assert real.state["force"] == "limp" and real.host.off.is_set()


async def test_a_stop_while_it_lies_down_keeps_it_on(tools: Client, owner: Owner, real: SimulatedRobot) -> None:
    await call(tools, "request_control", reason="The owner wants it off")
    await call(tools, "posture", to="stand")
    going = asyncio.create_task(refused(tools, "shut_down"))
    await until(lambda: real.status == "lying_down")
    real.press_stop()
    assert "was stopped" in await going
    assert real.state["force"] == "holding" and not real.host.off.is_set()
