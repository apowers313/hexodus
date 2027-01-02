"""The wooden block of the simulated room, in the robot's hand."""

from typing import Any

import numpy as np

from hexodus_robot.sim.world import World


def hand_over(world: World) -> None:
    """A person holds the block between the fingers, clear of the links that move them, until `let_go`."""
    tip = world.data.body("gripper_tip")
    block = world.data.joint("block")
    block.qpos[:3] = tip.xpos + tip.xmat.reshape(3, 3) @ np.array([-0.001, 0, 0.033])
    block.qpos[3:7] = tip.xquat
    block.qvel[:] = 0
    world.data.body("block").xfrc_applied[:3] = -world.model.body("block").mass * world.model.opt.gravity


def let_go(world: World) -> None:
    world.data.body("block").xfrc_applied[:] = 0


def block_in_hand(world: World) -> Any:
    """Its middle from the point between the jaws, in the axes of the hand."""
    tip = world.data.body("gripper_tip")
    return (world.data.joint("block").qpos[:3] - tip.xpos) @ tip.xmat.reshape(3, 3)
