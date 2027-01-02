"""The form for programs with an event loop. What both do alike is tested in test_robot.py, through the other one."""

import asyncio
import inspect
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any

import pytest

import hexodus
from hexodus import ConnectionLost, Refused, Stopped, aio
from hexodus.remote import LiveLines
from patience import happens
from script import Script
from simulated import SimulatedRobot


@pytest.fixture
async def robot(real: SimulatedRobot) -> AsyncIterator[aio.Robot]:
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


async def test_a_program_from_lying_to_lying(robot: aio.Robot, real: SimulatedRobot) -> None:
    await asyncio.to_thread(real.lie_down)
    events = robot.events()
    async with await robot.control("first walk") as c:
        await c.arm()
        await c.stand()
        assert (await c.walk(forward=0.1, seconds=0.5)).commanded == pytest.approx((0.05, 0, 0), abs=0.02)
        await c.move_joints({"limb_yaw": 0.3}, seconds=0.2)
        assert real.q("limb_yaw") == pytest.approx(0.3, abs=0.001)
        assert not await c.gripper(1)
        await c.pose(height=0.09)
        await c.lie_down()
    assert (await robot.state()).force == "limp"
    seen: list[str] = []
    while "lay_down" not in seen:
        seen.append((await anext(events)).what)
    assert [what for what in seen if what in ("armed", "stood_up", "lay_down")] == ["armed", "stood_up", "lay_down"]


async def test_a_canceled_walk_comes_to_rest_first_and_keeps_control(
    standing: aio.Control, robot: aio.Robot, real: SimulatedRobot
) -> None:
    walk = asyncio.create_task(standing.walk(forward=0.1, seconds=600))
    await happens(lambda: real.status == "moving")
    walk.cancel()
    with pytest.raises(asyncio.CancelledError):
        await walk
    assert (await robot.state()).status == "ready"
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.2):
            await standing.follow([(30.0, {"limb_yaw": 0.5})])
    yaw = real.q("limb_yaw")
    await standing.walk(forward=0.1, seconds=0.5)
    assert real.q("limb_yaw") == pytest.approx(yaw, abs=0.001), "the path before is forgotten"


async def test_a_second_movement_is_refused(standing: aio.Control, real: SimulatedRobot) -> None:
    walk = asyncio.create_task(standing.walk(forward=0.1, seconds=1))
    await happens(lambda: real.status == "moving")
    for other in (standing.drive, standing.stand, standing.pose, lambda: standing.walk(seconds=0)):
        with pytest.raises(Refused) as no:
            await other()
        assert no.value.code == "busy"
    await walk


async def test_what_drive_asked_for_goes_on_for_its_half_second(standing: aio.Control, real: SimulatedRobot) -> None:
    """Between calls only `keep` is sent. An empty wish would end it."""
    await standing.walk(forward=0.1, seconds=0.1)
    real.wishes.clear()
    await standing.drive(forward=0.1)
    await happens(lambda: real.status == "moving")
    await happens(lambda: real.status != "moving")
    assert len([wish for wish in real.wishes if wish["velocity"] == [0.1, 0.0, 0.0]]) > 8


async def test_a_stop_from_beside_ends_the_walk(standing: aio.Control, robot: aio.Robot, real: SimulatedRobot) -> None:
    walk = asyncio.create_task(standing.walk(forward=0.1, seconds=600))
    await happens(lambda: real.status == "moving")
    await robot.stop("too close")
    with pytest.raises(Stopped) as stop:
        await walk
    assert stop.value.reason == "too close"


async def test_wishes_without_an_answer_end_the_connection(
    standing: aio.Control, real: SimulatedRobot, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = LiveLines.read

    async def without_answers(lines: LiveLines) -> bytes | None:
        while (line := await read(lines)) and b'"result"' in line:
            pass
        return line

    walk = asyncio.create_task(standing.walk(forward=0.1, seconds=600))
    await happens(lambda: real.status == "moving")
    monkeypatch.setattr(LiveLines, "read", without_answers)
    with pytest.raises(ConnectionLost, match=r"No answer within 1 s"):
        await walk


async def test_sensors(robot: aio.Robot, real: SimulatedRobot) -> None:
    assert (await robot.camera.frame("gray")).gray.shape == (400, 640)
    seen: list[int] = []
    async for scan in robot.lidar.scans():
        seen.append(scan.number)
        if len(seen) == 3:
            break
    assert seen == sorted(set(seen))
    real.sensors.held.add("scan")
    with pytest.raises(TimeoutError, match="scan sent nothing for 1 s"):
        await robot.lidar.scan(timeout=1)


async def test_a_canceled_wait_for_a_sensor_ends_at_once_and_its_connection_later(script: Script) -> None:
    """The script never answers."""

    async def read(robot: aio.Robot) -> None:
        async for _ in robot.lidar.scans(timeout=1):
            pass

    async with aio.Robot() as robot:
        reading = asyncio.create_task(read(robot))
        await happens(lambda: script.sensor_connections == 1)
        reading.cancel()
        with pytest.raises(asyncio.CancelledError):
            await reading
        assert script.sensor_connections == 1, "it did not wait for the sensor"
        await happens(lambda: script.sensor_connections == 0)


async def test_close_ends_what_waits_beside_it(real: SimulatedRobot) -> None:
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


async def test_used_without_its_block(real: SimulatedRobot) -> None:
    robot = aio.Robot()
    calls: list[Callable[[], Coroutine[Any, Any, object]]] = [robot.state, robot.stop, lambda: robot.control("x")]
    for call in calls:
        with pytest.raises(ConnectionLost, match="async with"):
            await call()
    await robot.close()


async def test_a_loop_that_only_asks_for_the_state_gets_new_ones(robot: aio.Robot) -> None:
    first = (await robot.state()).round
    for _ in range(100):
        time.sleep(0.05)  # noqa: ASYNC251  what it computes, without await
        if (await robot.state()).round > first + 2:
            return
    pytest.fail("always the same state")


async def test_a_late_answer_to_a_wish_is_not_the_reason_why_the_robot_hung_up(script: Script) -> None:
    async with aio.Robot() as robot:
        script.call(lambda: script.hang_up(id=999, error="busy", message="Not now."))
        with pytest.raises(ConnectionLost, match="closed the connection"):
            while True:
                await robot.state()
