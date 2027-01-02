"""What the floor says about the legs: is a servo mounted on the wrong tooth?

Each foot in turn is let down until it meets the floor, once where it stands and once nearer to the body. The servos
then say where they are, and the drawing where that puts the feet. On a flat floor all feet lie in one plane. If they
do not, we ask which single horn, moved by one tooth, would put them there.
"""

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from hexodus_robot.motion.geometry import Array, Legs

TOOTH = 2 * math.pi / 25  # radians: the output shaft of these servos has 25 teeth
TRIED = TOOTH * np.array([-1.0, 1.0])  # not two: a knee two teeth off looks like an upper leg one tooth off
LEAST_AWAY = 0.008  # meters, root of the sum of squares over all touches: below this the feet agree
EXPLAINS = 0.6  # what is left must be less than this part, or a single joint is not the reason
UNSURE = 1.5  # the other way must leave so many times more, or nobody knows which way the horn is off
MIDDLE = 0.02  # meters
NOWHERE = 0.05  # meters, for a stand that is impossible


@dataclass(frozen=True)
class Touch:
    """One foot has just met the floor."""

    leg: int
    angles: Array  # legs x 3, measured
    near: bool = False  # nearer to the body than it stands


@dataclass(frozen=True)
class Verdict:
    away: float  # meters: how badly the feet disagree
    leg: int = -1  # -1: no single joint explains it
    joint: int = 0  # 1 upper, 2 lower. A hip turns the foot along the floor, so nothing of it shows here
    teeth: int = 0  # that the joint is really farther than its servo says. 0: nobody can say which way


def _heights(feet: Array, leg: int) -> Array:
    """How far above the floor this foot is. feet: n x legs x 3, in the body.

    The floor is the plane through three of the other feet that has none of the others below it, and the middle of the
    body above their triangle. So a leg that is too short may hang in the air, and one that is too long tips the body.
    Where the middle of the weight is, is known to MIDDLE only. Near an edge the body may stand on either
    side of it; then the side counts that puts the foot nearer to the floor.
    """
    others = [i for i in range(feet.shape[1]) if i != leg]
    # All at once, n x trios x 3: one by one it takes ten times as long, and the page waits for the same processor.
    a, b, c = (feet[:, list(corner)] for corner in zip(*itertools.combinations(others, 3), strict=True))
    up = np.cross(b - a, c - a)
    turn = np.sign(up[..., 2])
    up = up * turn[..., None]
    up = up / np.maximum(np.linalg.norm(up, axis=2, keepdims=True), 1e-9)
    above = np.einsum("ntij,ntj->nti", feet[:, None] - a[:, :, None], up)
    inside = np.full(turn.shape, math.inf)  # way from the middle of the body to the nearest edge, from above
    for p, q in ((a, b), (b, c), (c, a)):
        edge = q - p
        way = (edge[..., 0] * -p[..., 1] - edge[..., 1] * -p[..., 0]) * turn
        inside = np.minimum(inside, way / np.maximum(np.hypot(edge[..., 0], edge[..., 1]), 1e-9))
    fits = (above[..., others].min(2) > -1e-4) & (inside > -MIDDLE)
    height = np.where(fits, above[..., leg], NOWHERE)
    height = height[np.arange(len(feet)), np.abs(height).argmin(1)]
    return np.where(np.abs(height) < NOWHERE, height, NOWHERE)


def judge(legs: Legs, touches: Sequence[Touch]) -> Verdict:
    """Needs touches of several legs; with none the feet agree."""

    def away(leg: int, joint: int, angles: Array) -> Array:
        """What the feet disagree about.

        Each foot pushes a little before it is noticed (5 mm in the simulator where it stands). All feet
        have that in common, so it is taken away: it says nothing about one servo.
        """
        total = np.zeros(len(angles))
        for near in (False, True):
            heights = list[Array]()
            for touch in touches:
                if touch.near == near:
                    tried = np.repeat(touch.angles[None], len(angles), 0)
                    tried[:, leg, joint] += angles
                    heights.append(_heights(legs.feet(tried), touch.leg))
            if heights:
                total += np.var(heights, axis=0) * len(heights)
        return np.sqrt(total)

    now = float(away(0, 0, np.zeros(1))[0])
    if now < LEAST_AWAY:
        return Verdict(now)
    tries = [(away(leg, joint, TRIED), leg, joint) for leg in range(len(legs.hip)) for joint in (1, 2)]
    left, leg, joint = min(tries, key=lambda one: float(one[0].min()))
    if left.min() > EXPLAINS * now:
        return Verdict(now)
    down, up = float(left[0]), float(left[1])
    if max(down, up) < UNSURE * min(down, up):
        return Verdict(now, leg, joint)
    return Verdict(now, leg, joint, 1 if up < down else -1)
