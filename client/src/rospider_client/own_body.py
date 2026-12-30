"""Which points of a scan are the robot itself: the same rule as on the page (page/src/robot/sensors.ts).

Both are tested with tests/own_body.json."""

import math
from collections.abc import Mapping, Sequence
from xml.etree import ElementTree as ET

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]
SELF = 0.05  # meters: so near to the lidar, or to the middle line of a part, is the robot itself


class OwnBody:
    """outline: of the body, seen from above. urdf: the drawing, which says where every part sits."""

    def __init__(self, outline: Sequence[Sequence[float]], urdf: str) -> None:
        self._outline = outline
        self._joints = {_text(j, "child", "link", ""): j for j in ET.fromstring(urdf).iter("joint")}
        self._parts = [(_text(j, "parent", "link", ""), child) for child, j in self._joints.items()]

    def among(
        self, angles: NDArray[np.float32], ranges: NDArray[np.float32], frame: str, joints: Mapping[str, float]
    ) -> NDArray[np.bool_]:
        """True where a point is the robot. frame: the link that the lidar is.

        joints: their angles now; one that is left out counts as 0."""
        own = ranges < SELF
        places = self._places(joints)
        if frame in places:
            flat = np.stack([np.cos(angles), np.sin(angles), np.zeros(len(angles))], 1)
            points = (flat * ranges[:, None]) @ places[frame][:3, :3].T + places[frame][:3, 3]
            own |= self._on_body(points)
            for parent, child in self._parts:
                if child != frame and child in places:
                    own |= _away(points, places[parent][:3, 3], places[child][:3, 3]) < SELF
        return own

    def _on_body(self, points: Array) -> NDArray[np.bool_]:
        """Seen from above."""
        x, y = points[:, 0], points[:, 1]
        inside = np.zeros(len(points), np.bool_)
        for (x1, y1), (x2, y2) in zip(self._outline, [*self._outline[1:], *self._outline[:1]], strict=True):
            if y1 != y2:
                inside ^= ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
        return inside

    def _places(self, angles: Mapping[str, float]) -> dict[str, Array]:
        """Every link in the axes of the body."""
        places = {parent: np.eye(4) for parent, _ in self._parts if parent not in self._joints}
        waiting = self._parts
        while ready := [pair for pair in waiting if pair[0] in places]:
            waiting = [pair for pair in waiting if pair[0] not in places]
            for parent, child in ready:
                joint = self._joints[child]
                moves = _text(joint, "mimic", "joint", joint.get("name", ""))
                angle = angles.get(moves, 0.0) * float(_text(joint, "mimic", "multiplier", "1"))
                roll, pitch, yaw = _numbers(joint, "origin", "rpy", "0 0 0")
                own = np.eye(4)
                x, y, z = np.eye(3)
                own[:3, :3] = _turn(z, yaw) @ _turn(y, pitch) @ _turn(x, roll)
                own[:3, :3] @= _turn(_numbers(joint, "axis", "xyz", "1 0 0"), angle)
                own[:3, 3] = _numbers(joint, "origin", "xyz", "0 0 0")
                places[child] = places[parent] @ own
        return places


def _away(points: Array, start: Array, end: Array) -> Array:
    """Distances from the line between two places."""
    line = end - start
    part = np.clip((points - start) @ line / max(1e-12, float(line @ line)), 0, 1)
    off: Array = points - start - part[:, None] * line
    return np.sqrt((off**2).sum(1))


def _text(joint: ET.Element, tag: str, name: str, missing: str) -> str:
    found = joint.find(tag)
    return missing if found is None else found.get(name, missing)


def _numbers(joint: ET.Element, tag: str, name: str, missing: str) -> Array:
    return np.array([float(n) for n in _text(joint, tag, name, missing).split()])


def _turn(axis: Array, angle: float) -> Array:
    x, y, z = axis
    cross = np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
    return np.eye(3) + math.sin(angle) * cross + (1 - math.cos(angle)) * (cross @ cross)
