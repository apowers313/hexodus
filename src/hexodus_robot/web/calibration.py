"""POST calibration: checks what the tilt sensor reads at rest and stores it (section 10.5). Nothing moves."""

import asyncio
import math

from hexodus.wire.messages.guard import State
from hexodus_robot import settings
from hexodus_robot.messages.http import Calibration
from hexodus_robot.robotfile import RobotFile
from hexodus_robot.web.refused import Refused

GRAVITY = 9.81
GRAVITY_WITHIN = 1.5  # m/s2


def check_state(state: State) -> None:
    """Only while a stop is latched and every motor is off, so that nothing can move meanwhile."""
    if state.status == "not_known":
        raise Refused("board_not_known")
    if state.status != "stopped":
        raise Refused("not_stopped")
    if state.force != "limp":
        raise Refused("motors_on", "The motors must be off for that. Turn them off first.")


async def store(new: Calibration, robot: RobotFile) -> None:
    """It counts from the next start of the programs. What the file says about joints stays."""
    up = math.hypot(*new.tilt.acceleration)
    if abs(up - GRAVITY) > GRAVITY_WITHIN or math.hypot(*new.tilt.turn) > settings.TURN_AT_REST:
        raise Refused("outside_limits", "The robot moved during calibration. Keep it still and try again.", part="tilt")
    tilt = settings.Tilt(acceleration=new.tilt.acceleration, turn=new.tilt.turn)
    if settings.check_calibration(robot, settings.CalibrationFile(format=1, tilt=tilt)):
        raise Refused("outside_limits", "The robot was not level. Put it on level ground and try again.", part="tilt")
    await asyncio.to_thread(_store, tilt)


def _store(tilt: settings.Tilt) -> None:
    try:
        joint = settings.load_calibration().joint
    except settings.FileRefused as refused:
        if not settings.calibration_damaged():  # then a slip of whoever wrote ranges by hand: they must not be lost
            text = (
                f"The calibration has a mistake: {refused.mistakes[0]}. Correct it, or delete the file, and try again."
            )
            raise Refused("settings_refused", text) from None
        joint = {}  # damaged: nothing in it is in use
    try:
        settings.store_calibration(settings.CalibrationFile(format=1, joint=joint, tilt=tilt))
    except settings.FileRefused as refused:
        raise Refused("settings_refused", f"The calibration was not stored. {refused.mistakes[0]}") from None
    except OSError:
        text = "The robot could not store the calibration. Its card may be full or damaged."
        raise Refused("no_space", text) from None
