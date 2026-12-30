"""The test for gaits must let ours pass and find what is wrong with others."""

import ast
import dataclasses
import inspect
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from rospider_os import motion, paths
from rospider_os.motion import Observation, Plan, WayPoint, Wish, check, gaits, legged
from rospider_os.motion.trial import GaitFailed

PUBLISHED = paths.TREE / "docs/interfaces/rospider_motion/__init__.pyi"


def test_ours_passes() -> None:
    check(legged.Body, "rospider")


def changed(change: Callable[[Plan, Observation, Wish], Plan]) -> type[motion.Body]:
    class Body(legged.Body):
        def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
            return change(super().plan(now, wish, end_by), now, wish)

    return Body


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
    ],
)
def test_a_wrong_gait_is_found(change: Callable[[Plan, Observation, Wish], Plan], what: str) -> None:
    with pytest.raises(GaitFailed, match=what):
        check(changed(change), "rospider")


def test_a_gait_in_a_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "gaits/mine"
    folder.mkdir(parents=True)
    monkeypatch.setenv("ROSPIDER_ETC", str(tmp_path))
    with pytest.raises(gaits.GaitMissing, match="no file __init__"):
        gaits.load("mine")
    (folder / "__init__.py").write_text("from .steps import NAME\n")
    (folder / "steps.py").write_text("NAME = 'x'\n")
    with pytest.raises(gaits.GaitMissing, match="no class Body"):
        gaits.load("mine")
    (folder / "__init__.py").write_text(Path(legged.__file__).read_text())  # a copy of ours is a valid start
    assert gaits.load("mine") is not legged.Body
    assert gaits.load("legged") is legged.Body


def test_the_command(tmp_path: Path) -> None:
    def run(*arguments: str) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, "-m", "rospider_os.motion.check", *arguments]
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
                assert [a.arg for a in method.args.args] == list(
                    inspect.signature(getattr(real, method.name)).parameters
                )
