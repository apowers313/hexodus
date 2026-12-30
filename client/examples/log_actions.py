"""Log what was seen and what was really accepted, for learning. Ten seconds, ten times a second."""

import numpy as np

from rospider_client import Floats, Robot

seen: list[Floats] = []
accepted: list[tuple[float, float]] = []

with Robot() as robot, robot.control("teach") as c:
    c.arm()
    c.stand()
    for state in robot.states(rate=10):
        speed = c.drive(forward=0.3)  # above the owner's limit: reduced, and the answer says to what
        seen.append(state.joints.measured)
        accepted.append((state.taken, speed.forward))
        if len(seen) == 100:
            break

np.savez("actions.npz", measured=np.array(seen), accepted=np.array(accepted))
