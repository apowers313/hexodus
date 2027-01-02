"""The bridge: one ROS node, one client of the guard, one reader for each sensor.

Two threads. The first runs asyncio: guard, sensors, and all decisions. The second runs the ROS executor; its callbacks
hand everything over to the first. Messages are published from the first, which rclpy allows.
"""

import asyncio
import inspect
import math
import signal
import socket
import sys
import threading
import time
from collections.abc import Callable, Coroutine
from typing import Any

import rclpy
from control_msgs.action import FollowJointTrajectory, ParallelGripperCommand
from diagnostic_msgs.msg import DiagnosticArray
from geometry_msgs.msg import PoseStamped, TwistStamped
from hexodus_msgs.action import Walk as WalkAction
from hexodus_msgs.msg import ControlState
from hexodus_msgs.srv import TakeControl
from nav_msgs.msg import Odometry
from pydantic import ValidationError
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.experimental import EventsExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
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
)
from std_srvs.srv import Trigger
from tf2_msgs.msg import TFMessage
from trajectory_msgs.msg import JointTrajectoryPoint

from hexodus.codes import ERRORS, EVENTS
from hexodus.errors import OutOfLimits, Refused
from hexodus.moving import SETTLE, Driver, Movement, Outcome, Tolerance, View, Walk, sentence
from hexodus.order import walk_end
from hexodus.path import WITHIN, JointPath, shortest
from hexodus.wire.connection import Connection
from hexodus.wire.messages import Refusal, explain
from hexodus.wire.messages.guard import (
    FRESH_SECONDS,
    Arm,
    Command,
    Event,
    GuardHello,
    Hello,
    LieDown,
    Release,
    Result,
    RoundOnly,
    Stand,
    State,
    Stop,
    Take,
)
from hexodus_bridge import convert
from hexodus_bridge.sensors import Stream, Topic, heard
from hexodus_robot import __version__, paths, settings
from hexodus_robot.messages.about import About
from hexodus_robot.meters import Reader as MeterReader

# A command with a time stamp older than FRESH_SECONDS is dropped. For cmd_vel it is less: until then there must be time
# left for some rounds, or it would be obeyed now and then.
VELOCITY_TOO_OLD = 0.3
SENDS = 1.0  # seconds since its last cmd_vel for which a program counts as one that sends
AHEAD = 0.05  # seconds a time stamp may lie in the future
FEEDBACK_EVERY = 0.1
SAY_AGAIN = 5.0  # seconds until the same hint is written again
LIMB, GRIPPER = "limb_controller", "gripper_controller"
CLOCKS = "Are the clocks of both computers set, and does the sender fill in the time?"
WORTH_A_LINE = {"stopped", "stop_cleared", "control_taken", "control_ended", "lying_down", "lay_down", "stood_up"}


class WrongRobot(Exception):
    """The guard is not the one these programs and settings belong to."""


class NotAPath(Exception):
    """A goal that cannot be played. Carries the error code of ROS."""

    def __init__(self, code: int, text: str) -> None:
        super().__init__(text)
        self.code = code


def reliable(depth: int, *, kept: bool = False) -> QoSProfile:
    durability = DurabilityPolicy.TRANSIENT_LOCAL if kept else DurabilityPolicy.VOLATILE
    return QoSProfile(depth=depth, reliability=ReliabilityPolicy.RELIABLE, durability=durability)


class Bridge:
    def __init__(self, model: str, about: About, loop: asyncio.AbstractEventLoop) -> None:
        self.node = Node("hexodus_bridge")
        self._loop = loop
        self.node.declare_parameter("gait", "")  # of cmd_vel; empty: the robot chooses
        self._prefix = str(self.node.declare_parameter("frame_prefix", "").value)
        self._model, self._robot, self._sockets = model, about.robot, about.sockets
        self._joint = {joint.name: joint for joint in about.robot.joints}
        self._gaits = {gait.name: gait.max_speed for gait in about.robot.gaits}
        self._names = list(self._joint)
        self._driver = Driver(self._names, self._hint)
        self._clock = convert.WallClock()
        self._walked = convert.Walked()
        self._meters = MeterReader(None)
        self._guard: Connection | None = None
        self._hints: dict[str, float] = {}
        self._senders: dict[bytes, float] = {}  # who sent cmd_vel, and when
        self._last: State | None = None
        self._next = loop.create_future()  # done at the next state
        self._shown: object = None
        self._playing: dict[bytes, Movement | Walk] = {}  # by goal, so that a late cancel does not end a newer goal
        self._due = {"control_state": 0.0, "battery": 0.0, "diagnostics": 0.0}
        self._imu_frame = "imu_link" if '"imu_link"' in about.urdf else "base_link"
        self._publishers_and_inputs()
        self._services_and_actions()
        self._streams = self._sensor_topics()

    # ------------------------------------------------------------ what there is

    def _publishers_and_inputs(self) -> None:
        make = self.node.create_publisher
        self._control_state = make(ControlState, "control_state", reliable(1, kept=True))
        self._joints = make(JointState, "joint_states", reliable(5))
        self._commanded = make(JointState, "commanded_joint_states", reliable(5))
        self._commanded_pose = make(PoseStamped, "commanded_pose", reliable(1, kept=True))
        self._imu = make(Imu, "imu/data_raw", reliable(10))
        self._tilt = make(Imu, "imu/data", reliable(5))
        self._battery_state = make(BatteryState, "battery_state", reliable(1, kept=True))
        self._odom = make(Odometry, "odom", reliable(5))
        self._tf = make(TFMessage, "/tf", reliable(100))
        self._joy = make(Joy, "joy", reliable(1))
        self._diagnostics = make(DiagnosticArray, "diagnostics", 10)

        # The events executor of rclpy before 10.0.12, which the dated packages of the release still have, hands over
        # both in one tuple (ros2/rclpy issue 1777). ros/README.md says when this may go.
        def velocity(*given: Any) -> None:
            message, info = given if len(given) == 2 else given[0]
            self._soon(self._on_velocity, message, bytes(info["publisher_gid"]["data"]))

        velocity.__signature__ = inspect.signature(lambda message, info: None)  # asks rclpy for both
        self.node.create_subscription(TwistStamped, "cmd_vel", velocity, reliable(1))
        self.node.create_subscription(PoseStamped, "cmd_pose", lambda m: self._soon(self._on_pose, m), reliable(1))

    def _services_and_actions(self) -> None:
        async def take(request: TakeControl.Request, answer: TakeControl.Response) -> TakeControl.Response:
            answer.ok, answer.reason, answer.holder = await self._in_loop(self._take(request.name))
            return answer

        self.node.create_service(TakeControl, "take_control", take)
        self._trigger("release_control", lambda lease, seen: Release(t="release", v=1, lease=lease), "Given back.")
        self._trigger("arm", lambda lease, seen: Arm(t="arm", v=1, lease=lease, seen=seen), "Motion is allowed.")
        self._trigger(
            "stand",
            lambda lease, seen: Stand(t="stand", v=1, lease=lease, seen=seen),
            "Accepted. The posture in control_state says when it stands.",
        )
        self._trigger(
            "lie_down",
            lambda lease, seen: LieDown(t="lie_down", v=1, lease=lease, seen=seen),
            "Accepted. Control ends when it has lain down.",
        )
        self._trigger("stop", None, "Stopping. The stop is latched until a person clears it.")

        joints = self._joint
        self._limb = [name for name, joint in joints.items() if joint.direct and not joint.opening]
        self._gripper = next((name for name, joint in joints.items() if joint.direct and joint.opening), None)
        if "walk" in self._robot.actions:
            self._action(WalkAction, "walk", self._walk)
        can_move = "joints" in self._robot.actions
        if can_move and self._limb:
            self._action(FollowJointTrajectory, f"{LIMB}/follow_joint_trajectory", self._follow)
        if can_move and self._gripper:
            self._action(ParallelGripperCommand, f"{GRIPPER}/gripper_cmd", self._grip)

    def _trigger(self, name: str, command: Callable[[str, int], Command] | None, done: str) -> None:
        async def serve(_: Trigger.Request, answer: Trigger.Response) -> Trigger.Response:
            refused = await self._in_loop(self._order(name, command))
            answer.success, answer.message = not refused, refused or done
            return answer

        self.node.create_service(Trigger, name, serve)

    def _action(self, kind: Any, name: str, play: Callable[[Any], Coroutine[Any, Any, tuple[Outcome, Any]]]) -> None:
        async def welcome(_: Any) -> GoalResponse:
            code = await self._in_loop(self._may_move(name))
            return GoalResponse.REJECT if code else GoalResponse.ACCEPT

        def cancel(goal: Any) -> CancelResponse:
            def end() -> None:
                if movement := self._playing.get(bytes(goal.goal_id.uuid)):
                    movement.end(Outcome("canceled", "The goal was canceled"))

            # One turn later: the goal may have been handed over just before this, and its movement begins in that turn.
            self._soon(self._loop.call_soon, end)
            return CancelResponse.ACCEPT

        async def execute(goal: Any) -> Any:
            outcome, result = await self._in_loop(play(goal))
            # Here, in the thread of `cancel`, ROS has always noted the cancellation before the goal ends.
            if not outcome.code:
                goal.succeed()
            elif outcome.code == "canceled":
                goal.canceled()
            else:
                goal.abort()
            return result

        ActionServer(self.node, kind, name, execute, goal_callback=welcome, cancel_callback=cancel)

    def _sensor_topics(self) -> list[Stream]:
        make, streams = self.node.create_publisher, list[Stream]()
        for sensor in self._robot.sensors:
            path, name = paths.sensor_socket(self._sockets[sensor.name]), sensor.name
            topics, jpeg = list[Topic](), list[Topic]()
            for kind in sensor.kinds:
                if kind == "scan":
                    topics.append(Topic(kind, "raw", make(LaserScan, name, reliable(5))))
                elif kind in convert.ENCODINGS:
                    base = f"{name}/{kind}"
                    raw = make(Image, f"{base}/image_raw", reliable(1))
                    info = make(CameraInfo, f"{base}/camera_info", reliable(1))
                    topics.append(Topic(kind, "raw", raw, info))
                    if kind == "color":
                        small = make(CompressedImage, f"{base}/image_raw/compressed", reliable(1))
                        jpeg.append(Topic(kind, "jpeg", small, info, raw))
                        topics[-1] = topics[-1]._replace(info_alone=False)  # jpeg is smaller
                elif kind not in ("gray", "sound"):  # neither has a topic; every other kind is a table
                    topics.append(Topic(kind, "table", make(PointCloud2, f"{name}/{kind}", reliable(1))))
            streams += [Stream(sensor, path, some, self._send, self._heard_time) for some in (topics, jpeg) if some]
        return streams

    # ------------------------------------------------------------ between the threads

    def _soon(self, function: Callable[..., Any], *arguments: Any) -> None:
        self._loop.call_soon_threadsafe(function, *arguments)

    def _in_loop(self, work: Coroutine[Any, Any, Any]) -> Any:
        """Runs `work` in the first thread. The result can be awaited in a callback of ROS."""
        assert self.node.executor
        promise = rclpy.task.Future(executor=self.node.executor)

        def finish(task: asyncio.Task[Any]) -> None:
            if task.cancelled():
                promise.set_exception(RuntimeError("The bridge ends"))
            elif error := task.exception():
                promise.set_exception(error)
            else:
                promise.set_result(task.result())

        self._loop.call_soon_threadsafe(lambda: self._loop.create_task(work).add_done_callback(finish))
        return promise

    # ------------------------------------------------------------ publishing

    def _wall(self, robot_time: float) -> Any:
        return self._clock.wall(robot_time, time.monotonic(), time.time())

    def _send(self, publisher: Any, message: Any, taken: float, frame: str) -> None:
        message.header.stamp = self._wall(taken)
        message.header.frame_id = self._prefix + frame if frame else ""
        publisher.publish(message)

    def _hint(self, text: str) -> None:
        """To the log, and for a few seconds to `diagnostics`."""
        now = time.monotonic()
        if now - self._hints.get(text, -math.inf) >= SAY_AGAIN:
            self._hints = {t: at for t, at in self._hints.items() if now - at < SAY_AGAIN}
            self._hints[text] = now
            self.node.get_logger().warning(text)

    def _due_now(self, what: str, every: float) -> bool:
        now = time.monotonic()
        if now < self._due[what]:
            return False
        self._due[what] = now + every
        return True

    def _show_control(self, state: State | None) -> None:
        # Numbers that change every round are no reason to send it again.
        shown = state and (
            state.status, state.force, state.posture, state.supply, state.holder, state.last_end, state.last_stop,
            [(w.code, w.part) for w in state.warnings], state.cannot, state.gripped,
        )  # fmt: skip
        if self._due_now("control_state", 0.5) or shown != self._shown:
            self._shown = shown
            message = convert.control_state(state, self._driver.client, self._wall)
            self._control_state.publish(self._stamped_now(message))

    def _stamped_now(self, message: Any) -> Any:
        message.header.stamp = convert.ros_time(time.time())
        return message

    def _publish_state(self, state: State, before: State | None) -> None:
        if fresh := convert.fresh_joints(self._names, state, before):
            self._send(self._joints, *fresh, "")
        self._send(self._commanded, convert.commanded_joints(self._names, state), state.now, "")
        pose = state.wish.pose if state.wish else None
        if before is None or pose != (before.wish.pose if before.wish else None):
            self._send(self._commanded_pose, convert.commanded_pose(pose), state.now, "")
        for sample in state.imu:
            self._send(self._imu, convert.imu(sample), sample[0], self._imu_frame)
        if tilt := convert.tilt(state):
            self._send(self._tilt, tilt, state.imu[-1][0], self._imu_frame)
        self._walked.add(state)
        odometry = self._walked.odometry(self._prefix + "odom", self._prefix + "base_link")
        odometry.header.stamp = self._wall(state.now)
        self._odom.publish(odometry)
        self._tf.publish(TFMessage(transforms=[convert.as_transform(odometry)]))
        pad = state.gamepad
        if pad and not (before and before.gamepad and before.gamepad.taken == pad.taken):
            self._send(self._joy, convert.joy(state), pad.taken, "")
        if self._due_now("battery", 1.0):
            at = state.now if state.battery.taken is None else state.battery.taken
            self._send(self._battery_state, convert.battery(state, self._robot.battery is not None), at, "")
        self._show_control(state)

    async def _diagnose(self) -> None:
        while True:
            now = time.monotonic()
            notes = [text for text, at in self._hints.items() if now - at < SAY_AGAIN]
            sensors = dict[str, str | None]()
            for stream in self._streams:  # a camera has two: what is wrong counts most, not known counts least
                both = sensors.get(stream.name), stream.problem
                sensors[stream.name] = max(both, key=lambda p: (bool(p), p is not None))
            # Measured only while somebody listens. This program sees neither the card nor the network of the computer.
            meters = await asyncio.to_thread(self._meters.read) if heard(self._diagnostics) else None
            message = convert.diagnostics(self._driver.state, self._names, sensors, notes, meters)
            self._diagnostics.publish(self._stamped_now(message))
            if self._driver.state is None:
                self._show_control(None)
            await asyncio.sleep(1.0)

    # ------------------------------------------------------------ the guard

    async def run(self) -> None:
        """Until it is canceled, or raises WrongRobot."""
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self._stay_connected())
            tasks.create_task(self._diagnose())
            for stream in self._streams:
                tasks.create_task(stream.run())

    async def _stay_connected(self) -> None:
        hello = Hello(t="hello", v=1, name=f"ROS on {socket.gethostname()}"[:40])
        while True:
            try:
                guard = await Connection.open(paths.guard_socket("ros"), hello)
                try:
                    self._welcome(guard.hello)
                    self._guard = guard
                    while True:
                        self._heard(guard, await guard.hear())
                finally:
                    self._guard = None
                    await guard.close()
            except Refusal as refusal:
                why, cause = refusal.text.rstrip("."), refusal.__cause__
                if isinstance(cause, OSError):
                    why = cause.strerror or "It sends nothing"
            if self._driver.client is not None:
                self.node.get_logger().error(ERRORS["guard_silent"].text)
            else:
                self._hint(
                    f"No connection to the safety program. {why or 'It closed the connection'}. Does it run, and is "
                    "this account in the groups hexodus-ros and hexodus-sensors? From a laptop, the account on the "
                    "robot counts."
                )
            self._driver.disconnected()
            self._last = None
            self._show_control(None)
            await asyncio.sleep(1.0)

    def _heard_time(self, now: float) -> None:
        self._clock.heard(now, time.monotonic())

    def _heard(self, guard: Connection, message: GuardHello | RoundOnly | State | Event | Result) -> None:
        self._heard_time(message.now)
        match message:
            case State():
                before, self._last = self._last, message
                self._next.set_result(None)
                self._next = self._loop.create_future()
                command = self._driver.step(message, guard.next_id())
                if command:
                    guard.offer(command)
                self._publish_state(message, before)
            case Event():
                if message.what in WORTH_A_LINE:
                    by = f" By {message.by.kind} {message.by.name}." if message.by else ""
                    why = f" {sentence(message.reason)}" if message.reason else ""
                    self.node.get_logger().info(f"{EVENTS[message.what]}{by}{why}")
            case Result() if not self._driver.answered(message) and message.error:
                self.node.get_logger().debug(f"Refused: {sentence(message.error)}")
            case _:
                pass

    def _welcome(self, hello: GuardHello) -> None:
        self._heard_time(hello.now)
        if hello.release != __version__:
            raise WrongRobot(
                f"The robot runs version {hello.release} and this bridge is version {__version__}. "
                "Both must be the same: start the bridge of that version."
            )
        if hello.robot != self._model or hello.joints != self._names:
            raise WrongRobot(f"The settings are those of {self._model}, but the robot is {hello.robot}.")
        self._driver.client = hello.client
        self._walked.restart()
        self.node.get_logger().info(f"Connected to {hello.robot}, version {hello.release}.")

    # ------------------------------------------------------------ services

    async def _ask(self, command: Command) -> Result:
        try:
            if self._guard is None:
                raise Refusal("guard_silent")
            return await self._guard.ask(command)
        except Refusal as refusal:
            return Result(t="result", now=0.0, ok=False, error=refusal.code)

    async def _next_state(self) -> None:
        """A program that has its answer shall find the robot in the state the answer speaks of."""
        await asyncio.wait([self._next], timeout=1.0)

    async def _take(self, name: str) -> tuple[bool, str, str]:
        state = self._driver.state
        if state is None:
            return False, sentence("guard_silent"), ""
        try:
            command = Take(t="take", v=1, seen=state.round, name=name or None)
        except ValidationError as error:
            return False, f"bad_message: {explain(error)}", ""
        result = await self._ask(command)
        if result.ok and result.lease:
            if result.lease != self._driver.lease:  # the same one: another ROS program had control for all of us
                self._driver.lost("no_lease")
                self._driver.lease = result.lease
            await self._next_state()
            return True, "", ""
        holder = f"{result.holder.kind} {result.holder.name}" if result.holder else ""
        return False, self._why(result), holder

    @staticmethod
    def _why(result: Result) -> str:
        text = sentence(result.error or "internal")
        if result.part:
            text += f" Part: {result.part}."
        if result.reason:
            text += f" Reason: {sentence(result.reason)}"
        return text

    async def _order(self, name: str, command: Callable[[str, int], Command] | None) -> str:
        """Empty when the guard has accepted it, else why not."""
        driver = self._driver
        if command is None:
            message: Command = Stop(t="stop", v=1, reason="asked")
        elif driver.state is None:
            return sentence("guard_silent")
        elif driver.lease is None:
            return sentence("no_lease")
        else:
            message = command(driver.lease, driver.state.round)
        driver.standing_up = name == "stand"  # until the answer no wish may be sent: it would end the standing up
        try:
            result = await self._ask(message)
            if result.ok and name == "release_control":
                driver.lost("released")
            if result.ok:
                await self._next_state()
        finally:
            driver.standing_up = False
        return "" if result.ok else self._why(result)

    # ------------------------------------------------------------ topics that move

    def _age(self, topic: str, message: Any, limit: float) -> float | None:
        """Seconds since it was sent; None, with a hint, when it does not count."""
        age = time.time() - convert.seconds(message.header.stamp)
        if self._driver.lease is None:
            self._hint(f"{topic} does nothing: {sentence('no_lease')}")
        elif not -AHEAD <= age <= limit:
            when = f"{age:.2f} s old, more than {limit:g} s" if age > 0 else f"{-age:.1f} s in the future"
            self._hint(f"{topic} was dropped, because its time stamp is {when}. {CLOCKS}")
        else:
            return max(0.0, age)
        return None

    def _on_velocity(self, message: TwistStamped, sender: bytes) -> None:
        age = self._age("cmd_vel", message, VELOCITY_TOO_OLD)
        if age is None:
            return
        # Those that ROS knows are no measure: it takes a killed program for alive for up to 20 s.
        now = time.monotonic()
        self._senders = {who: at for who, at in self._senders.items() if now - at < SENDS} | {sender: now}
        if len(self._senders) > 1:
            self._hint(f"cmd_vel does nothing, because {len(self._senders)} programs send it. End all but one of them.")
            self._driver.halt()
            return
        twist = message.twist
        velocity = (twist.linear.x, twist.linear.y, twist.angular.z)
        if not all(map(math.isfinite, velocity)):
            self._hint("cmd_vel was dropped, because it holds a value that is not a number.")
            return
        try:
            gait = self._gait(str(self.node.get_parameter("gait").value))
        except ValueError as error:
            self._hint(f"cmd_vel was dropped. {error}")
            return
        self._driver.drive(velocity, self._clock.robot(now) - age, gait)

    def _gait(self, name: str) -> str | None:
        """Empty: the robot chooses. Raises ValueError for one that it has not."""
        if name and name not in self._gaits:
            has = f"It has {', '.join(self._gaits)}" if self._gaits else "It has none to choose from"
            raise ValueError(f'This robot has no gait "{name}". {has}')
        return name or None

    def _on_pose(self, message: PoseStamped) -> None:
        if self._age("cmd_pose", message, FRESH_SECONDS) is None:
            return
        pose = convert.body_pose(message)
        if pose is None:
            self._hint("cmd_pose was dropped, because its orientation or height is none.")
            return
        self._driver.pose(pose)

    # ------------------------------------------------------------ actions

    async def _may_move(self, action: str) -> str:
        code = self._driver.refusal("walk" if action == "walk" else "joints")
        if code:
            self.node.get_logger().warning(f"{action}: goal rejected. {sentence(code)}")
        return code

    async def _play(self, controller: str, goal: Any, movement: Movement | Walk) -> Outcome:
        if goal.is_cancel_requested:
            return Outcome("canceled", "The goal was canceled")
        key = bytes(goal.goal_id.uuid)
        self._playing[key] = movement
        if isinstance(movement, Walk):
            self._driver.walk(movement)
        else:
            self._driver.play(controller, movement)
        try:
            return await movement.done
        finally:
            del self._playing[key]

    async def _walk(self, goal: Any) -> tuple[Outcome, WalkAction.Result]:
        asked, twist, result = goal.request, goal.request.velocity, WalkAction.Result()
        velocity = (twist.linear.x, twist.linear.y, twist.angular.z)
        # ROS has no field that is not given: 0 says so.
        ends = {"meters": asked.meters or None, "radians": asked.radians or None, "steps": asked.steps or None}
        try:
            gait = self._gait(asked.gait)
            unit, amount = walk_end(velocity, ends, self._gaits[gait] if gait else self._robot.max_speed)
        except OutOfLimits as error:
            result.error_string = f"outside_limits: {error}"
            return Outcome("bad_goal"), result
        except ValueError as error:
            result.error_string = f"bad_message: {error}"
            return Outcome("bad_goal"), result
        last = -math.inf

        def tell(gone: float) -> None:
            nonlocal last
            if (now := time.monotonic()) - last >= FEEDBACK_EVERY:
                last = now
                goal.publish_feedback(WalkAction.Feedback(gone=gone))

        walk = Walk(velocity, unit, amount, self._loop.create_future(), tell, gait)
        outcome = await self._play("walk", goal, walk)
        result.error_string, result.gone, result.by = outcome.text, walk.gone, walk.by
        result.x, result.y, result.turn = walk.way
        return outcome, result

    async def _follow(self, goal: Any) -> tuple[Outcome, FollowJointTrajectory.Result]:
        result = FollowJointTrajectory.Result()
        codes = {"": result.SUCCESSFUL, "path_tolerance": result.PATH_TOLERANCE_VIOLATED}
        codes["goal_tolerance"] = result.GOAL_TOLERANCE_VIOLATED
        try:
            movement = self._limb_movement(goal)
        except NotAPath as error:
            result.error_code, result.error_string = error.code, str(error)
            return Outcome("bad_path"), result
        outcome = await self._play(LIMB, goal, movement)
        # ROS has no number for "stopped" or "somebody took control"; the text says it.
        result.error_code, result.error_string = codes.get(outcome.code, result.INVALID_GOAL), outcome.text
        return outcome, result

    def _limb_movement(self, goal: Any) -> Movement:
        asked, codes = goal.request, FollowJointTrajectory.Result
        trajectory = asked.trajectory
        names = list(trajectory.joint_names)
        if wrong := [n for n in names if n not in self._limb]:
            raise NotAPath(codes.INVALID_JOINTS, f"Not joints of the limb: {', '.join(wrong)}. It has {self._limb}")
        if not names or len(set(names)) < len(names):
            raise NotAPath(codes.INVALID_JOINTS, "The path names no joint, or one twice")
        if not trajectory.points or asked.multi_dof_trajectory.points:
            raise NotAPath(codes.INVALID_GOAL, "The path has no points, or some for joints this robot has not")
        if any(len(point.positions) != len(names) for point in trajectory.points):
            raise NotAPath(codes.INVALID_GOAL, "Every point of a path needs one position for each joint")
        points = [
            (convert.seconds(p.time_from_start), dict(zip(names, p.positions, strict=True))) for p in trajectory.points
        ]
        start = trajectory.header.stamp
        delay = convert.seconds(start) - time.time() if start.sec or start.nanosec else 0.0
        if delay < -FRESH_SECONDS:
            raise NotAPath(codes.OLD_HEADER_TIMESTAMP, f"The path should have begun {-delay:.1f} s ago. {CLOCKS}")
        path = self._path(points, names)
        return Movement(
            path,
            Tolerance(
                {t.name: t.position for t in asked.path_tolerance if t.position > 0 and t.name in names},
                {t.name: t.position if t.position > 0 else math.inf for t in asked.goal_tolerance if t.position},
                convert.seconds(asked.goal_time_tolerance) or SETTLE,
            ),
            self._loop.create_future(),
            max(0.0, delay),
            feedback=self._limb_feedback(goal, path, names),
        )

    def _path(self, points: list[tuple[float, dict[str, float]]], names: list[str]) -> JointPath:
        """Checked as a whole: limits of every joint, and its speed between the points."""
        invalid = FollowJointTrajectory.Result.INVALID_GOAL
        start = self._driver.commanded()
        if missing := [n for n in names if n not in start]:
            raise NotAPath(invalid, f"It is not known where these joints are: {', '.join(missing)}")
        try:
            return JointPath(points, start, self._joint)
        except OutOfLimits as error:
            raise NotAPath(invalid, f"outside_limits: {error}") from None
        except (Refused, ValueError) as error:
            raise NotAPath(invalid, str(error)) from None

    def _limb_feedback(self, goal: Any, path: JointPath, names: list[str]) -> Callable[[float, View], None]:
        last = -math.inf

        def tell(t: float, view: View) -> None:
            nonlocal last
            if t - last < FEEDBACK_EVERY:
                return
            last, desired = t, path.at(t)
            message = FollowJointTrajectory.Feedback(joint_names=names)
            message.header.stamp = self._wall(view.now)
            time_from_start = convert.duration(t)
            measured = [math.nan if view.measured[n] is None else view.measured[n] for n in names]
            wanted = [desired[n] for n in names]
            message.desired = JointTrajectoryPoint(positions=wanted, time_from_start=time_from_start)
            message.actual = JointTrajectoryPoint(positions=measured, time_from_start=time_from_start)
            message.error = JointTrajectoryPoint(
                positions=[w - m for w, m in zip(wanted, measured, strict=True)], time_from_start=time_from_start
            )
            goal.publish_feedback(message)

        return tell

    async def _grip(self, goal: Any) -> tuple[Outcome, ParallelGripperCommand.Result]:
        name, result = self._gripper, ParallelGripperCommand.Result()
        assert name
        joint, command = self._joint[name], goal.request.command
        assert joint.opening
        try:
            if len(command.position) != 1 or list(command.name) not in ([], [name]):
                raise NotAPath(0, f"The goal needs one position, that of {name}")
            target, start = command.position[0], self._driver.commanded()
            slowly = command.velocity and 0 < command.velocity[0] < joint.speed
            speed = command.velocity[0] if slowly else joint.speed
            needed = shortest({name: target}, start, self._joint) if name in start else 0.0
            # Long enough that another angle goes first: motion takes the same one again for no order
            path = self._path([(max(needed * joint.speed / speed, 2 * WITHIN), {name: target})], [name])
        except NotAPath as error:
            self.node.get_logger().warning(f"{GRIPPER}: {error}")
            return Outcome("bad_path"), result
        if command.effort:
            self._hint("gripper_cmd: the effort is ignored. This robot cannot limit the force of its gripper.")

        def where(view: View) -> JointState:
            angle = view.measured[name]
            message = JointState(name=[name], position=[math.nan if angle is None else angle])
            message.header.stamp = self._wall(view.now)
            return message

        last = -math.inf

        def tell(t: float, view: View) -> None:
            nonlocal last
            if t - last >= FEEDBACK_EVERY:
                last = t
                goal.publish_feedback(ParallelGripperCommand.Feedback(state=where(view)))

        closed, opened = joint.opening
        movement = Movement(
            path,
            Tolerance({}, {}, SETTLE),
            self._loop.create_future(),
            grips=(target - start[name]) * (closed - opened) >= 0,
            feedback=tell,
        )
        outcome = await self._play(GRIPPER, goal, movement)
        if outcome.code:
            self.node.get_logger().warning(f"{GRIPPER}: {outcome.text}")
        if self._driver.state:
            result.state = where(self._driver.view(self._driver.state))
        result.stalled, result.reached_goal = outcome.stalled, not outcome.code and not outcome.stalled
        return outcome, result


async def _serve(model: str, about: About) -> None:
    loop = asyncio.get_running_loop()
    bridge = Bridge(model, about, loop)
    executor = EventsExecutor()
    executor.add_node(bridge.node)
    thread = threading.Thread(target=executor.spin, name="ros")
    work = asyncio.create_task(bridge.run())
    for number in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(number, work.cancel)
    thread.start()
    try:
        await work
    finally:
        await asyncio.to_thread(executor.shutdown)
        await asyncio.to_thread(thread.join)
        for number in (signal.SIGINT, signal.SIGTERM):  # a second one, while the loop closes, would find it half gone
            loop.remove_signal_handler(number)
            signal.signal(number, signal.SIG_IGN)
        bridge.node.destroy_node()


def main() -> None:
    try:
        joined = settings.load_joined()
    except FileNotFoundError as error:
        sys.exit(f"hexodus_bridge: {error.filename} is not there. Does the robot's software run?")
    if not joined.owner.ros.enabled:
        print("hexodus_bridge: ROS is switched off in the settings (ros.enabled).")
        return
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    try:
        asyncio.run(_serve(joined.owner.robot, settings.load_about()))
    except* WrongRobot as group:
        sys.exit(f"hexodus_bridge: {group.exceptions[0]}")
    except* asyncio.CancelledError:
        pass  # told to end
    finally:
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
