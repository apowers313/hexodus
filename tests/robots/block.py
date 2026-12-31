"""The wooden block of the simulated room, in the robot's hand."""

import numpy as np

from rospider_os.sim.world import World


def hand_over(world: World) -> None:
    """A person puts the block between the jaws of a hand that points up: it stands on the links of the gripper, over
    the plates of the fingers, which take its lower end."""
    tip = world.data.body("gripper_tip")
    block = world.data.joint("block")
    block.qpos[:3] = tip.xpos + tip.xmat.reshape(3, 3) @ np.array([-0.005, 0, 0.018])
    block.qpos[3:7] = tip.xquat
    block.qvel[:] = 0
