"""Our gait for robots with six legs of three joints: one clock for all legs, one family of gaits.

The family has one number, the `share` of a cycle that a foot spends in the air. On each side the lift runs from the
rear leg to the front leg, and the right side follows half a cycle behind the left:

    share 0.15: one foot in the air at a time        share 0.45: three feet, the tripod

Without other orders the speed decides about the share: the smallest that lifts the feet by LIFTS[0], or else as high as
can be. Aside that needs more feet in the air than ahead. A wish may name a gait, which keeps its share at all speeds.

A foot always takes the same time through the air; walking faster means less time on the floor. Each foot lifts a
little after the one behind it has landed, so at least three feet carry the robot at every moment, whatever the share.

Places of feet are kept in level axes: floor at z = 0, below the body's origin, turned with the body. Walking moves the
feet on the floor as one rigid body. A pose changes only how the body stands over them.

Every plan is checked as the guard will check it. One that fails is never sent: the body then follows the ending of the
plan before, which has passed. So whatever is wished for, the robot can always come to rest on all feet.

While the robot stands, a wish may name one leg and its three angles: that leg goes there slowly, and the other five
stay as they are. Every ending on the way puts its foot back where it stood; from farther away than an ending reaches it
stays in the air, and comes back before anything else happens. One joint of it may be named in `touch`: that goes on
slowly past its limits until its own metal ends it, never far ahead of its last reading, and every ending takes it back
to that reading, so that nothing presses any more.
"""

import itertools
import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from enum import Enum, auto

import numpy as np
from numpy.typing import NDArray

from hexodus_robot.motion.geometry import Array, Legs, Mass, from_body, into_body, pose_over
from hexodus_robot.motion.interface import JointVector, MotionSettings, Observation, Plan, Wish
from hexodus_robot.motion.limb import Limb
from hexodus_robot.motion.rules import Rules, Touch
from hexodus_robot.robotfile import RobotDescription

AIR = 0.36  # seconds a foot takes through the air. Shorter asks more of the servos than they have
STROKE = 0.045  # meters a foot on the floor moves back under the body, up to the speed at which the tripod is reached
LONG_STROKE = 0.07  # the most it may move, at higher speeds
SHARES = (0.15, 0.45)  # one foot in the air; tripod
GAITS = {"wave": SHARES[0], "ripple": 0.3, "tripod": SHARES[1]}  # 0.3: one foot of each side, the next as it lands
LAG = 0.9  # a foot lifts share/LAG of a cycle after the one behind it: 40 ms after that has landed
SHARE_RATE = 0.4  # how fast the share may change, as a part of itself in a second. Faster would pull feet back up
MORE_SHARES = np.array([0.2, 0.25, 0.3, 0.35, 0.4, 0.45])  # tried when the feet would stay lower than LIFTS[0]
LIFTS = (0.025, 0.018, 0.012)  # meters: the highest that the legs can do at this speed and in this pose
STRAY = 0.045  # meters a foot on the floor may be away from its middle place
SPLAY = 0.2  # radians the legs at the corners are turned toward straight out, where a step ahead asks less of the knee
LANDING_RATE = 0.06  # m/s: how fast the place where a foot will land may follow a change of the speed
LANDING_FIXED = 0.6  # part of the time in the air after which that place stays
LEAN = 0.17  # radians the lower leg leans outward in the middle place
ACCELERATION = 0.8  # m/s2
POSE_RATE = (0.04, 0.25, 0.25)  # m/s, rad/s, rad/s
SPEED_USED = 0.85  # part of a joint's speed that walking may ask for; the rest is for changes
ROOM = 0.02  # radians kept to the limits of a joint
WALK_ROOM = 0.1  # radians that a steady walk keeps, so that starting and turning still fit
CALMER = 0.6  # how fast the clock of the legs goes for a round that would ask too much of a knee
LANDED = 1e-3  # meters: a foot below this height carries the robot
SPARE = 0.015  # meters at least from the center of mass to the edge of what carries the robot
AROUND = np.array([[math.cos(a), math.sin(a)] for a in np.linspace(0, 2 * math.pi, 72)]).T
NOTHING = np.array([0.002, 0.002, 0.01])  # a slower wish than this is none
HEAVY = (0.015, 0.030)  # meters the center of mass may be off the middle: full speed; two thirds of it
ENDING = ((0.1, 0.7), (0.2, 0.4), (0.3, 0.1), (0.4, 0.0))  # seconds, and what is left of the height of a lifted foot
LOWERED = np.array([[left] for _, left in ENDING])
PARTS = np.array([1.0, 0.9, 0.8]), np.linspace(0.7, 0.1, 7)  # of a speed: mostly one of the first three can be walked
HIGH_PARTS = 1.0, 0.9, 0.8, 0.7, 0.6, 0.5
HALF = 0.5  # part of a joint's speed that an ending may ask for
ALONE_PACE = 0.4  # rad/s of a leg that moves alone
ALONE_LIFT = 0.02  # meters its foot comes back above the floor, if it was moved aside by more than ASIDE
ASIDE = 0.003  # meters
CLEAR = ALONE_LIFT - 0.001  # meters: nothing lower is a way back for a foot that was higher
WAY = np.linspace(0.0, 1.0, 21)[:, None]  # moments of a straight way of a leg, to look where its foot goes
TOUCH_PACE = math.radians(9.7)  # rad/s past the limits; the guard allows 10 degrees
TOUCH_LEAD = math.radians(6)  # that a touched joint goes ahead of its last reading; the guard allows 8
DEEP = 0.04  # meters below the floor that such a foot may be sent: room to find a floor that is not where it should be
SAME = 1e-4  # radians: the guard sent what we planned, which was rounded on the way


class _Mode(Enum):
    REST = auto()  # all feet down; the body may still change its pose
    WALK = auto()
    ALONE = auto()  # one leg moves, the others stand
    ENDING = auto()  # follows the ending of the last plan


@dataclass(frozen=True)
class _Stance:
    """Everything that goes from one round to the next."""

    feet: Array  # legs x 3, level axes
    pose: Array  # height, roll, pitch
    velocity: Array  # x, y, turn
    landing: Array  # legs x 2: where each foot in the air will come down, if the body stood still
    phase: float = 0.0  # of the clock, in cycles
    share: float = SHARES[0]
    skips: Sequence[bool] = ()  # stays down this once
    lifts: Sequence[int] = ()  # how often each leg was lifted since the order of steps came
    flies: Sequence[bool] = ()  # in the air: not a matter of height, which is small just after lifting. Empty: none
    rises: Sequence[tuple[float, float]] = ()  # of each foot's height: the part of the lift, and of the height before


class Body:
    """What `motion.program = "legged"` names. A copy of this file is a start for an own gait."""

    _stance: _Stance  # from reset() on

    def __init__(self, robot: RobotDescription, settings: MotionSettings) -> None:
        sides = sorted(math.copysign(1.0, leg.hip_at[1]) for leg in robot.legs)
        if sides != [-1, -1, -1, 1, 1, 1] or any(len(leg.joints) != 3 for leg in robot.legs):
            raise ValueError("The gait `legged` needs three legs with three joints on each side")
        self._robot, self._dt, self._names = robot, robot.round_seconds, list(robot.joints)
        self._legs, self._mass, self._rules = Legs(robot), Mass(robot.urdf), Rules(robot)
        self._leg_joints = self._legs.joints
        self._others = np.setdiff1d(np.arange(len(self._names)), self._leg_joints)
        side, along = np.sign(self._legs.hip[:, 1]), self._legs.hip[:, 0]
        rank = [int((along[side == s] < x).sum()) for s, x in zip(side, along, strict=True)]
        # how many legs of its side lift before it, and at which half of the cycle that side begins
        self._order = [(n, 0.0 if s > 0 else 0.5) for n, s in zip(rank, side, strict=True)]
        limits = np.array([joint.limits for joint in robot.joints.values()])[self._leg_joints]
        self._low, self._high = limits[..., 0], limits[..., 1]
        self._speed = np.array([joint.speed for joint in robot.joints.values()])[self._leg_joints]
        self._pose_range = np.array([robot.pose_limits[part] for part in ("height", "roll", "pitch")]).T
        self._easy = np.array([self._pose_range[:, 0].mean(), 0.0, 0.0])
        self._middle = self._middle_places()
        # the same for _step(), which counts leg by leg
        self._middles: list[tuple[float, float]] = [(x, y) for x, y, _ in self._middle.tolist()]
        self._around = float(np.hypot(self._middle[:, 0], self._middle[:, 1]).max())
        self._most = np.clip(robot.max_speed, 1e-9, [settings.walk_speed, settings.walk_speed, math.inf])
        self._slowest = max(SHARES[0], AIR / robot.step_cycle)
        self._shares = self._slowest, SHARES[1]  # the least and the most that the wished gait allows
        self._around_middle = [self._middle + np.array([x, y, LIFTS[-1]]) for x in (-0.02, 0.02) for y in (-0.02, 0.02)]
        self._ending_times = [max(i + 1, round(t / self._dt)) * self._dt for i, (t, _) in enumerate(ENDING)]
        numbers = {self._names[n]: i for i, n in enumerate(self._leg_joints.flat)}
        pairs = [pair for pair in robot.pair_limits if all(name in numbers for name in pair.joints)]
        self._pairs = [  # of both joints of all pairs: which joint of the legs, and its factor
            (
                np.array([numbers[pair.joints[n]] for pair in pairs], np.intp),
                np.array([pair.factors[n] for pair in pairs]),
            )
            for n in (0, 1)
        ]
        self._pair_most = np.array([pair.max for pair in pairs]) - WALK_ROOM
        self._mode = _Mode.REST
        self._alone: int | None = None  # the leg that is not where it stood, since the mode was ALONE
        self._touch: Touch | None = None
        self._sent: list[Plan] = []  # the last three, the newest first

    def _middle_places(self) -> Array:
        """Lower legs almost upright under a body at middle height, corner legs turned a little to the side."""
        l0, l1, l2 = self._legs.lengths.T
        rise = np.arcsin(np.clip((l2 * math.cos(LEAN) - self._pose_range[:, 0].mean()) / l1, -1, 1))
        reach = l0 + l1 * np.cos(rise) + l2 * math.sin(LEAN)
        aside = np.sign(self._legs.hip[:, 1]) * math.pi / 2 - self._legs.zero[:, 0]
        way = self._legs.zero[:, 0] + np.clip(aside, -SPLAY, SPLAY)
        places = np.stack([reach * np.cos(way), reach * np.sin(way), np.zeros_like(way)], -1)
        places[:, :2] += self._legs.hip[:, :2]
        return places

    # ------------------------------------------------------------ what a Body is asked for

    def reset(self, now: Observation) -> None:
        self._limb, self._sent = Limb(self._robot), []
        self._counting: int | None = None  # the order whose steps are counted
        self._stay(_known(now), [0] * len(self._order))
        self._kept = self._stance.pose
        self._aimed: tuple[object, Array] | None = None
        self._fitted: tuple[object, tuple[Array, float, float]] | None = None
        self._slowed: tuple[object, float] | None = None
        self._heavy: tuple[Array, float] | None = None
        self._center = np.zeros(3)

    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
        joints, velocity, self._touch = _known(now), np.array(wish.velocity), self._rules.touched(now, wish)
        velocity[np.abs(velocity) < NOTHING] = 0.0
        named = GAITS.get(wish.gait or "")
        self._shares = (self._slowest, SHARES[1]) if named is None else (max(named, self._slowest),) * 2
        self._count(wish)
        if self._all_stepped():
            velocity[:] = 0.0
        off = bool(self._sent) and bool(
            np.abs((joints - self._sent[0].first)[self._leg_joints]).max() > SAME  # the guard sent something else
        )
        if end_by is not None:  # the wish now names the joints where the ending has them: go there at once
            wish = replace(wish, within=self._dt)
            self._limb.at_once()

        leg = None if velocity.any() else self._leg_of(wish)
        far = self._mode is _Mode.ALONE and self._away(self._sent[0].ending[-1].joints)
        if (
            end_by is not None
            or (self._mode is _Mode.WALK and (not velocity.any() or _ending_began(now, off)))
            or (self._mode is _Mode.ALONE and not far and (leg != self._alone or _ending_began(now, off)))
        ):
            self._end()
        if self._mode is _Mode.ENDING:
            plan, arrived = self._follow_ending(now, joints, wish, end_by, off)
            if end_by is not None or not arrived:
                return plan
            far = self._away(joints)
            if far:
                self._mode = _Mode.ALONE
            else:
                self._stay(joints, self._stance.lifts)
            if self._all_stepped():
                velocity[:] = 0.0
        elif off and self._mode is _Mode.WALK:
            self._take_over(joints)
        elif off and self._mode is not _Mode.ALONE:  # that one goes on from wherever it is
            self._stay(joints, self._stance.lifts)
        if far and self._alone is not None and (leg != self._alone or not self._carried_without(self._alone, joints)):
            plan = self._move_one(now, joints, wish, self._alone, self._way_back(joints))
        elif leg is None:
            plan = self._go(now, joints, wish, velocity)
        elif self._carried_without(leg, joints):
            goal = np.array([wish.leg[name] for name in self._robot.legs[leg].joints])
            plan = self._move_one(now, joints, wish, leg, goal)
        else:
            plan = None
        if plan is None:  # what is wished for cannot be done from here
            self._end()
            plan, _ = self._follow_ending(now, joints, wish, None, off)
        return plan

    # ------------------------------------------------------------ steps

    def _count(self, wish: Wish) -> None:
        until = wish.until if wish.until and wish.until.unit == "steps" else None
        if until and until.number != self._counting:
            self._stance = replace(self._stance, lifts=[0] * len(self._order))
        self._counting, self._most_lifts = (until.number, until.amount) if until else (None, math.inf)

    def _steps(self) -> int:
        """How often every leg has moved: lifted, and down again. One in the air when the count began counts later."""
        flies = self._stance.flies or [False] * len(self._order)
        return max(0, min(n - flying for n, flying in zip(self._stance.lifts, flies, strict=True)))

    def _all_stepped(self) -> bool:
        return self._steps() >= self._most_lifts

    # ------------------------------------------------------------ rest and ending

    def _stay(self, joints: JointVector, lifts: Sequence[int]) -> None:
        """All feet are down, with these joints."""
        self._joints = joints[self._leg_joints]
        feet = self._legs.feet(self._joints)
        pose = pose_over(feet)
        self._stance = _Stance(from_body(feet, pose), pose, np.zeros(3), feet[:, :2], lifts=lifts)
        self._mode, self._alone = _Mode.REST, None
        self._aimed = None

    def _take_over(self, joints: JointVector) -> None:
        """While walking the guard used another target than ours, for example the second of the plan before."""
        feet = self._legs.feet(joints[self._leg_joints])
        down = self._stance.feet[:, 2] < LANDED
        pose = pose_over(feet[down])
        feet = from_body(feet, pose)
        feet[down, 2] = 0.0
        self._stance = replace(self._stance, feet=feet, pose=pose)

    def _end(self) -> None:
        if self._mode is not _Mode.ENDING:
            self._mode, self._braked = _Mode.ENDING, 0

    def _follow_ending(
        self, now: Observation, joints: JointVector, wish: Wish, end_by: int | None, off: bool
    ) -> tuple[Plan, bool]:
        """One round further on the way of the last plan. True: the robot is at rest already."""
        dt, start = self._dt, joints[self._leg_joints]
        times, places = np.zeros(1), start[None]
        late = 0.0  # how far along its way the robot is
        nearest = math.inf
        # When our plans came too late, the guard goes on with one before; after two of them it plays its ending.
        for plan in self._sent if off else self._sent[:1]:
            knots = np.array([0.0, dt, *(dt + point.seconds for point in plan.ending)])
            rows = np.array([plan.first, plan.second, *(point.joints for point in plan.ending)])[:, self._leg_joints]
            grid = np.arange(0.0, knots[-1] + dt, dt) if off else np.zeros(1)
            away = np.abs(_between(knots, rows, grid) - start).max((1, 2))
            if away.min() < nearest - 1e-6:
                times, places, nearest, late = knots, rows, float(away.min()), float(grid[away.argmin()])
        end = places[-1]
        arrived = bool(np.abs(end - start).max() < SAME)
        if end_by is not None:
            late = max(late, times[-1] - (end_by - now.round) * dt)
        ahead = times > late + dt / 100
        if arrived or not ahead.any():  # at rest; or out of time, then as fast as the joints can
            times, places = np.array([dt]), end[None]
        else:
            times, places = times[ahead] - late, places[ahead]
        if off and end_by is None:
            times = times + dt * self._rounds_missing(np.abs(places[0] - start), round(float(times[0]) / dt))
        times, places = np.array([0.0, *times]), np.concatenate([start[None], places])
        rest = [float(t) - 2 * dt for t in times if t > 2 * dt + dt / 100]
        while len(rest) < 2:
            rest.append((rest[-1] if rest else 0.0) + dt)
        # The guard may go to the first way point from the first target too; then it needs more than one round.
        if rest[0] < 1.5 * dt and rest[1] > 2.5 * dt:
            rest[0] = 2 * dt
        rows = _between(times, places, np.array([dt, 2 * dt, *(2 * dt + t for t in rest)]))
        # One more round as before, to the second target of the last plan. Then straight to the way point at rest.
        slowing = max(1, round(ENDING[0][0] / dt))
        speed = self._stance.velocity * (1.0 if self._braked == 0 else 0.5 if self._braked <= slowing else 0.0)
        self._braked += 1
        # The limb waits: with feet in the air it could move the center of mass off the others.
        held = end_by is None
        return self._send(self._joined(now, joints, wish, rows, rest, speed, reached=arrived, held=held)), arrived

    def _rounds_missing(self, way: Array, rounds: int) -> int:
        """Rounds more that the joints need for this way, although the guard may begin its last part a round late."""
        step = float((way / (self._speed * self._dt)).max())
        needed = rounds
        while step > HALF * needed and (needed < 3 or step > 0.95 * needed * (needed - 2) / (needed - 1)):
            needed += 1
        return needed - rounds

    # ------------------------------------------------------------ going on

    def _go(self, now: Observation, joints: JointVector, wish: Wish, velocity: Array) -> Plan | None:
        """Walks, changes the pose, or stands. None: every way there breaks a rule."""
        goal = self._aim(wish, bool(velocity.any()))
        speed, lift = velocity, LIFTS[-1]
        if velocity.any():
            velocity = velocity * self._speed_left(joints)
            speed, lift, share = self._fit(velocity * self._slower(wish, velocity))
            self._shares = share, self._shares[1]
        if self._mode is _Mode.REST and not speed.any() and np.abs(goal - self._stance.pose).max() < 1e-6:
            rows = np.repeat(self._joints[None], 4, 0)
            times, reached = [self._dt, 2 * self._dt], not velocity.any()
            return self._send(self._joined(now, joints, wish, rows, times, np.zeros(3), reached))
        # If everything together is too much: without the change of the pose, then with a lower lift, as feet may need
        # it that leave their first place late; then only steps that bring the feet back. Then, on its way, with slower
        # legs for this round, for a foot that comes back from farther away than in a steady walk; else it would halt.
        # At rest, a pose in which every leg has room. A body on its way keeps that room, also in its endings, so that
        # every foot can still be lifted afterward: over a tilted body a lift asks for a little more of the hip.
        still, zero = self._stance.pose, np.zeros(3)
        slow_room = ROOM if self._stance.velocity.any() else 0.0
        ways: list[tuple[Array | None, Array, float, float, float]] = [(None, goal, lift, 0.0, 1.0)]
        if self._mode is _Mode.WALK or speed.any():
            ways = [(speed, goal, lift, ROOM, 1.0)]
            if np.abs(goal - still).max() > 1e-6:
                ways.append((speed, still, lift, ROOM, 1.0))
            if lift > LIFTS[-1]:
                ways.append((speed, still, LIFTS[-1], ROOM, 1.0))
            ways.append((zero, still, LIFTS[-1], slow_room, 1.0))
            if self._mode is _Mode.WALK:
                ways.append((speed, still, lift, ROOM, CALMER))
            if self._mode is _Mode.REST:
                ways.append((None, self._easy, lift, 0.0, 1.0))
        # What two ways share is not calculated again: on the smallest computer the longest plan has no time to spare.
        # The limb may even plan only once a round, as it goes on a little with each plan.
        limb, walked, first, second = None, None, self._stance, self._stance
        for pace, pose, height, room, clock in ways:
            stance = self._stance
            if pace is None:
                first = replace(stance, pose=self._lean(stance.pose, pose))
                second = replace(stance, pose=self._lean(first.pose, pose))
                times, ending = [self._dt, 2 * self._dt], [second.feet, second.feet]
            else:
                if self._mode is _Mode.REST:
                    stance = self._begin(stance, speed, pace)
                if walked == (pace is zero, clock):  # only the pose or the lift is another
                    first = self._lifted_to(height, stance, first, pose)
                    second = self._lifted_to(height, first, second, pose)
                else:
                    first = self._step(stance, pace, pose, height, clock)
                    second = self._step(first, pace, pose, height, clock)
                walked = pace is zero, clock
                times, ending = self._ending_times, self._ending(second)
            feet = np.array([first.feet, second.feet, *ending])
            poses = np.array([first.pose, second.pose, *[second.pose] * len(ending)])
            if pace is not None and not self._stands(feet[:2], poses[:2]):
                continue
            legs = self._legs.angles(into_body(feet, poses))
            if limb is None or len(limb.ending) != len(times) or limb.ending[0].seconds != times[0]:
                limb = self._limb.plan(now, wish, times)
            if self._allowed(joints, self._with_legs(limb, legs), room):
                plan = self._joined(now, joints, wish, legs, times, first.velocity, reached=False, limb=limb)
                self._mode, self._stance = _Mode.REST if pace is None else _Mode.WALK, first
                self._joints = plan.first[self._leg_joints]
                x, y, turn = speed.tolist()
                return self._send(replace(plan, aims=(x, y, turn) if velocity.any() else None))
        return None

    def _leg_of(self, wish: Wish) -> int | None:
        """The leg that shall move alone."""
        return next((i for i, leg in enumerate(self._robot.legs) if set(wish.leg) == set(leg.joints)), None)

    def _carried_without(self, leg: int, joints: JointVector) -> bool:
        """Whether the other legs carry the robot."""
        if self._mode is _Mode.REST:
            self._joints = joints[self._leg_joints]  # where all of them stand, and where this one comes back to
        self._speed_left(joints)  # finds the center of mass
        return self._stands(self._lifted(leg)[None], self._stance.pose[None])

    def _lifted(self, leg: int) -> Array:
        feet = self._stance.feet.copy()
        feet[leg, 2] = ALONE_LIFT
        return feet

    def _away(self, joints: JointVector) -> bool:
        """The leg that moves alone is not back where it stood."""
        alone = self._alone
        return alone is not None and bool(np.abs(joints[self._leg_joints][alone] - self._joints[alone]).max() > SAME)

    def _move_one(self, now: Observation, joints: JointVector, wish: Wish, leg: int, goal: Array) -> Plan | None:
        """One round for a leg that moves alone. None: no good end is left."""
        here: Array = joints[self._leg_joints][leg]
        foot = self._foot_at(leg, goal)
        if foot[2] < -DEEP:
            goal = self._angles_at(leg, np.array([foot[0], foot[1], -DEEP]))
            if np.isnan(goal).any():
                goal = here
        touched, read = None, math.nan
        if self._touch and self._touch.joint in self._robot.legs[leg].joints:
            touched, read = self._robot.legs[leg].joints.index(self._touch.joint), self._touch.read
            goal = goal.copy()  # never far ahead of where it is
            goal[touched] = np.clip(goal[touched], read - TOUCH_LEAD, read + TOUCH_LEAD)
            if math.isnan(read):
                goal = here
        for aim in (goal, here):  # it stays where it is when from farther away it would not come back
            first = self._one_round(leg, here, aim)
            second = self._one_round(leg, first, aim)
            rest = second.copy()  # where an ending leaves the leg that stays in the air
            if touched is not None and not math.isnan(read):
                side = self._rules.side(int(self._leg_joints[leg, touched]), float(second[touched]))
                rest[touched] = side * min(side * first[touched], side * second[touched], side * read)
            for ways in self._endings_alone(leg, second, rest):
                times: list[float] = []
                for start, end in itertools.pairwise((second, *ways)):
                    needed = float((np.abs(end - start) / (0.9 * HALF * self._speed[leg])).max())
                    times.append((times[-1] if times else 0.0) + self._dt * max(3, math.ceil(needed / self._dt)))
                rows = np.repeat(self._joints[None], 4, 0)
                rows[:, leg] = first, second, *ways
                plan = self._joined(now, joints, wish, rows, times, np.zeros(3), reached=False)
                if self._allowed(joints, plan, 0.0):
                    self._mode, self._alone = _Mode.ALONE, leg
                    return self._send(plan)
        return None

    def _one_round(self, leg: int, here: Array, aim: Array) -> Array:
        """Past its limits a joint goes on slowly."""
        there, past = _toward(here, aim, ALONE_PACE * self._dt), TOUCH_PACE * self._dt
        low, high = np.minimum(here, self._low[leg]), np.maximum(here, self._high[leg])
        return np.clip(there, low - past, high + past)

    def _endings_alone(self, leg: int, second: Array, rest: Array) -> Iterator[tuple[Array, Array]]:
        """Home, or if that is too far or leads through the floor, a stay in the air from where a way leads home."""
        home: Array = self._joints[leg]
        foot, above = self._foot_at(leg, second), self._above(leg)
        if np.hypot(*(foot - self._stance.feet[leg])[:2]) <= ASIDE:
            above, clear = (second + home) / 2, True  # straight down, or up
        else:
            clear = self._is_clear(leg, second, above)
        if clear:
            yield above, home
        if self._foot_at(leg, rest)[2] >= ALONE_LIFT:
            raised = self._raised(leg, rest)
            if self._is_clear(leg, rest, self._above(leg)) or self._is_clear(leg, rest, raised):
                yield rest, rest
        if not clear:
            yield above, home

    def _way_back(self, joints: JointVector) -> Array:
        """Over the place where it stood; where its foot would scrape the floor on the way, first up."""
        assert self._alone is not None
        here, above = joints[self._leg_joints][self._alone], self._above(self._alone)
        return above if self._is_clear(self._alone, here, above) else self._raised(self._alone, here)

    def _above(self, leg: int) -> Array:
        return self._angles_at(leg, self._lifted(leg)[leg])

    def _raised(self, leg: int, here: Array) -> Array:
        raised = np.clip(here, self._low[leg], self._high[leg])
        raised[1] = self._high[leg, 1]
        return raised

    def _is_clear(self, leg: int, start: Array, end: Array) -> bool:
        """On a straight way of the joints the foot stays off the floor, or no lower than it began."""
        legs = np.repeat(self._joints[None], len(WAY), 0)
        legs[:, leg] = start + (end - start) * WAY
        heights = from_body(self._legs.feet(legs), self._stance.pose)[:, leg, 2]
        return bool(heights.min() >= min(CLEAR, heights[0] - 0.001))

    def _foot_at(self, leg: int, angles: Array) -> Array:
        """Where the foot of one leg is with these angles, in level axes."""
        legs = self._joints.copy()
        legs[leg] = angles
        return from_body(self._legs.feet(legs), self._stance.pose)[leg]

    def _angles_at(self, leg: int, foot: Array) -> Array:
        feet = self._stance.feet.copy()
        feet[leg] = foot
        return self._legs.angles(into_body(feet, self._stance.pose))[leg]

    def _step(self, was: _Stance, goal: Array, pose: Array, lift: float, clock: float = 1.0) -> _Stance:
        """The next round of a walk. clock: how fast that of the legs goes.

        Leg by leg in plain numbers: for so few, arrays take several times as long."""
        dt, asked = self._dt, self._foot_speed(goal)
        # the clock, and the share that the speed asks for
        share = max(_share(asked, *self._shares), was.share * (1 - SHARE_RATE * dt))
        share = min(share, was.share * (1 + SHARE_RATE * dt))
        turned = clock * share / AIR * dt + min(0.0, 2 * (share - was.share) / LAG)
        cycle = AIR / share
        before = [(was.phase - rank * was.share / LAG - half) % 1.0 for rank, half in self._order]
        after = [
            place + turned - rank * (share - was.share) / LAG
            for place, (rank, _) in zip(before, self._order, strict=True)
        ]
        turns = [place >= 1.0 for place in after]
        lifts = [turn and n < self._most_lifts for turn, n in zip(turns, was.lifts, strict=True)]
        stays = [turn and not lift for turn, lift in zip(turns, lifts, strict=True)]  # it has made all its steps
        after = [place - stay for place, stay in zip(after, stays, strict=True)]
        lifted = [n + lift for n, lift in zip(was.lifts, lifts, strict=True)]
        flew = [place < was.share and not skips for place, skips in zip(before, was.skips, strict=True)]

        # how fast the body goes: no foot on the floor may be left behind too far before its turn comes
        aim = goal * min(1.0, _speed_at(share) / max(asked, 1e-9))
        aims, feet, part = self._foot_speeds(aim), was.feet.tolist(), 1.0
        flies = [lift or (flown and place < share) for lift, flown, place in zip(lifts, flew, after, strict=True)]
        rest = 0.0  # seconds until the last foot is down for good, when the number of steps is given
        if self._most_lifts < math.inf:
            for leg, n in enumerate(lifted):
                to_come = self._most_lifts - n + share - after[leg] % 1.0
                rest = max(rest, to_come * cycle if n < self._most_lifts or flies[leg] else 0.0)
        for leg, (x, y, _) in enumerate(feet):
            if not flies[leg]:
                (middle_x, middle_y), left = self._middles[leg], (1 - after[leg]) * cycle / clock
                if lifted[leg] >= self._most_lifts:
                    left = rest
                part = min(part, _longest(x - middle_x, y - middle_y, aims[leg][0] * left, aims[leg][1] * left, STRAY))
        change = aim * part - was.velocity
        x, y, turn = change.tolist()
        size = max(math.hypot(x, y), abs(turn) * self._around)
        velocity = was.velocity + change * min(1.0, ACCELERATION * dt / max(size, 1e-9))

        way_x, way_y, turn = (velocity * dt).tolist()
        c, s = math.cos(turn), math.sin(turn)

        def back(x: float, y: float) -> tuple[float, float]:
            """Where a place on the floor lies after the body has gone on."""
            x, y = x - way_x, y - way_y
            return c * x + s * y, c * y - s * x

        speeds, landing = self._foot_speeds(velocity), was.landing.tolist()
        rises = [(0.0, 1.0)] * len(feet)
        for leg, ((x, y, z), (land_x, land_y)) in enumerate(zip(feet, landing, strict=True)):
            # feet on the floor go back as one rigid body; so do the others, and they catch up from there
            (x, y), (land_x, land_y) = back(x, y), back(land_x, land_y)

            # where a foot comes down: so far ahead that its middle place lies in the middle of its time on the floor
            s0 = 0.0 if lifts[leg] else before[leg] / was.share
            s1 = min((after[leg] - 1.0 if lifts[leg] else after[leg]) / share, 1.0)
            in_air, on_floor = (1 - s1) * AIR, (1 - share) * cycle / 2
            best_x = self._middles[leg][0] + speeds[leg][0] * in_air + aims[leg][0] * on_floor - land_x
            best_y = self._middles[leg][1] + speeds[leg][1] * in_air + aims[leg][1] * on_floor - land_y
            near = 1.0
            if not lifts[leg]:
                rate = LANDING_RATE * dt if s1 < LANDING_FIXED else 0.0
                near = min(rate / max(math.hypot(best_x, best_y), 1e-9), 1.0)
            land_x, land_y = land_x + best_x * near, land_y + best_y * near

            if lifts[leg] or flew[leg]:
                done = 1 - (1 - _across(s1)) / max(1 - _across(s0), 1e-12)
                x, y = x + (land_x - x) * done, y + (land_y - y) * done
                left = (1 - s1) / max(1 - s0, 1e-12)
                rise = _up(s1) - _up(s0) * left
                z, rises[leg] = max(lift * rise + z * left, 0.0), (rise, left)
            feet[leg], landing[leg] = (x, y, z), (land_x, land_y)
        skips = [(skip or stay) and place < share for skip, stay, place in zip(was.skips, stays, after, strict=True)]
        phase = (was.phase + turned) % 1.0
        return _Stance(
            np.array(feet),
            self._lean(was.pose, pose),
            velocity,
            np.array(landing),
            phase,
            share,
            skips,
            lifted,
            flies,
            rises,
        )

    def _lifted_to(self, lift: float, was: _Stance, step: _Stance, pose: Array) -> _Stance:
        """The same step from `was`, with another lift and another pose."""
        feet, (rise, left) = step.feet.copy(), np.array(step.rises).T
        feet[:, 2] = np.maximum(lift * rise + was.feet[:, 2] * left, np.where(left != 1, 0.0, was.feet[:, 2]))
        return replace(step, feet=feet, pose=self._lean(was.pose, pose))

    def _begin(self, stance: _Stance, goal: Array, pace: Array) -> _Stance:
        """From rest: chooses which foot lifts first, so that none is left behind too far, and the worst goes first."""
        share = _share(self._foot_speed(goal), *self._shares)
        begins = np.array([rank * share / LAG + half for rank, half in self._order])
        waits = (begins - begins[:, None]) % 1.0  # row: begin with this leg; column: cycles until that leg lifts
        waits[waits > 1 - 1e-9] = 0.0
        away = stance.feet[:, :2] - self._middle[:, :2]
        behind = away - np.array(self._foot_speeds(pace)) * (waits * AIR / share)[..., None]
        worst = np.hypot(behind[..., 0], behind[..., 1]).max(1) + (np.hypot(away[:, 0], away[:, 1]) * waits).max(1) / 10
        leg = int(worst.argmin())
        # A little before its turn: then the first step lifts it like every other, with a new place to land. If it began
        # in the air, it would come down where it was although the body has gone on: feet strayed by 11 cm.
        phase = float(begins[leg] - 1e-9) % 1.0
        place = (phase - begins) % 1.0
        return replace(stance, phase=phase, share=share, skips=(place < share).tolist())

    def _ending(self, stance: _Stance) -> Array:
        """Feet at each way point: the body slows down within the first part, lifted feet go straight down."""
        way = stance.velocity * self._ending_times[0] / 2
        c, s = math.cos(-way[2]), math.sin(-way[2])
        feet = np.repeat(stance.feet[None], len(ENDING), 0)
        feet[..., :2] = (stance.feet[:, :2] - way[:2]) @ np.array([[c, s], [-s, c]])
        feet[..., 2] *= LOWERED
        return feet

    def _lean(self, pose: Array, goal: Array) -> Array:
        """One round toward the pose, all three parts arriving together."""
        way = goal - pose
        rounds = max(abs(part) / (rate * self._dt) for part, rate in zip(way.tolist(), POSE_RATE, strict=True))
        return goal if rounds <= 1 else pose + way / rounds

    # ------------------------------------------------------------ what can be done

    def _foot_speeds(self, velocity: Array) -> list[tuple[float, float]]:
        """How fast the body passes over the middle place of each foot."""
        ahead, aside, turn = velocity.tolist()
        return [(ahead - turn * y, aside + turn * x) for x, y in self._middles]

    def _foot_speed(self, velocity: Array) -> float:
        return max(math.hypot(x, y) for x, y in self._foot_speeds(velocity))

    def _speed_left(self, joints: JointVector) -> float:
        """With the limb far out the center of mass moves off the middle, and the robot walks slower."""
        others = joints[self._others]
        if self._heavy is None or np.abs(self._heavy[0] - others).max(initial=0) > 0.05:  # there may be no others
            self._center = self._mass.center(dict(zip(self._names, joints.tolist(), strict=True)))
            self._heavy = others.copy(), float(np.interp(math.hypot(*self._center[:2]), HEAVY, (1.0, 2 / 3)))
        return self._heavy[1]

    def _stands(self, feet: Array, poses: Array) -> bool:
        """At each of these moments the feet on the floor carry the center of mass with something to spare."""
        away = feet - from_body(self._center[None, None], poses)
        return bool(np.where(feet[..., 2:] < LANDED, away[..., :2] @ AROUND, -1.0).max(1).min() > SPARE)

    def _slower(self, wish: Wish, velocity: Array) -> float:
        """The part of this speed at which the feet still lift by LIFTS[0], for a walk of an ordered distance or angle:
        on a carpet lower feet brush the pile, and the robot would not get there. 1: nothing helps, or a gait is named,
        which keeps its speed."""
        until = wish.until
        if not until or until.unit == "steps" or wish.gait:
            return 1.0
        if until.unit == "meters":
            velocity = velocity * (1, 1, 0)  # without what the heading needs
        key = until.number, velocity.tobytes()
        if not self._slowed or self._slowed[0] != key:  # once for an order
            self._slowed = key, next((part for part in HIGH_PARTS if self._fit(velocity * part)[1] == LIFTS[0]), 1.0)
        return self._slowed[1]

    def _fit(self, velocity: Array) -> tuple[Array, float, float]:
        """The fastest walk in this direction that the legs can do in the present pose, how high the feet lift, and the
        least share for that."""
        pose = self._stance.pose
        key = (velocity.tobytes(), pose.tobytes(), self._shares)
        if self._fitted and self._fitted[0] == key:
            return self._fitted[1]
        speed = velocity / max(1.0, float(np.linalg.norm(velocity / self._most)))  # as the guard limits it
        speed = speed * min(1.0, _speed_at(self._shares[1]) / max(self._foot_speed(speed), 1e-9))
        least, most = self._shares
        found = speed * 0.0, LIFTS[-1], least
        fastest = self._foot_speed(speed)
        for parts in PARTS if fastest > 1e-9 else ():
            shares = np.array([_share(fastest * part, least, most) for part in parts.tolist()])
            good = np.argwhere(self._cycles_fit(speed, parts, shares, pose))
            if not len(good):
                continue
            row, lift = good[0].tolist()  # the first is the fastest, and of these the one that lifts the feet highest
            speed = speed * parts[row]
            found = speed, LIFTS[lift], least
            more = MORE_SHARES[
                np.searchsorted(MORE_SHARES, shares[row] + 1e-9) : np.searchsorted(MORE_SHARES, most, "right")
            ]
            if lift and len(more):  # shorter steps, more often: the knees have time to lift higher
                fits = self._cycles_fit(speed, np.ones(len(more)), more, pose)
                best = np.where(fits.any(1), fits.argmax(1), len(LIFTS))
                if best.min() < lift:
                    found = speed, LIFTS[best.min()], float(more[best.argmin()])
            break
        self._fitted = key, found
        return found

    def _cycles_fit(self, speed: Array, parts: Array, shares: Array, pose: Array) -> NDArray[np.bool_]:
        """parts x lifts: does a whole steady cycle at this part of the speed, with the share that belongs to it, stay
        inside limits and joint speeds?"""
        foot = np.array(self._foot_speeds(speed))
        floor = AIR * (1 - shares) / shares  # seconds on the floor
        along = MOMENTS_ACROSS * (AIR + floor[:, None]) - MOMENTS * AIR - floor[:, None] / 2  # seconds of body speed
        feet = np.empty((len(parts), len(LIFTS), len(MOMENTS), len(foot), 3))
        feet[..., :2] = self._middle[:, :2] + ((parts[:, None] * along)[..., None, None] * foot)[:, None]
        feet[..., 2] = MOMENTS_UP[..., None]
        angles = self._legs.angles(into_body(feet.reshape(-1, 3), pose).reshape(feet.shape))
        with np.errstate(invalid="ignore"):
            inside = (angles > self._low + WALK_ROOM) & (angles < self._high - WALK_ROOM)
            slow = np.abs(angles[:, :, 1:] - angles[:, :, :-1]) < self._speed * (SPEED_USED * AIR * MOMENTS[1])
        fits = inside.all((2, 3, 4)) & slow.all((2, 3, 4))
        joints = angles.reshape(*angles.shape[:3], -1)
        # the two of a pair at their worst, even if never at the same moment
        worst = sum((joints[..., numbers] * factors).max(2) for numbers, factors in self._pairs)
        return fits & (worst < self._pair_most).all(2)

    def _aim(self, wish: Wish, walking: bool) -> Array:
        """The wished pose, or the nearest one that the legs can reach."""
        key = (wish.pose, walking)
        if self._aimed is None or self._aimed[0] != key:
            asked = np.where(np.isnan(wish.pose), self._kept, wish.pose)
            self._aimed = key, self._nearest(asked, walking)
        return self._aimed[1]

    def _nearest(self, asked: Array, walking: bool) -> Array:
        now = self._stance.pose
        if not walking and np.abs(asked - now).max() < 1e-6:
            return now
        sets = [self._stance.feet] if self._mode is _Mode.REST else []
        if walking or not sets:
            sets += self._around_middle
        feet, room = np.concatenate(sets), WALK_ROOM if walking else ROOM

        def reached(poses: Array) -> NDArray[np.bool_]:
            seen = into_body(feet, poses).reshape(len(poses), len(sets), *self._middle.shape)
            angles = self._legs.angles(seen)
            with np.errstate(invalid="ignore"):
                return ((angles > self._low + room) & (angles < self._high - room)).all((1, 2, 3))

        if reached(asked[None])[0]:
            return asked
        # As far as the straight way goes, then each part by itself as near as it can.
        steps = np.linspace(1.0, 0.0, 17)[:, None]
        for start in (now, self._easy):
            line = start + steps * (asked - start)
            fits = reached(line)
            if fits.any():
                best = line[int(fits.argmax())]
                for part in (1, 2, 0):
                    line = np.repeat(best[None], len(steps), 0)
                    line[:, part] += steps[:, 0] * (asked[part] - best[part])
                    best = line[int(reached(line).argmax())]
                return best
        return now

    # ------------------------------------------------------------ the plan itself

    def _joined(
        self,
        now: Observation,
        joints: JointVector,
        wish: Wish,
        legs: Array,
        times: list[float],
        velocity: Array,
        reached: bool,
        held: bool = False,
        limb: Plan | None = None,
    ) -> Plan:
        """Legs and limb in one plan. legs: first, second, way points x legs x 3. limb: its part, if it is known."""
        plan = self._with_legs(limb or self._limb.plan(now, wish, times, held=held), legs)
        done = reached and plan.done and bool(np.abs(legs - joints[self._leg_joints]).max() < SAME)
        x, y, turn = velocity.tolist()
        coasts = self._dt + self._ending_times[0] / 2  # see _follow_ending
        return replace(plan, velocity_estimate=(x, y, turn), done=done, coasts=coasts, steps=self._steps())

    def _with_legs(self, plan: Plan, legs: Array) -> Plan:
        for row, angles in zip((plan.first, plan.second, *(p.joints for p in plan.ending)), legs, strict=True):
            row[self._leg_joints] = angles
        return plan

    def _allowed(self, joints: JointVector, plan: Plan, room: float) -> bool:
        rows = np.array([plan.first, plan.second, *(point.joints for point in plan.ending)])
        rows = self._rules.rounded(rows, joints, self._touch)
        legs = rows[:, self._leg_joints]
        if room and not ((legs > self._low + room) & (legs < self._high - room)).all():
            return False
        times = [point.seconds for point in plan.ending]
        # Half speed in the ending: whoever joins it a round late can still follow it.
        ways = np.abs(legs[2:] - legs[1:-1]).max((1, 2))
        slow = bool((ways <= HALF * self._speed.min() * np.diff([0.0, *times])).all())
        # The way there from the first target may become a round shorter (see _follow_ending).
        slow = slow and bool(np.abs(legs[2] - legs[0]).max() <= 0.75 * self._speed.min() * times[0])
        return slow and self._rules.broken(joints, rows, times, self._touch) is None

    def _send(self, plan: Plan) -> Plan:
        self._sent = [plan, *self._sent[:2]]
        return plan


def _known(now: Observation) -> JointVector:
    return np.where(np.isnan(now.commanded), now.measured, now.commanded)


def _toward(here: Array, goal: Array, most: float) -> Array:
    """All joints arrive together, none goes farther than `most`."""
    way = goal - here
    return here + way * min(1.0, most / max(float(np.abs(way).max()), 1e-9))


def _ending_began(now: Observation, off: bool) -> bool:
    return off and now.last_plan.used == "ending"


def _between(times: Array, places: Array, at: Array) -> Array:
    """Straight lines between the places; at the last one after the end."""
    i = np.clip(np.searchsorted(times, at, side="right") - 1, 0, max(len(times) - 2, 0))
    j = np.minimum(i + 1, len(times) - 1)
    part = np.clip((at - times[i]) / np.where(j > i, times[j] - times[i], 1.0), 0, 1)
    return places[i] + (places[j] - places[i]) * part.reshape(-1, *[1] * (places.ndim - 1))


def _share(foot_speed: float, least: float, most: float) -> float:
    """At full stroke: slower means more time on the floor."""
    return min(max(foot_speed * AIR / (STROKE + foot_speed * AIR), least), most)


def _speed_at(share: float) -> float:
    return LONG_STROKE * share / ((1 - share) * AIR)


def _longest(x: float, y: float, back_x: float, back_y: float, most: float) -> float:
    """The largest part of the way back that leaves a foot at x, y within `most`, or at least no farther than it is."""
    square = back_x**2 + back_y**2
    if square <= 1e-9:  # it lifts at once
        return 1.0
    along = x * back_x + y * back_y
    room = max(most**2 - x**2 - y**2, 0.0)
    return min(max((along + math.sqrt(along**2 + square * room)) / square, 0.0), 1.0)


def _across(s: float) -> float:
    """Way of a foot over the floor, 0 to 1. Nearly even: the knees have no speed to spare for a softer one."""
    return _even(min(s / 0.95, 1.0), 0.12)  # there before it is down, or it would scrape


def _up(s: float) -> float:
    """Height of a foot in the air: 0, 1 in the middle, 0."""
    return _even(1 - abs(2 * s - 1), 0.15)


def _even(s: float, edge: float) -> float:
    """From 0 to 1 at even speed, but for a soft part of this length at both ends."""
    top = 1 / (1 - edge)
    if s < edge:
        return top * s**2 / (2 * edge)
    if s > 1 - edge:
        return 1 - top * (1 - s) ** 2 / (2 * edge)
    return top * (s - edge / 2)


# A foot's way through the air at moments evenly spread over it, for each of LIFTS
MOMENTS = np.linspace(0.0, 1.0, 13)
MOMENTS_ACROSS = np.array([_across(s) for s in MOMENTS.tolist()])
MOMENTS_UP = np.outer(LIFTS, [_up(s) for s in MOMENTS.tolist()])
