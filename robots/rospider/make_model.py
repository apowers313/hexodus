"""Draws robots/rospider/model.json, what the ROSpider looks like, from the dimensions below.

    tools/dev python robots/rospider/make_model.py

This one is for people who look at the robot: every sheet part, and each of the 24 servos as a part of its own with the
name of its joint. make_urdf.py puts boxes round these parts, for the safety program, for ROS and for the simulator: run
it too after a change here.

Where the numbers are from: the parts were measured in the maker's published robot model (github.com/Hiwonder/ROSpider,
MIT License, Copyright (c) 2026 Hiwonder) and written down as outlines, thicknesses and places in the ROSpider spec
(github.com/apowers313/rospider-specs, CC BY 4.0). No file of the maker is in here, not simplified either: every part is
drawn anew from those numbers, rounded to half a millimeter or so, without screws, small holes and hidden tabs.
Nobody has measured a real robot. ESTIMATED marks what is only read off pictures.

Millimeters here, tenths of a millimeter in the file. The coordinates of a part are those of its page in the spec; a
Frame says where they lie in a link of robot.urdf.
"""

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from math import atan2, cos, hypot, pi, radians, sin
from pathlib import Path
from typing import TypedDict

from hexodus_robot.robotfile import RobotFile, load

HERE = Path(__file__).parent

Flat = tuple[float, float]
Vec = tuple[float, float, float]
Outline = Sequence[Flat]
Triangle = tuple[int, int, int]


# ---------------------------------------------------------------- solids


@dataclass
class Solid:
    points: list[Vec] = field(default_factory=list[Vec])
    faces: list[Triangle] = field(default_factory=list[Triangle])  # counterclockwise, seen from outside

    def add(self, other: "Solid") -> None:
        first = len(self.points)
        self.points += other.points
        self.faces += [(a + first, b + first, c + first) for a, b, c in other.faces]


def _area(outline: Outline) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outline, [*outline[1:], outline[0]], strict=True)) / 2


def _side(a: Flat, b: Flat, c: Flat) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _crosses(a: Flat, b: Flat, c: Flat, d: Flat) -> bool:
    return _side(a, b, c) * _side(a, b, d) < 0 and _side(c, d, a) * _side(c, d, b) < 0


def triangles(outline: Outline, holes: Sequence[Outline]) -> tuple[list[Flat], list[Triangle]]:
    """Cuts a flat piece into triangles. The points are the outline counterclockwise, then each hole clockwise."""
    loops = [list(outline) if _area(outline) > 0 else list(outline)[::-1]]
    loops += [list(hole) if _area(hole) < 0 else list(hole)[::-1] for hole in holes]
    points = [p for loop in loops for p in loop]
    numbers: list[list[int]] = []
    for loop in loops:
        start = sum(len(n) for n in numbers)
        numbers.append(list(range(start, start + len(loop))))
    edges = [(n[i - 1], n[i]) for n in numbers for i in range(len(n))]
    ring = numbers[0]
    # each hole is joined to the ring by the shortest cut that meets no edge
    for hole in sorted(numbers[1:], key=lambda n: -max(points[i][0] for i in n)):
        cuts = sorted(
            (hypot(points[r][0] - points[h][0], points[r][1] - points[h][1]), i, j)
            for i, r in enumerate(ring)
            for j, h in enumerate(hole)
        )
        for _, i, j in cuts:
            r, h = ring[i], hole[j]
            before, after = points[ring[i - 1]], points[ring[(i + 1) % len(ring)]]
            sees = [_side(before, points[r], points[h]) > 0, _side(points[r], after, points[h]) > 0]
            within = all(sees) if _side(before, points[r], after) > 0 else any(sees)
            if within and not any(_crosses(points[r], points[h], points[a], points[b]) for a, b in edges):
                break
        else:
            raise ValueError("a hole that cannot be reached")
        ring = [*ring[: i + 1], *hole[j:], *hole[: j + 1], *ring[i:]]
        edges.append((r, h))
    faces: list[Triangle] = []
    while len(ring) > 3:
        for i in range(len(ring)):
            a, b, c = ring[i - 1], ring[i], ring[(i + 1) % len(ring)]
            corners = [points[a], points[b], points[c]]
            if _side(*corners) <= 1e-9:
                continue
            inside = (
                points[k]
                for k in ring
                if points[k] not in corners
                and all(_side(corners[m - 1], corners[m], points[k]) >= -1e-9 for m in range(3))
            )
            if next(inside, None) is None:
                faces.append((a, b, c))
                del ring[i]
                break
        else:
            raise ValueError(f"an outline that crosses itself: {outline}")
    faces.append((ring[0], ring[1], ring[2]))
    return points, faces


def tilted(right: Vec, up: Vec, normal: Vec, near: float, far: float, outline: Outline, *holes: Outline) -> Solid:
    """A sheet between two distances along `normal`; its outline is given along `right` and `up`."""
    flat, cut = triangles(outline, holes)
    n = len(flat)

    def at(p: Flat, d: float) -> Vec:
        return (
            p[0] * right[0] + p[1] * up[0] + d * normal[0],
            p[0] * right[1] + p[1] * up[1] + d * normal[1],
            p[0] * right[2] + p[1] * up[2] + d * normal[2],
        )

    low, high = sorted((near, far))
    solid = Solid([at(p, low) for p in flat] + [at(p, high) for p in flat])
    solid.faces = [(c, b, a) for a, b, c in cut] + [(a + n, b + n, c + n) for a, b, c in cut]
    start = 0
    for loop in (outline, *holes):
        for i in range(len(loop)):
            a, b = start + i, start + (i + 1) % len(loop)
            solid.faces += [(a, b, b + n), (a, b + n, a + n)]
        start += len(loop)
    turned = (
        right[0] * (up[1] * normal[2] - up[2] * normal[1])
        - right[1] * (up[0] * normal[2] - up[2] * normal[0])
        + right[2] * (up[0] * normal[1] - up[1] * normal[0])
    )
    if turned < 0:
        solid.faces = [(c, b, a) for a, b, c in solid.faces]
    return solid


X, Y, Z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
PLANES = {"x": (Y, Z, X), "y": (X, Z, Y), "z": (X, Y, Z)}
S = 0.5**0.5


def sheet(across: str, near: float, far: float, outline: Outline, *holes: Outline) -> Solid:
    """A sheet that stands across one axis. Its outline is given along the other two, in the order x, y, z."""
    return tilted(*PLANES[across], near, far, outline, *holes)


def round_(center: Flat, radius: float, corners: int = 16) -> list[Flat]:
    """A circle with flat sides, half a step turned so that a side lies ahead."""
    turn = [2 * pi * (i + 0.5) / corners for i in range(corners)]
    return [(center[0] + radius * cos(t), center[1] + radius * sin(t)) for t in turn]


def block(low: Flat, high: Flat, cut: float = 0) -> list[Flat]:
    """A rectangle, with its corners cut off."""
    (a, b), (c, d), k = low, high, cut
    if not k:
        return [(a, b), (c, b), (c, d), (a, d)]
    return [(a + k, b), (c - k, b), (c, b + k), (c, d - k), (c - k, d), (a + k, d), (a, d - k), (a, b + k)]


def disc(
    across: str, near: float, far: float, center: Flat, radius: float, hole: float = 0, corners: int = 16
) -> Solid:
    return sheet(across, near, far, round_(center, radius, corners), *([round_(center, hole, corners)] if hole else []))


def both(half: Outline) -> list[Flat]:
    """An outline that is alike left and right of y = 0, from its left half, front to rear."""
    return [*half, *[(x, -y) for x, y in reversed(half)]]


def flipped(outline: Outline) -> list[Flat]:
    return [(a, -b) for a, b in outline]


# ---------------------------------------------------------------- where the coordinates of the spec lie in our links


@dataclass(frozen=True)
class Frame:
    link: str
    place: Callable[[Vec], Vec]
    mirrored: bool = False


def moved(link: str, x: float = 0, y: float = 0, z: float = 0) -> Frame:
    return Frame(link, lambda p: (p[0] + x, p[1] + y, p[2] + z))


def leaning(link: str, along: Flat, side: float, right: bool) -> Frame:
    """Upper and lower leg: the spec has x along the servo, our links have it along the line from joint to joint."""
    c, s = along[0] / hypot(*along), along[1] / hypot(*along)
    k = -1 if right else 1
    return Frame(link, lambda p: (p[0] * c + p[1] * s, k * (p[2] + side), p[0] * s - p[1] * c), right)


# ---------------------------------------------------------------- the model


class Joint(TypedDict):
    name: str
    parent: str
    child: str
    at: list[float]
    rpy: list[float]
    axis: list[int]
    moves: str
    factor: int


@dataclass
class Model:
    """Solids by link, look and servo."""

    parts: dict[tuple[str, str, str], Solid] = field(default_factory=dict[tuple[str, str, str], Solid])
    joints: list[Joint] = field(default_factory=list[Joint])

    def put(self, frame: Frame, look: str, solids: Iterable[Solid], servo: str = "") -> None:
        mine = self.parts.setdefault((frame.link, look, servo), Solid())
        for solid in solids:
            faces = [(c, b, a) for a, b, c in solid.faces] if frame.mirrored else solid.faces
            mine.add(Solid([frame.place(p) for p in solid.points], faces))

    def text(self) -> str:
        """`shapes`: points in tenths of a millimeter, three numbers each, and three points for each triangle."""
        shapes: list[str] = []
        parts: list[str] = []
        for (link, look, servo), solid in self.parts.items():
            number: dict[tuple[int, ...], int] = {}
            at = [number.setdefault(tuple(round(10 * c) for c in p), len(number)) for p in solid.points]
            faces = [(at[a], at[b], at[c]) for a, b, c in solid.faces]
            shape = json.dumps(
                {
                    "points": [c for p in number for c in p],
                    "faces": [i for f in faces if len(set(f)) == 3 for i in f],
                },
                separators=(",", ":"),
            )
            if shape not in shapes:
                shapes.append(shape)
            part = {"link": link, "look": look, "shape": shapes.index(shape)} | ({"servo": servo} if servo else {})
            parts.append(json.dumps(part))
        joints = [json.dumps(joint) for joint in self.joints]
        lists = {"joints": joints, "parts": parts, "shapes": shapes}
        return (
            '{\n"made_by": "robots/rospider/make_model.py; do not edit this file",\n'
            + ",\n".join(f'"{name}": [\n' + ",\n".join(lines) + "\n]" for name, lines in lists.items())
            + "\n}\n"
        )


# ---------------------------------------------------------------- servos
# Each is given by p, along the long side from the shaft to the far end, q across it, and h along the shaft; the
# toothed side is at negative h.

Turned = Callable[[float, float, float], Vec]


def turned(solids: Iterable[Solid], place: Turned) -> list[Solid]:
    """Puts solids that are given in p, q, h where the servo sits."""
    ends = [place(*p) for p in ((0, 0, 0), X, Y, Z)]
    p, q, h = ([e[i] - ends[0][i] for i in range(3)] for e in ends[1:])
    mirrored = (
        p[0] * (q[1] * h[2] - q[2] * h[1]) - p[1] * (q[0] * h[2] - q[2] * h[0]) + p[2] * (q[0] * h[1] - q[1] * h[0])
    ) < 0
    return [
        Solid([place(*p) for p in s.points], [(c, b, a) for a, b, c in s.faces] if mirrored else s.faces)
        for s in solids
    ]


HX_35H = [
    sheet("z", -14, 15, block((-10, -12.5), (35, 12.5), 1.5)),
    sheet("z", -16.5, -14, block((6, -12), (34.5, 12), 1.5)),
    sheet("z", 15, 16.5, block((5, -12), (34.5, 12), 1.5)),
    sheet("z", 16.5, 18.5, block((18, -9), (29, 9), 2)),
    disc("z", 15, 19, (0, 0), 3, corners=8),
]
HX_12H = [
    sheet("z", -12.5, 11.5, block((-9, -13), (26, 13), 1)),
    sheet("z", -13.5, -12.5, block((-6.5, -10), (23.5, 10), 1.5)),
    sheet("z", 11.5, 14, block((-5.5, -9), (22.5, 9), 1.5)),
    disc("z", -16.5, -13.5, (0, 0), 3, corners=8),
]
HTS_20H = [  # h from the underside of the ears, downward
    sheet("z", -7, 27.5, block((-10, -10), (30, 10), 1)),
    sheet("z", -11.5, -7, block((-9, -9.5), (28, 9.5), 1.5)),
    sheet("z", -4, 0, block((-17, -10), (37, 10), 1)),
    disc("z", -14, -11.5, (0, 0), 6, corners=12),
]

# ---------------------------------------------------------------- legs (spec: rebuild/frame-leg-parts.md)

# hip bracket: two forks at a right angle, joined by faces that lean by 45 degrees
_FORK_LEVEL = [(29.5, -9.5), (45, -9.5), (51.5, -7), (55.5, -1), (55, 4), (51, 10), (45, 11.5), (29.5, 11.5)]
_FORK_UPRIGHT = [(14, -10.5), (14, 10.5), (0, 10.5), (-6.5, 8), (-10.5, 2.5), (-10.5, -2.5), (-6.5, -8), (0, -10.5)]
HIP_BRACKET = [
    sheet("x", 22, 23.5, block((-13, -11.5), (13, 14), 1.5), round_((0, 1), 6, 8)),
    *(sheet("y", *y, _FORK_LEVEL, round_((45, 1), 4, 8)) for y in ((19, 20.5), (-20.5, -19))),
    *(sheet("z", *z, _FORK_UPRIGHT, round_((0, 0), 4, 8)) for z in ((21.5, 23), (-20.5, -19))),
    tilted(Y, (-S, 0, S), (S, 0, S), 25.4, 26.9, block((-10.5, -6), (10.5, 6))),
    tilted(Y, (S, 0, S), (S, 0, -S), 23.7, 25.2, block((-10.5, -4), (10.5, 8))),
    tilted((S, S, 0), Z, (S, -S, 0), 5.8, 7.3, block((25, -9.5), (35, 11.5))),
    tilted((S, -S, 0), Z, (S, S, 0), 5.8, 7.3, block((25, -9.5), (35, 11.5))),
]
HIP_HORNS = [  # of the hip servo, then of the upper leg servo; the last two do not turn with the leg but look alike
    disc("z", -19, -14, (0, 0), 9.5),
    disc("z", 16, 21.5, (0, 0), 10),
    disc("y", -19.5, -15, (45, 1), 9.7),
    disc("y", 16, 19.5, (45, 1), 9.7),
]
_EAR = [(39, 7), (39, 14), (32, 14), (30, 12.5), (29.5, 10), (30, 8)]
SADDLE = [
    sheet("x", 37.5, 39, block((-14, -17), (14, 18.5), 1)),
    *(sheet("z", *z, ear) for z in ((17, 18.5), (-17, -15.5)) for ear in (_EAR, flipped(_EAR))),
]
_UPPER_WALL = [
    (39.5, -14), (61, -13), (80, 25), (81, 30), (78.5, 36), (74.5, 38.5), (68, 38.5), (64, 36), (44, 14.5), (39.5, 14),
]  # fmt: skip
_UPPER_WINDOWS = [
    round_((71.3, 29.3), 4, 8),
    [(52.5, 15.5), (61.5, 7.5), (65, 6.5), (69, 14), (63, 17.5), (58, 22.5)],
    [(58, 3), (48.5, 11.5), (46, 10), (46, -2.5), (50, -4.5), (52, -7.5), (58.5, -7), (61, -1.5)],
]
UPPER_FRAME = [
    sheet("x", 39, 40.5, block((-14, -19.5), (14, 21), 1)),
    *(sheet("z", *z, _UPPER_WALL, *_UPPER_WINDOWS) for z in ((-20, -18.5), (20, 21.5))),
]
_COVER_SLOPE = ((0.443, 0.896, 0.0), Z, (0.896, -0.443, 0.0))
UPPER_COVER = [
    tilted(
        *_COVER_SLOPE, 59.3, 60.8, block((15, -18.5), (46, 20), 0.5),
        [(24, -10.5), (39, -10.5), (40, -7), (36.5, -3), (23.5, -3)], [(23.5, 5), (37, 5), (40, 8.5), (40, 12),
        (23.5, 12)],
    ),
    sheet("y", -13.8, -12.3, block((41, -18.5), (61, 20), 0.5)),
]  # fmt: skip
_RIVETS = [(47.5, -7.3), (62.2, 3.2)]
RIVETS = [disc("z", *z, at, 3, corners=8) for z in ((-21.5, -20), (21.5, 22.5)) for at in _RIVETS]
_KNEE_WALL = [
    (11, -15), (38.5, -15), (38.5, -14), (47, -12), (50, -9.5), (50, 5), (48, 8.5), (29.5, 15), (11, 14), (6, 11.5),
    (6, 9), (8.5, 7), (11, 7), (12.5, 9.5), (29, 9.5), (30.5, 7), (34.5, 6.5), (34.5, -6.5), (30.5, -7), (29, -9.5),
    (12.5, -9.5), (11, -7), (8.5, -7), (6, -9), (6, -11.5), (11, -14),
]  # fmt: skip
_SLOPES = (((0.0, -0.686, 0.727), (0.0, -0.727, -0.686)), ((0.0, 0.686, 0.727), (0.0, -0.727, 0.686)))
KNEE_BRACKET = [
    *(sheet("z", *z, _KNEE_WALL, block((37.5, -9.5), (41.5, 5), 1.5)) for z in ((17, 18.5), (-16.5, -15))),
    sheet("y", -22.5, -21, [(11, -9.5), (38.5, -9.5), (38.5, -6.5), (41.5, -3.5), (41.5, 4.5), (38.5, 8.5),
        (38.5, 11.5),
                            (11, 11.5), (11, 8.5), (13.5, 5.5), (13.5, -3), (11, -6.5)]),
    tilted(X, *_SLOPES[0], 21.4, 22.9, block((11, -1.5), (38.5, 8.5))),
    tilted(X, *_SLOPES[1], 22.7, 24.2, block((11, -7), (38.5, 3))),
]  # fmt: skip
_SHIN_WALL = [
    (38.5, -14), (115, -14), (115, -5), (113, -3), (60, 1), (59.5, 4), (44, 9.5), (40, 9), (38.5, 7),
]  # fmt: skip
_SHIN_WINDOWS = [
    [(84, -5.5), (87, -11.5), (98, -11.5), (98.5, -7.5), (96.5, -6)],
    [(74, -11.5), (84, -11.5), (81, -5), (74.5, -5), (73, -6.5)],
    [(50, 1.5), (50, -10.5), (55.5, -10.5), (55.5, 0.5), (51, 2.5)],
]
_ARROW = [(44, -5.5), (47.5, -5.5), (52.5, 1), (47.5, 7.5), (44, 7.5), (48.5, 1)]
SHIN = [
    *(sheet("z", *z, _SHIN_WALL, *_SHIN_WINDOWS) for z in ((15.5, 17), (-15, -13.5))),
    sheet("y", -20.7, -19.2, block((28.5, -8), (115, 10), 3), block((70, -0.5), (103.5, 2.5), 1),
          _ARROW, [(x + 11, z) for x, z in _ARROW]),
    tilted(X, *_SLOPES[0], 19.6, 21.1, block((38.5, -0.5), (115, 7.5))),
    tilted(X, *_SLOPES[1], 20.9, 22.4, block((38.5, -6), (115, 2))),
]  # fmt: skip
_FOOT_EAR = [(114, -6), (114, -13.5), (106, -13.5), (103.5, -11.5), (103.5, -8), (106, -6)]
FOOT_SADDLE = [
    sheet("x", 113.7, 115.2, [(-6, -13), (-2.5, -8.5), (-1, 1), (-2.5, 10.5), (-6, 15.5), (-13.5, 15.5), (-17, 10.5),
                              (-18.5, 1), (-17, -8.5), (-13.5, -13)]),
    *(sheet("z", *z, _FOOT_EAR) for z in ((-13, -11.5), (14, 15.5))),
]  # fmt: skip


def dome(center: Vec, radius: float, corners: int = 12) -> Solid:
    """Half a ball that looks along x."""
    x, y, z = center
    rings = [(x + radius * sin(t), radius * cos(t)) for t in (0, pi / 6, pi / 3)]
    solid = Solid([(a, y + r * cos(2 * pi * i / corners), z + r * sin(2 * pi * i / corners)) for a, r in rings
                   for i in range(corners)] + [(x + radius, y, z), (x, y, z)])  # fmt: skip
    top = len(solid.points) - 2
    for i in range(corners):
        j = (i + 1) % corners
        for k in (0, corners):
            solid.faces += [(k + i, k + j, k + corners + j), (k + i, k + corners + j, k + corners + i)]
        solid.faces += [(2 * corners + i, 2 * corners + j, top), (j, i, top + 1)]
    return solid


def legs(model: Model, robot: RobotFile) -> None:
    for leg in robot.leg:
        hip, upper, lower = leg.joints
        right = leg.hip_at[1] < 0
        heading = leg.zero[0]
        c, s = cos(heading), sin(heading)
        x, y = (1000 * v for v in leg.hip_at[:2])
        # the hip servo sits in the body, its shaft down, its long side toward the middle
        model.put(
            Frame("base_link", lambda p, c=c, s=s, x=x, y=y: (x + p[0] * c - p[1] * s, y + p[0] * s + p[1] * c, p[2])),
            "servo", turned(HX_35H, lambda p, q, h: (-p, q, h + 0.5)), hip,
        )  # fmt: skip
        at_hip = Frame(f"{hip}_link", lambda p, k=-1 if right else 1: (p[0], k * p[1], p[2] - 1.1), right)
        model.put(at_hip, "metal", HIP_BRACKET)
        model.put(at_hip, "bright", HIP_HORNS)
        at_upper = leaning(f"{upper}_link", (71.3, 29.3), -0.5, right)
        model.put(at_upper, "servo", HX_35H, upper)
        model.put(at_upper, "metal", [*SADDLE, *UPPER_FRAME, *UPPER_COVER])
        model.put(at_upper, "bright", [disc("z", -19, -14, (71.3, 29.3), 9.7), disc("z", 16.5, 20, (71.3, 29.3), 9.7)])
        model.put(at_upper, "dark", RIVETS)
        at_lower = leaning(f"{lower}_link", (124.2, -9.7), 0.3, right)
        model.put(at_lower, "servo", turned(HX_35H, lambda p, q, h: (p, q, h + 0.6)), lower)
        model.put(at_lower, "metal", [*KNEE_BRACKET, *SHIN, *FOOT_SADDLE])
        model.put(at_lower, "dark", [dome((115.2, -9.7, 1.2), 9)])


# ---------------------------------------------------------------- body (spec: rebuild/frame-body-parts.md)

_PLATE = both([
    (120.5, 40), (119.5, 41.5), (112.5, 41.5), (108, 39.5), (102.5, 39), (84.5, 21.5), (75, 31), (92.5, 49), (93, 53.5),
    (91.5, 55), (77.5, 42.5), (74, 41.5), (39, 41.5), (36, 43), (26.5, 52.5), (25, 55.5), (24.5, 66.5), (21.5, 67),
    (18, 63.5), (18, 38.5), (4, 38.5), (4, 63.5), (0.5, 67), (-2, 66.5), (-4.5, 62), (-13, 53.5), (-18.5, 51),
    (-63.5, 51), (-69.5, 55), (-71, 53.5), (-70.5, 49), (-53, 31), (-62, 21.5), (-80.5, 39), (-86, 39.5), (-90.5, 41.5),
    (-97, 41.5), (-98.5, 40),
])  # fmt: skip
_END = both([(1.5, 32), (4, 33), (4, 41.5), (9, 41.5), (14, 38.5), (21, 38.5), (26, 41.5), (31, 41.5), (31, 33),
             (33.5, 32)])  # fmt: skip
_END_PANEL = [(y, z) for z, y in _END]
_DISPLAY = block((-17, 15.5), (17, 26.5), 1)
PANELS = [
    sheet("x", 119.2, 120.7, _END_PANEL, _DISPLAY),
    sheet("x", -98.6, -97.1, _END_PANEL, block((-2, 9.5), (2, 25.5), 1.5),
          *(round_((y, z), 2, 6) for y in (-16, 16) for z in (9.5, 17.5, 25.5))),
]  # fmt: skip
for _k in (1, -1):
    _y = (0.0, 1.0 * _k, 0.0)
    PANELS.extend([
        tilted(X, Z, _y, 49.7, 51.2, [(-15, 1.5), (-15, 33.5), (-59, 33.5), (-60, 27), (-57, 21.5), (-57, 13.5),
                                      (-60, 9), (-59, 1.5)]),
        tilted((S, S * _k, 0), Z, (-S, S * _k, 0), 45.5, 47,
               [(25, 1.5), (39.5, 1.5), (40.5, 8.5), (37, 13.5), (37, 22), (40.5, 27), (39.5, 33.5), (25, 33.5)]),
        tilted(X, Z, _y, 39.9, 41.4, [(37.5, 1.5), (73, 1.5), (73.5, 8), (70, 13), (70, 21.5), (73.5, 26.5), (73, 33.5),
                                      (37.5, 33.5)]),
        tilted((-S, S * _k, 0), Z, (S, S * _k, 0), 54.3, 55.8,
               [(2.5, 1.5), (17, 1.5), (17.5, 8.5), (14, 13.5), (14, 22), (17.5, 27), (17, 33.5), (2.5, 33.5)]),
    ])  # fmt: skip
_COVER_HALF = [(73, 0), (73, 27), (72, 32), (-4, 32), (-5, 25), (-14, 12), (-15.5, 9)]
PLATES = [
    sheet("z", 0, 1.5, _PLATE, block((-4, -31.5), (72, 31.5), 1)),
    sheet("z", 33.5, 35, _PLATE, block((34, -11.5), (75.5, 11.5)), block((3, -17), (19, 17), 1.5),
          *(block((3, min(a, b)), (19, max(a, b)), 1.5) for a, b in ((23.5, 33.5), (-23.5, -33.5)))),
    sheet("z", -1.5, 0, both([(84, 9), (83, 12), (73.5, 25), (72, 32), (-4, 32), (-5, 25), (-14, 12), (-15.5, 9)]),
          block((63.5, -16), (73.5, 16), 3), block((-5, -16), (5, 16), 3),
          *(block((x - 2, y), (x + 2, y + 20), 1.5) for x in (18.2, 50.2) for y in (-26, 6))),
]  # fmt: skip
_TOWER_WALL = [
    (36, 35), (46, 35), (46, 38), (48, 40), (108.5, 40), (110.5, 38), (110.5, 35), (120.5, 35), (120.5, 42),
    (115.5, 48.5), (86.5, 56.5), (86, 65.5), (29, 65.5), (36, 55.5),
]  # fmt: skip
_TOWER_WINDOWS = [
    [(95, 47.5), (109, 46), (108, 47.5), (95.5, 50.5)],
    [(78.5, 49), (90, 48), (90.5, 51.5), (81.5, 54)],
    [(64.5, 62), (73.5, 50), (78.5, 57.5), (76, 62.5)],
]
_TOWER_SLOPE = [(29, 40.5), (86, 40.5), (87, 43), (120.5, 45.5), (122.5, 47.5), (122.5, 51), (29, 51)]
TOWER = [
    sheet("z", 75.1, 76.6, block((29.5, -28.5), (122.5, 28.5), 2), round_((65, 0), 25.3, 24),
          block((97, -1), (113, 1)), [(116.5, 1.5), (116.5, -1.5), (119, 0)]),
    tilted(Y, (-0.313, 0, 0.95), (0.95, 0, 0.313), 49.9, 51.4, block((-28.5, 63.5), (28.5, 80)),
           block((-22, 66.5), (22, 76.8), 3)),
    sheet("z", 91.2, 92.7, [(23.5, -28.5), (23.5, 28.5), (17.5, 29.5), (14.5, 25.5), (15.5, 22.5), (15.5, -22.5),
                            (14.5, -25.5), (17.5, -29.5)]),
]  # fmt: skip
for _k in (1, -1):
    TOWER.extend(
        [
            tilted(X, Z, (0, _k, 0), 33.5, 35, _TOWER_WALL, *_TOWER_WINDOWS),
            tilted(X, (0, -0.486 * _k, 0.874), (0, 0.874 * _k, 0.486), 61, 62.5, _TOWER_SLOPE),
        ]
    )
_LEAN = ((0.0, 1.0, 0.0), (0.313, 0.0, 0.95), (-0.95, 0.0, 0.313))
BACK_WALL = [
    sheet("x", -100.6, -99.1, [(-42, 78), (42, 78), (42, 46), (33.5, 37), (33.5, 35), (-33.5, 35), (-33.5, 37),
        (-42, 46)],
          *(block((min(a, b), z), (max(a, b), z + 4), 1.5) for a, b in ((6, 26),
          (-6, -26)) for z in (47.5, 55.5, 63.5))),
    tilted(*_LEAN, 118.5, 120, [(-42, 42.5), (42, 42.5), (42, 57), (28.5, 57), (27.5, 58.5), (-27.5, 58.5), (-28.5, 57),
                               (-42, 57)]),
    sheet("z", 35, 36.5, block((-99.1, -33.3), (-90.6, 33.3), 2)),
    *(sheet("z", 91.2, 92.7, block((-95, y), (-86.5, y + 13.2), 1)) for y in (28.8, -42)),
]  # fmt: skip
# The maker's pictures show one large window where its model has two slots: this one is for the voice box WonderEcho
# Pro. The box itself is not drawn, because nobody has written down how large it is.
TOP_PLATE = [
    sheet("z", 92.7, 94.2, [
        (22.5, 27.5), (7.5, 42), (-21, 42), (-26, 48), (-28, 49), (-51, 49), (-56, 42.5), (-93, 41.5), (-94, 39),
        (-94, -39), (-93, -41.5), (-56, -42.5), (-51, -49), (-28, -49), (-26, -48), (-21, -42), (7.5, -42),
        (22.5, -27.5),
    ], block((-57, -29), (-22, 29), 8)),
]  # fmt: skip
_AXIS = (65.0, 0.0)
TURNTABLE_FIXED = [
    disc("z", 76.6, 82.6, _AXIS, 27.5, 25, corners=24),
    disc("z", 82.6, 84.6, _AXIS, 32.5, 26, corners=24),
]
BATTERY = [sheet("x", -0.8, 69.2, block((-28.5, 3), (28.5, 22), 5))]

# Boards, as the maker's pictures show them. ESTIMATED: heights within 3 mm, places within 2 mm, plugs by eye.
_LONG = [(x, y) for x in (-86.4, -0.4) for y in (-24.4, 33.6)]
_SHORT = [(x, y) for x in (-86.4, -0.4) for y in (-15.1, 42.9)]
BOARDS_BRIGHT = [
    *(disc("z", 35, 54.5, at, 2.8, corners=6) for at in _LONG),
    *(disc("z", 56, 64, at, 2.8, corners=6) for at in _SHORT),
    *(sheet("z", 65.6, 65.6 + high, block((x, -35), (x + wide, -35 + deep)))
      for x, wide, deep, high in ((-83, 15, 12, 6), (-62, 14, 18, 16), (-43, 14, 18, 16), (-24, 17, 21, 13.5))),
    sheet("z", 42.6, 53, block((8, 28), (18, 42))),
]  # fmt: skip
BOARDS_DARK = [
    sheet("z", 41, 42.6, [(-49, -49.7), (0, -49.7), (0, -32), (28, -32), (28, 32), (0, 32), (0, 49.7), (-49, 49.7)]),
    sheet("z", 54.5, 56, block((-91, -29), (3, 47), 3), block((-38.5, -15), (-8, 33), 3), block((-79, -15),
        (-49, 33), 3)),
    sheet("z", 64, 65.6, block((-93.5, -33), (6.5, 47), 2)),
    sheet("z", 70, 91, block((-73, -8), (-14, 32), 2)),
    sheet("z", 76.5, 78, block((-15, -34), (6.5, 44.5), 1)),
    sheet("z", 42.6, 53, block((-20, -49), (-8, -36))),
]  # fmt: skip


def body(model: Model) -> None:
    # the spec counts from the underside of the bottom plate; our base_link lies between the middle hips
    at = moved("base_link", -11.3, 0, -16.55)
    model.put(at, "metal", [*PLATES, *PANELS, *TOWER, *BACK_WALL, *TOP_PLATE, *TURNTABLE_FIXED[1:]])
    model.put(at, "bright", [*TURNTABLE_FIXED[:1], *BOARDS_BRIGHT])
    model.put(at, "dark", [*BATTERY, *BOARDS_DARK, sheet("x", 115.2, 117.2, block((-17, 15), (17, 27)))])
    model.put(at, "servo", turned(HTS_20H, lambda p, q, h: (65 - p, q, 54.6 - h)), "limb_yaw")
    # lidar of the shape LD06: a square foot, and the round head that turns
    head = moved("lidar_link", 0, 0, -29.4)
    model.put(head, "dark", [
        sheet("z", 0, 20, block((-19, -19), (19, 19), 6)),
        disc("z", 20, 32.8, (0, 0), 17.6, corners=20),
    ])  # fmt: skip


# ---------------------------------------------------------------- arm (spec: rebuild/frame-arm-parts.md)

_LOBE = [(4.5, 15), (4, 20), (1.5, 23), (-1.5, 23), (-4, 20), (-4.5, 15)]
_FOOT = [*_LOBE, (-13, 15), (-13, 6), (-20, 4), (-23, 1.5), (-23, -1.5), (-20, -4), (-13, -6), (-13, -15),
         *[(-x, -y) for x, y in _LOBE], (13, -15), (13, -6), (20, -4), (23, -1.5), (23, 1.5), (20, 4), (13, 6),
         (13, 15)]  # fmt: skip
_FOOT_UPRIGHT = [(5, 2), (13, 2), (13, 12.5), (12, 13.5), (7, 13), (7, 8.5), (5, 8)]
_SLEEVE_EAR = [
    (14.5, 14.5), (14.5, 37), (10, 37), (8, 34.5), (8.5, 32.5), (10.5, 32), (10.5, 25.5), (9, 24.5), (9, 15.5),
    (10, 14.5),
]  # fmt: skip
SHOULDER = [
    disc("z", 0, 2, (0, 0), 24, corners=24),
    sheet("z", 2, 3.5, _FOOT),
    *(sheet("y", *y, [(k * x, z) for x, z in _FOOT_UPRIGHT]) for y in ((16, 17.5), (-17.5, -16)) for k in (1, -1)),
    *(sheet("x", *x, [(-16, 6), (16, 6), (16, 37), (6, 37), (3, 34), (-3, 34), (-6, 37), (-16, 37)])
      for x in ((13.8, 14.8), (-14.8, -13.8))),
    sheet("z", 6, 7, block((-14, -16), (14, 16)), round_((0, 0), 11, 12)),
    *(sheet("y", *y, [(k * x, z) for x, z in _SLEEVE_EAR]) for y in ((16, 17), (-17, -16)) for k in (1, -1)),
]  # fmt: skip


def yoke(left: float, right: float) -> list[Solid]:
    """The fork that sits on the horns of the servo below; the outer faces of its walls in y."""
    wall = [(14, 0), (14, 19.5), (5.5, 19.5), (5.5, 16), (4.5, 15.5), (-4.5, 15.5), (-5.5, 16), (-5.5, 19.5),
        (-14, 19.5),
            (-14, 0), (-12.5, -2.5), (-6, -2.5), (-3.5, 3), (0, 4.5), (3.5, 3), (6, -2.5), (12.5, -2.5)]  # fmt: skip
    # the leaning faces end 7.5 mm nearer to the middle, at the top; a window goes through the bend
    slope = [(14, -10.6), (14, 0), (-14, 0), (-14, -10.6), (-5.5, -10.6), (-5.5, -6.5), (5.5, -6.5), (5.5, -10.6)]
    out = [
        sheet("z", 25.6, 27.1, block((-14, right + 7.6), (14, left - 7.6)), round_((0, (left + right) / 2), 4.5, 8)),
        sheet("y", left - 1.5, left, wall),
        sheet("y", right, right + 1.5, wall),
    ]
    for edge, k in ((left - 7.6, 1), (right + 7.6, -1)):
        corner = S * (k * edge + 27.1)  # along the normal
        along = S * (27.1 - k * edge)
        solid = tilted(X, (0, -S * k, S), (0, S * k, S), corner - 1.5, corner, [(x, along + v) for x, v in slope])
        out.append(solid)
    return out


_BOX_WINDOW = [(8, 56.5), (10, 58.5), (10, 85), (7, 86.5), (-7, 86.5), (-10, 85), (-10, 58.5), (-8, 56.5)]
ARM_BOX = [
    *(sheet("y", *y, block((-14, 27.1), (14, 92)), _BOX_WINDOW, block((-4.5, 36.5), (4.5, 50), 2))
      for y in ((11.4, 12.9), (-13.8, -12.3))),
    sheet("z", 27.1, 28.6, block((-14, -12.3), (14, 11.4)), round_((0, -0.5), 4.5, 8)),
    sheet("z", 90.5, 92, [(14, -12.3), (14, -1), (8, -1), (5, -6.5), (0, -8), (-5, -6.5), (-8, -1), (-14, -1),
                          (-14, -12.3)]),
    sheet("z", 90.5, 92, [(14, 11.4), (14, 0), (8, 0), (5, 5.5), (0, 7.5), (-5, 5.5), (-8, 0), (-14, 0), (-14, 11.4)]),
    *(sheet("x", *x, [(-12, 90), (-12, 54), (-10, 53), (-10, 29.5), (9, 29.5), (9, 53), (11, 54), (11, 90)],
            block((-1.2, 45), (0.3, 83.5)))
      for x in ((-14.2, -13.2), (13.2, 14.2))),
]  # fmt: skip
_WRIST_WALL = [
    (-14, 0), (-14, 42), (26, 42), (25, 38.5), (14, 26.5), (13.5, -1.5), (11.5, -2.5), (6, -2.5), (3.5, 3), (0, 4.5),
    (-3.5, 3), (-6, -2.5), (-12.5, -2.5),
]  # fmt: skip
WRIST_YOKE = [
    *(sheet("y", *y, _WRIST_WALL, block((-4.7, 13), (4.7, 20), 1)) for y in ((19.6, 21.1), (-19.9, -18.4))),
    sheet("z", 47, 48.5, [(26, 15), (-14, 15), (-20.5, 11.5), (-22, 10), (-22, -8), (-20.5, -10.5), (-14, -13.5),
                          (26, -13.5)],
          [(23.5, -7), (23.5, 8), (21.5, 10.5), (8, 10.5), (2, 11.5), (-3, 11), (-8, 8), (-10.5, 3), (-10, -4),
          (-6, -8.5),
           (0, -10), (8, -9.5), (21.5, -9.5)]),
    tilted(X, (0, -S, S), (0, S, S), 43.9, 45.4, block((-14, 14.4), (26, 24))),
    tilted(X, (0, S, S), (0, -S, S), 43, 44.5, block((-14, 15.4), (26, 25))),
]  # fmt: skip
CAMERA_BRACKET = [  # x across the arm, y toward the wrist yoke
    sheet("z", 0, 2, [(22.5, -8.5), (27.5, -4.5), (27.5, 4.5), (21, 8.5), (12.5, 17), (11.5, 23), (9, 25.5),
        (-10.5, 25.5),
                      (-12.5, 23), (-13, 17), (-21.5, 8.5), (-26, 7.5), (-28, 4.5), (-28, -4.5), (-24.5, -8)],
          block((-9.5, 6.5), (9, 18.5), 2)),
]  # fmt: skip
CAMERA = [  # x ahead, y across, z up in the picture
    sheet("x", -14.2, 5.8, block((-38.3, -10.9), (38.3, 10.9), 5)),
]
CAMERA_EYES = [disc("x", 5.8, 6.3, (y, 0), r, corners=12) for y, r in ((-20, 3), (0, 3), (10, 3.2))]


def arm(model: Model) -> None:
    yaw = moved("limb_yaw_link")
    model.put(yaw, "metal", [*SHOULDER, disc("z", -7.5, -6, (0, 0), 24, corners=24)])
    model.put(yaw, "bright", [disc("z", -12.6, -7.5, (0, 0), 9.5)])
    model.put(yaw, "servo", turned(HX_35H, lambda p, q, h: (q, h - 0.5, 43 - p)), "limb_shoulder")
    # each link steps to the left a little, as the horns of the servos do
    upper = moved("limb_shoulder_link", 0, 0.45)
    model.put(upper, "metal", [*yoke(21, -22), *ARM_BOX])
    model.put(upper, "bright", [disc("y", 14, 19.6, (0, 0), 10), disc("y", -20.5, -15, (0, 0), 9.5)])
    model.put(upper, "servo", turned(HX_12H, lambda p, q, h: (q, h, 80 - p)), "limb_elbow")
    fore = moved("limb_elbow_link", 0, 0.3)
    model.put(fore, "metal", yoke(21.1, -19.8))
    model.put(moved("limb_elbow_link", 0, 1.4), "metal", ARM_BOX)
    model.put(fore, "bright", [disc("y", 15, 19.6, (0, 0), 9.7), disc("y", -18.3, -13, (0, 0), 9.5)])
    model.put(fore, "servo", turned(HX_12H, lambda p, q, h: (q, h + 1.1, 80 - p)), "limb_wrist")
    wrist = moved("limb_wrist_link", 0, 1.3)
    model.put(wrist, "metal", WRIST_YOKE)
    model.put(wrist, "bright", [disc("y", 15.2, 19.6, (0, 0), 9.7), disc("y", -18.4, -13, (0, 0), 9.5)])
    model.put(wrist, "servo", turned(HX_12H, lambda p, q, h: (p, q + 0.8, 35 - h)), "limb_roll")
    model.put(Frame("limb_wrist_link", lambda p: (p[1] - 41.7, 1.3 - p[0], p[2] + 44.85)), "metal", CAMERA_BRACKET)
    # the camera looks along the arm, the upper side of its picture away from the gripper
    model.put(Frame("camera_link", lambda p: (-p[2], p[1] + 1.3, p[0])), "dark", CAMERA)
    model.put(Frame("camera_link", lambda p: (-p[2], p[1] + 1.3, p[0])), "bright", CAMERA_EYES)


# ---------------------------------------------------------------- gripper (spec: rebuild/frame-arm-parts.md#gripper)

LEAN = 0.54  # of the gear links at count 500. The empty jaws met at -28.6 degrees on the robot (measured 2026-12-31)
GEAR_AT = (14.0, 33.6)
LINK_AT = (5.0, 52.6)
_GRIPPER_PLATE = [
    (13, 5), (17, 7), (18.5, 14), (25.5, 20.5), (26.5, 24), (26, 37), (23, 42.5), (9, 50.5), (7, 55.5), (-6, 56),
    (-8, 54), (-9, 50.5), (-20, 44.5), (-25.5, 38.5), (-26.5, 34.5), (-26, 21.5), (-24, 18.5), (-18.5, 14), (-18, 8.5),
    (-14.5, 5.5),
]  # fmt: skip
GRIPPER = [
    sheet("x", -1, 0.5, _GRIPPER_PLATE, round_(GEAR_AT, 11, 12)),
    sheet("z", 16.5, 18, block((0.5, -13), (27.8, 18))),
    sheet("x", 26.3, 27.8, [(18, 16.5), (22.5, 21), (23.5, 24), (23.5, 43.5), (21.5, 47.5), (18.5, 48.5), (-8, 48.5),
                            (-12, 47), (-13, 43.5), (-13, 16.5)], block((-9, 24), (20, 43.5), 2)),
    sheet("x", 0.5, 2, block((-18, 5), (18, 18), 4)),
    sheet("x", -5, -3, [(-9.5, 0), (9.5, 0), (9.5, 11.5), (5, 15), (-5, 15), (-9.5, 11.5)]),
    *(disc("x", -3, -1, (y, 10.2), 4, corners=8) for y in (-5, 5)),
    sheet("z", 0, 2, [(-5, -9.5), (2, -9), (8, -4.5), (9, 0), (8, 4.5), (2, 9), (-5, 9.5), (-5, 4), (2, 3.5), (4, 0),
                      (2, -3.5), (-5, -4)]),
]  # fmt: skip


def gear(first: float) -> Solid:
    """A gear link: a bar of 30 mm on a wheel with seven teeth, one every 20 degrees from `first`."""
    rim: list[Flat] = []
    end = first + 120
    for degree in range(0, 360, 20):
        t = first + degree
        if t <= end:
            rim += [
                (r * cos(radians(t + d)), r * sin(radians(t + d)))
                for d, r in ((-6, 12.5), (-2, 15.4), (2, 15.4), (6, 12.5))
            ]
        else:
            rim.append((12.5 * cos(radians(t)), 12.5 * sin(radians(t))))
    tip = [(5.0, 32.0), (2.5, 34.5), (-2.5, 34.5), (-5.0, 32.0)]
    ahead = sorted(rim, key=lambda p: (atan2(p[1], p[0]) - pi / 2) % (2 * pi))
    return sheet("x", -6.7, -3.7, [*[p for p in ahead if p[1] < 0 or abs(p[0]) > 5], (5.0, 11.5), *tip, (-5.0, 11.5)])


PARALLEL = sheet("x", -6.9, -3.9, [
    (1.5, 3.5), (1.5, 26.5), (3.5, 29), (3.5, 31), (1.5, 33.5), (-1.5, 33.5), (-3.5, 31), (-3.5, 29), (-1.5, 26.5),
    (-1.5, 3.5), (-3.5, 1), (-3.5, -1), (-1.5, -3.5), (1.5, -3.5), (3.5, -1), (3.5, 1),
])  # fmt: skip
# Finger of the left side, from the joint with its gear link, and its jaw without the small teeth.
FINGER = sheet("x", -4.2, 1.8, [(y - 9, z + 19) for y, z in (
    (4.5, -21), (6.5, -23.5), (9.5, -24), (12.5, -22.5), (14, -18.5), (5, 1), (4.5, 14), (3, 15.5), (0.5, 16), (-2, 14),
    (-3, -0.5))])  # fmt: skip
JAW = sheet("x", -5.7, 3.3, [(y - 9, z + 19) for y, z in (
    (3.5, 5), (5.4, 8), (5.4, 15), (3, 20), (-1.5, 25), (-4, 25.5), (-6, 23), (-6.3, 14), (-3, 9.5), (-2, 6),
    (0, 4))])  # fmt: skip


def gripper(model: Model) -> None:
    out = 3.5  # from the shaft of servo 23 to the frame of the gripper
    plate = moved("limb_roll_link", 0, 0, out)
    model.put(plate, "metal", GRIPPER)
    model.put(moved("limb_roll_link"), "bright", [disc("z", -2, 3.5, (0, 0), 9.5)])
    model.put(plate, "servo", turned(HX_12H, lambda p, q, h: (h + 14.4, 14 - p, 33.8 + q)), "gripper")
    # robot.urdf has one short arm for each jaw; here are the four links and two fingers that it stands for
    for side, k in (("left", 1), ("right", -1)):

        def mine(name: str, k: int = k, side: str = side) -> Frame:
            return Frame(f"look_{side}_{name}", lambda p: (p[0], k * p[1], p[2]), k < 0)

        def joint(name: str, parent: str, at: Vec, lean: float, k: int = k, side: str = side) -> None:
            """Turns with the gripper by the angle of its servo, outward or, for the finger, back again."""
            made: Joint = {
                "name": f"look_{side}_{name}_joint",
                "parent": parent,
                "child": f"look_{side}_{name}",
                "at": [round(v / 1000, 5) for v in at],
                "rpy": [-k * lean, 0, 0],
                "axis": [1, 0, 0],
                "moves": "gripper",
                "factor": -k if lean > 0 else k,
            }
            model.joints.append(made)

        joint("gear", "limb_roll_link", (0, k * GEAR_AT[0], GEAR_AT[1] + out), LEAN)
        joint("bar", "limb_roll_link", (0, k * LINK_AT[0], LINK_AT[1] + out), LEAN)
        joint("finger", f"look_{side}_gear", (0, 0, 30), -LEAN)
        # the teeth of one gear meet the gaps of the other
        model.put(mine("gear"), "dark", [gear(160 if k > 0 else 170)])
        model.put(mine("bar"), "dark", [PARALLEL])
        model.put(mine("finger"), "dark", [FINGER, JAW])
    model.put(Frame("look_left_gear", lambda p: p), "bright", [disc("x", -3.7, 1.2, (0, 0), 9.6)])


def model(robot: RobotFile) -> Model:
    made = Model()
    body(made)
    legs(made, robot)
    arm(made)
    gripper(made)
    return made


def draw(robot: RobotFile) -> str:
    return model(robot).text()


if __name__ == "__main__":
    (HERE / "model.json").write_text(draw(load(HERE / "robot.toml")), encoding="ascii")
