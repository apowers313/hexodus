"""Walks that end by themselves, after a way, an angle or a number of steps: what the program adds to any gait."""

import dataclasses
import math

import numpy as np
import pytest

from rospider_os.motion import LastPlan, MotionSettings, Observation, Plan, Until, Wish, legged
from rospider_os.motion.geometry import Legs, from_body, pose_over
from rospider_os.motion.order import Order
from rospider_os.motion.trial import Trial, robot_for
from rospider_os.robotfile import RobotDescription

ROBOT, OWN, STANDING = robot_for("rospider")
DT = ROBOT.round_seconds
FOREVER = 3000  # rounds: only ends a hang
KEEP = (math.nan, math.nan, math.nan)


class Ordered:
    """The gait as the walking program runs it."""

    gait: type = legged.Body

    def __init__(self, robot: RobotDescription, settings: MotionSettings) -> None:
        self._body, self.order = self.gait(robot, settings), Order(robot)

    def reset(self, now: Observation) -> None:
        self._body.reset(now)
        self.order.reset()

    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
        plan = self._body.plan(now, self.order.wish(now, wish), end_by)
        self.order.planned(now, plan)
        return plan


def trial(body: type[Ordered] = Ordered) -> tuple[Trial, Order]:
    test = Trial(body, ROBOT, OWN, STANDING, 0)
    assert isinstance(test.body, Ordered)
    test.go(test.still(), 1)  # way() begins at the first round
    return test, test.body.order


def walk(test: Trial, order: Order, velocity: tuple[float, float, float], until: Until) -> None:
    wish = dataclasses.replace(test.still(), velocity=velocity, until=until, pose=KEEP)
    for _ in range(FOREVER):
        test.go(wish, 1)
        if order.done:
            assert test.go(wish, 1).done  # for the guard as well
            return
    pytest.fail("the walk has no end")


AHEAD, LEFT, ROUND = (0.15, 0.0, 0.0), (0.0, 0.1, 0.0), (0.0, 0.0, 0.5)


@pytest.mark.parametrize("amount", [0.02, 0.1, 0.5])
@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("velocity", [AHEAD, LEFT, (0.05, 0.0, 0.0), (0.08, 0.05, 0.0)])
def test_a_distance_is_where_the_feet_took_the_body(
    velocity: tuple[float, float, float], sign: int, amount: float
) -> None:
    """Speeding up, slowing down and the feet that come down last are in it: right to half a round of walking."""
    test, order = trial()
    x, y, turn = (sign * part for part in velocity)
    walk(test, order, (x, y, turn), Until(1, "meters", amount))
    speed = math.hypot(x, y)
    assert order.reached
    assert order.gone == pytest.approx(amount, abs=speed * DT / 2 + 1e-3)
    ways = test.way()
    assert np.hypot(*ways[:2]) == pytest.approx(order.gone, abs=0.002)
    assert ways[:2] @ [x, y] / speed == pytest.approx(order.gone, abs=0.002)  # in that direction
    assert test.estimated() == pytest.approx(ways, abs=0.004)
    test.look()


@pytest.mark.parametrize("amount", [0.2, math.pi / 2, math.pi * 2])
@pytest.mark.parametrize("turn", [0.5, -0.5, 0.2])
def test_an_angle(turn: float, amount: float) -> None:
    test, order = trial()
    walk(test, order, (0.0, 0.0, turn), Until(1, "radians", amount))
    assert order.reached
    assert order.gone == pytest.approx(amount, abs=abs(turn) * DT / 2 + 1e-3)
    assert test.way()[2] * math.copysign(1, turn) == pytest.approx(order.gone, abs=0.01)
    assert np.hypot(*test.way()[:2]) < 0.01


def lifted(test: Trial) -> list[int]:
    """How often each foot was in the air."""
    legs = Legs(ROBOT)
    high = list[np.ndarray]()
    for row in test.rows:
        feet = legs.feet(row[legs.joints])
        level = from_body(feet, pose_over(feet[feet[:, 2] < feet[:, 2].min() + 0.004]))
        high.append(level[:, 2] > 0.002)
    up = np.array(high)
    return (up[1:] & ~up[:-1]).sum(0).tolist()


@pytest.mark.parametrize("steps", [1, 2, 5])
@pytest.mark.parametrize(
    "velocity",
    [AHEAD, (-0.15, 0.0, 0.0), LEFT, ROUND, (0.0, 0.0, -0.5), (0.02, 0.0, 0.0), (0.06, 0.0, 0.0), (0.05, 0.03, 0.2)],
)
def test_every_leg_moves_once_a_step(velocity: tuple[float, float, float], steps: int) -> None:
    test, order = trial()
    walk(test, order, velocity, Until(1, "steps", steps))
    assert (order.reached, order.gone) == (True, steps)
    assert lifted(test) == [steps] * 6
    assert test.estimated() == pytest.approx(test.way(), abs=0.005)
    test.look()


def test_the_next_order_is_a_new_walk() -> None:
    test, order = trial()
    for until in (Until(1, "meters", 0.1), Until(2, "meters", 0.1), Until(3, "steps", 2), Until(4, "steps", 2)):
        for kept in (test.rows, test.plans, test.centers):
            kept.clear()
        test.go(test.still(), 1)
        walk(test, order, AHEAD, until)
        assert order.reached
        if until.unit == "steps":
            assert lifted(test) == [2] * 6
        else:
            assert test.way()[0] == pytest.approx(0.1, abs=0.005)


@pytest.mark.parametrize("velocity", [AHEAD, (0.06, 0.0, 0.0), ROUND])
@pytest.mark.parametrize("walked", range(20, 60, 3))  # rounds: some feet are in the air, others down
def test_an_order_in_steps_while_the_robot_already_walks(velocity: tuple[float, float, float], walked: int) -> None:
    test, order = trial()
    test.go(dataclasses.replace(test.still(), velocity=velocity, pose=KEEP), walked)
    wish = dataclasses.replace(test.still(), velocity=velocity, until=Until(1, "steps", 2), pose=KEEP)
    gone = [0.0]
    while not order.done:
        assert len(gone) < FOREVER, "the walk has no end"
        test.go(wish, 1)
        gone.append(order.gone)
    assert gone == sorted(gone)  # the message for the guard takes none below 0
    assert (order.reached, order.gone) == (True, 2)


def test_what_the_guard_did_with_late_and_refused_plans_counts() -> None:
    test, order = trial()
    wish = dataclasses.replace(test.still(), velocity=AHEAD, until=Until(1, "meters", 0.5), pose=KEEP)
    for i in range(FOREVER):
        held = test.plans[-1]
        plan = test.ask(wish)
        if i % 9 == 8:
            test.use(held.second, LastPlan(("second", "refused")[i % 2]))
        else:
            test.use(plan.first, LastPlan("first"))
        if order.done:
            break
    assert order.reached
    assert test.way()[0] == pytest.approx(0.5, abs=0.02)


def test_an_order_that_the_guard_ends_says_how_far_it_came() -> None:
    """As after ten seconds of the assistant: the speed is taken away, and the order stays."""
    test, order = trial()
    until = Until(1, "meters", 0.5)
    wish = dataclasses.replace(test.still(), velocity=AHEAD, until=until, pose=KEEP)
    test.go(wish, 40)
    walk(test, order, (0.0, 0.0, 0.0), until)
    assert not order.reached
    assert order.gone == pytest.approx(test.way()[0], abs=0.002)
    assert 0.1 < order.gone < 0.25


class Stands(legged.Body):
    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
        return super().plan(now, dataclasses.replace(wish, velocity=(0.0, 0.0, 0.0)), end_by)


class DoesNotCount(legged.Body):
    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
        plan = super().plan(now, dataclasses.replace(wish, until=None), end_by)
        return dataclasses.replace(plan, steps=None)


@pytest.mark.parametrize(("gait", "unit"), [(Stands, "meters"), (Stands, "steps"), (DoesNotCount, "steps")])
def test_a_gait_that_cannot_do_it_ends_the_order(gait: type[legged.Body], unit: str) -> None:
    body = type("Own", (Ordered,), {"gait": gait})
    test, order = trial(body)
    walk(test, order, AHEAD, Until(1, "steps" if unit == "steps" else "meters", 3))
    assert not order.reached


def test_an_order_that_leads_nowhere_ends() -> None:
    test, order = trial()
    walk(test, order, AHEAD, Until(1, "radians", 1.0))
    assert not order.reached
