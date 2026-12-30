"""Ten seconds of joints and motion sensor and one picture on one time line, also from a laptop. It moves nothing."""

import numpy as np

from rospider_client import Floats, Robot

with Robot() as robot:
    joints: list[Floats] = []
    imu: list[Floats] = []
    for state in robot.states(rate=30):
        joints.append(np.column_stack((state.joints.taken, state.joints.measured)))
        imu.append(np.column_stack((state.imu.taken, state.imu.gyro)))
        if len(joints) == 300:
            break
    picture = robot.camera.frame("color")
    np.savez("run.npz", joints=np.array(joints), imu=np.vstack(imu), color=picture.color, color_taken=picture.taken)
