"""Draws robots/rospider/robot.urdf from robot.toml and the simple shapes below.

    tools/dev python robots/rospider/make_urdf.py
    tools/dev python -m rospider_os.robotfile compile robots/rospider/robot.toml  # the guard has the shapes from there

Joints, limits and leg lengths come from robot.toml. Shapes, masses and the places of limb and sensors stand here; they
are ours, simplified from the maker's drawings and weights. None of them is measured on a robot.
Axes of base_link: x forward, y left, z up; origin in the middle between the middle hips, at the height of the hips.
"""

import sys
from collections.abc import Sequence
from math import pi
from pathlib import Path
from xml.etree import ElementTree as ET

from rospider_os.robotfile import RobotFile, load

HERE = Path(__file__).parent
EFFORT = 1.5  # Nm; what the servos really give is not known

Shape = tuple[str, Sequence[float], Sequence[float]]  # box or cylinder (along z) or sphere, sizes, center


class Drawing:
    def __init__(self, robot: RobotFile) -> None:
        self.root = ET.Element("robot", name=robot.name)
        self.joints = {j.name: j for j in robot.joint}
        for name, color in (("body", "0.16 0.17 0.19 1"), ("metal", "0.62 0.64 0.67 1"), ("sensor", "0.1 0.35 0.6 1")):
            ET.SubElement(ET.SubElement(self.root, "material", name=name), "color", rgba=color)

    def link(self, name: str, mass: float = 0, shapes: Sequence[Shape] = (), material: str = "body") -> None:
        link = ET.SubElement(self.root, "link", name=name)
        if not shapes:
            return
        # The mass sits in the box round all shapes. Good enough for shapes this small.
        low = [min(c[i] - _half(s, i) for _, s, c in shapes) for i in range(3)]
        high = [max(c[i] + _half(s, i) for _, s, c in shapes) for i in range(3)]
        size = [b - a for a, b in zip(low, high, strict=True)]
        inertial = ET.SubElement(link, "inertial")
        ET.SubElement(inertial, "origin", xyz=_text([(a + b) / 2 for a, b in zip(low, high, strict=True)]))
        ET.SubElement(inertial, "mass", value=_text([mass]))
        square = [s * s for s in size]
        moments = [mass / 12 * (sum(square) - square[i]) for i in range(3)]
        names = ("ixx", "iyy", "izz")
        ET.SubElement(
            inertial,
            "inertia",
            {n: f"{m:.3e}" for n, m in zip(names, moments, strict=True)} | {"ixy": "0", "ixz": "0", "iyz": "0"},
        )
        for kind in ("visual", "collision"):
            for shape, sizes, center in shapes:
                part = ET.SubElement(link, kind)
                ET.SubElement(part, "origin", xyz=_text(center))
                geometry = ET.SubElement(part, "geometry")
                if shape == "box":
                    ET.SubElement(geometry, "box", size=_text(sizes))
                elif shape == "sphere":
                    ET.SubElement(geometry, "sphere", radius=_text(sizes))
                else:
                    ET.SubElement(geometry, "cylinder", radius=_text(sizes[:1]), length=_text(sizes[1:]))
                if kind == "visual":
                    ET.SubElement(part, "material", name=material)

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
        limits: Sequence[float],
    ) -> None:
        """A joint that the gears move along with another one; it is not in robot.toml."""
        joint = ET.SubElement(self.root, "joint", name=name, type="revolute")
        self._place(joint, parent, child, xyz, (0, 0, 0))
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


def _half(sizes: Sequence[float], axis: int) -> float:
    if len(sizes) == 3:
        return sizes[axis] / 2
    if len(sizes) == 2:
        return sizes[1] / 2 if axis == 2 else sizes[0]
    return sizes[0]


def _text(numbers: Sequence[float]) -> str:
    return " ".join(f"{n:.6f}".rstrip("0").rstrip(".") if n else "0" for n in numbers)


def draw(robot: RobotFile) -> str:
    d = Drawing(robot)
    d.link(
        "base_link",
        1.478,
        [("box", (0.223, 0.080, 0.050), (0, 0, 0.008)), ("box", (0.140, 0.130, 0.072), (0, 0, 0.019))],
    )
    for leg in robot.leg:
        (hip, upper, lower), (l0, l1, l2) = leg.joints, leg.lengths
        heading, rise, lean = leg.zero
        d.link(f"{hip}_link", 0.014, [("box", (l0, 0.024, 0.030), (l0 / 2, 0, 0))])
        d.turning(hip, "base_link", f"{hip}_link", leg.hip_at, (0, 0, 1), (0, 0, heading))
        d.link(f"{upper}_link", 0.086, [("box", (l1, 0.026, 0.024), (l1 / 2, 0, 0))])
        d.turning(upper, f"{hip}_link", f"{upper}_link", (l0, 0, 0), (0, -1, 0), (0, -rise, 0))
        shin = l2 - 0.006
        d.link(f"{lower}_link", 0.094, [("box", (shin, 0.018, 0.018), (shin / 2, 0, 0))])
        d.turning(lower, f"{upper}_link", f"{lower}_link", (l1, 0, 0), (0, -1, 0), (0, rise - lean, 0))
        d.link(f"{leg.name}_foot", 0.007, [("sphere", (0.006,), (-0.006, 0, 0))], "metal")
        d.fixed(f"{lower}_link", f"{leg.name}_foot", (l2, 0, 0))

    d.link("limb_yaw_link", 0.080, [("cylinder", (0.024, 0.030), (0, 0, 0.012))])
    d.turning("limb_yaw", "base_link", "limb_yaw_link", (0.0537, 0, 0.0660), (0, 0, 1))
    d.link("limb_shoulder_link", 0.090, [("box", (0.026, 0.040, 0.080), (0, 0, 0.040))])
    d.turning("limb_shoulder", "limb_yaw_link", "limb_shoulder_link", (0, 0, 0.0430), (0, -1, 0))
    d.link("limb_elbow_link", 0.090, [("box", (0.026, 0.040, 0.0806), (0, 0, 0.0403))])
    d.turning("limb_elbow", "limb_shoulder_link", "limb_elbow_link", (0, 0, 0.0800), (0, -1, 0))
    d.link("limb_wrist_link", 0.080, [("box", (0.026, 0.036, 0.045), (0, 0, 0.020))])
    d.turning("limb_wrist", "limb_elbow_link", "limb_wrist_link", (0, 0, 0.0806), (0, -1, 0))
    d.link("limb_roll_link", 0.080, [("box", (0.030, 0.050, 0.030), (0, 0, 0.015))])
    d.turning("limb_roll", "limb_wrist_link", "limb_roll_link", (0, 0, 0.0495), (0, 0, 1))

    # Each jaw hangs on a short arm and stays parallel to the other. Between the jaws: 9 mm at -0.5, 67 mm at 1.22.
    limits = d.joints["gripper"].limits
    for side, factor in (("left", -1), ("right", 1)):
        out = -factor
        arm, jaw = f"gripper_{side}_arm_link", f"gripper_{side}_link"
        d.link(arm, 0.010, [("box", (0.010, 0.006, 0.020), (0, 0, 0.010))], "metal")
        if side == "left":
            d.turning("gripper", "limb_roll_link", arm, (0, 0.0143, 0.030), (factor, 0, 0))
        else:
            d.following("gripper_right_arm", "gripper", 1, "limb_roll_link", arm, (0, -0.0143, 0.030), limits)
        d.link(jaw, 0.020, [("box", (0.018, 0.004, 0.045), (0, out * 0.002, 0.0225))], "metal")
        d.following(f"gripper_{side}_jaw", "gripper", -factor, arm, jaw, (0, 0, 0.0204), limits)
    d.link("gripper_tip")  # the point between the jaws
    d.fixed("limb_roll_link", "gripper_tip", (0, 0, 0.0835))

    d.link("camera_link", 0.043, [("box", (0.025, 0.090, 0.025), (0, 0, -0.012))], "sensor")
    d.fixed("limb_wrist_link", "camera_link", (-0.0417, 0, 0.0593))
    d.link("camera_color")  # axes of a picture: x right, y down, z into the scene
    d.fixed("camera_link", "camera_color", (0, 0, 0), (0, 0, -pi / 2))
    d.link("lidar_link", 0.046, [("cylinder", (0.019, 0.030), (0, 0, -0.008))], "sensor")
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
