"""The assistant's tools against the fake robot of the client's tests, called as an assistant calls them."""

import asyncio
import base64
import os
import sys
import time
from collections.abc import AsyncGenerator, Callable, Iterator
from typing import Any

import pytest
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp_types import CallToolResult, ImageContent, TextContent

import patience
from fake_robot import ASSISTANT_KEY, ROUND, FakeRobot
from mcp import Client
from rospider_os.mcp import listing
from rospider_os.mcp.tools import make_server
from rospider_os.paths import TREE


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeRobot]:
    fake = FakeRobot()
    with fake.serve() as address:
        monkeypatch.setenv("HEXODUS_ADDRESS", address)
        monkeypatch.setenv("HEXODUS_KEY", ASSISTANT_KEY)
        yield fake


@pytest.fixture
async def tools(fake: FakeRobot) -> AsyncGenerator[Client]:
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
    """If this fails: tools/dev python -m rospider_os.mcp.listing"""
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
        "release_control",
        "stop",
    }
    assert all(tool.description for tool in listed)
    move = next(tool for tool in listed if tool.name == "move")
    assert move.input_schema["properties"]["seconds"]["maximum"] == 10


async def test_state(tools: Client, fake: FakeRobot) -> None:
    text = await call(tools, "get_state")
    assert "State: watching. Posture: lying. Motors: limp." in text
    assert "In control: nobody." in text
    assert "about 48 percent, 11.4 V" in text
    assert "Tilt of the body: 6 degrees forward, 3 degrees left." in text
    assert "too low to walk" in text
    fake.tilt = [0.004, -0.004]
    fake.press_stop()

    async def stopped() -> str:
        text = await call(tools, "get_state")
        return text if "It is still stopped" in text else ""

    text = await patience.happens(stopped)
    assert "Tilt of the body: level." in text
    assert "by the page on Laptop. Stop was pressed on a page. It is still stopped" in text
    assert "Not possible now: to stand up. The robot is stopped." in text


async def test_meters(tools: Client) -> None:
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


async def test_pictures_and_videos_for_the_owner(tools: Client, fake: FakeRobot) -> None:
    assert "picture-000001" in await call(tools, "save_picture")
    assert "for 30 s" in await call(tools, "record_video", seconds=30)
    assert fake.video
    assert "recorded already" in await refused(tools, "record_video", seconds=30)
    assert "1 to 1800 seconds" in await refused(tools, "record_video", seconds=3600)
    await call(tools, "end_video")
    assert fake.video is None


async def test_look_around(tools: Client) -> None:
    lines = (await call(tools, "look_around")).splitlines()[1:]
    assert len(lines) == 8
    assert "ahead: 2.00 m" in lines
    assert "left: 1.00 m" in lines
    assert "behind: not known" in lines


async def test_a_silent_or_missing_sensor(tools: Client, fake: FakeRobot) -> None:
    fake.held.add("scan")
    assert "sent nothing" in await refused(tools, "look_around")
    fake.missing["camera"] = "sensor_missing"
    assert "sensor_missing" in await refused(tools, "take_picture")


async def test_a_robot_without_camera_and_lidar(monkeypatch: pytest.MonkeyPatch) -> None:
    with FakeRobot("small").serve() as address:
        monkeypatch.setenv("HEXODUS_ADDRESS", address)
        monkeypatch.setenv("HEXODUS_KEY", ASSISTANT_KEY)
        async with Client(make_server()) as client:
            assert "no camera" in await refused(client, "take_picture")
            assert "no lidar" in await refused(client, "look_around")


async def test_nothing_moves_without_permission(tools: Client, fake: FakeRobot) -> None:
    for name, arguments in (("move", {"forward": 0.1}), ("posture", {"to": "stand"})):
        assert "request_control" in await refused(tools, name, **arguments)
    fake.owner_says = "not_now"
    assert "not_allowed" in await refused(tools, "request_control", reason="look behind the sofa")
    assert "request_control" in await refused(tools, "move", forward=0.1)
    assert [m["t"] for m in fake.received if m["t"] not in ("hello", "keep")] == ["ask"]


async def test_with_permission(tools: Client, fake: FakeRobot) -> None:
    assert "allowed" in await call(tools, "request_control", reason="look behind the sofa")
    assert fake.commands("ask")[0]["reason"] == "look behind the sofa"
    assert await call(tools, "posture", to="stand") == "The robot stands."
    begun = time.monotonic()
    text = await call(tools, "move", forward=0.1, seconds=1)
    passed = time.monotonic() - begun
    assert passed > 1.9  # a second of sound before
    assert 0.07 < fake.moved[0] < 0.1 * (passed - 0.9)  # and it does not count as walking
    assert "slipping feet are not noticed: 0.1" in text
    assert "lies" in await call(tools, "posture", to="lie_down")
    assert "request_control" in await refused(tools, "move", forward=0.1)
    assert {m["t"] for m in fake.received} <= {"ask", "keep", "stand", "wish", "lie_down"}


@pytest.mark.parametrize("seconds", [0, -1, 10.1, 1e9])
async def test_a_move_is_short(tools: Client, fake: FakeRobot, seconds: float) -> None:
    await call(tools, "request_control", reason="walk")
    assert "at most 10 seconds" in await refused(tools, "move", forward=0.1, seconds=seconds)
    assert not fake.commands("wish")


async def test_a_move_says_when_it_was_slowed_down(tools: Client) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    assert "too fast" not in await call(tools, "move", forward=0.1, seconds=0.2)
    assert "slowed down to 0.15 m/s forward" in await call(tools, "move", forward=5, seconds=0.2)
    text = await call(tools, "move", forward=0.1, meters=0.02, gait="wave")
    assert "too fast for this gait, so it was slowed down to 0.03 m/s" in text
    text = await call(tools, "move", turn=20, seconds=0.5)
    assert "turned 1" in text and "too fast" not in text, "asked and answered in degrees"


async def test_a_move_with_an_end_of_its_own(tools: Client, fake: FakeRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    text = await call(tools, "move", forward=0.1, meters=0.1)
    assert text.startswith("Walked 0.1 meters and stands still.") and "not noticed: 0.10 m forward" in text
    text = await call(tools, "move", turn=-60, degrees=30)
    assert "Walked 30 degrees" in text and ("turned -30" in text or "turned -31" in text or "turned -32" in text)
    assert "Walked 2 steps" in await call(tools, "move", forward=0.1, steps=2)
    fake.walked_by = "lidar"
    assert "still. Measured with the lidar: 0.10 m forward" in await call(tools, "move", forward=0.1, meters=0.1)
    fake.gives_up_at = 0.05
    text = await refused(tools, "move", forward=0.1, meters=0.5)
    assert "ended before its goal. It came 0.05 of 0.5 meters far" in text and "0.05 m forward" in text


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
async def test_a_move_whose_end_makes_no_sense(tools: Client, fake: FakeRobot, ends: Any, why: str) -> None:
    await call(tools, "request_control", reason="walk")
    assert why in await refused(tools, "move", **({"forward": 0.1 if "turn" not in ends else 0} | ends))
    assert not fake.commands("wish")


async def test_stop_works_during_a_move(tools: Client, fake: FakeRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    move = asyncio.create_task(refused(tools, "move", forward=0.1, seconds=10))
    await until(lambda: fake.moved[0] > 0.01)
    assert "latched" in await call(tools, "stop", reason="a cat")
    text = await move
    assert "A person must clear the stop" in text and "Until then it had walked about 0.0" in text
    assert fake.last_stop
    assert fake.last_stop["reason"] == "a cat"


@pytest.mark.parametrize("reason", ["a cat\nahead", "a\tcat", "x" * 201, None, 7])
async def test_stop_is_never_refused(tools: Client, fake: FakeRobot, reason: object) -> None:
    assert "latched" in await call(tools, "stop", reason=reason)
    assert fake.last_stop


async def test_a_question_of_two_lines(tools: Client, fake: FakeRobot) -> None:
    assert "allowed it" in await call(tools, "request_control", reason="to the door\nand back")
    assert fake.commands("ask")[0]["reason"] == "to the door and back"


async def test_a_permission_that_ends_while_lying_down(tools: Client, fake: FakeRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    lying = asyncio.create_task(refused(tools, "posture", to="lie_down"))
    await until(lambda: fake.playing == "lie_down")
    fake.play_until += 5
    fake.end_permission()
    assert "The permission for the assistant ended" in await lying


async def test_a_question_that_is_given_up_gives_no_control(tools: Client, fake: FakeRobot) -> None:
    fake.owner_thinks = 1.0
    asking = asyncio.create_task(tools.call_tool("request_control", {"reason": "walk"}))
    await until(lambda: fake.commands("ask"))
    asking.cancel()
    asked = fake.round
    await until(lambda: fake.round > asked + 1.3 / ROUND)  # the owner allows it meanwhile
    assert fake.holder is None
    assert not fake.armed
    fake.owner_thinks = 0.0
    assert "allowed it" in await call(tools, "request_control", reason="walk after all")


async def test_the_owner_takes_over(tools: Client, fake: FakeRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    move = asyncio.create_task(refused(tools, "move", forward=0.1, seconds=10))
    await until(lambda: fake.moved[0] > 0.01)
    fake.take_over()
    text = await move
    assert "by the page on Desktop. A page took control." in text


async def test_a_move_that_is_given_up_ends(tools: Client, fake: FakeRobot) -> None:
    await call(tools, "request_control", reason="walk")
    await call(tools, "posture", to="stand")
    move = asyncio.create_task(tools.call_tool("move", {"forward": 0.1, "seconds": 10}))
    await until(lambda: fake.moved[0] > 0.01)
    move.cancel()
    await until(lambda: fake.status == "watching")


async def test_release(tools: Client, fake: FakeRobot) -> None:
    assert "not in control" in await call(tools, "release_control")
    await call(tools, "request_control", reason="walk")
    await call(tools, "release_control")
    assert fake.holder is None


async def test_the_web_program_restarts(tools: Client, fake: FakeRobot) -> None:
    await call(tools, "request_control", reason="walk")
    fake.call(fake.hang_up)

    async def told() -> bool:  # one that still finds the old connection hears only that it is closed
        return "request_control" in await refused(tools, "move", forward=0.1)

    await patience.happens(told)
    assert "watching" in await call(tools, "get_state")


async def test_no_robot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEXODUS_ADDRESS", "http://127.0.0.1:9")
    monkeypatch.setenv("HEXODUS_KEY", ASSISTANT_KEY)
    async with Client(make_server()) as client:
        assert "No connection" in await refused(client, "get_state")


async def test_over_standard_input_and_output(fake: FakeRobot) -> None:
    """As systemd starts it. When the assistant goes away in mid-walk, the walk ends at once."""
    command = StdioServerParameters(command=sys.executable, args=["-m", "rospider_os.mcp"], env=dict(os.environ))
    async with Client(stdio_client(command)) as client:
        await call(client, "request_control", reason="walk")
        await call(client, "posture", to="stand")
        move = asyncio.create_task(client.call_tool("move", {"forward": 0.1, "seconds": 10}))
        await until(lambda: fake.moved[0] > 0.01)
    move.cancel()
    await asyncio.gather(move, return_exceptions=True)
    await until(lambda: not fake.clients)
    assert fake.last_end in ("closed", "released") and fake.moved[0] < 0.95  # of the meter that it was asked for
