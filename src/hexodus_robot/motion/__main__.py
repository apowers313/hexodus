"""The walking program: python -m hexodus_robot.motion. One loop, no threads: a round comes in, a plan goes out."""

import ctypes
import gc
import logging
import math
import os
import signal
import sys
import time
from types import FrameType
from typing import NoReturn

import numpy as np

from hexodus.wire import clock, messages
from hexodus.wire.lines import BlockingLines
from hexodus.wire.messages import guard
from hexodus_robot import paths, robotfile, settings
from hexodus_robot.motion import gaits
from hexodus_robot.motion.interface import JointVector, LastPlan, MotionSettings, Observation, Plan, Until, Wish
from hexodus_robot.motion.rules import Rules, Touch
from hexodus_robot.motion.walker import Walker
from hexodus_robot.motion.way import Lidar
from hexodus_robot.robotfile import RobotDescription, RobotFile
from hexodus_robot.transport import notify

AGAIN = 0.2  # seconds until the guard is looked for again
ALIVE = 1.0  # seconds between two words to systemd, which ends this program after 10 without one (WatchdogSec)
COLLECT = 10.0  # seconds between two collections of unused memory, while nothing moves
CURRENT, FUTURE, ON_FAULT = 1, 2, 4  # of mlockall: only what is really used, not whole empty stacks

log = logging.getLogger("motion")


class Changed(Exception):
    """The guard runs with other settings than this program."""


class Program:
    """One connection to the guard."""

    def __init__(self, lines: BlockingLines, walker: Walker, robot: RobotDescription) -> None:
        self._lines, self._walker, self._robot, self._rules = lines, walker, robot, Rules(robot)
        self._fresh, self._collected = True, clock.now()  # fresh: reset() comes before the next plan
        self._said = ""
        self._told = float("-inf")

    def run(self) -> None:
        """Until the guard goes away (ConnectionError)."""
        self._lines.send(guard.Hello(t="hello", v=1, name="motion").to_line())
        while True:
            if clock.now() - self._told >= ALIVE:
                self._told = clock.now()
                notify("WATCHDOG=1")
            newest: guard.MotionRound | None = None
            for line in self._lines.wait(1.0):
                message = messages.parse("motion.sock.out", line)
                if isinstance(message, guard.MotionRound):
                    newest = message
                    self._fresh = self._fresh or not message.plans
                elif isinstance(message, guard.GuardHello):
                    self._compare(message)
                elif not message.ok:
                    log.error("The guard could not read a line: %s", message.error)
            moving = newest is not None and self._answer(newest)
            if newest and not moving and clock.now() - self._collected > COLLECT:
                gc.collect()
                self._collected = clock.now()

    def _compare(self, hello: guard.GuardHello) -> None:
        same = hello.joints == list(self._robot.joints) and math.isclose(
            hello.round_seconds, self._robot.round_seconds, rel_tol=1e-6
        )
        if not same:
            raise Changed("The guard has other joints or another round time than the settings say. Starting again")

    def _answer(self, message: guard.MotionRound) -> bool:
        """Sends the plan, if the guard wants one. True: the robot moves."""
        now = _observation(message)
        self._walker.seen(now)
        if not message.plans or message.wish is None or message.lease is None:
            return False
        if self._fresh:
            self._walker.reset(now)
            self._fresh = False
        if message.last_plan.used == "refused":
            why = f"{message.last_plan.error} {message.last_plan.joint or ''}".strip()
            if why != self._said:
                log.warning("The guard refused a plan: %s", why)
            self._said = why
        wish = _wish(message.wish)
        plan, touch = self._walker.plan(now, wish, message.end_by), self._rules.touched(now, wish)
        self._lines.send(self._message(plan, message.round + 1, message.lease, now.commanded, touch).to_line())
        return not plan.done

    def _message(self, plan: Plan, round_: int, lease: str, commanded: JointVector, touch: Touch | None) -> guard.Plan:
        x, y, turn = (round(float(part), 5) for part in plan.velocity_estimate)
        order, walked = self._walker.order, None
        if order.until:
            walked = {
                "number": order.until.number,
                "gone": round(float(order.gone), 5),
                "reached": bool(order.reached),
                "done": bool(order.done),
                "by": order.by,
            }
        return guard.Plan.model_validate(
            {
                "t": "plan",
                "v": 1,
                "for": round_,
                "lease": lease,
                "q1": self._rules.rounded(plan.first, commanded, touch).tolist(),
                "q2": self._rules.rounded(plan.second, commanded, touch).tolist(),
                "ending": [
                    {
                        "s": round(float(point.seconds), 5),
                        "q": self._rules.rounded(point.joints, commanded, touch).tolist(),
                    }
                    for point in plan.ending
                ],
                "velocity_estimate": (x, y, turn),
                "done": bool(plan.done),
                "gripped": bool(plan.gripped),
            }
            | ({"walked": walked} if walked else {})
            | ({"walking": {"velocity": tuple(round(float(v), 4) for v in plan.aims)}} if plan.aims else {})
        )


def _observation(message: guard.MotionRound) -> Observation:
    commanded, measured, taken = (
        np.array([math.nan if value is None else value for value in row], np.float64)
        for row in (message.commanded, message.measured, message.taken)
    )
    last = message.last_plan
    return Observation(
        round=message.round,
        t=message.now,
        commanded=commanded,
        measured=measured,
        taken=taken,
        imu=np.array(message.imu, np.float64).reshape(-1, 7),
        last_plan=LastPlan(last.used, last.error or "", last.joint or ""),
    )


def _wish(wish: guard.WishInForce) -> Wish:
    height, roll, pitch = (
        math.nan if part is None else part for part in (wish.pose.height, wish.pose.roll, wish.pose.pitch)
    )
    until = Until(wish.until.number, wish.until.unit, wish.until.amount) if wish.until else None
    return Wish(
        wish.velocity, (height, roll, pitch), wish.joints, wish.within, until, wish.leg or {}, wish.gait, wish.touch
    )


def _lidar(robot: RobotFile) -> Lidar | None:
    """The program that measures the way, for a robot with a level lidar that no joint moves."""
    sensor = next((sensor for sensor in robot.sensor if "scan" in sensor.kinds), None)
    at = sensor and robotfile.mounted(robotfile.urdf_text(robot.name), sensor.frame)
    return Lidar(paths.sensor_socket(sensor.socket), at) if sensor and at else None


def _end(_number: int, _frame: FrameType | None) -> None:
    sys.exit(0)


def keep_in_memory() -> None:
    """A page that has to come back from the card would make a plan late."""
    if ctypes.CDLL(None, use_errno=True).mlockall(CURRENT | FUTURE | ON_FAULT):
        log.warning("The memory is not locked: %s", os.strerror(ctypes.get_errno()))
    gc.collect()
    gc.freeze()
    gc.disable()


def _idle() -> NoReturn:
    """An end would only make systemd start it again."""
    notify("READY=1")
    while True:
        notify("WATCHDOG=1")
        time.sleep(ALIVE)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s", stream=sys.stderr)
    signal.signal(signal.SIGTERM, _end)
    joined = settings.load_joined()
    robot = settings.description(joined)
    if joined.speed is None:
        log.info("This robot does not walk")
        _idle()
    try:
        gait = gaits.load(joined.owner.motion.program)
    except gaits.GaitMissing as error:
        log.error("%s", error)
        return 1
    try:
        body = gait(robot, MotionSettings(joined.speed.x))
    except ValueError as error:  # it is not for this robot
        log.error("%s", error)
        _idle()
    walker = Walker(body, robot, _lidar(robotfile.load_robot(joined.owner.robot)))
    keep_in_memory()
    notify("READY=1")
    path, said = paths.guard_socket("motion"), False
    while True:
        notify("WATCHDOG=1")
        try:
            lines = BlockingLines(path)
        except OSError as error:
            if not said:
                log.info("Waiting for the guard at %s: %s", path, error.strerror)
            said = True
            time.sleep(AGAIN)
            continue
        log.info("Connected to the guard")
        said = False
        try:
            Program(lines, walker, robot).run()
        except ConnectionError:
            log.info("The guard has gone")
        except Changed as error:
            log.error("%s", error)
            return 1
        finally:
            lines.close()
        time.sleep(AGAIN)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
