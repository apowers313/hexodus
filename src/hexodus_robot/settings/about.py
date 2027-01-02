"""Everything a page or program must know about this robot, so that none knows a model by name: about.json."""

import socket

from hexodus_robot import __version__
from hexodus_robot.messages.about import About
from hexodus_robot.messages.http import INTERFACE, BatteryLimits, GaitInfo, JointInfo, LegInfo, RobotInfo, SensorInfo
from hexodus_robot.robotfile import RobotDescription, RobotFile
from hexodus_robot.settings.model import Joined


def robot_name() -> str:
    """The name of the computer is the robot's name (section 13.3)."""
    return socket.gethostname().partition(".")[0][:40] or "robot"


def about(joined: Joined, robot: RobotFile, described: RobotDescription, board: str) -> About:
    sockets = {sensor.name: sensor.socket for sensor in robot.sensor}
    return About(robot=_robot(joined, robot, described, board), urdf=described.urdf, sockets=sockets)


def _robot(joined: Joined, robot: RobotFile, described: RobotDescription, board: str) -> RobotInfo:
    supply, body = robot.power[joined.owner.power], robot.body
    battery = None
    if supply.refuse_walk is not None and supply.lie_down is not None and supply.unlock is not None:
        battery = BatteryLimits(
            warning=joined.owner.battery_warning if supply.charge else None,
            refuse_walk=supply.refuse_walk,
            lie_down=supply.lie_down,
            unlock=supply.unlock,
        )
    pose, gaits = body.pose, described.gaits
    return RobotInfo(
        name=robot_name(),
        title=robot.title,
        release=__version__,
        interface=INTERFACE,
        board=board,
        round_seconds=robot.round_seconds,
        max_speed=(joined.speed.x, joined.speed.y, joined.speed.turn) if joined.speed else None,
        gaits=[
            GaitInfo(name=g.name, title=g.title, text=g.text, max_speed=gaits[g.name])
            for g in robot.gait
            if g.name in gaits
        ],
        max_tilt=body.max_tilt,
        lie_down_after=joined.owner.lie_down_after,
        battery=battery,
        joints=[
            JointInfo(
                name=joint.name,
                title=joint.title,
                servo=joint.number,
                limits=joined.joint[joint.name].limits,
                speed=joint.speed,
                group=joint.group,
                direct=joint.direct,
                opening=(joint.gripper.closed, joint.gripper.open) if joint.gripper else None,
                temperature=(joint.temperature.warn, joint.temperature.lie_down) if joint.temperature else None,
                words=joint.words,
            )
            for joint in robot.joint
        ],
        legs=[LegInfo(name=leg.name, title=leg.title, joints=list(leg.joints), hip_at=leg.hip_at) for leg in robot.leg],
        actions=robot.actions(),
        pose_limits={"height": pose.height, "roll": pose.roll, "pitch": pose.pitch} if pose else {},
        poses=robot.limb_pose,
        pose_titles=robot.limb_pose_title,
        sensors=[
            SensorInfo(name=s.name, title=s.title, kinds=s.kinds, frame=s.frame, rate=s.rate, blind=s.blind or None)
            for s in robot.sensor
        ],
        outline=body.outline,
        texts=robot.texts,
        places=robot.places or None,
    )
