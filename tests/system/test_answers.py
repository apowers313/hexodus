"""The stand-ins for the guard answer as it does. page/tests/robot.test.ts asks the page's fake robot the same."""

import contextlib
import importlib.util
import json
from collections.abc import Callable, Generator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from tests.system.driving import Live, Ros, Talk, until

from fake_robot import KEY, FakeRobot
from rospider_os import paths, settings
from rospider_os.sim import Simulation


@contextlib.contextmanager
def guard_and_page(folder: Path) -> Generator[Talk]:
    with Simulation(physics=False, programs={"guard", "motion", "web"}) as robot, Live(robot) as page:
        yield page


@contextlib.contextmanager
def guard_and_program(folder: Path) -> Generator[Talk]:
    with Simulation(physics=False, programs={"guard", "motion", "web"}) as robot, Live(robot, key=robot.key) as program:
        yield program


@contextlib.contextmanager
def guard_and_ros(folder: Path) -> Generator[Talk]:
    with Simulation(physics=False, programs={"guard", "motion"}) as robot, Ros(robot) as bridge:
        yield bridge


@contextlib.contextmanager
def fake_of_the_client(folder: Path) -> Generator[Talk]:
    with FakeRobot().serve() as address:
        robot: Any = SimpleNamespace(address=address, port=int(address.rpartition(":")[2]))
        with Live(robot, key=KEY) as program:
            yield program


@contextlib.contextmanager
def fake_of_the_bridge(folder: Path) -> Generator[Talk]:
    file = paths.TREE / "ros/rospider_bridge/test/fake_robot.py"
    spec = importlib.util.spec_from_file_location("fake_robot_of_the_bridge", file)
    assert spec and spec.loader
    module: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("run", "etc", "var"):
        (folder / name).mkdir()
    (folder / "etc/robot.toml").write_text('format = 1\nrobot = "rospider"\nboard = "laptop"\npower = "lipo-3s"\n')
    assert not settings.join_and_store().refused
    with module.FakeRobot(folder / "run"):
        robot: Any = SimpleNamespace(run=folder / "run")
        with Ros(robot) as bridge:
            yield bridge


@pytest.mark.parametrize(
    "robot", [guard_and_page, guard_and_program, guard_and_ros, fake_of_the_client, fake_of_the_bridge]
)
def test_the_same_answers(
    robot: Callable[[Path], contextlib.AbstractContextManager[Talk]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("run", "etc", "var"):
        monkeypatch.setenv(f"ROSPIDER_{name.upper()}", str(tmp_path / name))
    steps = json.loads((paths.TREE / "tests/guard_answers.json").read_text(encoding="ascii"))
    code, wrong = "", list[str]()
    with robot(tmp_path) as client:
        client.becomes(20, status="watching")
        for step in steps["everybody"] + (steps["page"] if robot is guard_and_page else []):
            ask, expected = dict(step["ask"]), step["answer"]
            if "seen_ago" in ask:
                until(lambda: client.seen > 20)
                ask["seen"] = client.seen - ask.pop("seen_ago")
            if ask.get("code") == "last":
                ask["code"] = code
            answer = client.ask(**ask)
            code = answer.get("code", code)
            found = {k: v for k, v in answer.items() if k not in ("t", "now", "id", "message", "reason", "by")}
            if found != expected | {k: found.get(k) for k, v in expected.items() if v == "*" and k in found}:
                wrong.append(f"{step['ask']}: {found}, not {expected}")
            client.becomes(20, **step.get("then", {}))
    assert not wrong, "\n".join(wrong)
