"""Which points of a scan are the robot itself: the same rule as on the page (page/src/robot/sensors.ts)."""

import math
from collections.abc import Mapping
from dataclasses import replace
from typing import Any
from xml.etree import ElementTree as ET

import numpy as np
from numpy.typing import NDArray

from rospider_client import Scan

Array = NDArray[np.float64]
SELF = 0.05  # meters: so near to the lidar, or to the middle line of a part, is the robot itself


def without_itself(scan: Scan, about: Mapping[str, Any], urdf: str, angles: Mapping[str, float]) -> Scan:
    """The scan with nan where it shows the robot; `scan` itself when it does not.

    about: the answer of GET robot. angles: of the joints now; one that is left out counts as 0."""
    frame = next(s["frame"] for s in about["sensors"] if s["name"] == "scan")
    places, parts = _places(urdf, angles)
    own = scan.ranges < SELF
    if frame in places:
        flat = np.stack([np.cos(scan.angles), np.sin(scan.angles), np.zeros(len(scan.angles))], 1)
        points = (flat * scan.ranges[:, None]) @ places[frame][:3, :3].T + places[frame][:3, 3]
        own |= _inside(points, about["outline"])
        for parent, child in parts:
            if child != frame:
                own |= _away(points, places[parent][:3, 3], places[child][:3, 3]) < SELF
    return replace(scan, ranges=np.where(own, np.float32(np.nan), scan.ranges)) if own.any() else scan


def _inside(points: Array, outline: list[tuple[float, float]]) -> NDArray[np.bool_]:
    """Seen from above, on the body."""
    x, y = points[:, 0], points[:, 1]
    inside = np.zeros(len(points), np.bool_)
    for (x1, y1), (x2, y2) in zip(outline, [*outline[1:], *outline[:1]], strict=True):
        if y1 != y2:
            inside ^= ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
    return inside


def _away(points: Array, start: Array, end: Array) -> Array:
    """Distances from the line between two places."""
    line = end - start
    part = np.clip((points - start) @ line / max(1e-12, float(line @ line)), 0, 1)
    off: Array = points - start - part[:, None] * line
    return np.sqrt((off**2).sum(1))


def _places(urdf: str, angles: Mapping[str, float]) -> tuple[dict[str, Array], list[tuple[str, str]]]:
    """Every link in the axes of the body, and the pairs of links that a joint connects."""
    joints = {_text(j, "child", "link", ""): j for j in ET.fromstring(urdf).iter("joint")}
    parts = [(_text(j, "parent", "link", ""), child) for child, j in joints.items()]
    places = {parent: np.eye(4) for parent, _ in parts if parent not in joints}
    waiting = parts
    while ready := [pair for pair in waiting if pair[0] in places]:
        waiting = [pair for pair in waiting if pair[0] not in places]
        for parent, child in ready:
            joint = joints[child]
            moves = _text(joint, "mimic", "joint", joint.get("name", ""))
            angle = angles.get(moves, 0.0) * float(_text(joint, "mimic", "multiplier", "1"))
            roll, pitch, yaw = _numbers(joint, "origin", "rpy", "0 0 0")
            own = np.eye(4)
            x, y, z = np.eye(3)
            own[:3, :3] = _turn(z, yaw) @ _turn(y, pitch) @ _turn(x, roll)
            own[:3, :3] @= _turn(_numbers(joint, "axis", "xyz", "1 0 0"), angle)
            own[:3, 3] = _numbers(joint, "origin", "xyz", "0 0 0")
            places[child] = places[parent] @ own
    return places, [pair for pair in parts if pair[1] in places]


def _text(joint: ET.Element, tag: str, name: str, missing: str) -> str:
    found = joint.find(tag)
    return missing if found is None else found.get(name, missing)


def _numbers(joint: ET.Element, tag: str, name: str, missing: str) -> Array:
    return np.array([float(n) for n in _text(joint, tag, name, missing).split()])


def _turn(axis: Array, angle: float) -> Array:
    x, y, z = axis
    cross = np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
    return np.eye(3) + math.sin(angle) * cross + (1 - math.cos(angle)) * (cross @ cross)
