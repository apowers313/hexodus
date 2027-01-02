"""The whole self-check on the simulated robot: each fault is found at its own servo, and none on a good robot."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from tests.system.driving import until

from hexodus.wire.connection import Connection
from hexodus.wire.messages.guard import WebHello
from hexodus_robot import settings
from hexodus_robot.selfcheck import Check
from hexodus_robot.sim import Simulation
from hexodus_robot.sim.body import TOOTH
from patience import happens

pytestmark = pytest.mark.slow


async def _run(robot: Simulation, meanwhile: Callable[[Check], None], **told: Any) -> Check:
    hello = WebHello(t="hello", v=1, kind="program", name="Self-check")
    guard = await Connection.open(Path(robot.run) / "guard/web.sock", hello)
    check = Check(guard, robot.robot, settings.description(robot.joined), **told)
    task, said = asyncio.create_task(check.run()), ""

    def over() -> bool:
        nonlocal said
        if check.doing != said:
            said = check.doing
            print(f"{robot.witness.state['now']:.1f}", said, flush=True)
        meanwhile(check)
        return task.done()

    await happens(over)
    await task
    await guard.close()
    print(check.ended, check.notes, {n: (f.result, f.said) for n, f in check.found.items() if f.result != "good"})
    return check


def run(robot: Simulation, meanwhile: Callable[[Check], None] = lambda _: None, **told: Any) -> Check:
    return asyncio.run(_run(robot, meanwhile, **told))


def simulated() -> Simulation:
    return Simulation(programs={"guard", "motion"})


def wrong(check: Check) -> set[str]:
    return {name for name, found in check.found.items() if found.result == "attention"}


def test_a_good_robot_has_no_fault_and_lies_folded_at_the_end() -> None:
    robot = simulated()
    # So warm got the upper legs, one hip and the turntable of a robot that works, standing for 2.5 minutes (measured).
    for name in ("limb_yaw", "rm_hip", *(leg.joints[1] for leg in robot.robot.leg)):
        robot.hardware.body.servos.heated_to[robot.hardware.check("servo-hot", name)] = 52.0
    with robot:
        last: dict[str, float] = {}

        def later(_: Check) -> None:
            now = robot.witness.state
            if now["force"] == "holding":  # limp, it sinks to where it rests
                last.update({name: robot.hardware.angle(name) for name in robot.robot.limb_pose["carry"]})

        check = run(robot, later)
        assert check.ended == ""
        assert {found.result for found in check.found.values()} == {"good"}
        assert check.notes == []
        state = robot.witness.state
        assert (state["posture"], state["force"], state.get("holder")) == ("lying", "limp", None)
        assert last == pytest.approx(robot.robot.limb_pose["carry"], abs=0.06)


def test_each_planted_fault_is_found_at_its_own_servo_and_others_are_checked_all_the_same() -> None:
    robot = simulated()
    robot.hardware.fault("joint-blocked", "limb_elbow")
    robot.hardware.fault("horn-off", "lm_lower")
    with robot:
        knees = {leg.joints[2] for leg in robot.robot.leg}
        check = run(robot, only=knees | {"limb_elbow", "lm_hip", "lm_upper"})
        assert check.ended == ""
        assert wrong(check) == {"limb_elbow"}
        good = {name for name, found in check.found.items() if found.result == "good"}
        assert good >= knees | {"lm_hip", "lm_upper"}
        assert list(check.changes) == ["lm_lower"]  # the horn that sits one tooth off is reckoned with
        assert check.changes["lm_lower"].shift == pytest.approx(-TOOTH, abs=0.01)
        assert "one tooth off" in check.found["lm_lower"].text
        assert (robot.witness.state["posture"], robot.witness.state["force"]) == ("lying", "limp")


@pytest.mark.parametrize("joint", ["rr_hip", "rr_upper", "lm_hip", "lm_upper"])
def test_a_held_leg_stops_the_robot_and_its_servo_is_named(joint: str) -> None:
    """On five legs the safety program stops first: it sees a held leg at 6 degrees, and the check hears of it later."""
    with simulated() as robot:
        title = {"rr": "Right rear leg", "lm": "Left middle leg"}[joint[:2]]

        def later(check: Check) -> None:
            if check.doing == title and check.found[joint].result == "not_checked":
                robot.hardware.fault("joint-blocked", joint)

        check = run(robot, later, only={joint})
        assert check.ended.startswith("The robot stopped by itself because of a servo: ")
        assert wrong(check) == {joint}
        assert robot.witness.state["force"] == "holding", "it stands on the others"


def test_an_end_while_the_robot_stands_up_and_an_arm_that_folds_in_spite_of_a_large_correction() -> None:
    robot = simulated()
    robot.hardware.body.servos.offset[robot.hardware.check("servo-hot", "limb_shoulder")] = -44
    with robot:
        folded: list[float] = []

        def later(check: Check) -> None:
            if check.doing == "Standing up" and not folded:
                folded.append(robot.hardware.angle("limb_shoulder"))
            check.end = robot.witness.state.get("playing") == "stand"

        check = run(robot, later)
        assert check.ended == "You ended the check."
        assert wrong(check) == {"limb_shoulder"}
        assert folded == pytest.approx([robot.robot.limb_pose["carry"]["limb_shoulder"]], abs=0.06)
        until(lambda: robot.witness.state.get("holder") is None)
        assert (robot.witness.state["posture"], robot.witness.state["force"]) == ("lying", "limp")


def test_an_upper_leg_one_tooth_off_and_a_large_stored_correction() -> None:
    robot = simulated()
    robot.hardware.fault("horn-off", "rf_upper")
    robot.hardware.body.servos.offset[robot.hardware.check("servo-hot", "lr_lower")] = -44
    with robot:
        check = run(robot)
        assert wrong(check) == {"rf_upper", "lr_lower"}
        assert "one tooth off: the leg points about 14 degrees higher" in " ".join(check.found["rf_upper"].said)
        assert "-44" in " ".join(check.found["lr_lower"].said)


@pytest.mark.parametrize("joint", ["rr_upper", "lr_upper", "rf_upper"])
def test_an_upper_leg_that_meets_its_end_too_early_does_not_stop_the_robot(joint: str) -> None:
    """One tooth off it ends 14 degrees before its limit. Met fast or left at once, that looked like a held leg."""
    robot = simulated()
    robot.hardware.fault("horn-off", joint)
    with robot:
        check = run(robot, only={joint})
        assert check.ended == ""
        assert wrong(check) == {joint}
        end = check.found[joint].stops[1]
        assert end is not None and end.why == "held"


def test_a_leg_one_tooth_too_low_is_named_when_it_alone_carries_the_robot() -> None:
    robot = simulated()
    robot.hardware.body.servos.mount(robot.hardware.check("horn-off", "lm_upper"), -TOOTH)
    with robot:
        check = run(robot)
        assert "stopped by itself" in check.ended
        assert len(wrong(check)) == 1
        assert wrong(check) <= {"lm_hip", "lm_upper", "lm_lower"}
        assert "one tooth too low" in " ".join(check.found[wrong(check).pop()].said)


@pytest.mark.parametrize(
    ("fault", "joint", "during", "word"),
    [("servo-silent", "limb_wrist", "Shoulder", "does not answer"), ("servo-hot", "limb_roll", "Elbow", "hot")],
)
def test_a_fault_that_ends_the_check(fault: str, joint: str, during: str, word: str) -> None:
    with simulated() as robot:

        def later(check: Check) -> None:
            if check.doing == during:
                robot.hardware.fault(fault, joint)

        check = run(robot, later)
        assert check.ended
        assert wrong(check) == {joint}
        assert word in " ".join(check.found[joint].said)


def test_a_look_at_another_tab_when_the_rest_on_the_floor_ends_costs_nothing() -> None:
    """Away twice, each time for longer than a silent client keeps control: before the motors go on, and after."""
    with simulated() as robot:
        seen: list[Check] = []
        away: list[float] = []
        forces: list[str] = []
        rested: list[bool] = []

        def watched() -> bool:
            state, doing = robot.witness.state, seen[0].doing if seen else ""
            if away and state["now"] <= away[-1] + 5:
                return False
            if len(forces) < len(away):
                forces.append(state["force"])  # not at the beginning: the motors have just been told to hold
            elif rested and len(away) < 2 and doing in ("Letting the servos cool down", "Standing up"):
                away.append(state["now"])
                return False
            return True

        def later(check: Check) -> None:
            seen[:] = [check]
            if check.doing == "Letting the servos cool down":
                rested[:] = [True]
            check.end = check.doing == "Left rear leg"

        check = run(robot, later, watched=watched, only={"lf_hip", "lm_hip", "lr_hip"})
        assert forces == ["limp", "holding"]
        assert check.ended == "You ended the check."
        assert {check.found[name].result for name in ("lf_hip", "lm_hip")} == {"good"}
        assert (robot.witness.state["posture"], robot.witness.state["force"]) == ("lying", "limp")


def test_it_stops_when_somebody_lifts_the_robot() -> None:
    with simulated() as robot:
        begun = [0.0]

        def later(check: Check) -> None:
            if check.doing == "Left front leg" and not begun[0]:
                begun[0] = robot.witness.state["now"]
                robot.hardware.fault("lifted")

        check = run(robot, later)
        assert "lifted" in check.ended
        assert robot.witness.state["status"] in ("settling", "stopped")
        assert robot.witness.state["last_stop"]["by"]["name"] == "Self-check"
        assert wrong(check) == set()
        robot.hardware.clear("lifted")


def test_stop_and_the_end_that_somebody_asks_for() -> None:
    with simulated() as robot:

        def button(check: Check) -> None:
            if check.doing == "Shoulder" and robot.witness.state["status"] != "stopped":
                robot.hardware.press(1)

        check = run(robot, button)
        assert "Somebody stopped" in check.ended
        assert wrong(check) == set()
    with simulated() as robot:

        def end(check: Check) -> None:
            check.end = check.doing == "Left middle leg"

        check = run(robot, end)
        assert check.ended == "You ended the check."
        assert (robot.witness.state["posture"], robot.witness.state["force"]) == ("lying", "limp")
        assert check.found["lf_lower"].result == "good"
        assert check.found["rr_lower"].result == "not_checked"
