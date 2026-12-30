"""Read a sensor this package has no class for: here one named "gas" that sends 32-bit numbers."""

import numpy as np

from rospider_client import Robot

with Robot() as robot:
    print(dict(robot.description.sensors))
    print(np.frombuffer(robot.sensor("gas").read("gas").data, np.float32))
