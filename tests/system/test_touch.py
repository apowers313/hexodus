"""One joint of a leg is led past its limits to its own metal (section 10.5), in a body with weight on a floor."""

import contextlib
import math

import numpy as np
import pytest
from tests.guard.test_program import GUARD, WALK, Page
from tests.motion.test_geometry import LEGS, ROBOT

from hexodus_robot.motion.trial import robot_for
from hexodus_robot.sim import Simulation

pytestmark = pytest.mark.skipif(GUARD is None, reason="the guard is not built: tools/check cpp")
DEGREE = math.radians(1)
NAMES = list(ROBOT.joints)
STANDING = dict(zip(NAMES, robot_for("rospider")[2], strict=True))
# hip on a front left leg, upper leg, knee, in the order in which the check of the servos goes there; and what it
# touches. None: the hip stays
WAYS: dict[str, list[tuple[float | None, float, float, int | None]]] = {
    "knee out": [(None, 1.3, 1.2, None), (None, 1.3, 2.09, 2)],
    "knee in": [(None, 1.3, 1.0, None), (None, 1.82, -1.4, None), (None, 1.82, -1.9, 2)],
    "upper leg down": [(None, 1.3, 1.2, None), (None, 1.3, 1.8, 2), (None, -0.35, 1.8, 2)],
    "upper leg up": [(None, 1.3, 0.3, None), (None, 2.02, 0.3, None)],
    "hip away": [(None, 1.3, 1.2, None), (-0.6, 1.3, 1.2, None), (-1.2, 1.3, 1.2, 0)],
    "hip toward": [(None, 1.3, 1.2, None), (0.6, 1.3, 1.2, None)],
}


def go(robot: Simulation, page: Page, way: str, leg: str = "lf") -> str | None:
    """Leads the leg there; returns the joint that now presses against its metal."""
    joints = [f"{leg}_{part}" for part in ("hip", "upper", "lower")]
    side = 1 if leg in ("lf", "rr") else -1
    touch = None
    for hip, upper, lower, touched in WAYS[way]:
        if touched == 0 and joints[0] not in ROBOT.touch:
            break  # a middle hip has no end of its own
        hip_at = float(STANDING[joints[0]]) if hip is None else side * hip
        touch = None if touched is None else joints[touched]
        angles = dict(zip(joints, (hip_at, upper, lower), strict=True))
        wish = {"leg": angles} | ({"touch": touch} if touch else {})
        presses = touch and abs(angles[touch]) > 1.0 and (touch != joints[2] or abs(lower) > 1.85)

        def there(angles: dict[str, float] = angles, pressed: str | None = touch if presses else None) -> bool:
            sent = dict(zip(NAMES, page.state["commanded"], strict=True))
            at = all(abs(sent[name] - angle) < 0.002 for name, angle in angles.items() if name != pressed)
            behind = pressed is None or abs(sent[pressed] - robot.hardware.angle(pressed)) > 5 * DEGREE
            return (at and behind) or page.state["status"] == "stopped"

        page.until(there, **wish)
        assert page.state["status"] == "moving", page.state.get("last_stop")
        touch = touch if presses else None
    return touch


def rests(robot: Simulation, page: Page) -> None:
    """Nothing presses: every leg servo is told to be where it is."""
    page.rest(1.5)  # longer than the longest ending
    sent = np.array(page.state["commanded"])[LEGS.joints]
    assert np.abs(sent - robot.hardware.body.servos.angle[LEGS.joints]).max() < 2.5 * DEGREE


def lies_down(page: Page) -> None:
    lowest = 1.0
    assert page.ask("lie_down")["ok"]
    while page.state["force"] != "limp" or page.state["posture"] != "lying":
        page.until(lambda seen=page.round: page.round > seen)
        lowest = min(lowest, math.cos(page.state["tilt"][0]) * math.cos(page.state["tilt"][1]))
        stop = page.state.get("last_stop")
        assert not stop or stop["reason"] == "asked", stop
    assert lowest > math.cos(0.35)  # it does not topple


@pytest.mark.parametrize(
    ("way", "leg"),
    [
        pytest.param(way, leg, marks=[] if leg == "lf" and way in ("knee out", "upper leg down") else pytest.mark.slow)
        for way in WAYS
        for leg in ("lf", "rm", "rr")
    ],
)
def test_stopped_at_its_outermost_it_does_not_press_and_then_lies_down(way: str, leg: str) -> None:
    with Simulation(programs={"guard", "motion"}) as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        pressed = go(robot, page, way, leg)
        assert page.state["counters"]["plans_refused"] == 0
        assert page.ask("stop")["ok"]
        page.lease = ""
        rests(robot, page)
        i = NAMES.index(pressed) if pressed else 0
        if pressed and abs(page.state["commanded"][i] - STANDING[pressed]) > 0.01:  # near enough it came home
            assert abs(page.state["commanded"][i] - robot.hardware.angle(pressed)) < DEGREE
        lies_down(page)
        assert not robot.hardware.board.judge.violations


@pytest.mark.slow
@pytest.mark.parametrize("way", WAYS)
def test_from_its_outermost_it_walks_on_when_no_wish_names_it(way: str) -> None:
    with Simulation(programs={"guard", "motion"}) as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        go(robot, page, way)
        begin = page.state["moved"][0]
        page.until(lambda: page.state["moved"][0] > begin + 0.1 or page.state["status"] == "stopped", **WALK)
        assert page.state["status"] == "moving", page.state.get("last_stop")
        assert page.state["counters"]["plans_refused"] == 0
        assert not robot.hardware.board.judge.violations


@pytest.mark.slow
@pytest.mark.parametrize("way", WAYS)
def test_stopped_there_it_stands_up_again(way: str) -> None:
    with Simulation(programs={"guard", "motion"}) as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        go(robot, page, way)
        assert page.ask("stop")["ok"]
        page.lease = ""
        page.until(lambda: page.state["status"] == "stopped")
        page.lease = page.ask("clear_stop")["lease"]
        assert page.ask("arm")["ok"]
        assert page.ask("stand")["ok"]
        foot = ("lf_hip", "lf_upper", "lf_lower")
        page.until(
            lambda: (
                page.state["status"] in ("ready", "stopped")
                and all(abs(robot.hardware.angle(name) - STANDING[name]) < 0.1 for name in foot)
            )
        )
        begin = page.state["moved"][0]
        page.until(lambda: page.state["moved"][0] > begin + 0.1 or page.state["status"] == "stopped", **WALK)
        assert page.state["status"] == "moving", page.state.get("last_stop")
        assert not robot.hardware.board.judge.violations


@pytest.mark.parametrize("how", ["silent", "gone", "hot", "walking program"])
def test_however_a_touch_ends_nothing_presses_afterward(how: str) -> None:
    with Simulation(programs={"guard", "motion"}) as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        assert go(robot, page, "knee out") == "lf_lower"
        eye = Page(robot) if how == "gone" else page
        i = NAMES.index("lf_lower")
        if how == "silent":
            page.lease = ""
        if how == "gone":
            page.close()
            eye.until(lambda: eye.state)
        if how == "hot":
            robot.hardware.body.servos.temperature[NAMES.index("rm_upper")] = 82
        if how == "walking program":
            robot.kill("motion")
        if how in ("hot", "walking program"):
            page.lease = ""
        eye.until(lambda: eye.state["status"] not in ("moving", "ready", "settling"))
        if how == "hot":
            eye.until(lambda: eye.state["force"] == "limp" and eye.state["posture"] == "lying")
        else:
            eye.rest(0.5)
            assert abs(eye.state["commanded"][i] - robot.hardware.angle("lf_lower")) < DEGREE
        assert not robot.hardware.board.judge.violations
        if how == "gone":
            eye.close()
