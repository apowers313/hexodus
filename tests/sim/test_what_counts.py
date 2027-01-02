"""When a run on the simulated robot fails, when its failure does not count, and what it leaves behind."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from rospider_os.sim import ComputerTooLate, Simulation, SimulationFailed
from rospider_os.sim.run import Program, Queue
from rospider_os.tomlfile import FileRefused

SMALL = Path(__file__).parents[1] / "robots/small/robot.toml"


def _late(robot: Simulation) -> None:
    with robot.hardware.lock:
        time.sleep(0.2)
    time.sleep(0.05)


def test_a_failure_on_a_late_computer_does_not_count() -> None:
    robot = Simulation(physics=False, programs=set())
    with robot:
        _late(robot)
    assert not robot.folder.exists()  # all has held in spite of it
    robot = Simulation(physics=False, programs=set())
    with pytest.raises(ComputerTooLate, match="does not count: repeat the test") as found, robot:
        _late(robot)
        raise AssertionError("too slow")
    assert isinstance(found.value.__cause__, AssertionError)


def test_a_program_that_did_not_get_its_turn_makes_the_run_late(monkeypatch: pytest.MonkeyPatch) -> None:
    """The safety program judges what is missing by its own clock. The times of the simulated wire do not show that."""
    asked: list[list[int | None]] = []

    def longest(_: Queue, numbers: list[int | None]) -> float:
        asked.append(numbers)
        return 0.2

    monkeypatch.setattr(Queue, "longest", longest)
    robot = Simulation(physics=False, programs=set())
    robot.programs["slow"] = Program("slow", ["sleep", "60"], robot.env, robot.logs / "slow.log")
    with pytest.raises(ComputerTooLate), robot:
        while not (robot.programs["slow"].pid and [robot.hardware.thread, robot.programs["slow"].pid] in asked):
            time.sleep(0.02)
        raise AssertionError("a part is missing")


def test_how_long_a_program_waited_for_its_turn() -> None:
    here = str(min(os.sched_getaffinity(0)))
    busy = ["taskset", "-c", here, sys.executable, "-c", "while True: pass"]
    both, queue = [subprocess.Popen(busy) for _ in range(2)], Queue()  # on one processor
    try:
        assert queue.longest([both[0].pid]) == 0  # from now on
        while not queue.longest([both[0].pid, None]):
            time.sleep(0.02)
    finally:
        for program in both:
            program.kill()
            program.wait()
    assert queue.longest([both[0].pid]) == 0


@pytest.mark.parametrize("asserts", [False, True])
def test_a_broken_limit_counts_on_a_late_computer(asserts: bool) -> None:
    """Whatever the test itself found, and also when it found nothing."""
    robot = Simulation(physics=False, programs=set())
    hip = robot.board.servos.number[0]
    with pytest.raises((AssertionError, SimulationFailed)) as found, robot:
        _late(robot)
        with robot.hardware.lock:
            robot.judge.move(time.monotonic(), [(hip, 1000)], 0.033)
        assert not asserts
    assert not isinstance(found.value, ComputerTooLate)
    told = [str(found.value), *getattr(found.value, "__notes__", [])]
    assert any("is outside" in line for line in told) and not any("does not count" in line for line in told)


def test_what_a_delay_explains_is_excused() -> None:
    robot = Simulation(physics=False, programs=set())
    with pytest.raises(ComputerTooLate, match="should be limp"), robot:
        _late(robot)
        robot.judge.read(time.monotonic(), robot.board.servos.index[5])
        robot.judge.hold(time.monotonic(), robot.board.servos.index[5])


def test_a_failure_on_a_late_computer_is_repeated(tmp_path: Path) -> None:
    """tests/late.py, in a pytest of its own."""
    (tmp_path / "conftest.py").write_bytes((Path(__file__).parents[1] / "late.py").read_bytes())
    (tmp_path / "test_it.py").write_text(
        "from rospider_os.sim import ComputerTooLate\n"
        "runs = []\n"
        "def test_once():\n    runs.append(1)\n    if len(runs) == 1: raise ComputerTooLate('late')\n"
        "def test_always():\n    runs.append(1)\n    raise ComputerTooLate('late')\n"
        "def test_other():\n    runs.append(1)\n    assert False\n"
        "import pytest\n"
        "class Shared: too_late = True\n"
        "@pytest.fixture(scope='module')\ndef robot(): return Shared()\n"
        "def test_shared(robot):\n    robot.too_late = not hasattr(robot, 'once'); robot.once = 1\n"
        "    assert not robot.too_late\n"
        "def test_count():\n    assert len(runs) == 2 + 3 + 1\n"
    )
    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--rootdir", str(tmp_path), str(tmp_path)]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    assert "1 failed, 3 passed, 1 skipped" in done.stdout, done.stdout
    assert "NOT CHECKED: this computer was too late, every time: test_it.py::test_always" in done.stdout
    assert "5 failures excused because this computer was late; 1 tests NOT CHECKED" in done.stdout


def test_a_wake_at_the_very_end_fails() -> None:
    robot = Simulation(physics=False, programs=set())
    with pytest.raises(SimulationFailed, match="lf_hip should be limp and got a target; the guard said nothing"), robot:
        robot.judge.read(time.monotonic(), robot.board.servos.index[5])
        robot.judge.hold(time.monotonic(), robot.board.servos.index[5])


def test_dead_hardware_ends_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_: float) -> bytes:
        raise ZeroDivisionError

    robot = Simulation(physics=False, programs={"guard"})
    with pytest.raises(RuntimeError, match="a mistake of its own: ZeroDivisionError"), robot:
        monkeypatch.setattr(robot.board, "run", broken)
        end = time.monotonic() + 5
        while robot.programs["guard"].pid:  # nobody waits for a dead robot
            assert time.monotonic() < end
            time.sleep(0.02)
    assert not robot.run.exists()


def _with_a_broken_program() -> Simulation:
    robot = Simulation(physics=False, programs=set())
    command = [sys.executable, "-c", "raise SystemExit('I cannot')"]
    robot.programs["broken"] = Program("broken", command, robot.env, robot.logs / "broken.log")
    return robot


def test_a_program_that_cannot_run_fails_the_test() -> None:
    robot = _with_a_broken_program()
    with pytest.raises(SimulationFailed, match=r"(?s)mistake of its own: broken.*I cannot"), robot:
        while not robot.programs["broken"].crashes:
            time.sleep(0.02)
    with _with_a_broken_program() as robot:
        while not robot.programs["broken"].crashes:
            time.sleep(0.02)
        robot.programs["broken"].end(0)  # the test knows


def test_a_program_that_cannot_run_fails_the_test_on_a_late_computer_too() -> None:
    robot = _with_a_broken_program()
    with pytest.raises(SimulationFailed, match="mistake of its own: broken") as found, robot:
        _late(robot)
        while not robot.programs["broken"].crashes:
            time.sleep(0.02)
    assert not isinstance(found.value, ComputerTooLate)


def test_what_a_killed_simulator_left_in_memory_goes() -> None:
    robot = Simulation(physics=False, programs=set())
    old = robot.run.with_name(robot.run.name + "-old")
    old.mkdir()
    (old / "alive").touch()
    for folder in (old, robot.run):
        os.utime(folder / "alive", (1, 1))
    Simulation(physics=False, programs=set()).close()
    assert not old.exists()
    assert robot.run.exists()  # it lives
    robot.close()
    assert not robot.run.exists()


def test_memory_that_is_full(monkeypatch: pytest.MonkeyPatch) -> None:
    """Killed programs of ROS fill /dev/shm with what they leave there."""

    def full(_: Path) -> SimpleNamespace:
        return SimpleNamespace(free=1000)

    monkeypatch.setattr("shutil.disk_usage", full)
    robot = Simulation(physics=False, programs=set())
    assert robot.run.parent == Path(tempfile.gettempdir())
    robot.close()


def test_a_folder_keeps_the_owners_settings(tmp_path: Path) -> None:
    folder, gait = tmp_path / "robot", tmp_path / "gait"
    gait.mkdir()
    (gait / "__init__.py").touch()

    def start(robot: str | Path = "rospider", own: Path | None = None) -> float:
        simulation = Simulation(robot, physics=False, programs=set(), folder=folder, gait=own)
        simulation.close()
        assert simulation.joined.speed
        return simulation.joined.speed.x

    start()
    settings = folder / "etc/robot.toml"
    head = settings.read_text() + "\n[limits]\nwalk_speed = 0.05  # mine\n"
    text = head + '[motion]\nprogram = "legged"\n'
    settings.write_text(text)
    assert start() == 0.05
    assert settings.read_text() == text
    assert start(own=gait) == 0.05
    assert settings.read_text() == text.replace('"legged"', '"own"')
    for before, after in (("[motion]\n", '[motion]\nprogram = "own"\n'), ("", '\n[motion]\nprogram = "own"\n')):
        settings.write_text(head + before)
        start(own=gait)
        assert settings.read_text() == head + after
    with pytest.raises(SimulationFailed, match="belongs to the robot 'rospider', not to 'small'"):
        start(SMALL)
    settings.write_text(head + "walk_speed = 1\n")  # twice: a mistake of the owner
    with pytest.raises(FileRefused, match="line 9"):
        start()
