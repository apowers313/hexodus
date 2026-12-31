#!/usr/bin/env python3
"""Moves every joint of a robot on a stand and says whether all are good. For before a new version goes on the floor.

    python3 joint_check.py [--all] [--port /dev/rospider/board] [--robot robots/rospider/robot.json] [--out FOLDER]

The body lies on a stand, all feet in the air, the gripper is empty. The robot's software is stopped first:
    systemctl stop rospider-guard

Four parts, about 6 minutes: all servos are read; each joint moves alone by 6 degrees and back; each leg goes, one joint
at a time, through all angles of standing up and lying down; all legs together take the standing pose and hold it.
Before each part the script says what will move and waits for the word "go". With --all it does not wait for the word,
but gives a few seconds to take the hands away.

ANY KEY stops. The script also stops by itself when a joint falls behind, the body tilts, a servo gets hot, the battery
is low, or a servo does not answer twice in a row. The legs are then let go; the arm keeps holding, so that it does not
fall. After a stop nothing goes on: the cause is looked at first.

The rules of first_contact.py hold for every order. Like there, everything sent and received goes to one file, and
nothing is ever stored in a servo. The exit code is 0 only for "All good".
"""

import argparse
import contextlib
import json
import math
import signal
import sys
import termios
import time
from collections.abc import Callable, Generator, Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import first_contact as f
from first_contact import GiveUp, Joint, Stopped

STEP = math.radians(5)  # largest step of a joint on its way
STEP_TIME = 0.3  # seconds for it
ALONE_TIME = 0.5  # seconds for the 6 degrees of each joint alone
BEHIND = math.radians(4)  # a joint this far from its target is held back
TILT = 3.0  # degrees that the body may tilt
HOT = 60  # degrees C
SWING = math.radians(15)  # of a hip, each way
HOLD_TIME = 60.0  # seconds in the standing pose, with temperatures
HANDS_AWAY = 8.0  # seconds before a part begins that nobody was asked about


@dataclass
class Found:
    """What was seen of one joint. Angles in radians."""

    low: float = math.inf
    high: float = -math.inf
    delay: float | None = None  # seconds until the first movement was seen; the longer one of both ways
    rest: float | None = None  # distance from its target at rest; the largest
    warmest: int | None = None


Part = tuple[str, Callable[[], None]]


def turned(angle: float) -> str:
    return f"{math.degrees(angle):.1f}"


class Check(f.Robot):
    def __init__(self, port: f.Port, joints: list[Joint], robot: dict[str, Any], unasked: bool) -> None:
        super().__init__(port, joints)
        self.unasked = unasked
        self.lost = 0
        self.found = {j.name: Found() for j in joints}
        self.moving: Sequence[Joint] = ()  # those that got the last targets
        self.level: tuple[float, ...] = ()  # which way was up when the part began
        by_name = {j.name: j for j in joints}
        self.legs = [j for j in joints if j.group == "legs"]
        self.each_leg = [(leg["title"], [by_name[name] for name in leg["joints"]]) for leg in robot["leg"]]
        self.poses: dict[str, list[dict[Joint, float]]] = {
            name: [
                {by_name[j]: a for j, a in step["joints"].items() if by_name[j] in self.legs}
                for step in robot["pose_list"][name]
            ]
            for name in ("stand", "lie_down")
        }

    # ---------------------------------------------------------------- questions

    def ask(self, servo: int, question: int) -> tuple[float, int | None]:
        """One lost answer in thousands is normal, so it is asked for again, once."""
        for _ in range(2):
            with contextlib.suppress(GiveUp):
                took, value = self.ask_once(servo, question)
                if value is not None:
                    return took, value
            self.lost += 1
            self.port.note(lost_answer=servo)
        title = next(j.title for j in self.joints if j.servo == servo)
        raise GiveUp(f"{title} (servo {servo}) did not answer twice in a row.")

    def angle(self, joint: Joint) -> float:
        now = super().angle(joint)
        if joint.servo in self.sent:  # what a limp joint shows was not reached by its motor
            about = self.found[joint.name]
            about.low, about.high = min(about.low, now), max(about.high, now)
        return now

    def warmth(self, joints: Iterable[Joint]) -> tuple[int, str]:
        """The warmest of them. Raises GiveUp when one is hot."""
        warm: list[tuple[int, str]] = []
        for joint in joints:
            value = self.ask(joint.servo, f.TEMPERATURE)[1] or 0
            about = self.found[joint.name]
            about.warmest = max(value, about.warmest or 0)
            if value >= min(HOT, joint.warm):
                raise GiveUp(f"{joint.title} is hot ({value} C).")
            warm.append((value, joint.title))
        return max(warm)

    def up(self) -> tuple[float, ...]:
        """Which way is up, in the axes of the motion sensor."""
        lately = [sample[:3] for at, sample in self.imu if at > time.monotonic() - 0.3]
        if not lately:
            raise GiveUp("The motion sensor is silent.")
        mean = [sum(axis) / len(lately) for axis in zip(*lately, strict=True)]
        return tuple(value / math.hypot(*mean) for value in mean)

    def look(self, targets: dict[Joint, float], at_rest: bool = False) -> None:
        """Whether all is well after a movement, or while all hold. Raises GiveUp if not."""
        tilt = math.degrees(math.acos(min(sum(a * b for a, b in zip(self.level, self.up(), strict=True)), 1.0)))
        if tilt > TILT:
            raise GiveUp(f"The body tilted by {tilt:.1f} degrees.")
        if self.volts is not None and self.volts < f.CHARGED:
            raise GiveUp(f"The battery is too low ({self.volts} V). Charge it first.")
        for joint, target in targets.items():
            off = self.angle(joint) - target
            if abs(off) > BEHIND:  # it may only be late
                self.wait(0.3)
                off = self.angle(joint) - target
            if abs(off) > BEHIND:
                raise GiveUp(
                    f"{joint.title} was held back: it stands at {turned(target + off)} degrees, "
                    f"{turned(abs(off))} from its target."
                )
            about = self.found[joint.name]
            if at_rest and abs(off) >= abs(about.rest or 0.0):
                about.rest = off

    # ---------------------------------------------------------------- movements

    @contextlib.contextmanager
    def working(self, text: str) -> Generator[None]:
        """Says what is going to move, waits for the word or for the hands, and watches the keys."""
        text += "\nKEEP HANDS AWAY from legs and arm."
        if self.unasked:
            print()
            f.say(f"{text}\nIt begins in {HANDS_AWAY:.0f} seconds.")
        else:
            f.go(self, text)
        f.ready_to_move(self)
        with self.acting():
            self.wait(HANDS_AWAY if self.unasked else 0.4)
            self.level = self.up()
            yield

    def take(self, joints: Sequence[Joint]) -> dict[Joint, float]:
        """All hold where they are. One that is outside its limits is brought inside. Returns where they then are."""
        self.moving = joints
        homes = self.take_hold(joints)
        for joint, here in homes.items():
            edge = min(max(here, joint.low), joint.high)
            if abs(here - edge) > 2 * f.COUNT:
                f.say(
                    f"{joint.title} was found at {turned(here)} degrees, outside its limits of {turned(joint.low)} to "
                    f"{turned(joint.high)}. It is brought to {turned(edge)} and NOT back."
                )
                self.port.note(outside=joint.name, found=here, brought_to=edge)
                self.to({joint: edge})
            homes[joint] = edge
        return homes

    def to(self, goals: dict[Joint, float]) -> None:
        """In steps, together. The one with the longest way takes full steps, the others smaller ones."""
        self.moving = list(goals)
        self.warmth(goals)
        share = 0.0
        while share < 1:
            here = {joint: self.angle(joint) for joint in goals}
            share = min(STEP / max(*(abs(goals[j] - a) for j, a in here.items()), 1e-9), 1.0)
            targets = {j: goals[j] if share == 1 else a + (goals[j] - a) * share for j, a in here.items()}
            self.move(targets, STEP_TIME)
            self.wait(STEP_TIME + 0.06)
            self.look(targets)

    def let_go(self, joints: Iterable[Joint]) -> None:
        """All of them, also when a key or K1 comes in between."""
        stopped = False
        for joint in joints:
            try:
                self.order(f.LET_GO, joint)
            except Stopped:
                stopped = True
        if stopped:
            raise Stopped

    # ---------------------------------------------------------------- parts

    def read_all(self) -> None:
        if not self.unasked:
            f.go(self, "Every servo is asked for its values. Nothing moves.")
        f.ready_to_move(self)
        for joint in self.joints:
            place, volts = self.angle(joint), self.ask(joint.servo, f.VOLTAGE)[1] or 0
            warm, holds = self.warmth([joint])[0], self.holding([joint])[joint.name]
            text = f"{turned(place):>7} degrees  {volts / 1000:4.1f} V  {warm:2} C  {'holds' if holds else 'limp'}"
            f.say(f"{joint.title:24} {text}")

    def each_alone(self) -> None:
        with self.working(
            """ALL motors take hold where they are and may twitch. Then each joint of the legs, the arm and the EMPTY
            gripper moves alone, by 6 degrees and back. At the end the legs go limp; the arm keeps holding."""
        ):
            homes = self.take(self.joints)
            for joint, home in homes.items():
                self.warmth([joint])
                away = f.LARGEST_STEP if home < (joint.low + joint.high) / 2 else -f.LARGEST_STEP
                delays = [self.alone(joint, target) for target in (home + away, home)]
                seen = [d for d in delays if d is not None]
                self.found[joint.name].delay = max(seen, default=None)
                f.say(f"{joint.title:24} at {turned(home):>6} degrees: moved and came back")
            self.let_go(self.legs)
            self.warmth(self.joints)

    def alone(self, joint: Joint, target: float) -> float | None:
        """Returns the seconds until it was seen to move."""
        self.moving = [joint]
        here = self.angle(joint)
        # On the way back it may stand a little further away than one step.
        target = min(max(target, here - f.LARGEST_STEP), here + f.LARGEST_STEP)
        sent, began = self.move({joint: target}, ALONE_TIME), None
        while (passed := time.monotonic() - sent) < ALONE_TIME + 0.35:
            if abs(self.angle(joint) - here) > 1.5 * f.COUNT and began is None:
                began = passed
        self.look({joint: target}, at_rest=True)
        return began

    def leg_by_leg(self) -> None:
        with self.working(
            """The hips of ALL SIX legs turn to their places, one after the other. Then one leg after the other goes
            slowly through standing up and lying down, one joint at a time, and swings by 15 degrees each way. A leg
            that is done goes limp and drops."""
        ):
            first, *others = self.poses["stand"] + self.poses["lie_down"]
            for _, leg in self.each_leg:  # hips apart first, so that neighbors have room
                self.take(leg[:1])
                self.to({leg[0]: first[leg[0]]})
                self.let_go(leg[:1])
            for title, leg in self.each_leg:
                f.say(f"{title} leg moves now.")
                self.take(leg)
                hip = leg[0]
                ways = [{j: first[j]} for j in leg]
                ways += [{hip: first[hip] + turn} for turn in (SWING, -SWING, 0.0)]
                ways += [{j: pose[j]} for pose in others for j in leg if j in pose]
                for way in ways:
                    self.to(way)
                self.let_go(leg)
                self.warmth(self.joints)

    def stand(self) -> None:
        with self.working(
            f"""ALL SIX LEGS move at once, slowly, into the standing pose, in the air. They hold it for {HOLD_TIME:.0f}
            seconds. Then all legs go limp and drop."""
        ):
            pose: dict[Joint, float] = {}
            for step in self.poses["stand"]:
                pose |= step
            self.take(self.legs)
            self.to(pose)
            f.say("All legs stand in the air and hold.")
            begun = time.monotonic()
            while (left := begun + HOLD_TIME - time.monotonic()) > 0:
                self.wait(min(left, 5.0))
                self.look(pose, at_rest=True)
                warm, title = self.warmth(self.joints)
                f.say(f"{time.monotonic() - begun:3.0f} s: warmest {title}, {warm} C; {self.volts} V")
            f.say("All legs go limp now.")
            self.let_go(self.legs)

    # ---------------------------------------------------------------- end

    def legs_limp(self) -> None:
        """After a stop. The leg that moved comes first: something may be caught in it."""
        if self.moving:
            self.let_go(sorted(self.legs, key=lambda joint: joint not in self.moving))
            print("    The legs were let go.")

    def table(self) -> None:
        self.port.note(result="joints", value={name: asdict(about) for name, about in self.found.items()})
        print(f"\n    {'':24} {'range reached':>16}  {'delay':>7} {'rest error':>10} {'warmest':>8}")
        for joint in self.joints:
            about = self.found[joint.name]
            reached = "-" if about.low > about.high else f"{turned(about.low)} to {turned(about.high)}"
            delay = "-" if about.delay is None else f"{about.delay * 1000:.0f} ms"
            rest = "-" if about.rest is None else turned(about.rest)
            warm = "-" if about.warmest is None else f"{about.warmest} C"
            print(f"    {joint.title:24} {reached:>16}  {delay:>7} {rest:>10} {warm:>8}")
        print(f"    Ranges and rest errors are in degrees. Lost answers: {self.lost}.")

    def who_holds(self) -> list[Joint]:
        """Also those of which nobody knows."""
        try:
            states = self.look_who_holds()
        except (GiveUp, Stopped, OSError):
            return self.joints
        return [j for j in self.joints if states[j.name]]


def run(robot: Check, parts: Sequence[Part]) -> tuple[list[str], bool]:
    """All parts. Returns what was not good, and whether the person is still there."""
    wrong: list[str] = []
    there = True
    try:
        for number, (name, part) in enumerate(parts, 1):
            print(f"\nPart {number} of {len(parts)}. {name}")
            robot.port.note(step=name)
            try:
                part()
            except f.LeftOut:
                wrong.append(f'"{name}" was left out.')
            robot.port.flush()
        return wrong, there
    except GiveUp as reason:
        wrong.append(str(reason))
    except Stopped:
        wrong.append("A key or button K1 stopped it.")
    except (f.Quit, KeyboardInterrupt, termios.error):
        wrong.append("It was ended before all was done.")
        there = False
    except OSError as error:
        if not sys.stdout.isatty():
            f.terminal_lost()
        wrong.append(f"The serial port failed: {error.strerror}.")
    robot.port.note(gave_up=wrong[-1])
    print(f"\n    STOPPED. {wrong[-1]}")
    with contextlib.suppress(OSError, GiveUp, Stopped):
        robot.halt()
        robot.legs_limp()
    return wrong, there


def release(robot: Check, there: bool) -> list[str]:
    """Lets go what still holds, when the person says so. Returns what holds afterward."""
    still = robot.who_holds()
    if still and there:
        names = ", ".join(j.title for j in still)
        try:
            f.go(robot, f"These hold, or may hold: {names}.\nThey go limp. HOLD THE ARM NOW, and lay it down gently.")
            robot.let_go(reversed(still))  # the hand first, the shoulder last
            still = robot.who_holds()
        except (GiveUp, Stopped, f.Quit, KeyboardInterrupt, OSError):
            still = robot.who_holds()
    return [j.title for j in still]


def play(robot: Check, parts: Sequence[Part]) -> tuple[list[str], list[str]] | None:
    """Opens the port, does all parts and lets go. Returns what was not good and what may still hold."""
    try:
        robot.port.open()
    except OSError as error:
        print(f"{robot.port.path} cannot be opened: {error.strerror}. Another program may hold it.")
        return None
    for one in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(one, f.ended_from_outside)
    signal.signal(signal.SIGINT, signal.default_int_handler)  # started in the background, a program ignores Ctrl-C
    try:
        wrong, there = run(robot, parts)
        return wrong, release(robot, there)
    finally:
        robot.port.close()


def goodbye(still: list[str], log: Path) -> None:
    if still:
        print(f"MOTORS MAY STILL HOLD: {', '.join(still)}. Support the arm before you switch the robot off.")
    print(f"Everything sent and received is in {log}")
    print("The robot's programs are still stopped. Start them with: systemctl start rospider.target")
    print("If motors hold then, it plays a few notes and lies down by itself after a minute. Keep hands away.")


def main() -> int:
    here = Path(__file__).resolve().parents
    parser = argparse.ArgumentParser(description="Moves every joint of a robot on a stand and says whether it is good.")
    parser.add_argument("--all", action="store_true", help='does all parts without asking for the word "go"')
    parser.add_argument("--port", default="/dev/rospider/board")
    parser.add_argument("--robot", type=Path, default=here[2] / "robots/rospider/robot.json" if len(here) > 2 else None)
    parser.add_argument("--out", type=Path, default=Path("joint-check"), help="folder for the files (joint-check)")
    given = parser.parse_args()
    if not f.may_begin():
        return 2
    joints, _ = f.load(given.robot)
    given.out.mkdir(parents=True, exist_ok=True)
    log = given.out / time.strftime("joint-check-%Y%m%dT%H%M%SZ.jsonl", time.gmtime())
    port = f.Port(given.port, log)
    robot = Check(port, joints, json.loads(given.robot.read_text(encoding="utf-8")), given.all)
    port.note(clock="monotonic", day=time.time())
    print("Every joint of the robot is moved. The body lies on a stand, all feet in the air, and the gripper is empty.")
    print("ANY KEY stops while motors work. Keep one hand near the power switch.")
    done = play(
        robot,
        [
            ("Read all servos", robot.read_all),
            ("Each joint alone", robot.each_alone),
            ("Each leg, one joint at a time", robot.leg_by_leg),
            ("All legs together", robot.stand),
        ],
    )
    if done is None:
        return 2
    wrong, still = done
    robot.table()
    legs = {j.title for j in robot.legs} & set(still)
    if legs:
        wrong.append(f"These legs do not let go, or do not answer: {', '.join(sorted(legs))}.")
    port.note(result="wrong", value=wrong)
    port.flush()
    print("\nAll good." if not wrong else "\nNOT ALL GOOD:\n" + "\n".join(f"  - {text}" for text in wrong))
    goodbye(still, log)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
