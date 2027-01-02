"""How far the arm of the ROSpider is from the rest of it, by MuJoCo and the drawing: a second opinion for the guard."""

from collections.abc import Mapping
from typing import Any

import numpy as np

from hexodus_robot import robotfile
from hexodus_robot.sim.engine import mujoco

ARM = ("limb", "gripper", "camera")
FAR = 1.0  # meters


class Drawn:
    def __init__(self) -> None:
        options = '<mujoco><compiler fusestatic="false" discardvisual="true"/></mujoco></robot>'  # every part by itself
        self._model = mujoco.MjModel.from_xml_string(robotfile.urdf_text("rospider").replace("</robot>", options))
        self._data = mujoco.MjData(self._model)
        self.links = [self._model.body(n).name for n in range(self._model.nbody)]
        links = [self._model.body(self._model.geom_bodyid[n]).name for n in range(self._model.ngeom)]
        self._arm = [n for n, link in enumerate(links) if link.startswith(ARM)]
        self._rest: dict[str, list[int]] = {}
        for n, link in enumerate(links):
            if n not in self._arm:
                part = {"base_link": "body", "lidar_link": "scan"}.get(link) or link[:2]
                self._rest.setdefault(part, []).append(n)

    def pose(self, angles: Mapping[str, float]) -> None:
        self._data.qpos[:] = 0
        for name, angle in angles.items():
            self._data.qpos[self._model.joint(name).qposadr[0]] = angle
        for follower, leader, (offset, factor) in zip(
            self._model.eq_obj1id, self._model.eq_obj2id, self._model.eq_data[:, :2], strict=True
        ):  # joints that the gears move along with another one
            at = self._model.jnt_qposadr
            self._data.qpos[at[follower]] = offset + factor * self._data.qpos[at[leader]]
        mujoco.mj_kinematics(self._model, self._data)

    def outward(self, link: str, points: Any) -> Any:
        """Points of a link, in the axes of the body."""
        body = self._data.body(link)
        return points @ body.xmat.reshape(3, 3).T + body.xpos

    def boxes(self, link: str) -> list[tuple[Any, Any, Any]]:
        """Middle, axes and half sides of every solid on this link or on what is fixed to it; of a round one, of the box
        round it, which is what the guard has."""
        model, data, found = self._model, self._data, list[tuple[Any, Any, Any]]()
        for n, body in enumerate(model.geom_bodyid):
            if model.body_weldid[body] == model.body_weldid[model.body(link).id]:
                a, b, c = model.geom_size[n]
                half = np.array([a, b, c] if c else [a, a, b or a])
                found.append((data.geom_xpos[n], data.geom_xmat[n].reshape(3, 3), half))
        return found

    def apart(self, angles: Mapping[str, float]) -> dict[str, float]:
        """Meters to each leg, the body and the lidar, less than 0 inside. A joint that is not named is at 0.

        The first link of the arm turns on the body: how near they are does not count."""
        self.pose(angles)
        model = self._model
        turntable = model.body("limb_yaw_link").id
        return {
            part: min(
                mujoco.mj_geomDistance(model, self._data, a, b, FAR, None)
                for a in self._arm
                for b in shapes
                if model.geom_bodyid[a] != turntable or model.body_weldid[model.geom_bodyid[b]]
            )
            for part, shapes in self._rest.items()
        }
