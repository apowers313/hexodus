"""What the robot found out about its joints by itself: stored beside what is there, and taken back as a whole.

`calibration-before.toml` holds the joints as they were before the robot first stored one by itself. It stays until
`undo`, so that undoing always means the same. What is level (the tilt sensor) is another matter and never touched here.
"""

import contextlib
import threading
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import NamedTuple

from rospider_os import files, settings
from rospider_os.robotfile import RobotFile
from rospider_os.settings.model import CalibrationFile, JointCalibration
from rospider_os.tomlfile import FileRefused, TomlFile

_changing = threading.Lock()


class Change(NamedTuple):
    """What a check found about one joint, in angles as they are corrected now."""

    shift: float = 0.0  # radians more for its zero point
    limits: tuple[float | None, float | None] = (None, None)  # narrower ones
    offset: int | None = None  # stored in its servo: another one later means another servo


def before_path() -> Path:
    return settings.calibration_path().with_name("calibration-before.toml")


def can_undo() -> bool:
    return before_path().exists()


def keep(robot: RobotFile, changes: Mapping[str, Change]) -> dict[str, str]:
    """Counts from the next start. Returns why a joint was left as it was. Raises FileRefused and OSError."""
    joints, left = {joint.name: joint for joint in robot.joint}, dict[str, str]()
    with _changing:
        now = _load()
        fresh = not can_undo()
        if fresh:
            files.write(before_path(), settings.calibration_text(CalibrationFile(format=1, joint=now.joint)), 0o644)
        before = now
        for name, change in changes.items():
            joint = joints[name]
            old = now.joint.get(name, JointCalibration(range=joint.limits))
            # A reading may make a whole tooth a little larger than it is.
            zero = min(max(old.zero + change.shift, -joint.zero_within), joint.zero_within)
            low, high = change.limits
            new = JointCalibration(
                range=(old.range[0] if low is None else low, old.range[1] if high is None else high),
                zero=round(zero, 4),
                offset=change.offset,
            )
            tried = now.model_copy(update={"joint": now.joint | {name: new}})
            try:
                settings.store_calibration(tried)
            except FileRefused as refused:
                left[name] = refused.mistakes[0].reason
            else:
                now = tried
        if fresh and now is before:
            before_path().unlink()
    return left


def undo() -> None:
    """The joints as before the robot stored one by itself. Raises FileRefused, also without a copy, and OSError."""
    with _changing:
        joint = TomlFile(before_path()).read(CalibrationFile).joint
        settings.store_calibration(_load().model_copy(update={"joint": joint}))
        before_path().unlink()
        files.sync_folder(before_path().parent)


def forget(names: Collection[str]) -> bool:
    """Other servos sit there now, so what was measured of these joints says nothing. Raises FileRefused and OSError.

    False: nothing is stored about them.
    """
    with _changing:
        now = _load()
        if not now.joint.keys() & set(names):
            return False
        kept = _without(now, names)
        if can_undo():
            with contextlib.suppress(FileRefused):  # a damaged one: undo will say so
                old = _without(TomlFile(before_path()).read(CalibrationFile), names)
                files.write(before_path(), settings.calibration_text(old), 0o644)
        settings.store_calibration(kept)
    return True


def _without(measured: CalibrationFile, names: Collection[str]) -> CalibrationFile:
    return measured.model_copy(update={"joint": {n: own for n, own in measured.joint.items() if n not in names}})


def _load() -> CalibrationFile:
    """A file that is damaged as a whole is not in use, so nothing is lost with it."""
    return CalibrationFile(format=1) if settings.calibration_damaged() else settings.load_calibration()
