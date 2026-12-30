"""python -m rospider_os.sim, as a person uses it. Needs the compiled guard (tools/check cpp)."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from rospider_client import Refused
from rospider_client.robot import AssistantRobot
from rospider_os.sim import Simulation
from rospider_os.sim.__main__ import obey


def _start(*arguments: str, **env: str) -> subprocess.Popen[str]:
    """Started, and read up to "Ready."."""
    process = subprocess.Popen(
        [sys.executable, "-m", "rospider_os.sim", *arguments],
        env=os.environ | env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_DFL),  # these tests may run under nohup
    )
    _read_to(process, "Ready.")
    return process


def _read_to(process: subprocess.Popen[str], text: str) -> str:
    assert process.stdout
    said = ""
    while text not in said:
        line = process.stdout.readline()
        assert line, f"it ended: {said}"
        said += line
    return said


def test_it_tells_that_a_gait_is_broken(tmp_path: Path) -> None:
    gait, folder = tmp_path / "gait", tmp_path / "robot"
    gait.mkdir()
    (gait / "__init__.py").write_text("import nothing_like_this\nclass Body: pass\n")
    with _start("--no-physics", "--gait", str(gait), "--folder", str(folder)) as process:
        said = _read_to(process, "stays away")
        assert "The program motion ended by a mistake and is started again" in said
        assert "No module named 'nothing_like_this'" in said
        process.communicate("quit\n", timeout=30)
        assert process.returncode == 1


def test_closing_the_terminal_ends_it_in_order() -> None:
    with _start("--no-physics") as process:
        tasks = Path(f"/proc/{process.pid}/task").iterdir()
        child = " ".join((task / "children").read_text() for task in tasks).split()[0]
        env = Path(f"/proc/{child}/environ").read_text().split("\0")
        places = [Path(e.partition("=")[2]) for e in env if e.startswith(("ROSPIDER_RUN=", "ROSPIDER_VAR="))]
        assert len(places) == 2 and all(place.exists() for place in places)
        process.send_signal(signal.SIGHUP)
        assert process.wait(30) == 0
        assert not any(place.exists() for place in places)


def test_the_typed_buttons_stop_the_robot_and_clear_the_stop() -> None:
    with Simulation(physics=False) as robot:
        for typed, status in (("k1", "stopped"), ("k2", "watching")):
            assert obey(robot, typed)
            end = time.monotonic() + 8
            while robot.witness.state["status"] != status:
                assert time.monotonic() < end, typed
                time.sleep(0.02)


def test_the_assistants_key_opens_the_robot() -> None:
    with Simulation(physics=False) as robot, AssistantRobot(robot.address, robot.assistant_key) as assistant:
        assert assistant.state().status == "watching"
        with pytest.raises(Refused, match="may not do that"):
            assistant.control("no assistant takes it")


@pytest.mark.slow  # the first picture is asked for after 20 s, by the web program's check
def test_it_tells_that_it_cannot_draw() -> None:
    nowhere = {"MUJOCO_GL": "egl", "__EGL_VENDOR_LIBRARY_FILENAMES": "/nonexistent", "EGL_PLATFORM": "x11"}
    with _start(**nowhere) as process:
        assert "cannot draw on this computer" in _read_to(process, "MUJOCO_GL=osmesa")
        process.communicate("quit\n", timeout=30)
        assert process.returncode == 0
