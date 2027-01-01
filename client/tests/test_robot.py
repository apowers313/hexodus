"""The package against a small fake robot behind the real web interface."""

import _thread
import contextlib
import math
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator, Iterator
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi import Request, Response
from PIL import Image
from websockets.sync.client import connect
from websockets.sync.connection import Connection

from fake_robot import KEY, ROUND, FakeRobot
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
from patience import HANG, meanwhile, until
from rospider_os.robotfile import load_robot


@pytest.fixture
def robot(served: FakeRobot) -> Iterator[Robot]:
    with Robot() as robot:
        yield robot


@pytest.fixture
def standing(robot: Robot) -> Iterator[Control]:
    with robot.control("test") as c:
        c.arm()
        c.stand()
        yield c


def later(served: FakeRobot, seconds: float, action: Callable[[], object]) -> contextlib.AbstractContextManager[None]:
    """So long after the robot has begun to move, in its rounds."""

    def act() -> None:
        until(lambda: served.status == "moving" or served.playing)
        pause(served, seconds)
        action()

    return meanwhile(act)


def pause(served: FakeRobot, seconds: float) -> None:
    here = served.round
    until(lambda: served.round >= here + seconds / ROUND)


# ------------------------------------------------------------------ reading


def test_state_and_description(robot: Robot, served: FakeRobot) -> None:
    assert robot.description.max_speed == (0.15, 0.1, 0.5)
    about = robot.description
    assert list(about.joints) == served.names
    assert about.actions == {"walk", "pose", "stand", "lie_down", "joints", "gripper"}
    assert about.sensors["camera"] == ("color", "depth", "gray", "features")
    assert about.urdf.startswith("<?xml") or "<robot" in about.urdf
    assert sum(j.opening is not None for j in about.joints.values()) == 1
    state = robot.state()
    assert (state.status, state.posture, state.battery.voltage) == ("watching", "lying", 11.4)
    assert np.isnan(state.joints.measured[0])
    assert state.joints.commanded.shape == (len(about.joints),)
    assert state.imu.acceleration[0].tolist() == [0.0, 0.0, 9.8]


def test_meters(robot: Robot) -> None:
    meters = robot.meters()
    assert meters["gpu"]["load"] == 0.4 and meters["programs"]["guard"]["restarts"] == 0


def test_battery_computer_and_display(robot: Robot, served: FakeRobot) -> None:
    assert robot.state().battery == Battery(voltage=11.4, charge=48)
    computer = robot.computer()
    assert (computer.temperature, computer.load, computer.memory) == (61.0, 0.3, (2e9, 4e9))
    assert (computer.wifi, computer.signal, computer.bars) == ("home", -54, 4)
    robot.display("Hello", seconds=3)
    assert served.displayed == [("Hello", 3)]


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


def test_a_slow_reader_gets_the_newest_state(robot: Robot, served: FakeRobot) -> None:
    states = robot.states(30)
    next(states)
    before = served.round
    until(lambda: served.round > before + 15)
    newest = robot.state().round
    assert next(states).round >= newest > before


def test_rate_is_checked_at_the_call(robot: Robot) -> None:
    for rate in (0, 31, -1):
        with pytest.raises(ValueError, match="rate"):
            robot.states(rate)


def test_no_event_is_skipped(robot: Robot, served: FakeRobot) -> None:
    events = robot.events()  # from now on, although nobody reads yet

    def many() -> None:
        for number in range(200):
            served.event("warning", warning="servo_warm", value=float(number))

    served.call(many)
    served.press_stop()
    seen: list[Event] = [next(events) for _ in range(201)]
    assert [e.what for e in seen] == ["warning"] * 200 + ["stopped"]
    assert seen[0].reason == "servo_warm"
    assert (seen[-1].reason, seen[-1].by) == ("stop_button", Party("page", "Laptop"))


@pytest.mark.parametrize("ahead", [0.0, 5000.0, -3000.0])
def test_the_robots_clock(ahead: float, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRobot(ahead=max(ahead, -time.monotonic() / 2))
    with fake.serve() as address, Robot(address, KEY) as robot:
        # It learns from the message that was on its way for the shortest time.
        until(lambda: abs(robot.now() - fake.now()) < 0.1)


def test_on_the_robot_the_clock_is_that_of_python(monkeypatch: pytest.MonkeyPatch) -> None:
    boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    monkeypatch.setattr("fake_robot.BOOT", boot)
    with FakeRobot().serve() as address, Robot(address, KEY) as robot:
        before = time.monotonic()
        assert before <= robot.now() <= time.monotonic()


def test_the_made_up_robot_without_limb_and_sensors() -> None:
    fake = FakeRobot("small")
    with fake.serve() as address, Robot(address, KEY) as robot, robot.control("small") as c:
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


def test_a_walk_from_lying_to_lying(robot: Robot, served: FakeRobot) -> None:
    with robot.control("first walk") as c:
        c.arm()
        c.stand()
        state = robot.state()
        assert (state.posture, state.holder) == ("standing", Party("program", "first walk"))
        begun = time.monotonic()
        way = c.walk(forward=0.10, seconds=1)
        assert 0.099 < way.commanded[0] < 0.10 * (time.monotonic() - begun)
        assert robot.state().status == "ready"
        assert way.estimated[0] == pytest.approx(served.moved[0]) and way.estimated[0] > 0.07
        c.lie_down()
        with pytest.raises(ControlLost) as lost:
            c.walk(forward=0.1, seconds=1)
        assert lost.value.reason == "lay_down"
    assert robot.state().force == "limp"
    assert not served.commands("release")  # leaving the block afterward is silent


def test_the_way_is_seen_from_where_the_walk_began(standing: Control, served: FakeRobot) -> None:
    standing.walk(turn=math.pi / 2, seconds=1)
    x, y, turned = served.moved
    way = standing.walk(forward=0.1, seconds=0.5)
    assert turned > 1
    assert way.estimated == pytest.approx((math.hypot(served.moved[0] - x, served.moved[1] - y), 0, 0), abs=1e-6)
    assert way.estimated[0] > 0.02


def test_a_speed_above_the_limit_is_reduced(standing: Control) -> None:
    accepted = standing.drive(forward=0.3, left=0.4)
    assert accepted.forward == pytest.approx(0.09)
    assert accepted.left == pytest.approx(0.12)
    begun = time.monotonic()
    way = standing.walk(forward=1.0, seconds=0.4)
    assert 0.059 < way.commanded[0] < 0.15 * (time.monotonic() - begun)
    assert way.speed == pytest.approx((0.15, 0, 0))


def test_standing_twice_is_nothing(standing: Control, robot: Robot, served: FakeRobot) -> None:
    events, played = robot.events(), served.play_until
    standing.stand()
    assert len(served.commands("stand")) == 2
    assert (served.play_until, served.playing) == (played, None)
    served.press_stop()
    assert next(events).what == "stopped"  # and nothing before


def test_control_stays_while_nothing_is_asked(standing: Control, served: FakeRobot) -> None:
    before, begun = len(served.commands("keep")), time.monotonic()
    pause(served, 3)  # longer than the robot leaves control to somebody silent
    keeps = len(served.commands("keep")) - before
    assert served.holder and 1 < keeps < 2 + (time.monotonic() - begun) / 0.1
    standing.walk(seconds=0)


def test_joints_arrive_together_and_not_too_fast(standing: Control, robot: Robot, served: FakeRobot) -> None:
    begun = time.monotonic()
    standing.move_joints({"limb_yaw": 0.5}, seconds=0.6)
    assert time.monotonic() - begun >= 0.6
    assert served.q["limb_yaw"] == pytest.approx(0.5)
    targets = [w["joints"]["limb_yaw"] for w in served.commands("wish") if "joints" in w]
    assert targets == sorted(targets)
    speed = robot.description.joints["limb_yaw"].speed
    begun = time.monotonic()
    standing.move_joints({"limb_yaw": -0.5}, seconds=0.01)
    assert time.monotonic() - begun >= 1 / speed


def test_a_path_is_sent_a_little_ahead(standing: Control, served: FakeRobot) -> None:
    standing.follow([(0.5, {"limb_yaw": 0.25}), (1.0, {"limb_yaw": 0.0})])
    first = next(w for w in served.commands("wish") if "joints" in w)
    assert first["joints"]["limb_yaw"] == pytest.approx(0.05, abs=0.02)
    assert served.q["limb_yaw"] == pytest.approx(0)


def test_refused_before_anything_moves(standing: Control, robot: Robot, served: FakeRobot) -> None:
    sent = len(served.commands("wish"))
    with pytest.raises(OutOfLimits) as limits:
        standing.move_joints({"limb_yaw": 99}, seconds=1)
    assert limits.value.allowed == robot.description.joints["limb_yaw"].limits
    with pytest.raises(OutOfLimits):
        standing.follow([(0.01, {"limb_yaw": 0.5})])
    leg = next(n for n, j in robot.description.joints.items() if j.group == "legs")
    with pytest.raises(Refused, match="gait") as no:
        standing.drive(joints={leg: 0.0})
    assert no.value.code == "not_supported"
    with pytest.raises(OutOfLimits):
        standing.gripper(1.5)
    assert len(served.commands("wish")) == sent


def test_pose(standing: Control, served: FakeRobot) -> None:
    standing.pose(height=0.09, pitch=0.1)
    assert served.pose == {"height": 0.09, "roll": 0.0, "pitch": 0.1}
    with pytest.raises(OutOfLimits) as limits:
        standing.pose(height=0.5)
    assert (limits.value.joint, limits.value.allowed) == ("height", (0.05, 0.15))


def test_gripper(standing: Control, served: FakeRobot) -> None:
    assert served.gripper
    assert served.gripper.gripper
    assert standing.gripper(1) is False
    assert served.q[served.gripper.name] == pytest.approx(served.gripper.gripper.open)
    served.holds_something = True
    assert standing.gripper(0) is True


def test_an_order_for_the_gripper_begins_with_another_angle(standing: Control, robot: Robot, served: FakeRobot) -> None:
    """Motion takes the angle it had last for no new order: with it alone the gripper would stay as it is."""
    assert served.gripper
    name = served.gripper.name
    standing.gripper(0)
    closed = served.q[name]
    served.q[name] = closed + 0.05  # it held something there, which slipped out
    place = served.names.index(name)
    until(lambda: robot.state().joints.commanded[place] > closed + 0.04)
    before = len(served.commands("wish"))
    standing.gripper(0)
    sent = [wish["joints"][name] for wish in served.commands("wish")[before:] if "joints" in wish]
    assert closed < sent[0] < closed + 0.05
    assert sent[-1] == pytest.approx(closed)


def test_drive_names_only_what_is_given(standing: Control, served: FakeRobot) -> None:
    standing.drive(forward=0.05, pitch=0.1, joints={"limb_yaw": np.float64(0.25)}, within=0.2)
    wish = served.commands("wish")[-1]
    assert wish["pose"] == {"pitch": 0.1}
    assert wish["joints"] == {"limb_yaw": 0.25}
    assert (wish["velocity"], wish["within"]) == ([0.05, 0.0, 0.0], 0.2)


# ------------------------------------------------------------------ control


def test_arm_first(robot: Robot) -> None:
    with robot.control("hasty") as c, pytest.raises(NotArmed):
        c.stand()


def test_held_by_another(robot: Robot, served: FakeRobot) -> None:
    with Robot() as other, other.control("walk.py"):
        with pytest.raises(HeldByOther) as held:
            robot.control("mine")
        assert held.value.holder == Party("program", "walk.py")
        with pytest.raises(HeldByOther, match="earlier connection of this program"):
            robot.control("walk.py")
    until(lambda: served.holder is None)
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


def test_leaving_the_block_settles(robot: Robot, served: FakeRobot) -> None:
    with robot.control("short") as c:
        c.arm()
        c.stand()
        c.drive(forward=0.1)
    assert served.status == "watching"
    assert served.holder is None


def test_silence_ends_control(standing: Control, served: FakeRobot) -> None:
    standing.drive(forward=0.1)
    until(lambda: served.last_end)
    with pytest.raises(ControlLost) as lost:
        standing.drive(forward=0.1)
    assert lost.value.reason == "silent"
    assert lost.value.code == "no_lease"


def test_a_page_takes_over_during_a_walk(standing: Control, served: FakeRobot) -> None:
    with later(served, 0.3, served.take_over), pytest.raises(ControlLost) as lost:
        standing.walk(forward=0.1, seconds=5)
    assert (lost.value.reason, lost.value.by) == ("taken_over", Party("page", "Desktop"))


def test_a_person_stops_a_walk(standing: Control, robot: Robot, served: FakeRobot) -> None:
    with later(served, 0.3, served.press_stop), pytest.raises(Stopped) as stop:
        standing.walk(forward=0.1, seconds=5)
    assert (stop.value.reason, stop.value.by) == ("stop_button", Party("page", "Laptop"))
    with pytest.raises(Stopped) as again:
        robot.control("again")
    assert again.value.code == "stopped"


def test_stop_from_another_thread(standing: Control, robot: Robot, served: FakeRobot) -> None:
    with later(served, 0.3, lambda: robot.stop("too close")), pytest.raises(Stopped) as stop:
        standing.walk(forward=0.1, seconds=5)
    assert stop.value.reason == "too close"
    last = robot.state().last_stop
    assert last
    assert last.reason == "too close"


@pytest.mark.parametrize("reason", ["a cat\nahead", "a\tcat", "\u202etac a", "x" * 201, "\ud800"])
def test_no_reason_keeps_a_stop_from_working(standing: Control, robot: Robot, served: FakeRobot, reason: str) -> None:
    standing.drive(forward=0.1)
    robot.stop(reason)
    assert served.last_stop
    assert len(served.last_stop["reason"]) == min(len(reason), 200)


def test_why_control_ended_while_standing_up(robot: Robot, served: FakeRobot) -> None:
    served.takes = HANG
    served.events_late = 0.2
    with robot.control("test") as c:
        c.arm()
        with later(served, 0.1, served.take_over), pytest.raises(ControlLost) as lost:
            c.stand()
        assert lost.value.reason == "taken_over"


def test_a_page_takes_over_while_lying_down(standing: Control, served: FakeRobot) -> None:
    served.takes = HANG
    with later(served, 0.1, served.take_over), pytest.raises(ControlLost) as lost:
        standing.lie_down()
    assert lost.value.reason == "taken_over"


def test_a_stop_is_told_although_the_robot_rests_already(robot: Robot, served: FakeRobot) -> None:
    """The state at rest comes first, and the news of the stop right behind it."""
    served.takes = HANG
    with robot.control("late") as c:
        c.arm()
        with later(served, 0.15, served.stop_told_last), pytest.raises(Stopped):
            c.stand()


@pytest.mark.parametrize("seconds", [-1, math.nan, math.inf])
def test_a_time_that_is_none(standing: Control, served: FakeRobot, seconds: float) -> None:
    sent = len(served.commands("wish"))
    with pytest.raises(ValueError, match="seconds"):
        standing.walk(forward=0.1, seconds=seconds)
    with pytest.raises(ValueError, match="seconds"):
        standing.move_joints({"limb_yaw": 0.1}, seconds=seconds)
    assert len(served.commands("wish")) == sent


def test_a_walk_of_a_distance_an_angle_and_steps(standing: Control, served: FakeRobot) -> None:
    way = standing.walk(forward=0.1, meters=0.05)
    assert way.commanded == pytest.approx((0.05, 0, 0))
    assert way.estimated == pytest.approx((served.moved[0], 0, 0)) and way.estimated[0] == pytest.approx(
        0.05, abs=0.004
    )
    way = standing.walk(turn=-1.0, radians=0.5)
    assert way.commanded == pytest.approx((0, 0, -0.5))
    assert way.estimated[2] == pytest.approx(-0.5, abs=0.04)
    way = standing.walk(forward=5, steps=2)
    assert (way.commanded, way.speed.forward) == (way.estimated, pytest.approx(0.15))
    orders = {(u["number"], u["unit"], u["amount"]) for w in served.commands("wish") if (u := w.get("until"))}
    assert orders == {(1, "meters", 0.05), (2, "radians", 0.5), (3, "steps", 2.0)}
    assert "until" not in served.commands("wish")[-1]  # no walk is left over


def test_a_walk_with_a_gait_by_name(standing: Control, robot: Robot, served: FakeRobot) -> None:
    assert robot.description.gaits["wave"].max_speed.forward == 0.03
    way = standing.walk(forward=0.1, meters=0.02, gait="wave")
    assert way.speed.forward == pytest.approx(0.03)
    assert {w.get("gait") for w in served.commands("wish") if w.get("until")} == {"wave"}
    assert standing.drive(forward=0.1, gait="wave").forward == pytest.approx(0.03)
    assert standing.drive(forward=0.1).forward == pytest.approx(0.1)
    assert "gait" not in served.commands("wish")[-1]
    sent = len(served.commands("wish"))
    with pytest.raises(OutOfLimits, match="too far"):
        standing.walk(forward=0.1, meters=20, gait="wave")  # without the gait it would come 60 m far
    with pytest.raises(Refused, match='no gait "gallop"') as unknown:
        standing.walk(0.1, steps=1, gait="gallop")
    assert unknown.value.code == "not_supported"
    with pytest.raises(Refused, match="no gait"):
        standing.drive(0.1, gait="gallop")
    assert len(served.commands("wish")) == sent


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
def test_a_walk_that_makes_no_sense(standing: Control, served: FakeRobot, ends: dict[str, Any], why: str) -> None:
    sent = len(served.commands("wish"))
    arguments: dict[str, Any] = {"forward": 0.1} | ends
    with pytest.raises(ValueError, match=why):
        standing.walk(**arguments)
    assert len(served.commands("wish")) == sent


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


def test_a_walk_that_ends_early_says_how_far_it_came(standing: Control, served: FakeRobot) -> None:
    served.gives_up_at = 0.03
    with pytest.raises(RobotError, match=r"before its goal. It came 0.03 of 2 meters far, by calculation") as ended:
        standing.walk(forward=0.1, meters=2)
    assert ended.value.code == "walk_ended"
    served.walked_by = "lidar"
    with pytest.raises(RobotError, match=r"It came 0.03 of 2 meters far, measured with the lidar"):
        standing.walk(forward=0.1, meters=2)
    served.gives_up_at = math.inf
    assert standing.walk(forward=0.1, meters=0.02).by == "lidar"
    served.walked_by = "steps"
    assert standing.walk(forward=0.1, meters=0.02).by == "steps"
    came = served.moved[0]

    def stop_on_the_way() -> None:
        until(lambda: served.moved[0] > came + 0.02)
        served.press_stop()

    with later(served, 0, stop_on_the_way), pytest.raises(Stopped, match=r"of 2 meters far, by calculation") as stop:
        standing.walk(forward=0.1, meters=2)
    assert stop.value.moved is not None
    assert 0.02 < stop.value.moved[0] < 2


@pytest.mark.parametrize(("how", "kind"), [("take_over", ControlLost), ("hang_up", ConnectionLost)])
def test_a_walk_that_loses_control_says_how_far_it_came(
    standing: Control, served: FakeRobot, how: str, kind: type[RobotError]
) -> None:
    def lose() -> None:
        until(lambda: served.moved[0] > 0.02)
        served.call(served.hang_up) if how == "hang_up" else served.take_over()

    with later(served, 0, lose), pytest.raises(kind, match=r"of 2 meters far, by calculation") as lost:
        standing.walk(forward=0.1, meters=2)
    assert lost.value.moved is not None
    assert 0.01 < lost.value.moved[0] < 2


def test_the_longest_walk_is_that_of_the_robot() -> None:
    assert load_robot("rospider").body.step_cycle == LONGEST_STEP


def test_one_movement_at_a_time(standing: Control, served: FakeRobot) -> None:
    codes: list[str] = []

    def second() -> None:
        try:
            standing.drive()
        except RobotError as error:
            codes.append(error.code)

    with later(served, 0.2, second):
        standing.walk(forward=0.1, seconds=2)
    assert codes == ["busy"]


# ------------------------------------------------------------------ Ctrl-C


def test_interrupting_a_walk_keeps_control(standing: Control, robot: Robot, served: FakeRobot) -> None:
    with later(served, 0.3, _thread.interrupt_main), pytest.raises(KeyboardInterrupt):
        standing.walk(forward=0.1, seconds=1000)
    assert robot.state().status == "ready"
    standing.walk(forward=0.1, seconds=0.1)


def test_interrupting_control_gives_it_back(robot: Robot, served: FakeRobot) -> None:
    """Ctrl-C just when the answer comes: nobody would hold the Control."""
    served.when_answered["take"] = _thread.interrupt_main
    with pytest.raises(KeyboardInterrupt):
        robot.control("test")
    until(lambda: served.last_end)
    assert served.last_end == "released"  # not because nobody said anything any more
    served.when_answered.clear()
    robot.control("again").arm()


def test_interrupting_stand_leaves_another_posture(robot: Robot, served: FakeRobot) -> None:
    served.takes = HANG
    with robot.control("test") as c:
        c.arm()
        with later(served, 0.15, _thread.interrupt_main), pytest.raises(KeyboardInterrupt):
            c.stand()
        assert served.posture == "other"
        assert set(served.commands("wish")[-1]) == {"t", "v", "id", "lease", "seen"}


def test_lying_down_is_finished_after_ctrl_c(standing: Control, served: FakeRobot) -> None:
    served.takes = 2
    with later(served, 0.1, _thread.interrupt_main), pytest.raises(KeyboardInterrupt):
        standing.lie_down()
    assert served.posture == "lying"


# ------------------------------------------------------------------ the connection


def test_why_the_robot_hung_up_though_a_command_finds_the_closed_line_first(
    served: FakeRobot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The robot's last line has come but is not read yet when the command is sent."""
    send, recv = Connection.send, Connection.recv
    held, found_closed = threading.Event(), threading.Event()

    def send_when_closed(line: Connection, text: str) -> None:
        until(lambda: line.close_code is not None)
        try:
            send(line, text)
        finally:
            found_closed.set()

    def read_late(line: Connection, timeout: float | None = None) -> str | bytes:
        text = recv(line, timeout)
        if "safety program" in str(text):
            held.set()
            found_closed.wait(HANG)
            time.sleep(0.2)  # as on a busy computer: a command that does not wait for the reason has failed by now
        return text

    monkeypatch.setattr(Connection, "recv", read_late)
    with Robot() as robot:
        monkeypatch.setattr(Connection, "send", send_when_closed)
        served.call(lambda: served.hang_up({"error": "guard_silent", "message": "The safety program does not answer."}))
        until(held.is_set)  # if this fails, the library no longer reads with this class: hold back what it uses now
        with pytest.raises(ConnectionLost, match="safety program"):
            robot.control("test")
    assert found_closed.is_set()


def test_the_robot_hangs_up_during_a_walk(standing: Control, robot: Robot, served: FakeRobot) -> None:
    last = {"error": "guard_silent", "message": "The safety program does not answer."}
    with (
        later(served, 0.3, lambda: served.call(lambda: served.hang_up(last))),
        pytest.raises(ConnectionLost, match="safety program") as lost,
    ):
        standing.walk(forward=0.1, seconds=5)
    assert lost.value.code == "guard_silent"
    for use in (robot.state, lambda: next(robot.events()), lambda: next(robot.states()), lambda: robot.control("x")):
        with pytest.raises(ConnectionLost):
            use()


def test_no_answer_to_a_wish_in_time(standing: Control, served: FakeRobot) -> None:
    served.answers = False
    begun = time.monotonic()
    with pytest.raises(ConnectionLost, match=r"No answer within 0\.5 s"):
        standing.drive(forward=0.1)
    assert time.monotonic() - begun > 0.4


def test_stop_without_an_answer(robot: Robot, served: FakeRobot) -> None:
    served.answers = False
    begun = time.monotonic()
    with pytest.raises(ConnectionLost, match="No answer within 1 s"):
        robot.stop()
    assert time.monotonic() - begun > 0.9


def test_stop_finds_another_way_when_the_connection_is_dead(robot: Robot, served: FakeRobot) -> None:
    served.call(served.hang_up)
    until(lambda: not served.clients)
    robot.stop("fell over")
    assert served.stops_by_http == ["fell over"]


def test_a_new_key_ends_control(standing: Control, robot: Robot, served: FakeRobot) -> None:
    last = {"error": "not_signed_in", "reason": "new_key", "message": "Sign in first."}
    with later(served, 0.3, lambda: served.call(lambda: served.hang_up(last))), pytest.raises(ControlLost) as lost:
        standing.walk(forward=0.1, seconds=5)
    assert lost.value.reason == "new_key"
    with pytest.raises(NotSignedIn):
        robot.state()


def test_a_dead_program_loses_control_at_once(served: FakeRobot, tmp_path: Path) -> None:
    program = "import os\nfrom hexodus import Robot\nc = Robot().control('dies')\nc.arm()\nos.kill(os.getpid(), 9)\n"
    assert subprocess.run([sys.executable, "-c", program], check=False).returncode == -9
    until(lambda: served.holder is None)
    assert served.last_end == "closed"  # not after the time that somebody silent gets


def test_close_ends_readers_in_other_threads(served: FakeRobot) -> None:
    robot = Robot()
    ended: list[str] = []

    def read(name: str) -> None:
        for _ in robot.events() if name == "events" else robot.states():
            pass
        ended.append(name)

    threads = [threading.Thread(target=read, args=(name,)) for name in ("events", "states")]
    for thread in threads:
        thread.start()
    pause(served, 0.2)
    robot.close()
    robot.close()
    for thread in threads:
        thread.join(HANG)
    assert sorted(ended) == ["events", "states"]
    with pytest.raises(ConnectionLost, match="closed"):
        robot.state()


def test_the_wrong_key(served: FakeRobot) -> None:
    with pytest.raises(NotSignedIn):
        Robot(key="wrong")


def test_nobody_there() -> None:
    with pytest.raises(ConnectionLost, match=r"127\.0\.0\.1:9"):
        Robot("http://127.0.0.1:9", KEY)


def test_another_major_version(served: FakeRobot) -> None:
    served.interface = "2.0"
    with pytest.raises(Refused, match=r"version 2\.0"):
        Robot()
    served.interface = "1.7"
    Robot().close()


def test_where_the_key_comes_from(served: FakeRobot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXODUS_KEY")
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(NotSignedIn, match="No program key"):
        Robot()
    file = tmp_path / ".config/rospider/key"
    file.parent.mkdir(parents=True)
    file.write_text(KEY + "\n", encoding="ascii")
    file.chmod(0o644)
    with pytest.raises(NotSignedIn, match="chmod 600"):
        Robot()
    file.chmod(0o600)
    Robot().close()


def test_over_the_local_socket(tmp_path: Path) -> None:
    fake = FakeRobot()
    with fake.serve(tmp_path / "api.sock") as path, Robot(path, KEY) as robot:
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
    with FakeRobot().serve(tls=right) as address:
        monkeypatch.setenv("HOME", str(tmp_path))
        with pytest.raises(ConnectionLost, match="HEXODUS_CERTIFICATE"):
            Robot(address, KEY)
        monkeypatch.setenv("HEXODUS_CERTIFICATE", str(other[0]))
        with pytest.raises(ConnectionLost, match="certificate"):
            Robot(address, KEY)
        monkeypatch.setenv("HEXODUS_CERTIFICATE", str(right[0]))
        with Robot(address, KEY) as robot:
            assert robot.state().status == "watching"
            assert robot.lidar.scan().ranges.size == 360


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


def test_every_frame_of_a_stream_has_the_lens(robot: Robot, served: FakeRobot) -> None:
    frames = robot.camera.frames("gray")
    seen = [next(frames) for _ in range(3)]
    assert [f.number - seen[0].number for f in seen] == [0, 1, 2]
    assert all(f.lens["gray"].cx == 320 for f in seen)
    del frames
    until(lambda: served.sensor_connections == 0)


def test_scan(robot: Robot) -> None:
    scan = robot.lidar.scan()
    assert scan.nearest(-0.4, 0.4) == pytest.approx(2.0)
    assert scan.nearest(1.2, 1.8) == pytest.approx(1.0)
    assert scan.nearest(3.0, -3.0) is None  # across the back
    assert scan.nearest(-math.pi, math.pi) == pytest.approx(1.0)
    assert scan.angles[1] == pytest.approx(math.tau / 360)


def test_a_silent_sensor_raises_pythons_own_error(robot: Robot, served: FakeRobot) -> None:
    scans = robot.lidar.scans(timeout=1)
    next(scans)
    served.held.add("scan")
    with pytest.raises(TimeoutError, match="scan sent nothing for 1 s"):
        next(scans)


def test_pictures_and_videos_on_the_robot(robot: Robot, served: FakeRobot, tmp_path: Path) -> None:
    taken = robot.take_picture()
    assert (taken.kind, taken.time, taken.seconds) == ("picture", "2026-12-30T21:14:05Z", None)
    name = robot.record_video(20)
    assert served.video
    assert served.video["longest"] == 20
    with pytest.raises(Refused) as refused:
        robot.record_video()
    assert refused.value.code == "busy"
    robot.end_video()
    robot.end_video()
    assert [m.name for m in robot.media()] == [name, taken.name]
    assert (robot.media()[0].time, robot.media()[0].seconds) == (None, 2.5)
    robot.download(name, str(tmp_path / "video.webm"))
    assert (tmp_path / "video.webm").read_bytes() == b"data"
    with pytest.raises(Refused) as refused:
        robot.download("picture-000009-no-date.jpg", str(tmp_path / "none"))
    assert refused.value.code == "not_found"
    assert not (tmp_path / "none").exists()


def test_a_download_refused_once_is_not_taken_for_done(
    robot: Robot, served: FakeRobot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = robot.take_picture().name
    answer = served._media  # pyright: ignore[reportPrivateUsage]
    refusals = [Response('{"error":{"code":"recorder_missing","message":"Try again."}}', 503)]

    async def once(path: str, request: Request) -> Response:
        return refusals.pop() if refusals else await answer(path, request)

    monkeypatch.setattr(served, "_media", once)
    with pytest.raises(Refused) as refused:
        robot.download(name, str(tmp_path / "picture.jpg"))
    assert refused.value.code == "recorder_missing"


def test_a_missing_sensor(robot: Robot, served: FakeRobot) -> None:
    served.missing["camera"] = "sensor_missing"
    with pytest.raises(Refused) as no:
        robot.camera.frame()
    assert no.value.code == "sensor_missing"
    with pytest.raises(Refused, match="no sensor nose"):
        robot.sensor("nose")


def test_a_sensor_connection_too_many_says_so_though_the_question_finds_it_closed(served: FakeRobot) -> None:
    @contextlib.contextmanager
    def slowly() -> Generator[Connection]:
        address = f"ws{os.environ['HEXODUS_ADDRESS'][4:]}/api/v1/sensors/gas"
        with connect(
            address, additional_headers={"Authorization": f"Bearer {KEY}"}, open_timeout=HANG, ping_interval=None
        ) as connection:
            time.sleep(0.2)
            yield connection

    served.full = True
    with pytest.raises(Refused) as no:
        Sensor("gas", slowly, served.now).read("gas")
    assert no.value.code == "busy"


def test_a_sensor_without_a_class(robot: Robot) -> None:
    item = robot.sensor("gas").read("gas")
    assert np.frombuffer(item.data, np.float32).tolist() == [0.25, 0.5]
    assert item.info["frame"] == "gas_link"
    stream = robot.sensor("gas").stream("gas")
    assert next(stream).number < next(stream).number


def test_the_fake_speaks_http_like_the_robot(served: FakeRobot) -> None:
    answer = httpx.get(os.environ["HEXODUS_ADDRESS"] + "/api/v1/robot", trust_env=False, timeout=HANG)
    assert answer.status_code == 401
