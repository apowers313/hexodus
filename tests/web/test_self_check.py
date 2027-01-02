"""What the web program does with the result of the self-check: stores it, restarts the programs, takes it back.

The check itself moves a robot, in tests/selfcheck; here one stands in that has found something."""

import json
import math
from typing import Any

import pytest
from tests.web.fakes import Robot, until

from hexodus.wire.connection import Connection
from hexodus_robot import paths, settings
from hexodus_robot.selfcheck import Found
from hexodus_robot.selfcheck.ranges import Ended
from hexodus_robot.settings.found import Change
from hexodus_robot.web import selfcheck

TOLD: dict[str, Any] = {}


class Finds:
    """A knee that is 7 degrees off, a hip that is held, and everything else in order."""

    changes: dict[str, Change] = {}  # noqa: RUF012 - set by each test

    def __init__(self, guard: Connection, *_: object, **told: Any) -> None:
        TOLD.update(told)
        self.found = {name: Found("good", text="Turns.") for name in guard.hello.joints}
        self.found["lf_hip"] = Found(
            "attention", ["Held."], stops=[Ended(-0.4, "held"), Ended(0.58, "free")], held=(-0.4, None)
        )
        self.found["lm_lower"].stops = [Ended(-1.48, "end"), Ended(2.02, "end")]
        self.end, self.doing, self.ended, self.left = False, "", "", 0.0
        self.trying: tuple[str, ...] = ()
        self.notes: list[str] = []

    async def run(self) -> None: ...


@pytest.fixture(autouse=True)
def finds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(selfcheck, "Check", Finds)
    Finds.changes = {"lm_lower": Change(math.radians(7), offset=3)}


async def checked(page: Any) -> dict[str, Any]:
    assert (await page.post("self-check")).status_code == 204
    return await over(page)


async def over(page: Any) -> dict[str, Any]:
    async def report() -> dict[str, Any]:
        return (await page.get("self-check")).json()

    while (now := await report())["running"]:
        pass
    return now


def servo(report: dict[str, Any], joint: str) -> dict[str, Any]:
    return next(one for one in report["servos"] if one["joint"] == joint)


def restarts(robot: Robot) -> int:
    return [asked["t"] for asked in robot.updates.got].count("restart")


async def test_what_was_found_is_stored_told_and_counts_after_a_restart_by_itself(robot: Robot) -> None:
    page = await robot.page()
    assert (await page.get("self-check")).json()["can_undo"] is False
    now = await checked(page)
    await until(lambda: restarts(robot) == 1)
    assert now["notes"] == ["Set by itself: Left middle knee, 7 degrees."]
    assert now["can_undo"] is True
    knee = servo(now, "lm_lower")
    assert (knee["result"], knee["set"], knee["text"]) == ("good", "7 degrees", "Turns. Set by itself: 7 degrees.")
    assert knee["ends"] == {"low": -1.48, "high": 2.02}
    assert knee["drawn"] == {"low": -1.6, "high": 1.9}
    hip = servo(now, "lf_hip")
    assert (hip["held"], hip["reached"]) == ({"low": -0.4}, {"low": -0.4, "high": 0.58})
    assert "ends" not in hip
    assert settings.join().joint["lm_lower"].zero == pytest.approx(0.1222)
    stored = json.loads((paths.var_dir() / "web/self-check.json").read_text())
    assert stored["notes"] == now["notes"]

    await checked(page)  # the next one knows what this one met
    assert TOLD["before"] == {"lf_hip": (-0.4, None)}


async def test_a_robot_in_order_stores_nothing_and_restarts_nothing(robot: Robot) -> None:
    Finds.changes = {}
    page = await robot.page()
    now = await checked(page)
    assert (now["notes"], now["can_undo"]) == ([], False)
    await page.get("self-check")
    assert restarts(robot) == 0
    assert not settings.calibration_path().exists()


async def test_undo_puts_back_what_was_there_and_restarts(robot: Robot) -> None:
    page = await robot.page()
    answer = await page.post("self-check/undo")
    assert answer.json()["error"]["message"] == "Nothing was set by itself."
    await checked(page)
    await until(lambda: restarts(robot) == 1)
    robot.guard.fields = {"force": "holding", "posture": "standing"}
    await until(lambda: robot.web.shared.state.force == "holding")
    assert (await page.post("self-check/undo")).json()["error"]["code"] == "motors_on"
    robot.guard.fields = {}
    await until(lambda: robot.web.shared.state.force == "limp")
    assert (await page.post("self-check/undo")).status_code == 204
    assert restarts(robot) == 2
    assert settings.join().joint["lm_lower"].zero == 0
    now = (await page.get("self-check")).json()
    assert now["can_undo"] is False
    assert now["notes"] == ["What the robot had set by itself is undone."]
    assert "set" not in servo(now, "lm_lower")
    assert servo(now, "lm_lower")["text"] == "Turns."


async def test_where_nothing_can_restart_the_programs_it_says_so(robot: Robot) -> None:
    robot.updates.answer = {"t": "result", "ok": False, "error": "on_trial"}
    page = await robot.page()
    await checked(page)
    await until(lambda: restarts(robot) == 1)
    while len(notes := (await page.get("self-check")).json()["notes"]) < 2:
        pass
    assert notes[1] == "Restart the programs, then it counts."


async def test_what_cannot_be_stored_is_named_at_its_servo(robot: Robot) -> None:
    Finds.changes = {"lf_upper": Change(limits=(None, 1.5))}
    page = await robot.page()
    now = await checked(page)
    upper = servo(now, "lf_upper")
    assert upper["result"] == "attention"
    assert "could not be set by itself: the stored motion" in upper["text"]
    assert restarts(robot) == 0


async def test_an_exchanged_servo_loses_what_was_measured_of_the_old_one_once_the_motors_are_off(robot: Robot) -> None:
    page = await robot.page()
    await checked(page)
    await until(lambda: restarts(robot) == 1)
    warning = {"warnings": [{"code": "servo_exchanged", "part": "lm_lower"}]}
    robot.guard.fields = warning | {"force": "holding", "posture": "standing"}
    await until(lambda: robot.web.shared.state.warnings)
    assert "lm_lower" in settings.load_calibration().joint
    robot.guard.fields = warning
    await until(lambda: restarts(robot) == 2)
    assert settings.load_calibration().joint == {}
    one = servo((await page.get("self-check")).json(), "lm_lower")
    assert (one["result"], one["text"]) == ("not_checked", "It was exchanged since then. Check the servos again.")
    rounds = robot.web.shared.round
    await until(lambda: robot.web.shared.round > rounds + 5)
    assert restarts(robot) == 2  # once, although the warning stands until the programs run anew
