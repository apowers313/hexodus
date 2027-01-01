"""The form for programs with an event loop. What both do alike is tested in test_robot.py, through the other one."""

import asyncio
import inspect
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any

import pytest

import hexodus
from fake_robot import FakeRobot
from hexodus import ConnectionLost, Refused, Stopped, aio
from hexodus.remote import LiveLines
from patience import happens


@pytest.fixture
async def robot(served: FakeRobot) -> AsyncIterator[aio.Robot]:
    async with aio.Robot() as robot:
        yield robot


@pytest.fixture
async def standing(robot: aio.Robot) -> AsyncIterator[aio.Control]:
    async with await robot.control("test") as c:
        await c.arm()
        await c.stand()
        yield c


def _public(kind: type) -> dict[str, Any]:
    return {name: part for name, part in vars(kind).items() if not name.startswith("_") and callable(part)}


@pytest.mark.parametrize("name", aio.__all__)
def test_both_forms_have_the_same_names_and_arguments(name: str) -> None:
    waits, awaits = _public(getattr(hexodus, name)), _public(getattr(aio, name))
    inside = {"give_back", "blocking_sensor", "blocking_lidar"} | {"sets"}  # for the other form
    assert waits.keys() - inside == awaits.keys() - inside
    for method in waits.keys() - inside:
        one, other = inspect.signature(waits[method]), inspect.signature(awaits[method])
        assert one.parameters == other.parameters, method
        if "Iterator" not in str(one.return_annotation) and method not in ("sensor", "now"):
            assert inspect.iscoroutinefunction(awaits[method]), method
            assert str(one.return_annotation).strip("'") == str(other.return_annotation).strip("'"), method


async def test_a_program_from_lying_to_lying(robot: aio.Robot, served: FakeRobot) -> None:
    events = robot.events()
    async with await robot.control("first walk") as c:
        await c.arm()
        await c.stand()
        assert (await c.walk(forward=0.1, seconds=0.5)).commanded == pytest.approx((0.05, 0, 0))
        await c.move_joints({"limb_yaw": 0.3}, seconds=0.2)
        assert not await c.gripper(1)
        await c.pose(height=0.09)
        await c.lie_down()
    assert (await robot.state()).force == "limp"
    assert (await anext(events)).what == "stood_up"
    assert served.q["limb_yaw"] == pytest.approx(0.3)


async def test_a_canceled_walk_comes_to_rest_first_and_keeps_control(
    standing: aio.Control, robot: aio.Robot, served: FakeRobot
) -> None:
    walk = asyncio.create_task(standing.walk(forward=0.1, seconds=1000))
    await happens(lambda: served.moved[0] > 0.02)
    walk.cancel()
    with pytest.raises(asyncio.CancelledError):
        await walk
    assert ((await robot.state()).status, served.velocity) == ("ready", [0.0, 0.0, 0.0])
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.2):
            await standing.follow([(100.0, {"limb_yaw": 0.5})])
    sent = len(served.commands("wish"))
    await standing.walk(forward=0.1, seconds=0.1)
    assert all("joints" not in wish for wish in served.commands("wish")[sent:]), "the path before is forgotten"


async def test_a_second_movement_is_refused(standing: aio.Control, served: FakeRobot) -> None:
    walk = asyncio.create_task(standing.walk(forward=0.1, seconds=1))
    await happens(lambda: served.status == "moving")
    for other in (standing.drive, standing.stand, standing.pose, lambda: standing.walk(seconds=0)):
        with pytest.raises(Refused) as no:
            await other()
        assert no.value.code == "busy"
    await walk


async def test_between_calls_only_keep_is_sent(standing: aio.Control, served: FakeRobot) -> None:
    """What drive() asked for goes on for its half second. An empty wish would end it."""
    await standing.walk(forward=0.1, seconds=0.1)
    await standing.drive(forward=0.1)
    begun, wishes, keeps = served.round, len(served.commands("wish")), len(served.commands("keep"))
    await happens(lambda: served.round > begun + 8)
    assert len(served.commands("wish")) == wishes
    assert len(served.commands("keep")) > keeps


async def test_a_stop_from_beside_ends_the_walk(standing: aio.Control, robot: aio.Robot, served: FakeRobot) -> None:
    walk = asyncio.create_task(standing.walk(forward=0.1, seconds=1000))
    await happens(lambda: served.status == "moving")
    await robot.stop("too close")
    with pytest.raises(Stopped) as stop:
        await walk
    assert stop.value.reason == "too close"


async def test_wishes_without_an_answer_end_the_connection(
    standing: aio.Control, served: FakeRobot, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = LiveLines.read

    async def without_answers(lines: LiveLines) -> bytes | None:
        while (line := await read(lines)) and b'"result"' in line:
            pass
        return line

    walk = asyncio.create_task(standing.walk(forward=0.1, seconds=1000))
    await happens(lambda: served.moved[0] > 0.02)
    monkeypatch.setattr(LiveLines, "read", without_answers)
    with pytest.raises(ConnectionLost, match=r"No answer within 0\.5 s"):
        await walk


async def test_a_word_of_a_later_robot_does_not_end_a_walk(
    standing: aio.Control, served: FakeRobot, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = served._state  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(served, "_state", lambda: now().replace('"supply": "on"', '"supply": "solar"'))
    assert (await standing.walk(forward=0.1, seconds=0.3)).commanded[0] == pytest.approx(0.03)


async def test_sensors(robot: aio.Robot, served: FakeRobot) -> None:
    assert (await robot.camera.frame("gray")).gray.shape == (400, 640)
    assert (await robot.sensor("gas").read("gas")).info["frame"] == "gas_link"
    seen: list[int] = []
    async for scan in robot.lidar.scans():
        seen.append(scan.number)
        if len(seen) == 3:
            break
    assert seen == sorted(set(seen))
    served.held.add("scan")
    with pytest.raises(TimeoutError, match="scan sent nothing for 1 s"):
        await robot.lidar.scan(timeout=1)
    await happens(lambda: served.sensor_connections == 0)


async def test_a_canceled_wait_for_a_sensor_ends_at_once_and_its_connection_later(
    robot: aio.Robot, served: FakeRobot
) -> None:
    served.held.add("scan")

    async def read() -> None:
        async for _ in robot.lidar.scans(timeout=1):
            pass

    reading = asyncio.create_task(read())
    await happens(lambda: served.sensor_connections == 1)
    reading.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reading
    assert served.sensor_connections == 1, "it did not wait for the sensor"
    await happens(lambda: served.sensor_connections == 0)


async def test_close_ends_what_waits_beside_it(served: FakeRobot) -> None:
    async with aio.Robot() as robot:

        async def all_of(items: AsyncIterator[object]) -> str:
            async for _ in items:
                pass
            return "ended"

        reading = [asyncio.create_task(all_of(items)) for items in (robot.events(), robot.states())]
        await robot.state()
    assert await asyncio.gather(*reading) == ["ended", "ended"]
    with pytest.raises(ConnectionLost, match="closed"):
        await robot.state()


async def test_used_without_its_block(served: FakeRobot) -> None:
    robot = aio.Robot()
    calls: list[Callable[[], Coroutine[Any, Any, object]]] = [robot.state, robot.stop, lambda: robot.control("x")]
    for call in calls:
        with pytest.raises(ConnectionLost, match="async with"):
            await call()
    await robot.close()


async def test_a_loop_that_only_asks_for_the_state_gets_new_ones(robot: aio.Robot) -> None:
    first = (await robot.state()).round
    for _ in range(1_000_000):
        if (await robot.state()).round > first + 2:
            return
    pytest.fail("always the same state")


async def test_a_late_answer_to_a_wish_is_not_the_reason_why_the_robot_hung_up(
    robot: aio.Robot, served: FakeRobot
) -> None:
    late = {"id": 999, "error": "busy", "message": "Not now."}
    served.call(lambda: served.hang_up(late))
    with pytest.raises(ConnectionLost, match="closed the connection"):
        while True:
            await robot.state()
