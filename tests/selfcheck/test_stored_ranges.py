"""What the check finds out about the ranges of the legs, stores, and measures again with what it stored."""

import math
import re
import subprocess
import sys
from pathlib import Path

import pytest
from tests.selfcheck.test_check import run, wrong

from hexodus_robot import robotfile, settings
from hexodus_robot.selfcheck import Check
from hexodus_robot.settings import found
from hexodus_robot.sim import Simulation

pytestmark = pytest.mark.slow

KNEES = {f"{leg}_lower" for leg in ("lf", "lm", "lr", "rf", "rm", "rr")}


def measured(folder: Path, off: dict[str, float], joints: set[str], tied: str = "", before: object = None) -> Check:
    """One check by a robot whose servos sit so many degrees off: they report so much less than the joint has."""
    robot = Simulation(folder=folder, programs={"guard", "motion"})
    for name, by in off.items():
        robot.hardware.body.servos.mount(robot.hardware.check("horn-off", name), math.radians(by))
    if tied:
        robot.hardware.fault("cable-short", tied)
    with robot:
        zeros = {name: joint.zero for name, joint in robot.joined.joint.items()}
        check = run(robot, only=joints, zeros=zeros, before=before)
        assert check.ended == ""
        assert robot.witness.state.get("last_stop") is None
        return check


@pytest.mark.parametrize(
    "off",
    [
        {"lf_lower": 2.5, "lm_lower": 7.0, "rf_lower": -4.0, "rr_lower": -14.4},
        {"lr_lower": -2.5, "rm_lower": -7.0, "rf_lower": 4.0, "lm_lower": 14.4},
    ],
    ids=["one way", "the other way"],
)
def test_knees_that_sit_off_are_stored_and_right_after_the_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, off: dict[str, float]
) -> None:
    for folder in ("run", "etc", "var"):
        monkeypatch.setenv(f"HEXODUS_{folder.upper()}", str(tmp_path / folder))
    first = measured(tmp_path, off, KNEES)
    old = settings.load_calibration()
    assert {name: math.degrees(change.shift) for name, change in first.changes.items()} == pytest.approx(
        {name: -by for name, by in off.items()}, abs=0.7
    )
    assert found.keep(robotfile.load_robot("rospider"), first.changes) == {}

    # The simulator takes the zero points of its servos from the file, so the same horns sit that much farther on.
    more = {name: settings.load_calibration().joint[name].zero - old.joint[name].zero for name in off}
    again = measured(tmp_path, {name: by + math.degrees(more[name]) for name, by in off.items()}, KNEES)
    assert again.changes == {}
    assert wrong(again) == set()
    for name in KNEES:
        low, high = again.found[name].stops
        assert low is not None
        assert high is not None
        assert math.degrees(low.at) == pytest.approx(-91.7, abs=1.5)
        # One tooth off, its servo cannot report that end any more.
        assert high.why == "free" if off.get(name, 0) < -10 else math.degrees(high.at) == pytest.approx(108.9, abs=1.5)

    tilt = settings.Tilt(acceleration=(0.1, 0.0, 9.8), turn=(0.0, 0.0, 0.0))  # Set level, after that
    settings.store_calibration(settings.load_calibration().model_copy(update={"tilt": tilt}))
    found.undo()
    assert settings.load_calibration() == old.model_copy(update={"tilt": tilt})


def test_a_hip_that_sits_off_is_said_and_a_chair_leg_is_no_end(tmp_path: Path) -> None:
    """A chair leg stands where the upper leg of the left rear leg turns, and is gone at the next check."""
    joints = KNEES | {f"{leg}_hip" for leg in ("lf", "lr", "rf", "rr")} | {"lr_upper"}
    check = measured(tmp_path, {"rf_hip": 5.0}, joints, tied="lr_upper")
    assert check.changes == {}
    assert wrong(check) == {"rf_hip", "lr_upper"}
    assert "Nothing was changed" in " ".join(check.found["rf_hip"].said)
    assert "held at" in " ".join(check.found["lr_upper"].said)


def test_what_holds_a_joint_at_the_same_place_twice_narrows_its_range(tmp_path: Path) -> None:
    first = measured(tmp_path, {}, {"lr_upper"}, tied="lr_upper")
    assert first.changes == {}
    held = {name: one.held for name, one in first.found.items() if any(one.held)}
    again = measured(tmp_path, {}, {"lr_upper"}, tied="lr_upper", before=held)
    low, high = again.changes["lr_upper"].limits
    assert low is None
    assert high is not None
    assert math.degrees(high) == pytest.approx(math.degrees(first.found["lr_upper"].held[1] or 0) - 2, abs=1)


def test_one_joint_from_a_terminal_goes_no_farther_than_it_is_told_and_stores_nothing() -> None:
    """The first trials on a robot: so few degrees past its drawn end that it may not meet its own metal."""
    with Simulation(programs={"guard", "motion"}) as robot:
        before = (robot.folder / "var/web/calibration.toml").read_bytes()
        command = [sys.executable, "-m", "hexodus_robot.selfcheck", "--touches", "1", "--past", "1", "--joints"]
        wrong = subprocess.run([*command, "knee"], env=robot.env, capture_output=True, text=True, check=False)
        assert wrong.returncode == 1
        assert "no joint knee" in wrong.stderr
        done = subprocess.run([*command, "lf_lower"], env=robot.env, capture_output=True, text=True, check=False)
        assert done.returncode == 0, done.stdout + done.stderr
        low, high = (float(at) for at in re.findall(r"free at (-?[\d.]+)", done.stdout))
        assert -93 < low < -89
        assert 107 < high < 111
        assert "Nothing was stored" in done.stdout
        assert (robot.folder / "var/web/calibration.toml").read_bytes() == before
