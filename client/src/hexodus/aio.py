"""The same robot for programs with an event loop: every call that waits is awaited.

    from hexodus.aio import Robot

    async with Robot() as robot, await robot.control("first walk") as c:
        await c.arm()
        await c.stand()
        await c.walk(forward=0.10, seconds=5)
        async for scan in robot.lidar.scans():
            ...

Names and arguments are those of `hexodus`. Everything belongs to the loop in which the block was entered. A loop that
something blocks for half a second stops the robot, as every silent program does.

A call that is canceled ends its movement first, for up to 2 s; control stays. `lie_down` and a pose are finished.
"""

# The waiting form in robot.py is a cover of this one.

import asyncio
import contextlib
import functools
import math
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Iterator, Mapping, Sequence
from types import TracebackType
from typing import Any, Self

from hexodus import model, sensors
from hexodus.errors import ConnectionLost, ControlLost, HeldByOther, OutOfLimits, Refused, RobotError
from hexodus.link import ANSWER, Lease, Link, find_way
from hexodus.model import Computer, Description, Event, Gait, Media, Moved, Replay, State, Velocity
from hexodus.moving import Driver, Movement, Outcome, Walk
from hexodus.order import Pose, Unit, seen_from, walk_end, walk_rate, way
from hexodus.own_body import OwnBody
from hexodus.path import WITHIN, JointPath, check_joints, shortest
from hexodus.sensors import Frame, Item, Kind, Scan
from hexodus.wire.messages.guard import Pose as BodyPose

__all__ = ["Camera", "Control", "Lidar", "Robot", "Sensor"]

STOP_ANSWER = 1.0  # seconds
OFF_ANSWER = 65.0  # the robot asks another of its programs, which answers after 60 s at the latest
SLOW_ANSWER = 10.0  # all joints are read first, or a movement settles
INTERRUPTED = 2.0  # seconds the robot gets to come to rest after a cancellation
CAMERA_ANSWER = 30.0  # it may rest, and the robot's storage may be slow
ASSISTANT_ASKS = 65.0  # the robot answers after 60 s at the latest

Wish = dict[str, object]


class Robot:
    """address and key: as for hexodus.Robot. It connects when its block is entered: async with Robot() as robot."""

    description: Description
    _direct = True
    _announced = False  # the guard sounds for a second before this client's first step

    def __init__(self, address: str | None = None, key: str | None = None) -> None:
        self._given = address, key
        self._connected: Link | None = None
        self._control: Control | None = None

    @property
    def _link(self) -> Link:
        if self._connected is None:
            raise ConnectionLost("This Robot is not connected. Use it as: async with Robot() as robot")
        return self._connected

    async def __aenter__(self) -> Self:
        address, key = self._given
        # Certificate and key are read from files, and about() may ask over HTTP
        self._connected = link = Link(await asyncio.to_thread(find_way, address, key, direct=self._direct))
        try:
            await link.open()
            self._about, urdf = await asyncio.to_thread(link.way.about)
            self.description = model.description(self._about, urdf, link.hello["joints"])
        except BaseException:
            await link.close()
            raise
        return self

    async def __aexit__(self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None) -> None:
        await self.close()

    async def close(self) -> None:
        """Gives control back, if there is any, and ends the connection."""
        try:
            if self._control:
                await self._control.release()
        finally:
            if self._connected:
                await self._connected.close()

    # ------------------------------------------------------------ reading

    async def state(self) -> State:
        """The newest. It has seen every command that was answered before this call."""
        link, answered = self._link, self._link.answered
        await asyncio.sleep(0)  # a loop that only asks for the state must not keep the next one from coming
        link.check()  # an old state would mislead
        await link.wait(lambda: link.state["now"] > answered)
        return model.state(link.state)

    def states(self, rate: float = 10) -> AsyncIterator[State]:
        """`rate` a second, up to 30. The newest wins: a slow loop skips some."""
        if not 0 < rate <= 30:
            raise ValueError("rate is a number of states a second, above 0 and up to 30")
        return self._states(model.Pace(rate, self._link.hello["round_seconds"]))

    async def _states(self, pace: model.Pace) -> AsyncGenerator[State]:
        link = self._link
        while True:
            try:
                link.check()
                await link.wait(lambda: pace.is_due(link.state))
            except ConnectionLost:
                if link.closed:
                    return
                raise
            state = link.state
            pace.taken(state)
            yield model.state(state)

    def events(self) -> AsyncIterator[Event]:
        """From now on; none is skipped."""
        return self._link.events()

    def now(self) -> float:
        """The robot's clock; on the robot equal to time.monotonic()."""
        return self._link.now()

    async def _http(self, method: str, path: str, body: object = None, seconds: float = 10.0) -> Any:
        # In a thread: also `way.web`, which reads the key
        return await asyncio.to_thread(lambda: self._link.way.web.http(method, path, body, seconds))

    async def meters(self) -> Mapping[str, Any]:
        """How computer, sensors and programs are doing, for finding a fault: `GET meters` in docs/reference/web.md."""
        return (await self._http("GET", "meters")).json()

    async def computer(self) -> Computer:
        """Temperature, load, memory, storage and Wi-Fi of the computer in the robot. Not for the assistant's key."""
        return model.computer((await self._http("GET", "computer")).json())

    async def display(self, text: str, seconds: float = 10) -> None:
        """Up to 18 plain characters on the small display. "" ends it. Not for the assistant's key."""
        await self._http("POST", "display", {"text": text, "seconds": seconds})

    async def shut_down(self) -> float:
        """Lays the robot down if its motors hold it, then shuts its computer down. Only somebody at the robot can turn
        it on again. Use the power switch only when the display says "Safe to switch off". Returns seconds: a robot that
        still answers after them did not shut down.

        Uses the control this Robot has, or takes it. Nothing is shut down when the robot does not get to lie: raises
        Stopped, after which a person looks first, HeldByOther, ControlLost or Refused."""
        control = self._control if self._link.lease else None
        state = await self.state()
        if state.force != "limp" and state.supply != "off":
            control = control or await self.control("Shut down")
            await control.lie_down()
        if control:  # of one that lay already
            await control.release()
        return (await self._http("POST", "update/power-off", seconds=OFF_ANSWER)).json()["within"]

    # ------------------------------------------------------------ sensors

    def sensor(self, name: str) -> "Sensor":
        return Sensor(self.blocking_sensor(name))

    @property
    def camera(self) -> "Camera":
        """The sensor named "camera"."""
        return Camera(sensors.Camera(self.blocking_sensor("camera")))

    @property
    def lidar(self) -> "Lidar":
        """The sensor named "scan"."""
        return Lidar(self.blocking_lidar())

    def blocking_sensor(self, name: str) -> sensors.Sensor:
        if name not in self.description.sensors:
            has = ", ".join(self.description.sensors) or "none"
            raise Refused(f"This robot has no sensor {name}. It has: {has}.", "not_supported")
        return sensors.Sensor(name, lambda: self._link.way.sensor(name), self.now)

    def blocking_lidar(self) -> sensors.Lidar:
        return sensors.Lidar(self.blocking_sensor("scan"), self._body, self._angles)

    @functools.cached_property
    def _body(self) -> OwnBody:
        legs = [leg["joints"] for leg in self._about["legs"]]
        return OwnBody(self._about["outline"], self.description.urdf, legs)

    def _angles(self) -> sensors.Joints:
        """A joint of which neither is known is left out."""
        state = self._link.state

        def known(first: str, second: str) -> dict[str, float]:
            both = zip(self.description.joints, state[first], state[second], strict=True)
            found = {name: other if angle is None else angle for name, angle, other in both}
            return {name: angle for name, angle in found.items() if angle is not None}

        return sensors.Joints(
            known("measured", "commanded"), known("commanded", "measured"), state["posture"] == "standing"
        )

    # ------------------------------------------------------------ pictures, videos and recordings on the robot

    async def media(self) -> Sequence[Media]:
        """Newest first. They are deleted on the page."""
        answer = await self._http("GET", "media", seconds=CAMERA_ANSWER)
        return [model.media(m) for m in answer.json()["files"]]

    async def take_picture(self) -> Media:
        """Keeps it on the robot. For one in your program: camera.frame()."""
        return model.media((await self._http("POST", "media/picture", seconds=CAMERA_ANSWER)).json())

    async def record_video(self, seconds: float | None = None) -> str:
        """Returns its name when it has begun. It goes on without this program, as that of hexodus.Robot does."""
        body = None if seconds is None else {"seconds": seconds}
        return str((await self._http("POST", "video", body, CAMERA_ANSWER)).json()["video"]["name"])

    async def end_video(self) -> None:
        """Ends it, whoever began it, and returns when its file is finished. Without a video nothing changes."""
        await self._http("POST", "video/end", seconds=CAMERA_ANSWER)

    async def record_everything(self, seconds: float | None = None) -> str:
        """Returns its name when it has begun. It goes on without this program, as that of hexodus.Robot does.
        Not for the assistant's key."""
        body = None if seconds is None else {"seconds": seconds}
        return str((await self._http("POST", "recording", body, CAMERA_ANSWER)).json()["recording"]["name"])

    async def end_recording(self) -> None:
        """Ends it, whoever began it, and returns when its file is finished. Without a recording nothing changes.
        Not for the assistant's key."""
        await self._http("POST", "recording/end", seconds=CAMERA_ANSWER)

    async def replay(self, *, paused: bool | None = None, at: float | None = None) -> Replay:
        """Only for a recording that is played in place of a robot, as that of hexodus.Robot."""
        wanted = {name: value for name, value in (("paused", paused), ("at", at)) if value is not None}
        answer = (await self._http("POST", "replay", wanted) if wanted else await self._http("GET", "replay")).json()
        return Replay(answer["at"], answer["length"], answer["paused"], answer["time"])

    async def download(self, name: str, path: str) -> None:
        """Copies a picture (JPEG), video (WebM) or recording (MCAP) to a file on this computer."""
        await asyncio.to_thread(lambda: self._link.way.web.download(f"media/{name}", path))

    # ------------------------------------------------------------ stopping and driving

    async def stop(self, reason: str = "") -> None:
        """Returns when the stop is latched, not when the robot is at rest. Needs no control.

        Raises ConnectionLost without an answer within 1 s: the robot may still be moving."""
        reason, loop = _one_line(reason), asyncio.get_running_loop()  # whatever it says, the robot stops
        until = loop.time() + STOP_ANSWER
        try:
            await self._link.request({"t": "stop", "reason": reason}, STOP_ANSWER)
        except ConnectionLost:
            rest = until - loop.time()
            if self._link.closed or rest <= 0:
                raise
            await asyncio.to_thread(self._link.way.stop, reason, rest)  # the connection was dead already: a new one

    async def control(self, name: str) -> "Control":
        """Takes control. `name` is what others see: the program, never a person.

        Raises HeldByOther, Stopped, or Refused with code "busy" while the robot settles or lies down.
        A Control this Robot gave before ends; the robot settles first."""
        if self._control:
            await self._control.release()
        try:
            await self._link.request({"t": "take", "name": name}, SLOW_ANSWER)
            return self._controlled()
        except HeldByOther as held:
            if held.holder == model.Party("program", name):
                held.args = (f"{held} It may be an earlier connection of this program.",)
            raise
        except BaseException:  # canceled: the answer may have come already
            self._link.give_back()
            raise

    async def give_back(self) -> None:
        self._link.give_back()

    def _controlled(self) -> "Control":
        lease = self._link.lease
        if lease is None:  # it ended while the answer was on its way
            raise ConnectionLost("Control ended at once", "no_lease")
        self._control = Control(self.description, self._link, lease, self._announced)
        return self._control


class AssistantRobot(Robot):
    """For the assistant's key, which cannot take control: the owner gives it on a page. Never around the web server."""

    _direct = False
    _announced = True

    async def ask(self, reason: str) -> "Control":
        """Asks on every open page, and waits up to a minute. The robot is armed then.

        Raises Refused, code not_allowed, when the owner says no, does not answer, or has no page open."""
        await self._link.request({"t": "ask", "reason": _one_line(reason)}, ASSISTANT_ASKS)
        await self._link.wait(lambda: self._link.lease, SLOW_ANSWER)
        return self._controlled()


class Control:
    """The right to drive. One movement at a time: a second call beside it raises RobotError, code "busy"."""

    def __init__(self, robot: Description, link: Link, lease: Lease, announced: bool = False) -> None:
        self._robot, self._link, self._lease, self._announced = robot, link, lease, announced
        self._moving = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None) -> None:
        await self.release()

    async def release(self) -> None:
        """The robot settles, and control is given back. Silent when control has ended already."""
        if self._lease.ended:
            return
        with contextlib.suppress(RobotError):  # whatever goes wrong here ends control as well
            # Without the lease itself: that control ends is no reason to stop waiting for the answer
            given_back = (await self._link.request({"t": "release", "lease": self._lease.name}, SLOW_ANSWER))["now"]
            self._link.end_lease({"error": "no_lease", "reason": "released", "message": "Control was given back."})
            await self._link.wait(lambda: self._at_rest(given_back), SLOW_ANSWER)

    async def arm(self) -> None:
        """Allows motion. Nothing moves yet."""
        await self._link.request({"t": "arm"}, SLOW_ANSWER, self._lease)

    # ------------------------------------------------------------ 1 wait

    async def stand(self) -> None:
        """Stands up, from wherever its limbs lie: it folds them first. Already standing: returns at once."""
        async with self._movement(lambda: self._wish({})):
            begun = (await self._link.request({"t": "stand"}, SLOW_ANSWER, self._lease))["now"]
            await self._link.wait(lambda: self._at_rest(begun), None, self._lease)
            if self._link.state["posture"] != "standing":
                raise Refused("The robot did not finish standing up. Lie down, then try again.", "wrong_posture")

    async def lie_down(self) -> None:
        """Lowers the body and lets the servos go. Control ends with it. Only stop() interrupts it."""

        async def down() -> None:
            begun = (await self._link.request({"t": "lie_down"}, SLOW_ANSWER, self._lease))["now"]
            try:
                await self._link.wait(lambda: self._down(begun), None, self._lease)
            except ControlLost as end:
                # The news comes before the state that shows it. An assistant's permission ends with lying down.
                if end.reason not in ("lay_down", "permission_ended"):
                    raise
                if not await self._link.wait(lambda: self._down(begun), ANSWER):
                    raise

        async with self._movement(lambda: lying_down):
            lying_down = asyncio.create_task(down())
            await asyncio.shield(lying_down)

    async def walk(
        self,
        forward: float = 0,
        left: float = 0,
        turn: float = 0,
        *,
        seconds: float | None = None,
        meters: float | None = None,
        radians: float | None = None,
        steps: int | None = None,
        gait: str | None = None,
    ) -> Moved:
        """Walks for that time, that far, by that angle or that many steps, then comes to rest. Give one of the four.

        A step: every leg has moved once. seconds=0: only comes to rest, and keeps control.
        gait: one of `description.gaits` by name; None: the robot chooses, as fits the speed. A gait that is slower than
        the speeds walks as fast as it can; `speed` of the answer says how fast.
        `held_up` of the answer: how often it braked on the way and began again, because the walking program was late. A
        walk of `seconds` comes out shorter for it.
        `by` of the answer says where `estimated` comes from: a walk of `meters` or `radians` is measured with the
        lidar where that can tell, else calculated from the legs, and then feet that slip are not noticed.
        A walk that ends early raises; `moved` of the error says how far it came."""
        speeds = (float(forward), float(left), float(turn))
        fastest = self._robot.max_speed or (0, 0, 0)
        if gait is not None:
            fastest = self._gait(gait).max_speed
        ends: dict[Unit, float | None] = {"meters": meters, "radians": radians, "steps": steps}
        if any(end is not None for end in ends.values()):
            if seconds is not None:
                raise ValueError("Say where the walk ends with one of seconds, meters, radians, steps, not with two")
            return await self._walk_until(speeds, *walk_end(speeds, ends, fastest), gait)
        if seconds is None:
            raise ValueError("Say where the walk ends: with seconds, meters, radians or steps")
        _check_time(seconds)
        if not all(map(math.isfinite, speeds)):
            raise ValueError(f"A speed is a number, not {', '.join(f'{part:g}' for part in speeds)}")
        async with self._movement(self._rest), self._telling() as before:
            held_up = self._held_up()
            walk = Walk(speeds, "seconds", seconds, _future(), gait=gait, announced=self._announced)
            if seconds > 0:
                await self._play(walk)
            await self._settle()
            estimated, speed = seen_from(before, self._link.state["moved"]), Velocity(*walk.speed or (0, 0, 0))
            return Moved(walk.commanded, estimated, speed, held_up=self._held_up() - held_up)

    def _gait(self, name: str) -> Gait:
        known = self._robot.gaits
        if name not in known:
            has = f"It has {', '.join(known)}." if known else "It has none to choose from."
            raise Refused(f'This robot has no gait "{name}". {has}', "not_supported")
        return known[name]

    async def _walk_until(self, speeds: Pose, unit: Unit, amount: float, gait: str | None) -> Moved:
        """The walking program ends it."""
        number = self._link.state.get("walked", {}).get("number", 0) + 1  # that of the walk before may still be told
        async with self._movement(self._rest), self._telling(number, unit, amount) as before:
            held_up = self._held_up()
            walk = Walk(speeds, unit, amount, _future(), gait=gait, number=number)
            outcome = await self._play(walk, "walk_ended")
            await self._settle()
            if outcome.code:
                raise RobotError("The walk ended before its goal.", outcome.code)
            estimated, speed = seen_from(before, self._link.state["moved"]), Velocity(*walk.speed or (0, 0, 0))
            commanded = estimated if unit == "steps" else way(speed, amount / walk_rate(speed, unit))
            return Moved(commanded, estimated, speed, walk.by, self._held_up() - held_up)

    def _held_up(self) -> int:
        """Since the safety program started. One from before this counter says nothing."""
        return self._link.state["counters"].get("held_up", 0)

    @contextlib.asynccontextmanager
    async def _telling(self, number: int = 0, unit: str = "", amount: float = 0) -> AsyncGenerator[Pose]:
        """An error says how far the walk came. Gives the place from which that counts."""
        before, held_up = self._link.state["moved"], self._held_up()
        try:
            yield before
        except RobotError as error:
            state = self._link.state
            error.moved = seen_from(before, state["moved"])
            walked = state.get("walked", {})
            if walked.get("number") == number and number:
                gone = f"{walked['gone']:.0f}" if unit == "steps" else f"{walked['gone']:.2f}"
                how = "measured with the lidar" if walked.get("by") == "lidar" else "by calculation"
                error.args = (f"{error} It came {gone} of {amount:g} {unit} far, {how}.",)
            if times := self._held_up() - held_up:
                error.args = (f"{error} How often it was held up, because the walking program was late: {times}.",)
            raise

    async def pose(self, height: float | None = None, roll: float = 0, pitch: float = 0) -> None:
        """Body height above the floor and tilt. Only stop() interrupts it."""
        parts = {"height": height, "roll": roll, "pitch": pitch}
        pose = {k: float(v) for k, v in parts.items() if v is not None}
        async with self._movement(lambda: self._settle(pose)):
            await self._settle(pose)

    async def move_joints(self, joints: Mapping[str, float], *, seconds: float) -> None:
        """All arrive together, after `seconds`, or later if a joint would be too fast."""
        _check_time(seconds)
        async with self._movement(self._rest):
            await self._move(joints, seconds)

    async def follow(self, path: Sequence[tuple[float, Mapping[str, float]]]) -> None:
        """Points of (seconds from the start, targets), straight lines between. Refused before it starts if too fast."""
        async with self._movement(self._rest):
            names = {name for _, targets in path for name in targets}
            await self._follow(lambda: JointPath(path, self._commanded(names), self._robot.joints))

    async def gripper(self, opening: float) -> bool:
        """0 closed, 1 open. True: it holds something."""
        found = [(name, joint.opening) for name, joint in self._robot.joints.items() if joint.opening]
        if not found:
            raise Refused("This robot has no gripper.", "not_supported")
        name, (closed, wide) = found[0]
        if not 0 <= opening <= 1:
            raise OutOfLimits(f"The gripper opens from 0, closed, to 1, open; not to {opening:g}.", name, (0.0, 1.0))
        async with self._movement(self._rest):
            # Long enough that another angle goes first: motion takes the same one again for no order
            await self._move({name: closed + opening * (wide - closed)}, 2 * WITHIN)
            return bool(self._link.state["gripped"])

    # ------------------------------------------------------------ 2 stream

    async def drive(
        self,
        forward: float = 0,
        left: float = 0,
        turn: float = 0,
        *,
        height: float | None = None,
        roll: float | None = None,
        pitch: float | None = None,
        joints: Mapping[str, float] | None = None,
        within: float = 0.1,
        gait: str | None = None,
    ) -> Velocity:
        """One wish for the whole robot, valid for half a second: call it 5 to 30 times a second.

        What is not named keeps its last target. When a thing slipped out of the gripper, the same angle again does not
        move it; another one does. `within`: seconds in which the joints get there. `gait`: as for walk().
        While a walk ends the arm is held still for a moment, and then catches up gently with what you asked meanwhile.
        Returns the speed the robot accepted."""
        wish: Wish = {"velocity": [float(forward), float(left), float(turn)], "within": within}
        if pose := {k: float(v) for k, v in (("height", height), ("roll", roll), ("pitch", pitch)) if v is not None}:
            wish["pose"] = pose
        if gait is not None:
            self._gait(gait)
            wish["gait"] = gait
        if joints:
            check_joints(joints, self._robot.joints)
            wish["joints"] = {name: float(target) for name, target in joints.items()}
        async with self._movement(None):
            return Velocity(*(await self._wish(wish)).get("velocity", wish["velocity"]))

    # ------------------------------------------------------------ how a movement is played

    @contextlib.asynccontextmanager
    async def _movement(self, canceled: Callable[[], Awaitable[object]] | None) -> AsyncGenerator[None]:
        """One at a time. After a cancellation `canceled` ends it, and only then the call is over; control stays."""
        if self._moving:
            raise Refused("Another call of this program is moving the robot.", "busy")
        self._moving = True
        try:
            yield
        except asyncio.CancelledError:
            if canceled:
                with contextlib.suppress(RobotError):
                    await canceled()
            raise
        finally:
            self._moving, self._link.driver = False, None

    async def _wish(self, wish: Wish) -> dict[str, Any]:
        return await self._link.request({"t": "wish", **wish}, ANSWER, self._lease)

    def _new_driver(self) -> Driver:
        """Each movement has its own, so that nothing of an earlier one goes on."""
        driver = Driver(self._robot.joints, lambda text: None, alone=True)
        driver.client, driver.lease = self._link.hello["client"], self._lease.name
        return driver

    async def _play(self, what: Walk | Movement, *expected: str) -> Outcome:
        """Until it is over, which is before the robot is at rest. expected: codes that do not raise."""
        driver = self._new_driver()
        if isinstance(what, Walk):
            driver.walk(what)
        else:
            driver.play("", what)
        self._link.driver = driver
        await self._link.wait(what.done.done, None, self._lease)
        outcome = what.done.result()
        if outcome.code and outcome.code not in expected:
            refusal = outcome.refusal.model_dump() if outcome.refusal else {"error": outcome.code}
            raise self._link.refusal(refusal)
        return outcome

    async def _settle(self, pose: Mapping[str, float] | None = None, limit: float | None = None) -> None:
        """Until the robot is at rest, in this pose."""
        self._link.driver = None  # what it still wants must not come after this wish
        begun = (await self._wish({"pose": pose} if pose else {}))["now"]
        self._link.driver = self._new_driver()
        if pose:
            self._link.driver.pose(BodyPose(**pose))
        await self._link.wait(lambda: self._at_rest(begun), limit, self._lease)

    async def _rest(self) -> None:
        await self._settle(limit=INTERRUPTED)

    def _at_rest(self, since: float) -> bool:
        state = self._link.state
        return state["now"] > since and not state.get("playing") and state["status"] not in ("moving", "settling")

    def _down(self, since: float) -> bool:
        state = self._link.state
        return self._at_rest(since) and state["status"] != "lying_down" and state["force"] == "limp"

    def _commanded(self, names: set[str]) -> dict[str, float]:
        """Where these joints are held now; for one that is not held, where it was measured."""
        order, state = self._link.hello["joints"], self._link.state
        found: dict[str, float] = {}
        for name in names & set(order):
            place = order.index(name)
            angle = state["commanded"][place]
            angle = state["measured"][place] if angle is None else angle
            if angle is None:
                raise Refused(f"Nobody knows where {name} is: it does not answer.", "joint_silent")
            found[name] = angle
        return found

    async def _move(self, targets: Mapping[str, float], seconds: float) -> None:
        joints = self._robot.joints
        check_joints(targets, joints)

        def path() -> JointPath:
            start = self._commanded(set(targets))
            return JointPath([(max(seconds, shortest(targets, start, joints), WITHIN), targets)], start, joints)

        await self._follow(path)

    async def _follow(self, path: Callable[[], JointPath]) -> None:
        """path: the one from where the joints are now. The one from where somebody had pushed them could lead through
        the robot, so it is made anew while the robot first folds its arm."""
        await self._play(Movement(path(), None, _future(), again=path))
        await self._settle()


def _future() -> asyncio.Future[Outcome]:
    return asyncio.get_running_loop().create_future()


def _check_time(seconds: float) -> None:
    if not 0 <= seconds < math.inf:
        raise ValueError(f"seconds is a time, 0 or more, not {seconds}")


def _one_line(reason: str) -> str:
    """As the robot takes a reason: printable, at most 200 characters."""
    return "".join(c if c.isprintable() else " " for c in reason)[:200]


# ------------------------------------------------------------ sensors: the waiting classes, each wait in a thread


async def _each[T](items: Iterator[T]) -> AsyncGenerator[T]:
    """Pictures are also unpacked there, and connections closed: both would hold up the loop."""
    waits = over = False

    def step() -> T | None:
        try:
            return next(items, None)
        finally:
            if over:
                close()

    close: Callable[[], None] = getattr(items, "close", lambda: None)
    try:
        while True:
            waits = True
            item = await asyncio.to_thread(step)
            waits = False
            if item is None:
                return
            yield item
    finally:
        over = True
        if not waits:  # else it was canceled: the thread ends its wait first, at most `timeout` later, and closes then
            await asyncio.to_thread(close)


class Sensor:
    """As hexodus.Sensor."""

    def __init__(self, sensor: sensors.Sensor) -> None:
        self.name, self._sensor = sensor.name, sensor

    async def read(self, kind: str, form: str = "raw", timeout: float = 2) -> Item:
        """The first item taken after this call."""
        return await asyncio.to_thread(self._sensor.read, kind, form, timeout)

    def stream(self, kind: str, form: str = "raw", timeout: float = 2) -> AsyncIterator[Item]:
        """One after the other; the newest wins."""
        return _each(self._sensor.stream(kind, form, timeout))


class Camera:
    """As hexodus.Camera."""

    def __init__(self, camera: sensors.Camera) -> None:
        self._camera = camera

    async def frame(self, *want: Kind, raw: bool = False, timeout: float = 10) -> Frame:
        """The first exposure after this call, with the kinds named; "color" when none is."""
        return await asyncio.to_thread(functools.partial(self._camera.frame, *want, raw=raw, timeout=timeout))

    def frames(self, *want: Kind, raw: bool = False, timeout: float = 10) -> AsyncIterator[Frame]:
        """One after the other; the newest wins. raw: color and depth without JPEG and PNG."""
        return _each(self._camera.frames(*want, raw=raw, timeout=timeout))


class Lidar:
    """As hexodus.Lidar."""

    def __init__(self, lidar: sensors.Lidar) -> None:
        self._lidar = lidar

    async def scan(self, timeout: float = 2) -> Scan:
        """The first scan begun after this call."""
        return await asyncio.to_thread(self._lidar.scan, timeout)

    def scans(self, timeout: float = 2) -> AsyncIterator[Scan]:
        """One after the other; the newest wins."""
        return _each(self._lidar.scans(timeout))
