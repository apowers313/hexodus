"""Leg geometry forward and back, body poses, center of mass."""

import math

import numpy as np
import pytest

from hexodus_robot import robotfile
from hexodus_robot.motion.geometry import Legs, Mass, from_body, into_body, pose_over
from hexodus_robot.robotfile import describe, load_robot

FILE = load_robot("rospider")
ROBOT = describe(FILE, robotfile.urdf_text("rospider"))
LEGS = Legs(ROBOT)
LIMITS = np.array([j.limits for j in ROBOT.joints.values()])[LEGS.joints]


def test_one_foot_by_hand() -> None:
    leg = ROBOT.legs[0]
    a, b, c = 0.2, 0.7, -0.6
    direction, upper, lower = leg.zero[0] + a, leg.zero[1] + b, leg.zero[2] + b + c
    reach = leg.lengths[0] + leg.lengths[1] * math.cos(upper) + leg.lengths[2] * math.cos(lower)
    x, y, z = leg.hip_at
    expected = [
        x + reach * math.cos(direction),
        y + reach * math.sin(direction),
        z + leg.lengths[1] * math.sin(upper) + leg.lengths[2] * math.sin(lower),
    ]
    assert LEGS.feet(np.tile([a, b, c], (len(ROBOT.legs), 1)))[0] == pytest.approx(expected)


def test_back_and_forward() -> None:
    rng = np.random.default_rng(1)
    angles = rng.uniform(LIMITS[..., 0], LIMITS[..., 1], (20000, *LIMITS.shape[:2]))
    feet = LEGS.feet(angles)
    # A foot swung in behind the hip's axis is reached from the other side; the gait never goes there.
    away = feet - LEGS.hip
    outside = np.cos(np.arctan2(away[..., 1], away[..., 0]) - LEGS.zero[:, 0] - angles[..., 0]) > 0
    again = LEGS.angles(feet)
    assert outside.mean() > 0.8
    assert (np.abs(LEGS.feet(again) - feet)[outside] < 1e-9).all()
    knee_up = np.sin(angles[..., 2] + LEGS.zero[:, 2] - LEGS.zero[:, 1]) < -1e-3
    assert (outside & knee_up).mean() > 0.7
    assert (np.abs(again - angles)[outside & knee_up] < 1e-6).all()


def test_out_of_reach_is_nan() -> None:
    feet = LEGS.feet(np.zeros((6, 3)))
    feet[2, 2] -= 0.3
    angles = LEGS.angles(feet)
    assert np.isnan(angles[2, 1:]).all()
    assert np.isfinite(np.delete(angles, 2, 0)).all()


def test_pose_forward_and_back() -> None:
    level = np.array([[0.2, 0.1, 0], [0, 0.2, 0], [-0.2, 0.1, 0], [0.2, -0.1, 0], [0, -0.2, 0], [-0.2, -0.1, 0.0]])
    for pose in np.array([[0.09, 0.0, 0.0], [0.07, 0.12, -0.05], [0.12, -0.15, 0.15]]):
        seen = into_body(level, pose)
        assert from_body(seen, pose) == pytest.approx(level)
        assert pose_over(seen) == pytest.approx(pose)


def test_signs_of_roll_and_pitch() -> None:
    """Roll about x lifts the left side, pitch about y lowers the front: the usual right-handed axes."""
    front, left = np.array([[0.2, 0.0, 0.0]]), np.array([[0.0, 0.2, 0.0]])
    assert into_body(left, np.array([0.1, 0.1, 0.0]))[0, 2] < -0.1
    assert into_body(front, np.array([0.1, 0.0, 0.1]))[0, 2] > -0.1


def test_center_of_mass() -> None:
    mass = Mass(ROBOT.urdf)
    pose = dict.fromkeys(ROBOT.joints, 0.0) | FILE.pose_list.stand[-1].joints
    folded = mass.center(pose | FILE.limb_pose["carry"])
    ahead = mass.center(pose | FILE.limb_pose["reach_forward"])
    assert abs(folded[0]) < 0.03
    assert abs(folded[1]) < 0.003
    assert ahead[0] > folded[0] + 0.01
    aside = mass.center(pose | FILE.limb_pose["reach_forward"] | {"limb_yaw": 1.5})
    assert aside[1] > 0.01
    assert Mass("").center({}) == pytest.approx([0, 0, 0])


def test_the_limb_is_folded_with_a_level_camera_wherever_nobody_says_otherwise() -> None:
    folded = FILE.limb_pose["carry"]
    looks = sum(folded[name] for name in ("limb_shoulder", "limb_elbow", "limb_wrist"))
    assert looks == pytest.approx(-math.pi / 2, abs=0.01)  # 0 is straight up, and a quarter turn back is ahead
    for steps in (FILE.pose_list.lie_down, FILE.pose_list.rest_limb):
        ends = {name: angle for step in steps for name, angle in step.joints.items() if name.startswith("limb_")}
        assert ends | {"limb_roll": 0.0} == folded
