"""A program that hangs is started again: its loop feeds the watchdog of systemd, and what the robot does meanwhile."""

import os
import signal
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from tests.motion.test_program import Guard, folders, listener
from tests.system.driving import Live, until, watched
from tests.system.units import UNITS, Computer, computer, read_unit

from hexodus_robot import paths, settings
from hexodus_robot.sim import Simulation
from patience import HANG

__all__ = ["computer", "folders", "listener"]  # the fixtures

FED = [unit.name for unit in sorted(UNITS.glob("*.service")) if "WatchdogSec" in read_unit(unit)]
HANGING = """
import pathlib, time
from hexodus_robot.motion import legged

class Body(legged.Body):
    def plan(self, now, wish, end_by):
        for name in ("hangs", "still hangs"):
            pathlib.Path(__file__).with_name(name).touch()
            time.sleep(2.5)  # longer than it may be silent
        time.sleep(1e6)
"""


def _built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


@pytest.mark.parametrize("unit", FED)
def test_every_unit_with_a_watchdog_starts_a_program_that_feeds_it(computer: Computer, unit: str) -> None:
    """Alone: a program that waits for another one lives, too."""
    computer.set_up()
    computer.board()
    computer.once("hexodus-settings.service")
    computer.start(unit)
    begun = computer.fed
    until(lambda: computer.fed >= begun + 3)


@pytest.fixture
def systemd(tmp_path: Path) -> Iterator[socket.socket]:
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as told:
        told.bind(str(tmp_path / "notify"))
        told.settimeout(HANG)
        yield told


def test_a_gait_that_hangs_is_heard_no_more(folders: Path, listener: socket.socket, systemd: socket.socket) -> None:
    gait = folders / "ETC/gaits/own"
    gait.mkdir(parents=True)
    (gait / "__init__.py").write_text(HANGING)
    (folders / "ETC/robot.toml").write_text(
        'format = 1\nrobot = "rospider"\nboard = "laptop"\npower = "lipo-3s"\n[motion]\nprogram = "own"\n'
    )
    assert not settings.join_and_store().refused
    command = [sys.executable, "-m", "hexodus_robot.motion"]
    with subprocess.Popen(command, env=os.environ | {"NOTIFY_SOCKET": str(folders / "notify")}) as process:
        try:
            assert systemd.recv(100) == b"READY=1"
            guard = Guard(listener)
            guard.hello()
            for _ in range(3):  # nothing to do, and it lives
                assert systemd.recv(100) == b"WATCHDOG=1"
            guard.ask()
            until((gait / "hangs").exists)
            systemd.setblocking(False)
            while True:  # what it said before
                try:
                    systemd.recv(100)
                except BlockingIOError:
                    break
            until((gait / "still hangs").exists)
            with pytest.raises(BlockingIOError):
                systemd.recv(100)
            guard.close()
        finally:
            process.kill()


@pytest.mark.slow
@pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")
@pytest.mark.parametrize("walks", [False, True])
def test_the_robot_stays_as_it_is_while_a_hanging_walking_program_is_started_again(walks: bool) -> None:
    with Simulation(physics=False) as robot, watched(robot) as joints, Live(robot) as page:
        page.stand_up()
        if walks:
            page.walk()
        motion = robot.programs["motion"]
        pid, starts = motion.pid, motion.starts
        assert pid
        os.kill(pid, signal.SIGSTOP)
        if walks:
            page.becomes(status="stopped")
            assert robot.witness.state["last_stop"]["reason"] == "walking_silent"
            page.wish = {}
        joints.rest(joints.round())
        joints.stay(1)
        robot.kill("motion")  # what the watchdog of systemd does
        until(lambda: motion.starts > starts)
        joints.stay(2)  # it comes back, and nothing moves by itself
        until(lambda: "motion_missing" not in {w["code"] for w in robot.witness.state.get("warnings", [])})
        assert robot.witness.state["status"] == ("stopped" if walks else "ready")
        assert robot.witness.state["force"] == "holding"
        if walks:
            page.get_ready()
        page.walk()
        assert robot.witness.state["status"] == "moving"
