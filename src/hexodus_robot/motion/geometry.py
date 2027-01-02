"""Legs with three joints, forward and inverse, and where the center of mass lies. Arrays of any leading shape."""

import math
from collections.abc import Mapping
from xml.etree import ElementTree as ET

import numpy as np
from numpy.typing import NDArray

from hexodus_robot.robotfile import RobotDescription

Array = NDArray[np.float64]
Index = NDArray[np.intp]
_UP = np.array([0.0, 0.0, 1.0])


class Legs:
    """All legs at once. Feet have the shape (..., legs, 3), joint angles (..., legs, 3) too."""

    def __init__(self, robot: RobotDescription) -> None:
        names = list(robot.joints)
        self.joints: Index = np.array([[names.index(j) for j in leg.joints] for leg in robot.legs], np.intp)
        self.hip = np.array([leg.hip_at for leg in robot.legs], np.float64)
        self.lengths = np.array([leg.lengths for leg in robot.legs], np.float64)
        self.zero = np.array([leg.zero for leg in robot.legs], np.float64)
        # for angles(), once for all plans
        _, l1, l2 = self.lengths.T
        self._sum, self._difference = l1 * l1 + l2 * l2, l1 * l1 - l2 * l2
        self._twice, self._product = 2 * l1, 2 * l1 * l2
        self._offset = self.zero.copy()
        self._offset[:, 2] += math.pi - self.zero[:, 1]

    def feet(self, angles: Array) -> Array:
        """Places of the feet in the body. The formula stands in robotfile.Leg."""
        l0, l1, l2 = self.lengths.T
        direction = self.zero[:, 0] + angles[..., 0]
        upper = self.zero[:, 1] + angles[..., 1]
        lower = self.zero[:, 2] + angles[..., 1] + angles[..., 2]
        reach = l0 + l1 * np.cos(upper) + l2 * np.cos(lower)
        height = l1 * np.sin(upper) + l2 * np.sin(lower)
        return self.hip + np.stack([reach * np.cos(direction), reach * np.sin(direction), height], -1)

    def angles(self, feet: Array) -> Array:
        """Joint angles with the knee up; nan where the foot is out of reach."""
        away = feet - self.hip
        x, y, z = away[..., 0], away[..., 1], away[..., 2]
        out = np.sqrt(x * x + y * y) - self.lengths[:, 0]
        square = out * out + z * z
        # Upper leg, lower leg and the line from the upper joint to the foot are a triangle: its angles at both joints.
        with np.errstate(invalid="ignore", divide="ignore"):
            upper = np.arccos((square + self._difference) / (self._twice * np.sqrt(square)))
            knee = np.arccos((self._sum - square) / self._product)
        angles = np.empty_like(away)
        angles[..., 0], angles[..., 1], angles[..., 2] = np.arctan2(y, x), np.arctan2(z, out) + upper, knee
        angles -= self._offset
        return angles - 2 * math.pi * np.floor(angles / (2 * math.pi) + 0.5)  # each between -pi and pi


def tilt(roll: float | Array, pitch: float | Array) -> Array:
    """Turns body axes into level axes: first roll about x, then pitch about y. Shape (..., 3, 3)."""
    cr, sr, cp, sp = np.cos(roll), np.sin(roll), np.cos(pitch), np.sin(pitch)
    turned = np.empty((*np.shape(roll), 3, 3))
    turned[..., 0, 0], turned[..., 0, 1], turned[..., 0, 2] = cp, sp * sr, sp * cr
    turned[..., 1, 0], turned[..., 1, 1], turned[..., 1, 2] = 0.0, cr, -sr
    turned[..., 2, 0], turned[..., 2, 1], turned[..., 2, 2] = -sp, cp * sr, cp * cr
    return turned


def into_body(feet: Array, pose: Array) -> Array:
    """Level places (floor at z = 0, below the body's origin) as the body sees them. pose: height, roll, pitch."""
    return (feet - pose[..., None, :1] * _UP) @ tilt(pose[..., 1], pose[..., 2])


def from_body(feet: Array, pose: Array) -> Array:
    """The other way round."""
    return feet @ np.swapaxes(tilt(pose[..., 1], pose[..., 2]), -1, -2) + pose[..., None, :1] * _UP


def pose_over(feet: Array) -> Array:
    """Height, roll and pitch of a body above the plane that fits these feet best (feet in the body)."""
    (a, b, c), *_ = np.linalg.lstsq(np.column_stack([feet[:, :2], np.ones(len(feet))]), feet[:, 2], rcond=None)
    up = np.array([-a, -b, 1.0]) / math.sqrt(a * a + b * b + 1)  # the floor's normal, in the body
    return np.array([-c * up[2], math.atan2(up[1], up[2]), math.atan2(-up[0], math.hypot(up[1], up[2]))])


class Mass:
    """Center of mass from the masses in robot.urdf, in the body."""

    def __init__(self, urdf: str) -> None:
        # In the order parent, child: index of the parent, joint that moves it, factor, origin, axis, mass, center
        self._links: list[tuple[int, str, float, Array, Array, float, Array]] = []
        if not urdf:
            return
        root = ET.fromstring(urdf)
        links = {link.get("name", ""): link for link in root.iter("link")}
        joints = {_link(joint, "child"): joint for joint in root.iter("joint")}
        order = [name for name in links if name not in joints]
        for name in order:  # grows while we go through it
            order += [child for child, joint in joints.items() if _link(joint, "parent") == name]
        for name in order:
            mass, center = _mass(links[name])
            joint = joints.get(name)
            if joint is None:
                self._links.append((-1, "", 0.0, np.eye(4), np.zeros(3), mass, center))
                continue
            mimic, moves, factor = joint.find("mimic"), joint.get("name", ""), 1.0
            if mimic is not None:
                moves, factor = mimic.get("joint", ""), float(mimic.get("multiplier", "1"))
            place, axis = joint.find("origin"), _numbers(joint.find("axis"), "xyz", "1 0 0")
            origin = _frame(_numbers(place, "xyz", "0 0 0"), _rpy(_numbers(place, "rpy", "0 0 0")))
            self._links.append((order.index(_link(joint, "parent")), moves, factor, origin, axis, mass, center))

    def center(self, joints: Mapping[str, float]) -> Array:
        """x, y, z in meters. The body's origin when the drawing holds no masses."""
        total, sum_ = 0.0, np.zeros(3)
        places: list[Array] = []
        for parent, moves, factor, origin, axis, mass, center in self._links:
            at = origin if parent < 0 else places[parent] @ origin
            if moves in joints:
                at = at @ _frame(np.zeros(3), _turn(axis, factor * joints[moves]))
            places.append(at)
            total += mass
            sum_ += mass * (at[:3, :3] @ center + at[:3, 3])
        return sum_ / total if total else sum_


def _link(joint: ET.Element, end: str) -> str:
    found = joint.find(end)
    return "" if found is None else found.get("link", "")


def _numbers(element: ET.Element | None, name: str, missing: str) -> Array:
    return np.array([float(n) for n in (missing if element is None else element.get(name, missing)).split()])


def _mass(link: ET.Element) -> tuple[float, Array]:
    mass = link.find("inertial/mass")
    center = _numbers(link.find("inertial/origin"), "xyz", "0 0 0")
    return (0.0 if mass is None else float(mass.get("value", "0"))), center


NOWHERE, LEVEL = np.eye(4), np.eye(3)  # kept, as making them costs more than all the rest of a frame


def _frame(place: Array, turned: Array) -> Array:
    frame = NOWHERE.copy()
    frame[:3, :3], frame[:3, 3] = turned, place
    return frame


def _rpy(angles: Array) -> Array:
    roll, pitch, yaw = angles
    return _turn(np.array([0.0, 0.0, 1.0]), yaw) @ tilt(roll, pitch)


def _turn(axis: Array, angle: float) -> Array:
    x, y, z = axis
    cross = np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
    return LEVEL + math.sin(angle) * cross + (1 - math.cos(angle)) * (cross @ cross)
