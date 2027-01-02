"""The robot files, their compiled copies and drawings."""

import importlib.util
import json
import math
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import numpy as np
import pytest
from tests.robots.drawn import Drawn

from hexodus_robot import robotfile
from hexodus_robot.paths import TREE
from hexodus_robot.robotfile import Leg, RobotFile, __main__, as_json, describe, load, load_robot
from hexodus_robot.robotfile.model import Power
from hexodus_robot.robotfile.shape import shape
from hexodus_robot.tomlfile import FileRefused

FILES = [*sorted(TREE.glob("robots/*/robot.toml")), *sorted(TREE.glob("tests/robots/*/robot.toml"))]
FLOOR_TO_HIPS_LYING = 0.017  # meters: the belly of the ROSpider lies on the floor


def foot(leg: Leg, a: float, b: float, c: float) -> tuple[float, float, float]:
    """The formula in the documentation of Leg."""
    direction, upper, lower = leg.zero[0] + a, leg.zero[1] + b, leg.zero[2] + b + c
    l0, l1, l2 = leg.lengths
    reach = l0 + l1 * math.cos(upper) + l2 * math.cos(lower)
    x, y, z = leg.hip_at
    return (
        x + reach * math.cos(direction),
        y + reach * math.sin(direction),
        z + l1 * math.sin(upper) + l2 * math.sin(lower),
    )


@pytest.mark.parametrize("path", FILES, ids=str)
def test_compiled_copy_is_current(path: Path) -> None:
    """If this fails: tools/dev python -m hexodus_robot.robotfile compile PATH"""
    robot = load(path)
    text = as_json(robot, path.with_suffix(".urdf").read_text(encoding="utf-8"))
    assert path.with_suffix(".json").read_text(encoding="utf-8") == text
    data = json.loads(text)
    data.pop("shape", None)
    assert RobotFile.model_validate_json(json.dumps(data)) == robot
    assert "*" not in text


@pytest.mark.parametrize("gripper", [-0.5, 0.0, 0.4, 0.8, 1.22])
def test_no_part_of_the_rospider_sticks_out_of_its_boxes(gripper: float) -> None:
    """The arm once could touch what the guard did not know: the top plate stood 43 mm above its box.

    Every triangle of the model is cut along the boxes that move with it. If this fails: make_urdf.py, then compile."""
    drawn = Drawn()
    drawn.pose({"gripper": gripper})
    model = json.loads(robotfile.model_text("rospider") or "")
    joints = {joint["child"]: joint for joint in model["joints"]}

    def placed(link: str, points: Any) -> tuple[str, Any]:
        """In the body's axes, and the link of robot.urdf that carries it."""
        if not (joint := joints.get(link)):
            return link, drawn.outward(link, points)
        lean = joint["rpy"][0] + joint["factor"] * gripper
        c, s = math.cos(lean), math.sin(lean)
        return placed(joint["parent"], points @ np.array([[1, 0, 0], [0, c, s], [0, -s, c]]) + joint["at"])

    out: dict[str, float] = {}
    for part in model["parts"]:
        solid = model["shapes"][part["shape"]]
        link, points = placed(part["link"], np.array(solid["points"]).reshape(-1, 3) / 10000)
        left = list(points[np.array(solid["faces"]).reshape(-1, 3)])
        boxes = drawn.boxes(link)
        if part["link"] in joints:  # the links of the gripper have other names there
            boxes += [box for name in drawn.links if name.startswith("gripper_") for box in drawn.boxes(name)]
        for at, turned, half in boxes:
            left = [rest for piece in left for rest in _outside(piece, at, turned, half + 1e-4)]
        if left:
            points: Any = np.concatenate(left)
            far: Any = np.min([np.max(abs((points - at) @ turned) - half, 1) for at, turned, half in boxes], 0)
            out[f"{part['link']} {part['look']}"] = round(1000 * float(far.max()), 1)
    assert not out, "mm that stick out"


def _outside(piece: Any, at: Any, turned: Any, half: Any) -> list[Any]:
    """What is left of a flat piece when a box takes away what is inside it."""
    found: list[Any] = []
    for axis in range(3):
        for side in (-1, 1):
            beyond = side * ((piece - at) @ turned[:, axis]) - half[axis]
            parts: tuple[list[Any], list[Any]] = [], []
            around: Any = zip(piece, np.roll(piece, -1, 0), beyond, np.roll(beyond, -1), strict=True)
            for a, b, p, q in around:
                parts[int(p > 0)].append(a)
                if (p > 0) != (q > 0):
                    middle = a + (b - a) * p / (p - q)
                    parts[0].append(middle)
                    parts[1].append(middle)
            if parts[1] and beyond.max() > 1e-9:
                found.append(np.array(parts[1]))
            if not parts[0]:
                return found
            piece = np.array(parts[0])
    return found


def test_the_guard_gets_every_solid_of_the_drawing() -> None:
    robot, urdf = load_robot("rospider"), robotfile.urdf_text("rospider")
    links = shape(robot, urdf)
    boxes = [box for link in links for box in link["boxes"]]
    assert len(boxes) == len(list(ET.fromstring(urdf).iter("collision")))
    assert {box["part"] for box in boxes} == {"", "body", "scan", *(leg.name for leg in robot.leg)}
    assert links[0]["link"] == "base_link"
    assert all(link["on"] < i for i, link in enumerate(links) if i)  # each after the one it hangs on


def test_shapes_of_other_drawings() -> None:
    """Fixed joints that are turned, gears, round things, and a file that nobody measures here."""
    robot = load_robot("rospider")
    urdf = """<robot name="x">
      <link name="base"/>
      <link name="mast">
        <collision><origin rpy="0 0 1.5707963"/><geometry><cylinder radius="0.01" length="0.2"/></geometry></collision>
        <collision><geometry><mesh filename="a.stl"/></geometry></collision>
      </link>
      <link name="turn"/>
      <link name="hand">
        <collision><origin xyz="0 0 0.1"/><geometry><sphere radius="0.02"/></geometry></collision>
      </link>
      <joint name="m" type="fixed">
        <origin xyz="1 0 0" rpy="0 0 1.5707963"/><parent link="base"/><child link="mast"/>
      </joint>
      <joint name="limb_yaw" type="revolute"><parent link="mast"/><child link="turn"/><axis xyz="0 0 2"/></joint>
      <joint name="gear" type="revolute">
        <mimic joint="limb_yaw" multiplier="-0.5"/><parent link="turn"/><child link="hand"/>
      </joint></robot>"""
    base, turn, hand = shape(robot, urdf)
    (mast,) = base["boxes"]
    assert (mast["part"], mast["at"], mast["half"]) == ("body", [1, 0, 0], [0.01, 0.01, 0.1])
    assert mast["turned"] == pytest.approx([-1, 0, 0, 0, -1, 0, 0, 0, 1], abs=1e-5)
    assert (turn["on"], turn["joint"], turn["axis"], turn["at"]) == (0, "limb_yaw", [0, 0, 1], [1, 0, 0])
    assert (hand["on"], hand["joint"], hand["factor"]) == (1, "limb_yaw", -0.5)
    assert hand["boxes"][0] | {"turned": 0} == {"part": "", "at": [0, 0, 0.1], "half": [0.02] * 3, "turned": 0}


@pytest.mark.parametrize("path", FILES, ids=str)
def test_drawing_has_the_same_joints(path: Path) -> None:
    robot, root = load(path), ET.parse(path.with_suffix(".urdf")).getroot()
    drawn = {
        j.get("name"): j.find("limit")
        for j in root.iter("joint")
        if j.get("type") != "fixed" and j.find("mimic") is None
    }
    links = {link.get("name") for link in root.iter("link")}
    assert list(drawn) == [j.name for j in robot.joint] or set(drawn) == {j.name for j in robot.joint}
    for joint in robot.joint:
        limit = drawn[joint.name]
        assert limit is not None
        assert (float(limit.get("lower", "")), float(limit.get("upper", ""))) == joint.limits
        assert float(limit.get("velocity", "")) == joint.speed
    assert {s.frame for s in robot.sensor} <= links
    assert "base_link" in links


@pytest.mark.parametrize(("script", "text"), [("make_urdf", robotfile.urdf_text), ("make_model", robotfile.model_text)])
def test_drawing_of_the_rospider_is_current(
    script: str, text: Callable[[str], str | None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """If this fails: tools/dev python robots/rospider/make_urdf.py, or make_model.py"""
    monkeypatch.setattr(sys, "path", [str(TREE / "robots/rospider"), *sys.path])  # one uses the other
    spec = importlib.util.spec_from_file_location(script, TREE / f"robots/rospider/{script}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.draw(load_robot("rospider")) == text("rospider")


def test_drawing_and_leg_formula_agree() -> None:
    robot = load_robot("rospider")
    root = ET.fromstring(robotfile.urdf_text("rospider"))
    joints = {j.get("name"): j for j in root.iter("joint")}

    def numbers(joint: str, name: str) -> list[float]:
        origin = joints[joint].find("origin")
        assert origin is not None
        return [float(n) for n in origin.get(name, "").split()]

    for leg in robot.leg:
        hip, upper, lower = leg.joints
        assert numbers(hip, "xyz") == pytest.approx(leg.hip_at)
        assert numbers(hip, "rpy")[2] == pytest.approx(leg.zero[0])
        assert numbers(upper, "rpy")[1] == pytest.approx(-leg.zero[1])
        assert numbers(lower, "rpy")[1] == pytest.approx(leg.zero[1] - leg.zero[2])
        reached = [numbers(upper, "xyz")[0], numbers(lower, "xyz")[0], numbers(f"{leg.name}_foot_mount", "xyz")[0]]
        assert reached == pytest.approx(leg.lengths)


def test_rospider_stands_up_with_level_feet_that_do_not_slide() -> None:
    robot = load_robot("rospider")
    legs = describe(robot, "").legs
    pose: dict[str, float] = {}
    places: list[list[tuple[float, float, float]]] = []
    for step in robot.pose_list.stand:
        pose |= step.joints
        places.append([foot(leg, *(pose[j] for j in leg.joints)) for leg in legs])
    lifted, *on_floor = places
    assert all(z > -FLOOR_TO_HIPS_LYING + 0.01 for _, _, z in lifted)
    heights: list[float] = []
    for feet in on_floor:
        assert max(z for *_, z in feet) - min(z for *_, z in feet) < 1e-3
        heights.append(-feet[0][2])
        for now, before in zip(feet, on_floor[0], strict=True):
            assert math.dist(now[:2], before[:2]) < 1e-3
    assert heights == sorted(heights)
    assert heights[0] == pytest.approx(FLOOR_TO_HIPS_LYING, abs=0.002)
    assert robot.body.pose
    assert robot.body.pose.height[0] < heights[-1] < robot.body.pose.height[1]


def test_rospider_lies_down_the_same_way() -> None:
    robot = load_robot("rospider")
    legs = {j for leg in robot.leg for j in leg.joints}
    up = [{k: v for k, v in s.joints.items() if k in legs} for s in robot.pose_list.stand[1:]]
    down = [{k: v for k, v in s.joints.items() if k in legs} for s in robot.pose_list.lie_down if legs & {*s.joints}]
    hips = {k for k in legs if k.endswith("hip")}
    assert [{k: v for k, v in s.items() if k not in hips} for s in down] == up[::-1]


def test_only_knees_and_corner_hips_have_ends_and_no_hip_toward_the_leg_beside_it() -> None:
    robot = load_robot("rospider")
    ends = {joint.name: joint.ends for joint in robot.joint if joint.ends}
    corners, knees = {f"{leg}_hip" for leg in ("lf", "lr", "rf", "rr")}, {leg.joints[2] for leg in robot.leg}
    assert ends.keys() == corners | knees
    for joint in robot.joint:
        assert joint.zero_within == (0.26 if joint.name in knees else 0.02)  # one tooth is 0.251
    for pair in robot.pair_limit:
        for name, factor in zip(pair.joints, pair.factors, strict=True):
            if name in ends:
                assert (ends[name].high if factor > 0 else ends[name].low) is None


def test_the_gripper_never_opens_so_far_that_its_gears_part() -> None:
    """Above 700 counts of servo 24 they can (rospider-spec, the gripper). What the guard lets pass as an error of the
    servo, and the most that a calibration may move the zero point, stay below that too."""
    gripper = next(j for j in load_robot("rospider").joint if j.gripper)
    assert gripper.gripper and gripper.limits == (gripper.gripper.closed, gripper.gripper.open)
    farthest = gripper.limits[1] + gripper.keep_within + gripper.zero_within
    assert float(gripper.wire["zero_count"]) + farthest / math.radians(0.24) < 700


def test_the_folded_arm_stays_as_far_from_the_legs_as_the_robot_file_says() -> None:
    """The comment on `carry`, for the worst places of a front leg. It was wrong once the gripper opened wider."""
    robot = load_robot("rospider")
    drawn = Drawn()
    jaws = next(j.gripper for j in robot.joint if j.gripper)

    def apart(gripper: float, hip: float, upper: float, lower: float) -> str:
        angles = robot.limb_pose["carry"] | {"gripper": gripper, "rf_hip": hip, "rf_upper": upper, "rf_lower": lower}
        return f"{1000 * drawn.apart(angles)['rf']:.0f} mm"

    text = (TREE / "robots/rospider/robot.toml").read_text(encoding="utf-8")
    text = text[text.index("# carry: folded") : text.index("[limb_pose]")]
    assert f"{apart(jaws.closed, 0.58, 2.04, -1.4)} from the legs wherever the gait has them" in text
    assert f"{apart(jaws.closed, 0.6, 2.04, 1.2)} from a leg anywhere inside its limits" in text
    assert "With the gripper open such a leg reaches the jaws" in text
    assert apart(jaws.open, 0.6, 2.04, 1.2).startswith("-")


def test_actions_follow_from_the_file() -> None:
    assert load_robot("rospider").actions() == ["walk", "pose", "stand", "lie_down", "joints", "gripper"]
    assert load_robot("small").actions() == ["stand", "lie_down"]


CHANGES = {
    'format = 1': ('format = 2', "format"),
    'name = "fl_lift"': ('name = "fl_swing"', "twice"),
    'limits = [-0.8, 0.8]': ("limits = [0.8, -0.8]", "lowest value"),
    'limits = [-1.0, 1.0]': ("limits = [-1.0, 1.0]\nends = { low = -1.1, high = 0.9 }", "inside its limits"),
    'joints = ["fl_swing", "bl_swing"]': ('joints = ["fl_swing", "xx"]', "xx is not a joint"),
    '"*_lift" = -0.4': ('"*_lift" = -1.4', "outside the limits"),
    '"*_swing" = 0.0, "*_lift" = 0.6': ('"*_foot" = 0.0', "fits no joint"),
    'battery = false': ("battery = true", "battery needs"),
    'speed = 4.0': ("speed = -4.0", "more than 0"),
    'driver = "rospider_board"': ('driver = "rospider_board"\nmotion = "legged"', "needs max_speed"),
    'title = ': ('motion = "trot"\ntitle = ', "legged"),
    'usb = "1a86:55d4"': ('usb = ', "cannot be understood"),
}  # fmt: skip


@pytest.mark.parametrize("old", CHANGES)
def test_mistake_is_told_with_its_line(old: str, tmp_path: Path) -> None:
    text = (TREE / "tests/robots/small/robot.toml").read_text(encoding="utf-8")
    new, said = CHANGES[old]
    assert old in text
    path = tmp_path / "robot.toml"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(FileRefused) as refused:
        load(path)
    mistake = refused.value.mistakes[0]
    assert said in str(mistake)
    line = text[: text.index(old)].count("\n") + 1
    if "legged" in new:  # what is missing is missing in [body]
        line = text[: text.index("[body]")].count("\n") + 2
    if "battery" in new:  # and here in the table, one line up
        line -= 1
    if "ends" in new:  # one line down
        line += 1
    assert mistake.line == line
    assert __main__.main(["check", str(path)]) == 1


def test_the_charge_begins_where_the_robot_must_lie_down_and_rises_to_100() -> None:
    robot = load_robot("rospider")
    battery = robot.power["lipo-3s"]
    assert battery.charge and battery.charge[0] == (battery.lie_down, 0) and battery.drop
    given = battery.model_dump()
    for wrong in ([(9.5, 0), (12.6, 100)], [(9.6, 0), (12.6, 90)], [(9.6, 0), (11.5, 50), (11.4, 60), (12.6, 100)]):
        with pytest.raises(ValueError, match="charge must rise"):
            Power.model_validate(given | {"charge": wrong})
    with pytest.raises(ValueError, match="only a battery"):
        Power.model_validate({"battery": False, "drop": {"holding": 0.1, "walking": 0.4}})


def test_command_line(tmp_path: Path) -> None:
    path = tmp_path / "robot.toml"
    for name in ("robot.toml", "robot.urdf"):
        (tmp_path / name).write_bytes((TREE / "tests/robots/small" / name).read_bytes())
    assert __main__.main(["compile", str(path)]) == 0
    assert (tmp_path / "robot.json").read_bytes() == (TREE / "tests/robots/small/robot.json").read_bytes()
    assert __main__.main([]) == 2


def test_a_gait_by_name_is_no_faster_than_the_robot() -> None:
    robot = load_robot("rospider")
    assert describe(robot, "", max_speed=(0.05, 0.1, 0.5)).gaits["tripod"] == (0.05, 0.1, 0.5)
    given = robot.model_dump()
    given["gait"][0]["max_speed"]["y"] = 0.11
    with pytest.raises(ValueError, match="faster than max_speed"):
        RobotFile.model_validate(given)
