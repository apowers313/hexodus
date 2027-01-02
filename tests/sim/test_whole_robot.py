"""The real guard, web program and Python client on the simulated robot. Needs the compiled guard (tools/check cpp)."""

import contextlib
import subprocess
import sys
from collections.abc import Callable
from math import radians
from pathlib import Path

import pytest
from tests.robots.block import block_in_hand, hand_over, let_go

from hexodus import Control, ControlLost, Refused, Robot, Stopped
from hexodus_robot import paths
from hexodus_robot.sim import Simulation
from hexodus_robot.sim.world import World
from patience import HANG, pause, until


def _world(robot: Simulation) -> World:
    assert isinstance(robot.hardware.body, World)
    return robot.hardware.body


def _happened(robot: Simulation, what: str, reason: str | None = None) -> bool:
    return any(e["what"] == what and reason in (None, e.get("reason"), e.get("warning")) for e in robot.witness.events)


@pytest.mark.slow
def test_it_stands_up_and_ends_in_order() -> None:
    with Simulation() as robot, Robot(robot.address, robot.key) as client:
        assert robot.witness.state["tilt"] == pytest.approx([0, 0], abs=0.01)  # the delivered calibration is right
        world = _world(robot)
        with client.control("test") as control:
            control.arm()
            control.stand()
            with robot.hardware.lock:
                place, roll, pitch, _ = world.place()
            assert place[2] == pytest.approx(0.092, abs=0.006)
            assert max(abs(roll), abs(pitch)) < 0.02
            robot.witness.events.clear()
            robot.kill("guard")
            until(lambda: _happened(robot, "offsets"))
            until(lambda: robot.witness.state["force"] == "holding")  # it stands through the restart
        robot.close(orderly=True)
        assert not world.servos.on.any()


def test_another_robot_stands_up() -> None:
    with Simulation("small") as robot, Robot(robot.address, robot.key) as client, client.control("test") as control:
        control.arm()
        control.stand()
        assert robot.witness.state["posture"] == "standing"
        control.lie_down()
        assert robot.witness.state["force"] == "limp"


@pytest.mark.slow
@pytest.mark.parametrize(
    ("fault", "joint", "what", "reason"),
    [
        ("servo-silent", "lf_hip", "stopped", "joint_silent"),
        ("servo-hot", "lf_hip", "lay_down", "hot"),
        ("board-reset", "", "stopped", None),  # joint_silent or board_silent: whichever is noticed first
        ("board-silent", "", "warning", "board_silent"),
        ("port-gone", "", "warning", "board_silent"),
        ("supply-off", "", "warning", "supply_off"),
        ("battery-low", "", "lay_down", "battery"),
        ("tilt-silent", "", "warning", "no_tilt"),
        ("tilted", "", "stopped", "tilted"),
    ],
)
def test_the_guard_answers_a_fault(fault: str, joint: str, what: str, reason: str | None) -> None:
    with Simulation() as robot, Robot(robot.address, robot.key) as client:
        try:
            with client.control("test") as control:
                control.arm()
                control.stand()
                robot.hardware.fault(fault, joint)
                until(lambda: _happened(robot, what, reason))
        except (ControlLost, Stopped):
            pass  # giving back what the guard has taken
        robot.hardware.clear(fault, joint)
        pause(robot.witness, 2)
        assert robot.witness.state["status"] != "not_known"


@pytest.mark.slow
def test_a_robot_that_nobody_calibrated_does_the_same(tmp_path: Path) -> None:
    (tmp_path / "var/web").mkdir(parents=True)
    (tmp_path / "var/web/calibration.toml").write_text("format = 1\n")  # else the simulator delivers one
    with Simulation(folder=tmp_path) as robot, Robot(robot.address, robot.key) as client:
        with client.control("test") as control:
            control.arm()
            control.stand()
            control.walk(forward=0.05, seconds=3)
            control.lie_down()
        assert not _happened(robot, "warning") and not _happened(robot, "stopped")


@pytest.mark.parametrize("joint", ["limb_elbow", "limb_wrist"])
def test_an_arm_joint_that_was_pushed_beyond_what_its_servo_allows(joint: str) -> None:
    """On 2026-12-31 the servo of a real elbow ran back by itself, and the guard went on waiting at the old place."""
    with Simulation(physics=False) as robot, Robot(robot.address, robot.key) as client:
        servos = robot.hardware.body.servos
        i = servos.names.index(joint)
        robot.hardware.fault("supply-off")  # so that the guard forgets what it has read, as when the battery is changed
        until(lambda: robot.witness.state["supply"] == "off")
        with robot.hardware.lock:
            servos.angle[i] = radians(-119)
        robot.witness.events.clear()
        robot.hardware.clear("supply-off")
        until(lambda: robot.witness.state["supply"] == "on")
        with client.control("test") as control:
            control.arm()
            pause(robot.witness, 5)
            state = robot.witness.state
        assert state["status"] == "ready"
        assert state["commanded"][i] == pytest.approx(state["measured"][i], abs=0.02)
        assert state["commanded"][i] == pytest.approx(servos.angle_of(i, servos.stored_limits[i][0]), abs=0.002)
        assert not _happened(robot, "warning") and not _happened(robot, "stopped")


@pytest.mark.slow
def test_a_blocked_joint_and_an_exchanged_servo() -> None:
    with Simulation() as robot, Robot(robot.address, robot.key) as client, client.control("test") as control:
        control.arm()
        control.stand()
        robot.hardware.fault("joint-blocked", "lf_upper")
        with pytest.raises(Stopped, match="joint_blocked"):
            control.lie_down()
        robot.hardware.clear("joint-blocked", "lf_upper")
        robot.hardware.fault("servo-exchanged", "gripper")
        robot.kill("guard")
        until(lambda: _happened(robot, "warning", "servo_exchanged"))


@pytest.mark.slow
def test_a_bad_cable_does_not_stop_it() -> None:
    with Simulation() as robot, Robot(robot.address, robot.key) as client, client.control("test") as control:
        control.arm()
        control.stand()
        for fault in ("packets-damaged", "packets-lost", "battery-dip"):
            robot.hardware.fault(fault)
        pause(robot.witness, 5)
        state = robot.witness.state
        assert state["status"] == "ready"
        assert state["counters"]["bad_checksums"] > 5
        for fault in ("packets-damaged", "packets-lost"):
            robot.hardware.clear(fault)
        control.lie_down()


def _drive(process: subprocess.Popen[str]) -> None:
    assert process.stdin and process.stdout
    said: dict[str, str] = {}
    for line in process.stdout:
        name, _, value = line.strip().removeprefix("export ").partition("=")
        said[name] = value
        if line.startswith("Ready."):
            break
    with Robot(said["HEXODUS_ADDRESS"], said["HEXODUS_KEY"]) as client:
        assert client.state().posture == "lying"
        process.stdin.write("fault nothing\nfly\nk1\nquit\n")
        process.stdin.flush()
    rest = process.stdout.read()
    assert "Fault packets-lost" in rest
    assert "There is no fault 'nothing'" in rest
    assert "Commands: k1" in rest


def test_the_command() -> None:
    command = [sys.executable, "-m", "hexodus_robot.sim", "--no-physics", "--fault", "packets-lost@0"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        try:
            _drive(process)
            assert process.wait(HANG) == 0
        finally:
            process.kill()


def test_the_command_refuses_mistakes() -> None:
    for arguments, text in (
        (["--fault", "nothing"], "there is no fault 'nothing'"),
        (["--no-physics", "--fault", "servo-hot:knee"], "'knee' is not a joint"),
        (["--gait", "/nowhere"], "is not a gait"),
        (["--robot", "/nowhere/robot.toml"], "/nowhere/robot.toml"),
    ):
        done = subprocess.run([sys.executable, "-m", "hexodus_robot.sim", *arguments], capture_output=True, text=True)
        assert done.returncode != 0
        assert text in done.stderr
        assert "Traceback" not in done.stderr


@pytest.mark.slow
def test_it_walks_and_stops_without_its_walking_program(tmp_path: Path) -> None:
    """With an own gait, which is a copy of ours."""
    (tmp_path / "__init__.py").write_bytes((paths.PACKAGE / "motion/legged.py").read_bytes())
    with Simulation(gait=tmp_path) as robot, Robot(robot.address, robot.key) as client:
        assert robot.joined.owner.motion.program == "own"
        with contextlib.suppress(ControlLost, Stopped), client.control("test") as control:
            control.arm()
            control.stand()
            control.walk(forward=0.05, seconds=4)
            place, _, _, heading = _world(robot).place()
            assert 0.12 < place[0] < 0.22  # 0.2 m were asked for; feet and servos give way a little
            assert abs(place[1]) < 0.03
            assert abs(heading) < 0.1
            robot.programs["motion"].end(0)  # for good
            with pytest.raises((ControlLost, Stopped, Refused)):
                control.walk(forward=0.05, seconds=3)
        assert _world(robot).place()[0][2] > 0.07  # it stands


def _slowly(control: Control) -> None:
    control.move_joints({"gripper": -0.5}, seconds=3)


def _at_once(control: Control) -> None:
    assert control.gripper(0.0)


@pytest.mark.slow
@pytest.mark.parametrize(
    "close",
    [
        _slowly,
        _at_once,
    ],
)
def test_it_carries_a_block(close: Callable[[Control], None]) -> None:
    with Simulation() as robot, Robot(robot.address, robot.key) as client, client.control("test") as control:
        world = _world(robot)
        control.arm()
        control.stand()
        control.move_joints({"limb_shoulder": 0.4, "limb_elbow": -0.4, "limb_wrist": 0.0, "gripper": 0.6}, seconds=2)
        pause(robot.witness, 0.5)
        with robot.hardware.lock:  # a person holds a block between the jaws
            block = world.data.joint("block")
            hand_over(world)
        close(control)
        assert robot.witness.state["gripped"]
        with robot.hardware.lock:
            let_go(world)
            at_first = block_in_hand(world)
        control.walk(seconds=5)  # stands
        control.walk(forward=0.05, seconds=10)
        assert not _happened(robot, "stopped")
        assert robot.witness.state["gripped"]
        assert float(abs(block_in_hand(world) - at_first).max()) < 0.02  # as long as the fingers are
        jaws = [joint.name for joint in robot.robot.joint].index("gripper")
        held = robot.witness.state["commanded"][jaws]
        with robot.hardware.lock:  # a person takes it out
            block.qpos[:3] = [1.0, 1.0, 0.05]
            block.qvel[:] = 0
        until(lambda: not robot.witness.state["gripped"])
        control.pose(height=0.10)  # says nothing about the gripper
        control.walk(forward=0.05, seconds=2)
        assert robot.witness.state["commanded"][jaws] == pytest.approx(held, abs=1e-3)
        assert not control.gripper(0.0)
        assert robot.witness.state["commanded"][jaws] == pytest.approx(-0.5, abs=1e-3)
