#!/usr/bin/env python3
"""Turns knees and hips to where metal meets metal, to find a servo horn that sits one tooth off.

    python3 joint_ends.py --joint lf_knee | --knees | --hips [--box MM] [--port ...] [--robot ...] [--out FOLDER]

A servo always reaches its own angle, also when the horn on its shaft sits one tooth (14.4 degrees) off. But then the
joint ends 14 degrees early or late. Like joints of the six legs are compared with each other.

The robot lies on its belly with the main power on, the arm folded, the legs as after lying down, and 25 cm free all
round. Somebody stands by with a hand on the power switch. The robot's software is stopped first:
    systemctl stop rospider-guard

On the floor a knee has only its outer end: on the way to the inner one the foot would press on the floor and lift the
body. With the body on a box, no wider than the body, give its height in mm: --box 60. Both ends are then measured.
A front or rear hip has one end, away from the middle leg. The other lies where the leg cannot go while it is raised.

One leg is raised at a time, for a middle hip also its two neighbors, which turn away. All joints of the raised legs
hold, the other legs and the arm stay limp. The one joint turns by small steps until it falls behind, is ordered back at
once, and goes back. The first joint does this three times.

The script waits for the word "go" before the first joint, and again before the others. ANY KEY or line stops, and so
does button K1: the legs then go limp at once, so that nothing is held in them. The script also stops by itself, and
then lays the raised leg down before it lets go, if it still can.

The exit code is 0 when all was measured, whatever was found. Nothing is ever stored in a servo.
"""

import argparse
import json
import math
import sys
import time
from collections.abc import Iterable, Sequence
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Any, NamedTuple

import first_contact as f
import joint_check as c
from first_contact import GiveUp, Joint, Stopped

DEGREE = math.radians(1)
TOOTH = math.tau / 25  # the shaft of the leg servos has 25 teeth (rospider-spec, rebuild/servo-setup.md)
RANGE_END = 2.04  # a servo reports up to 2.09 either way; the last 3 degrees are left out

# The end is found by falling behind. joint_check.py lets a free joint fall 4 degrees behind, and no healthy one did.
STEP, STEP_TIME = 1.5 * DEGREE, 0.15  # 10 degrees a second, so an end is pressed for about half a second
BEHIND = 4 * DEGREE
READINGS = 3  # in a row, one after the other
BACK_OFF = 2 * DEGREE  # from the end, at once
LOOK_EVERY = 10  # steps between two looks at the temperature and at the joints that hold

HOT, WARMER = 50, 10  # degrees C, and degrees C more than at the first reading: chosen for this test, to be careful

# Ends in the maker's drawings, radians, to about 0.05 (rospider-spec, rebuild/frame-and-legs.md, "Move every joint by
# hand"). Hips: positive is away from the middle leg, for a middle hip backward. Those of the middle hips were worked
# out anew from the same drawings, with the leg raised as here.
DRAWN = {"knee": (-1.6, 1.9), "corner": (None, 0.9), "middle": (-1.85, 1.55)}
TOO_EARLY = 1.5 * TOOTH  # before the drawn end: that is no horn, something is in the way

# Raised legs as (upper leg, knee), radians. Worked out from the drawings with the arm folded and the gripper open or
# closed: up to the end nothing but the joint's own metal comes nearer than the distance given.
UP = (1.82, 0.3)  # every leg goes through this: 49 mm to the body
KNEE_OUT = (1.3, 0.3)  # 46 mm, to the arm
KNEE_IN = (1.82, 0.3)  # 38 mm to the body; the foot dips below the belly
TURN = {
    "corner": (1.3, 1.2),
    "middle": (1.55, 1.0),
}  # 14 and 12 mm (middle: 8 at 1.9). More upright, the leg hits first
ASIDE, ASIDE_HIP = (1.85, -0.9), 0.6  # neighbors of a middle hip: 20 mm
KNEE_FREE = 1.0  # with the upper leg upright, a knee turned farther out than this comes near the arm

HIPS_ABOVE_BELLY = 0.017  # meters (robot.toml, stored motions)
ROOM = 0.015  # meters that a foot stays above what is under the box
LENIENT = 0.005  # meters that a foot may dip by the calculation: a leg that lies on the floor is at 0 only by drawings
ARM_FOLDED = 0.35  # radians from its folded pose; limp it sinks by up to 0.14 (robot.toml, named poses)
ARM_AHEAD = 0.1  # radians that its base may be turned: a middle hip passes it at 8 mm. It was found at 0.01


class End(NamedTuple):
    at: float  # radians, as the servo reports it. Where nothing held it: the end of what the servo reports
    met: bool
    pressed: float  # seconds from the first reading behind to the order back


Pair = Sequence[End | None]  # low and high end of a joint; None: not measured


def height(leg: dict[str, Any], upper: float, knee: float) -> float:
    """Of the foot or the knee, whichever is lower, from the hips up. In meters."""
    _, thigh, shin = leg["lengths"]
    at_knee = thigh * math.sin(leg["zero"][1] + upper)
    return min(at_knee, at_knee + shin * math.sin(leg["zero"][2] + upper + knee))


def lowest_box(legs: Iterable[dict[str, Any]]) -> float:
    """Meters. The upper leg may sit a tooth off, too."""
    uppers = [KNEE_IN[0] + tooth * TOOTH for tooth in (-1, 0, 1)]
    knees = [KNEE_IN[1] - k * DEGREE for k in range(140) if KNEE_IN[1] - k * DEGREE > -RANGE_END]
    return ROOM - HIPS_ABOVE_BELLY - min(height(leg, upper, knee) for leg in legs for upper in uppers for knee in knees)


def verdict(drawn: Sequence[float | None], ends: Pair, like: Sequence[Pair], turn: int = 1) -> str:
    """What the ends of one joint say. `like` holds the like joints and itself, all turned the same way round.

    `turn` is -1 when the servo of this joint reports the opposite sign.
    """
    differences: list[float] = []
    beyond: list[tuple[float, int]] = []
    compared = True
    for side, end in enumerate(ends):
        plan = drawn[side]
        if end is None or plan is None:
            continue
        others = [other.at for one in like if (other := one[side])]
        compared &= len(others) >= 3
        off = end.at - (median(others) if len(others) >= 3 else plan)
        if end.met:
            differences.append(off)
        else:
            beyond.append((off, 1 if side else -1))
    by = "" if compared else ", by the drawing alone: fewer than three like joints were measured"
    if len(differences) == 2 and abs(differences[0] - differences[1]) > TOOTH / 3:
        return "not sure: its two ends do not agree, so something else may be in the way"
    if differences:
        off = sum(differences) / len(differences)
        if any((far - off) * way > TOOTH / 3 for far, way in beyond):
            return "not sure: one end came as expected and the other did not come at all"
    elif len(beyond) == 1 and beyond[0][0] * beyond[0][1] >= TOOTH / 2:
        off = TOOTH * beyond[0][1]  # half a tooth or more
    else:
        return "not sure: nothing held it as far as the servo can tell"
    if abs(off) < TOOTH / 3:
        return "looks right" + by
    both = len(differences) + len(beyond) == 2  # and they agree
    if TOOTH / 2 <= abs(off) <= 1.5 * TOOTH and (compared or both):
        return f"about one tooth off, {'higher' if off * turn > 0 else 'lower'}{by}"
    return f"not sure: {math.degrees(off) * turn:+.0f} degrees from what was expected{by}"


class Ends(c.Check):
    def __init__(self, port: f.Port, joints: list[Joint], robot: dict[str, Any], box: float) -> None:
        super().__init__(port, joints, robot, unasked=False)
        self.floor = -HIPS_ABOVE_BELLY - box  # height below the hips
        self.box = box
        self.shape = {leg["name"]: leg for leg in robot["leg"]}
        self.leg_of = {leg["name"]: joints for leg, (_, joints) in zip(robot["leg"], self.each_leg, strict=True)}
        self.folded = {j: robot["limb_pose"]["carry"][j.name] for j in joints if j.name in robot["limb_pose"]["carry"]}
        lying = robot["pose_list"]["lie_down"][-1]["joints"]
        self.lying = {name: (lying[leg[1].name], lying[leg[2].name]) for name, leg in self.leg_of.items()}
        self.first_warmth: dict[str, int] = {}
        self.raised: list[str] = []  # legs, the last one first to go down
        self.laying = False  # after a stop: only what holds the leg back counts
        self.measured: dict[str, list[list[End | None]]] = {}  # joint -> tries -> low and high end
        self.warm: dict[str, list[int]] = {}

    # ---------------------------------------------------------------- what stops it

    def line(self, prompt: str, meanwhile: Any = None) -> str:
        answer = super().line(prompt, meanwhile)
        if answer == "stop":
            self.halt()
            raise Stopped
        return answer

    def warmth(self, joints: Iterable[Joint]) -> tuple[int, str]:
        joints = list(joints)
        if self.laying:
            return 0, ""
        found = super().warmth(joints)
        for joint in joints:
            now = self.ask(joint.servo, f.TEMPERATURE)[1] or 0
            before = self.first_warmth.setdefault(joint.name, now)
            if now >= HOT or now - before > WARMER:
                raise GiveUp(f"{joint.title} is too warm ({now} C, {before} C at first). Let it cool.")
        return found

    def look(self, targets: dict[Joint, float], at_rest: bool = False) -> None:
        if not self.laying:
            return super().look(targets, at_rest)
        for joint, target in targets.items():
            if abs(self.angle(joint) - target) > c.BEHIND:
                raise GiveUp(f"{joint.title} was held back on its way down.")
        return None

    # ---------------------------------------------------------------- legs up and down

    def lift(self, leg: str) -> None:
        """Into the place through which every leg goes, by the way on which no foot presses on the floor."""
        _, upper, knee = joints = self.leg_of[leg]
        self.take(joints)
        a, b = self.angle(upper), self.angle(knee)
        ways = [((UP[0], b), [upper, knee]), ((a, UP[1]), [knee, upper])]
        if b > KNEE_FREE:
            ways.reverse()
        for corner, order in ways:
            corners = [(a, b), corner, UP]
            lowest = min(
                height(self.shape[leg], p + (q - p) * k / 20, r + (s - r) * k / 20)
                for (p, r), (q, s) in pairwise(corners)
                for k in range(21)
            )
            if lowest >= min(self.floor, height(self.shape[leg], a, b)) - LENIENT:
                self.raised.append(leg)
                for joint in order:
                    self.to({joint: UP[0] if joint is upper else UP[1]})
                return
        raise GiveUp(f"The {leg} leg cannot be raised without pressing on the floor. Lay it as after lying down.")

    def place(self, leg: str, pose: tuple[float, float], hip: float | None = None) -> None:
        _, upper, knee = self.leg_of[leg]
        self.to({upper: pose[0]})
        self.to({knee: pose[1]})
        if hip is not None:
            self.to({self.leg_of[leg][0]: hip})

    def put_down(self) -> None:
        """All raised legs, as they lie when the robot lies; from a box they hang down as far as there is room."""
        while self.raised:
            leg = self.raised[-1]
            hip, upper, knee = joints = self.leg_of[leg]
            self.to({hip: 0.0})
            if self.angle(knee) > KNEE_FREE:
                self.to({knee: KNEE_FREE})
            self.to({upper: UP[0]})
            low, bent = self.lying[leg]
            self.to({knee: bent})
            while self.box and low > upper.low and height(self.shape[leg], low - STEP, bent) > self.floor + ROOM:
                low -= STEP
            self.to({upper: max(low, upper.low)})
            self.let_go(joints)
            self.raised.pop()

    # ---------------------------------------------------------------- one end

    def find_end(self, joint: Joint, way: int, still: dict[Joint, float]) -> End:
        """Turns it one way until something holds it. `still` are the joints that must not give way."""
        self.moving = [joint]
        up = [j for leg in self.raised for j in self.leg_of[leg]]
        self.warmth(up)
        target, steps, behind_since = self.angle(joint), 0, None
        while target * way < RANGE_END:
            target = way * min(way * target + STEP, RANGE_END)
            self.angle(joint)
            self.move({joint: target}, STEP_TIME)
            self.wait(STEP_TIME)
            here = [self.angle(joint)]
            while (target - here[-1]) * way > BEHIND and len(here) < READINGS:
                here.append(self.angle(joint))
            late = (target - here[-1]) * way > STEP
            behind_since = (behind_since or time.monotonic()) if late else None
            if len(here) == READINGS and (target - here[-1]) * way > BEHIND:
                self.move({joint: here[-1] - way * BACK_OFF}, f.SHORTEST)
                pressed = time.monotonic() - (behind_since or time.monotonic())
                self.wait(0.3)
                self.look(still)
                return End(median(here), True, pressed)
            steps += 1
            self.look(still if steps % LOOK_EVERY == 0 else {})
            if steps % LOOK_EVERY == 0:
                self.warmth(up)
        return End(way * RANGE_END, False, 0.0)

    def measure(self, name: str, times: int) -> None:
        leg, part = name.split("_")
        hip, upper, knee = self.leg_of[leg]
        joint = hip if part == "hip" else knee
        kind, turn = self.kind(name)
        self.warm[name] = [self.ask(joint.servo, f.TEMPERATURE)[1] or 0]
        if kind == "middle":
            for other in self.neighbors(leg):
                self.lift(other)
                self.place(other, ASIDE, ASIDE_HIP * self.kind(f"{other}_hip")[1])
        self.lift(leg)
        self.to({hip: 0.0})
        tries = self.measured.setdefault(name, [])
        for _ in range(times):
            ends: list[End | None] = [None, None]  # low and high, all turned the same way round
            tries.append(ends)
            for side, away in ((1, 1), (0, -1)):
                drawn = DRAWN[kind][side]
                if drawn is None or (kind == "knee" and not side and not self.box):
                    continue
                pose = TURN.get(kind) or (KNEE_OUT if side else KNEE_IN)
                self.place(leg, pose)
                still = {upper: pose[0]} | ({knee: pose[1]} if joint is hip else {hip: 0.0})
                found = self.find_end(joint, away * turn, still)
                found = found._replace(at=found.at * turn)
                self.port.note(end=joint.name, side="high" if side else "low", **found._asdict())
                if found.met and (drawn - found.at) * away > TOO_EARLY:
                    raise GiveUp(
                        f"{joint.title} was held at {c.turned(found.at * turn)} degrees, long before it can end. "
                        "Look what is in the way: a cable, something on the floor, another leg."
                    )
                ends[side] = found
                f.say(f"{joint.title:24} {'ends' if found.met else 'was free'} at {c.turned(found.at * turn)} degrees")
                self.to({joint: 0.0 if joint is hip else pose[1]})
        self.put_down()
        self.warm[name].append(self.ask(joint.servo, f.TEMPERATURE)[1] or 0)

    def kind(self, name: str) -> tuple[str, int]:
        """What it is compared with, and the sign that turns its angles the same way round as those of the like ones."""
        leg, part = name.split("_")
        x, y, _ = self.shape[leg]["hip_at"]
        if part != "hip":
            return "knee", 1
        left = 1 if y > 0 else -1  # a larger angle turns a left leg back, a right one forward
        return ("corner", -left if x > 0 else left) if x else ("middle", left)

    def neighbors(self, leg: str) -> list[str]:
        side = self.shape[leg]["hip_at"][1]
        return [name for name, about in self.shape.items() if name != leg and about["hip_at"][1] * side > 0]

    # ---------------------------------------------------------------- parts

    def series(self, names: Sequence[str], times: int) -> None:
        where = f"on a box {self.box * 1000:.0f} mm high, legs free" if self.box else "on the floor"
        more = " Each middle hip raises all three legs of its side." if any("m_hip" in name for name in names) else ""
        titles = ", ".join(self.title(name) for name in names)
        with self.working(
            f"""The robot lies on its belly {where}. The arm is folded and stays limp. 25 cm are free all round.
            One leg after the other is raised, one joint turns to its end, slowly, and the leg is laid down again.{more}
            These joints: {titles}.{" Three times." if times > 1 else ""}
            Any key or line stops."""
        ):
            for joint, place in self.folded.items():
                here = self.angle(joint)
                if abs(here - place) > (ARM_AHEAD if joint.name == "limb_yaw" else ARM_FOLDED):
                    raise GiveUp(
                        f"The arm is not folded straight ahead: {joint.title} is at {c.turned(here)} degrees and "
                        f"should be near {c.turned(place)}. Lay it there by hand."
                    )
            try:
                for name in names:
                    self.measure(name, times)
            except GiveUp as reason:
                self.halt()
                f.say(f"STOPPING. {reason}\nThe leg is laid down now, if it can.")
                self.laying = True
                self.put_down()  # when that fails too, run() lets go
                raise

    def title(self, name: str) -> str:
        leg = self.leg_of[name.split("_")[0]]
        return leg[0 if name.endswith("hip") else 2].title

    # ---------------------------------------------------------------- what was found

    def report(self, file: Path) -> None:
        middle: dict[str, list[End | None]] = {}
        for name, tries in self.measured.items():
            whole: list[End | None] = []
            for side in (0, 1):
                ends = [one[side] for one in tries]
                there = [end for end in ends if end]
                at = median(end.at for end in there) if there else 0.0
                whole.append(
                    End(at, all(end.met for end in there), max(end.pressed for end in there)) if there else None
                )
            if any(whole):
                middle[name] = whole
        found: dict[str, Any] = {}
        print("\n    Ends in degrees. Hips are turned the same way round: high is away from the middle leg, or back.")
        print(
            f"    {'':24} {'low':>7} {'to like':>8} {'high':>7} {'to like':>8} {'spread':>7} {'before':>7} {'after':>6}"
        )
        for name, ends in middle.items():
            kind, turn = self.kind(name)
            like = [other for one, other in middle.items() if self.kind(one)[0] == kind]
            spreads, columns = [0.0], ""
            for side, end in enumerate(ends):
                values = [one.at for tried in self.measured[name] if (one := tried[side])]
                spreads.append(max(values, default=0.0) - min(values, default=0.0))
                near = [one.at for pair in like if (one := pair[side])]
                text = "-" if not end else c.turned(end.at) if end.met else "none"
                columns += f" {text:>7} {c.turned(end.at - median(near)) if end and len(near) > 1 else '-':>8}"
            says = verdict(DRAWN[kind], ends, like, turn)
            if max(spreads) > TOOTH / 3:
                says = "not sure: its end was not the same each time"
            spread = c.turned(max(spreads)) if len(self.measured[name]) > 1 else "-"
            warm = [*self.warm[name], "?"][:2]
            print(f"    {self.title(name):24}{columns} {spread:>7} {warm[0]:>5} C {warm[1]:>4} C")
            found[name] = {
                "tries": [[end and end._asdict() for end in one] for one in self.measured[name]],
                "turned_by": turn,
                "spread": max(spreads),
                "temperature": self.warm[name],
                "says": says,
            }
        print()
        for name, about in found.items():
            print(f"    {self.title(name)}: {about['says']}.")
        print('    "Higher" means: the servo reports larger angles at the ends than those of like joints do.')
        whole_file = {"format": 1, "radians": True, "box": self.box, "drawn": DRAWN, "joints": found}
        file.write_text(json.dumps(whole_file, indent=1) + "\n", encoding="ascii")
        self.port.note(result="ends", value=found)


def main() -> int:
    here = Path(__file__).resolve().parents
    parser = argparse.ArgumentParser(
        description="Finds a servo horn that sits one tooth off, by the ends of the joint."
    )
    parser.add_argument("--joint", help="only this one: lf_knee, rm_hip ...")
    parser.add_argument("--knees", action="store_true", help="all six")
    parser.add_argument("--hips", action="store_true", help="all six")
    parser.add_argument("--box", type=float, default=0.0, metavar="MM", help="height of the box under the belly")
    parser.add_argument("--port", default="/dev/rospider/board")
    parser.add_argument("--robot", type=Path, default=here[2] / "robots/rospider/robot.json" if len(here) > 2 else None)
    parser.add_argument("--out", type=Path, default=Path("joint-ends"), help="folder for the files (joint-ends)")
    given = parser.parse_args()
    robot = json.loads(given.robot.read_text(encoding="utf-8"))
    legs = [leg["name"] for leg in robot["leg"]]
    every = [f"{leg}_{part}" for part, wanted in (("knee", given.knees), ("hip", given.hips)) if wanted for leg in legs]
    if given.joint:
        if given.joint not in [f"{leg}_{part}" for leg in legs for part in ("knee", "hip")]:
            parser.error(f"--joint takes LEG_knee or LEG_hip, with LEG one of {', '.join(legs)}")
        every = [given.joint]
    if not every:
        parser.error("say what to measure: --joint lf_knee, --knees or --hips")
    if given.box and given.box / 1000 < (need := lowest_box(robot["leg"])):
        parser.error(f"a foot goes below the belly: the box must be at least {math.ceil(need * 1000)} mm high")
    if not f.may_begin():
        return 2
    turning = {f"{name.split('_')[0]}_{'hip' if name.endswith('hip') else 'lower'}" for name in every}
    joints, _ = f.load(given.robot)
    joints = [j._replace(low=-RANGE_END, high=RANGE_END) if j.name in turning else j for j in joints]
    given.out.mkdir(parents=True, exist_ok=True)
    log = given.out / time.strftime("joint-ends-%Y%m%dT%H%M%SZ.jsonl", time.gmtime())
    port = f.Port(given.port, log)
    ends = Ends(port, joints, robot, given.box / 1000)
    port.note(clock="monotonic", day=time.time(), joints=every, box=given.box)
    print("Knees and hips are turned to their ends. ANY KEY or line stops. Keep one hand on the power switch.")
    parts: list[c.Part] = [("The first joint, three times", lambda: ends.series(every[:1], 3))]
    if every[1:]:
        parts.append(("The other joints", lambda: ends.series(every[1:], 1)))
    done = c.play(ends, parts)
    if done is None:
        return 2
    wrong, still = done
    ends.report(log.with_suffix(".json"))
    port.note(result="wrong", value=wrong)
    port.flush()
    print("\nAll was measured." if not wrong else "\nNOT ALL WAS MEASURED:\n" + "\n".join(f"  - {w}" for w in wrong))
    print(f"The numbers are in {log.with_suffix('.json')}")
    c.goodbye(still, log)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
