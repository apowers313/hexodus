"""Rules that the guard has too, tried with the same examples, which guard/tests/both_sides_test.cpp reads as well."""

import json
from typing import Any

import numpy as np
import pytest
from tests.robots.drawn import Drawn

from hexodus_robot.motion.geometry import Array, Legs
from hexodus_robot.motion.rules import Broken, Rules, Touch
from hexodus_robot.paths import TREE
from hexodus_robot.robotfile import describe, load_robot

EXAMPLES: dict[str, list[dict[str, Any]]] = json.loads((TREE / "tests/both_sides.json").read_text(encoding="ascii"))
FILE = load_robot("rospider")
ROBOT = describe(FILE, "")


@pytest.mark.parametrize("example", EXAMPLES["plans"], ids=lambda e: e["name"])
def test_plans(example: dict[str, Any]) -> None:
    def angles(named: dict[str, float]) -> Array:
        return np.array([named.get(name, 0.0) for name in ROBOT.joints])

    ending = example.get("ending", [[0.3, {}], [0.6, {}]])
    rows = np.array(
        [angles(row) for row in (example.get("first", {}), example.get("second", {}), *(q for _, q in ending))]
    )
    touch = next((Touch(name, read) for name, read in example.get("touch", {}).items()), None)
    broken = Rules(ROBOT).broken(angles(example.get("before", {})), rows, [seconds for seconds, _ in ending], touch)
    assert broken == (Broken(example["motion"], example.get("joint", "")) if example["motion"] else None)


@pytest.mark.parametrize("example", EXAMPLES["legs"], ids=lambda e: f"{e['leg']} {e['angles']}")
def test_legs(example: dict[str, Any]) -> None:
    legs, i = Legs(ROBOT), [leg.name for leg in ROBOT.legs].index(example["leg"])
    feet = np.tile(np.array(example["foot"]), (len(ROBOT.legs), 1))
    turned = legs.angles(feet)[i]
    if example["angles"] is None:
        assert np.isnan(turned).any()
        return
    assert turned == pytest.approx(example["angles"], abs=1e-5)
    angles = np.tile(np.array(example["angles"]), (len(ROBOT.legs), 1))
    assert legs.feet(angles)[i] == pytest.approx(example["foot"], abs=1e-6)


def test_arm() -> None:
    """The guard's own geometry is held to that of MuJoCo."""
    drawn, stands = Drawn(), {name: angle for step in FILE.pose_list.stand for name, angle in step.joints.items()}
    for example in EXAMPLES["arm"]:
        apart = drawn.apart(stands | example["angles"])
        assert sorted(part for part, gap in apart.items() if gap < 0.005) == example["parts"], example["name"]
