"""Robot and Control: reading, stopping and driving (section 12.2)."""

import contextlib
import functools
import itertools
import math
import threading
import time
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from types import TracebackType
from typing import Any, Self

from hexodus import model
from hexodus.errors import ConnectionLost, ControlLost, HeldByOther, OutOfLimits, Refused, RobotError
from hexodus.link import Lease, Link, find_way
from hexodus.model import Computer, Description, Event, Gait, Media, Moved, State, Velocity
from hexodus.order import Unit, seen_from, walk_end, walk_rate, way
from hexodus.own_body import OwnBody
from hexodus.path import WITHIN, JointPath, check_joints, shortest
from hexodus.sensors import Camera, Lidar, Sensor

PERIOD = 0.05  # seconds between two wishes of a waiting call
ANSWER = 0.5  # seconds: a wish is not valid for longer
STOP_ANSWER = 1.0
SLOW_ANSWER = 10.0  # all joints are read first, or a movement settles
INTERRUPTED = 2.0  # seconds the robot gets to come to rest after Ctrl-C
ANNOUNCED = 2.0  # seconds: the sound before an assistant's step takes 1
CAMERA_ANSWER = 30.0  # it may rest, and the robot's storage may be slow
ASSISTANT_ASKS = 65.0  # the robot answers after 60 s at the latest

Pose = tuple[float, float, float]
Wish = dict[str, object]


class Robot:
    """address: the argument, else HEXODUS_ADDRESS. Without one: the robot of this computer, through its own sockets,
    with the web server running or not.
    key: the argument, else HEXODUS_KEY, else the file ~/.config/rospider/key. Needed with an address, and for what only
    the web server has: meters, computer, display, pictures and videos on the robot.
    Reading needs no control. Several threads may read at once."""

    description: Description
    _direct = True
    _announced = False  # the guard sounds for a second before this client's first step

    def __init__(self, address: str | None = None, key: str | None = None) -> None:
        self._link = Link(find_way(address, key, direct=self._direct))
        self._control: Control | None = None
        try:
            self._about, urdf = self._link.way.about()
            self.description = model.description(self._about, urdf, self._link.hello["joints"])
        except BaseException:
            self._link.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None) -> None:
        self.close()

    def close(self) -> None:
        """Gives control back, if there is any, and ends the connection."""
        try:
            if self._control:
                self._control.release()
        finally:
            self._link.close()

    # ------------------------------------------------------------ reading

    def state(self) -> State:
        """The newest. It has seen every command that was answered before this call."""
        link, answered = self._link, self._link.answered
        link.check()  # an old state would mislead
        link.wait(lambda: link.state["now"] > answered)
        return model.state(link.state)

    def states(self, rate: float = 10) -> Iterator[State]:
        """`rate` a second, up to 30. The newest wins: a slow loop skips some."""
        if not 0 < rate <= 30:
            raise ValueError("rate is a number of states a second, above 0 and up to 30")
        return self._states(model.Pace(rate, self._link.hello["round_seconds"]))

    def _states(self, pace: model.Pace) -> Iterator[State]:
        link = self._link
        while True:
            try:
                link.check()
                link.wait(lambda: pace.is_due(link.state))
            except ConnectionLost:
                if link.closed:
                    return
                raise
            state = link.state
            pace.taken(state)
            yield model.state(state)

    def events(self) -> Iterator[Event]:
        """From now on; none is skipped."""
        return self._link.events()

    def now(self) -> float:
        """The robot's clock; on the robot equal to time.monotonic()."""
        return self._link.now()

    def meters(self) -> Mapping[str, Any]:
        """How computer, sensors and programs are doing, for finding a fault: `GET meters` in docs/reference/web.md.
        What the robot cannot tell is absent. It is measured when asked, at most once a second."""
        return self._link.way.web.http("GET", "meters").json()

    def computer(self) -> Computer:
        """Temperature, load, memory, storage and Wi-Fi of the computer in the robot. Not for the assistant's key."""
        return model.computer(self._link.way.web.http("GET", "computer").json())

    def display(self, text: str, seconds: float = 10) -> None:
        """Up to 18 plain characters on the small display, in place of name and address, which then return. "" ends it.
        Needs no control. Not for the assistant's key."""
        self._link.way.web.http("POST", "display", {"text": text, "seconds": seconds})

    # ------------------------------------------------------------ sensors

    def sensor(self, name: str) -> Sensor:
        if name not in self.description.sensors:
            has = ", ".join(self.description.sensors) or "none"
            raise Refused(f"This robot has no sensor {name}. It has: {has}.", "not_supported")
        return Sensor(name, lambda: self._link.way.sensor(name), self.now)

    @property
    def camera(self) -> Camera:
        """The sensor named "camera"."""
        return Camera(self.sensor("camera"))

    @property
    def lidar(self) -> Lidar:
        """The sensor named "scan"."""
        return Lidar(self.sensor("scan"), self._body, self._angles)

    @functools.cached_property
    def _body(self) -> OwnBody:
        return OwnBody(self._about["outline"], self.description.urdf)

    def _angles(self) -> dict[str, float]:
        """Measured, or else as commanded. A joint of which neither is known is left out."""
        state = self._link.state
        both = zip(self.description.joints, state["measured"], state["commanded"], strict=True)
        found = {name: commanded if measured is None else measured for name, measured, commanded in both}
        return {name: angle for name, angle in found.items() if angle is not None}

    # ------------------------------------------------------------ pictures and videos kept on the robot

    def media(self) -> Sequence[Media]:
        """Newest first. They are deleted on the page."""
        return [model.media(m) for m in self._link.way.web.http("GET", "media", timeout=CAMERA_ANSWER).json()["files"]]

    def take_picture(self) -> Media:
        """Keeps it on the robot. For one in your program: camera.frame()."""
        return model.media(self._link.way.web.http("POST", "media/picture", timeout=CAMERA_ANSWER).json())

    def record_video(self, seconds: float | None = None) -> str:
        """Returns its name when it has begun. It goes on without this program: for `seconds`, or until end_video()
        and for half an hour at most. Raises Refused, code "busy", while another one is recorded."""
        answer = self._link.way.web.http(
            "POST", "video", None if seconds is None else {"seconds": seconds}, CAMERA_ANSWER
        )
        return str(answer.json()["video"]["name"])

    def end_video(self) -> None:
        """Ends it, whoever began it, and returns when its file is finished. Without a video nothing changes."""
        self._link.way.web.http("POST", "video/end", timeout=CAMERA_ANSWER)

    def download(self, name: str, path: str) -> None:
        """Copies a picture (JPEG) or video (WebM) to a file on this computer."""
        self._link.way.web.download(f"media/{name}", path)

    # ------------------------------------------------------------ stopping and driving

    def stop(self, reason: str = "") -> None:
        """Returns when the stop is latched, not when the robot is at rest. Needs no control; from any thread.

        Raises ConnectionLost without an answer within 1 s: the robot may still be moving."""
        reason = _one_line(reason)  # whatever it says, the robot stops
        until = time.monotonic() + STOP_ANSWER
        try:
            self._link.request({"t": "stop", "reason": reason}, STOP_ANSWER)
        except ConnectionLost:
            rest = until - time.monotonic()
            if self._link.closed or rest <= 0:
                raise
            self._link.way.stop(reason, rest)  # the connection was dead already: a new one

    def control(self, name: str) -> "Control":
        """Takes control. `name` is what others see: the program, never a person.

        Raises HeldByOther, Stopped, or Refused with code "busy" while the robot settles or lies down.
        A Control this Robot gave before ends; the robot settles first."""
        if self._control:
            self._control.release()
        try:
            self._link.request({"t": "take", "name": name}, SLOW_ANSWER)
            return self._controlled()
        except HeldByOther as held:
            if held.holder == model.Party("program", name):
                held.args = (f"{held} It may be an earlier connection of this program.",)
            raise
        except BaseException:  # Ctrl-C: the answer may have come already
            self._link.give_back()
            raise

    def _controlled(self) -> "Control":
        lease = self._link.lease
        if lease is None:  # it ended while the answer was on its way
            raise ConnectionLost("Control ended at once", "no_lease")
        self._control = Control(self, self._link, lease, self._announced)
        return self._control


class AssistantRobot(Robot):
    """For the assistant's key, which cannot take control: the owner gives it on a page. Never around the web server."""

    _direct = False
    _announced = True

    def ask(self, reason: str) -> "Control":
        """Asks on every open page, and waits up to a minute. The robot is armed then.

        Raises Refused, code not_allowed, when the owner says no, does not answer, or has no page open."""
        self._link.request({"t": "ask", "reason": _one_line(reason)}, ASSISTANT_ASKS)
        self._link.wait(lambda: self._link.lease, SLOW_ANSWER)
        return self._controlled()


class Control:
    """The right to drive. One movement at a time: a second call from another thread raises RobotError, code "busy"."""

    def __init__(self, robot: Robot, link: Link, lease: Lease, announced: bool = False) -> None:
        self._robot, self._link, self._lease, self._announced = robot, link, lease, announced
        self._moving = threading.Lock()
        self._orders = itertools.count(1)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None) -> None:
        self.release()

    def release(self) -> None:
        """The robot settles, and control is given back. Silent when control has ended already."""
        if self._lease.ended:
            return
        with contextlib.suppress(RobotError):  # whatever goes wrong here ends control as well
            # Without the lease itself: that control ends is no reason to stop waiting for the answer
            given_back = self._link.request({"t": "release", "lease": self._lease.name}, SLOW_ANSWER)["now"]
            self._link.end_lease({"error": "no_lease", "reason": "released", "message": "Control was given back."})
            self._link.wait(lambda: self._at_rest(given_back), SLOW_ANSWER)

    def arm(self) -> None:
        """Allows motion. Nothing moves yet."""
        self._link.request({"t": "arm"}, SLOW_ANSWER, self._lease)

    # ------------------------------------------------------------ 1 wait

    def stand(self) -> None:
        """Stands up, from wherever its limbs lie: it folds them first. Already standing: returns at once."""
        with self._movement(lambda: self._wish({})):
            begun = self._link.request({"t": "stand"}, SLOW_ANSWER, self._lease)["now"]
            self._link.wait(lambda: self._at_rest(begun), None, self._lease)
            if self._link.state["posture"] != "standing":
                raise Refused("The robot did not finish standing up. Lie down, then try again.", "wrong_posture")

    def lie_down(self) -> None:
        """Lowers the body and lets the servos go. Control ends with it. Ctrl-C does not interrupt it; stop() does."""

        def finish() -> None:
            try:
                self._link.wait(lambda: self._down(begun), None, self._lease)
            except ControlLost as end:
                # The news comes before the state that shows it. An assistant's permission ends with lying down.
                if end.reason not in ("lay_down", "permission_ended"):
                    raise
                if not self._link.wait(lambda: self._down(begun), ANSWER):
                    raise

        begun = math.inf
        with self._movement(lambda: finish() if begun < math.inf else None):
            begun = self._link.request({"t": "lie_down"}, SLOW_ANSWER, self._lease)["now"]
            finish()

    def walk(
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
        Where it went is calculated from the movement of the legs: feet that slip are not noticed.
        A walk that ends early raises; `moved` of the error says how far it came."""
        speeds = (float(forward), float(left), float(turn))
        going: Wish = {"velocity": list(speeds)}
        fastest = self._robot.description.max_speed or (0, 0, 0)
        if gait is not None:
            going["gait"], fastest = gait, self._gait(gait).max_speed
        ends: dict[Unit, float | None] = {"meters": meters, "radians": radians, "steps": steps}
        if any(end is not None for end in ends.values()):
            if seconds is not None:
                raise ValueError("Say where the walk ends with one of seconds, meters, radians, steps, not with two")
            return self._walk_until(going, *walk_end(speeds, ends, fastest))
        if seconds is None:
            raise ValueError("Say where the walk ends: with seconds, meters, radians or steps")
        _check_time(seconds)
        with self._movement(self._rest), self._telling() as before:
            if self._announced and seconds > 0:
                self._begin(going)
            commanded, speed = self._play(lambda t: going if t < seconds else {}, seconds)
            return Moved(commanded, seen_from(before, self._link.state["moved"]), speed)

    def _gait(self, name: str) -> Gait:
        known = self._robot.description.gaits
        if name not in known:
            has = f"It has {', '.join(known)}." if known else "It has none to choose from."
            raise Refused(f'This robot has no gait "{name}". {has}', "not_supported")
        return known[name]

    def _walk_until(self, going: Wish, unit: str, amount: float) -> Moved:
        """The walking program ends it. Here the wish is only repeated until that says so."""
        number = next(self._orders)
        going["until"] = {"number": number, "unit": unit, "amount": amount}

        def over() -> bool:
            state = self._link.state
            return state.get("walked", {}).get("number") == number and state["walked"]["done"] and self._at_rest(begun)

        with self._movement(self._rest), self._telling(number, unit, amount) as before:
            answer = self._wish(going)
            begun, speed = answer["now"], Velocity(*answer["velocity"])
            while not self._link.wait(over, PERIOD, self._lease):
                self._wish(going)
            walked, moved = self._link.state["walked"], self._link.state["moved"]
            self._settle({})
            if not walked["reached"]:
                raise RobotError("The walk ended before its goal.", "walk_ended")
            estimated = seen_from(before, moved)
            commanded = estimated if unit == "steps" else way(speed, amount / walk_rate(speed, unit))
            return Moved(commanded, estimated, speed)

    @contextlib.contextmanager
    def _telling(self, number: int = 0, unit: str = "", amount: float = 0) -> Generator[Pose]:
        """An error says how far the walk came. Gives the place from which that counts."""
        before = self._link.state["moved"]
        try:
            yield before
        except RobotError as error:
            state = self._link.state
            error.moved = seen_from(before, state["moved"])
            walked = state.get("walked", {})
            if walked.get("number") == number and number:
                gone = f"{walked['gone']:.0f}" if unit == "steps" else f"{walked['gone']:.2f}"
                error.args = (f"{error} It came {gone} of {amount:g} {unit} far, by calculation.",)
            raise

    def pose(self, height: float | None = None, roll: float = 0, pitch: float = 0) -> None:
        """Body height above the floor and tilt. Ctrl-C does not interrupt it; stop() does."""
        parts = {"height": height, "roll": roll, "pitch": pitch}
        wish: Wish = {"pose": {k: float(v) for k, v in parts.items() if v is not None}}
        with self._movement(lambda: self._settle(wish)):
            self._settle(wish)

    def move_joints(self, joints: Mapping[str, float], *, seconds: float) -> None:
        """All arrive together, after `seconds`, or later if a joint would be too fast."""
        _check_time(seconds)
        with self._movement(self._rest):
            self._move(joints, seconds)

    def follow(self, path: Sequence[tuple[float, Mapping[str, float]]]) -> None:
        """Points of (seconds from the start, targets), straight lines between. Refused before it starts if too fast."""
        with self._movement(self._rest):
            names = {name for _, targets in path for name in targets}
            self._follow(lambda: JointPath(path, self._commanded(names), self._robot.description.joints))

    def gripper(self, opening: float) -> bool:
        """0 closed, 1 open. True: it holds something."""
        joints = self._robot.description.joints
        found = [(name, joint.opening) for name, joint in joints.items() if joint.opening]
        if not found:
            raise Refused("This robot has no gripper.", "not_supported")
        name, (closed, wide) = found[0]
        if not 0 <= opening <= 1:
            raise OutOfLimits(f"The gripper opens from 0, closed, to 1, open; not to {opening:g}.", name, (0.0, 1.0))
        with self._movement(self._rest):
            # Long enough that another angle goes first: motion takes the same one again for no order
            self._move({name: closed + opening * (wide - closed)}, 2 * WITHIN)
            return bool(self._link.state["gripped"])

    # ------------------------------------------------------------ 2 stream

    def drive(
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
        Returns the speed the robot accepted."""
        wish: Wish = {"velocity": [float(forward), float(left), float(turn)], "within": within}
        if pose := {k: float(v) for k, v in (("height", height), ("roll", roll), ("pitch", pitch)) if v is not None}:
            wish["pose"] = pose
        if gait is not None:
            self._gait(gait)
            wish["gait"] = gait
        if joints:
            check_joints(joints, self._robot.description.joints)
            wish["joints"] = {name: float(target) for name, target in joints.items()}
        with self._movement(lambda: None):
            return Velocity(*self._wish(wish).get("velocity", wish["velocity"]))

    # ------------------------------------------------------------ how a movement is played

    @contextlib.contextmanager
    def _movement(self, interrupted: Callable[[], object]) -> Generator[None]:
        """One at a time. After Ctrl-C `interrupted` ends it. Then KeyboardInterrupt goes on; control stays."""
        if not self._moving.acquire(blocking=False):
            raise Refused("Another call of this program is moving the robot.", "busy")
        try:
            yield
        except KeyboardInterrupt:
            with contextlib.suppress(RobotError):
                interrupted()
            raise
        finally:
            self._moving.release()

    def _wish(self, wish: Wish) -> dict[str, Any]:
        return self._link.request({"t": "wish", **wish}, ANSWER, self._lease)

    def _play(
        self, wish_at: Callable[[float], Wish], seconds: float, moved: Callable[[], object] = lambda: None
    ) -> tuple[Pose, Velocity]:
        """Sends the wish for each moment, then the last one until the robot is at rest. Returns the way of the accepted
        speeds, seen from the start, and the last of them. moved: called while the robot first folds its arm."""
        x = y = heading = vx = vy = turn = 0.0
        begun = time.monotonic()
        passed = 0.0
        while passed < seconds:
            vx, vy, turn = self._wish(wish_at(passed)).get("velocity", (0.0, 0.0, 0.0))
            self._link.wait(lambda: False, min(PERIOD, max(0.0, begun + seconds - time.monotonic())), self._lease)
            now = time.monotonic() - begun
            if self._link.state.get("playing") == "rest_limb":  # something comes back to its place before this begins
                begun += now - passed
                moved()
                continue
            step, passed = now - passed, now
            middle = heading + turn * step / 2
            x += (vx * math.cos(middle) - vy * math.sin(middle)) * step
            y += (vx * math.sin(middle) + vy * math.cos(middle)) * step
            heading += turn * step
        self._settle(wish_at(seconds))
        return (x, y, heading), Velocity(vx, vy, turn)

    def _begin(self, wish: Wish) -> None:
        """Repeats a wish until the robot moves, so that the sound before does not count as walking."""
        until = time.monotonic() + ANNOUNCED
        self._wish(wish)
        while not self._link.wait(lambda: self._link.state["status"] == "moving", PERIOD, self._lease):
            if time.monotonic() > until:
                return
            self._wish(wish)

    def _settle(self, wish: Wish, limit: float = math.inf) -> None:
        """Repeats a wish until the robot is at rest."""
        until = time.monotonic() + limit
        begun = self._wish(wish)["now"]
        while not self._link.wait(lambda: self._at_rest(begun), PERIOD, self._lease) and time.monotonic() < until:
            self._wish(wish)

    def _rest(self) -> None:
        self._settle({}, INTERRUPTED)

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

    def _move(self, targets: Mapping[str, float], seconds: float) -> None:
        joints = self._robot.description.joints
        check_joints(targets, joints)

        def way() -> JointPath:
            start = self._commanded(set(targets))
            return JointPath([(max(seconds, shortest(targets, start, joints), WITHIN), targets)], start, joints)

        self._follow(way)

    def _follow(self, way: Callable[[], JointPath]) -> None:
        """way: the path from where the joints are now. The one from where somebody had pushed them could lead through
        the robot, so it is made anew when the robot has first folded its arm."""
        path = way()

        def begin() -> None:
            nonlocal path
            path = way()

        self._play(lambda t: {"joints": path.at(t + WITHIN)}, path.seconds, begin)


def _check_time(seconds: float) -> None:
    if not 0 <= seconds < math.inf:
        raise ValueError(f"seconds is a time, 0 or more, not {seconds}")


def _one_line(reason: str) -> str:
    """As the robot takes a reason: printable, at most 200 characters."""
    return "".join(c if c.isprintable() else " " for c in reason)[:200]
