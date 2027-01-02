"""The test for gaits must let ours pass and find what is wrong with others."""

import ast
import dataclasses
import inspect
import math
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from hexodus_robot import motion, paths
from hexodus_robot.motion import GaitFailed, Observation, Plan, WayPoint, Wish, check, gaits, legged
from hexodus_robot.motion.trial import DOWN, Trial, margin_of, robot_for

NAMES = list(robot_for("rospider")[0].joints)
PUBLISHED = paths.TREE / "docs/interfaces/hexodus_motion/__init__.pyi"


def test_ours_passes() -> None:
    check(legged.Body, "rospider")


def changed(change: Callable[[Plan, Observation, Wish], Plan]) -> type[motion.Body]:
    class Body(legged.Body):
        def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
            plan = super().plan(now, wish, end_by)
            return change(plan, now, wish) if end_by is None else plan

    return Body


def _estimates(*factors: float) -> Callable[[Plan, Observation, Wish], Plan]:
    def change(plan: Plan, now: Observation, wish: Wish) -> Plan:
        x, y, turn = (part * factor for part, factor in zip(plan.velocity_estimate, factors, strict=True))
        return replace(plan, velocity_estimate=(x, y, turn))

    return change


def _too_fast(plan: Plan, now: Observation, wish: Wish) -> Plan:
    return replace(plan, second=plan.second + 0.2) if any(plan.velocity_estimate) else plan


def _foot_left_in_the_air(plan: Plan, now: Observation, wish: Wish) -> Plan:
    rests = [WayPoint(point.seconds, plan.second) for point in plan.ending]
    return replace(plan, ending=rests)


def _done_too_early(plan: Plan, now: Observation, wish: Wish) -> Plan:
    return replace(plan, done=True)


def _no_limb(plan: Plan, now: Observation, wish: Wish) -> Plan:
    def legs_only(joints: motion.JointVector) -> motion.JointVector:
        return np.concatenate([joints[:18], now.commanded[18:]])

    ending = [WayPoint(point.seconds, legs_only(point.joints)) for point in plan.ending]
    return replace(plan, first=legs_only(plan.first), second=legs_only(plan.second), ending=ending)


def _left_feet_lifted_in_the_ending(plan: Plan, now: Observation, wish: Wish) -> Plan:
    if not any(plan.velocity_estimate):
        return plan
    *before, last = plan.ending
    lifted = last.joints.copy()
    lifted[[joint for joint, name in enumerate(NAMES) if name in ("lf_upper", "lm_upper", "lr_upper")]] += 0.45
    return replace(
        plan,
        ending=[*before, WayPoint(last.seconds + 0.2, lifted), WayPoint(last.seconds + 0.4, last.joints)],
    )


def _one_foot_lifted_in_the_ending(plan: Plan, now: Observation, wish: Wish) -> Plan:
    if any(plan.velocity_estimate):
        return plan
    *_, last = plan.ending
    lifted = last.joints.copy()
    lifted[NAMES.index("rf_upper")] += 0.2
    return replace(plan, ending=[WayPoint(0.2, lifted), WayPoint(0.4, last.joints)], done=False)


def _not_a_number(plan: Plan, now: Observation, wish: Wish) -> Plan:
    return replace(plan, first=plan.first * np.nan) if any(plan.velocity_estimate) else plan


@pytest.mark.parametrize(
    ("change", "what"),
    [
        (_too_fast, "speed"),
        (_foot_left_in_the_air, "off the floor|not at rest"),
        (_done_too_early, "says done"),
        (_no_limb, "is not reached"),
        (_not_a_number, "malformed"),
        (_left_feet_lifted_in_the_ending, "in the ending of plan"),
        (_estimates(2, 1, 1), "velocity_estimate is wrong"),
        (_estimates(1, 10, 1), "velocity_estimate is wrong"),
        (_estimates(1, 1, -1), "velocity_estimate is wrong"),
    ],
)
def test_a_wrong_gait_is_found(change: Callable[[Plan, Observation, Wish], Plan], what: str) -> None:
    with pytest.raises(GaitFailed, match=what):
        check(changed(change), "rospider")


def test_an_ending_that_was_never_played_is_looked_at_too() -> None:
    robot, own, standing = robot_for("rospider")
    trial = Trial(changed(_one_foot_lifted_in_the_ending), robot, own, standing, seed=0)
    trial.go(trial.still(), 3)
    with pytest.raises(GaitFailed, match="in the ending of plan 0 a foot on the floor moves"):
        trial.look()


def _only_ahead(wish: Wish) -> Wish:
    return replace(wish, velocity=(wish.velocity[0], 0.0, 0.0))


def _sides_swapped(wish: Wish) -> Wish:
    x, y, turn = wish.velocity
    return replace(wish, velocity=(x, -y, turn))


def _no_pose(wish: Wish) -> Wish:
    return replace(wish, pose=(math.nan, math.nan, math.nan))


@pytest.mark.parametrize(
    ("change", "what"),
    [
        (_only_ahead, "does not walk that way"),
        (_sides_swapped, "does not walk that way"),
        (_no_pose, "is not reached"),
    ],
)
def test_a_gait_that_does_something_else_is_found(change: Callable[[Wish], Wish], what: str) -> None:
    class Body(legged.Body):
        def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
            return super().plan(now, change(wish), end_by)

    with pytest.raises(GaitFailed, match=what):
        check(Body, "rospider")


def test_a_gait_in_a_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "gaits/mine"
    folder.mkdir(parents=True)
    monkeypatch.setenv("HEXODUS_ETC", str(tmp_path))
    with pytest.raises(gaits.GaitMissing, match="no file __init__"):
        gaits.load("mine")
    (folder / "__init__.py").write_text("from .steps import NAME\n")
    (folder / "steps.py").write_text("NAME = 'x'\n")
    with pytest.raises(gaits.GaitMissing, match="no class Body"):
        gaits.load("mine")
    (folder / "__init__.py").write_text(Path(legged.__file__).read_text())  # a copy of ours is a valid start
    assert gaits.load("mine") is not legged.Body
    assert gaits.load("legged") is legged.Body


def test_without_settings_it_says_what_to_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HEXODUS_RUN", str(tmp_path))
    with pytest.raises(FileNotFoundError, match="name the robot, for example rospider"):
        check(legged.Body)


def test_the_command(tmp_path: Path) -> None:
    def run(*arguments: str) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, "-m", "hexodus_robot.motion.check", *arguments]
        return subprocess.run(command, capture_output=True, text=True, check=False)

    done = run(str(paths.TREE / "client/examples"), "--robot", "rospider")
    assert (done.returncode, done.stdout) == (1, "")
    assert "has no file __init__.py" in done.stderr
    (tmp_path / "__init__.py").write_text((paths.TREE / "client/examples/own_gait.py").read_text())
    done = run(str(tmp_path), "--robot", "rospider")  # it stands and moves the limb, but does not walk
    assert done.returncode == 1
    assert "does not walk" in done.stderr
    assert "Traceback" not in done.stderr
    assert run("--robot", "nobody").returncode == 2
    done = run("--robot", "small")
    assert (done.returncode, done.stderr) == (
        1,
        "The gait `legged` needs three legs with three joints on each side\n",
    )


def test_the_published_interface_is_the_real_one() -> None:
    published = {
        node.name: node
        for node in ast.parse(PUBLISHED.read_text()).body
        if isinstance(node, ast.ClassDef | ast.FunctionDef)
    }
    assert set(published) | {"JointVector"} == set(motion.__all__)
    for name, node in published.items():
        real = getattr(motion, name)
        if isinstance(node, ast.FunctionDef):
            assert [a.arg for a in node.args.args] == list(inspect.signature(real).parameters)
            continue
        fields = [
            part.target.id
            for part in node.body
            if isinstance(part, ast.AnnAssign) and isinstance(part.target, ast.Name)
        ]
        if fields:
            assert fields == [field.name for field in dataclasses.fields(real)], name
        for method in node.body:
            if isinstance(method, ast.FunctionDef):
                assert [a.arg for a in (*method.args.args, *method.args.kwonlyargs)] == list(
                    inspect.signature(getattr(real, method.name)).parameters
                )


def test_the_way_to_the_edge_counts_only_feet_that_carry() -> None:
    """A square of 20 cm, its middle 3 cm from the center of mass. In the later rounds one of its feet is lifted."""
    level = np.zeros((600, 4, 3))
    level[..., :2] = np.array([[0.1, 0.1], [-0.1, 0.1], [-0.1, -0.1], [0.1, -0.1]])
    level[300:, 0, 2] = 2 * DOWN
    found = margin_of(level, np.tile([0.03, 0.0, 0.0], (600, 1, 1)))
    assert found[:300] == pytest.approx(0.07, abs=1e-4)
    # Now beyond the edge that is left. It looks only every 2 degrees.
    assert found[300:] == pytest.approx(-0.03 / math.sqrt(2), abs=3e-3)
