"""From our messages to those of ROS. Nothing here waits, sends or keeps a connection."""

import math
from array import array
from collections.abc import Callable, Sequence
from itertools import pairwise

import numpy as np
from builtin_interfaces.msg import Duration, Time
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from geometry_msgs.msg import PoseStamped, Quaternion, TransformStamped
from nav_msgs.msg import Odometry
from rospider_msgs.msg import ControlState
from sensor_msgs.msg import (
    BatteryState,
    CameraInfo,
    CompressedImage,
    Image,
    Imu,
    JointState,
    Joy,
    LaserScan,
    PointCloud2,
    PointField,
)

from rospider_client.model import NOT_FOR_PROGRAMS
from rospider_os import errors
from rospider_os.messages.guard import Pose, State
from rospider_os.messages.http import Meters
from rospider_os.messages.sensors import Lens, Part
from rospider_os.meters import flat

# How wrong the estimate of the walked distance may be, as a part of the distance. Walking slips. # not measured
SLIP = 0.1  # meters a meter, and radians a radian
DRIFT = 0.1  # radians of turning for each meter walked
# What a flat estimate says nothing about: height, roll and pitch of the body.
UNKNOWN_HEIGHT = 0.05  # meters
UNKNOWN_TILT = 0.2  # radians

SPIN = 2 * math.pi
FIELD_TYPES = {
    "f4": PointField.FLOAT32,
    "f8": PointField.FLOAT64,
    "u1": PointField.UINT8,
    "u2": PointField.UINT16,
    "u4": PointField.UINT32,
    "i1": PointField.INT8,
    "i2": PointField.INT16,
    "i4": PointField.INT32,
}


def ros_time(seconds: float) -> Time:
    whole = math.floor(seconds)
    return Time(sec=whole, nanosec=min(int((seconds - whole) * 1e9), 999_999_999))


def duration(length: float) -> Duration:
    time = ros_time(length)
    return Duration(sec=time.sec, nanosec=time.nanosec)


def seconds(time: Time | Duration) -> float:
    return time.sec + time.nanosec * 1e-9


def yaw_only(yaw: float) -> Quaternion:
    return Quaternion(z=math.sin(yaw / 2), w=math.cos(yaw / 2))


def roll_pitch(q: Quaternion) -> tuple[float, float] | None:
    """The tilt of an orientation; its turning is left out. None when it is not an orientation."""
    norm = math.sqrt(q.x**2 + q.y**2 + q.z**2 + q.w**2)
    if not 0.9 < norm < 1.1:  # also false for "not a number"
        return None
    x, y, z, w = q.x / norm, q.y / norm, q.z / norm, q.w / norm
    pitch = math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x))))
    return math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)), pitch


def body_pose(message: PoseStamped) -> Pose | None:
    """What cmd_pose asks for. A height that is 0, as when nobody filled it in, or not a number is left out: the body
    keeps the one it has. None when the message holds no orientation."""
    tilt, height = roll_pitch(message.pose.orientation), message.pose.position.z
    if tilt is None or math.isinf(height):
        return None
    return Pose(height=None if not height or math.isnan(height) else height, roll=tilt[0], pitch=tilt[1])


def commanded_pose(pose: Pose | None) -> PoseStamped:
    """The pose in force. The height is not a number while nobody has asked for one since arming."""
    message = PoseStamped()
    roll, pitch = (pose.roll or 0.0, pose.pitch or 0.0) if pose else (0.0, 0.0)
    (cr, sr), (cp, sp) = ((math.cos(a / 2), math.sin(a / 2)) for a in (roll, pitch))
    message.pose.orientation = Quaternion(x=sr * cp, y=cr * sp, z=-sr * sp, w=cr * cp)
    message.pose.position.z = math.nan if pose is None or pose.height is None else pose.height
    return message


def _nan(values: Sequence[float | None]) -> list[float]:
    return [math.nan if v is None else v for v in values]


class WallClock:
    """Turns times of the robot's never-jumping clock into those of this computer's calendar, which ROS uses.

    The robot sends its time with every message. The smallest difference seen is the one with the least delay.
    """

    DRIFT = 1e-4  # seconds a second: two clocks may run apart by this much
    STEADY = 0.001  # seconds

    def __init__(self) -> None:
        self._offset, self._at = math.inf, 0.0
        self._shift = math.inf  # robot's clock to calendar

    def heard(self, now: float, monotonic: float) -> None:
        self._offset = min(monotonic - now, self._offset + (monotonic - self._at) * self.DRIFT)
        self._at = monotonic

    def robot(self, monotonic: float) -> float:
        """The robot's time at a moment of this computer's own never-jumping clock."""
        return monotonic - self._offset

    def wall(self, robot_time: float, monotonic: float, wall: float) -> Time:
        """The date is looked at each time, because it may be set while we run. Small changes are not followed at once:
        what was taken at one moment shall carry one time, whichever topic it goes to.
        """
        shift = self._offset + (wall - monotonic)
        if not abs(shift - self._shift) < self.STEADY:
            self._shift = shift
        return ros_time(max(0.0, robot_time + self._shift))


# ---------------------------------------------------------------- state


def fresh_joints(names: Sequence[str], state: State, before: State | None) -> tuple[JointState, float] | None:
    """The joints read since the last state, and the time of the newest reading. None: no new reading."""
    old = before.taken if before else [None] * len(names)
    new = [
        (name, angle, taken)
        for name, angle, taken, last in zip(names, state.measured, state.taken, old, strict=True)
        if angle is not None and taken is not None and taken != last
    ]
    if not new:
        return None
    # The readings of one round lie at most one round apart, so one time stands for all of them.
    return JointState(name=[n for n, _, _ in new], position=[a for _, a, _ in new]), max(t for _, _, t in new)


def commanded_joints(names: Sequence[str], state: State) -> JointState:
    known = [(name, angle) for name, angle in zip(names, state.commanded, strict=True) if angle is not None]
    return JointState(name=[n for n, _ in known], position=[a for _, a in known])


def imu(sample: Sequence[float]) -> Imu:
    message = Imu()
    message.orientation_covariance[0] = -1.0  # there is no orientation
    turn, push = message.angular_velocity, message.linear_acceleration
    _, turn.x, turn.y, turn.z, push.x, push.y, push.z = sample
    return message


def tilt(state: State) -> Imu | None:
    """The newest sample with roll and pitch, as the guard works them out. The heading is not known."""
    if state.tilt is None or not state.imu:
        return None
    message = imu(state.imu[-1])
    (roll, pitch), turned = (angle / 2 for angle in state.tilt), message.orientation
    turned.x, turned.y = math.sin(roll) * math.cos(pitch), math.cos(roll) * math.sin(pitch)
    turned.z, turned.w = -math.sin(roll) * math.sin(pitch), math.cos(roll) * math.cos(pitch)
    spread = math.radians(2) ** 2  # not measured
    message.orientation_covariance = [spread, 0.0, 0.0, 0.0, spread, 0.0, 0.0, 0.0, 1e6]
    return message


def battery(state: State, is_battery: bool) -> BatteryState:
    nan, voltage, charge = math.nan, state.battery.voltage, state.battery.charge
    return BatteryState(
        voltage=nan if voltage is None else voltage,
        temperature=nan,
        current=nan,
        charge=nan,
        capacity=nan,
        design_capacity=nan,
        percentage=nan if charge is None else charge / 100,  # ROS counts 0 to 1
        present=is_battery and voltage is not None,
    )


class Walked:
    """Position on the floor since the bridge started: an estimate from what the walking program says it did."""

    def __init__(self) -> None:
        self.x = self.y = self.yaw = 0.0
        self._spread = self._turn_spread = 0.0  # standard deviations
        self._last: tuple[float, float, float, float] | None = None
        self._speed = (0.0, 0.0, 0.0)

    def restart(self) -> None:
        """The guard counts from zero after its restart. Here the robot stays where it was."""
        self._last = None

    def add(self, state: State) -> None:
        x, y, yaw = state.moved
        last, self._last = self._last, (x, y, yaw, state.now)
        if last is None:
            self._speed = (0.0, 0.0, 0.0)
            return
        dx, dy, turn, time = x - last[0], y - last[1], yaw - last[2], state.now - last[3]
        c, s = math.cos(last[2]), math.sin(last[2])
        ahead, left = c * dx + s * dy, c * dy - s * dx
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        self.x, self.y = self.x + c * ahead - s * left, self.y + s * ahead + c * left
        self.yaw = math.remainder(self.yaw + turn, SPIN)
        far = math.hypot(ahead, left)
        # An early mistake in direction moves everything after it sideways, hence the second part.
        self._spread += far * (SLIP + self._turn_spread)
        self._turn_spread = min(math.pi, self._turn_spread + abs(turn) * SLIP + far * DRIFT)
        if time > 0:
            self._speed = (ahead / time, left / time, turn / time)

    def odometry(self, frame: str, child: str) -> Odometry:
        message = Odometry(child_frame_id=child)
        message.header.frame_id = frame
        place, speed = message.pose.pose, message.twist.twist
        place.position.x, place.position.y = self.x, self.y
        place.orientation = yaw_only(self.yaw)
        speed.linear.x, speed.linear.y, speed.angular.z = self._speed
        ahead, left, turn = self._speed
        fast = math.hypot(ahead, left)
        flat = 0.001 + self._spread
        spreads = (flat, flat, UNKNOWN_HEIGHT, UNKNOWN_TILT, UNKNOWN_TILT, 0.001 + self._turn_spread)
        slips = (0.001 + SLIP * fast,) * 2 + (0.01, 0.1, 0.1, 0.001 + SLIP * abs(turn) + DRIFT * fast)
        for i in range(6):
            message.pose.covariance[7 * i] = spreads[i] ** 2
            message.twist.covariance[7 * i] = slips[i] ** 2
        return message


def as_transform(odometry: Odometry) -> TransformStamped:
    message = TransformStamped(header=odometry.header, child_frame_id=odometry.child_frame_id)
    place, move = odometry.pose.pose, message.transform
    move.translation.x, move.translation.y, move.rotation = place.position.x, place.position.y, place.orientation
    return message


def joy(state: State) -> Joy | None:
    pad = state.gamepad
    return Joy(axes=pad.axes, buttons=[int(b) for b in pad.buttons]) if pad else None


def control_state(state: State | None, client: int | None, wall: Callable[[float], Time]) -> ControlState:
    """Without a state, because the guard does not answer, nothing is known."""
    nothing = ControlState(
        status="not_known", force="not_known", posture="not_known", supply="not_known", lie_down_in=math.nan
    )
    if state is None:
        return nothing
    cannot = {action: code for action, code in state.cannot.items() if action not in NOT_FOR_PROGRAMS}
    message = ControlState(
        status=state.status,
        force=state.force,
        posture=state.posture,
        supply=state.supply,
        warnings=[w.code for w in state.warnings],
        warning_joints=[w.part or "" for w in state.warnings],
        cannot=list(cannot),
        cannot_why=list(cannot.values()),
        gripped=state.gripped,
        lie_down_in=math.nan if state.lie_down_in is None else state.lie_down_in,
    )
    if state.holder:
        message.in_control = state.holder.client == client
        message.holder_kind, message.holder_name = state.holder.kind, state.holder.name
    if end := state.last_end:
        message.last_end_reason, message.last_end_kind, message.last_end_name = end.reason, end.who.kind, end.who.name
    if stop := state.last_stop:
        message.last_stop, message.last_stop_reason = wall(stop.now), stop.reason
        message.last_stop_kind, message.last_stop_name = stop.by.kind, stop.by.name
        message.last_stop_joint = stop.part or ""
    return message


# ---------------------------------------------------------------- diagnostics

SEVERE = {  # those that the page shows in red
    "servo_hot", "battery_empty", "battery_flat", "board_silent", "settings_refused", "limits_disagree", "tilted",
    "motor_off", "part_missing",
}  # fmt: skip


def _status(name: str, level: bytes, text: str, values: dict[str, object] | None = None) -> DiagnosticStatus:
    pairs = [KeyValue(key=key, value=str(value)) for key, value in (values or {}).items()]
    return DiagnosticStatus(name=name, level=level, message=text, hardware_id="", values=pairs)


def diagnostics(
    state: State | None,
    names: Sequence[str],
    sensors: dict[str, str | None],
    notes: Sequence[str],
    meters: Meters | None = None,
) -> DiagnosticArray:
    """`sensors`: name -> code of what is wrong; empty: nothing is; None: not known.

    `notes`: what the bridge itself has to say. `meters`: how the computer is doing, under the names of GET meters.
    """
    ok, warn, error = DiagnosticStatus.OK, DiagnosticStatus.WARN, DiagnosticStatus.ERROR
    if state is None:
        found = [_status("guard", error, errors.ERRORS["guard_silent"].text)]
    else:
        level = error if any(w.code in SEVERE for w in state.warnings) else warn if state.warnings else ok
        texts = [
            f"{w.part}: {errors.WARNINGS.get(w.code, w.code)}" if w.part else errors.WARNINGS.get(w.code, w.code)
            for w in state.warnings
        ]
        lost = {f"lost.{name}": count for name, count in zip(names, state.lost or [], strict=False)}
        values = {"status": state.status} | dict(state.counters) | lost
        found = [
            _status("guard", level, " ".join(texts) or "No warnings.", values),
            _joint_status("temperature of the servos", "C", names, state.temperature),
            _joint_status("voltage at the servos", "V", names, state.voltage),
        ]
    for name, code in sensors.items():
        text = errors.ERRORS[code].text if code in errors.ERRORS else code or "No problem seen."
        text = "Not asked, because nobody listens." if code is None else text
        found.append(_status(f"sensor {name}", warn if code else ok, text))
    if meters:
        text = f"{meters.load:.0%} load"
        if meters.temperature is not None:
            text += f", {meters.temperature:.1f} C"
        text += ". The processor has been slowed down." if meters.slowed else "."
        found.append(_status("computer", warn if meters.slowed else ok, text, dict(flat(meters))))
    found.append(_status("bridge", warn if notes else ok, " ".join(notes) or "Nothing to report."))
    return DiagnosticArray(status=found)


def _joint_status(title: str, unit: str, names: Sequence[str], values: Sequence[float | None]) -> DiagnosticStatus:
    """Whether a value is too high is for the guard to say; here are the numbers."""
    known = {name: f"{value:.1f}" for name, value in zip(names, values, strict=True) if value is not None}
    text = f"{len(known)} of {len(names)} known, highest {max(map(float, known.values())):.1f} {unit}" if known else ""
    return _status(title, DiagnosticStatus.OK if known else DiagnosticStatus.STALE, text or "Not known.", dict(known))


# ---------------------------------------------------------------- sensors


def scan(part: Part, data: bytes, taken: float, rate: float) -> tuple[LaserScan, float]:
    """The scan, and the time of its first number. Angles always rise, which is what most programs expect."""
    count, step = part.count or 0, part.step or 0.0
    first, duration = part.first_angle or 0.0, part.seconds or 0.0
    values = np.frombuffer(data, dtype="<f4", count=2 * count).reshape(2, count)
    between = duration / (count - 1) if count > 1 else 0.0
    if step < 0:  # a head that turns clockwise: turned round, the newest ray comes first
        values, first, step = values[:, ::-1], first + step * (count - 1), -step
        taken, between = taken + duration, -between
    return LaserScan(
        angle_min=first,
        angle_max=first + step * max(0, count - 1),
        angle_increment=step,
        time_increment=between,
        scan_time=1 / rate,
        # The lidar program has already taken out what cannot be. A direction without a value is "not a number".
        range_min=0.0,
        range_max=math.inf,
        ranges=array("f", values[0].tobytes()),
        intensities=array("f", values[1].tobytes()),
    ), taken


# kind -> how ROS names a raw picture of it, and bytes for each point
ENCODINGS = {"color": ("rgb8", 3), "depth": ("16UC1", 2)}


def picture(part: Part, data: bytes) -> Image:
    encoding, size = ENCODINGS[part.kind]
    width, height = part.width or 0, part.height or 0
    return Image(height=height, width=width, encoding=encoding, step=width * size, data=array("B", data))


def compressed(data: bytes) -> CompressedImage:
    return CompressedImage(format="jpeg", data=array("B", data))


def camera_info(part: Part, lens: Lens) -> CameraInfo:
    d = list(lens.distortion)
    return CameraInfo(
        height=part.height or 0,
        width=part.width or 0,
        distortion_model="rational_polynomial" if len(d) > 5 else "plumb_bob",
        d=d or [0.0] * 5,
        k=[lens.fx, 0.0, lens.cx, 0.0, lens.fy, lens.cy, 0.0, 0.0, 1.0],
        r=[1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
        p=[lens.fx, 0.0, lens.cx, 0.0, 0.0, lens.fy, lens.cy, 0.0, 0.0, 0.0, 1.0, 0.0],
    )


def table(part: Part, data: bytes) -> PointCloud2:
    """Every column keeps its name. Programs look for x, y and z only where a table has them."""
    columns = part.columns or []
    sizes = [int(c.type[1]) * c.count for c in columns]
    starts = [sum(sizes[:i]) for i in range(len(sizes) + 1)]
    fields = [
        PointField(name=c.name, offset=start, datatype=FIELD_TYPES[c.type], count=c.count)
        for c, (start, _) in zip(columns, pairwise(starts), strict=True)
    ]
    rows = part.rows or 0
    return PointCloud2(
        height=1,
        width=rows,
        fields=fields,
        point_step=starts[-1],
        row_step=starts[-1] * rows,
        is_dense=False,
        data=array("B", data),
    )
