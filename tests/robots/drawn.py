"""How far the arm of the ROSpider is from the rest of it, by MuJoCo and the drawing: a second opinion for the guard."""

from collections.abc import Mapping

from rospider_os import robotfile
from rospider_os.sim.engine import mujoco

ARM = ("limb", "gripper", "camera")
FAR = 1.0  # meters


class Drawn:
    def __init__(self) -> None:
        options = '<mujoco><compiler fusestatic="false" discardvisual="true"/></mujoco></robot>'  # every part by itself
        self._model = mujoco.MjModel.from_xml_string(robotfile.urdf_text("rospider").replace("</robot>", options))
        self._data = mujoco.MjData(self._model)
        links = [self._model.body(self._model.geom_bodyid[n]).name for n in range(self._model.ngeom)]
        self._arm = [n for n, link in enumerate(links) if link.startswith(ARM)]
        self._rest: dict[str, list[int]] = {}
        for n, link in enumerate(links):
            if n not in self._arm:
                part = {"base_link": "body", "lidar_link": "scan"}.get(link) or link[:2]
                self._rest.setdefault(part, []).append(n)

    def apart(self, angles: Mapping[str, float]) -> dict[str, float]:
        """Meters to each leg, the body and the lidar, less than 0 inside. A joint that is not named is at 0."""
        jaw = angles.get("gripper", 0.0)
        follow = {"gripper_left_jaw": jaw, "gripper_right_arm": jaw, "gripper_right_jaw": -jaw}
        self._data.qpos[:] = 0
        for name, angle in {**angles, **follow}.items():
            self._data.qpos[self._model.joint(name).qposadr[0]] = angle
        mujoco.mj_kinematics(self._model, self._data)
        return {
            part: min(
                mujoco.mj_geomDistance(self._model, self._data, a, b, FAR, None) for a in self._arm for b in shapes
            )
            for part, shapes in self._rest.items()
        }
