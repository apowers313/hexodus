"""GET robot: everything a page or program must know about this robot, so that neither knows a model by name."""

import os
import socket

from rospider_os import __version__, settings
from rospider_os.messages.http import BatteryLimits, GaitInfo, JointInfo, LegInfo, RobotInfo, SensorInfo
from rospider_os.robotfile import RobotFile
from rospider_os.settings import Joined
from rospider_os.web import INTERFACE

OWN_BUILD = "ROSPIDER_OWN_BUILD"  # set by whoever puts changed files over those of the release (section 18)


def own_build() -> bool:
    return bool(os.environ.get(OWN_BUILD))


def robot_name() -> str:
    """The name of the computer is the robot's name (section 13.3)."""
    return socket.gethostname().partition(".")[0][:40] or "robot"


def robot_info(joined: Joined, robot: RobotFile) -> RobotInfo:
    supply, body = robot.power[joined.owner.power], robot.body
    battery = None
    if supply.refuse_walk is not None and supply.lie_down is not None and supply.unlock is not None:
        battery = BatteryLimits(
            warning=joined.owner.battery_warning if supply.charge else None,
            refuse_walk=supply.refuse_walk,
            lie_down=supply.lie_down,
            unlock=supply.unlock,
        )
    pose, gaits = body.pose, settings.description(joined).gaits
    return RobotInfo(
        name=robot_name(),
        title=robot.title,
        release=__version__,
        own_build=True if own_build() else None,
        interface=INTERFACE,
        board=settings.load_board(joined.owner.board).title,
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
