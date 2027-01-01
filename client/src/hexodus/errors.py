"""What can go wrong. `code` is always the code of the web interface (contracts/errors.json)."""

from collections.abc import Mapping
from typing import Any

from hexodus.codes import ERRORS, in_control
from hexodus.model import Party, party


class RobotError(Exception):
    code: str
    moved: tuple[float, float, float] | None = None  # of a walk that ended early: x, y, turn from its start, calculated

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


class HeldByOther(RobotError):
    """Somebody else is in control."""

    holder: Party


class Refused(RobotError):
    """The robot cannot or may not do this now; `code` says why."""


class NotArmed(Refused):
    """Call arm() first."""


class OutOfLimits(Refused):
    joint: str  # or height, roll, pitch
    allowed: tuple[float, float]

    def __init__(self, message: str, joint: str, allowed: tuple[float, float]) -> None:
        super().__init__(message, "outside_limits")
        self.joint, self.allowed = joint, allowed


class ControlLost(RobotError):
    """Control has ended. The package never takes it again by itself."""

    reason: str  # silent, idle, taken_over, lay_down, new_key, permission_ended, robot_restarted, ...
    by: Party | None


class Stopped(ControlLost):
    """The robot was stopped. The stop is latched: a person must clear it."""


class ConnectionLost(RobotError):
    """No answer. The robot may still be moving; it settles by itself within half a second."""

    def __init__(self, message: str, code: str = "guard_silent") -> None:
        super().__init__(message, code)


class NotSignedIn(RobotError):
    """No key, or not the robot's present one."""

    def __init__(self, message: str) -> None:
        super().__init__(message, "not_signed_in")


# Every other code, also one this version does not know, is Refused.
CLASSES: Mapping[str, type[RobotError]] = {
    "held_by_other": HeldByOther,
    "not_armed": NotArmed,
    "outside_limits": OutOfLimits,
    "no_lease": ControlLost,
    "stopped": Stopped,
    "guard_silent": ConnectionLost,
    "not_signed_in": NotSignedIn,
}


def from_answer(answer: Mapping[str, Any]) -> RobotError:
    """The exception for a refusal: a `result` or sensor line (`error`), or the error of an HTTP answer (`code`)."""
    code = str(answer.get("error") or answer.get("code") or "internal")
    kind = CLASSES.get(code, Refused)
    # An event brings no text, and the safety program sends codes only.
    ended: dict[type[RobotError], str] = {Stopped: "The robot was stopped.", ControlLost: "Control has ended."}
    text = ended.get(kind)
    if kind is HeldByOther and (holder := answer.get("holder")):
        text = in_control(holder["kind"], holder["name"])
    known = ERRORS[code].text if code in ERRORS else f"The robot refused: {code}"
    message = str(answer.get("message") or text or known)
    if kind is OutOfLimits:
        low, high = answer.get("allowed") or (float("nan"), float("nan"))
        part = str(answer.get("part", ""))
        return OutOfLimits(f"{message} {part}: {low:g} to {high:g} is allowed.", part, (low, high))
    if kind is ConnectionLost:
        return ConnectionLost(message)
    if kind is NotSignedIn:
        return NotSignedIn(message)
    if part := answer.get("part"):
        message += f" ({part})"
    error = kind(message, code)
    if isinstance(error, HeldByOther):
        error.holder = party(answer.get("holder")) or Party("", "")
    if isinstance(error, ControlLost):
        error.reason, error.by = str(answer.get("reason", "")), party(answer.get("by"))
        if error.reason or error.by:
            by = f", by {error.by.name}" if error.by else ""
            error.args = (f"{message} Reason: {error.reason or 'none given'}{by}.",)
    return error
