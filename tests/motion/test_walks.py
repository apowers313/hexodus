"""The website's imitated robot walks as ours (page/fake/gait.ts): both are held to the angles in tests/walks.json.

After a change of the gait:  tools/dev python tests/motion/test_walks.py  writes that file anew. Then
page/tests/gait.test.ts says whether page/fake/gait.ts must follow.
"""

import json
import math
from dataclasses import replace
from typing import Any

import numpy as np

from hexodus_robot.motion import legged
from hexodus_robot.motion.trial import Trial, robot_for
from hexodus_robot.paths import TREE

FILE = TREE / "tests/walks.json"
EVERY = 4  # rounds
KEEP = (math.nan, math.nan, math.nan)
Parts = list[tuple[int, tuple[float, float, float]]]
STOP = (16, (0.0, 0.0, 0.0))
# Not at top speed: there the check of its plans holds the robot up for moments, which the website does not imitate.
# Nor at 0.03 or 0.04 m/s to the side: there that check lets one foot lift less for a few rounds.
WALKS: dict[str, tuple[Parts, tuple[float, float, float]]] = {  # rounds and speed of each part, and the pose
    "slowly ahead": ([(100, (0.02, 0.0, 0.0)), STOP], KEEP),
    "ahead, faster, then back": (
        [(60, (0.05, 0.0, 0.0)), (60, (0.1, 0.0, 0.0)), (60, (-0.075, 0.0, 0.0)), STOP],
        KEEP,
    ),
    "to the left, and on after a rest": (
        [(60, (0.0, 0.05, 0.0)), (20, (0.0, 0.0, 0.0)), (60, (0.0, 0.06, 0.0)), STOP],
        KEEP,
    ),
    "turning": ([(80, (0.0, 0.0, -0.25)), (60, (0.0, 0.0, 0.5)), STOP], KEEP),
    "an arc to the side": ([(100, (0.06, 0.05, 0.2)), STOP], KEEP),
}


def walked() -> dict[str, Any]:
    robot, own, standing = robot_for("rospider")
    walks: list[dict[str, Any]] = []
    for name, (parts, pose) in WALKS.items():
        trial = Trial(legged.Body, robot, own, standing, seed=0)
        for rounds, velocity in parts:
            trial.go(replace(trial.still(), velocity=velocity, pose=pose), rounds)
        legs = [list(robot.joints).index(joint) for leg in robot.legs for joint in leg.joints]
        rows = np.array(trial.rows)[::EVERY, legs].round(4).tolist()
        walks.append({"name": name, "parts": parts, "rows": rows})
    return {"what": __doc__.splitlines()[0] if __doc__ else "", "every": EVERY, "walks": walks}


def test_the_website_has_this_gait() -> None:
    kept, now = json.loads(FILE.read_text(encoding="ascii")), json.loads(json.dumps(walked()))
    again = "The gait walks otherwise than tests/walks.json has it: see the first lines of this file"
    for old, new in zip(kept["walks"], now["walks"], strict=True):
        assert (old["name"], old["parts"]) == (new["name"], new["parts"]), again
        assert np.abs(np.array(old["rows"]) - np.array(new["rows"])).max() < 2e-4, again


if __name__ == "__main__":
    made = walked()
    lines = [json.dumps(walk) for walk in made.pop("walks")]
    FILE.write_text(json.dumps(made)[:-1] + ', "walks": [\n' + ",\n".join(lines) + "\n]}\n", encoding="ascii")
