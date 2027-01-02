"""What the ends of the joints say: does a knee need another zero point, is a cable in the way?

A joint whose own metal ends it shows by that where its horn sits. A knee has two such ends: when both lie off by the
same amount to the same side, that is its zero point, because neither a cable nor the floor can imitate it. With one
end, as at a hip, a horn and a cable look the same, so that is only said (record 0028).
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from statistics import median
from typing import Literal

from hexodus_robot.robotfile import RobotFile
from hexodus_robot.robotfile.model import Joint

DEGREE = math.radians(1)
DRAWING = 3 * DEGREE  # as good as the drawing is
SAME = 2 * DEGREE  # two shifts, or two places, that count as one
LEAST_SHIFT = 2 * DEGREE  # less is play, and makes no difference to a walk
ROUNDING = 1 * DEGREE  # a tooth may be read so much larger than it is
OTHERS = 3  # like ends on other legs: with fewer there is no comparison
BEFORE = 2 * DEGREE  # a stored limit lies so far before the place where the joint was held
SCALE = 4 * DEGREE  # so near to the end of what a servo reports a joint cannot be seen to meet anything
TOOTH_OFF = 10 * DEGREE  # a zero point farther off than that is a horn on the next tooth

Pair = tuple[float | None, float | None]  # for the lower and the upper side, radians


@dataclass(frozen=True)
class Ended:
    """Where a joint ended its way outward."""

    at: float  # radians, as its servo said
    why: Literal["free", "end", "held", "unsure"]  # as far as it was sent; its metal; something else; touches differ


Ends = tuple[Ended | None, Ended | None]  # low, high. None: it was not led there


@dataclass(frozen=True)
class Finding:
    """About one joint of a leg."""

    said: tuple[str, ...] = ()  # what somebody has to look at
    shift: float = 0.0  # radians that its zero point has to move by
    limits: Pair = (None, None)  # narrower ones, to be stored
    held: Pair = (None, None)  # where it was held inside the limits of the robot file, for the next check


@dataclass
class Known:
    """What the judgment needs beside the robot file."""

    stops: Mapping[str, Ends]
    limits: Mapping[str, tuple[float, float]]  # those in force
    scale: Mapping[str, tuple[float, float] | None]  # what each servo can report
    before: Mapping[str, Pair] = field(default_factory=dict[str, Pair])  # `held` of the last check
    zeros: Mapping[str, float] = field(default_factory=dict[str, float])  # the zero points in force


def drawn(joint: Joint) -> Pair:
    return (joint.ends.low, joint.ends.high) if joint.ends else (None, None)


def knee_shift(joint: Joint, stops: Ends, scale: tuple[float, float] | None, usual: Sequence[float]) -> float | None:
    """How far both ends of a joint lie off to the same side. None: they do not say.

    usual: how far these two ends lie off on a robot like this one, outward.
    """
    places, (low, high) = drawn(joint), stops
    if places[0] is None or places[1] is None or not low or low.why != "end" or not high:
        return None
    first = low.at - places[0] + usual[0]
    if high.why == "end":
        second = high.at - places[1] - usual[1]
        return (first + second) / 2 if abs(first - second) <= SAME else None
    # So far out its other end lies beyond what the servo reports, and the joint ran there freely.
    if high.why == "free" and scale and high.at >= scale[1] - SCALE and places[1] + first + SAME >= high.at:
        return first
    return None


def judge(robot: RobotFile, known: Known) -> dict[str, Finding]:
    """Joints of legs only: what holds an arm early is said at once, and never stored."""
    joints = {joint.name: joint for joint in robot.joint}
    off: dict[tuple[str, int], float] = {}  # by joint and side: how much later than drawn it ends
    group: dict[tuple[str, int], tuple[int, int]] = {}  # like ends: the same joint of a leg, and the same side
    for leg in robot.leg:
        for place, name in enumerate(leg.joints):
            both = None not in drawn(joints[name])
            for side, (end, stop) in enumerate(zip(drawn(joints[name]), known.stops.get(name, ()), strict=False)):
                if end is not None and stop and stop.why == "end":
                    off[name, side] = (1 if side else -1) * (stop.at - end)
                    group[name, side] = place, side if both else -1

    def usual(name: str, side: int, of: tuple[int, int]) -> float | None:
        others = [far for key, far in off.items() if group[key] == of and key[0] != name]
        return median(others) if len(others) >= OTHERS else None

    found: dict[str, Finding] = {}
    for leg in robot.leg:
        for place, name in enumerate(leg.joints):
            if name not in known.stops:
                continue
            joint, stops = joints[name], known.stops[name]
            both = None not in drawn(joint)
            compared = [usual(name, side, (place, side if both else -1)) for side in (0, 1)]
            one = _inside(joint, stops, known, name)
            shift = None
            # A drawing that is wrong for all of them is no reason to change one.
            if compared[0] is not None and compared[1] is not None and max(map(abs, compared)) <= DRAWING:  # type: ignore[arg-type]
                shift = knee_shift(joint, stops, known.scale.get(name), [far or 0.0 for far in compared])
            old = known.zeros.get(name, 0.0)
            if shift is not None and abs(shift) >= LEAST_SHIFT and abs(old + shift) <= joint.zero_within + ROUNDING:
                one = Finding(shift=min(max(old + shift, -joint.zero_within), joint.zero_within) - old)
            elif shift is None or abs(shift) >= LEAST_SHIFT:
                one = replace(one, said=(*one.said, *_ends(name, stops, one, off, compared, joint)))
            found[name] = one
    return found


def _inside(joint: Joint, stops: Ends, known: Known, name: str) -> Finding:
    """Held before the limits of the robot file: a cable, or a thing beside the robot. Twice at one place, it stays."""
    said, held, limits = list[str](), list[float | None]([None, None]), list[float | None]([None, None])
    for side, stop in enumerate(stops):
        way = 1 if side else -1
        if not stop or stop.why not in ("end", "held") or way * (joint.limits[side] - stop.at) <= 0:
            continue
        held[side] = stop.at
        was = known.before.get(name, (None, None))[side]
        text = f"It was held at {degrees(stop.at)} degrees, inside its range."
        if was is not None and abs(was - stop.at) <= SAME:
            limit = stop.at - way * BEFORE
            if way * (known.limits[name][side] - limit) > ROUNDING:
                limits[side] = limit
            text = f"It was held at {degrees(stop.at)} degrees in two checks."
        said.append(f"{text} Look whether a cable or something beside the robot holds it, then check again.")
    return Finding(tuple(said), 0.0, (limits[0], limits[1]), (held[0], held[1]))


def _ends(
    name: str, stops: Ends, one: Finding, off: Mapping[tuple[str, int], float], usual: Sequence[float | None], j: Joint
) -> list[str]:
    """Ends that are not where they should be, for a reason that nobody can tell from here."""
    said = list[str]()
    for side, stop in enumerate(stops):
        end = drawn(j)[side]
        if end is None or not stop or one.held[side] is not None:
            continue
        if stop.why == "unsure":
            said.append("Three touches found its end at different places. Is its horn loose, or did something move?")
        elif stop.why == "held":
            said.append(
                f"It was held at {degrees(stop.at)} degrees, before its end at {degrees(end)}. Look whether a cable or "
                "something beside the robot holds it, then check again."
            )
        elif stop.why == "free":
            said.append(
                f"It went to {degrees(stop.at)} degrees and met no end; drawn is {degrees(end)}. Its horn may sit on "
                "the wrong tooth."
            )
        elif stop.why == "end":
            far, than = off[name, side], usual[side]
            compared = far - than if than is not None else 0.0
            worst, beside = (far, "") if abs(far) >= abs(compared) else (compared, ", compared with the other legs")
            if abs(worst) > DRAWING:
                said.append(
                    f"It ends {abs(degrees(worst))} degrees {'early' if worst < 0 else 'late'}{beside}: at "
                    f"{degrees(stop.at)} degrees. Look whether a cable is in its way and whether its horn sits like "
                    "those of the other legs. Nothing was changed."
                )
    return said


def degrees(angle: float) -> int:
    return round(math.degrees(angle))
