"""Every example program runs, as a program of its own, against the fake robot."""

import json
import os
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

from fake_robot import KEY, FakeRobot
from patience import HANG

EXAMPLES = Path(__file__).parents[1] / "examples"


class Ran(NamedTuple):
    out: str
    folder: Path


Run = Callable[..., Ran]


@pytest.fixture
def run(served: FakeRobot, tmp_path: Path) -> Run:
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


def test_every_example_is_tested_here() -> None:
    text = Path(__file__).read_text(encoding="utf-8")
    assert [p.name for p in EXAMPLES.glob("*.py") if f'"{p.name}"' not in text] == []


def test_first_ten_lines(run: Run, served: FakeRobot) -> None:
    ran = run("first_ten_lines.py")
    assert (ran.folder / "view.jpg").read_bytes()[:2] == b"\xff\xd8"
    assert served.moved[0] == pytest.approx(0.5, abs=0.05)
    assert served.posture == "lying"


def test_keep_distance(run: Run, served: FakeRobot) -> None:
    ran = run("keep_distance.py", when=lambda: served.moved[0] > 0.05, then=served.press_stop)
    assert ran.out == "stopped: stop_button by Laptop\n"


def test_keep_distance_with_a_silent_lidar(run: Run, served: FakeRobot) -> None:
    ran = run("keep_distance.py", when=lambda: served.moved[0] > 0.05, then=lambda: served.held.add("scan"))
    assert ran.out == "lidar silent\n"
    assert served.status == "watching"


def test_notebook(run: Run) -> None:
    assert run("notebook.py").out.startswith("Moved(commanded=(0.1")


@pytest.mark.slow
def test_stream_limb(run: Run, served: FakeRobot) -> None:
    run("stream_limb.py")
    assert served.q["limb_yaw"] == pytest.approx(0.4 * np.sin(10), abs=0.03)
    targets = [w["joints"]["limb_yaw"] for w in served.commands("wish") if "joints" in w]
    assert len(targets) > 250
    assert max(targets) == pytest.approx(0.4, abs=0.01)


def test_walk_and_point(run: Run, served: FakeRobot) -> None:
    run("walk_and_point.py")
    assert served.moved[0] == pytest.approx(0.25, abs=0.04)
    assert served.q["limb_yaw"] == pytest.approx(0.3)
    assert served.pose == {"pitch": 0.1}


@pytest.mark.slow
def test_record_synchronized(run: Run, served: FakeRobot) -> None:
    with np.load(run("record_synchronized.py").folder / "run.npz") as stored:
        assert stored["joints"].shape == (300, len(served.names), 2)
        assert stored["imu"].shape == (600, 4)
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
    assert "camera_color: 0.000 0.000 1.234 m, color [1" in run("color_and_depth.py").out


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


def test_tell_when_stopped(served: FakeRobot) -> None:
    program = subprocess.Popen(
        [sys.executable, str(EXAMPLES / "tell_when_stopped.py")], stdout=subprocess.PIPE, text=True
    )
    assert program.stdout
    assert program.stdout.readline() == "watching robot-7f3a\n"
    served.press_stop()
    assert program.stdout.readline().endswith("stopped stop_button Laptop\n")
    program.send_signal(signal.SIGINT)
    assert program.wait(HANG) == 0
    program.stdout.close()


def test_new_sensor(run: Run) -> None:
    out = run("new_sensor.py").out
    assert "'count': 360" in out
    assert "[2. 2. 2. " in out


def test_any_robot(run: Run, served: FakeRobot) -> None:
    run("any_robot.py")
    direct = [j for j in served.joint.values() if j.direct]
    assert direct
    assert all(served.q[j.name] == pytest.approx(sum(j.limits) / 2) for j in direct)


def test_any_robot_on_the_made_up_one(tmp_path: Path) -> None:
    with FakeRobot("small").serve() as address:
        environment = {**os.environ, "ROSPIDER_ADDRESS": address, "ROSPIDER_KEY": KEY}
        done = subprocess.run(
            [sys.executable, str(EXAMPLES / "any_robot.py")],
            env=environment,
            capture_output=True,
            text=True,
            check=True,
        )
    assert "nothing" in done.stdout


@pytest.mark.parametrize(
    ("happens", "says"),
    [
        ("stop", "a person must clear this: stop_button\n"),
        ("take over", "control ended: taken_over Desktop\n"),
        ("hang up", "no connection\n"),
        ("hot", "not now: locked_hot\n"),
    ],
)
def test_react_to_errors(run: Run, served: FakeRobot, happens: str, says: str) -> None:
    def moving() -> bool:
        return served.moved[0] > 0.02

    actions = {"stop": served.press_stop, "take over": served.take_over, "hang up": lambda: served.call(served.hang_up)}
    if happens == "hot":
        served.refuse["wish"] = {"error": "locked_hot", "part": "limb_yaw"}
        assert run("react_to_errors.py").out == says
    else:
        assert run("react_to_errors.py", when=moving, then=actions[happens]).out == says


@pytest.mark.slow
def test_log_actions(run: Run, served: FakeRobot) -> None:
    with np.load(run("log_actions.py").folder / "actions.npz") as stored:
        assert stored["measured"].shape == (100, len(served.names))
        assert stored["accepted"][:, 1] == pytest.approx(served.max_speed)


def test_own_gait() -> None:
    """It keeps every rule of the test for gaits: limits, endings, limb and gripper. The steps are for the reader."""
    command = [sys.executable, str(EXAMPLES / "own_gait.py"), "rospider"]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    assert "the robot does not walk" in done.stderr.splitlines()[-1]
