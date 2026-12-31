"""Our gait for robots with six legs of three joints: one clock for all legs, one family of gaits.

The family has one number, the `share` of a cycle that a foot spends in the air. On each side the lift runs from the
rear leg to the front leg, and the right side follows half a cycle behind the left:

    share 0.15: one foot in the air at a time        share 0.45: three feet, the tripod

A foot always takes the same time through the air; walking faster means less time on the floor. Each foot lifts a
little after the one behind it has landed, so at least three feet carry the robot at every moment, whatever the share.

Places of feet are kept in level axes: floor at z = 0, below the body's origin, turned with the body. Walking moves the
feet on the floor as one rigid body. A pose changes only how the body stands over them.

Every plan is checked as the guard will check it. One that fails is never sent: the body then follows the ending of the
plan before, which has passed. So whatever is wished for, the robot can always come to rest on all feet.

While the robot stands, a wish may name one leg and its three angles: that leg goes there slowly, and the other five
stay as they are. Every ending on the way puts its foot back where it stood.
"""

import math
from dataclasses import dataclass, field, replace
from enum import Enum, auto

import numpy as np
from numpy.typing import NDArray

from rospider_os.motion.geometry import Array, Legs, Mass, from_body, into_body, pose_over
from rospider_os.motion.interface import JointVector, MotionSettings, Observation, Plan, Wish
from rospider_os.motion.limb import Limb
from rospider_os.motion.rules import Rules
from rospider_os.robotfile import RobotDescription

AIR = 0.36  # seconds a foot takes through the air. Shorter asks more of the servos than they have
STROKE = 0.045  # meters a foot on the floor moves back under the body, up to the speed at which the tripod is reached
LONG_STROKE = 0.07  # the most it may move, at higher speeds
SHARES = (0.15, 0.45)  # one foot in the air; tripod
LAG = 0.9  # a foot lifts share/LAG of a cycle after the one behind it: 40 ms after that has landed
SHARE_RATE = 0.4  # how fast the share may change, as a part of itself in a second. Faster would pull feet back up
LIFTS = (0.025, 0.018, 0.012)  # meters: the highest that the legs can do at this speed and in this pose
STRAY = 0.045  # meters a foot on the floor may be away from its middle place
SPLAY = 0.2  # radians the legs at the corners are turned toward straight out, where a step ahead asks less of the knee
LANDING_RATE = 0.06  # m/s: how fast the place where a foot will land may follow a change of the speed
LANDING_FIXED = 0.6  # part of the time in the air after which that place stays
LEAN = 0.17  # radians the lower leg leans outward in the middle place
ACCELERATION = 0.8  # m/s2
POSE_RATE = np.array([0.04, 0.25, 0.25])  # m/s, rad/s, rad/s
SPEED_USED = 0.85  # part of a joint's speed that walking may ask for; the rest is for changes
ROOM = 0.02  # radians kept to the limits of a joint
WALK_ROOM = 0.1  # radians that a steady walk keeps, so that starting and turning still fit
LANDED = 1e-3  # meters: a foot below this height carries the robot
SPARE = 0.015  # meters at least from the center of mass to the edge of what carries the robot
AROUND = np.array([[math.cos(a), math.sin(a)] for a in np.linspace(0, 2 * math.pi, 72)]).T
NOTHING = np.array([0.002, 0.002, 0.01])  # a slower wish than this is none
HEAVY = (0.015, 0.030)  # meters the center of mass may be off the middle: full speed; two thirds of it
ENDING = ((0.1, 0.7), (0.2, 0.4), (0.3, 0.1), (0.4, 0.0))  # seconds, and what is left of the height of a lifted foot
HALF = 0.5  # part of a joint's speed that an ending may ask for
ALONE_PACE = 0.4  # rad/s of a leg that moves alone
ALONE_LIFT = 0.02  # meters its foot comes back above the floor, if it was moved aside by more than ASIDE
ASIDE = 0.003  # meters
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
    skips: NDArray[np.bool_] = field(default_factory=lambda: np.zeros(0, np.bool_))  # stays down this once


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
        self._rank, self._half = np.array(rank, np.float64), np.where(side > 0, 0.0, 0.5)
        limits = np.array([joint.limits for joint in robot.joints.values()])[self._leg_joints]
        self._low, self._high = limits[..., 0], limits[..., 1]
        self._speed = np.array([joint.speed for joint in robot.joints.values()])[self._leg_joints]
        self._pose_range = np.array([robot.pose_limits[part] for part in ("height", "roll", "pitch")]).T
        self._easy = np.array([self._pose_range[:, 0].mean(), 0.0, 0.0])
        self._middle = self._middle_places()
        self._around = float(np.hypot(self._middle[:, 0], self._middle[:, 1]).max())
        self._most = np.clip(robot.max_speed, 1e-9, [settings.walk_speed, settings.walk_speed, math.inf])
        self._slowest = max(SHARES[0], AIR / robot.step_cycle)
        self._pairs = [
            (*(np.argwhere(self._leg_joints == self._names.index(name))[0] for name in pair.joints), pair)
            for pair in robot.pair_limits
            if all(self._names.index(name) in self._leg_joints for name in pair.joints)
        ]
        self._mode = _Mode.REST
        self._alone: int | None = None  # the leg that moves in the mode ALONE
        self._sent: list[Plan] = []  # the last three, the newest first

    def _middle_places(self) -> Array:
        """Lower legs almost upright under a body at middle height, corner legs turned a little to the side."""
        l0, l1, l2 = self._legs.lengths.T
        rise = np.arcsin(np.clip((l2 * math.cos(LEAN) - self._pose_range[:, 0].mean()) / l1, -1, 1))
        reach = l0 + l1 * np.cos(rise) + l2 * math.sin(LEAN)
        aside = np.sign(self._legs.hip[:, 1]) * math.pi / 2 - self._legs.zero[:, 0]
        way = self._legs.zero[:, 0] + (self._low[:, 0] + self._high[:, 0]) / 2 + np.clip(aside, -SPLAY, SPLAY)
        places = np.stack([reach * np.cos(way), reach * np.sin(way), np.zeros_like(way)], -1)
        places[:, :2] += self._legs.hip[:, :2]
        return places

    # ------------------------------------------------------------ what a Body is asked for

    def reset(self, now: Observation) -> None:
        self._limb, self._sent = Limb(self._robot), []
        self._stay(_known(now))
        self._kept = self._stance.pose
        self._aimed: tuple[object, Array] | None = None
        self._fitted: tuple[object, tuple[Array, float]] | None = None
        self._heavy: tuple[Array, float] | None = None
        self._center = np.zeros(3)

    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
        joints, velocity = _known(now), np.array(wish.velocity)
        velocity[np.abs(velocity) < NOTHING] = 0.0
        off = bool(self._sent) and bool(
            np.abs((joints - self._sent[0].first)[self._leg_joints]).max() > SAME  # the guard sent something else
        )
        if end_by is not None:  # the wish now names the joints where the ending has them: go there at once
            wish = replace(wish, within=self._dt)

        leg = None if velocity.any() else self._leg_of(wish)
        if (
            end_by is not None
            or (self._mode is _Mode.WALK and (not velocity.any() or _ending_began(now, off)))
            or (self._mode is _Mode.ALONE and (leg != self._alone or _ending_began(now, off)))
        ):
            self._end()
        if self._mode is _Mode.ENDING:
            plan, arrived = self._follow_ending(now, joints, wish, end_by, off)
            if end_by is not None or not arrived:
                return plan
            self._stay(joints)
        elif off and self._mode is _Mode.WALK:
            self._take_over(joints)
        elif off and self._mode is not _Mode.ALONE:  # that one goes on from wherever it is
            self._stay(joints)
        plan = self._go(now, joints, wish, velocity) if leg is None else self._move_one(now, joints, wish, leg)
        if plan is None:  # what is wished for cannot be done from here
            self._end()
            plan, _ = self._follow_ending(now, joints, wish, None, off)
        return plan

    # ------------------------------------------------------------ rest and ending

    def _stay(self, joints: JointVector) -> None:
        """All feet are down, with these joints."""
        self._joints = joints[self._leg_joints]
        feet = self._legs.feet(self._joints)
        pose = pose_over(feet)
        self._stance = _Stance(from_body(feet, pose), pose, np.zeros(3), feet[:, :2])
        self._mode = _Mode.REST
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
        if end_by is None:  # the limb waits: with feet in the air it could move the center of mass off the others
            grippers = {name: at for name, at in wish.joints.items() if self._robot.joints[name].opening}
            wish = replace(wish, joints=grippers)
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
        slowing = max(1, round(ENDING[0][0] / dt))
        speed = self._stance.velocity * max(0.0, 1 - (self._braked + 0.5) / slowing)
        self._braked += 1
        return self._send(self._joined(now, joints, wish, rows, rest, speed, reached=arrived)), arrived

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
        speed, lift = self._fit(velocity * self._speed_left(joints)) if velocity.any() else (velocity, LIFTS[-1])
        if self._mode is _Mode.REST and not speed.any() and np.abs(goal - self._stance.pose).max() < 1e-6:
            rows = np.repeat(self._joints[None], 4, 0)
            times, reached = [self._dt, 2 * self._dt], not velocity.any()
            return self._send(self._joined(now, joints, wish, rows, times, np.zeros(3), reached))
        # If everything together is too much: without the change of the pose, then only steps that bring the feet back,
        # then a pose in which every leg has room. A body on its way keeps that room, also in its endings, so that
        # every foot can still be lifted afterward: over a tilted body a lift asks for a little more of the hip.
        still, zero = self._stance.pose, np.zeros(3)
        slow_room = ROOM if self._stance.velocity.any() else 0.0
        ways: list[tuple[Array | None, Array, float, float]] = [(None, goal, lift, 0.0)]
        if self._mode is _Mode.WALK or speed.any():
            ways = [
                (speed, goal, lift, ROOM),
                (speed, still, lift, ROOM),
                (zero, still, LIFTS[-1], slow_room),
            ]
            if self._mode is _Mode.REST:
                ways.append((None, self._easy, lift, 0.0))
        for pace, pose, height, room in ways:
            stance = self._stance
            if pace is None:
                first = replace(stance, pose=self._lean(stance.pose, pose))
                second = replace(stance, pose=self._lean(first.pose, pose))
                times, ending = [self._dt, 2 * self._dt], [second, second]
            else:
                if self._mode is _Mode.REST:
                    stance = self._begin(stance, speed, pace)
                first = self._step(stance, pace, pose, height)
                second = self._step(first, pace, pose, height)
                times, ending = self._ending(second)
            stances = [first, second, *ending]
            seen = into_body(np.array([s.feet for s in stances]), np.array([s.pose for s in stances]))
            plan = self._joined(now, joints, wish, self._legs.angles(seen), times, first.velocity, reached=False)
            stands = pace is None or (self._stands(first) and self._stands(second))
            if stands and self._allowed(joints, plan, room):
                self._mode, self._stance = _Mode.REST if pace is None else _Mode.WALK, first
                self._joints = plan.first[self._leg_joints]
                return self._send(plan)
        return None

    def _leg_of(self, wish: Wish) -> int | None:
        """The leg that shall move alone."""
        return next((i for i, leg in enumerate(self._robot.legs) if set(wish.leg) == set(leg.joints)), None)

    def _move_one(self, now: Observation, joints: JointVector, wish: Wish, leg: int) -> Plan | None:
        """One round for a leg that moves alone. None: the others would not carry the robot, or no way back is left."""
        if self._mode is _Mode.REST:
            self._joints = joints[self._leg_joints]  # where all of them stand, and where this one comes back to
        self._speed_left(joints)  # finds the center of mass
        lifted = self._stance.feet.copy()
        lifted[leg, 2] = ALONE_LIFT
        if not self._stands(replace(self._stance, feet=lifted)):
            return None
        home: Array = self._joints[leg]
        here: Array = joints[self._leg_joints][leg]
        goal: Array = np.array([wish.leg[name] for name in self._robot.legs[leg].joints])
        foot = self._foot_at(leg, goal)
        if foot[2] < -DEEP:
            goal = self._angles_at(leg, np.array([foot[0], foot[1], -DEEP]))
            if np.isnan(goal).any():
                goal = here
        dt = self._dt
        for aim in (goal, here):  # it stays where it is when from farther away it would come back too late
            first = _toward(here, aim, ALONE_PACE * dt)
            second = _toward(first, aim, ALONE_PACE * dt)
            foot = self._foot_at(leg, second)
            if np.hypot(*(foot - self._stance.feet[leg])[:2]) > ASIDE:
                above = self._angles_at(leg, lifted[leg])
            else:
                above = (second + home) / 2  # straight down, or up
            times: list[float] = []
            for start, end in ((second, above), (above, home)):
                needed = float((np.abs(end - start) / (0.9 * HALF * self._speed[leg])).max())
                times.append((times[-1] if times else 0.0) + dt * max(3, math.ceil(needed / dt)))
            rows = np.repeat(self._joints[None], 4, 0)
            rows[:, leg] = first, second, above, home
            plan = self._joined(now, joints, wish, rows, times, np.zeros(3), reached=False)
            if self._allowed(joints, plan, 0.0):
                self._mode, self._alone = _Mode.ALONE, leg
                return self._send(plan)
        return None

    def _foot_at(self, leg: int, angles: Array) -> Array:
        """Where the foot of one leg is with these angles, in level axes."""
        legs = self._joints.copy()
        legs[leg] = angles
        return from_body(self._legs.feet(legs), self._stance.pose)[leg]

    def _angles_at(self, leg: int, foot: Array) -> Array:
        feet = self._stance.feet.copy()
        feet[leg] = foot
        return self._legs.angles(into_body(feet, self._stance.pose))[leg]

    def _step(self, was: _Stance, goal: Array, pose: Array, lift: float) -> _Stance:
        """The next round of a walk."""
        dt, middle = self._dt, self._middle
        # the clock, and the share that the speed asks for
        share = _share(self._foot_speed(goal), self._slowest)
        share = float(np.clip(share, was.share * (1 - SHARE_RATE * dt), was.share * (1 + SHARE_RATE * dt)))
        slip = self._rank * (share - was.share) / LAG
        turned = share / AIR * dt + min(0.0, 2 * (share - was.share) / LAG)
        before = (was.phase - self._rank * was.share / LAG - self._half) % 1.0
        after = before + turned - slip
        cycle = AIR / share

        # how fast the body goes: no foot on the floor may be left behind too far before its turn comes
        lifts = after >= 1.0
        flew = (before < was.share) & ~was.skips
        flies = lifts | (flew & (after < share))
        aim = goal * min(1.0, _speed_at(share) / max(self._foot_speed(goal), 1e-9))
        away, back = was.feet[:, :2] - middle[:, :2], self._foot_speeds(aim) * ((1 - after) * cycle)[:, None]
        change = aim * _longest(away[~flies], back[~flies], STRAY) - was.velocity
        size = max(math.hypot(change[0], change[1]), abs(change[2]) * self._around)
        velocity = was.velocity + change * min(1.0, ACCELERATION * dt / max(size, 1e-9))

        # feet on the floor go back as one rigid body; so do the others, and they catch up from there
        turn, feet = -velocity[2] * dt, was.feet.copy()
        c, s = math.cos(turn), math.sin(turn)
        back_turned = np.array([[c, s], [-s, c]])
        feet[:, :2] = (feet[:, :2] - velocity[:2] * dt) @ back_turned
        landing = (was.landing - velocity[:2] * dt) @ back_turned

        # where a foot comes down: ahead of its middle place, so that this lies in the middle of its time on the floor
        moves = lifts | flew
        s0 = np.where(lifts, 0.0, before / was.share)
        s1 = np.minimum(np.where(lifts, after - 1.0, after) / share, 1.0)
        best = middle[:, :2] + self._foot_speeds(velocity) * ((1 - s1) * AIR)[:, None]
        best += self._foot_speeds(aim) * (1 - share) * cycle / 2
        change = best - landing
        size = np.hypot(change[:, 0], change[:, 1])
        near = LANDING_RATE * dt * (s1 < LANDING_FIXED) / np.maximum(size, 1e-9)
        landing += change * np.where(lifts, 1.0, np.minimum(near, 1.0))[:, None]

        s0, s1 = s0[moves], s1[moves]
        done = 1 - (1 - _across(s1)) / np.maximum(1 - _across(s0), 1e-12)
        feet[moves, :2] += (landing[moves] - feet[moves, :2]) * done[:, None]
        left = (1 - s1) / np.maximum(1 - s0, 1e-12)
        feet[moves, 2] = np.maximum(lift * _up(s1) + (feet[moves, 2] - lift * _up(s0)) * left, 0.0)
        skips = was.skips & (after < share)
        return _Stance(feet, self._lean(was.pose, pose), velocity, landing, (was.phase + turned) % 1.0, share, skips)

    def _begin(self, stance: _Stance, goal: Array, pace: Array) -> _Stance:
        """From rest: chooses which foot lifts first, so that none is left behind too far, and the worst goes first."""
        share = _share(self._foot_speed(goal), self._slowest)
        begins = self._rank * share / LAG + self._half
        waits = (begins - begins[:, None]) % 1.0  # row: begin with this leg; column: cycles until that leg lifts
        waits[waits > 1 - 1e-9] = 0.0
        away = stance.feet[:, :2] - self._middle[:, :2]
        behind = away - self._foot_speeds(pace) * (waits * AIR / share)[..., None]
        worst = np.hypot(behind[..., 0], behind[..., 1]).max(1) + (np.hypot(away[:, 0], away[:, 1]) * waits).max(1) / 10
        leg = int(worst.argmin())
        # A little before its turn: then the first step lifts it like every other, with a new place to land. If it began
        # in the air, it would come down where it was although the body has gone on: feet strayed by 11 cm.
        phase = float(begins[leg] - 1e-9) % 1.0
        place = (phase - begins) % 1.0
        return replace(stance, phase=phase, share=share, skips=place < share)

    def _ending(self, stance: _Stance) -> tuple[list[float], list[_Stance]]:
        """From any moment of a walk: the body slows down within the first part, lifted feet go straight down."""
        rounds = [max(i + 1, round(seconds / self._dt)) for i, (seconds, _) in enumerate(ENDING)]
        times = [n * self._dt for n in rounds]
        way = stance.velocity * times[0] / 2
        c, s = math.cos(-way[2]), math.sin(-way[2])
        feet = stance.feet.copy()
        feet[:, :2] = (feet[:, :2] - way[:2]) @ np.array([[c, s], [-s, c]])
        return times, [replace(stance, feet=feet * [1, 1, height]) for _, height in ENDING]

    def _lean(self, pose: Array, goal: Array) -> Array:
        """One round toward the pose, all three parts arriving together."""
        way = goal - pose
        rounds = float((np.abs(way) / (POSE_RATE * self._dt)).max())
        return goal if rounds <= 1 else pose + way / rounds

    # ------------------------------------------------------------ what can be done

    def _foot_speeds(self, velocity: Array) -> Array:
        """How fast the body passes over the middle place of each foot: legs x 2."""
        x, y = self._middle[:, 0], self._middle[:, 1]
        return np.stack([velocity[0] - velocity[2] * y, velocity[1] + velocity[2] * x], -1)

    def _foot_speed(self, velocity: Array) -> float:
        speeds = self._foot_speeds(velocity)
        return float(np.hypot(speeds[:, 0], speeds[:, 1]).max())

    def _speed_left(self, joints: JointVector) -> float:
        """With the limb far out the center of mass moves off the middle, and the robot walks slower."""
        others = joints[self._others]
        if self._heavy is None or np.abs(self._heavy[0] - others).max(initial=0) > 0.05:  # there may be no others
            self._center = self._mass.center(dict(zip(self._names, joints.tolist(), strict=True)))
            self._heavy = others.copy(), float(np.interp(math.hypot(*self._center[:2]), HEAVY, (1.0, 2 / 3)))
        return self._heavy[1]

    def _stands(self, stance: _Stance) -> bool:
        """The feet on the floor carry the center of mass with something to spare."""
        feet = stance.feet[stance.feet[:, 2] < LANDED] - from_body(self._center, stance.pose)
        return bool((feet[:, :2] @ AROUND).max(0, initial=-1.0).min() > SPARE)

    def _fit(self, velocity: Array) -> tuple[Array, float]:
        """The fastest walk in this direction that the legs can do in the present pose, and how high the feet lift."""
        pose = self._stance.pose
        key = (velocity.tobytes(), pose.tobytes())
        if self._fitted and self._fitted[0] == key:
            return self._fitted[1]
        speed = velocity / max(1.0, float(np.linalg.norm(velocity / self._most)))  # as the guard limits it
        speed = speed * min(1.0, _speed_at(SHARES[1]) / max(self._foot_speed(speed), 1e-9))
        found = speed * 0.0, LIFTS[-1]
        for parts in (np.ones(1), np.linspace(0.9, 0.1, 9)):  # mostly the first is enough
            good = self._cycles_fit(speed, parts, pose)
            for lift, fits in zip(LIFTS, good.T, strict=True):
                if fits.any():
                    best = speed * parts[int(fits.argmax())]
                    if self._foot_speed(best) > self._foot_speed(found[0]) + 1e-9:
                        found = best, lift
            if good.any():
                break
        self._fitted = key, found
        return found

    def _cycles_fit(self, speed: Array, parts: Array, pose: Array) -> NDArray[np.bool_]:
        """parts x lifts: does a whole steady cycle at this part of the speed stay inside limits and joint speeds?"""
        foot = self._foot_speeds(speed)
        shares = np.array([_share(self._foot_speed(speed) * part, self._slowest) for part in parts])
        floor = AIR * (1 - shares) / shares  # seconds on the floor
        s = np.linspace(0.0, 1.0, 13)
        along = _across(s) * (AIR + floor[:, None]) - s * AIR - floor[:, None] / 2  # seconds of body speed
        feet = np.empty((len(parts), len(LIFTS), len(s), len(foot), 3))
        feet[..., :2] = self._middle[:, :2] + ((parts[:, None] * along)[..., None, None] * foot)[:, None]
        feet[..., 2] = np.outer(LIFTS, _up(s))[None, :, :, None]
        angles = self._legs.angles(into_body(feet, pose))
        with np.errstate(invalid="ignore"):
            inside = (angles > self._low + WALK_ROOM) & (angles < self._high - WALK_ROOM)
            slow = np.abs(np.diff(angles, axis=2)) < self._speed * SPEED_USED * AIR * s[1]
        fits = inside.all((2, 3, 4)) & slow.all((2, 3, 4))
        for a, b, pair in self._pairs:  # the two at their worst, even if never at the same moment
            worst = (pair.factors[0] * angles[:, :, :, a[0], a[1]]).max(2)
            worst += (pair.factors[1] * angles[:, :, :, b[0], b[1]]).max(2)
            fits &= worst < pair.max - WALK_ROOM
        return fits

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
            around = [(x, y, LIFTS[-1]) for x in (-0.02, 0.02) for y in (-0.02, 0.02)]
            sets += [self._middle + np.array(shift) for shift in around]
        feet, room = np.array(sets), WALK_ROOM if walking else ROOM

        def reached(poses: Array) -> NDArray[np.bool_]:
            angles = self._legs.angles(into_body(feet[None], poses[:, None]))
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
    ) -> Plan:
        """Legs and limb in one plan. legs: first, second, way points x legs x 3."""
        plan = self._limb.plan(now, wish, times)
        for row, angles in zip((plan.first, plan.second, *(p.joints for p in plan.ending)), legs, strict=True):
            row[self._leg_joints] = angles
        done = reached and plan.done and bool(np.abs(legs - joints[self._leg_joints]).max() < SAME)
        x, y, turn = velocity.tolist()
        return replace(plan, velocity_estimate=(x, y, turn), done=done)

    def _allowed(self, joints: JointVector, plan: Plan, room: float) -> bool:
        rows = self._rules.rounded(np.array([plan.first, plan.second, *(point.joints for point in plan.ending)]))
        legs = rows[:, self._leg_joints]
        if room and not ((legs > self._low + room) & (legs < self._high - room)).all():
            return False
        times = [point.seconds for point in plan.ending]
        # Half speed in the ending: whoever joins it a round late can still follow it.
        ways = np.abs(np.diff(legs[1:], axis=0)).max((1, 2))
        slow = bool((ways <= HALF * self._speed.min() * np.diff([0.0, *times])).all())
        # The way there from the first target may become a round shorter (see _follow_ending).
        slow = slow and bool(np.abs(legs[2] - legs[0]).max() <= 0.75 * self._speed.min() * times[0])
        return slow and self._rules.broken(joints, rows, times) is None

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


def _share(foot_speed: float, slowest: float) -> float:
    """At full stroke: slower means more time on the floor."""
    return min(max(foot_speed * AIR / (STROKE + foot_speed * AIR), slowest), SHARES[1])


def _speed_at(share: float) -> float:
    return LONG_STROKE * share / ((1 - share) * AIR)


def _longest(away: Array, back: Array, most: float) -> float:
    """The largest part of the way `back` that leaves every foot within `most`, or at least no farther than it is."""
    square = (back**2).sum(1)
    along = (away * back).sum(1)
    room = np.maximum(most**2 - (away**2).sum(1), 0.0)
    goes = square > 1e-9  # the others lift at once
    part = (along[goes] + np.sqrt(along[goes] ** 2 + square[goes] * room[goes])) / square[goes]
    return float(np.clip(part.min(initial=1.0), 0.0, 1.0))


def _across(s: Array) -> Array:
    """Way of a foot over the floor, 0 to 1. Nearly even: the knees have no speed to spare for a softer one."""
    return _even(np.minimum(s / 0.95, 1.0), 0.12)  # there before it is down, or it would scrape


def _up(s: Array) -> Array:
    """Height of a foot in the air: 0, 1 in the middle, 0."""
    return _even(1 - np.abs(2 * s - 1), 0.15)


def _even(s: Array, edge: float) -> Array:
    """From 0 to 1 at even speed, but for a soft part of this length at both ends."""
    top = 1 / (1 - edge)
    ends = top * s**2 / (2 * edge), 1 - top * (1 - s) ** 2 / (2 * edge)
    return np.where(s < edge, ends[0], np.where(s > 1 - edge, ends[1], top * (s - edge / 2)))
