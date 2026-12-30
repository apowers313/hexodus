"""Rules that the guard has too, tried with the same examples, which guard/tests/both_sides_test.cpp reads as well."""

import json
from typing import Any

import numpy as np
import pytest

from rospider_os.motion.geometry import Array
from rospider_os.motion.rules import Broken, Rules
from rospider_os.paths import TREE
from rospider_os.robotfile import describe, load_robot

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
    broken = Rules(ROBOT).broken(angles({}), rows, [seconds for seconds, _ in ending])
    assert broken == (Broken(example["motion"], example.get("joint", "")) if example["motion"] else None)
