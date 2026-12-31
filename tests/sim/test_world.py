"""The body with weight: it stands, drops, tilts, grips, and is seen by lidar and camera."""

import threading
from math import hypot, pi

import numpy as np
import pytest
from numpy.typing import NDArray

from rospider_os import robotfile
from rospider_os.lidar.turns import Turns
from rospider_os.sim.body import Body
from rospider_os.sim.camera import nv12
from rospider_os.sim.eye import Eye
from rospider_os.sim.lidar import Lidar
from rospider_os.sim.world import BLOCK, World

ROBOT = robotfile.load_robot("rospider")
URDF = robotfile.urdf_text("rospider")


def _go(body: Body, pose: dict[str, float], seconds: float) -> None:
    s = body.servos
    for name, angle in pose.items():
        i = s.names.index(name)
        at_zero = s.counts(i) - (s.angle[i] / (s.angle_of(i, 1) - s.angle_of(i, 0)))
        s.move(body.now, i, round(at_zero + angle / (s.angle_of(i, 1) - s.angle_of(i, 0))), seconds)
    body.advance(body.now + seconds)


def _hold(world: World) -> None:
    s = world.servos
    _go(world, {name: float(s.angle[i]) for i, name in enumerate(s.names)}, 0.1)


def _stand(world: World) -> None:
    _hold(world)
    for step in ROBOT.pose_list.stand:
        _go(world, step.joints, step.seconds)
    world.advance(world.now + 0.3)


@pytest.fixture
def world() -> World:
    return World(ROBOT, URDF)


def test_it_lies_stands_up_and_drops(world: World) -> None:
    world.advance(1.0)
    place, roll, pitch, _ = world.place()
    assert place[2] == pytest.approx(0.017, abs=0.004)  # on its belly
    before = world.servos.angle.copy()
    _stand(world)
    place, roll, pitch, heading = world.place()
    assert place[2] == pytest.approx(0.094, abs=0.006)
    assert max(abs(roll), abs(pitch), abs(heading)) < 0.02
    assert hypot(place[0], place[1]) < 0.01
    legs = world.servos.load[:18]
    assert 0.1 < legs.max() < 0.6
    assert np.abs(before - world.servos.angle).max() > 0.5

    for i in range(len(world.servos)):
        world.servos.release(world.now, i)
    world.advance(world.now + 1.0)
    assert world.place()[0][2] < 0.06  # without force it does not stay up


def test_a_blocked_leg_stays_behind(world: World) -> None:
    _stand(world)
    i = world.servos.names.index("lf_hip")
    world.servos.blocked[i] = True
    before = world.servos.angle[i]
    _go(world, {"lf_hip": -0.3}, 0.5)
    world.advance(world.now + 0.3)
    assert abs(world.servos.angle[i] - before) < 0.02
    assert world.servos.load[i] > 0.9


def test_a_joint_of_a_raised_leg_ends_at_its_metal_or_at_a_cable(world: World) -> None:
    _stand(world)
    knee = world.servos.names.index("lf_lower")
    _go(world, {"lf_upper": 1.3}, 1.0)
    for target, end in ((2.05, 1.9), (0.0, 0.0), (1.2, 0.8), (1.2, 1.2)):
        world.servos.tie(knee, 0.8 if end == 0.8 else None)
        _go(world, {"lf_lower": target}, 1.0)
        world.advance(world.now + 0.5)
        assert world.servos.angle[knee] == pytest.approx(end, abs=0.03)
        assert (world.servos.load[knee] > 0.9) == (abs(target - end) > 0.1)


def test_a_joint_that_jams_in_mid_swing_stays_there_and_the_body_does_not_leap(world: World) -> None:
    _stand(world)
    hip = world.servos.names.index("rr_hip")
    _go(world, {"rr_hip": 0.4}, 0.4)
    _go(world, {"rr_hip": -0.2}, 0.2)  # on its way with the speed of a step
    world.servos.blocked[hip] = True
    before, height = float(world.servos.angle[hip]), float(world.place()[0][2])
    for _ in range(20):
        world.advance(world.now + 0.05)
        assert abs(world.place()[0][2] - height) < 0.01
    assert abs(float(world.servos.angle[hip]) - before) < 0.03


def test_the_robot_tells_what_it_touches_and_is_put_back(world: World) -> None:
    assert world.touches() == {}
    world.data.joint("root").qpos[:2] = 1.32, 0.9
    _stand(world)
    _go(world, {"lf_hip": -0.5, "rf_hip": 0.5}, 0.5)  # the front feet reach forward
    assert any(what.startswith("furniture at 1.6 0.9 + ") for what in world.touches()), world.touches()
    world.put_back()
    world.advance(world.now + 0.5)
    assert world.touches() == {} and hypot(*world.place()[0][:2]) < 0.02


def test_tilted_ground(world: World) -> None:
    _stand(world)
    world.tilt = (0.7, 0.0)
    world.advance(world.now + 0.5)
    acceleration, _ = world.motion_sensor()
    roll = np.arctan2(acceleration[1], acceleration[2])
    assert roll == pytest.approx(0.7, abs=0.15)


def test_the_gripper_holds_a_block() -> None:
    """The limb stands upright, a block is put between the jaws, they close, and the block stays."""
    world = World(ROBOT, URDF)
    up = dict.fromkeys(("limb_yaw", "limb_shoulder", "limb_elbow", "limb_wrist", "limb_roll"), 0.0)
    _hold(world)
    _go(world, up | {"gripper": 0.6}, 1.5)
    world.advance(world.now + 0.5)
    tip = world.model.body("gripper_tip").id
    world.data.joint("block").qpos[:7] = [*world.data.xpos[tip], 1, 0, 0, 0]
    world.data.joint("block").qvel[:] = 0
    world.data.joint("block").qpos[2] -= 0.01
    for angle in np.arange(0.5, -0.5, -0.1):
        _go(world, {"gripper": float(angle)}, 0.05)
    world.advance(world.now + 1.0)
    gripper = world.servos.names.index("gripper")
    assert world.servos.angle[gripper] > -0.2  # it does not close: something is there
    assert world.data.joint("block").qpos[2] > 0.3


def test_the_lidar_sees_the_room(world: World) -> None:
    lidar, turns = Lidar(world, ROBOT.sensor[0]), Turns(ROBOT.sensor[0].blind)
    scans = [scan for i in range(1, 101) for scan in turns.feed(lidar.run(i * 0.01), i * 0.01)]
    assert turns.bad == 0
    assert len(scans) >= 8
    scan = scans[4]
    assert 490 <= len(scan.distances) <= 512
    assert scan.seconds == pytest.approx(0.1, abs=0.01)
    at = {
        degrees: scan.distances[round((degrees * pi / 180 - scan.first_angle) / scan.step) % len(scan.distances)]
        for degrees in (0, 90, 180, 270)
    }
    # The lidar sits 9 cm ahead of the middle. The wall ahead is at 3 m, left at 2.5 m, right at 1.5 m.
    assert at[0] == pytest.approx(2.98 - 0.09, abs=0.02)
    assert at[90] == pytest.approx(2.48, abs=0.02)
    assert at[270] == pytest.approx(1.48, abs=0.02)
    assert np.isnan(at[180])


def test_the_camera_sees_the_block(world: World) -> None:
    # Folded, the camera looks level over the block. This pose looks 30 degrees down, at it.
    _go(world, robotfile.load_robot("rospider").limb_pose["look_down"], 2.0)
    eye = Eye(world, "camera", threading.Lock())
    try:
        taken, view = eye.look()
    finally:
        eye.close()
    assert taken > 0
    assert view.color.shape == (400, 640, 3)
    red, green, blue = view.color.astype(int).transpose(2, 0, 1)
    block: NDArray[np.bool_] = (green > red + 40) & (green > blue + 40)
    rows, columns = np.nonzero(block)
    assert 500 < block.sum() < 10000
    assert abs(columns.mean() - 320) < 10
    # Depth is along the axis of the camera.
    camera = world.data.camera("camera")
    toward = -camera.xmat.reshape(3, 3)[:, 2]
    expected = float((np.array(BLOCK[1]) - camera.xpos) @ toward)
    assert np.median(view.depth[block]) / 1000 == pytest.approx(expected, abs=0.03)

    data = nv12(view.color)
    assert len(data) == 384000
    y = np.frombuffer(data, np.uint8, 256000).reshape(400, 640)
    assert y[~block].mean() == pytest.approx((0.299 * red + 0.587 * green + 0.114 * blue)[~block].mean(), abs=1)
    cb, cr = np.frombuffer(data, np.uint8, offset=256000).reshape(200, 320, 2).transpose(2, 0, 1)
    middle = round(rows.mean() / 2), round(columns.mean() / 2)
    assert cb[middle] < 128 and cr[middle] < 100  # green


def test_another_robot() -> None:
    small = robotfile.load_robot("small")
    world = World(small, robotfile.urdf_text("small"))
    world.advance(0.5)
    s = world.servos
    _go(world, {name: float(s.angle[i]) for i, name in enumerate(s.names)}, 0.1)
    low = world.place()[0][2]
    for step in small.pose_list.stand:
        _go(world, step.joints, step.seconds)
    world.advance(world.now + 0.3)
    assert world.place()[0][2] > low + 0.01
