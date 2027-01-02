"""Limb and gripper by themselves: straight lines, times, and what happens when the gripper closes on something."""

import math
from dataclasses import replace

import numpy as np
import pytest

from hexodus_robot.motion import JointVector, LastPlan, Limb, Observation, Plan, Wish
from hexodus_robot.motion.trial import robot_for

ROBOT, _, STANDING = robot_for("rospider")
NAMES = list(ROBOT.joints)
DT = ROBOT.round_seconds
LIMB = [i for i, joint in enumerate(ROBOT.joints.values()) if joint.group == "limb"]
GRIPPER = next(i for i, joint in enumerate(ROBOT.joints.values()) if joint.opening)
GRIP = ROBOT.joints[NAMES[GRIPPER]]
CLOSED, OPEN = GRIP.opening or (0.0, 0.0)
CLOSING = math.copysign(1.0, CLOSED - OPEN)


class Servos:
    """Joints that follow their targets at once, but the gripper no farther than a thing lets it."""

    def __init__(self, thing: float = CLOSED) -> None:
        self.limb, self.thing, self.round = Limb(ROBOT), thing, 0
        self.commanded, self.plans = STANDING.copy(), list[Plan]()
        self.commanded[GRIPPER] = OPEN

    def measured(self) -> JointVector:
        found = self.commanded.copy()
        found[GRIPPER] = min(found[GRIPPER], self.thing, key=lambda angle: angle * CLOSING)
        return found

    def go(self, wish: Wish, rounds: int, held: bool = False) -> Plan:
        for _ in range(rounds):
            self.round += 1
            t = self.round * DT
            taken = np.full(len(NAMES), t)
            now = Observation(
                self.round, t, self.commanded, self.measured(), taken, np.empty((0, 7)), LastPlan("first")
            )
            plan = self.limb.plan(now, wish, (0.1, 0.4), held=held)
            self.plans.append(plan)
            self.commanded = plan.first
        return self.plans[-1]


def wish(joints: dict[int, float], within: float = 0.1) -> Wish:
    return Wish((0, 0, 0), (math.nan, math.nan, math.nan), {NAMES[i]: angle for i, angle in joints.items()}, within)


def test_a_group_arrives_together_after_the_time_asked_for() -> None:
    servos = Servos()
    goal = {i: STANDING[i] + (0.02 if i % 2 else -0.05) for i in LIMB}
    asked = wish(goal, within=0.5)
    servos.go(asked, 7)
    assert not servos.plans[-1].done
    part = (servos.commanded[LIMB] - STANDING[LIMB]) / (np.array(list(goal.values())) - STANDING[LIMB])
    assert np.ptp(part) < 1e-9  # a straight line
    assert part[0] == pytest.approx(7 * DT / 0.5)
    assert servos.go(asked, 9).done
    assert servos.commanded[LIMB] == pytest.approx(np.array(list(goal.values())))
    assert np.array_equal(np.delete(servos.commanded, LIMB), np.delete(servos.plans[0].first, LIMB))


def test_never_faster_than_a_joint_and_never_outside_its_limits() -> None:
    servos, rng = Servos(), np.random.default_rng(3)
    for _ in range(100):
        goal = {i: float(rng.uniform(-3, 3)) for i in (*LIMB, GRIPPER)}
        before = servos.commanded
        plan = servos.go(wish(goal, float(rng.uniform(0.033, 0.5))), 1)
        servos.go(wish(goal), int(rng.integers(1, 20)))
        speed = np.array([joint.speed for joint in ROBOT.joints.values()])
        assert (np.abs(plan.first - before) <= speed * DT).all()
        assert (np.abs(plan.second - plan.first) <= speed * DT).all()
    low, high = np.array([joint.limits for joint in ROBOT.joints.values()]).T
    rows = np.array([plan.second for plan in servos.plans])
    assert ((rows >= low - 1e-9) & (rows <= high + 1e-9)).all()


def test_a_gripper_that_nobody_looks_after_only_squeezes() -> None:
    """The ending goes back to the last reading and the squeeze, for the thing may be touched already."""
    servos = Servos(OPEN + 0.4 * (CLOSED - OPEN))
    for _ in range(60):
        plan = servos.go(wish({GRIPPER: CLOSED}), 1)
        ahead = (plan.ending[-1].joints[GRIPPER] - servos.measured()[GRIPPER]) * CLOSING
        assert ahead < GRIP.squeeze + 0.011


def test_a_plan_ends_at_its_second_target() -> None:
    plan = Servos().go(wish({LIMB[0]: STANDING[LIMB[0]] + 0.5}), 1)
    assert [point.seconds for point in plan.ending] == [0.1, 0.4]
    assert all(np.array_equal(point.joints, plan.second) for point in plan.ending)


def test_the_gripper_holds_what_it_closes_on_and_opens_again() -> None:
    thing = OPEN + 0.4 * (CLOSED - OPEN)
    servos = Servos(thing)
    plan = servos.go(wish({GRIPPER: CLOSED}), 60)
    assert plan.gripped
    assert plan.done
    assert (servos.commanded[GRIPPER] - thing) * CLOSING == pytest.approx(GRIP.squeeze)
    # The target never ran far ahead: the guard would call the joint blocked.
    ahead = max((plan.first[GRIPPER] - thing) * CLOSING for plan in servos.plans)
    assert ahead < 0.17
    plan = servos.go(wish({GRIPPER: OPEN}), 60)
    assert plan.done
    assert not plan.gripped
    assert servos.commanded[GRIPPER] == pytest.approx(OPEN)


def test_the_gripper_closes_on_when_the_thing_gives_way_at_once() -> None:
    servos = Servos(OPEN + 0.4 * (CLOSED - OPEN))
    while not servos.go(wish({GRIPPER: CLOSED}), 1).gripped:
        assert servos.round < 100
    servos.thing = OPEN + 0.5 * (CLOSED - OPEN)  # soft
    assert servos.go(wish({GRIPPER: CLOSED}), 60).gripped
    assert (servos.commanded[GRIPPER] - servos.thing) * CLOSING == pytest.approx(GRIP.squeeze)


@pytest.mark.parametrize(
    "order", [CLOSED, OPEN + 0.6 * (CLOSED - OPEN)]
)  # the page's target ends a little past the thing
def test_the_gripper_stays_when_the_thing_slips_out_until_it_gets_an_order(order: float) -> None:
    """Every wish names the angle asked for last. A walk or a pose, however much later, closed the jaws on a finger."""
    servos = Servos(OPEN + 0.4 * (CLOSED - OPEN))
    assert servos.go(wish({GRIPPER: order}), 60).gripped
    held = servos.commanded[GRIPPER]
    servos.thing = CLOSED
    assert not servos.go(wish({GRIPPER: order}), 60).gripped
    other = {GRIPPER: order, LIMB[0]: STANDING[LIMB[0]] + 0.3}  # an order for the arm
    assert servos.go(wish(other, 0.3), 60).done
    assert servos.commanded[LIMB[0]] == pytest.approx(STANDING[LIMB[0]] + 0.3)
    assert servos.commanded[GRIPPER] == held
    servos.go(wish(other | {GRIPPER: (held + CLOSED) / 2}), 2)  # an order for the gripper: as gripper() sends it
    assert servos.go(wish(other | {GRIPPER: CLOSED}), 60).done
    assert servos.commanded[GRIPPER] == pytest.approx(CLOSED)


def test_empty_jaws_that_were_pressed_apart_do_not_close_again() -> None:
    servos = Servos()
    servos.go(wish({GRIPPER: CLOSED}), 60)
    servos.thing = CLOSED + 0.2 * (OPEN - CLOSED)  # a finger
    assert servos.go(wish({GRIPPER: CLOSED}), 60).gripped
    yielded = servos.commanded[GRIPPER]
    assert (yielded - servos.thing) * CLOSING == pytest.approx(GRIP.squeeze)
    servos.thing = CLOSED
    assert not servos.go(wish({GRIPPER: CLOSED}), 60).gripped
    assert servos.commanded[GRIPPER] == yielded


def test_the_gripper_closes_slower_than_it_opens() -> None:
    servos = Servos()
    servos.go(wish({GRIPPER: CLOSED}), 5)
    assert abs(servos.commanded[GRIPPER] - OPEN) <= 5 * 1.0 * DT + 1e-9
    servos.go(wish({GRIPPER: CLOSED}), 60)
    servos.go(wish({GRIPPER: OPEN}), 5)
    assert abs(servos.commanded[GRIPPER] - CLOSED) > 5 * 1.5 * DT


def test_the_gripper_closes_on_nothing() -> None:
    servos = Servos()
    plan = servos.go(wish({GRIPPER: CLOSED}), 60)
    assert plan.done
    assert not plan.gripped
    assert servos.commanded[GRIPPER] == pytest.approx(CLOSED)


def test_measurements_may_be_missing() -> None:
    limb = Limb(ROBOT)
    empty = np.full(len(NAMES), np.nan)
    now = Observation(1, 1.0, STANDING, empty, empty, np.empty((0, 7)), LastPlan("none"))
    for _ in range(40):
        plan = limb.plan(now, wish({GRIPPER: OPEN, LIMB[0]: 0.3}), (0.1, 0.2))
        now = replace(now, round=now.round + 1, t=now.t + DT, commanded=plan.first)
    assert now.commanded[GRIPPER] == pytest.approx(OPEN)
    assert now.commanded[LIMB[0]] == pytest.approx(0.3)


def test_what_it_missed_while_it_was_held_it_catches_up_gently_and_once() -> None:
    """A program goes on leading the limb while a walk ends. All joints of the limb do the same."""
    servos, lead = Servos(), math.radians(15) * DT
    places = list[JointVector]()
    low, high = np.array([joint.limits for joint in ROBOT.joints.values()]).T
    way = np.where(high - STANDING > STANDING - low, 1.0, -1.0)  # where there is room

    def follow(rounds: int, by: float, held: bool = False) -> None:
        nonlocal at
        for _ in range(rounds):
            at += by
            servos.go(wish({i: STANDING[i] + way[i] * at for i in LIMB}), 1, held=held)
            places.append(((servos.commanded - STANDING) * way)[LIMB])

    at = 0.0
    follow(30, lead)
    stood = places[-1]
    follow(15, lead, held=True)
    assert (np.array(places[30:]) == stood).all()
    follow(60, lead)
    steps = np.diff(np.array(places[44:]), axis=0) / DT
    assert steps.max() <= math.radians(15) + 0.35 + 1e-9 and steps.min() >= 0  # 0.35 rad/s: gentle for every joint
    assert places[-1] == pytest.approx(at, abs=3.1 * lead)  # no farther behind than before it was held
    follow(1, 0.3)
    follow(20, 0.0)
    assert np.diff(np.array(places[104:]), axis=0).max() / DT > 1.0  # a fast order is followed fast again
    assert places[-1] == pytest.approx(at) and servos.plans[-1].done


def test_at_once_ends_the_catching_up() -> None:
    servos = Servos()
    goal = wish({i: STANDING[i] + 0.1 for i in LIMB}, DT)
    servos.go(goal, 3, held=True)
    servos.limb.at_once()
    assert servos.go(goal, 3).done
