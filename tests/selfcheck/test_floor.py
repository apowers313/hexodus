"""Does the floor name the leg servo that is mounted on the wrong tooth?"""

import itertools

import numpy as np
import pytest

from hexodus_robot.motion.geometry import Array, Legs
from hexodus_robot.motion.trial import robot_for
from hexodus_robot.selfcheck.floor import TOOTH, Touch, judge

ROBOT, _, STANDING = robot_for("rospider")
LEGS = Legs(ROBOT)
HOME: Array = STANDING[LEGS.joints]


def touches(wrong: tuple[int, int, float] | None, rough: float, seed: int = 0) -> list[Touch]:
    """The body hangs level at its height; every foot is let down to a floor that is rough by so many meters."""
    rng, found = np.random.default_rng(seed), list[Touch]()
    for out in (0.0, -0.06):
        feet = LEGS.feet(HOME)
        away = feet[:, :2] - LEGS.hip[:, :2]
        feet[:, :2] += out * away / np.hypot(away[:, 0], away[:, 1])[:, None]
        for leg in range(6):
            stand = LEGS.feet(HOME)
            stand[leg] = feet[leg]
            stand[:, 2] += rng.normal(0, rough, 6) if rough else 0
            angles = LEGS.angles(stand)
            if wrong:
                angles[wrong[0], wrong[1]] -= wrong[2]
            found.append(Touch(leg, angles, out < 0))
    return found


@pytest.mark.parametrize("seed", range(60))
def test_a_good_robot_on_an_ordinary_floor(seed: int) -> None:
    assert judge(LEGS, touches(None, 0.0015, seed)).leg == -1


@pytest.mark.parametrize("leg", range(6))
def test_a_leg_that_does_not_reach_the_second_place_is_still_named_right(leg: int) -> None:
    for seed in range(6):
        seen = [t for t in touches((leg, 1, TOOTH), 0.002, seed) if not (t.near and t.leg == leg)]
        found = judge(LEGS, seen)
        assert (found.leg, found.joint) == (leg, 1)


@pytest.mark.parametrize("missing", [leg for leg in range(6) if leg not in (0, 1)])
def test_one_leg_may_be_missing(missing: int) -> None:
    seen = [touch for touch in touches((1, 2, TOOTH), 0.001) if touch.leg != missing]
    found = judge(LEGS, seen)
    assert (found.leg, found.joint) == (1, 2)
    assert found.teeth in (0, 1)  # it may not know which way, and says so


def test_what_all_feet_have_in_common_is_no_fault() -> None:
    """Each foot is noticed only when it has pushed 5 mm deep."""
    pushed = list[Touch]()
    for touch in touches(None, 0):
        feet = LEGS.feet(touch.angles)
        feet[touch.leg, 2] -= 0 if touch.near else 0.005
        pushed.append(Touch(touch.leg, LEGS.angles(feet), touch.near))
    assert judge(LEGS, pushed).away < 1e-6


@pytest.mark.parametrize("leg", range(6))
@pytest.mark.parametrize("teeth", [-1, 1])
def test_an_upper_leg_one_tooth_off(leg: int, teeth: int) -> None:
    for seed in range(3):
        found = judge(LEGS, touches((leg, 1, teeth * TOOTH), 0.001, seed))
        assert (found.leg, found.joint, found.teeth) == (leg, 1, teeth)


def test_a_knee_one_tooth_off_is_mostly_found_and_never_put_on_another_servo() -> None:
    """A knee moves its foot up and down by little, so the floor cannot show each one."""
    named = list[bool]()
    for leg, teeth, seed in itertools.product(range(6), (-1, 1), range(6)):
        found = judge(LEGS, touches((leg, 2, teeth * TOOTH), 0.001, seed))
        named.append(found.leg >= 0)
        if found.leg >= 0:
            assert (found.leg, found.joint) == (leg, 2)
            assert found.teeth in (0, teeth)
    assert sum(named) >= 0.9 * len(named)
