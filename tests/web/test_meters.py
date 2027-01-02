"""GET meters: what the computer tells, with what the web program sees go by."""

import pytest
from tests.web.fakes import ASSISTANT, KEY, Robot, until

from hexodus.wire import clock
from hexodus_robot.messages.http import Meters, SensorMeters
from hexodus_robot.web.meters import Pace, Seen


def test_pace_of_a_sensor() -> None:
    pace = Pace()
    assert pace.meters(10.0).rate is None  # nobody reads it
    for k in range(30):
        pace.add(100 + 2 * k, 10 + k * 0.2)  # one of two items is taken by somebody
    now = pace.meters(15.9)
    assert now.rate == pytest.approx(10, abs=0.1) and now.age == pytest.approx(0.1)
    pace.asked(20.0)
    still = pace.meters(20.0)
    assert still.rate == 0 and still.age == pytest.approx(4.2)  # asked, and nothing comes
    assert pace.meters(40.0) == pace.meters(41.0) and pace.meters(40.0).age is None  # nobody asks any more
    pace.add(3, 50.0)  # its program has started anew and counts from the beginning
    pace.add(13, 51.0)
    assert pace.meters(51.0).rate == pytest.approx(10)


def test_a_sensor_that_goes_and_comes_back_is_a_reconnect() -> None:
    pace = Pace()
    pace.missing()
    assert pace.meters(1.0).reconnects is None  # it was never there
    pace.add(1, 1.0)
    assert pace.meters(1.0).reconnects == 0
    for _ in range(3):  # asked again and again while it is away
        pace.missing()
    assert pace.meters(5.0).reconnects == 0
    pace.add(2, 6.0)
    pace.add(3, 6.1)
    assert pace.meters(6.1).reconnects == 1
    pace.missing()
    pace.add(1, 9.0)  # away, and its program started again: once
    assert pace.meters(60.0).reconnects == 2  # also when nobody reads it any more


def test_a_sensor_program_that_starts_again_between_two_pictures() -> None:
    """Each time somebody asks for one picture, and each time it has the number 1."""
    pace = Pace()
    for start in (100.0, 104.0, 700.0):
        pace.add(1, start)
        assert pace.meters(start + 0.1).age == pytest.approx(0.1)
    pace.add(2, 700.5)
    assert pace.meters(700.5).rate == pytest.approx(2)


def test_a_sensor_at_rest_is_not_a_silent_one() -> None:
    pace = Pace()
    pace.asked(9.9)
    pace.add(1, 10.0)
    assert pace.meters(13.0) == SensorMeters(reconnects=0)  # one picture was taken, and nobody waits for the next
    pace.asked(13.0)
    assert pace.meters(13.1).rate == 0
    pace.left()  # whoever waited has gone
    assert pace.meters(13.1) == SensorMeters(reconnects=0)


def test_lowest_voltage_of_the_last_minute() -> None:
    seen = Seen()
    for at, volts in ((0.0, 9.0), (30.0, 11.0), (40.0, 10.5), (62.0, 11.5), (62.0, 11.5)):
        seen.battery(volts, at)
    assert seen.lowest(62.0) == 10.5
    assert seen.lowest(200.0) is None


async def test_meters_over_the_web(robot: Robot) -> None:
    joints = robot.guard.joints
    robot.guard.fields = {
        "battery": {"voltage": 11.2, "taken": clock.now()},
        "imu": [[clock.now(), 0.0, 0.0, 0.0, 0.0, 0.0, 9.8]],
        "counters": {"rounds_late": 2},
        "lost": [0] * (len(joints) - 1) + [3],
    }
    await until(lambda: robot.web.shared.state.counters)
    robot.camera.publish(b"picture", clock.now())
    for key in (KEY, ASSISTANT):
        client = robot.client(key)
        assert (await client.get("sensors/camera/color")).status_code == 200
        found = Meters.model_validate_json((await client.get("meters")).content)
        assert found.counters == {"rounds_late": 2} and found.lost[joints[-1]] == 3 and found.battery_lowest == 11.2
        assert (found.sensors["camera"].age or 9) < 5 and "imu" in found.sensors and found.sensors["scan"].age is None
        assert found.storage and found.storage[1] > 0


async def test_meters_while_the_guard_is_silent(robot: Robot) -> None:
    await robot.guard.close()
    await until(lambda: robot.web.shared.round == 0)
    found = Meters.model_validate_json((await robot.client(KEY).get("meters")).content)
    assert found.counters == found.lost == {} and found.cores


async def test_what_has_ended_is_silent_and_not_at_rest(robot: Robot) -> None:
    robot.guard.fields = {"imu": [[clock.now() - 60, 0.0, 0.0, 0.0, 0.0, 0.0, 9.8]]}
    await until(lambda: "imu" in robot.web.seen.sensors)
    robot.guard.fields = {"imu": []}
    client = robot.client(KEY)
    assert (await client.get("sensors/scan/scan")).status_code != 200  # its program does not run
    found = Meters.model_validate_json((await client.get("meters")).content)
    assert found.sensors["imu"].rate == 0 and found.sensors["scan"].rate == 0
