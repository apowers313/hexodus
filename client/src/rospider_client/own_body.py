"""Which points of a scan are the robot itself: the same rule as on the page (page/src/robot/sensors.ts).

Both are tested with tests/own_body.json."""

import math
from collections.abc import Mapping, Sequence
from xml.etree import ElementTree as ET

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]
SELF = 0.085  # meters: so near to the lidar, or to the middle line of a part, is the robot itself


class OwnBody:
    """outline: of the body, seen from above. urdf: the drawing, which says where every part sits."""

    def __init__(self, outline: Sequence[Sequence[float]], urdf: str) -> None:
        self._outline = outline
        joints = {_text(j, "child", "link", ""): j for j in ET.fromstring(urdf).iter("joint")}
        waiting = [(_text(joint, "parent", "link", ""), child) for child, joint in joints.items()]
        places = {parent for parent, _ in waiting if parent not in joints}
        self._roots = sorted(places)
        self._parts: list[_Part] = []  # each after the one that carries it
        while ready := [pair for pair in waiting if pair[0] in places]:
            waiting = [pair for pair in waiting if pair[0] not in places]
            places.update(child for _, child in ready)
            self._parts += [_Part(parent, child, joints[child]) for parent, child in ready]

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
            lines = [(places[p.parent][:3, 3], places[p.child][:3, 3]) for p in self._parts if p.child != frame]
            own |= _near_a_line(points, np.array(lines).reshape(-1, 2, 3))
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
        places = {root: np.eye(4) for root in self._roots}
        for part in self._parts:
            places[part.child] = places[part.parent] @ part.turned(angles.get(part.moves, 0.0))
        return places


class _Part:
    """A link, and what of its joint does not change."""

    def __init__(self, parent: str, child: str, joint: ET.Element) -> None:
        self.parent, self.child = parent, child
        self.moves = _text(joint, "mimic", "joint", joint.get("name", ""))
        self._factor = float(_text(joint, "mimic", "multiplier", "1"))
        roll, pitch, yaw = _numbers(joint, "origin", "rpy", "0 0 0")
        x, y, z = np.eye(3)
        self._still = np.eye(4)
        self._still[:3, :3] = _turn(z, yaw) @ _turn(y, pitch) @ _turn(x, roll)
        self._still[:3, 3] = _numbers(joint, "origin", "xyz", "0 0 0")
        self._axis = _numbers(joint, "axis", "xyz", "1 0 0")

    def turned(self, angle: float) -> Array:
        """From the axes of the link that carries it."""
        if not angle:
            return self._still
        own = self._still.copy()
        own[:3, :3] @= _turn(self._axis, angle * self._factor)
        return own


def _near_a_line(points: Array, lines: Array) -> NDArray[np.bool_]:
    """Which points are nearer than SELF to one of the lines, each given by its two ends."""
    # one row for each point and line; a line that ends above or below all points is left out
    heights = points[~np.isnan(points[:, 2]), 2]
    if not len(heights) or not len(lines):
        return np.zeros(len(points), np.bool_)
    ends = lines[:, :, 2]
    lines = lines[(ends.min(1) < heights.max() + SELF) & (ends.max(1) > heights.min() - SELF)]
    start = lines[:, 0]
    along = lines[:, 1] - start
    off = points[:, None] - start
    part = np.clip((off * along).sum(2) / np.maximum(1e-12, (along**2).sum(1)), 0, 1)
    off -= part[:, :, None] * along
    near: NDArray[np.bool_] = ((off**2).sum(2) < SELF**2).any(1)
    return near


def _text(joint: ET.Element, tag: str, name: str, missing: str) -> str:
    found = joint.find(tag)
    return missing if found is None else found.get(name, missing)


def _numbers(joint: ET.Element, tag: str, name: str, missing: str) -> Array:
    return np.array([float(n) for n in _text(joint, tag, name, missing).split()])


def _turn(axis: Array, angle: float) -> Array:
    x, y, z = axis
    cross = np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
    return np.eye(3) + math.sin(angle) * cross + (1 - math.cos(angle)) * (cross @ cross)
