"""Our gait: how far it walks, that it can end at every moment, and what the guard may do to it."""

import dataclasses
import math
import random
import sys
import tracemalloc
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pytest
from parts import without

from hexodus_robot.motion import LastPlan, Observation, Plan, Wish, legged
from hexodus_robot.motion.geometry import Legs, from_body, pose_over, tilt
from hexodus_robot.motion.limb import Limb
from hexodus_robot.motion.trial import GaitFailed, Trial, carried, robot_for, sliding

ROBOT, OWN, STANDING = robot_for("rospider")
DT = ROBOT.round_seconds
KEEP = (math.nan, math.nan, math.nan)


def trial(seed: int = 0) -> Trial:
    return Trial(legged.Body, ROBOT, OWN, STANDING, seed)


def walking(test: Trial, *velocity: float, pose: tuple[float, float, float] = KEEP) -> Wish:
    x, y, turn = velocity
    return dataclasses.replace(test.still(), velocity=(x, y, turn), pose=pose)


@pytest.mark.parametrize(
    "velocity",
    [(0.15, 0, 0), (-0.15, 0, 0), (0, 0.1, 0), (0, -0.1, 0), (0, 0, 0.5), (0, 0, -0.5), (0.05, 0, 0), (0.02, 0, 0)],
)
def test_it_goes_where_it_is_told(velocity: tuple[float, float, float]) -> None:
    test = trial()
    test.go(walking(test, *velocity), round(5 / DT))
    test.look()
    estimate = sum((np.array(plan.velocity_estimate) for plan in test.plans), np.zeros(3)) * DT
    i = int(np.argmax(np.abs(velocity)))
    assert 4.2 < estimate[i] / velocity[i] < 5.001  # seconds: the start takes a little
    assert test.way() == pytest.approx(test.estimated(), abs=0.005)


def test_it_says_how_fast_it_will_walk_and_does_that() -> None:
    """The page draws the way of the next seconds from it."""
    test = trial()
    test.go(walking(test, 0, 0, 0), 5)
    assert test.plans[-1].aims is None
    for asked in [(0.075, 0.0, 0.0), (0.106, 0.0, 0.354), (0.08, 0.05, 0.3)]:
        test.go(walking(test, *asked), 90)
        aims = np.array(test.plans[-1].aims)
        part = aims / np.where(np.array(asked) > 0, asked, 1)
        assert np.ptp(part[np.array(asked) > 0]) < 1e-6  # slower, but on the same circle
        test.go(walking(test, *asked), 90)
        assert np.mean([plan.velocity_estimate for plan in test.plans[-90:]], 0) == pytest.approx(aims, rel=0.05)


def test_it_starts_and_brakes_gently() -> None:
    test = trial()
    test.go(walking(test, 0.15, 0, 0), 60)
    test.go(walking(test, -0.15, 0, 0), 60)
    speeds = np.array([plan.velocity_estimate[0] for plan in test.plans])
    assert np.abs(np.diff(speeds)).max() <= 0.8 * DT + 1e-9


@pytest.mark.parametrize("velocity", [(0, 0.04, 0), (0, -0.05, 0), (0, 0.1, 0), (0.07, -0.006, 0)])
def test_a_walk_never_breaks_off_by_itself(velocity: tuple[float, float, float]) -> None:
    """On a robot, 2027-01-02, it halted twice within three seconds of a start. The knee of a foot that came back from
    farther away than in a steady walk would have needed a few percent more speed than it may have."""
    test, rng = trial(), np.random.default_rng(1)
    for _ in range(10):  # each from where the one before has left the feet
        ramp, rounds = int(rng.integers(1, 20)), int(rng.integers(60, 200))
        for i in range(rounds):  # as a thumb pushes a joystick
            part = min(1.0, (i + 1) / ramp)
            test.go(walking(test, *(part * v for v in velocity)), 1)
        assert all(plan.aims for plan in test.plans[-rounds:])  # it goes on with its steps
        test.go(walking(test, 0, 0, 0), 20)
    test.look()


def test_the_arm_goes_on_once_a_round_however_many_ways_the_legs_try(monkeypatch: pytest.MonkeyPatch) -> None:
    """It catches up a little with each of its plans: with one for each try it was faster than it may be."""
    test, rng, plan, planned = trial(), np.random.default_rng(1), Limb.plan, list[int]()

    def counted(limb: Limb, now: Observation, wish: Wish, ending: Sequence[float], *, held: bool = False) -> Plan:
        if not held:
            planned.append(now.round)
        return plan(limb, now, wish, ending, held=held)

    monkeypatch.setattr(Limb, "plan", counted)
    for _ in range(5):  # to the side, where many rounds after a start need more than one try
        test.go(walking(test, 0, 0.1, 0), int(rng.integers(60, 200)))
        test.go(walking(test, 0, 0, 0), 20)
    assert len(planned) == len(set(planned)) > 300


def test_the_owners_speed_is_the_limit() -> None:
    own = dataclasses.replace(OWN, walk_speed=0.06)
    test = Trial(legged.Body, ROBOT, own, STANDING, 0)
    test.go(walking(test, 0.15, 0.1, 0), 90)
    speeds = np.array([plan.velocity_estimate for plan in test.plans])
    assert np.hypot(speeds[:, 0], speeds[:, 1]).max() == pytest.approx(0.06, abs=1e-6)


@pytest.mark.parametrize("velocity", [(0.15, 0, 0), (0.03, 0, 0), (0, 0.1, 0.0), (0, 0, 0.5)])
def test_a_stop_at_every_moment_of_a_step(velocity: tuple[float, float, float]) -> None:
    """The guard gives as long as the last ending: then all feet are down, though the wish still says walk."""
    legs = Legs(ROBOT)
    for rounds in range(1, 90):
        test = trial(rounds)
        wish = walking(test, *velocity)
        test.go(wish, rounds)
        assert test.plans[-1].ending[-1].seconds < 0.5
        test.stop(wish)
        feet = legs.feet(test.commanded[legs.joints])
        height, roll, pitch = pose_over(feet)
        assert np.abs((feet @ tilt(roll, pitch).T)[:, 2] + height).max() < 1e-3
        test.look()


def test_a_stop_at_every_moment_of_closing_on_a_thing() -> None:
    """Whoever ends the movement, the target stays so near to the thing that the guard does not call it blocked."""
    name, grip = next((name, joint) for name, joint in ROBOT.joints.items() if joint.opening)
    i, (closed, opened) = list(ROBOT.joints).index(name), grip.opening or (0.0, 0.0)
    closing, thing = math.copysign(1.0, closed - opened), opened + 0.4 * (closed - opened)
    squeezed = 0
    for velocity in ((0.0, 0.0, 0.0), (0.1, 0.0, 0.0)):
        for rounds in range(1, 45):
            standing = STANDING.copy()
            standing[i] = opened
            test = Trial(legged.Body, ROBOT, OWN, standing, rounds, {i: thing})
            wish = walking(test, *velocity)
            wish = dataclasses.replace(wish, joints={**wish.joints, name: closed})
            test.go(wish, rounds)
            held = test.plans[-1].ending[-1].joints[i]
            test.stop(wish)
            for target in (held, test.commanded[i]):
                assert (target - thing) * closing < grip.squeeze + 0.011
            squeezed += (test.commanded[i] - thing) * closing > grip.squeeze - 0.011
    assert squeezed > 40


@pytest.mark.parametrize("velocity", [(0.0, 0.0, 0.0), (0.1, 0.0, 0.0)])
def test_a_gripper_found_too_far_open_closes_and_stops_nothing_else(velocity: tuple[float, float, float]) -> None:
    name, grip = next((name, joint) for name, joint in ROBOT.joints.items() if joint.opening)
    i, (closed, opened) = list(ROBOT.joints).index(name), grip.opening or (0.0, 0.0)
    standing = STANDING.copy()
    standing[i] = found = opened + 0.4 * (opened - closed)
    test = Trial(legged.Body, ROBOT, OWN, standing, 0)
    wish = walking(test, *velocity)
    test.go(wish, 60)  # it only walks, or only something else was asked for
    assert test.commanded[i] == pytest.approx(opened, abs=1e-4)
    test.go(dataclasses.replace(wish, joints={**wish.joints, name: closed}), 90)
    assert test.commanded[i] == pytest.approx(closed, abs=1e-4)
    way = np.array([found, *(row[i] for row in test.rows)])
    assert (np.diff(way) * np.sign(closed - opened) >= 0).all()
    assert test.estimated()[0] >= 3 * velocity[0]


def test_after_an_ending_it_is_at_rest_within_half_a_second() -> None:
    test = trial()
    test.go(walking(test, 0.15, 0, 0), 77)
    still = dataclasses.replace(test.still(), pose=KEEP)
    assert not test.plans[-1].done
    test.go(still, round(0.5 / DT))
    assert np.abs(np.diff(np.array(test.rows[-3:]), axis=0)).max() < 1e-4
    assert test.go(still, 1).done


def test_the_same_calls_give_the_same_plans() -> None:
    first, second = trial(5), trial(6)
    second.go(walking(second, 0.1, 0.05, 0.3), 40)  # another past
    second.commanded, second.measured, second.round = first.commanded.copy(), first.measured.copy(), first.round
    second.body.reset(second.observation())
    first.measured = second.measured = STANDING.copy()
    for test in (first, second):
        test.plans.clear()
        test.use(STANDING, LastPlan("first"))
        test.go(walking(test, 0.12, 0, 0.2), 80)
    for a, b in zip(first.plans, second.plans, strict=True):
        assert np.array_equal(a.first, b.first)
        assert np.array_equal(a.ending[-1].joints, b.ending[-1].joints)


def test_a_pose_is_kept_reached_or_brought_near() -> None:
    test = trial()
    legs = Legs(ROBOT)
    at_first = pose_over(legs.feet(test.commanded[legs.joints]))
    assert test.go(test.still(), 1).done  # nothing was asked for
    plan = test.go(dataclasses.replace(test.still(), pose=(0.10, 0.1, -0.05)), round(3 / DT))
    assert plan.done
    assert pose_over(legs.feet(test.commanded[legs.joints])) == pytest.approx((0.10, 0.1, -0.05), abs=1e-3)
    assert at_first == pytest.approx((ROBOT.pose_limits["height"][0] + 0.03, 0, 0), abs=0.02)
    test.look()


def test_a_walk_changes_only_a_strongly_tilted_pose_and_toward_the_middle() -> None:
    """The page keeps the hand off the floor by this: `sinks` in page/src/robot/hand.ts, with its KEPT."""
    legs, (low, high) = Legs(ROBOT), ROBOT.pose_limits["height"]
    changed = 0
    for height in (low, (low + high) / 2, high):
        for roll, pitch in ((0, 0), (0, -0.05), (0, 0.1), (0.1, 0), (0.05, 0.05), (0, -0.1), (0, 0.15), (0.15, -0.15)):
            test = trial()
            test.go(dataclasses.replace(test.still(), pose=(height, roll, pitch)), round(5 / DT))
            asked = np.array(pose_over(legs.feet(test.commanded[legs.joints])))
            for velocity in ((0.15, 0, 0), (0, 0, 0.5)):
                walker = Trial(legged.Body, ROBOT, OWN, test.commanded.copy(), 0)
                wish = dataclasses.replace(walking(walker, *velocity), pose=(height, roll, pitch))
                walker.go(wish, round(3 / DT))
                walker.stop(wish)
                walked = np.array(pose_over(legs.feet(walker.commanded[legs.joints])))
                assert walked[0] > min(asked[0], (low + high) / 2) - 2e-3
                if abs(roll) + max(pitch, -2 * pitch) < 0.101:
                    assert walked[1:] == pytest.approx(asked[1:], abs=5e-3)
                    assert walked[0] > asked[0] - 2e-3
                else:  # toward level, never past it
                    assert (walked[1:] * np.sign(asked[1:]) > -2e-3).all()
                    assert (np.abs(walked[1:]) < np.abs(asked[1:]) + 2e-3).all()
                    changed += np.abs(walked - asked).max() > 0.01
    assert changed > 6


def test_the_limb_moves_while_it_walks() -> None:
    test = trial()
    name = next(name for name, joint in ROBOT.joints.items() if joint.group == "limb")
    wish = walking(test, 0.1, 0, 0)
    wish = dataclasses.replace(wish, joints={**wish.joints, name: 0.4})
    plan = test.go(wish, 60)
    assert test.commanded[list(ROBOT.joints).index(name)] == pytest.approx(0.4)
    assert plan.velocity_estimate[0] > 0.05
    assert not plan.done


def test_the_limb_waits_while_feet_come_down() -> None:
    """Moving on, it could take the center of mass away from the feet that carry the robot."""
    test = trial()
    name = next(name for name, joint in ROBOT.joints.items() if joint.group == "limb")
    i = list(ROBOT.joints).index(name)
    test.go(walking(test, 0.15, 0, 0), 40)
    still = dataclasses.replace(test.still(), pose=KEEP)
    wish = dataclasses.replace(still, joints={**still.joints, name: 1.0})
    legs = Legs(ROBOT)
    limb, high = list[float](), list[float]()
    for _ in range(120):
        limb.append(test.commanded[i])
        test.go(wish, 1)
        high.append(float(np.ptp(legs.feet(test.commanded[legs.joints])[:, 2])))
    waits = np.flatnonzero(np.array(high) > 0.001)
    assert len(waits) > 3
    assert np.ptp(np.array(limb)[waits]) == 0
    assert test.plans[-1].done
    assert limb[-1] == pytest.approx(1.0)


def test_refused_plans_change_nothing_for_long() -> None:
    """The guard refuses a plan and plays the one before; the gait goes on from there."""
    test = trial()
    wish = walking(test, 0.1, 0, 0)
    test.go(wish, 50)
    for _ in range(10):
        held = test.plans[-1]
        test.ask(wish)
        test.use(held.second, LastPlan("refused", "speed"))
        test.go(wish, 7)
    assert test.go(wish, 60).velocity_estimate[0] == pytest.approx(0.1)
    test.look()


def test_narrower_limits_are_kept() -> None:
    joints = {
        name: dataclasses.replace(joint, limits=(max(joint.limits[0], -0.45), min(joint.limits[1], 0.45)))
        if name == ROBOT.legs[0].joints[0]
        else joint
        for name, joint in ROBOT.joints.items()
    }
    test = Trial(legged.Body, dataclasses.replace(ROBOT, joints=joints), OWN, STANDING, 1)
    test.run(1000)


def test_random_wishes() -> None:
    for seed in range(100, 103):
        seen = trial(seed).run(1000)
        assert seen.walked > 0.5
        assert seen.margin > 0.01


def test_no_foot_strays_however_often_a_walk_begins() -> None:
    """One that stands far inside sticks to the floor when the robot lies down, and the guard calls its knee blocked."""
    pick, test = random.Random(29), trial()
    legs, middle, pose = Legs(ROBOT), legged.Body(ROBOT, OWN)._middle, KEEP  # pyright: ignore[reportPrivateUsage]
    for _ in range(40):
        if pick.random() < 0.35:
            height, roll, pitch = (pick.uniform(*ROBOT.pose_limits[name]) for name in ("height", "roll", "pitch"))
            pose = height, roll, pitch
        velocity = pick.uniform(-0.15, 0.15), pick.uniform(-0.1, 0.1), pick.uniform(-0.5, 0.5)
        test.go(walking(test, *velocity, pose=pose), pick.randrange(6, 120))
        test.go(walking(test, 0, 0, 0, pose=pose), 21)
        feet = legs.feet(test.commanded[legs.joints])
        away = (from_body(feet, pose_over(feet)) - middle)[:, :2]
        assert np.hypot(*away.T).max() < 0.06


DIRECTIONS = [(math.cos(a), math.sin(a), 0.0) for a in np.arange(12) * math.pi / 6] + [
    (0.0, 0.0, 1.0),
    (0.0, 0.0, -1.0),
]


@pytest.mark.parametrize(("gait", "lifted"), [("wave", 1), ("ripple", 2), ("tripod", 3)])
@pytest.mark.parametrize("direction", DIRECTIONS)
def test_a_gait_by_name_does_the_speeds_of_the_robot_file(
    gait: str, lifted: int, direction: tuple[float, float, float]
) -> None:
    legs = Legs(ROBOT)
    for part in (0.3, 0.6, 1.0):
        test = trial()
        asked = np.array(direction) * ROBOT.gaits[gait] * part
        x, y, turn = asked.tolist()
        test.go(dataclasses.replace(walking(test, x, y, turn), gait=gait), 200)
        test.look()
        aims, along = np.array(test.plans[-1].aims), int(np.argmax(np.abs(asked)))
        slower = aims[along] / asked[along]
        assert aims == pytest.approx(asked * slower, abs=1e-6)
        assert slower == pytest.approx(1) or (0.7 < slower < 1 and part == 1 and np.count_nonzero(asked.round(6)) > 1)
        level, _ = carried(legs.feet(np.array(test.rows)[80:, legs.joints]), np.array(test.centers)[80:])
        assert (level[..., 2] > 0.004).sum(1).max() == lifted


def test_a_gait_by_name_walks_slower_where_it_cannot_do_the_speed() -> None:
    test = trial()
    test.go(dataclasses.replace(walking(test, 0.15, 0, 0), gait="wave"), 200)
    aims = test.plans[-1].aims
    assert aims and 0.03 <= aims[0] < 0.05
    assert test.plans[-1].velocity_estimate[0] == pytest.approx(aims[0], rel=0.05)


def test_the_gait_changes_at_every_moment_of_a_step() -> None:
    names = [None, *ROBOT.gaits]
    for i, before in enumerate(names):
        test = trial()
        for rounds in range(1, 76, 6):  # 75 rounds are longer than any step
            for gait in (before, names[(i + 1 + rounds // 6 % 3) % 4]):
                test.go(dataclasses.replace(walking(test, 0.08, 0.04, 0.2), gait=gait), rounds)
        test.look()


class AnyGait(Trial):
    """Wishes at random, and each may name another gait."""

    def _next(self, last: Wish) -> Wish:
        gait = last.gait if self._rng.random() < 0.5 else [None, *ROBOT.gaits][self._rng.integers(4)]
        return dataclasses.replace(super()._next(last), gait=gait)


def _any_gait(seed: int, plans: int = 10_000) -> str:
    try:
        seen = AnyGait(legged.Body, ROBOT, OWN, STANDING, seed).run(plans)
    except GaitFailed as error:
        return f"seed {seed}: {error}"
    return "" if seen.margin > 0.01 else f"seed {seed}: margin {seen.margin}"


def test_random_wishes_with_any_gait() -> None:
    assert [_any_gait(seed, 1000) for seed in range(3)] == [""] * 3


@pytest.mark.slow
def test_three_hundred_thousand_plans_with_any_gait() -> None:
    with ProcessPoolExecutor(5) as pool:
        assert not [text for text in pool.map(_any_gait, range(30)) if text]


def work(doing: Callable[[], object]) -> tuple[int, int]:
    """What it costs on any computer: lines of Python that ran, and bytes of memory that were asked for at most."""
    lines, watch, tool = 0, sys.monitoring, sys.monitoring.PROFILER_ID

    def line(*_: object) -> None:
        nonlocal lines
        lines += 1

    watch.use_tool_id(tool, "work")
    watch.register_callback(tool, watch.events.LINE, line)
    watch.set_events(tool, watch.events.LINE)
    tracemalloc.start()
    try:
        doing()
        return lines, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
        watch.set_events(tool, 0)
        watch.free_tool_id(tool)


def test_a_plan_costs_the_same_however_long_the_robot_walks() -> None:
    """How long one takes on the robot's computer is measured there, by tests/board/check.py."""
    test, costs, made = trial(), list[tuple[int, int]](), list[Plan]()

    def plan(i: int) -> None:  # with a wish that changes every round, as from a gamepad or from navigation
        x, y, turn = 0.15 * math.sin(i / 50), 0.1 * math.sin(i / 37 + 1), 0.5 * math.sin(i / 91)
        made.append(test.body.plan(test.observation(), walking(test, x, y, turn), None))

    for i in range(2 * 2300):  # the same wishes twice, 77 seconds each: a plan that has to try several ways is rare
        costs.append(work(lambda i=i: plan(i % 2300)))
        test.use(made.pop().first, LastPlan("first"))
    parts = np.array(costs[1:2300]), np.array(costs[2300:])  # without the very first: it sets up
    first, last = (np.percentile(part, 99, axis=0) for part in parts)  # how often the dearest tries again is chance
    assert (last <= 1.1 * first).all(), f"lines and bytes of 99 of 100 plans: {first} at first, {last} later"
    # Today 99 of 100 plans take up to 1520 lines and 130 kB, the dearest 3030 and 172 kB. On the Nano 99 of 100 took
    # up to 10.6 ms of the 16.7 there are, so a fifth more still fits; the longest took 16.5, with 3230 lines
    # (ARCHITECTURE.md, 11.5), so that one may not grow. Who needs more measures there first, then raises these.
    most, dearest = np.percentile(costs[1:], 99, axis=0), np.array(costs[1:]).max(0)
    assert (most <= (1760, 156_000)).all(), f"lines and bytes of 99 of 100 plans: {most}"
    assert (dearest <= (3200, 180_000)).all(), f"lines and bytes of the dearest plan: {dearest}"


def test_a_robot_without_six_such_legs_is_refused() -> None:
    small, own, _ = robot_for("small")
    with pytest.raises(ValueError, match="legged"):
        legged.Body(small, own)


@pytest.mark.parametrize("parts", [("limb", "gripper", "scan", "camera"), ("gripper",)])
def test_a_robot_with_parts_missing_walks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, parts: tuple[str, ...]
) -> None:
    without(tmp_path / "partial", *parts)
    monkeypatch.setenv("HEXODUS_ROBOTS", str(tmp_path))
    robot, own, standing = robot_for("partial")
    assert len(robot.joints) == (18 if "limb" in parts else 23)
    assert Trial(legged.Body, robot, own, standing, 1).run(500).walked > 0.1


def _many(seed: int) -> str:
    try:
        trial(seed).run(10_000)
    except GaitFailed as error:
        return f"seed {seed}: {error}"
    return ""


@pytest.mark.slow
def test_a_million_plans() -> None:
    with ProcessPoolExecutor(6) as pool:
        assert [found for found in pool.map(_many, range(1000, 1100)) if found] == []


def test_sliding_is_seen() -> None:
    feet = np.zeros((3, 6, 3))
    feet[:, :, 0], feet[:, :, 1] = np.tile([-1, 0, 1], 2), np.repeat([-1, 1], 3)
    feet[1:, :, 0] += 0.1  # all together: the body moved
    assert sliding(feet).max() == pytest.approx(0, abs=1e-12)
    feet[2, 0, 0] += 0.01
    assert sliding(feet)[1] > 0.005


LEGS = Legs(ROBOT)


def reaching(test: Trial, leg: int, *moved: float) -> Wish:
    """A wish that moves the foot of this leg so far from where it stands: meters outward along x, y, and up."""
    feet = LEGS.feet(STANDING[LEGS.joints])
    feet[leg] += moved
    angles = LEGS.angles(feet)[leg]
    return dataclasses.replace(test.still(), leg=dict(zip(ROBOT.legs[leg].joints, angles.tolist(), strict=True)))


@pytest.mark.parametrize("leg", range(6))
def test_one_leg_moves_alone_and_comes_back(leg: int) -> None:
    test = trial()
    out = math.copysign(0.03, ROBOT.legs[leg].hip_at[1])
    for moved in ((0, 0, 0.03), (0, out, 0.03), (0.03, 0, 0.03), (0, out, 0.004)):
        wish = reaching(test, leg, *moved)
        test.go(wish, round(3 / DT))
        assert test.commanded[LEGS.joints[leg]] == pytest.approx(list(wish.leg.values()), abs=2e-4)
        assert not test.plans[-1].done  # with a foot in the air nothing is finished
        others = np.setdiff1d(np.arange(len(STANDING)), LEGS.joints[leg])
        assert test.commanded[others] == pytest.approx(STANDING[others], abs=2e-4)
    test.go(test.still(), round(3 / DT))
    assert test.plans[-1].done
    assert test.commanded == pytest.approx(STANDING, abs=2e-4)
    test.look()  # and so does every ending in between


def test_a_stop_at_every_moment_of_moving_one_leg() -> None:
    out = math.copysign(0.03, ROBOT.legs[0].hip_at[1])
    for rounds in range(1, 50):
        test = trial(rounds)
        test.go(reaching(test, 0, 0, 0, 0.03), min(rounds, 20))
        wish = reaching(test, 0, 0, out, 0.03)
        test.go(wish, max(1, rounds - 20))
        test.stop(wish)
        assert test.commanded == pytest.approx(STANDING, abs=2e-4)


def test_a_leg_alone_presses_no_deeper_than_a_little_below_the_floor() -> None:
    test = trial()
    test.go(reaching(test, 2, 0, 0, -0.08), round(2 / DT))
    feet = LEGS.feet(test.commanded[LEGS.joints])[:, 2]
    assert feet[2] - np.delete(feet, 2).mean() == pytest.approx(-legged.DEEP, abs=1e-3)
    test.go(test.still(), round(1.5 / DT))
    assert test.commanded == pytest.approx(STANDING, abs=2e-4)


def test_another_leg_waits_until_the_first_one_is_back() -> None:
    test = trial()
    test.go(reaching(test, 0, 0, 0, 0.03), round(1 / DT))
    away = np.zeros(6, np.bool_)
    for _ in range(round(2 / DT)):
        test.go(reaching(test, 5, 0, 0, 0.03), 1)
        away = np.abs(test.commanded - STANDING)[LEGS.joints].max(1) > 1e-3
        assert away.sum() <= 1
    assert away[5]


def test_a_hip_that_may_turn_less_to_one_side_does_not_turn_the_stance() -> None:
    hip = dataclasses.replace(ROBOT.joints["lf_hip"], limits=(-0.4, 0.6))
    narrow = dataclasses.replace(ROBOT, joints={**ROBOT.joints, "lf_hip": hip})
    walks = [Trial(legged.Body, robot, OWN, STANDING, 0) for robot in (ROBOT, narrow)]
    for test in walks:
        test.go(walking(test, 0.05, 0, 0), 60)
    for usual, other in zip(*(test.plans for test in walks), strict=True):
        assert np.array_equal(usual.first, other.first)


DEGREE = math.radians(1)
# Where the check of the servos turns each joint of a leg to its end, or as far as it may: hip away from where it
# stands on a left front leg, upper leg, knee; and the joint that is touched there.
OUTERMOST: dict[str, tuple[float | None, float, float, int | None]] = {
    "knee out": (None, 1.3, 2.05, 2),
    "knee in": (None, 1.82, -1.75, 2),
    "upper leg down": (None, -0.35, 1.8, 2),  # so far out that the foot stays off the floor
    "upper leg up": (None, 2.02, 0.3, None),
    "hip away": (-1.05, 1.3, 1.2, 0),
    "hip toward": (0.58, 1.3, 1.2, None),
}


def outermost(test: Trial, leg: int, name: str) -> Wish:
    aside, upper, lower, touched = OUTERMOST[name]
    joints = ROBOT.legs[leg].joints
    side = 1 if joints[0] in {"lf_hip", "rr_hip"} else -1
    hip = float(STANDING[int(LEGS.joints[leg, 0])]) if aside is None else side * aside
    touch = None if touched is None or joints[touched] not in ROBOT.touch else joints[touched]
    if touched == 0 and touch is None:  # a middle hip has no end of its own
        hip = math.copysign(0.58, hip)
    angles = dict(zip(joints, (hip, upper, lower), strict=True))
    return dataclasses.replace(test.still(), leg=angles, touch=touch)


def lift(test: Trial, wish: Wish) -> Wish:
    """The same inside the limits, with the upper leg up."""
    hip, upper, lower = wish.leg
    knee, most = wish.leg[lower], ROBOT.joints[hip].limits
    return dataclasses.replace(
        test.still(),
        leg={
            hip: min(max(wish.leg[hip], most[0]), most[1]),
            upper: max(wish.leg[upper], 1.3),
            lower: min(max(knee, ROBOT.joints[lower].limits[0]), ROBOT.joints[lower].limits[1]),
        },
    )


def metal(leg: int) -> dict[int, float]:
    """Each joint that has ends really ends there."""
    knee, hip = LEGS.joints[leg, 2], LEGS.joints[leg, 0]
    low, high = ROBOT.touch.get(ROBOT.legs[leg].joints[0], (0.0, 0.0))
    ends = {int(hip): low + 0.34 if -low > high else high - 0.34} if high else {}
    return ends | {int(knee): 1.9}


@pytest.mark.parametrize("leg", range(6))
@pytest.mark.parametrize("name", OUTERMOST)
def test_a_leg_goes_to_each_end_and_comes_back(leg: int, name: str) -> None:
    things = metal(leg)
    if name == "knee in":
        things[int(LEGS.joints[leg, 2])] = -1.6
    test = Trial(legged.Body, ROBOT, OWN, STANDING, 0, things)
    wish = outermost(test, leg, name)
    test.go(lift(test, wish), round(6 / DT))
    test.go(dataclasses.replace(lift(test, wish), touch=wish.touch), round(1 / DT))
    if name == "upper leg down":
        test.go(dataclasses.replace(wish, leg={**wish.leg, ROBOT.legs[leg].joints[1]: 1.3}), round(5 / DT))
    test.go(wish, round(9 / DT))
    ahead = {j: test.commanded[list(ROBOT.joints).index(j)] for j in wish.leg}
    for joint, angle in wish.leg.items():
        end = things.get(list(ROBOT.joints).index(joint)) if joint == wish.touch else None
        if end is None or abs(angle) < abs(end):
            assert ahead[joint] == pytest.approx(angle, abs=2e-4)
        else:  # as far past its metal as it may press
            assert abs(ahead[joint] - end) == pytest.approx(6 * DEGREE, abs=0.3 * DEGREE)
            assert abs(ahead[joint]) > abs(end)
    assert not test.plans[-1].done
    test.go(test.still(), round(8 / DT))
    assert test.plans[-1].done
    assert test.commanded == pytest.approx(STANDING, abs=2e-4)
    feet = (
        np.array([LEGS.feet(row[LEGS.joints])[leg, 2] for row in test.rows])
        + pose_over(LEGS.feet(STANDING[LEGS.joints]))[0]
    )
    gone = np.flatnonzero(feet > 0.014)
    assert feet[gone[0] : gone[-1]].min() > 0.012  # no scraping between the first lift and the last step down


@pytest.mark.parametrize("name", OUTERMOST)
def test_a_stop_at_every_moment_of_a_touch_takes_the_pressure_off(name: str) -> None:
    for rounds in range(1, 300, 7):
        leg = rounds % 6
        things = metal(leg)
        if name == "knee in":
            things[int(LEGS.joints[leg, 2])] = -1.6
        test = Trial(legged.Body, ROBOT, OWN, STANDING, rounds, things)
        wish = outermost(test, leg, name)
        test.go(lift(test, wish), 60 if rounds % 2 else 200)
        test.go(wish, rounds)
        last, out = test.plans[-1], test.commanded.copy()
        i = list(ROBOT.joints).index(wish.touch) if wish.touch else None
        read = test.measured.copy()
        test.stop(wish)
        assert test.commanded == pytest.approx(last.ending[-1].joints, abs=0.03)  # a round of way sooner is well too
        home = test.commanded == pytest.approx(STANDING, abs=2e-4)
        if i is not None and not home:
            assert abs(test.commanded[i] - read[i]) < DEGREE or abs(test.commanded[i]) < abs(read[i])
            assert abs(test.commanded[i]) <= max(abs(out[i]), abs(STANDING[i])) + 1e-3
        foot = LEGS.feet(test.commanded[LEGS.joints])[leg, 2] + pose_over(LEGS.feet(STANDING[LEGS.joints]))[0]
        assert home or foot > 0.014  # down where it stood, or well in the air


def test_a_late_plan_in_the_air_changes_nothing() -> None:
    test = trial()
    wish = outermost(test, 0, "upper leg up")
    test.go(wish, round(5 / DT))
    there = test.commanded.copy()
    plan = test.ask(wish)
    test.use(plan.second, LastPlan("second"))
    for target in test.ending(plan, test.commanded)[:2]:
        test.ask(wish)
        test.use(target, LastPlan("ending"))
    test.go(wish, round(1 / DT))
    assert test.commanded == pytest.approx(there, abs=2e-4)
    test.go(walking(test, 0.1, 0, 0), round(6 / DT))  # it comes down first
    assert test.plans[-1].velocity_estimate[0] > 0.05
