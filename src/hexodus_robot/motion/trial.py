"""The test every gait must pass before it moves a robot: random wishes, and a guard that is not always kind."""

import itertools
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

from hexodus_robot import robotfile, settings
from hexodus_robot.motion.geometry import Array, Legs, Mass, from_body, into_body, pose_over, tilt
from hexodus_robot.motion.interface import Body, JointVector, LastPlan, MotionSettings, Observation, Plan, Wish
from hexodus_robot.motion.rules import Rules
from hexodus_robot.robotfile import RobotDescription

PLANS = 6000  # of one check, about 3 minutes of a robot's life
DOWN = 0.0015  # meters a foot may be above the floor and still carry the robot
STANDS = 0.0005  # meters above the floor below which a foot must not slide
SLIDES = 0.002  # meters a foot on the floor may move over it in one round
MARGIN = 0.010  # meters from the center of mass to the edge of what carries the robot
SUDDEN = np.array([0.10, 0.6, 0.6])  # m/s, rad/s, rad/s: how fast height, roll and pitch of the body may change
SERVO_LAG = 0.06  # seconds a simulated servo is behind
TRIED = 5.0  # seconds a robot walks in each direction
LEAST = 1 / 3  # part of the wished way that it must go in that time
ASIDE = 0.1  # part of its allowed speed that it may go in another direction than wished
OFF = np.array([0.02, 0.02, 0.05])  # meters, meters, radians: how wrong velocity_estimate may be after that time
ON_POSE = np.array([0.003, 0.01, 0.01])  # meters, radians, radians: that near is reached
_TURNS = np.linspace(0, 2 * math.pi, 180, endpoint=False)
AROUND = np.stack([np.cos(_TURNS), np.sin(_TURNS)])


class GaitFailed(AssertionError):
    """What the gait did wrong, and when."""


@dataclass(frozen=True)
class Seen:
    """What a check found, beyond that nothing was wrong."""

    plans: int
    margin: float  # smallest, meters
    walked: float  # meters and radians, by the gait's own estimate
    stops: int
    reached: int  # wishes that were done


def robot_for(name: str | None) -> tuple[RobotDescription, MotionSettings, JointVector]:
    """The robot of the settings, or the one of that name, and the joints it stands with."""
    try:
        joined = settings.load_joined() if name is None else None
    except FileNotFoundError as missing:
        text = "No settings of a robot are on this computer: name the robot, for example rospider"
        raise FileNotFoundError(text) from missing
    file = robotfile.load_robot(joined.owner.robot if joined else str(name))
    robot = settings.description(joined) if joined else robotfile.describe(file, robotfile.urdf_text(file.name))
    walk = joined.speed.x if joined and joined.speed else robot.max_speed[0]
    pose = dict.fromkeys(robot.joints, 0.0)
    for step in file.pose_list.stand:
        pose |= step.joints
    pose |= file.limb_pose.get("carry", {})
    return robot, MotionSettings(walk), np.array(list(pose.values()))


def check(body: type[Body], robot: str | None = None) -> None:
    """Raises GaitFailed when the gait breaks a limit, has an unsafe ending, slides, or does not do what is wished.

    robot: that of the settings, or this name.
    """
    described, own, standing = robot_for(robot)
    try:
        body(described, own)
    except ValueError as error:  # "this gait needs six legs"
        raise GaitFailed(str(error)) from error
    Trial(body, described, own, standing, seed=0).run(PLANS)
    limb_wishes(body, described, own, standing)
    directions(body, described, own, standing)
    corner_poses(body, described, own, standing)


def plan_seconds(body: type[Body], robot: str | None = None, plans: int = 1000) -> Array:
    """Processor time of each plan, with a wish that changes every round, as from a gamepad or from navigation."""
    described, own, standing = robot_for(robot)
    trial, taken = Trial(body, described, own, standing, seed=0), np.zeros(plans)
    most = np.minimum(described.max_speed, [own.walk_speed, math.inf, math.inf])
    ranges = np.array([described.pose_limits[part] for part in ("height", "roll", "pitch")])
    for i in range(plans):
        x, y, turn = (most * np.sin([i / 50, i / 37 + 1, i / 91])).tolist()
        part = 0.45 * np.sin([i / 20, i / 13, i / 17])
        height, roll, pitch = (ranges.mean(1) + np.ptp(ranges, axis=1) * part).tolist()
        wish = replace(trial.still(), velocity=(x, y, turn), pose=(height, roll, pitch))
        now, start = trial.observation(), time.thread_time()
        plan = trial.body.plan(now, wish, None)
        taken[i] = time.thread_time() - start
        trial.use(plan.first, LastPlan("first"))
    return taken


class Trial:
    """A guard and servos without clock and wire, and a client that wishes for anything the guard lets through."""

    def __init__(
        self,
        body: type[Body],
        robot: RobotDescription,
        own: MotionSettings,
        standing: JointVector,
        seed: int,
        things: Mapping[int, float] | None = None,
    ) -> None:
        """things: joints, by number, that something stops at this angle on their way to smaller or larger ones."""
        self._things = {i: (at, math.copysign(1.0, at - standing[i])) for i, at in (things or {}).items()}
        self.robot, self.body = robot, body(robot, own)
        self._own, self._rules, self._legs, self._mass = own, Rules(robot), Legs(robot), Mass(robot.urdf)
        self._rng, self._names = np.random.default_rng(seed), list(robot.joints)
        self.commanded = standing.copy()
        self._real, self.measured, self._taken = standing.copy(), standing.copy(), np.zeros(len(standing))
        self.round, self._used = 1000, LastPlan("none")
        self._direct = [i for i, joint in enumerate(robot.joints.values()) if joint.direct]
        self._low, self._high = np.array([joint.limits for joint in robot.joints.values()]).T
        self._speed = np.array([joint.speed for joint in robot.joints.values()])
        self.rows: list[JointVector] = []
        self.centers: list[Array] = []
        self.plans: list[Plan] = []
        self._plan_centers: list[Array] = []
        self._center = self._mass.center(dict(zip(self._names, standing.tolist(), strict=True)))
        self.body.reset(self.observation())

    def observation(self) -> Observation:
        t = self.round * self.robot.round_seconds
        lag = self.robot.round_seconds / SERVO_LAG
        self._real = self._real + (self.commanded - self._real) * min(1.0, lag)
        for i, (at, way) in self._things.items():
            self._real[i] = min(self._real[i], at, key=lambda angle: angle * way)
        read = np.arange(len(self.commanded)) % 4 == self.round % 4
        self._taken = np.where(read, t, self._taken)
        self.measured = np.where(read, self._real, self.measured)
        measured = self.measured.copy()
        return Observation(
            self.round, t, self.commanded.copy(), measured, self._taken.copy(), np.empty((0, 7)), self._used
        )

    def ask(self, wish: Wish, end_by: int | None = None) -> Plan:
        """One plan, checked as the guard does it."""
        now = self.observation()
        plan, touch = self.body.plan(now, wish, end_by), self._rules.touched(now, wish)
        plan = replace(
            plan,
            first=self._rules.rounded(plan.first, self.commanded, touch),
            second=self._rules.rounded(plan.second, self.commanded, touch),
            ending=[
                replace(point, joints=self._rules.rounded(point.joints, self.commanded, touch)) for point in plan.ending
            ],
        )
        rows = np.array([plan.first, plan.second, *(point.joints for point in plan.ending)])
        times = [point.seconds for point in plan.ending]
        broken = self._rules.broken(self.commanded, rows, times, touch)
        if broken:
            self._fail(f"a plan breaks the rule {broken.check} at joint {broken.joint}", wish)
        if len(times) > 5:
            self._fail("an ending has more than 5 way points", wish)
        if plan.done and np.abs(rows - self.commanded).max() > 1.5e-4:
            self._fail("a plan says done, and its targets still change", wish)
        moves = np.flatnonzero(np.abs(np.diff(rows, axis=0)).max(1) > 1e-5)  # row 0 is `first`
        at = [0.0, 1.0, *(1 + seconds / self.robot.round_seconds for seconds in times)]
        over = self.round + 1 + (at[int(moves[-1]) + 1] if len(moves) else 0)
        if end_by is not None and over > end_by + 0.01:
            self._fail("an ending is over later than the guard allowed", wish)
        self.plans.append(plan)
        self._plan_centers.append(self._center)
        return plan

    def use(self, joints: JointVector, used: LastPlan) -> None:
        """The guard sends these targets."""
        self.commanded, self._used = joints.copy(), used
        self.round += 1
        self.rows.append(self.commanded)
        if len(self.rows) % 10 == 1:
            self._center = self._mass.center(dict(zip(self._names, joints.tolist(), strict=True)))
        self.centers.append(self._center)

    def go(self, wish: Wish, rounds: int) -> Plan:
        """This wish for so many rounds, with nothing going wrong."""
        for _ in range(rounds):
            plan = self.ask(wish)
            self.use(plan.first, LastPlan("first"))
        return self.plans[-1]

    def stop(self, wish: Wish) -> None:
        """The guard plays the last ending at once. The gait may answer with a better one that is not longer."""
        held = self.plans[-1]
        if self._rng.random() < 0.5:  # the next plan is on its way already; the guard drops it
            self.ask(wish)
        path = self.ending(held, self.commanded)
        end_by, rest = self.round + len(path), path[-1]
        joints = {self._names[i]: float(rest[i]) for i in self._direct}
        wish = Wish((0.0, 0.0, 0.0), (math.nan, math.nan, math.nan), joints, wish.within)
        self.use(path[0], LastPlan("ending"))
        while self.round < end_by:
            plan = self.ask(wish, end_by)
            rest = plan.ending[-1].joints
            self.use(plan.first, LastPlan("first"))
        if np.abs(self.commanded - rest).max() > 1e-4:
            self._fail("the robot is not at rest when the ending is over", wish)

    def ending(self, plan: Plan, start: JointVector) -> list[JointVector]:
        """The targets of every round, as the guard plays this ending from the target sent last."""
        times = np.array([0.0, *(point.seconds for point in plan.ending)])
        rows = np.array([start, *(point.joints for point in plan.ending)])
        times[1:] += max(0.0, float((np.abs(rows[1] - start) / self._speed).max()) - times[1])
        at = self.robot.round_seconds * np.arange(1, math.ceil(times[-1] / self.robot.round_seconds - 1e-3) + 1)
        after = np.clip(np.searchsorted(times, at - 1e-6), 1, len(times) - 1)
        part = np.minimum((at - times[after - 1]) / (times[after] - times[after - 1]), 1.0)[:, None]
        return list(rows[after - 1] + (rows[after] - rows[after - 1]) * part)

    def run(self, plans: int) -> Seen:
        """Wishes at random until so many plans were made. Then looks at every round of the whole way."""
        rng, stops, reached, wish = self._rng, 0, 0, self.still()
        while len(self.plans) < plans:
            wish = self._next(wish)
            for _ in range(int(rng.integers(3, 70))):
                plan = self.ask(wish)
                reached += plan.done
                chance = rng.random()
                if chance > 0.01:
                    self.use(plan.first, LastPlan("first"))
                    continue
                self.use(plan.first, LastPlan("first"))
                late = 1 + int(chance < 0.004)  # the next plans come too late for the guard
                self.ask(wish)
                self.use(plan.second, LastPlan("second"))
                if late == 2:
                    self.ask(wish)
                    self.use(self.ending(plan, self.commanded)[0], LastPlan("ending"))
                self.use(self.ask(wish).first, LastPlan("first"))
            if rng.random() < 0.2:
                self.stop(wish)
                self.body.reset(self.observation())
                wish, stops = self.still(), stops + 1
        ways = np.array([plan.velocity_estimate for plan in self.plans]) * self.robot.round_seconds
        return Seen(len(self.plans), self.look(), float(np.abs(ways).sum()), stops, reached)

    def still(self) -> Wish:
        joints = {self._names[i]: float(self.commanded[i]) for i in self._direct}
        return Wish((0.0, 0.0, 0.0), (math.nan, math.nan, math.nan), joints, 0.1)

    def _next(self, last: Wish) -> Wish:
        """Any part of the wish may change; the others stay, as the guard fills them in."""
        rng = self._rng
        velocity, pose, joints, within = last.velocity, last.pose, dict(last.joints), 0.1
        kind = rng.random()
        if kind < 0.3:
            velocity = (0.0, 0.0, 0.0)
        elif kind < 0.9:
            size = 1.0 if rng.random() < 0.5 else 10 ** rng.uniform(-2, 0)
            parts = rng.uniform(-1, 1, 3) * (rng.random(3) < 0.6)
            most = np.minimum(self.robot.max_speed, [self._own.walk_speed, math.inf, math.inf])
            x, y, turn = (parts / max(np.abs(parts).max(), 1e-9) * size * most).tolist()
            velocity = x, y, turn
        if rng.random() < 0.25:
            ranges = np.array([self.robot.pose_limits[part] for part in ("height", "roll", "pitch")])
            asked = rng.uniform(ranges[:, 0], ranges[:, 1])
            if rng.random() < 0.3:
                asked = np.where(rng.random(3) < 0.5, ranges[:, 0], ranges[:, 1])
            height, roll, pitch = asked.tolist()
            pose = height, roll, pitch
        if self._direct and rng.random() < 0.25:
            within = float(rng.uniform(0.033, 0.5))
            for i in self._direct:
                if rng.random() < 0.5:
                    joints[self._names[i]] = float(rng.uniform(self._low[i], self._high[i]))
        return Wish(velocity, pose, joints, within)

    def _fail(self, what: str, wish: Wish | None = None) -> None:
        raise GaitFailed(f"Round {self.round}, plan {len(self.plans)}: {what}. The wish: {wish}")

    # ------------------------------------------------------------ feet

    def look(self) -> float:
        """In every round, and in every round of every ending, feet on the floor that carry the robot and do not slide.

        Returns the smallest way from the center of mass to the edge of what carries it.
        """
        if not self.robot.legs or not self.rows:
            return math.inf
        feet = self._legs.feet(np.array(self.rows)[:, self._legs.joints])
        level, margins = carried(feet, np.array(self.centers))
        self._judge(feet, level, margins, np.ones(len(feet) - 1, np.bool_), lambda i: f"in round {i}")
        return min(float(margins.min()), self._look_at_endings())

    def _look_at_endings(self) -> float:
        """The guard ends a late or silent gait with its last plan, from the first target of that or from the second."""
        paths: list[JointVector] = []
        lengths: list[int] = []
        for plan in self.plans:
            for start in (plan.first, plan.second):
                path = [start, *self.ending(plan, start)]
                paths += path
                lengths.append(len(path))
        begins = np.cumsum([0, *lengths[:-1]])
        which = np.repeat(np.arange(len(lengths)), lengths)
        centers = np.repeat(np.array(self._plan_centers), 2, 0)
        feet = self._legs.feet(np.array(paths)[:, self._legs.joints])
        level, margins = carried(feet[begins], centers)
        if margins.min() < MARGIN:
            i = int(margins.argmin())
            self._fail(f"plan {i // 2} puts the robot {margins[i] * 1000:.0f} mm from falling over")
        # Lifted feet come down, the others stay. So the feet that carry at the start say where the floor is. From the
        # first target, a foot that the second would have lifted may still be on its way up.
        down = level[..., 2] < STANDS
        down[::2] &= down[1::2]
        if down.sum(1).min() < 3:
            self._fail(f"in plan {int(down.sum(1).argmin()) // 2} fewer than three feet stay down for a round")
        stay = down[which]
        level = from_body(feet, poses_over(feet, stay))
        above = level[..., 2]
        last = np.append(begins[1:], len(feet)) - 1
        off = np.abs(above[last]).max(1)
        if off.max() > DOWN:
            i = int(off.argmax())
            self._fail(f"the ending of plan {i // 2} leaves a foot {off[i] * 1000:.0f} mm off the floor")
        lifted: Array = np.maximum((np.abs(above) * stay).max(1), -above.min(1))
        if lifted.max() > DOWN:
            i = int(lifted.argmax())
            self._fail(
                f"in the ending of plan {which[i] // 2} a foot on the floor moves {lifted[i] * 1000:.0f} mm up or down"
            )
        margins = margin_of(level, from_body(centers[which, None], poses_over(feet, stay)))
        self._judge(feet, level, margins, which[1:] == which[:-1], lambda i: f"in the ending of plan {which[i] // 2}")
        return float(margins.min())

    def _judge(
        self, feet: Array, level: Array, margins: Array, joined: NDArray[np.bool_], when: Callable[[int], str]
    ) -> None:
        """Rows of rounds; joined: this one and the next follow each other."""
        if margins.min() < MARGIN:
            i = int(margins.argmin())
            self._fail(f"{when(i)} the robot is {margins[i] * 1000:.0f} mm from falling over")
        slides = sliding(level) * joined
        if slides.max(initial=0.0) > SLIDES:
            i = int(slides.argmax())
            self._fail(f"{when(i)} a foot slides {slides[i] * 1000:.1f} mm over the floor")
        poses = poses_over(feet, level[..., 2] < STANDS)
        sudden = (np.abs(np.diff(poses, axis=0)) / (SUDDEN * self.robot.round_seconds)).max(1) * joined
        if sudden.max(initial=0.0) > 1:
            self._fail(f"{when(int(sudden.argmax()))} the body tilts, rises or sinks too suddenly")

    def way(self) -> Array:
        """How the feet on the floor say the body went: x, y, turn."""
        feet = self._legs.feet(np.array(self.rows)[:, self._legs.joints])
        level, _ = carried(feet, np.array(self.centers))
        place, turned = np.zeros(2), 0.0
        for before, after in itertools.pairwise(level):
            down = (before[:, 2] < STANDS) & (after[:, 2] < STANDS)
            a, b = before[down, :2], after[down, :2]
            p, q = a - a.mean(0), b - b.mean(0)
            turn = -math.atan2(float((p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]).sum()), float((p * q).sum()))
            place = place + _turned(turned) @ (a.mean(0) - _turned(turn) @ b.mean(0))
            turned += turn
        return np.array([*place, turned])

    def estimated(self) -> Array:
        """The same, summed from velocity_estimate as the guard does it for `moved`."""
        place, turned = np.zeros(2), 0.0
        for plan in self.plans:
            x, y, turn = (part * self.robot.round_seconds for part in plan.velocity_estimate)
            place = place + _turned(turned + turn / 2) @ np.array([x, y])
            turned += turn
        return np.array([*place, turned])


def _turned(angle: float) -> Array:
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, -s], [s, c]])


def poses_over(feet: Array, down: NDArray[np.bool_]) -> Array:
    """geometry.pose_over for many rounds at once, each above its own feet that are down."""
    rows: Array = np.concatenate([feet[..., :2], np.ones_like(feet[..., :1])], -1) * down[..., None]
    turned: Array = np.swapaxes(rows, -1, -2)
    square: Array = turned @ rows
    height: Array = turned @ (feet[..., 2:] * down[..., None])
    plane: Array = np.linalg.inv(square) @ height
    a, b, c = plane[:, 0, 0], plane[:, 1, 0], plane[:, 2, 0]
    size = np.sqrt(a * a + b * b + 1)
    return np.stack([-c / size, np.arctan2(-b, 1.0), np.arctan2(a, np.hypot(b, 1.0))], -1)


def margin_of(level: Array, centers: Array) -> Array:
    """From the center of mass to the edge of the feet that are down, seen from above."""
    found = np.empty(len(level))
    for i in range(0, len(level), 256):  # so few that they stay in the cache of the processor: many times quicker
        part = level[i : i + 256]
        reach = (part[..., :2] - centers[i : i + 256, ..., :2]) @ AROUND
        reach[part[..., 2] > DOWN] = -math.inf
        found[i : i + 256] = reach.max(1).min(1)
    return found


def carried(feet: Array, centers: Array) -> tuple[Array, Array]:
    """On which feet does the robot rest? feet: rounds x legs x 3, in the body; centers: rounds x 3.

    The floor is the plane through three feet that has no foot below it and the center of mass above the triangle.
    A foot about to land makes further planes, with the center above other feet that nearly touch. If there is no
    triangle below the center, one of these is the floor. Of several, that with the most feet on it is.
    Returns the feet in axes level with that floor, and the way from the center of mass to the edge.
    """
    most, best = np.full((2, len(feet)), -math.inf)
    level = np.zeros_like(feet)
    for trio in itertools.combinations(range(feet.shape[1]), 3):
        a, b, c = (feet[:, i] for i in trio)
        up = np.cross(b - a, c - a)
        up = up * np.sign(up[:, 2:])
        size = np.linalg.norm(up, axis=1, keepdims=True)
        flat = size[:, 0] < 1e-6
        up = np.where(flat[:, None], [0.0, 0.0, 1.0], up / np.maximum(size, 1e-9))
        roll, pitch = np.arctan2(up[:, 1], up[:, 2]), np.arctan2(-up[:, 0], np.hypot(up[:, 1], up[:, 2]))
        turned = np.swapaxes(tilt(roll, pitch), 1, 2)
        seen, center = feet @ turned, (centers[:, None] @ turned)[:, 0]
        seen[..., 2] -= seen[:, trio[0], 2, None]
        below = seen[..., 2].min(1) < -DOWN / 15
        margin = np.full(len(feet), -math.inf)
        floor = ~(flat | below)
        margin[floor] = margin_of(seen[floor], center[floor, None])
        corners = seen[:, trio, :2] - center[:, None, :2]
        after = np.roll(corners, -1, 1)
        sides = corners[..., 0] * after[..., 1] - corners[..., 1] * after[..., 0]
        inside = (sides > -1e-6).all(1) | (sides < 1e-6).all(1)
        fits = np.where(margin > 0, 10 * inside + (np.abs(seen[..., 2]) < DOWN / 15).sum(1), 0) + margin
        better = fits > most
        most, best = np.where(better, fits, most), np.where(better, margin, best)
        level[better] = seen[better]
    return level, best


def sliding(level: Array) -> Array:
    """How far feet that stay on the floor from one round to the next leave their places in one rigid motion."""
    stay = (level[:-1, :, 2] < STANDS) & (level[1:, :, 2] < STANDS)
    weight = stay[..., None] / np.maximum(stay.sum(1), 1)[:, None, None]
    a, b = level[:-1, :, :2], level[1:, :, :2]
    a, b = a - (a * weight).sum(1, keepdims=True), b - (b * weight).sum(1, keepdims=True)
    dot = ((a * b).sum(-1) * stay).sum(1)
    cross = ((a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]) * stay).sum(1)
    turn = np.arctan2(cross, dot)
    c, s = np.cos(turn), np.sin(turn)
    turned = np.stack(
        [c[:, None] * a[..., 0] - s[:, None] * a[..., 1], s[:, None] * a[..., 0] + c[:, None] * a[..., 1]], -1
    )
    return (np.linalg.norm(b - turned, axis=-1) * stay).max(1)


# ---------------------------------------------------------------- wishes that must come true


def limb_wishes(body: type[Body], robot: RobotDescription, own: MotionSettings, standing: JointVector) -> None:
    """Each joint that a wish may name goes where it is wished, in the time given or as fast as it can."""
    direct = [(i, name) for i, (name, joint) in enumerate(robot.joints.items()) if joint.direct]
    for i, name in direct:
        joint = robot.joints[name]
        trial = Trial(body, robot, own, standing, seed=1)
        still = trial.still()
        for goal in (joint.limits[0], joint.limits[1], float(standing[i])):
            way = abs(goal - trial.commanded[i])
            wish = Wish(still.velocity, still.pose, {**still.joints, name: goal}, 0.5)
            slower = 2 if joint.opening else 1  # a gripper may close with care
            rounds = math.ceil(max(0.5, 1.25 * slower * way / joint.speed) / robot.round_seconds) + 4
            plan = trial.go(wish, rounds)
            if abs(trial.commanded[i] - goal) > 1e-4 or not plan.done:
                raise GaitFailed(f"The wish {name} = {goal:.2f} is not reached after {rounds} rounds")
        trial.look()


def directions(body: type[Body], robot: RobotDescription, own: MotionSettings, standing: JointVector) -> None:
    """Ahead, back, to the sides, turning, and all at once: it goes there, and its own estimate says how far."""
    most = np.minimum(robot.max_speed, [own.walk_speed, own.walk_speed, math.inf])
    parts = [sign * axis for axis in np.eye(3)[most > 0] for sign in (1.0, -1.0)]
    for part in [*parts, np.array([0.5, 0.5, -0.5])]:
        trial = Trial(body, robot, own, standing, seed=3)
        x, y, turn = (part * most).tolist()
        wish = replace(trial.still(), velocity=(x, y, turn))
        trial.go(wish, round(TRIED / robot.round_seconds))
        trial.look()
        way, said = trial.way(), trial.estimated()
        speeds = np.array([plan.velocity_estimate for plan in trial.plans]).mean(0)
        if (np.abs(way - said) > OFF).any():
            raise GaitFailed(
                f"velocity_estimate is wrong: for the wish {wish.velocity} it adds up to {_said(said)}, "
                f"and the feet went {_said(way)}"
            )
        # The estimate is right, so its mean is how fast the body went ahead, aside and around.
        reached = speeds[most > 0] / most[most > 0]
        asked = part[most > 0]
        if (reached * np.sign(asked) < LEAST * np.abs(asked)).any() or (np.abs(reached[asked == 0]) > ASIDE).any():
            raise GaitFailed(f"Asked to walk with {wish.velocity}, the robot does not walk that way: {_said(speeds)}")


def _said(numbers: Array) -> str:
    return "(" + ", ".join(f"{number:.3f}" for number in numbers) + ")"


def corner_poses(body: type[Body], robot: RobotDescription, own: MotionSettings, standing: JointVector) -> None:
    """Every pose of the allowed ranges is reached, or as nearly as the legs can, and the robot walks on in it."""
    ranges = np.array([robot.pose_limits[part] for part in ("height", "roll", "pitch")])
    legs, rules = Legs(robot), Rules(robot)
    near = [ranges.mean(1) + part * np.ptp(ranges, axis=1) / 4 for part in ([1, 1, 0], [-1, 0, 1])]
    for pose in [*itertools.product(*ranges.tolist()), *(tuple(pose.tolist()) for pose in near)]:
        trial = Trial(body, robot, own, standing, seed=2)
        joints = trial.still().joints
        feet = legs.feet(standing[legs.joints])
        was = pose_over(feet)
        there = standing.copy()  # the joints of this pose with the feet where they are
        there[legs.joints] = legs.angles(into_body(from_body(feet, was), np.array(pose)))
        can = rules.broken(there, np.array([there] * 4), (1.0 / 30, 2.0 / 30)) is None
        plan = trial.go(Wish((0.0, 0.0, 0.0), pose, joints, 0.1), round(8 / robot.round_seconds))
        if not plan.done:
            raise GaitFailed(f"The pose {pose} does not come to rest")
        off = np.abs(pose_over(legs.feet(trial.commanded[legs.joints])) - pose)
        nearer = (off / np.ptp(ranges, axis=1)).sum() < (np.abs(was - pose) / np.ptp(ranges, axis=1)).sum()
        if (can and (off > ON_POSE).any()) or not (nearer or (off <= ON_POSE).all()):
            raise GaitFailed(f"The pose {pose} is not reached, though the legs can: {_said(off)} are missing")
        speed = own.walk_speed / 2
        trial.go(Wish((speed, 0.0, 0.0), pose, joints, 0.1), round(6 / robot.round_seconds))
        way = sum(plan.velocity_estimate[0] for plan in trial.plans) * robot.round_seconds
        if way < speed:
            raise GaitFailed(f"In the pose {pose} the robot does not walk: {way:.2f} m in 6 s")
        trial.look()


__all__ = ["GaitFailed", "Trial", "check", "plan_seconds", "robot_for"]
