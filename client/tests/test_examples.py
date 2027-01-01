"""Every example program runs, as a program of its own, against the simulated robot."""

import json
import math
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pytest

from patience import HANG, until
from script import Script
from simulated import SimulatedRobot

EXAMPLES = Path(__file__).parents[1] / "examples"


class Ran(NamedTuple):
    out: str
    folder: Path


Run = Callable[..., Ran]


def _runner(tmp_path: Path) -> Run:
    def start(name: str, *arguments: str, when: Callable[[], object] | None = None, then: object = None) -> Ran:
        """when, then: once the first is true, the second is done: a signal for the program, or something to call."""
        command = [sys.executable, "-W", "error", str(EXAMPLES / name), *arguments]
        program = subprocess.Popen(command, cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def watch() -> None:
            while when and not when() and program.poll() is None:
                time.sleep(0.02)
            time.sleep(0.2)
            if callable(then):
                then()
            elif isinstance(then, signal.Signals):
                program.send_signal(then)

        watcher = threading.Thread(target=watch)
        watcher.start()
        try:
            out, wrong = program.communicate(timeout=HANG)
        finally:
            program.kill()
            watcher.join()
        if then is not signal.SIGINT:
            assert program.returncode == 0, wrong
        return Ran(out, tmp_path)

    return start


@pytest.fixture
def run(real: SimulatedRobot, tmp_path: Path) -> Run:
    return _runner(tmp_path)


def test_every_example_is_tested_here() -> None:
    text = Path(__file__).read_text(encoding="utf-8")
    assert [p.name for p in EXAMPLES.glob("*.py") if f'"{p.name}"' not in text] == []


def test_first_ten_lines(run: Run, real: SimulatedRobot) -> None:
    before = real.moved
    ran = run("first_ten_lines.py")
    assert (ran.folder / "view.jpg").read_bytes()[:2] == b"\xff\xd8"
    assert math.dist(before[:2], real.moved[:2]) == pytest.approx(0.5, abs=0.06)
    assert real.state["posture"] == "lying"


def test_keep_distance(run: Run, real: SimulatedRobot) -> None:
    ran = run("keep_distance.py", when=lambda: real.walks, then=real.press_stop)
    assert ran.out == "stopped: page_stop by Desktop\n"


def test_keep_distance_with_a_silent_lidar(run: Run, real: SimulatedRobot) -> None:
    ran = run("keep_distance.py", when=lambda: real.walks, then=lambda: real.sensors.held.add("scan"))
    assert ran.out == "lidar silent\n"
    assert real.status == "watching"


def test_notebook(run: Run) -> None:
    assert run("notebook.py").out.startswith("Moved(commanded=(0.1")


@pytest.mark.slow
def test_stream_limb(run: Run, real: SimulatedRobot) -> None:
    run("stream_limb.py")
    assert real.q("limb_yaw") == pytest.approx(0.4 * np.sin(10), abs=0.03)
    targets = [wish["joints"]["limb_yaw"] for wish in real.wishes]
    assert len(set(targets)) > 200
    assert max(targets) == pytest.approx(0.4, abs=0.01)


def test_walk_and_point(run: Run, real: SimulatedRobot) -> None:
    before = real.moved
    run("walk_and_point.py")
    assert math.dist(before[:2], real.moved[:2]) == pytest.approx(0.25, abs=0.05)
    assert real.q("limb_yaw") == pytest.approx(0.3, abs=0.001)
    assert real.wishes[-1]["pose"]["pitch"] == 0.1


@pytest.mark.slow
def test_record_synchronized(run: Run, real: SimulatedRobot) -> None:
    with np.load(run("record_synchronized.py").folder / "run.npz") as stored:
        assert stored["joints"].shape == (300, len(real.names), 2)
        assert len(stored["imu"]) > 300 and stored["imu"].shape[1] == 4
        assert stored["color"].shape == (400, 640, 3)
        assert 0 <= float(stored["color_taken"]) - stored["imu"][-1, 0] < 1


def test_record_pictures(run: Run) -> None:
    folder = run("record_pictures.py").folder / "recording"
    assert len(list(folder.glob("*.jpg"))) == 50
    depth = np.frombuffer((folder / "000049.depth").read_bytes(), "<u2").reshape(400, 640)
    assert depth[0, 0] == 0
    assert depth[200, 320] == 1234
    about = json.loads((folder / "recording.json").read_text())
    assert about["format"] == 1
    assert 0 < about["rate"] <= 60
    assert set(about["lens"]) == {"fx", "fy", "cx", "cy", "distortion"}


def test_color_and_depth(run: Run) -> None:
    assert "camera_color: 0.000 0.000 1.234 m, color [" in run("color_and_depth.py").out


@pytest.mark.skipif(shutil.which("cc") is None, reason="needs a C compiler")
def test_own_gpu_code(run: Run, tmp_path: Path) -> None:
    """With C in place of CUDA: the way of the picture into the library is the same."""
    source, library = tmp_path / "mine.c", tmp_path / "libmine.so"
    source.write_text(
        "int extract(const unsigned char* gray, int width, int height) { return width * height + gray[600]; }\n",
        encoding="ascii",
    )
    subprocess.run(["cc", "-shared", "-fPIC", "-o", library, source], check=True)
    ran = run("own_gpu_code.py", str(library), then=signal.SIGINT, when=lambda: time.sleep(1.5) or True)
    assert ran.out.splitlines()[0].endswith(f": {640 * 400 + 200}")


def test_tell_when_stopped(real: SimulatedRobot) -> None:
    program = subprocess.Popen(
        [sys.executable, str(EXAMPLES / "tell_when_stopped.py")], stdout=subprocess.PIPE, text=True
    )
    assert program.stdout
    assert program.stdout.readline().startswith("watching ")
    real.press_stop()
    assert program.stdout.readline().endswith("stopped page_stop Desktop\n")
    program.send_signal(signal.SIGINT)
    assert program.wait(HANG) == 0
    program.stdout.close()


def test_new_sensor(run: Run) -> None:
    out = run("new_sensor.py").out
    assert "'count': 360" in out
    assert "[nan nan nan " in out  # it begins behind the robot


def test_any_robot(run: Run, real: SimulatedRobot) -> None:
    run("any_robot.py")
    direct = [joint for joint in real.sim.robot.joint if joint.direct]
    assert direct
    centers = {name: target for wish in real.wishes for name, target in wish["joints"].items()}  # the last of each
    assert all(centers[j.name] == pytest.approx(sum(j.limits) / 2, abs=0.01) for j in direct)


def test_any_robot_on_the_made_up_one() -> None:
    with SimulatedRobot(EXAMPLES.parents[1] / "tests/robots/small/robot.toml") as small:
        command = [sys.executable, str(EXAMPLES / "any_robot.py")]
        done = subprocess.run(command, env=small.sim.env, capture_output=True, text=True, check=True)
    assert "nothing" in done.stdout


@pytest.mark.parametrize(
    ("happens", "says"),
    [
        ("stop", "a person must clear this: page_stop\n"),
        ("take over", "control ended: taken_over Desktop\n"),
        ("hot", "not now: locked_hot\n"),
    ],
)
def test_react_to_errors(run: Run, real: SimulatedRobot, happens: str, says: str) -> None:
    if happens == "hot":
        real.lie_down()
        real.sim.hardware.fault("servo-hot", "lf_upper")
        until(lambda: "servo_hot" in {warning["code"] for warning in real.state["warnings"]})
        try:
            assert run("react_to_errors.py").out == says
        finally:
            real.sim.hardware.clear("servo-hot", "lf_upper")
            until(lambda: not real.state["warnings"])
    else:
        action = {"stop": real.press_stop, "take over": real.take_over}[happens]
        ran = run("react_to_errors.py", when=lambda: real.walks, then=action)
        assert ran.out == says


def test_react_to_a_lost_connection(script: Script, tmp_path: Path) -> None:
    ran = _runner(tmp_path)(
        "react_to_errors.py", when=lambda: script.commands("wish"), then=lambda: script.call(script.hang_up)
    )
    assert ran.out == "no connection\n"


@pytest.mark.slow
def test_log_actions(run: Run, real: SimulatedRobot) -> None:
    with np.load(run("log_actions.py").folder / "actions.npz") as stored:
        assert stored["measured"].shape == (100, len(real.names))
        assert stored["accepted"][:, 1] == pytest.approx(0.15)


def test_own_gait() -> None:
    """It keeps every rule of the test for gaits: limits, endings, limb and gripper. The steps are for the reader."""
    command = [sys.executable, str(EXAMPLES / "own_gait.py"), "rospider"]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    assert "the robot does not walk" in done.stderr.splitlines()[-1]
