"""POST calibration: checks measured ranges and zero points and stores them (section 10.5). Nothing moves."""

import asyncio
import math
import threading

from rospider_os import settings
from rospider_os.messages.guard import State
from rospider_os.messages.http import Calibration
from rospider_os.robotfile import RobotFile
from rospider_os.web.refused import Refused

GRAVITY = 9.81
GRAVITY_WITHIN = 1.5  # m/s2
AT_REST = 0.35  # rad/s, more than any fault of the sensor at rest
_storing = threading.Lock()  # from reading the old file to writing the new one, or joints get lost


def check_state(state: State) -> None:
    """Only while a stop is latched and every motor is off, so that nothing can move meanwhile."""
    if state.status == "not_known":
        raise Refused("board_not_known")
    if state.status != "stopped":
        raise Refused("not_stopped")
    if state.force != "limp":
        raise Refused("motors_on", "The motors must be off for that. Turn them off first.")


async def store(new: Calibration, offsets: dict[str, int | None], robot: RobotFile) -> None:
    """Joints that are not named keep what they have. It counts from the next start of the programs."""
    if new.tilt:
        up = math.hypot(*new.tilt.acceleration)
        if abs(up - GRAVITY) > GRAVITY_WITHIN or max(map(abs, new.tilt.turn)) > AT_REST:
            raise Refused(
                "outside_limits", "The robot was not at rest while the tilt sensor was measured.", part="tilt"
            )
        tilt = settings.Tilt(acceleration=new.tilt.acceleration, turn=new.tilt.turn)
        if settings.check_calibration(robot, settings.CalibrationFile(format=1, tilt=tilt)):
            raise Refused("outside_limits", "The robot was not level while the tilt sensor was measured.", part="tilt")
    measured: dict[str, settings.JointCalibration] = {}
    for name, joint in new.joints.items():
        if name not in {j.name for j in robot.joint}:
            raise Refused("not_supported", "This robot has no such joint.", part=name)
        offset = offsets.get(name)
        if offset is None:
            text = "The offset stored in this servo could not be read. Check its cable, then calibrate again."
            raise Refused("joint_silent", text, part=name)
        measured[name] = settings.JointCalibration(range=joint.range, zero=joint.zero, offset=offset)
    _check(robot, measured)

    def one_at_a_time() -> None:
        with _storing:
            _store(new, measured)

    await asyncio.to_thread(one_at_a_time)


def _check(robot: RobotFile, measured: dict[str, settings.JointCalibration]) -> None:
    known = {joint.name: joint for joint in robot.joint}
    for mistake in settings.check_calibration(robot, settings.CalibrationFile(format=1, joint=measured)):
        _, name, field = mistake.path.split(".")
        joint = known[name]
        allowed = joint.limits if field == "range" else (-joint.zero_within, joint.zero_within)
        text = f"{joint.title}: the {'measured range' if field == 'range' else 'zero point'} {mistake.reason}."
        raise Refused("outside_limits", text, part=name, allowed=allowed)


def _store(new: Calibration, measured: dict[str, settings.JointCalibration]) -> None:
    try:
        old = settings.load_calibration()
    except settings.FileRefused:
        old = settings.CalibrationFile(format=1)  # damaged: nothing in it is in use
    tilt = settings.Tilt(acceleration=new.tilt.acceleration, turn=new.tilt.turn) if new.tilt else old.tilt
    try:
        settings.store_calibration(settings.CalibrationFile(format=1, joint=old.joint | measured, tilt=tilt))
    except settings.FileRefused as refused:
        mistake = refused.mistakes[0]
        name = mistake.path.rpartition(".")[2]
        if name in measured:
            text = f"The measured range is too narrow: {mistake.reason}."
            raise Refused("outside_limits", text, part=name) from None
        raise Refused("settings_refused", f"The calibration was not stored. {mistake}") from None
    except OSError:
        text = "The robot could not store the calibration. Its card may be full or damaged."
        raise Refused("no_space", text) from None
