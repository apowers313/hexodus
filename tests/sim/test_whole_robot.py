"""The real guard, web program and Python client on the simulated robot. Needs the compiled guard (tools/check cpp)."""

import subprocess
import sys
import time
from collections.abc import Callable

import pytest

from rospider_client import ControlLost, Robot, Stopped
from rospider_os.sim import Simulation
from rospider_os.sim.world import World


def _until(true: Callable[[], object], seconds: float) -> None:
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it did not happen"
        time.sleep(0.02)


def _happened(robot: Simulation, what: str, reason: str | None = None) -> bool:
    return any(e["what"] == what and reason in (None, e.get("reason"), e.get("warning")) for e in robot.witness.events)


@pytest.mark.slow
def test_it_stands_up_and_ends_in_order() -> None:
    with Simulation() as robot, Robot(robot.address, robot.key) as client:
        assert robot.witness.state["tilt"] == pytest.approx([0, 0], abs=0.01)  # the delivered calibration is right
        world = robot.hardware.body
        assert isinstance(world, World)
        with client.control("test") as control:
            control.arm()
            control.stand()
            with robot.hardware.lock:
                place, roll, pitch, _ = world.place()
            assert place[2] == pytest.approx(0.092, abs=0.006)
            assert max(abs(roll), abs(pitch)) < 0.02
            robot.witness.events.clear()
            robot.kill("guard")
            _until(lambda: _happened(robot, "offsets"), 5)
        assert robot.witness.state["force"] == "holding"  # it stands through the restart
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
        ("board-reset", "", "stopped", "joint_silent"),
        ("board-silent", "", "warning", "board_silent"),
        ("port-gone", "", "warning", "board_silent"),
        ("supply-off", "", "warning", "supply_off"),
        ("battery-low", "", "lay_down", "battery"),
        ("tilt-silent", "", "warning", "no_tilt"),
        ("tilted", "", "stopped", "tilted"),
    ],
)
def test_the_guard_answers_a_fault(fault: str, joint: str, what: str, reason: str) -> None:
    with Simulation() as robot, Robot(robot.address, robot.key) as client:
        try:
            with client.control("test") as control:
                control.arm()
                control.stand()
                robot.hardware.fault(fault, joint)
                _until(lambda: _happened(robot, what, reason), 40)
        except (ControlLost, Stopped):
            pass  # giving back what the guard has taken
        robot.hardware.clear(fault, joint)
        time.sleep(2)
        assert robot.witness.state["status"] != "not_known"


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
        _until(lambda: _happened(robot, "warning", "not_calibrated"), 5)


@pytest.mark.slow
def test_a_bad_cable_does_not_stop_it() -> None:
    with Simulation() as robot, Robot(robot.address, robot.key) as client, client.control("test") as control:
        control.arm()
        control.stand()
        for fault in ("packets-damaged", "packets-lost", "battery-dip"):
            robot.hardware.fault(fault)
        time.sleep(5)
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
    with Robot(said["ROSPIDER_ADDRESS"], said["ROSPIDER_KEY"]) as client:
        assert client.state().posture == "lying"
        process.stdin.write("fault nothing\nfly\nk1\nquit\n")
        process.stdin.flush()
    rest = process.stdout.read()
    assert "Fault packets-lost" in rest
    assert "There is no fault 'nothing'" in rest
    assert "Commands: k1" in rest


def test_the_command() -> None:
    command = [sys.executable, "-m", "rospider_os.sim", "--no-physics", "--fault", "packets-lost@0"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        try:
            _drive(process)
            assert process.wait(30) == 0
        finally:
            process.kill()


def test_the_command_refuses_mistakes() -> None:
    for arguments, text in (
        (["--fault", "nothing"], "there is no fault 'nothing'"),
        (["--no-physics", "--fault", "servo-hot:knee"], "'knee' is not a joint"),
        (["--gait", "/nowhere"], "is not a gait"),
        (["--robot", "/nowhere/robot.toml"], "/nowhere/robot.toml"),
    ):
        done = subprocess.run([sys.executable, "-m", "rospider_os.sim", *arguments], capture_output=True, text=True)
        assert done.returncode != 0
        assert text in done.stderr
        assert "Traceback" not in done.stderr
