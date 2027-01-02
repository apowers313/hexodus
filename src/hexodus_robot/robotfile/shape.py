"""What the guard needs of robot.urdf: which boxes the arm can hit, and which joints move them.

Every solid of the drawing becomes one box in robot.json, round ones too. Links that no joint turns are part of the one
they hang on. A robot without a joint that may be moved directly has nothing to look out for, and gets no list.
"""

from typing import Any, NamedTuple
from xml.etree import ElementTree as ET

import numpy as np

from hexodus_robot.robotfile.model import RobotFile

DECIMALS = 6


class _Place(NamedTuple):
    at: Any
    turned: Any

    def then(self, other: "_Place") -> "_Place":
        return _Place(self.at + self.turned @ other.at, self.turned @ other.turned)

    def told(self) -> dict[str, Any]:
        return {"at": _plain(self.at), "turned": _plain(self.turned.ravel())}


def shape(robot: RobotFile, urdf: str) -> list[dict[str, Any]]:
    """Links that move by themselves, each after the one it hangs on; the first is the body.

    `part` is what people are told: a leg, a sensor, a joint, "body", or "" for a piece of the arm.
    """
    known = {joint.name: joint for joint in robot.joint}
    if not any(joint.direct for joint in robot.joint):
        return []
    root = ET.fromstring(urdf)
    drawn = {link.get("name", ""): link for link in root.iter("link")}
    joints = {_end(joint, "child"): joint for joint in root.iter("joint")}
    legs = {joint: leg.name for leg in robot.leg for joint in leg.joints}
    sensors = {sensor.frame: sensor.name for sensor in robot.sensor}
    links: list[dict[str, Any]] = []
    placed: dict[str, tuple[int, _Place, bool, str]] = {}  # number in `links`, place there, of the arm, part
    order = [name for name in drawn if name not in joints]
    for name in order:  # grows while we go through it
        order += [child for child, joint in joints.items() if _end(joint, "parent") == name]
        joint = joints.get(name)
        if joint is None:
            placed[name] = 0, _Place(np.zeros(3), np.eye(3)), False, "body"
            if not links:
                links.append({"link": name, "boxes": []})
        else:
            on, place, arm, part = placed[_end(joint, "parent")]
            place = place.then(_origin(joint))
            mimic = joint.find("mimic")
            mover = joint.get("name", "") if mimic is None else mimic.get("joint", "")
            if joint.get("type") != "fixed" and mover in known:
                arm = arm or known[mover].direct
                part = "" if arm else legs.get(mover, mover if part == "body" else part)
                factor = 1.0 if mimic is None else float(mimic.get("multiplier", "1"))
                axis: Any = _numbers(joint.find("axis"), "xyz", "1 0 0")
                moved = {
                    "link": name,
                    "on": on,
                    "joint": mover,
                    "axis": _plain(axis / np.sqrt(axis @ axis)),
                    "factor": factor,
                }
                links.append({**moved, **place.told(), "boxes": []})
                on, place = len(links) - 1, _Place(np.zeros(3), np.eye(3))
            elif part == "body":
                part = sensors.get(name, part)
            placed[name] = on, place, arm, part
        on, place, _, part = placed[name]
        for solid in drawn[name].iter("collision"):
            half = _half(solid.find("geometry"))
            if half is not None:
                box = {"part": part, "half": _plain(half), **place.then(_origin(solid)).told()}
                links[on]["boxes"].append(box)
    return links


def mounted(urdf: str, link: str) -> tuple[float, float, float] | None:
    """Where this link sits on the body: meters ahead and to the left, and radians turned to the left.

    None: a joint moves it, or it does not stand upright."""
    joints = {_end(joint, "child"): joint for joint in ET.fromstring(urdf).iter("joint")}
    place = _Place(np.zeros(3), np.eye(3))
    while (joint := joints.get(link)) is not None:
        if joint.get("type") != "fixed":
            return None
        place, link = _origin(joint).then(place), _end(joint, "parent")
    (x, y, _), turned = place.at.tolist(), place.turned
    return (x, y, float(np.arctan2(turned[1, 0], turned[0, 0]))) if turned[2, 2] > 0.999 else None


def _half(geometry: ET.Element | None) -> Any:
    """Half the sides of the box round it. None: a file with a drawing, which nobody measures here."""
    found = geometry[0] if geometry is not None and len(geometry) else None
    if found is None or found.tag not in ("box", "cylinder", "sphere"):
        return None
    if found.tag == "box":
        return _numbers(found, "size", "0 0 0") / 2
    radius = float(found.get("radius", "0"))
    return np.array([radius, radius, float(found.get("length", 2 * radius)) / 2])


def _origin(element: ET.Element) -> _Place:
    origin = element.find("origin")
    (sr, sp, sy), (cr, cp, cy) = (f(_numbers(origin, "rpy", "0 0 0")) for f in (np.sin, np.cos))
    turned = [
        [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
        [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
        [-sp, cp * sr, cp * cr],
    ]
    return _Place(_numbers(origin, "xyz", "0 0 0"), np.array(turned))


def _end(joint: ET.Element, end: str) -> str:
    found = joint.find(end)
    return "" if found is None else found.get("link", "")


def _numbers(element: ET.Element | None, name: str, missing: str) -> Any:
    return np.array([float(n) for n in (missing if element is None else element.get(name, missing)).split()])


def _plain(numbers: Any) -> list[float]:
    return [round(float(n), DECIMALS) + 0.0 for n in numbers]
