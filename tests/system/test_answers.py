"""What the guard answers, over every way to it. page/tests/robot.test.ts asks the page's fake robot the same."""

import contextlib
import json
from collections.abc import Callable, Generator

import pytest
from tests.system.driving import Live, Ros, Talk, until

from hexodus_robot import paths
from hexodus_robot.sim import Simulation


@contextlib.contextmanager
def guard_and_page() -> Generator[Talk]:
    with Simulation(physics=False, programs={"guard", "motion", "web"}) as robot, Live(robot) as page:
        yield page


@contextlib.contextmanager
def guard_and_program() -> Generator[Talk]:
    with Simulation(physics=False, programs={"guard", "motion", "web"}) as robot, Live(robot, key=robot.key) as program:
        yield program


@contextlib.contextmanager
def guard_and_ros() -> Generator[Talk]:
    with Simulation(physics=False, programs={"guard", "motion"}) as robot, Ros(robot) as bridge:
        yield bridge


@pytest.mark.parametrize("robot", [guard_and_page, guard_and_program, guard_and_ros])
def test_the_same_answers(
    robot: Callable[[], contextlib.AbstractContextManager[Talk]],
) -> None:
    steps = json.loads((paths.TREE / "tests/guard_answers.json").read_text(encoding="ascii"))
    code, wrong = "", list[str]()
    with robot() as client:
        client.becomes(status="watching")
        until(lambda: "motion_missing" not in {warning["code"] for warning in client.state["warnings"]})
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
            client.becomes(**step.get("then", {}))
    assert not wrong, "\n".join(wrong)
