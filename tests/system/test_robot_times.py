"""The scripts that measure times on the robot (tests/board, tests/robot) work: here against the simulated one.

Whether this computer keeps the times is not asked."""

import importlib.util
import threading
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from hexodus import Robot
from hexodus_robot import paths
from hexodus_robot.sim import Simulation


def _load(path: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(Path(path).stem, paths.TREE / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _state(number: int, **more: Any) -> dict[str, Any]:
    now = number / 30
    counters = {"rounds_late": 0, "plans_missed": 0, "longest_round_us": 33_400}
    return {
        "round": number, "now": now, "status": "moving", "counters": counters,
        "taken": [now - 0.2, now - 0.6], "commanded": [number / 100, 0.1], "health_taken": [now - 1.6, now - 1.6],
        "lost": [0, 0],
    } | more  # fmt: skip


@pytest.mark.parametrize(
    ("more", "wrong"),
    [
        ({}, ""),
        ({"counters": {"rounds_late": 9, "plans_missed": 0, "longest_round_us": 33_400}}, "Q21"),
        ({"counters": {"rounds_late": 0, "plans_missed": 0, "longest_round_us": 70_000}}, "longest"),
        ({"counters": {"rounds_late": 0, "plans_missed": 9, "longest_round_us": 33_400}}, "plans"),
        ({"health_taken": [90.0, 100.0]}, "Q4"),
        ({"taken": [99.7, 100.0]}, "on its way"),
        ({"taken": [99.7, 100.0], "lost": [0, 1]}, "on its way"),
        ({"taken": [99.7, 100.0], "lost": [1, 0]}, ""),  # its servo left a question open: one turn later
        ({"taken": [99.6, 100.0], "lost": [1, 0]}, "left a question open"),
        ({"taken": [100.0, 99.5]}, ""),  # as a hip that stays while the robot walks aside
        ({"taken": [100.0, 99.0]}, "hardly moves"),
        ({"status": "not_known"}, ""),
    ],
)
def test_the_board_check_finds_what_is_too_late(more: dict[str, Any], wrong: str) -> None:
    found = list(_load("tests/board/check.py").rhythm([_state(0), _state(3000, **more)]))
    failed = [point for point, text in found if text]
    assert [wrong in point for point in failed] == [True] * bool(wrong), found


def test_the_board_check_does_not_call_ok_what_it_did_not_measure() -> None:
    check = _load("tests/board/check.py")
    found = dict(check.rhythm([_state(0, status="watching"), _state(3000, status="watching")]))
    [ages] = [wrong for point, wrong in found.items() if "ages of positions" in point]
    assert [check.verdict(wrong) for wrong in (ages, "", "is late")] == ["not checked", "ok", "FAILED"]


def _built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


def plans(*_: str) -> str:
    return "On this computer 99 of 100 plans take less than 2.0 ms."


@pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")
def test_both_measure_the_simulated_robot(monkeypatch: pytest.MonkeyPatch) -> None:
    check, keys = _load("tests/board/check.py"), _load("tests/robot/key_to_servo.py")
    with Simulation() as robot, Robot(robot.address, robot.key) as client, client.control("test") as control:
        monkeypatch.setattr(check, "RUN", robot.run)
        monkeypatch.setattr(check, "ask", plans)
        control.arm()
        control.stand()
        ways: list[float] = []
        walk = threading.Thread(target=lambda: ways.extend(keys.ways(client, control, 5)))
        walk.start()
        points = [point for point, _ in check.check_times({}, {"name": "rospider", "leg": [{"joints": "x" * 18}]}, 0.1)]
        walk.join()
        assert len(ways) == 5 and all(way > 0 for way in ways)
        for part in ("Q21", "Q4", "on its way", "hardly moves", "half a round: 2.0 ms", "age of a picture"):
            assert any(part in point for point in points), points
        control.lie_down()
        assert all(check.works(name) for name in ("lidar", "camera", "web"))

        def ask(*words: str) -> str:
            if "kill" in words:
                robot.kill(words[-1].removeprefix("hexodus-").removesuffix(".service"))
            return "active"

        monkeypatch.setattr(check, "ask", ask)
        killed = dict(check.check_killed({}, {}))
        assert len(killed) == 3 and all("works again" in point for point in killed), killed
