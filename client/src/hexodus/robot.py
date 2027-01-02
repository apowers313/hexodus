"""Robot and Control for programs whose every call waits (section 12.2): a cover of aio.py, whose loop has a thread."""

import asyncio
import contextlib
import threading
from collections.abc import AsyncIterator, Coroutine, Iterator, Mapping, Sequence
from concurrent.futures import Future, wait
from types import TracebackType
from typing import Any, Self

from hexodus import aio
from hexodus.errors import ConnectionLost, RobotError
from hexodus.link import CLOSED
from hexodus.model import Computer, Description, Event, Media, Moved, Replay, State, Velocity
from hexodus.sensors import Camera, Lidar, Sensor

LOOK = 0.1  # seconds after which a thread that waits looks up: not every Ctrl-C, as that of a notebook, wakes it


class _Call[T]:
    """One coroutine in the loop, and what comes of it, for the thread that waits."""

    def __init__(self, work: Coroutine[Any, Any, T]) -> None:
        self._work = work
        self._task: asyncio.Task[T] | None = None
        self.found: Future[T] = Future()

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self._work)
        self._task.add_done_callback(self._finish)

    def cancel(self) -> None:
        if self._task:
            self._task.cancel()
        elif not self.found.done():
            self._work.close()
            self.found.set_exception(ConnectionLost(CLOSED))

    def _finish(self, task: asyncio.Task[T]) -> None:
        if task.cancelled():
            self.found.set_exception(ConnectionLost(CLOSED))
        elif error := task.exception():
            self.found.set_exception(error)
        else:
            self.found.set_result(task.result())

    def result(self) -> T:
        found, self.found, self._task = self.found, Future(), None  # an error holds the frames it passed, and so
        try:  # would hold itself, with every open file in them
            return found.result()
        finally:
            del found


class _Loop:
    """An event loop in a thread of its own."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._ending = asyncio.Event()
        self._closing = threading.Lock()
        self.closed = False
        self._thread = threading.Thread(target=self._run, name="hexodus", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        with asyncio.Runner(loop_factory=lambda: self._loop) as runner:  # cancels at its end whatever still waits
            runner.run(self._main())

    async def _main(self) -> None:
        await self._ending.wait()

    def wait[T](self, work: Coroutine[Any, Any, T]) -> T:
        """Its result. Ctrl-C cancels it and waits until it is over, so that a movement comes to rest first."""
        call = _Call(work)
        try:
            with self._closing:
                if not self.closed:
                    self._loop.call_soon_threadsafe(call.start)
                else:
                    call.cancel()
            self._until(call)
        except BaseException:
            with contextlib.suppress(RuntimeError):  # the loop has ended meanwhile
                self._loop.call_soon_threadsafe(call.cancel)
            self._until(call)
            raise
        return call.result()

    def _until(self, call: "_Call[Any]") -> None:
        while not wait([call.found], LOOK).done and self._thread.is_alive():
            pass

    def close(self) -> None:
        with self._closing:
            if self.closed:
                return
            self.closed = True
            self._loop.call_soon_threadsafe(self._ending.set)
        self._thread.join(2)


class Robot:
    """address: the argument, else HEXODUS_ADDRESS. Without one: the robot of this computer, through its own sockets,
    with the web server running or not.
    key: the argument, else HEXODUS_KEY, else the file ~/.config/rospider/key. Needed with an address, and for what only
    the web server has: meters, computer, display, pictures and videos on the robot.
    Reading needs no control. Several threads may read at once."""

    description: Description
    _form: type[aio.Robot] = aio.Robot

    def __init__(self, address: str | None = None, key: str | None = None) -> None:
        self._robot = self._form(address, key)
        self._loop = _Loop()
        self._wait = self._loop.wait
        try:
            self._wait(self._robot.__aenter__())
        except BaseException:
            self._loop.close()
            raise
        self.description = self._robot.description

    def __enter__(self) -> Self:
        return self

    def __exit__(self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None) -> None:
        self.close()

    def close(self) -> None:
        """Gives control back, if there is any, and ends the connection."""
        if self._loop.closed:
            return
        try:
            self._wait(self._robot.close())
        finally:
            self._loop.close()

    # ------------------------------------------------------------ reading

    def state(self) -> State:
        """The newest. It has seen every command that was answered before this call."""
        return self._wait(self._robot.state())

    def states(self, rate: float = 10) -> Iterator[State]:
        """`rate` a second, up to 30. The newest wins: a slow loop skips some."""
        return self._each(self._robot.states(rate))

    def events(self) -> Iterator[Event]:
        """From now on; none is skipped."""

        async def begin() -> AsyncIterator[Event]:  # in the thread of the loop, which goes through all readers
            return self._robot.events()

        return self._each(self._wait(begin()))

    def _each[T](self, items: AsyncIterator[T]) -> Iterator[T]:
        async def step() -> T | None:
            return await anext(items, None)

        while True:
            try:
                item = self._wait(step())
            except ConnectionLost:
                if self._loop.closed:
                    return
                raise
            if item is None:
                return
            yield item

    def now(self) -> float:
        """The robot's clock; on the robot equal to time.monotonic()."""
        return self._robot.now()

    def meters(self) -> Mapping[str, Any]:
        """How computer, sensors and programs are doing, for finding a fault: `GET meters` in docs/reference/web.md.
        What the robot cannot tell is absent. It is measured when asked, at most once a second."""
        return self._wait(self._robot.meters())

    def computer(self) -> Computer:
        """Temperature, load, memory, storage and Wi-Fi of the computer in the robot. Not for the assistant's key."""
        return self._wait(self._robot.computer())

    def display(self, text: str, seconds: float = 10) -> None:
        """Up to 18 plain characters on the small display, in place of name and address, which then return. "" ends it.
        Needs no control. Not for the assistant's key."""
        self._wait(self._robot.display(text, seconds))

    def shut_down(self) -> float:
        """Lays the robot down if its motors hold it, then shuts its computer down. Only somebody at the robot can turn
        it on again. Use the power switch only when the display says "Safe to switch off". Returns seconds: a robot that
        still answers after them did not shut down.

        Uses the control this Robot has, or takes it. Nothing is shut down when the robot does not get to lie: raises
        Stopped, after which a person looks first, HeldByOther, ControlLost or Refused."""
        return self._wait(self._robot.shut_down())

    # ------------------------------------------------------------ sensors: they wait in the thread that asks

    def sensor(self, name: str) -> Sensor:
        return self._robot.blocking_sensor(name)

    @property
    def camera(self) -> Camera:
        """The sensor named "camera"."""
        return Camera(self.sensor("camera"))

    @property
    def lidar(self) -> Lidar:
        """The sensor named "scan"."""
        return self._robot.blocking_lidar()

    # ------------------------------------------------------------ pictures, videos and recordings on the robot

    def media(self) -> Sequence[Media]:
        """Newest first. They are deleted on the page."""
        return self._wait(self._robot.media())

    def take_picture(self) -> Media:
        """Keeps it on the robot. For one in your program: camera.frame()."""
        return self._wait(self._robot.take_picture())

    def record_video(self, seconds: float | None = None) -> str:
        """Returns its name when it has begun. It goes on without this program: for `seconds`, or until end_video()
        and for half an hour at most. Raises Refused, code "busy", while another one is recorded."""
        return self._wait(self._robot.record_video(seconds))

    def end_video(self) -> None:
        """Ends it, whoever began it, and returns when its file is finished. Without a video nothing changes."""
        self._wait(self._robot.end_video())

    def record_everything(self, seconds: float | None = None) -> str:
        """One file with color pictures, depth, lidar, motion sensor, servos, orders and events, also while the motors
        are off. Returns its name when it has begun. It goes on without this program: for `seconds`, or until
        end_recording() and for half an hour at most. Raises Refused, code "busy", while another one is made.
        Not for the assistant's key."""
        return self._wait(self._robot.record_everything(seconds))

    def end_recording(self) -> None:
        """Ends it, whoever began it, and returns when its file is finished. Without a recording nothing changes.
        Not for the assistant's key."""
        self._wait(self._robot.end_recording())

    def replay(self, *, paused: bool | None = None, at: float | None = None) -> Replay:
        """Only for a recording that is played in place of a robot: pauses it, lets it go on, or sends it to a place
        in seconds since its beginning. Without arguments it only says where the recording is. Raises Refused, code
        "not_found", with a robot."""
        return self._wait(self._robot.replay(paused=paused, at=at))

    def download(self, name: str, path: str) -> None:
        """Copies a picture (JPEG), video (WebM) or recording (MCAP) to a file on this computer."""
        self._wait(self._robot.download(name, path))

    # ------------------------------------------------------------ stopping and driving

    def stop(self, reason: str = "") -> None:
        """Returns when the stop is latched, not when the robot is at rest. Needs no control; from any thread.

        Raises ConnectionLost without an answer within 1 s: the robot may still be moving."""
        self._wait(self._robot.stop(reason))

    def control(self, name: str) -> "Control":
        """Takes control. `name` is what others see: the program, never a person.

        Raises HeldByOther, Stopped, or Refused with code "busy" while the robot settles or lies down.
        A Control this Robot gave before ends; the robot settles first."""
        return self._controlled(self._robot.control(name))

    def _controlled(self, asking: Coroutine[Any, Any, aio.Control]) -> "Control":
        try:
            return Control(self._wait(asking), self._loop)
        except KeyboardInterrupt:  # the answer may have come already, and nobody would hold the Control
            with contextlib.suppress(RobotError):
                self._wait(self._robot.give_back())
            raise


class AssistantRobot(Robot):
    """For the assistant's key, which cannot take control: the owner gives it on a page. Never around the web server."""

    _form = aio.AssistantRobot

    def ask(self, reason: str) -> "Control":
        """Asks on every open page, and waits up to a minute. The robot is armed then.

        Raises Refused, code not_allowed, when the owner says no, does not answer, or has no page open."""
        assert isinstance(self._robot, aio.AssistantRobot)
        return self._controlled(self._robot.ask(reason))


class Control:
    """The right to drive. One movement at a time: a second call from another thread raises RobotError, code "busy"."""

    def __init__(self, control: aio.Control, loop: _Loop) -> None:
        self._control, self._loop = control, loop

    def __enter__(self) -> Self:
        return self

    def __exit__(self, t: type[BaseException] | None, e: BaseException | None, tb: TracebackType | None) -> None:
        self.release()

    def release(self) -> None:
        """The robot settles, and control is given back. Silent when control has ended already."""
        if not self._loop.closed:
            self._loop.wait(self._control.release())

    def arm(self) -> None:
        """Allows motion. Nothing moves yet."""
        self._loop.wait(self._control.arm())

    # ------------------------------------------------------------ 1 wait

    def stand(self) -> None:
        """Stands up, from wherever its limbs lie: it folds them first. Already standing: returns at once."""
        self._loop.wait(self._control.stand())

    def lie_down(self) -> None:
        """Lowers the body and lets the servos go. Control ends with it. Ctrl-C does not interrupt it; stop() does."""
        self._loop.wait(self._control.lie_down())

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
        `held_up` of the answer: how often it braked on the way and began again, because the walking program was late. A
        walk of `seconds` comes out shorter for it.
        `by` of the answer says where `estimated` comes from: a walk of `meters` or `radians` is measured with the
        lidar where that can tell, else calculated from the legs, and then feet that slip are not noticed.
        A walk that ends early raises; `moved` of the error says how far it came."""
        return self._loop.wait(
            self._control.walk(
                forward, left, turn, seconds=seconds, meters=meters, radians=radians, steps=steps, gait=gait
            )
        )

    def pose(self, height: float | None = None, roll: float = 0, pitch: float = 0) -> None:
        """Body height above the floor and tilt. Ctrl-C does not interrupt it; stop() does."""
        self._loop.wait(self._control.pose(height, roll, pitch))

    def move_joints(self, joints: Mapping[str, float], *, seconds: float) -> None:
        """All arrive together, after `seconds`, or later if a joint would be too fast."""
        self._loop.wait(self._control.move_joints(joints, seconds=seconds))

    def follow(self, path: Sequence[tuple[float, Mapping[str, float]]]) -> None:
        """Points of (seconds from the start, targets), straight lines between. Refused before it starts if too fast."""
        self._loop.wait(self._control.follow(path))

    def gripper(self, opening: float) -> bool:
        """0 closed, 1 open. True: it holds something."""
        return self._loop.wait(self._control.gripper(opening))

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
        While a walk ends the arm is held still for a moment, and then catches up gently with what you asked meanwhile.
        Returns the speed the robot accepted."""
        return self._loop.wait(
            self._control.drive(
                forward, left, turn, height=height, roll=roll, pitch=pitch, joints=joints, within=within, gait=gait
            )
        )
