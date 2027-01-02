"""The robot as a body with weight in a small room: MuJoCo, drawn from robot.urdf."""

from collections.abc import Sequence
from math import atan, degrees, pi
from typing import Any

import numpy as np
from numpy.typing import NDArray

from hexodus_robot.motion.geometry import Legs
from hexodus_robot.robotfile import RobotFile, describe
from hexodus_robot.sim.body import GRAVITY, STEP, Body, Floats
from hexodus_robot.sim.engine import mujoco

ROOM, ROBOT, HULL = 0, 1, 2  # groups of shapes

# The servos of the body. Not measured; chosen so that a standing robot sags by a few counts.
STIFF = 40.0  # Nm/rad
DAMPING = 0.4  # Nm s/rad
ROTOR = 0.003  # kg m2, seen through the gears
GEARS = 0.15  # Nm of friction, also in a limp servo: a folded limb stays, a standing robot drops
JAMMED = 50.0  # Nm of friction in a blocked one. Damping would hurl the robot into the air when a moving joint jams
IN_THE_AIR = 0.35  # m above the floor: the middle of a lifted robot
HARD = (0.004, 1.0)  # contacts, as stiff as STEP allows; softer jaws would sink into what they hold

# A carpet, made to come as far as a ROSpider on 2026-12-31: with its feet lifted by 25 mm it came 73 to 75 % of the way
# ahead and turned 77 %, with 12 mm it came 44 to 52 % of the way aside, and a meter ahead turned it left by 12 to 15
# degrees. Why is not known. Here the robot slips back by HELD_BACK of its way while feet in the air brush the pile.
PILE = 0.013  # meters
HELD_BACK = 0.57
DRIFTS = 0.3  # radians to the left for each meter ahead. Without a carpet the simulated robot drifts right by 0.08
GLIDE_EVERY = 5  # STEPs
ON_THE_FLOOR = 0.002  # meters above the lowest foot

# The furniture: shape, half sizes, place, color. x is ahead of the robot, z up; the robot starts at the origin.
FURNITURE = (
    ("box", (0.02, 2.0, 0.5), (3.0, 0.5, 0.5), (0.85, 0.83, 0.78)),
    ("box", (0.02, 2.0, 0.5), (-2.0, 0.5, 0.5), (0.80, 0.84, 0.86)),
    ("box", (2.5, 0.02, 0.5), (0.5, 2.5, 0.5), (0.86, 0.80, 0.74)),
    ("box", (2.5, 0.02, 0.5), (0.5, -1.5, 0.5), (0.78, 0.82, 0.76)),
    ("box", (0.15, 0.20, 0.15), (1.6, 0.9, 0.15), (0.75, 0.30, 0.22)),
    ("cylinder", (0.10, 0.20), (1.9, -0.6, 0.20), (0.20, 0.42, 0.70)),
    ("box", (0.10, 0.10, 0.30), (0.2, 1.7, 0.30), (0.88, 0.70, 0.22)),
)
BLOCK = ((0.012, 0.012, 0.03), (0.42, 0.0, 0.03), (0.15, 0.60, 0.30))  # small enough for a gripper


class World(Body):
    def __init__(self, robot: RobotFile, urdf: str, zero: Sequence[float] | None = None, now: float = 0.0) -> None:
        super().__init__(robot, zero, now)
        self.model = _build(robot, urdf, self.servos.names)
        self.data = mujoco.MjData(self.model)
        model, joints = self.model, [self.model.joint(name) for name in self.servos.names]
        self._q = np.array([int(j.qposadr[0]) for j in joints])
        self._jnt = np.array([int(j.id) for j in joints])
        self._v = np.array([int(j.dofadr[0]) for j in joints])
        self._force = np.maximum(model.actuator_forcerange[:, 1], 1e-6)
        self._soft = model.dof_solimp[self._v, :2].copy()
        self._was_on = np.zeros(len(joints), dtype=bool)
        self._was_blocked = np.zeros(len(joints), dtype=bool)
        # Beyond the limits of the drawing only where the robot file knows an end: the arm would pass through the body.
        self._drawn = model.jnt_range[self._jnt].copy()
        self._were_ends = np.full_like(self.servos.ends, np.nan)
        self._was_level = self.tilt
        known = describe(robot, urdf)
        self._legs, self._steps, self._slip_turn = Legs(known) if known.legs else None, 0, 0.0
        self.servos.lag = max(self.servos.lag - DAMPING / STIFF, 0.0)  # the body adds this much
        self.lay()

    def lay(self) -> None:
        """Lays the robot on the floor: lowest point just above it."""
        self.data.qpos[self._q] = self.servos.angle
        for i in range(self.model.neq):  # joints that the gears move along with another one
            follower, leader = self.model.eq_obj1id[i], self.model.eq_obj2id[i]
            offset, factor = self.model.eq_data[i][:2]
            source = self.data.qpos[self.model.jnt_qposadr[leader]]
            self.data.qpos[self.model.jnt_qposadr[follower]] = offset + factor * source
        mujoco.mj_forward(self.model, self.data)
        floor = self.model.geom("floor").id
        ours = [g for g in range(self.model.ngeom) if self.model.geom_group[g] != ROOM]
        nearest = min(mujoco.mj_geomDistance(self.model, self.data, floor, g, 10.0, None) for g in ours)
        self.data.joint("root").qpos[2] += 0.001 - nearest
        mujoco.mj_forward(self.model, self.data)

    def _move(self) -> None:
        s, model, data = self.servos, self.model, self.data
        on = s.on
        if not np.array_equal(on, self._was_on):
            self._was_on = on
            model.actuator_gainprm[:, 0] = np.where(on, STIFF, 0.0)
            model.actuator_biasprm[:, 1] = np.where(on, -STIFF, 0.0)
            model.actuator_biasprm[:, 2] = np.where(on, -DAMPING, 0.0)
        if not np.array_equal(s.blocked, self._was_blocked):
            self._was_blocked = s.blocked.copy()
            model.dof_frictionloss[self._v] = np.where(s.blocked, JAMMED, GEARS)
            model.dof_solimp[self._v, :2] = np.where(s.blocked[:, None], 0.9999, self._soft)
        if not np.array_equal(s.ends, self._were_ends):
            self._were_ends = s.ends.copy()
            model.jnt_range[self._jnt] = np.where(np.isinf(s.ends), self._drawn, s.ends)
        if self.tilt != self._was_level:
            self._was_level = self.tilt
            model.opt.gravity[:] = -super().motion_sensor()[0]  # the ground tilts, seen from the ground
        root = data.joint("root")
        weight = float(model.body_subtreemass[1]) * GRAVITY if self.lifted else 0.0
        # Hands carry the weight and lead the body to a place in the air.
        data.body(model.jnt_bodyid[model.joint("root").id]).xfrc_applied[2] = weight * (
            1 + 10 * (IN_THE_AIR - float(root.qpos[2])) - 3 * float(root.qvel[2])
        )
        data.ctrl[:] = s.wanted
        mujoco.mj_step(model, data)
        self._steps += 1
        if self._steps % GLIDE_EVERY == 0:
            self._slip_turn = (
                self._slip(self._legs, GLIDE_EVERY * STEP) if self._legs and self.carpet and not self.lifted else 0.0
            )
        s.angle[:] = data.qpos[self._q]
        s.load[:] = np.abs(data.actuator_force) / self._force

    def _slip(self, legs: Legs, seconds: float) -> float:
        """The robot glides over the carpet, back from where its feet take it. Returns how fast it turns by that."""
        root = self.data.joint("root")
        turned: Floats = self.data.xmat[self.model.jnt_bodyid[root.id]].reshape(3, 3)
        heights = (legs.feet(self.data.qpos[self._q][legs.joints]) @ turned.T)[:, 2] + root.qpos[2]
        lifted = heights[heights > heights.min() + ON_THE_FLOOR]
        back = HELD_BACK * float((lifted < heights.min() + PILE).mean()) if len(lifted) else 0.0
        ahead = float(root.qvel[:3] @ turned[:, 0])
        turn = DRIFTS * ahead - back * float(root.qvel[5])
        root.qpos[:2] -= back * root.qvel[:2] * seconds
        w, x, y, z = root.qpos[3:7]
        half = turn * seconds / 2  # about the vertical, and small
        root.qpos[3:7] = w - half * z, x - half * y, y + half * x, z + half * w
        return turn

    def motion_sensor(self) -> tuple[Floats, Floats]:
        turning = self.data.sensor("turning").data.copy()
        turning[2] += self._slip_turn
        return self.data.sensor("acceleration").data.copy(), turning

    def place(self) -> tuple[Floats, float, float, float]:
        """The truth for tests: position in the room, then roll, pitch and heading."""
        w, x, y, z = self.data.joint("root").qpos[3:7]
        roll = np.arctan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
        pitch = np.arcsin(np.clip(2 * (w * y - z * x), -1, 1))
        heading = np.arctan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
        return self.data.joint("root").qpos[:3].copy(), float(roll), float(pitch), float(heading)

    def put_back(self) -> None:
        """Hands that carry the robot, which should lie, and the loose block to where they began."""
        for name in ("root", "block"):
            joint, height = self.data.joint(name), self.data.joint("root").qpos[2]
            joint.qpos[:], joint.qvel[:] = self.model.joint(name).qpos0, 0.0
            if name == "root":
                joint.qpos[2] = height  # the drawing begins inside the floor

    def touches(self) -> dict[str, float]:
        """What the robot touches besides the floor, and how hard, in N: "furniture at 1.6 0.9 + rf_upper_link"."""
        found: dict[str, float] = {}
        force, model = np.zeros(6), self.model
        for i, contact in enumerate(self.data.contact[: self.data.ncon]):
            names: list[str] = []
            for shape in contact.geom:
                name = str(model.body(model.geom_bodyid[shape]).name)
                x, y, _ = model.geom_pos[shape]
                names.append(name if name != "world" else f"furniture at {x:.1f} {y:.1f}")
            if model.geom("floor").id in contact.geom or all(n == "block" or n.startswith("furn") for n in names):
                continue
            mujoco.mj_contactForce(model, self.data, i, force)
            what = " + ".join(sorted(names))
            found[what] = found.get(what, 0.0) + float(np.linalg.norm(force[:3]))
        return found

    def distances(self, link: str, directions: Floats) -> Floats:
        """Meters to the next surface in directions given in the axes of `link`; -1: nothing. The hull and `link`
        itself are left out: what the hull hides stands in the robot file."""
        body = self.model.body(link).id
        turn = self.data.xmat[body].reshape(3, 3)
        rays = (directions @ turn.T).reshape(-1)
        seen = [group != HULL for group in range(mujoco.mjNGROUP)]
        found = np.empty(len(directions))
        shapes: NDArray[np.int32] = np.empty(len(directions), dtype=np.int32)
        mujoco.mj_multiRay(
            self.model, self.data, self.data.xpos[body], rays, seen, 1, body, shapes, found, None, len(directions), 30.0
        )
        return found


def _build(robot: RobotFile, urdf: str, joints: Sequence[str]) -> Any:
    spec = mujoco.MjSpec.from_string(urdf)
    spec.compiler.fusestatic = False  # sensors keep links of their own
    spec.compiler.discardvisual = False  # or the floor loses its tiles
    spec.option.timestep = STEP
    spec.option.gravity = [0, 0, -GRAVITY]
    spec.option.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST
    spec.option.cone = mujoco.mjtCone.mjCONE_ELLIPTIC
    spec.option.impratio = 10  # feet do not creep
    root = spec.worldbody.first_body()
    root.add_freejoint(name="root")
    hull = root.name
    for geom in spec.geoms:
        geom.group = HULL if geom.parent.name == hull else ROBOT
        geom.contype, geom.conaffinity = 1, 0  # meets the room, never itself
        geom.rgba = [0.25, 0.27, 0.30, 1]
        geom.friction = [1.0, 0.01, 0.001]
        geom.solref = HARD
    for name in joints:
        joint = spec.joint(name)
        joint.armature, joint.frictionloss = ROTOR, GEARS
        force = float(joint.actfrcrange[1]) or 1.5
        motor = spec.add_actuator(name=name, target=name, trntype=mujoco.mjtTrn.mjTRN_JOINT)
        motor.gaintype, motor.biastype = mujoco.mjtGain.mjGAIN_FIXED, mujoco.mjtBias.mjBIAS_AFFINE
        motor.gainprm[0] = 0.0  # every servo starts limp
        motor.forcelimited, motor.forcerange = True, [-force, force]
    for joint in spec.joints:
        if joint.name not in joints and joint.name != "root":
            joint.armature = 0.0005  # moved along by gears
            joint.damping[0] = 0.01

    center = root.add_site(name="center")
    for name, kind in (
        ("acceleration", mujoco.mjtSensor.mjSENS_ACCELEROMETER),
        ("turning", mujoco.mjtSensor.mjSENS_GYRO),
    ):
        spec.add_sensor(name=name, type=kind, objtype=mujoco.mjtObj.mjOBJ_SITE, objname=center.name)
    _furnish(spec)
    for sensor in robot.sensor:
        if "color" in sensor.kinds:
            # A link for pictures looks along z with y down; a camera of MuJoCo looks along -z with y up.
            spec.body(sensor.frame).add_camera(
                name=sensor.name, quat=[0, 1, 0, 0], fovy=degrees(2 * atan(HEIGHT / 2 / FOCAL))
            )
    return spec.compile()


# The camera of the simulator. The size and the focal length are those of the ROSpider's (measured, rounded).
WIDTH, HEIGHT, FOCAL = 640, 400, 422.0


def _furnish(spec: Any) -> None:
    spec.visual.global_.offwidth, spec.visual.global_.offheight = WIDTH, HEIGHT
    spec.visual.headlight.ambient = [0.35, 0.35, 0.35]
    spec.visual.headlight.diffuse = [0.35, 0.35, 0.35]
    spec.visual.map.znear, spec.visual.map.zfar = 0.005, 20.0
    spec.add_texture(
        name="tiles",
        type=mujoco.mjtTexture.mjTEXTURE_2D,
        builtin=mujoco.mjtBuiltin.mjBUILTIN_CHECKER,
        rgb1=[0.55, 0.50, 0.45],
        rgb2=[0.42, 0.38, 0.35],
        width=256,
        height=256,
    )
    tiles = spec.add_material(name="tiles", texrepeat=[2, 2], texuniform=True)
    textures = [""] * mujoco.mjtTextureRole.mjNTEXROLE
    textures[mujoco.mjtTextureRole.mjTEXROLE_RGB] = "tiles"
    tiles.textures = textures
    room = spec.worldbody
    room.add_light(pos=[0.5, 0.5, 3.0], dir=[0, 0, -1], diffuse=[0.6, 0.6, 0.6], castshadow=True)
    plane = mujoco.mjtGeom.mjGEOM_PLANE
    room.add_geom(name="floor", type=plane, size=[5, 5, 0.1], material="tiles", group=ROOM, friction=[1.0, 0.01, 0.001])
    shapes = {"box": mujoco.mjtGeom.mjGEOM_BOX, "cylinder": mujoco.mjtGeom.mjGEOM_CYLINDER}
    for shape, size, place, color in FURNITURE:
        full = [*size, *[0.0] * (3 - len(size))]
        room.add_geom(type=shapes[shape], size=full, pos=place, rgba=[*color, 1], group=ROOM)
    size, place, color = BLOCK
    block = room.add_body(name="block", pos=place, quat=[np.cos(pi / 8), 0, 0, np.sin(pi / 8)])
    block.add_freejoint(name="block")
    block.add_geom(
        type=shapes["box"], size=size, rgba=[*color, 1], mass=0.02, group=ROOM, friction=[1.0, 0.01, 0.001], solref=HARD
    )
