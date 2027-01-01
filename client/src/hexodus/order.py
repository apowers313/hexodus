"""Walks that end by themselves: what may be asked for. The robot's walking program decides where they end."""

import math
from collections.abc import Mapping, Sequence
from typing import Literal

from hexodus.errors import OutOfLimits
from hexodus.wire.messages.guard import PERMISSION_SECONDS

LONGEST = PERMISSION_SECONDS  # of one walk; a robot may stand alone as long at most
LONGEST_STEP = 2.4  # seconds: `step_cycle` of the ROSpider. Faster walks make shorter ones

Pose = tuple[float, float, float]
Unit = Literal["meters", "radians", "steps"]


def walk_end(
    velocity: Sequence[float],
    amounts: Mapping[Unit, float | None],
    fastest: Sequence[float],
    longest: float = LONGEST,
) -> tuple[Unit, float]:
    """The unit and the amount of the one that is given: meters, radians or steps. Raises when it makes no sense.

    fastest: what the robot slows a faster walk down to. longest: seconds that the walk may take."""
    given: list[tuple[Unit, float]] = [(unit, amount) for unit, amount in amounts.items() if amount is not None]
    if len(given) != 1:
        raise ValueError(f"Say where the walk ends with one of {', '.join(amounts)}, not with {len(given)}")
    unit, amount = given[0]
    if not all(map(math.isfinite, velocity)):
        raise ValueError(f"A speed is a number, not {', '.join(f'{part:g}' for part in velocity)}")
    if not 0 < amount < math.inf:
        raise ValueError(
            f"{unit} is more than 0 and has an end, not {amount:g}. The sign of the speed is the direction"
        )
    if unit == "steps" and amount != int(amount):
        raise ValueError(f"The number of steps is whole, not {amount:g}")
    rate = walk_rate(slowed(velocity, fastest), unit)
    if not rate:
        needed = {"meters": "forward or left", "radians": "turn"}.get(unit, "forward, left or turn")
        raise ValueError(f"A walk that ends after {unit} needs a speed: give {needed}")
    most = longest * rate
    if amount > most:
        raise OutOfLimits(
            f"That is too far for one walk: at this speed at most {most:.4g} {unit}, which take "
            f"{longest / 60:g} minutes, not {amount:g}.",
            unit,
            (0.0, most),
        )
    return unit, float(amount)


def slowed(velocity: Sequence[float], fastest: Sequence[float]) -> Pose:
    """As the robot does it: slower in the same direction."""
    pairs = list(zip(velocity, fastest, strict=True))
    part = max(1.0, math.hypot(*(v / most for v, most in pairs if v and most)))
    x, y, turn = (v / part if most else 0.0 for v, most in pairs)
    return x, y, turn


def walk_rate(velocity: Sequence[float], unit: str) -> float:
    """How much of this unit a second. For steps the least."""
    x, y, turn = velocity
    if unit == "steps":
        return 1 / LONGEST_STEP if any(velocity) else 0.0
    return abs(turn) if unit == "radians" else math.hypot(x, y)


def way(velocity: Sequence[float], seconds: float) -> Pose:
    """Where a walk at even speed leads, seen from its start."""
    x, y, turn = velocity
    turned = turn * seconds
    if abs(turned) < 1e-9:
        return x * seconds, y * seconds, turned
    s, c = math.sin(turned) / turn, (1 - math.cos(turned)) / turn
    return x * s - y * c, x * c + y * s, turned


def seen_from(start: Sequence[float], end: Sequence[float]) -> Pose:
    """The second place, seen from the first."""
    dx, dy, turned = (b - a for a, b in zip(start, end, strict=True))
    c, s = math.cos(start[2]), math.sin(start[2])
    return (c * dx + s * dy, c * dy - s * dx, turned)
