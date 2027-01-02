"""The launch files: another robot, a laptop, another transport, and what is refused at the start."""

import contextlib
import ctypes
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from hexodus_msgs.msg import ControlState
from hexodus_msgs.srv import TakeControl
from sensor_msgs.msg import JointState, LaserScan
from std_srvs.srv import Trigger
from tf2_msgs.msg import TFMessage

from conftest import HANG, SMALL, Launched, Program, make_run_folder, simulated, wait_until
from hexodus.wire import clock
from rospider_os.paths import TREE
from simulated import SimulatedRobot

# Plays the part of ssh: `cat` on the robot, and -L for Unix sockets. Everything else it is asked is written down.
SSH = """#!{python}
import json, os, socket, sys, threading
run, words = {run!r}, sys.argv[1:]
with open({log!r}, "a") as log:
    print(json.dumps(words), file=log)
if words[-1].startswith("cat "):
    sys.stdout.write(open(words[-1].removeprefix("cat ").replace("/run/rospider", run)).read())
    sys.exit()

def copy(a, b):
    while data := a.recv(65536):
        b.sendall(data)
    b.shutdown(socket.SHUT_WR)

def serve(here, there):
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(here)
    listener.listen()
    while True:
        near = listener.accept()[0]
        far = socket.socket(socket.AF_UNIX)
        far.connect(there)
        for pair in ((near, far), (far, near)):
            threading.Thread(target=copy, args=pair, daemon=True).start()

for i, word in enumerate(words):
    if word == "-L":
        here, there = words[i + 1].split(":")
        threading.Thread(target=serve, args=(here, there.replace("/run/rospider", run)), daemon=True).start()
threading.Event().wait()
"""


def test_from_a_laptop_with_a_prefix(
    robot: SimulatedRobot, program: Program, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "ssh.log"
    (tmp_path / "ssh").write_text(SSH.format(python=sys.executable, run=str(robot.sim.run), log=str(log)))
    (tmp_path / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("HEXODUS_RUN", str(tmp_path / "nothing"))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    launched = Launched(tmp_path / "log", "laptop.launch.py", "robot:=robot-7f3a.local", "prefix:=one")
    try:
        states = program.listen("one/control_state", ControlState, kept=True)
        scans, joints = program.listen("one/scan", LaserScan), program.listen("one/joint_states", JointState)
        transforms = program.listen("/tf", TFMessage)
        wait_until(lambda: scans and joints and states and states[-1].status != "not_known")
        assert scans[-1].header.frame_id == "one/lidar_link"
        wait_until(lambda: any("limb_yaw" in m.name for m in joints))  # joints keep their names
        wait_until(lambda: any(t.child_frame_id == "one/limb_yaw_link" for m in transforms for t in m.transforms))
        assert all(t.header.frame_id.startswith("one/") for m in transforms for t in m.transforms)
        assert program.call(TakeControl, "one/take_control").ok
    finally:
        code = launched.close()
        print(launched.log)
    assert code == 0
    words = [json.loads(line) for line in log.read_text().splitlines()]
    assert all("BatchMode=yes" in line and "robot-7f3a.local" in line for line in words)
    assert not list(tmp_path.glob("rospider-*")), "the copied settings are gone"


def test_a_laptop_that_cannot_reach_the_robot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "ssh").write_text("#!/bin/sh\necho 'Permission denied (publickey).' >&2\nexit 255\n")
    (tmp_path / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    launched = Launched(tmp_path / "log", "laptop.launch.py", "robot:=robot")
    assert launched.process.wait(HANG) != 0
    assert "could not be read: Permission denied (publickey)." in launched.log


def test_a_robot_without_limb_and_sensors(program: Program, tmp_path: Path) -> None:
    with simulated(SMALL) as robot:
        launched = Launched(tmp_path / "log", "robot.launch.py", "prefix:=small")
        try:
            states = program.listen("small/control_state", ControlState, kept=True)
            joints = program.listen("small/joint_states", JointState)
            wait_until(lambda: states and states[-1].status != "not_known" and len(joints) > 10)
            assert set().union(*(m.name for m in joints)) == set(robot.names)
            assert program.call(TakeControl, "small/take_control").ok
            assert program.call(Trigger, "small/arm").success and program.call(Trigger, "small/stand").success
            wait_until(lambda: states[-1].posture == "standing")
            assert program.call(Trigger, "small/stop").success
            wait_until(lambda: states[-1].status == "stopped")
            names = {name for name, _ in program.node.get_topic_names_and_types() if name.startswith("/small")}
            assert not {n for n in names if "scan" in n or "camera" in n or "controller" in n}
        finally:
            launched.close()
            print(launched.log)


def test_sensors_without_the_guard(program: Program, tmp_path: Path) -> None:
    """The safety program may be the one that is missing; whoever looks at the pictures goes on."""
    with simulated() as robot:
        robot.sim.programs["guard"].end(HANG)
        launched = Launched(tmp_path / "log", "robot.launch.py")
        try:
            scans, states = program.listen("scan", LaserScan), program.listen("control_state", ControlState, kept=True)
            begun = time.time()
            wait_until(lambda: len(scans) > 5 and states)
            assert begun - 1 < scans[-1].header.stamp.sec < time.time() + 1 and states[-1].status == "not_known"
            assert program.call(Trigger, "stop").message.startswith("guard_silent: ")
        finally:
            assert launched.close() == 0
            print(launched.log)


def test_ros_switched_off(tmp_path: Path) -> None:
    make_run_folder(tmp_path, more="[ros]\nenabled = false\n")
    launched = Launched(tmp_path / "log", "robot.launch.py")
    assert launched.process.wait(HANG) == 0 and "switched off in the settings" in launched.log
    program = subprocess.run(["ros2", "run", "hexodus_bridge", "bridge"], capture_output=True, text=True, timeout=HANG)
    assert program.returncode == 0 and "switched off" in program.stdout


def test_another_version_is_refused(tmp_path: Path) -> None:
    path = make_run_folder(tmp_path) / "guard/ros.sock"
    path.parent.mkdir()
    hello = {"t": "hello", "v": 1, "now": clock.now(), "boot": clock.boot_id(), "round": 1, "round_seconds": 0.033}
    hello |= {"release": "9.9.9", "robot": "rospider", "client": 1, "joints": [], "offsets": []}
    with socket.create_server(str(path), family=socket.AF_UNIX) as door:
        launched = Launched(tmp_path / "log", "robot.launch.py")
        guard = door.accept()[0]
        with guard:
            guard.sendall(json.dumps(hello).encode() + b"\n")
            assert launched.process.wait(HANG) != 0, "systemd starts again only what has failed"
    assert "The robot runs version 9.9.9 and this bridge is version" in launched.log
    assert "Traceback" not in launched.log


def test_a_bridge_that_crashes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROS_DOMAIN_ID", "7")  # Fast DDS would go on offering its services to the tests that follow
    with simulated():
        launched = Launched(tmp_path / "log", "robot.launch.py")
        wait_until(lambda: "Connected to" in launched.log)
        launched.kill("bridge")
        assert launched.process.wait(HANG) != 0, "systemd starts again only what has failed"


def alive(pid: int) -> bool:
    try:
        with contextlib.suppress(ChildProcessError):
            os.waitpid(pid, os.WNOHANG)
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_nothing_outlives_the_launch(program: Program, tmp_path: Path) -> None:
    """A bridge without its launch would keep control for ever. SIGTERM ends `ros2 launch` without its programs."""
    ctypes.CDLL(None).prctl(36, 1)  # PR_SET_CHILD_SUBREAPER: orphans come to us, or they would stay as zombies
    with simulated() as robot:
        launched = Launched(tmp_path / "log", "robot.launch.py")
        wait_until(lambda: "Connected to" in launched.log)
        try:
            wait_until(lambda: program.call(TakeControl, "take_control").ok)
            programs = [int(pid) for pid in re.findall(r"started with pid \[(\d+)\]", launched.log)]
            assert len(programs) >= 2
        finally:
            launched.process.terminate()
            launched.process.wait(HANG)
        wait_until(lambda: robot.holder is None)
        wait_until(lambda: not any(map(alive, programs)))  # ROS may name a program for 20 s more


def test_a_door_that_stays_shut(tmp_path: Path) -> None:
    """SSH lets nobody through whom the robot does not let through: every connection ends at once."""
    path = make_run_folder(tmp_path) / "guard/ros.sock"
    path.parent.mkdir()
    door = socket.create_server(str(path), family=socket.AF_UNIX)

    def turn_away() -> None:
        with contextlib.suppress(OSError):
            while True:
                door.accept()[0].close()

    threading.Thread(target=turn_away, daemon=True).start()
    launched = Launched(tmp_path / "log", "robot.launch.py")
    try:
        wait_until(lambda: "It closed the connection." in launched.log and "groups rospider-ros" in launched.log)
    finally:
        assert launched.close() == 0
        door.close()


@pytest.mark.parametrize("transport, chosen", [("fastdds", "rmw_fastrtps_cpp"), ("zenoh", "rmw_zenoh_cpp")])
def test_programs_of_the_owner_use_the_same_transport(tmp_path: Path, transport: str, chosen: str) -> None:
    """deploy/bin/ros starts them, and the bridge, inside the release."""
    run = make_run_folder(tmp_path, more=f'[ros]\ntransport = "{transport}"\n')
    text = (TREE / "deploy/bin/ros").read_text(encoding="utf-8")
    for there in ("/opt/ros/lyrical/setup.sh", "/opt/rospider/ros/setup.sh"):
        assert there in text
        text = text.replace(there, "/dev/null")
    (tmp_path / "ros").write_text(text.replace("/run/rospider", str(run)), encoding="utf-8")

    def ask(**more: str) -> str:
        environment = {k: v for k, v in os.environ.items() if k != "RMW_IMPLEMENTATION"} | more
        command = ["sh", str(tmp_path / "ros"), "printenv", "RMW_IMPLEMENTATION"]
        return subprocess.run(command, env=environment, capture_output=True, text=True, check=True).stdout.strip()

    assert ask() == chosen
    assert ask(RMW_IMPLEMENTATION="other") == "other"


@pytest.mark.skipif("RMW_IMPLEMENTATION" in os.environ, reason="this is the run inside the test below")
def test_everything_over_zenoh() -> None:
    """The transport is chosen once for a process, so the tests run a second time in one of their own."""
    here = Path(__file__).parent
    environment = os.environ | {"RMW_IMPLEMENTATION": "rmw_zenoh_cpp"}
    tests = [str(here / "test_robot.py"), str(here / "test_launch.py")]
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", *tests], env=environment, capture_output=True, text=True
    )
    assert run.returncode == 0, run.stdout


def test_only_this_computer_is_listened_to(robot: SimulatedRobot, program: Program, tmp_path: Path) -> None:
    """Zenoh's router would by itself listen on every address."""
    if os.environ.get("RMW_IMPLEMENTATION") != "rmw_zenoh_cpp":
        pytest.skip("runs with Zenoh")
    launched = Launched(tmp_path / "log", "robot.launch.py")
    try:
        states = program.listen("control_state", ControlState, kept=True)
        wait_until(lambda: states)
        listening = [line.split()[1] for line in Path("/proc/net/tcp").read_text().splitlines() if " 0A " in line]
        assert "0100007F:1D17" in listening  # 127.0.0.1:7447
        assert not Path("/proc/net/tcp6").exists() or not [
            line for line in Path("/proc/net/tcp6").read_text().splitlines() if ":1D17 " in line and " 0A " in line
        ]
        launched.kill("rmw_zenohd")
        wait_until(lambda: launched.log.count("[rmw_zenohd-") > 2)
        # A program that starts later finds the bridge, once that has found the new router.
        late = [
            "ros2",
            "topic",
            "echo",
            "--once",
            "--no-daemon",
            "--qos-durability",
            "transient_local",
            "/control_state",
        ]
        wait_until(lambda: "status:" in subprocess.run(late, capture_output=True, text=True, timeout=HANG).stdout)
    finally:
        launched.close()
