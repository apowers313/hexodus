"""A robot that was bumped, carried or pushed: wherever its joints are, it does what it is asked for."""

import contextlib
import time

import pytest
from tests.guard.test_program import GUARD, WALK, Page
from tests.system.driving import by_hand

from patience import until
from rospider_client import Robot
from rospider_os.sim import Simulation

pytestmark = [pytest.mark.slow, pytest.mark.skipif(GUARD is None, reason="the guard is not built: tools/check cpp")]
BUMPED = {
    "a leg pulled out": {"lm_upper": 0.2, "lm_lower": 0.0},
    "two hips too near each other": {"lf_hip": 0.55, "lm_hip": -0.55},
    "beyond the limits": {"rf_hip": -0.7, "limb_shoulder": 1.95, "limb_wrist": -1.85, "gripper": 0.85},
}


def walks(page: Page) -> None:
    begin = page.state["moved"][0]
    page.until(lambda: page.state["moved"][0] > begin + 0.1 or page.state["status"] == "stopped", **WALK)
    assert page.state["status"] == "moving", page.state.get("last_stop")


@pytest.mark.parametrize("bumped", BUMPED)
def test_from_wherever_it_lies_it_moves_its_arm_stands_up_walks_and_lies_down(bumped: str) -> None:
    with Simulation(programs={"guard", "motion"}) as robot, contextlib.closing(Page(robot)) as page:
        page.rest(0.5)
        by_hand(robot, BUMPED[bumped])
        page.rest(1)
        page.lease = page.ask("take")["lease"]
        assert page.ask("arm")["ok"]
        page.until(lambda: abs(robot.hardware.angle("limb_roll") - 0.5) < 0.05, joints={"limb_roll": 0.5})
        page.until(
            lambda: robot.hardware.angle("gripper") < 0.75, joints={"limb_roll": 0.5}
        )  # it closes with any order
        assert page.ask("stand")["ok"]
        page.until(lambda: page.state["status"] == "ready" and page.state["posture"] == "standing")
        walks(page)
        assert page.ask("lie_down", lease=page.lease)["ok"]
        page.lease = ""
        page.until(lambda: page.state["force"] == "limp" and page.state["posture"] == "lying")
        assert not robot.hardware.board.judge.violations


@pytest.mark.parametrize("joint", ["lm_upper", "rf_lower", "lr_hip"])
def test_a_leg_pushed_away_while_it_stands_comes_back_with_the_next_walk(joint: str) -> None:
    with Simulation(programs={"guard", "motion"}) as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        body = robot.hardware.body
        with robot.hardware.lock:
            body.data.joint(joint).qpos[0] += 0.3  # type: ignore[union-attr]
        robot.hardware.fault("joint-blocked", joint)
        page.until(lambda: any(warning["code"] == "joint_pushed" for warning in page.state["warnings"]))
        assert page.state["status"] == "ready"
        robot.hardware.clear("joint-blocked", joint)
        walks(page)
        assert not page.state["warnings"]
        assert not robot.hardware.board.judge.violations


def test_a_program_needs_to_know_nothing_of_it_and_its_time_counts_from_when_everything_is_in_place() -> None:
    with Simulation(physics=False) as robot, Robot(robot.address, robot.key) as client:
        by_hand(robot, {"limb_shoulder": 1.95, "lm_hip": 0.7})
        time.sleep(1)
        with client.control("test") as control:
            control.arm()
            control.move_joints({"limb_shoulder": 1.2}, seconds=1)
            assert robot.hardware.angle("limb_shoulder") == pytest.approx(1.2, abs=0.05)
            control.move_joints({"limb_shoulder": 1.658}, seconds=1)
            control.stand()
            i = robot.hardware.body.servos.names.index("lm_upper")
            robot.hardware.fault("joint-blocked", "lm_upper")
            with robot.hardware.lock:
                robot.hardware.body.servos.angle[i] += 0.3
            until(lambda: any(warning["code"] == "joint_pushed" for warning in robot.witness.state["warnings"]))
            robot.hardware.clear("joint-blocked", "lm_upper")
            moved = control.walk(forward=0.1, seconds=2)
            assert moved.commanded[0] == pytest.approx(0.2, abs=0.03)
            assert moved.estimated[0] > 0.1
            control.lie_down()
