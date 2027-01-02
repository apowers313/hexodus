"""The package against the real programs on a simulated robot, and against a script for what these never say."""

import _thread
import asyncio
import contextlib
import itertools
import json
import math
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image
from websockets.sync.client import connect
from websockets.sync.connection import Connection

from hexodus import (
    Battery,
    ConnectionLost,
    Control,
    ControlLost,
    Event,
    HeldByOther,
    NotArmed,
    NotSignedIn,
    OutOfLimits,
    Party,
    Refused,
    Robot,
    RobotError,
    Sensor,
    Stopped,
)
from hexodus.model import Pace
from hexodus.order import LONGEST_STEP
from hexodus.remote import LiveLines
from hexodus.wire.messages.sensors import SensorError, SensorItem
from hexodus_robot.robotfile import load_robot
from patience import HANG, happens, meanwhile, pause, until
from script import KEY, ROUND, Script
from simulated import SimulatedRobot

TREE = Path(__file__).parents[2]


@pytest.fixture
def robot(real: SimulatedRobot) -> Iterator[Robot]:
    with Robot() as robot:
        yield robot


@pytest.fixture
def standing(robot: Robot) -> Iterator[Control]:
    with robot.control("test") as c:
        c.arm()
        c.stand()
        yield c


def later(
    teller: SimulatedRobot | Script, seconds: float, action: Callable[[], object]
) -> contextlib.AbstractContextManager[None]:
    """So long after the robot has begun to move, in its rounds. For a script: after it was asked to."""

    def act() -> None:
        until(lambda: teller.state["status"] == "moving" or (isinstance(teller, Script) and teller.commands("wish")))
        pause(teller, seconds)
        action()

    return meanwhile(act)


@contextlib.contextmanager
def at_rest(real: SimulatedRobot) -> Generator[None]:
    """Nothing in the block moves the robot."""
    until(lambda: real.status == "ready")
    before, begun = real.state["commanded"], real.state["round"]
    yield
    until(lambda: real.state["round"] > begun + 3)
    assert (real.status, real.state["commanded"]) == ("ready", before)


# ------------------------------------------------------------------ reading


def test_state_and_description(robot: Robot, real: SimulatedRobot) -> None:
    real.lie_down()
    about = robot.description
    assert about.max_speed == (0.15, 0.1, 0.5)
    assert list(about.joints) == real.names
    assert about.actions == {"walk", "pose", "stand", "lie_down", "joints", "gripper"}
    assert set(about.sensors["camera"]) == {"color", "depth", "gray", "features"}
    assert about.urdf.startswith("<?xml") or "<robot" in about.urdf
    assert sum(j.opening is not None for j in about.joints.values()) == 1
    state = robot.state()
    assert (state.status, state.posture) == ("watching", "lying")
    assert state.battery.voltage == pytest.approx(11.6, abs=0.1)
    assert state.joints.commanded.shape == (len(about.joints),)
    assert state.joints.measured.shape == (len(about.joints),) and not np.isnan(state.joints.measured).any()
    assert state.imu.acceleration[0].tolist() == pytest.approx([0.0, 0.0, 9.8], abs=0.3)


def test_meters(scripted: Robot, script: Script) -> None:
    programs = {"guard": {"load": 0.05, "memory": 8e6, "runs": 60.0, "restarts": 0}}
    script.pages["meters"] = {"load": 0.3, "gpu": {"load": 0.4, "asleep": False}, "programs": programs}
    meters = scripted.meters()
    assert meters["gpu"]["load"] == 0.4 and meters["programs"]["guard"]["restarts"] == 0


def test_battery_computer_and_display(scripted: Robot, script: Script) -> None:
    script.state["battery"] = {"voltage": 11.4, "charge": 48}
    until(lambda: scripted.state().battery == Battery(voltage=11.4, charge=48))
    script.pages["computer"] = {
        "title": "Test", "up": 60.0, "clock_set": True, "temperature": 61.0, "load": 0.3, "memory": [2e9, 4e9],
        "storage": [18e9, 29e9], "network": {"name": "home", "signal": -54, "bars": 4, "addresses": []},
    }  # fmt: skip
    computer = scripted.computer()
    assert (computer.temperature, computer.load, computer.memory) == (61.0, 0.3, (2e9, 4e9))
    assert (computer.wifi, computer.signal, computer.bars) == ("home", -54, 4)
    script.pages["display"] = b""
    scripted.display("Hello", seconds=3)
    assert script.asked[-1] == ("display", {"text": "Hello", "seconds": 3})


def test_it_lies_down_and_then_shuts_down(standing: Control, robot: Robot, real: SimulatedRobot) -> None:
    """With the control that this program has. That of another ends nothing."""
    with Robot() as other, pytest.raises(HeldByOther):
        other.shut_down()
    assert real.state["force"] == "holding" and not real.host.off.is_set()
    assert robot.shut_down() > 0
    assert real.state["force"] == "limp" and real.host.off.is_set()


def test_one_that_lies_shuts_down_and_one_on_its_feet_takes_control_for_it(robot: Robot, real: SimulatedRobot) -> None:
    real.lie_down()
    with robot.control("idle"):  # of no use to it, and in the way
        robot.shut_down()
    assert real.host.off.is_set()
    real.host.start_again()
    with robot.control("stands up") as c:
        c.arm()
        c.stand()
    robot.shut_down()
    assert real.state["force"] == "limp" and real.host.off.is_set()


def test_a_stop_while_it_lies_down_shuts_nothing_down(standing: Control, robot: Robot, real: SimulatedRobot) -> None:
    def stop() -> None:
        until(lambda: real.status == "lying_down")
        real.press_stop()

    with meanwhile(stop), pytest.raises(Stopped):
        robot.shut_down()
    with pytest.raises(Stopped):  # a person looks first
        robot.shut_down()
    assert real.state["force"] == "holding" and not real.host.off.is_set()


@pytest.mark.parametrize(("rate", "rounds"), [(30, 30), (10, 10), (20, 20)])
def test_which_states_come_at_the_rate_asked(rate: float, rounds: int) -> None:
    """Out of a second of the robot."""
    pace = Pace(rate, ROUND)
    seen: list[int] = []
    for number in range(100):
        state = {"round": number, "now": 5000 + number * ROUND}
        if pace.is_due(state):
            pace.taken(state)
            assert not pace.is_due(state)  # nobody gets one twice
            seen.append(number)
    assert seen[rounds] - seen[0] == pytest.approx(1 / ROUND, abs=1)


def test_states_come_no_faster_than_asked(robot: Robot) -> None:
    states = robot.states(10)
    seen = [next(states) for _ in range(5)]
    assert seen[-1].taken - seen[0].taken > 0.4 - ROUND


def test_a_slow_reader_gets_the_newest_state(robot: Robot, real: SimulatedRobot) -> None:
    states = robot.states(30)
    before = next(states).round
    until(lambda: real.state["round"] > before + 15)
    newest = robot.state().round
    assert next(states).round >= newest > before


def test_rate_is_checked_at_the_call(robot: Robot) -> None:
    for rate in (0, 31, -1):
        with pytest.raises(ValueError, match="rate"):
            robot.states(rate)


def test_no_event_is_skipped(scripted: Robot, script: Script) -> None:
    events = scripted.events()  # from now on, although nobody reads yet

    def many() -> None:
        for number in range(200):
            script.event("warning", warning="servo_warm", value=float(number))
        script.event("stopped", reason="page_stop", by={"kind": "page", "name": "Desktop"})

    script.call(many)
    seen: list[Event] = [next(events) for _ in range(201)]
    assert [e.what for e in seen] == ["warning"] * 200 + ["stopped"]
    assert seen[0].reason == "servo_warm"
    assert (seen[-1].reason, seen[-1].by) == ("page_stop", Party("page", "Desktop"))


@pytest.mark.parametrize("ahead", [5000.0, -3000.0])
def test_the_clock_of_a_robot_elsewhere(ahead: float) -> None:
    script = Script(ahead=max(ahead, -time.monotonic() / 2))
    with script.serve() as address, Robot(address, KEY) as robot:
        # It learns from the message that was on its way for the shortest time.
        until(lambda: abs(robot.now() - script.now()) < 0.1)


def test_on_the_robot_the_clock_is_that_of_python(robot: Robot) -> None:
    before = time.monotonic()
    assert before <= robot.now() <= time.monotonic()


def test_the_made_up_robot_without_limb_and_sensors() -> None:
    with (
        SimulatedRobot(TREE / "tests/robots/small/robot.toml") as small,
        Robot(small.sim.address, small.sim.key) as robot,
        robot.control("small") as c,
    ):
        assert robot.description.sensors == {}
        with pytest.raises(Refused, match="no sensor camera") as no:
            _ = robot.camera
        assert no.value.code == "not_supported"
        c.arm()
        c.stand()
        with pytest.raises(Refused, match="no gripper"):
            c.gripper(1)
        c.lie_down()


# ------------------------------------------------------------------ waiting calls


def test_a_walk_from_lying_to_lying(robot: Robot, real: SimulatedRobot) -> None:
    real.lie_down()
    with robot.control("first walk") as c:
        c.arm()
        c.stand()
        state = robot.state()
        assert (state.posture, state.holder) == ("standing", Party("program", "first walk"))
        begun, before = time.monotonic(), real.moved
        way = c.walk(forward=0.10, seconds=1)
        assert 0.099 < way.commanded[0] < 0.10 * (time.monotonic() - begun)
        assert robot.state().status == "ready"
        assert way.estimated[0] == pytest.approx(math.dist(real.moved[:2], before[:2]), abs=0.01)
        assert way.estimated[0] > 0.05
        c.lie_down()
        with pytest.raises(ControlLost) as lost:
            c.walk(forward=0.1, seconds=1)
        assert lost.value.reason == "lay_down"
    assert robot.state().force == "limp"
    assert real.last_end == "lay_down"  # leaving the block afterward is silent


def test_the_way_is_seen_from_where_the_walk_began(standing: Control, real: SimulatedRobot) -> None:
    turned = standing.walk(turn=1, seconds=3).estimated[2]
    assert turned > 1
    x, y, _ = real.moved
    way = standing.walk(forward=0.1, seconds=1)
    gone = math.hypot(real.moved[0] - x, real.moved[1] - y)
    assert way.estimated == pytest.approx((gone, 0, 0), abs=0.01) and way.estimated[0] > 0.05


def test_a_speed_above_the_limit_is_reduced(standing: Control) -> None:
    accepted = standing.drive(forward=0.3, left=0.4)
    assert accepted.left / accepted.forward == pytest.approx(4 / 3)
    assert math.hypot(accepted.forward / 0.15, accepted.left / 0.1) == pytest.approx(1)
    begun = time.monotonic()
    way = standing.walk(forward=1.0, seconds=0.4)
    assert 0.059 < way.commanded[0] < 0.15 * (time.monotonic() - begun)
    assert way.speed == pytest.approx((0.15, 0, 0))


def test_standing_twice_is_nothing(standing: Control, robot: Robot, real: SimulatedRobot) -> None:
    events = robot.events()
    standing.stand()
    assert robot.state().posture == "standing"
    real.press_stop()
    assert next(events).what == "stopped"  # and nothing before


def test_control_stays_while_nothing_is_asked(standing: Control, real: SimulatedRobot) -> None:
    pause(real, 3.5)  # longer than the robot leaves control to somebody silent
    assert real.holder
    standing.walk(seconds=0)


def test_joints_arrive_together_and_not_too_fast(standing: Control, robot: Robot, real: SimulatedRobot) -> None:
    standing.move_joints({"limb_yaw": 0.0}, seconds=0.5)
    real.wishes.clear()
    begun = time.monotonic()
    standing.move_joints({"limb_yaw": 0.5}, seconds=0.6)
    assert time.monotonic() - begun >= 0.6
    assert real.q("limb_yaw") == pytest.approx(0.5, abs=0.001)
    targets = [w["joints"]["limb_yaw"] for w in real.wishes]
    assert len(set(targets)) > 5 and targets == sorted(targets)
    speed = robot.description.joints["limb_yaw"].speed
    begun = time.monotonic()
    standing.move_joints({"limb_yaw": -0.5}, seconds=0.01)
    assert time.monotonic() - begun >= 1 / speed


def test_a_path_is_sent_a_little_ahead(standing: Control, real: SimulatedRobot) -> None:
    standing.move_joints({"limb_yaw": 0.0}, seconds=0.5)
    begun = real.q("limb_yaw")
    real.wishes.clear()
    standing.follow([(0.5, {"limb_yaw": 0.25}), (1.0, {"limb_yaw": 0.0})])
    yaws = [w["joints"]["limb_yaw"] for w in real.wishes]
    assert 0.02 < next(yaw for yaw in yaws if abs(yaw - begun) > 0.01) < 0.12
    assert max(yaws) == pytest.approx(0.25, abs=0.02) and real.q("limb_yaw") == pytest.approx(0, abs=0.001)


def test_refused_before_anything_moves(standing: Control, robot: Robot, real: SimulatedRobot) -> None:
    leg = next(n for n, j in robot.description.joints.items() if j.group == "legs")
    with at_rest(real):
        with pytest.raises(OutOfLimits) as limits:
            standing.move_joints({"limb_yaw": 99}, seconds=1)
        assert limits.value.allowed == robot.description.joints["limb_yaw"].limits
        with pytest.raises(OutOfLimits):
            standing.follow([(0.01, {"limb_yaw": 1.5})])
        with pytest.raises(Refused, match="gait") as no:
            standing.drive(joints={leg: 0.0})
        assert no.value.code == "not_supported"
        with pytest.raises(OutOfLimits):
            standing.gripper(1.5)


def test_pose(standing: Control, real: SimulatedRobot) -> None:
    standing.pose(height=0.09, pitch=0.1)
    assert real.wishes[-1]["pose"] == {"height": 0.09, "roll": 0.0, "pitch": 0.1}
    with pytest.raises(OutOfLimits) as limits:
        standing.pose(height=0.5)
    assert (limits.value.joint, limits.value.allowed) == ("height", (0.06, 0.125))
    standing.pose()


def test_gripper(standing: Control, robot: Robot, real: SimulatedRobot) -> None:
    closed, opened = robot.description.joints["gripper"].opening or (0, 0)
    hands = real.sim.hardware
    assert standing.gripper(1) is False
    assert real.q("gripper") == pytest.approx(opened, abs=0.001)
    hands.fault("joint-blocked", "gripper")  # something is between its jaws
    try:
        assert standing.gripper(0) is True
    finally:
        hands.clear("joint-blocked", "gripper")
    # It slipped out. With the angle it had last alone, motion would see no new order and leave the gripper as it is.
    until(lambda: not real.state["gripped"])
    assert standing.gripper(0) is False
    assert real.q("gripper") == pytest.approx(closed, abs=0.001)


def test_drive_names_only_what_is_given(standing: Control, real: SimulatedRobot) -> None:
    standing.drive(forward=0.05, pitch=0.1, joints={"limb_yaw": np.float64(0.25)}, within=0.2)
    until(lambda: real.wishes and real.wishes[-1]["pose"])
    wish, before = real.wishes[-1], real.state["commanded"]
    assert wish["pose"]["pitch"] == 0.1 and "height" not in wish["pose"]
    assert (wish["joints"]["limb_yaw"], wish["velocity"], wish["within"]) == (0.25, [0.05, 0.0, 0.0], 0.2)
    assert wish["joints"]["limb_elbow"] == pytest.approx(before[real.names.index("limb_elbow")])
    standing.pose()


# ------------------------------------------------------------------ control


def test_arm_first(robot: Robot) -> None:
    with robot.control("hasty") as c, pytest.raises(NotArmed):
        c.stand()


def test_held_by_another(robot: Robot, real: SimulatedRobot) -> None:
    with Robot() as other, other.control("walk.py"):
        with pytest.raises(HeldByOther) as held:
            robot.control("mine")
        assert held.value.holder == Party("program", "walk.py")
        with pytest.raises(HeldByOther, match="earlier connection of this program"):
            robot.control("walk.py")
    until(lambda: real.holder is None)
    robot.control("mine").release()


def test_control_again_ends_the_old_one(robot: Robot) -> None:
    old = robot.control("a")
    old.arm()
    old.drive(forward=0.0)
    new = robot.control("b")
    with pytest.raises(ControlLost) as lost:
        old.drive()
    assert lost.value.reason == "released"
    new.arm()
    assert robot.state().holder == Party("program", "b")


def test_leaving_the_block_settles(robot: Robot, real: SimulatedRobot) -> None:
    with robot.control("short") as c:
        c.arm()
        c.stand()
        c.drive(forward=0.1)
    state = robot.state()  # what the program itself was told, without waiting any longer
    assert (state.status, state.holder) == ("watching", None)


def test_silence_ends_control(standing: Control, real: SimulatedRobot) -> None:
    standing.drive(forward=0.1)
    until(lambda: real.holder is None)
    with pytest.raises(ControlLost) as lost:
        standing.drive(forward=0.1)
    assert lost.value.reason == "silent"
    assert lost.value.code == "no_lease"


def test_a_page_takes_over_during_a_walk(standing: Control, real: SimulatedRobot) -> None:
    with later(real, 0.3, real.take_over), pytest.raises(ControlLost) as lost:
        standing.walk(forward=0.1, seconds=5)
    assert (lost.value.reason, lost.value.by) == ("taken_over", Party("page", "Desktop"))


def test_a_person_stops_a_walk(standing: Control, robot: Robot, real: SimulatedRobot) -> None:
    with later(real, 0.3, real.press_stop), pytest.raises(Stopped) as stop:
        standing.walk(forward=0.1, seconds=5)
    assert (stop.value.reason, stop.value.by) == ("page_stop", Party("page", "Desktop"))
    with pytest.raises(Stopped) as again:
        robot.control("again")
    assert again.value.code == "stopped"


def test_stop_from_another_thread(standing: Control, robot: Robot, real: SimulatedRobot) -> None:
    with later(real, 0.3, lambda: robot.stop("too close")), pytest.raises(Stopped) as stop:
        standing.walk(forward=0.1, seconds=5)
    assert stop.value.reason == "too close"
    last = robot.state().last_stop
    assert last
    assert last.reason == "too close"


@pytest.mark.parametrize("reason", ["a cat\nahead", "a\tcat", "\u202etac a", "x" * 201, "\ud800"])
def test_no_reason_keeps_a_stop_from_working(
    standing: Control, robot: Robot, real: SimulatedRobot, reason: str
) -> None:
    standing.drive(forward=0.1)
    robot.stop(reason)
    until(lambda: real.status == "stopped")
    assert len(real.state["last_stop"]["reason"]) == min(len(reason), 200)


@pytest.mark.parametrize(("reason", "kind"), [("taken_over", ControlLost), ("stopped", Stopped)])
def test_why_control_ended_comes_after_the_state(
    scripted: Robot, script: Script, reason: str, kind: type[RobotError]
) -> None:
    """The state at rest comes first, and the news behind it."""
    script.state |= {"status": "moving", "playing": "stand", "posture": "lying"}

    def end() -> None:
        del script.state["playing"], script.state["holder"]
        script.state |= {"status": "stopped" if reason == "stopped" else "watching", "posture": "other"}
        by = {"kind": "page", "name": "Desktop"}

        def tell() -> None:
            if reason == "stopped":
                script.event("stopped", reason="page_stop", by=by)
            script.event("control_ended", client=1, reason=reason, by=by)

        script.later(0.2, tell)

    with scripted.control("test") as c:
        c.arm()
        with later(script, 0.1, lambda: script.call(end)), pytest.raises(kind) as lost:
            c.stand()
        assert isinstance(lost.value, ControlLost | Stopped) and lost.value.by == Party("page", "Desktop")


def test_a_page_takes_over_while_lying_down(standing: Control, real: SimulatedRobot) -> None:
    with (
        meanwhile(lambda: (until(lambda: real.status == "lying_down"), real.press_stop())),
        pytest.raises(Stopped) as stop,
    ):
        standing.lie_down()
    assert stop.value.by == Party("page", "Desktop")


@pytest.mark.parametrize("seconds", [-1, math.nan, math.inf])
def test_a_time_that_is_none(standing: Control, real: SimulatedRobot, seconds: float) -> None:
    with at_rest(real):
        with pytest.raises(ValueError, match="seconds"):
            standing.walk(forward=0.1, seconds=seconds)
        with pytest.raises(ValueError, match="seconds"):
            standing.move_joints({"limb_yaw": 0.1}, seconds=seconds)


def test_a_walk_of_a_distance_an_angle_and_steps(standing: Control, real: SimulatedRobot) -> None:
    way = standing.walk(forward=0.1, meters=0.05)
    assert way.commanded == pytest.approx((0.05, 0, 0))
    assert way.estimated == pytest.approx((0.05, 0, 0), abs=0.01)
    way = standing.walk(turn=-1.0, radians=0.5)
    assert way.commanded == pytest.approx((0, 0, -0.5))
    assert way.estimated[2] == pytest.approx(-0.5, abs=0.05)
    way = standing.walk(forward=5, steps=2)
    assert way.by == "steps"
    assert (way.commanded, way.speed.forward) == (way.estimated, pytest.approx(0.15))
    orders = {(u["number"], u["unit"], u["amount"]) for w in real.wishes if (u := w.get("until"))}
    assert orders == {(1, "meters", 0.05), (2, "radians", 0.5), (3, "steps", 2.0)}
    standing.drive()
    until(lambda: "until" not in real.wishes[-1])  # no walk is left over


def test_a_walk_says_what_measured_its_way(standing: Control, real: SimulatedRobot) -> None:
    way = standing.walk(forward=0.1, meters=0.15)
    assert way.by == "lidar" and way.estimated == pytest.approx((0.15, 0, 0), abs=0.02)
    real.sensors.missing["scan"] = "sensor_missing"
    way = standing.walk(forward=0.1, meters=0.15)
    assert way.by == "steps" and way.estimated == pytest.approx((0.15, 0, 0), abs=0.02)
    assert standing.walk(forward=0.1, seconds=0.2).by == "steps"


def test_a_walk_says_that_it_was_held_up(standing: Control, real: SimulatedRobot) -> None:
    free = standing.walk(forward=0.1, seconds=3)
    assert free.held_up == 0
    with later(real, 1, lambda: (real.hold_up(), pause(real, 1), real.hold_up())):
        held = standing.walk(forward=0.1, seconds=3)
    assert held.held_up == 2
    assert held.commanded == pytest.approx(free.commanded, abs=0.01)
    assert held.estimated[0] < free.estimated[0] - 0.03
    with later(real, 1, real.hold_up):
        held = standing.walk(forward=0.1, meters=0.2)
    assert held.held_up == 1 and held.estimated[0] == pytest.approx(0.2, abs=0.02)
    assert standing.walk(forward=0.1, seconds=0.5).held_up == 0


def test_a_walk_with_a_gait_by_name(standing: Control, robot: Robot, real: SimulatedRobot) -> None:
    assert robot.description.gaits["wave"].max_speed.forward == 0.03
    way = standing.walk(forward=0.1, meters=0.02, gait="wave")
    assert way.speed.forward == pytest.approx(0.03)
    assert {w.get("gait") for w in real.wishes if w.get("until")} == {"wave"}
    assert standing.drive(forward=0.1, gait="wave").forward == pytest.approx(0.03)
    assert standing.drive(forward=0.1).forward == pytest.approx(0.1)
    until(lambda: "gait" not in real.wishes[-1])
    standing.walk(seconds=0)
    with at_rest(real):
        with pytest.raises(OutOfLimits, match="too far"):
            standing.walk(forward=0.1, meters=20, gait="wave")  # without the gait it would come 60 m far
        with pytest.raises(Refused, match='no gait "gallop"') as unknown:
            standing.walk(0.1, steps=1, gait="gallop")
        assert unknown.value.code == "not_supported"
        with pytest.raises(Refused, match="no gait"):
            standing.drive(0.1, gait="gallop")


@pytest.mark.parametrize(
    ("ends", "why"),
    [
        ({"meters": 0}, "more than 0"),
        ({"meters": -1}, "sign of the speed"),
        ({"meters": math.nan}, "not nan"),
        ({"radians": math.inf}, "not inf"),
        ({"steps": 0}, "more than 0"),
        ({"steps": 1.5}, "whole"),
        ({"meters": 1, "steps": 1}, "with one of"),
        ({"meters": 1, "seconds": 1}, "with one of"),
        ({}, "Say where"),
        ({"radians": 1}, "give turn"),
        ({"meters": 1, "forward": math.nan}, "A speed is a number"),
        ({"meters": 1, "forward": 0}, "give forward or left"),
    ],
)
def test_a_walk_that_makes_no_sense(standing: Control, real: SimulatedRobot, ends: dict[str, Any], why: str) -> None:
    arguments: dict[str, Any] = {"forward": 0.1} | ends
    with at_rest(real), pytest.raises(ValueError, match=why):
        standing.walk(**arguments)


@pytest.mark.parametrize(
    ("ends", "most"),
    [
        ({"forward": 0.1, "meters": 60.1}, 60),
        ({"forward": 9, "meters": 91}, 90),  # it walks no faster than 0.15 m/s
        ({"turn": 0.5, "radians": 301}, 300),
        ({"forward": 0.1, "steps": 251}, 250),
    ],
)
def test_too_far_for_one_walk(standing: Control, ends: dict[str, Any], most: float) -> None:
    with pytest.raises(OutOfLimits, match="too far for one walk") as far:
        standing.walk(**ends)
    assert far.value.allowed == pytest.approx((0, most))


def test_a_walk_that_ends_early_says_how_far_it_came(standing: Control, real: SimulatedRobot) -> None:
    real.sensors.missing["scan"] = "sensor_missing"
    with (
        meanwhile(lambda: (until(lambda: _gone(real) > 0.02), real.press_stop())),
        pytest.raises(Stopped, match=r"of 2 meters far, by calculation") as stop,
    ):
        standing.walk(forward=0.1, meters=2)
    assert stop.value.moved is not None
    assert 0.02 < stop.value.moved[0] < 2


def _gone(real: SimulatedRobot) -> float:
    """In this walk, not in the one before."""
    return real.state.get("walked", {}).get("gone", 0.0) if real.status == "moving" else 0.0


@pytest.mark.parametrize(("by", "how"), [("steps", "by calculation"), ("lidar", "measured with the lidar")])
def test_a_walk_that_the_gait_cannot_finish(scripted: Robot, script: Script, by: str, how: str) -> None:
    # Only once it walks: what was told before would be the walk before this one.
    walked = {"number": 1, "gone": 0.03, "reached": False, "done": True, "by": by}
    script.when_answered["wish"] = lambda: script.state.update(walked=walked, moved=[0.03, 0.0, 0.0])
    with (
        scripted.control("test") as c,
        pytest.raises(RobotError, match=rf"before its goal. It came 0.03 of 2 meters far, {how}") as ended,
    ):
        c.walk(forward=0.1, meters=2)
    assert ended.value.code == "walk_ended"


def test_a_walk_that_loses_control_says_how_far_it_came(standing: Control, real: SimulatedRobot) -> None:
    real.sensors.missing["scan"] = "sensor_missing"
    with (
        meanwhile(lambda: (until(lambda: _gone(real) > 0.02), real.take_over())),
        pytest.raises(ControlLost, match=r"of 2 meters far, by calculation") as lost,
    ):
        standing.walk(forward=0.1, meters=2)
    assert lost.value.moved is not None
    assert 0.01 < lost.value.moved[0] < 2


def test_a_walk_that_loses_the_connection_says_how_far_it_came(scripted: Robot, script: Script) -> None:
    walked = {"number": 1, "gone": 0.03, "reached": False, "done": False}
    script.when_answered["wish"] = lambda: script.state.update(status="moving", walked=walked)
    with (
        scripted.control("test") as c,
        later(script, 0.3, lambda: script.call(script.hang_up)),
        pytest.raises(ConnectionLost, match=r"It came 0.03 of 2 meters far, by calculation"),
    ):
        c.walk(forward=0.1, meters=2)


def test_the_longest_walk_is_that_of_the_robot() -> None:
    assert load_robot("rospider").body.step_cycle == LONGEST_STEP


def test_one_movement_at_a_time(standing: Control, real: SimulatedRobot) -> None:
    codes: list[str] = []

    def second() -> None:
        try:
            standing.drive()
        except RobotError as error:
            codes.append(error.code)

    with later(real, 0.2, second):
        standing.walk(forward=0.1, seconds=2)
    assert codes == ["busy"]


# ------------------------------------------------------------------ Ctrl-C


def test_interrupting_a_walk_keeps_control(standing: Control, robot: Robot, real: SimulatedRobot) -> None:
    with later(real, 0.3, _thread.interrupt_main), pytest.raises(KeyboardInterrupt):
        standing.walk(forward=0.1, seconds=1000)
    assert robot.state().status == "ready"
    standing.walk(forward=0.1, seconds=0.1)


def test_interrupting_control_gives_it_back(scripted: Robot, script: Script) -> None:
    """Ctrl-C just when the answer comes: nobody would hold the Control."""
    script.when_answered["take"] = _thread.interrupt_main
    with pytest.raises(KeyboardInterrupt):
        scripted.control("test")
    until(lambda: script.commands("release"))
    script.when_answered.clear()
    scripted.control("again").arm()


# ------------------------------------------------------------------ the connection


def test_why_the_robot_hung_up_though_a_command_finds_the_closed_line_first(
    script: Script, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The robot's last line has come but is not read yet when the command is sent."""
    send, read = LiveLines.send, LiveLines.read
    held, found_closed = threading.Event(), threading.Event()

    async def send_when_closed(lines: LiveLines, *parts: bytes) -> None:
        try:
            await send(lines, *parts)
        except ConnectionError:
            found_closed.set()
            raise

    async def read_late(lines: LiveLines) -> bytes | None:
        line = await read(lines)
        if line and b"safety program" in line:
            held.set()
            await happens(found_closed.is_set)
            await asyncio.sleep(0.2)  # a command that does not wait for the reason has failed by now
        return line

    monkeypatch.setattr(LiveLines, "read", read_late)
    monkeypatch.setattr(LiveLines, "send", send_when_closed)
    with Robot() as robot:
        script.call(lambda: script.hang_up(error="guard_silent", message="The safety program does not answer."))
        until(held.is_set)  # if this fails, the library no longer reads with this class: hold back what it uses now
        with pytest.raises(ConnectionLost, match="safety program"):
            robot.control("test")
    assert found_closed.is_set()


def test_the_robot_hangs_up_during_a_walk(scripted: Robot, script: Script) -> None:
    last = {"error": "guard_silent", "message": "The safety program does not answer."}
    with (
        scripted.control("test") as c,
        later(script, 0.3, lambda: script.call(lambda: script.hang_up(**last))),
        pytest.raises(ConnectionLost, match="safety program") as lost,
    ):
        c.walk(forward=0.1, seconds=5)
    assert lost.value.code == "guard_silent"
    robot = scripted
    for use in (robot.state, lambda: next(robot.events()), lambda: next(robot.states()), lambda: robot.control("x")):
        with pytest.raises(ConnectionLost):
            use()


def test_no_answer_to_a_wish_in_time(scripted: Robot, script: Script) -> None:
    script.answers["wish"] = None
    begun = time.monotonic()
    with scripted.control("test") as c, pytest.raises(ConnectionLost, match=r"No answer within 1 s"):
        c.drive(forward=0.1)
    assert time.monotonic() - begun > 0.9


def test_stop_without_an_answer(scripted: Robot, script: Script) -> None:
    script.answers["stop"] = None
    begun = time.monotonic()
    with pytest.raises(ConnectionLost, match="No answer within 1 s"):
        scripted.stop()
    assert time.monotonic() - begun > 0.9


def test_stop_finds_another_way_when_the_connection_is_dead(scripted: Robot, script: Script) -> None:
    script.call(script.hang_up)
    until(lambda: not script.connections)
    scripted.stop("fell over")
    assert script.asked[-1] == ("stop", {"reason": "fell over"})


def test_a_new_key_ends_control(scripted: Robot, script: Script) -> None:
    last = {"error": "not_signed_in", "reason": "new_key", "message": "Sign in first."}
    with (
        scripted.control("test") as c,
        later(script, 0.3, lambda: script.call(lambda: script.hang_up(**last))),
        pytest.raises(ControlLost) as lost,
    ):
        c.walk(forward=0.1, seconds=5)
    assert lost.value.reason == "new_key"
    with pytest.raises(NotSignedIn):
        scripted.state()


def test_a_dead_program_loses_control_at_once(real: SimulatedRobot) -> None:
    program = "import os\nfrom hexodus import Robot\nc = Robot().control('dies')\nc.arm()\nos.kill(os.getpid(), 9)\n"
    assert subprocess.run([sys.executable, "-c", program], check=False).returncode == -9
    until(lambda: real.holder is None)
    assert real.last_end == "closed"  # not after the time that somebody silent gets


def test_close_ends_readers_in_other_threads(real: SimulatedRobot) -> None:
    robot = Robot()
    ended: list[str] = []

    def read(name: str) -> None:
        for _ in robot.events() if name == "events" else robot.states():
            pass
        ended.append(name)

    threads = [threading.Thread(target=read, args=(name,)) for name in ("events", "states")]
    for thread in threads:
        thread.start()
    pause(real, 0.2)
    robot.close()
    robot.close()
    for thread in threads:
        thread.join(HANG)
    assert sorted(ended) == ["events", "states"]
    with pytest.raises(ConnectionLost, match="closed"):
        robot.state()


def test_the_wrong_key(real: SimulatedRobot) -> None:
    with pytest.raises(NotSignedIn):
        Robot(key="wrong")


def test_nobody_there() -> None:
    with pytest.raises(ConnectionLost, match=r"127\.0\.0\.1:9"):
        Robot("http://127.0.0.1:9", KEY)


def test_another_major_version(script: Script) -> None:
    script.hello["interface"] = "2.0"
    with pytest.raises(Refused, match=r"version 2\.0"):
        Robot()
    script.hello["interface"] = "1.7"
    Robot().close()


def test_where_the_key_comes_from(real: SimulatedRobot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXODUS_KEY")
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(NotSignedIn, match="No application key"):
        Robot()
    file = tmp_path / ".config/hexodus/key"
    file.parent.mkdir(parents=True)
    file.write_text(real.sim.key + "\n", encoding="ascii")
    file.chmod(0o644)
    with pytest.raises(NotSignedIn, match="chmod 600"):
        Robot()
    file.chmod(0o600)
    Robot().close()


def test_over_the_local_socket(real: SimulatedRobot) -> None:
    with Robot(str(real.sim.run / "web/api.sock"), real.sim.key) as robot:
        assert robot.state().status == "watching"
        assert robot.camera.frame("gray").gray.shape == (400, 640)


@pytest.mark.parametrize(
    "address", ["http://192.0.2.1:80", "http://robot.local", "robot.local", "https://a/b", "ftp://x"]
)
def test_addresses_that_are_refused(address: str) -> None:
    with pytest.raises(ValueError, match=r"https"):
        Robot(address, KEY)


# ------------------------------------------------------------------ https: only the robot's own certificate


def _certificate(folder: Path, name: str) -> tuple[Path, Path]:
    """As the setup service makes it: signed by a key that is then thrown away."""
    folder.mkdir()
    (folder / "ext").write_text(f"subjectAltName=DNS:{name},IP:127.0.0.1\n", encoding="ascii")

    def run(*arguments: str) -> None:
        subprocess.run(["openssl", *arguments], cwd=folder, check=True, capture_output=True)

    new = ["req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes"]
    run(*new, "-x509", "-keyout", "ca.key", "-out", "ca.pem", "-subj", "/CN=signer", "-days", "2")
    run(*new, "-keyout", "key.pem", "-out", "request", "-subj", f"/CN={name}")
    run(
        "x509",
        "-req",
        "-in",
        "request",
        "-CA",
        "ca.pem",
        "-CAkey",
        "ca.key",
        "-days",
        "2",
        "-extfile",
        "ext",
        "-out",
        "c.pem",
    )
    return folder / "c.pem", folder / "key.pem"


def test_https_trusts_only_the_robots_certificate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    right, other = _certificate(tmp_path / "a", "localhost"), _certificate(tmp_path / "b", "localhost")
    with Script().serve(tls=right) as address:
        monkeypatch.setenv("HOME", str(tmp_path))
        with pytest.raises(ConnectionLost, match="HEXODUS_CERTIFICATE"):
            Robot(address, KEY)
        monkeypatch.setenv("HEXODUS_CERTIFICATE", str(other[0]))
        with pytest.raises(ConnectionLost, match="certificate"):
            Robot(address, KEY)
        monkeypatch.setenv("HEXODUS_CERTIFICATE", str(right[0]))
        with Robot(address, KEY) as robot:
            assert robot.state().status == "ready"


# ------------------------------------------------------------------ sensors


def test_a_picture_as_it_came(robot: Robot, tmp_path: Path) -> None:
    before = robot.now()
    frame = robot.camera.frame()
    assert frame.taken > before - 0.05
    assert frame.color.shape == (400, 640, 3)
    assert abs(int(frame.color[200, 500, 0]) - 200) < 8
    frame.save(str(tmp_path / "view.jpg"))
    assert (tmp_path / "view.jpg").read_bytes()[:2] == b"\xff\xd8"
    frame.save(str(tmp_path / "view.png"))
    with Image.open(tmp_path / "view.png") as picture:
        assert picture.size == (640, 400)
    with pytest.raises(AttributeError):
        _ = frame.gray


@pytest.mark.parametrize("raw", [False, True])
def test_color_and_depth_of_one_exposure(robot: Robot, raw: bool) -> None:
    frame = robot.camera.frame("color", "depth", raw=raw)
    assert frame.depth.dtype == np.float32
    assert frame.depth[200, 320] == pytest.approx(1.234)
    assert np.isnan(frame.depth[0, 0])
    assert frame.lens["depth"].fx == 450
    assert frame.color.shape == (400, 640, 3)
    if raw:
        assert frame.color[200, 500].tolist() == [200, 40, 40]


def test_a_computed_table(robot: Robot) -> None:
    table = robot.camera.frame("features").table("features")
    assert table["x"].tolist() == [1.5, 2.5, 3.5]
    assert table["id"].shape == (3, 4)


def test_every_frame_of_a_stream_has_the_lens(robot: Robot) -> None:
    for _ in range(6):  # more than the robot allows at once, so each must end with its loop
        frames = robot.camera.frames("gray")
        seen = [next(frames) for _ in range(3)]
        assert seen[0].number < seen[1].number < seen[2].number
        assert all(f.lens["gray"].cx == 320 for f in seen)
        del frames


def test_scan(robot: Robot) -> None:
    scan = robot.lidar.scan()
    assert scan.nearest(-0.4, 0.4) == pytest.approx(2.0)
    assert scan.nearest(1.2, 1.8) == pytest.approx(1.0)
    assert scan.nearest(3.0, -3.0) is None  # across the back
    assert scan.nearest(-math.pi, math.pi) == pytest.approx(1.0)
    assert scan.angles[1] == pytest.approx(math.pi - math.tau / 360)  # this head turns clockwise


def test_a_silent_sensor_raises_pythons_own_error(robot: Robot, real: SimulatedRobot) -> None:
    scans = robot.lidar.scans(timeout=1)
    next(scans)
    real.sensors.held.add("scan")
    with pytest.raises(TimeoutError, match="scan sent nothing for 1 s"):
        next(scans)


def test_everything_is_recorded_until_it_is_ended(scripted: Robot, script: Script) -> None:
    name = "recording-000003-no-date.mcap"
    script.pages["recording"] = {"recording": {"name": name, "seconds": 0.0}}
    assert scripted.record_everything(20) == name
    assert script.asked[-1] == ("recording", {"seconds": 20})
    script.pages["recording/end"] = {}
    scripted.end_recording()
    assert script.asked[-1][0] == "recording/end"


def test_pictures_and_videos_on_the_robot(scripted: Robot, script: Script, tmp_path: Path) -> None:
    picture = {"name": "picture-000001-20261230T211405Z.jpg", "kind": "picture", "bytes": 4}
    picture |= {"time": "2026-12-30T21:14:05Z"}
    film = {"name": "video-000002-no-date.webm", "kind": "video", "bytes": 4, "seconds": 2.5}
    script.pages["media/picture"] = picture
    taken = scripted.take_picture()
    assert (taken.kind, taken.time, taken.seconds) == ("picture", "2026-12-30T21:14:05Z", None)
    running = {"name": film["name"], "seconds": 0, "longest": 20, "waiting": False}
    script.pages["video"] = {"video": running}
    assert scripted.record_video(20) == film["name"]
    assert script.asked[-1] == ("video", {"seconds": 20})
    script.pages["video"] = "busy"
    with pytest.raises(Refused) as refused:
        scripted.record_video()
    assert refused.value.code == "busy"
    script.pages["video/end"] = {}
    scripted.end_video()
    script.pages["media"] = {"files": [film, picture], "room": 10**9}
    assert [m.name for m in scripted.media()] == [film["name"], taken.name]
    assert (scripted.media()[0].time, scripted.media()[0].seconds) == (None, 2.5)
    script.pages[f"media/{taken.name}"] = b"data"
    scripted.download(taken.name, str(tmp_path / "picture.jpg"))
    assert (tmp_path / "picture.jpg").read_bytes() == b"data"
    with pytest.raises(Refused) as refused:
        scripted.download("picture-000009-no-date.jpg", str(tmp_path / "none"))
    assert refused.value.code == "not_found"
    assert not (tmp_path / "none").exists()


def test_a_download_refused_once_is_not_taken_for_done(scripted: Robot, script: Script, tmp_path: Path) -> None:
    """The library asks a second time where the robot hung up, and must not take that for an answer here."""
    script.pages["media/picture-000001-no-date.jpg"] = "recorder_missing"
    with pytest.raises(Refused) as refused:
        scripted.download("picture-000001-no-date.jpg", str(tmp_path / "picture.jpg"))
    assert refused.value.code == "recorder_missing"
    assert len([path for path, _ in script.asked if path.startswith("media/")]) == 1


def test_a_missing_sensor(robot: Robot, real: SimulatedRobot) -> None:
    real.sensors.missing["camera"] = "sensor_missing"
    with pytest.raises(Refused) as no:
        robot.camera.frame()
    assert no.value.code == "sensor_missing"
    with pytest.raises(Refused, match="no sensor nose"):
        robot.sensor("nose")


def test_a_sensor_connection_too_many_says_so_though_the_question_finds_it_closed(script: Script) -> None:
    @contextlib.contextmanager
    def slowly() -> Generator[Connection]:
        address = f"ws{os.environ['HEXODUS_ADDRESS'][4:]}/api/v1/sensors/gas"
        with connect(
            address, additional_headers={"Authorization": f"Bearer {KEY}"}, open_timeout=HANG, ping_interval=None
        ) as connection:
            time.sleep(0.2)
            yield connection

    script.sensors, script.sensor_at_once = [SensorError(now=script.now(), error="busy").model_dump_json()], True
    with pytest.raises(Refused) as no:
        Sensor("gas", slowly, script.now).read("gas")
    assert no.value.code == "busy"


def test_a_sensor_without_a_class(script: Script) -> None:
    script.pages["robot"]["sensors"].append(
        {"name": "gas", "title": "Gas", "kinds": ["gas"], "frame": "gas_link", "rate": 10.0}
    )
    data = np.array([0.25, 0.5], "<f4").tobytes()
    line = {"number": 1, "now": script.now(), "taken": script.now(), "frame": "gas_link"}
    line |= {"parts": [{"kind": "gas", "as": "raw", "bytes": len(data)}]}
    script.sensors = [SensorItem.model_validate_json(json.dumps(line)).model_dump_json(by_alias=True), data]
    with Robot() as robot:
        item = robot.sensor("gas").read("gas")
    assert np.frombuffer(item.data, np.float32).tolist() == [0.25, 0.5]
    assert item.info["frame"] == "gas_link"


def test_after_a_walk_the_arm_catches_up_gently_with_a_program_that_led_it_on(
    standing: Control, real: SimulatedRobot
) -> None:
    """While the feet come down the robot holds the arm. It went on at four times the speed of the program before."""
    standing.move_joints({"limb_yaw": 0.0}, seconds=1)
    begun, pace, places = real.round, math.radians(15) * ROUND, list[tuple[int, float]]()

    def lead(seconds: float, forward: float, more: float = 0.0) -> float:
        """The fastest turn meanwhile, in rad/s."""
        first = len(places)
        for _ in range(round(seconds / (2 * ROUND))):
            standing.drive(forward, joints={"limb_yaw": (real.round - begun) * pace + more})
            places.append((real.round, real.q("limb_yaw")))
            real.pause(2 * ROUND)
        return max(
            (b[1] - a[1]) / ((b[0] - a[0]) * ROUND) for a, b in zip(places[first:], places[first + 2 :], strict=False)
        )

    usual = lead(1.5, 0.075)
    after = lead(2.5, 0.0)
    stood = [place for _, place in places]
    assert any(a == b for a, b in itertools.pairwise(stood[20:]))  # it was held
    assert after < usual + 0.4
    assert places[-1][1] == pytest.approx((places[-1][0] - begun) * pace, abs=6 * pace)
    assert lead(0.5, 0.0, more=0.4) > 1.0  # it has caught up, so a fast order is followed fast
