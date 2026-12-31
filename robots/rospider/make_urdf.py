"""Draws robots/rospider/robot.urdf from robot.toml and from what make_model.py knows about the look of the robot.

    tools/dev python robots/rospider/make_urdf.py
    tools/dev python -m rospider_os.robotfile compile robots/rospider/robot.toml  # the guard has the shapes from there

Joints, limits and leg lengths come from robot.toml. The boxes are not written down: each link of the model is cut where
CUTS says, and round what lies between two cuts goes the smallest box. So no part sticks out of them, whatever changes
in make_model.py. Masses, where they sit, and the places of limb and sensors stand here; they are ours, simplified from
the maker's drawings and weights. None of them is measured on a robot.
Axes of base_link: x forward, y left, z up; origin in the middle between the middle hips, at the height of the hips.
"""

import sys
from collections.abc import Sequence
from math import ceil, floor, pi
from pathlib import Path
from xml.etree import ElementTree as ET

import make_model

from rospider_os.robotfile import RobotFile, load

HERE = Path(__file__).parent
EFFORT = 1.5  # Nm; what the servos really give is not known

Shape = tuple[str, Sequence[float], Sequence[float]]  # box or sphere, sizes, center
Weight = tuple[float, Sequence[float], Sequence[float]]  # kg, and the box it is spread over: sizes, center
Piece = list[make_model.Vec]  # flat, its corners in turn
Cut = tuple[str, float, "Cut | None", "Cut | None"]  # across which axis, at how many mm, and how both sides are cut on

# Few boxes cost little, many follow the robot closely. More of them where the arm comes near: on top of the body, and
# in the hand. The names of links are those of the model.
CUTS: dict[str, Cut] = {
    "base_link": (
        "z", 21.8,
        ("x", -77.3, None, ("x", 74.8, ("x", 17.2, None, None), None)),
        ("x", -68.6, None, ("x", 18.2, None, ("x", 86.3, None, None))),
    ),
    "hip_link": ("x", 19.8, None, None),
    "upper_link": ("x", 19.9, None, ("x", 64.4, None, None)),
    "lower_link": ("x", 45, None, None),
    "limb_yaw_link": ("z", 3.8, None, None),
    "limb_shoulder_link": ("z", 28.4, None, None),
    "limb_elbow_link": ("z", 28.6, None, None),
    "limb_wrist_link": ("x", -15.3, None, ("z", 21, None, None)),
    "limb_roll_link": ("z", 5.6, None, ("x", 2.2, None, None)),
    "look_left_finger": ("z", 21.8, None, None),
    "look_right_finger": ("z", 21.8, None, None),
}  # fmt: skip
# The gripper has other links in the model.
LOOKS = {
    f"gripper_{side}_{name}": f"look_{side}_{look}"
    for side in ("left", "right")
    for name, look in (("arm_link", "gear"), ("bar_link", "bar"), ("link", "finger"))
}


def boxes(pieces: Sequence[Piece], cut: Cut | None) -> list[Shape]:
    if cut:
        axis, at, below, above = cut
        sides = ((_part(pieces, "xyz".index(axis), at, k), on) for k, on in ((-1, below), (1, above)))
        return [box for part, on in sides for box in boxes(part, on)]
    # outward to a tenth of a millimeter
    low = [floor(10 * min(p[i] for piece in pieces for p in piece) + 1e-6) / 1e4 for i in range(3)]
    high = [ceil(10 * max(p[i] for piece in pieces for p in piece) - 1e-6) / 1e4 for i in range(3)]
    size, center = ([f(a, b) for a, b in zip(low, high, strict=True)] for f in (_length, _middle))
    return [("box", size, center)]


def _length(a: float, b: float) -> float:
    return b - a


def _middle(a: float, b: float) -> float:
    return (a + b) / 2


def _part(pieces: Sequence[Piece], axis: int, at: float, side: int) -> list[Piece]:
    """What of them lies on one side of a plane."""
    kept: list[Piece] = []
    for piece in pieces:
        part: Piece = []
        for a, b in zip(piece, [*piece[1:], piece[0]], strict=True):
            from_a, from_b = side * (a[axis] - at), side * (b[axis] - at)
            if from_a >= 0:
                part.append(a)
            if from_a * from_b < 0:
                x, y, z = (p + (q - p) * from_a / (from_a - from_b) for p, q in zip(a, b, strict=True))
                part.append((x, y, z))
        if part:
            kept.append(part)
    return kept


class Drawing:
    def __init__(self, robot: RobotFile) -> None:
        self.root = ET.Element("robot", name=robot.name)
        self.joints = {j.name: j for j in robot.joint}
        self.model = make_model.model(robot)
        for name, color in (("body", "0.16 0.17 0.19 1"), ("metal", "0.62 0.64 0.67 1"), ("sensor", "0.1 0.35 0.6 1")):
            ET.SubElement(ET.SubElement(self.root, "material", name=name), "color", rgba=color)

    def link(self, name: str, weight: Weight | None = None, shapes: Sequence[Shape] = (), look: str = "body") -> None:
        link = ET.SubElement(self.root, "link", name=name)
        if weight:
            mass, size, center = weight
            inertial = ET.SubElement(link, "inertial")
            ET.SubElement(inertial, "origin", xyz=_text(center))
            ET.SubElement(inertial, "mass", value=_text([mass]))
            square = [s * s for s in size]
            moments = [f"{mass / 12 * (sum(square) - square[i]):.3e}" for i in range(3)]
            ixx, iyy, izz = moments
            ET.SubElement(inertial, "inertia", ixx=ixx, iyy=iyy, izz=izz, ixy="0", ixz="0", iyz="0")
        for kind in ("visual", "collision"):
            for shape, sizes, center in shapes or self._shapes(name):
                part = ET.SubElement(link, kind)
                ET.SubElement(part, "origin", xyz=_text(center))
                geometry = ET.SubElement(part, "geometry")
                if shape == "box":
                    ET.SubElement(geometry, "box", size=_text(sizes))
                else:
                    ET.SubElement(geometry, "sphere", radius=_text(sizes))
                if kind == "visual":
                    ET.SubElement(part, "material", name=look)

    def _shapes(self, link: str) -> list[Shape]:
        """The boxes round everything that the model has on this link."""
        name = LOOKS.get(link, link)
        solids = [
            solid
            for (on, look, _), solid in self.model.parts.items()
            if on == name and not (look == "dark" and link.endswith("lower_link"))  # the foot is a link of its own
        ]
        pieces = [[solid.points[i] for i in face] for solid in solids for face in solid.faces]
        cut = CUTS.get(name) or CUTS.get(name.partition("_")[2])
        return boxes(pieces, cut) if pieces else []

    def placed(self, link: str) -> tuple[list[float], list[float]]:
        """Where the model has the joint of this part of the gripper, and how it is turned there."""
        joint = next(joint for joint in self.model.joints if joint["child"] == LOOKS[link])
        return joint["at"], joint["rpy"]

    def fixed(self, parent: str, child: str, xyz: Sequence[float], rpy: Sequence[float] = (0, 0, 0)) -> None:
        joint = ET.SubElement(self.root, "joint", name=f"{child}_mount", type="fixed")
        self._place(joint, parent, child, xyz, rpy)

    def turning(
        self,
        name: str,
        parent: str,
        child: str,
        xyz: Sequence[float],
        axis: Sequence[int],
        rpy: Sequence[float] = (0, 0, 0),
    ) -> None:
        """A joint of robot.toml."""
        known = self.joints.pop(name)
        joint = ET.SubElement(self.root, "joint", name=name, type="revolute")
        self._place(joint, parent, child, xyz, rpy)
        ET.SubElement(joint, "axis", xyz=_text(axis))
        self._limit(joint, *known.limits, known.speed)

    def following(
        self,
        name: str,
        leader: str,
        factor: int,
        parent: str,
        child: str,
        xyz: Sequence[float],
        rpy: Sequence[float],
        limits: Sequence[float],
    ) -> None:
        """A joint that the gears move along with another one; it is not in robot.toml."""
        joint = ET.SubElement(self.root, "joint", name=name, type="revolute")
        self._place(joint, parent, child, xyz, rpy)
        ET.SubElement(joint, "axis", xyz="1 0 0")
        low, high = sorted(factor * limit for limit in limits)
        self._limit(joint, low, high, 2.0)
        ET.SubElement(joint, "mimic", joint=leader, multiplier=str(factor))

    def _place(self, joint: ET.Element, parent: str, child: str, xyz: Sequence[float], rpy: Sequence[float]) -> None:
        ET.SubElement(joint, "origin", xyz=_text(xyz), rpy=_text(rpy))
        ET.SubElement(joint, "parent", link=parent)
        ET.SubElement(joint, "child", link=child)

    def _limit(self, joint: ET.Element, low: float, high: float, speed: float) -> None:
        ET.SubElement(joint, "limit", lower=_text([low]), upper=_text([high]), effort=str(EFFORT), velocity=str(speed))


def _text(numbers: Sequence[float]) -> str:
    return " ".join(f"{n:.6f}".rstrip("0").rstrip(".") if n else "0" for n in numbers)


def draw(robot: RobotFile) -> str:
    d = Drawing(robot)
    d.link("base_link", (1.478, (0.223, 0.130, 0.072), (0, 0, 0.019)))
    for leg in robot.leg:
        (hip, upper, lower), (l0, l1, l2) = leg.joints, leg.lengths
        heading, rise, lean = leg.zero
        d.link(f"{hip}_link", (0.014, (l0, 0.024, 0.030), (l0 / 2, 0, 0)))
        d.turning(hip, "base_link", f"{hip}_link", leg.hip_at, (0, 0, 1), (0, 0, heading))
        d.link(f"{upper}_link", (0.086, (l1, 0.026, 0.024), (l1 / 2, 0, 0)))
        d.turning(upper, f"{hip}_link", f"{upper}_link", (l0, 0, 0), (0, -1, 0), (0, -rise, 0))
        shin = l2 - 0.006
        d.link(f"{lower}_link", (0.094, (shin, 0.018, 0.018), (shin / 2, 0, 0)))
        d.turning(lower, f"{upper}_link", f"{lower}_link", (l1, 0, 0), (0, -1, 0), (0, rise - lean, 0))
        ball = [("sphere", (0.009,), (-0.009, 0.0015 if leg.hip_at[1] > 0 else -0.0015, 0.0007))]
        d.link(f"{leg.name}_foot", (0.007, (0.012, 0.012, 0.012), (-0.006, 0, 0)), ball, "metal")
        d.fixed(f"{lower}_link", f"{leg.name}_foot", (l2, 0, 0))

    d.link("limb_yaw_link", (0.080, (0.048, 0.048, 0.030), (0, 0, 0.012)))
    d.turning("limb_yaw", "base_link", "limb_yaw_link", (0.0537, 0, 0.0660), (0, 0, 1))
    d.link("limb_shoulder_link", (0.090, (0.026, 0.040, 0.080), (0, 0, 0.040)))
    d.turning("limb_shoulder", "limb_yaw_link", "limb_shoulder_link", (0, 0, 0.0430), (0, -1, 0))
    d.link("limb_elbow_link", (0.090, (0.026, 0.040, 0.0806), (0, 0, 0.0403)))
    d.turning("limb_elbow", "limb_shoulder_link", "limb_elbow_link", (0, 0, 0.0800), (0, -1, 0))
    d.link("limb_wrist_link", (0.080, (0.026, 0.036, 0.045), (0, 0, 0.020)))
    d.turning("limb_wrist", "limb_elbow_link", "limb_wrist_link", (0, 0, 0.0806), (0, -1, 0))
    d.link("limb_roll_link", (0.080, (0.030, 0.050, 0.030), (0, 0, 0.015)))
    d.turning("limb_roll", "limb_wrist_link", "limb_roll_link", (0, 0, 0.0495), (0, 0, 1))

    # Each jaw hangs on two parallel links and stays upright; the lower one is a gear that its neighbor turns along.
    # Between the jaws: 0 mm at -0.5, 28 mm at 0, 54 mm at 0.71.
    limits = d.joints["gripper"].limits
    for side, factor in (("left", -1), ("right", 1)):
        arm, bar, jaw = (f"gripper_{side}_{name}" for name in ("arm_link", "bar_link", "link"))
        at_arm, at_bar, at_jaw = (d.placed(link) for link in (arm, bar, jaw))
        d.link(arm, (0.010, (0.010, 0.006, 0.020), (0, 0, 0.010)), look="metal")
        if side == "left":
            d.turning("gripper", "limb_roll_link", arm, at_arm[0], (factor, 0, 0), at_arm[1])
        else:
            d.following("gripper_right_arm", "gripper", 1, "limb_roll_link", arm, *at_arm, limits)
        d.link(bar, (0.002, (0.003, 0.007, 0.037), (-0.005, 0, 0.015)), look="metal")
        d.following(f"gripper_{side}_bar", "gripper", factor, "limb_roll_link", bar, *at_bar, limits)
        d.link(jaw, (0.018, (0.018, 0.004, 0.045), (0, -0.002 * factor, 0.0225)), look="metal")
        d.following(f"gripper_{side}_jaw", "gripper", -factor, arm, jaw, *at_jaw, limits)
    d.link("gripper_tip")  # the point between the jaws
    d.fixed("limb_roll_link", "gripper_tip", (0, 0, 0.0835))

    d.link("camera_link", (0.043, (0.025, 0.090, 0.025), (0, 0, -0.012)), look="sensor")
    d.fixed("limb_wrist_link", "camera_link", (-0.0417, 0, 0.0593))
    d.link("camera_color")  # axes of a picture: x right, y down, z into the scene
    d.fixed("camera_link", "camera_color", (0, 0, 0), (0, 0, -pi / 2))
    d.link("lidar_link", (0.046, (0.038, 0.038, 0.030), (0, 0, -0.008)), look="sensor")
    d.fixed("base_link", "lidar_link", (0.0903, 0, 0.0480))
    d.link("imu_link")  # samples in our messages are already turned into the axes of the body
    d.fixed("base_link", "imu_link", (0, 0, 0))
    if d.joints:
        raise SystemExit(f"Not drawn: {', '.join(d.joints)}")
    ET.indent(d.root)
    note = "THIS FILE IS AUTO GENERATED: DO NOT EDIT THIS FILE. INSTEAD EDIT robots/rospider/make_urdf.py"
    return f'<?xml version="1.0"?>\n<!-- {note} -->\n{ET.tostring(d.root, encoding="unicode")}\n'


if __name__ == "__main__":
    text = draw(load(HERE / "robot.toml"))
    (HERE / "robot.urdf").write_text(text, encoding="ascii")
    sys.exit(0)
