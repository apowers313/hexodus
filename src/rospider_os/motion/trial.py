"""The test every gait must pass before it moves a robot: random wishes, and a guard that is not always kind."""

import itertools
import math
from dataclasses import dataclass, replace

import numpy as np

from rospider_os import robotfile, settings
from rospider_os.motion.geometry import Array, Legs, Mass, pose_over, tilt
from rospider_os.motion.interface import Body, JointVector, LastPlan, MotionSettings, Observation, Plan, Wish
from rospider_os.motion.rules import Rules
from rospider_os.robotfile import RobotDescription

PLANS = 6000  # of one check, about 3 minutes of a robot's life
DOWN = 0.0015  # meters a foot may be above the floor and still carry the robot
STANDS = 0.0005  # meters above the floor below which a foot must not slide
SLIDES = 0.002  # meters a foot on the floor may move over it in one round
MARGIN = 0.010  # meters from the center of mass to the edge of what carries the robot
SERVO_LAG = 0.06  # seconds a simulated servo is behind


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
    joined = settings.load_joined() if name is None else None
    file = robotfile.load_robot(joined.owner.robot if joined else str(name))
    robot = settings.description(joined) if joined else robotfile.describe(file, robotfile.urdf_text(file.name))
    walk = joined.speed.x if joined and joined.speed else robot.max_speed[0]
    pose = dict.fromkeys(robot.joints, 0.0)
    for step in file.pose_list.stand:
        pose |= step.joints
    pose |= file.limb_pose.get("carry", {})
    return robot, MotionSettings(walk), np.array(list(pose.values()))


def check(body: type[Body], robot: str | None = None) -> None:
    """Raises GaitFailed when the gait breaks a limit, does not come to rest on all feet, slides or loses a wish.

    robot: that of the settings, or this name.
    """
    described, own, standing = robot_for(robot)
    Trial(body, described, own, standing, seed=0).run(PLANS)
    limb_wishes(body, described, own, standing)
    corner_poses(body, described, own, standing)


class Trial:
    """A guard and servos without clock and wire, and a client that wishes for anything the guard lets through."""

    def __init__(
        self, body: type[Body], robot: RobotDescription, own: MotionSettings, standing: JointVector, seed: int
    ) -> None:
        self.robot, self.body = robot, body(robot, own)
        self._own, self._rules, self._legs, self._mass = own, Rules(robot), Legs(robot), Mass(robot.urdf)
        self._rng, self._names = np.random.default_rng(seed), list(robot.joints)
        self.commanded = standing.copy()
        self.measured, self._taken = standing.copy(), np.zeros(len(standing))
        self.round, self._used = 1000, LastPlan("none")
        self._direct = [i for i, joint in enumerate(robot.joints.values()) if joint.direct]
        self._low, self._high = np.array([joint.limits for joint in robot.joints.values()]).T
        self.rows: list[JointVector] = []
        self.centers: list[Array] = []
        self.plans: list[Plan] = []
        self.body.reset(self.observation())

    def observation(self) -> Observation:
        t = self.round * self.robot.round_seconds
        lag = self.robot.round_seconds / SERVO_LAG
        self.measured = self.measured + (self.commanded - self.measured) * min(1.0, lag)
        read = np.arange(len(self.commanded)) % 4 == self.round % 4
        self._taken = np.where(read, t, self._taken)
        measured = self.measured.copy()
        return Observation(
            self.round, t, self.commanded.copy(), measured, self._taken.copy(), np.empty((0, 7)), self._used
        )

    def ask(self, wish: Wish, end_by: int | None = None) -> Plan:
        """One plan, checked as the guard does it."""
        plan = self.body.plan(self.observation(), wish, end_by)
        plan = replace(
            plan,
            first=self._rules.rounded(plan.first),
            second=self._rules.rounded(plan.second),
            ending=[replace(point, joints=self._rules.rounded(point.joints)) for point in plan.ending],
        )
        rows = np.array([plan.first, plan.second, *(point.joints for point in plan.ending)])
        times = [point.seconds for point in plan.ending]
        broken = self._rules.broken(self.commanded, rows, times)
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
        """The guard ends the movement: the last ending, or whatever the gait knows that is not longer."""
        last = self.plans[-1]
        end_by = self.round + math.ceil(last.ending[-1].seconds / self.robot.round_seconds - 1e-6)
        if self._rng.random() < 0.5:  # braked at once, before the gait knew
            self.use(self._along(last, 1), LastPlan("ending"))
        while self.round < end_by:
            plan = self.ask(wish, end_by)
            self.use(plan.first, LastPlan("first"))
        if np.abs(self.commanded - self.plans[-1].ending[-1].joints).max() > 1e-4:
            self._fail("the robot is not at rest when the ending is over", wish)

    def _along(self, plan: Plan, rounds: int) -> JointVector:
        times = [0.0, *(point.seconds for point in plan.ending)]
        rows = np.array([self.commanded, *(point.joints for point in plan.ending)])
        t = rounds * self.robot.round_seconds
        after = int(np.clip(np.searchsorted(times, t), 1, len(times) - 1))
        part = min((t - times[after - 1]) / (times[after] - times[after - 1]), 1.0)
        return rows[after - 1] + (rows[after] - rows[after - 1]) * part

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
                    self.use(self._along(plan, 1), LastPlan("ending"))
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
        """Every ending on all feet; in every round feet on the floor that carry the robot and do not slide."""
        if not self.robot.legs or not self.rows:
            return math.inf
        ends = np.array([plan.ending[-1].joints for plan in self.plans])[:, self._legs.joints]
        for i, feet in enumerate(self._legs.feet(ends)):
            height, roll, pitch = pose_over(feet)
            above = (feet @ tilt(roll, pitch).T)[:, 2] + height
            if np.abs(above).max() > DOWN:
                self._fail(f"the ending of plan {i} leaves a foot {np.abs(above).max() * 1000:.0f} mm off the floor")
        feet = self._legs.feet(np.array(self.rows)[:, self._legs.joints])
        level, margins = carried(feet, np.array(self.centers))
        if margins.min() < MARGIN:
            i = int(margins.argmin())
            self._fail(f"in round {i} the robot is {margins[i] * 1000:.0f} mm from falling over")
        slides = sliding(level)
        if len(slides) and slides.max() > SLIDES:
            i = int(slides.argmax())
            self._fail(f"in round {i} a foot slides {slides[i] * 1000:.1f} mm over the floor")
        return float(margins.min())


def carried(feet: Array, centers: Array) -> tuple[Array, Array]:
    """On which feet does the robot rest? feet: rounds x legs x 3, in the body; centers: rounds x 3.

    The floor is the plane through three feet that has no foot below it and the center of mass above the triangle.
    Of several such planes, a foot about to land makes one, that with the most feet on it is the floor.
    Returns the feet in axes level with that floor, and the way from the center of mass to the edge.
    """
    most, best = np.full((2, len(feet)), -math.inf)
    level = np.zeros_like(feet)
    turns = np.linspace(0, 2 * math.pi, 180, endpoint=False)
    around = np.stack([np.cos(turns), np.sin(turns)])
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
        reach = (seen[..., :2] - center[:, None, :2]) @ around
        reach = np.where(seen[..., 2, None] > DOWN, -math.inf, reach)
        margin = np.where(flat | below, -math.inf, reach.max(1).min(1))
        fits = np.where(margin > 0, (np.abs(seen[..., 2]) < DOWN / 15).sum(1), 0) + margin  # margins are far below 1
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


def corner_poses(body: type[Body], robot: RobotDescription, own: MotionSettings, standing: JointVector) -> None:
    """Every pose of the allowed ranges ends in rest, there or as near as the legs reach, and the robot walks on."""
    limits = robot.pose_limits
    for pose in itertools.product(limits["height"], limits["roll"], limits["pitch"]):
        trial = Trial(body, robot, own, standing, seed=2)
        joints = trial.still().joints
        plan = trial.go(Wish((0.0, 0.0, 0.0), pose, joints, 0.1), round(8 / robot.round_seconds))
        if not plan.done:
            raise GaitFailed(f"The pose {pose} does not come to rest")
        speed = own.walk_speed / 2
        trial.go(Wish((speed, 0.0, 0.0), pose, joints, 0.1), round(6 / robot.round_seconds))
        way = sum(plan.velocity_estimate[0] for plan in trial.plans) * robot.round_seconds
        if way < speed:
            raise GaitFailed(f"In the pose {pose} the robot does not walk: {way:.2f} m in 6 s")
        trial.look()


__all__ = ["GaitFailed", "Seen", "Trial", "check", "corner_poses", "limb_wishes", "robot_for"]
