"""python -m hexodus_robot.sim, as a person uses it. Needs the compiled guard (tools/check cpp)."""

import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from hexodus import Refused, Robot
from hexodus.robot import AssistantRobot
from hexodus_robot.sim import Simulation
from hexodus_robot.sim.__main__ import obey
from patience import HANG, until


def _start(*arguments: str, **env: str) -> subprocess.Popen[str]:
    """Started, and read up to "Ready."."""
    process = subprocess.Popen(
        [sys.executable, "-m", "hexodus_robot.sim", *arguments],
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


def _env(process: subprocess.Popen[str]) -> dict[str, str]:
    """What it gives its programs."""
    tasks = Path(f"/proc/{process.pid}/task").iterdir()
    child = " ".join((task / "children").read_text() for task in tasks).split()[0]
    return dict(line.split("=", 1) for line in Path(f"/proc/{child}/environ").read_text().split("\0") if "=" in line)


def test_it_tells_that_a_gait_is_broken(tmp_path: Path) -> None:
    gait, folder = tmp_path / "gait", tmp_path / "robot"
    gait.mkdir()
    (gait / "__init__.py").write_text("import nothing_like_this\nclass Body: pass\n")
    with _start("--no-physics", "--gait", str(gait), "--folder", str(folder)) as process:
        said = _read_to(process, "stays away")
        assert "The program motion ended by a mistake and is started again" in said
        assert "No module named 'nothing_like_this'" in said
        process.communicate("quit\n", timeout=HANG)
        assert process.returncode == 1


def test_closing_the_terminal_ends_it_in_order() -> None:
    with _start("--no-physics") as process:
        env = _env(process)
        places = [Path(env["HEXODUS_RUN"]), Path(env["HEXODUS_VAR"])]
        assert all(place.exists() for place in places)
        process.send_signal(signal.SIGHUP)
        assert process.wait(HANG) == 0
        assert not any(place.exists() for place in places)


def test_shutting_the_robot_down_ends_the_simulator_in_order() -> None:
    with _start("--no-physics") as process:
        env = _env(process)
        with Robot(env["HEXODUS_ADDRESS"], env["HEXODUS_KEY"]) as robot:
            robot.shut_down()
        assert "was shut down" in process.communicate(timeout=HANG)[0]
        assert process.returncode == 0


def test_the_typed_button_stops_the_robot() -> None:
    with Simulation(physics=False) as robot:
        assert obey(robot, "k1")
        until(lambda: robot.witness.state["status"] == "stopped")


def test_the_assistants_key_opens_the_robot() -> None:
    with Simulation(physics=False) as robot, AssistantRobot(robot.address, robot.assistant_key) as assistant:
        assert assistant.state().status == "watching"
        with pytest.raises(Refused, match="Not allowed for this client"):
            assistant.control("no assistant takes it")


@pytest.mark.slow  # the first picture is asked for after 20 s, by the web program's check
def test_it_tells_that_it_cannot_draw() -> None:
    nowhere = {"MUJOCO_GL": "egl", "__EGL_VENDOR_LIBRARY_FILENAMES": "/nonexistent", "EGL_PLATFORM": "x11"}
    with _start(**nowhere) as process:
        assert "cannot draw on this computer" in _read_to(process, "MUJOCO_GL=osmesa")
        process.communicate("quit\n", timeout=HANG)
        assert process.returncode == 0
