"""What the assistant can do, and what it is told. Answers are for a reader that sees nothing else of the robot."""

import contextlib
import math
import threading
from collections.abc import AsyncGenerator, Callable
from typing import Annotated, Any, Literal

import anyio
import anyio.to_thread
from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import BeforeValidator, Field

from hexodus import (
    Control,
    ControlLost,
    Event,
    HeldByOther,
    NotArmed,
    OutOfLimits,
    Party,
    RobotError,
    State,
    Stopped,
)
from hexodus.codes import ERRORS, REASONS, WARNINGS, who
from hexodus.order import slowed, walk_end, walk_rate
from hexodus.robot import AssistantRobot
from hexodus.wire.messages.guard import PERMISSION_SECONDS
from hexodus_robot import __version__
from hexodus_robot.messages.http import LONGEST_VIDEO
from hexodus_robot.meters import flat

LONGEST = 10.0  # seconds of walking in one call; the guard ends it then as well
GENTLY = 0.5  # of these for speeding up and coming to rest, when the way is given and not the time
MOST_STEPS = 12  # in that time, when it walks fast
ACTIONS = {"walk": "to walk", "stand": "to stand up", "lie_down": "to lie down"}  # what the assistant has a tool for
SAME_SPEED = 0.001  # m/s or rad/s: less is rounding
DIRECTIONS = (
    ("ahead", 0),
    ("ahead left", 45),
    ("left", 90),
    ("behind left", 135),
    ("behind", 180),
    ("behind right", 225),
    ("right", 270),
    ("ahead right", 315),
)
MINUTES = round(PERMISSION_SECONDS / 60)
INSTRUCTIONS = f"""Tools of a small walking robot in somebody's home.
get_state, take_picture, look_around and stop always work. So do save_picture, record_video and end_video: they keep
something on the robot for the owner, who sees that a video is being recorded. You see only what take_picture gives.
To move the robot, first call request_control with a reason the owner understands. The owner is asked on a page and may
say no. The permission lasts {MINUTES} minutes. It ends on any stop, when the owner takes control, when the robot has
lain down, and when no page is open. Then ask again, or leave it.
A move lasts at most 10 seconds, longer where feet slip on the way to a distance or an angle. Give its end as a
distance, an angle, steps or seconds. The answer says whether the way was measured with the lidar or calculated from the
legs, where slipping feet are not noticed. Look again after each move.
The robot sees nothing behind it, and no stairs or table edges.
shut_down turns the robot off, and nobody can turn it on from afar: only when a person asks for it.
Only a person can clear a stop. stop asks software to act; it is not an emergency stop."""

READS = ToolAnnotations(read_only_hint=True, open_world_hint=False)
KEEPS = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
MOVES = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
ENDS = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

Speed = Annotated[float, Field(allow_inf_nan=False)]
# Told to the assistant, but checked by us: the answer to a wrong one is then a sentence, not that of the checker.
Duration = Annotated[
    float | None, Field(allow_inf_nan=False, json_schema_extra={"exclusiveMinimum": 0, "maximum": LONGEST})
]
Amount = Annotated[float | None, Field(allow_inf_nan=False, json_schema_extra={"exclusiveMinimum": 0})]
Steps = Annotated[int | None, Field(json_schema_extra={"minimum": 1, "maximum": MOST_STEPS})]
VideoLength = Annotated[float, Field(allow_inf_nan=False, json_schema_extra={"minimum": 1, "maximum": LONGEST_VIDEO})]


class Assistant:
    """One session: one connection to the robot, made at the first call, and again after it was lost."""

    def __init__(self) -> None:
        self._robot: AssistantRobot | None = None
        self._control: Control | None = None
        self._making = threading.Lock()
        self._looking = threading.Lock()  # the key allows one sensor connection at a time
        self._closed = False

    def robot(self) -> AssistantRobot:
        with self._making:
            if self._closed:
                raise ToolError("This session has ended.")
            if self._robot:
                try:
                    self._robot.state()
                    return self._robot
                except RobotError:
                    self._robot.close()
                    self._robot = self._control = None
            self._robot = AssistantRobot()
            return self._robot

    def close(self) -> None:
        """Ends a movement that goes on in another thread as well."""
        self._closed = True
        if robot := self._robot:
            robot.close()

    def hang_up(self) -> None:
        """Ends the connection, and with it a question to the owner or control that nobody waits for any more."""
        with self._making:
            if self._robot:
                self._robot.close()

    def control(self) -> Control:
        self.robot()  # a lost connection is made anew, and control is gone with the old one
        if self._control is None:
            raise ToolError("You are not in control. Call request_control first.")
        return self._control

    # ------------------------------------------------------------ tools

    def get_state(self) -> str:
        robot = self.robot()
        return _describe(robot.state())

    def get_meters(self) -> str:
        return "\n".join(f"{name}: {value}" for name, value in flat(self.robot().meters()).items())

    def take_picture(self) -> list[Any]:
        robot = self.robot()
        if "color" not in robot.description.sensors.get("camera", ()):
            raise ToolError("This robot has no camera.")
        with self._looking:
            item = robot.sensor("camera").read("color", "jpeg", timeout=10)
            age = robot.now() - item.taken
        return [Image(data=item.data, format="jpeg"), f"Taken {max(0.0, age):.1f} s ago."]

    def save_picture(self) -> str:
        return f"The picture is on the robot as {self.robot().take_picture().name}. The owner finds it under Media."

    def record_video(self, seconds: float) -> str:
        if not 1 <= seconds <= LONGEST_VIDEO:
            raise ToolError(f"A video lasts 1 to {LONGEST_VIDEO:g} seconds, not {seconds:g}.")
        name = self.robot().record_video(seconds)
        return (
            f"The video {name} is being recorded, for {seconds:g} s or until end_video. The owner finds it under Media."
        )

    def end_video(self) -> str:
        self.robot().end_video()
        return "No video is being recorded now."

    def look_around(self) -> str:
        robot = self.robot()
        if "scan" not in robot.description.sensors:
            raise ToolError("This robot has no lidar.")
        with self._looking:
            scan = robot.lidar.scan()
        half = math.radians(22.5)
        lines = [
            "Nearest thing in each direction, at the height of the lidar only. Lower and higher things are not seen:"
        ]
        for name, degrees in DIRECTIONS:
            middle = math.radians(degrees)
            near = scan.nearest(middle - half, middle + half)
            lines.append(f"{name}: {'not known' if near is None else f'{near:.2f} m'}")
        if scan.own.any():
            lines.append("The robot's own legs or arm are in the way in places. What is behind them is not seen.")
        if scan.floor.any():
            lines.append("The body leans, so in places the lidar meets the floor. What is behind that is not seen.")
        return "\n".join(lines)

    def request_control(self, reason: str) -> str:
        self._control = self.robot().ask(reason)
        return f"The owner allowed it, for {MINUTES} minutes. The robot is armed. " + _describe(self.robot().state())

    def move(
        self,
        forward: float,
        left: float,
        turn: float,
        seconds: float | None,
        meters: float | None = None,
        degrees: float | None = None,
        steps: int | None = None,
        gait: str | None = None,
    ) -> str:
        """turn: degrees a second."""
        ends = {"seconds": seconds, "meters": meters, "degrees": degrees, "steps": steps}
        given = [name for name, end in ends.items() if end is not None]
        if len(given) > 1:
            raise ToolError(f"A move has one end. Give one of {', '.join(given)}.")
        asked = (forward, left, math.radians(turn))
        if given and given != ["seconds"]:
            radians = None if degrees is None else math.radians(degrees)
            robot = self.robot().description
            fastest = robot.max_speed or (0.0, 0.0, 0.0)
            if chosen := robot.gaits.get(gait or ""):  # one that it has not is refused by walk()
                fastest = chosen.max_speed
            unit, amount = walk_end(asked, {"meters": meters, "radians": radians, "steps": steps}, fastest, math.inf)
            most = MOST_STEPS if unit == "steps" else (LONGEST - GENTLY) * walk_rate(slowed(asked, fastest), unit)
            if amount > most:
                most = math.degrees(most) if unit == "radians" else most
                raise ToolError(
                    f"That takes longer than the {LONGEST:g} seconds of one move. At this speed at most "
                    f"{math.floor(most * 100) / 100:g} {given[0]}. Divide it into several moves."
                )
            moved = self.control().walk(*asked, meters=meters, radians=radians, steps=steps, gait=gait)
            walked = f"Walked {ends[given[0]]:g} {given[0]}"
        else:
            unit, seconds = "seconds", 2.0 if seconds is None else seconds
            if not 0 < seconds <= LONGEST:
                raise ToolError(f"A move lasts more than 0 and at most {LONGEST:g} seconds, not {seconds:g}.")
            moved = self.control().walk(*asked, seconds=seconds, gait=gait)
            walked = f"Walked for {seconds:g} s"
        way, speed = moved.estimated, moved.speed
        how = (
            "Measured with the lidar"
            if moved.by == "lidar"
            else "Calculated, not measured, so slipping feet are not noticed"
        )
        text = (
            f"{walked} and stands still. {how}: "
            f"{way[0]:.2f} m forward, {way[1]:.2f} m to the left, "
            f"turned {math.degrees(way[2]):.0f} degrees to the left."
        )
        if moved.held_up:
            times = "once" if moved.held_up == 1 else f"{moved.held_up} times"
            text += (
                f" It was held up {times} on the way, because its walking program was late: it braked and began again."
                f"{' That is why it came less far.' if unit == 'seconds' else ''}"
            )
        if math.dist(asked, speed) > SAME_SPEED:
            text += (
                f" That was too fast for this {'gait' if gait else 'robot'}, so it was slowed down to "
                f"{speed.forward:.2f} m/s forward, "
                f"{speed.left:.2f} m/s to the left and {math.degrees(speed.turn):.0f} degrees a second."
            )
        return text

    def posture(self, to: Literal["stand", "lie_down"]) -> str:
        control = self.control()
        if to == "stand":
            control.stand()
            return "The robot stands."
        control.lie_down()
        self._control = None
        return "The robot lies, and its motors are off. The permission has ended with it."

    def shut_down(self) -> str:
        self.control()
        self.robot().shut_down()
        self._control = None
        return (
            "The robot lies, and its computer is shutting down. Tell the person: when the robot's display says "
            '"Safe to switch off", turn off the power switch. '
            "Only somebody at the robot can turn it on again, with that switch. You cannot, "
            "and until then no tool works."
        )

    def release_control(self) -> str:
        if self._control is None:
            return "You were not in control."
        self._control.release()
        self._control = None
        return "Control was given back. Standing without anybody in control, the robot lies down after a while."

    def stop(self, reason: str) -> str:
        self.robot().stop(reason)
        return "The stop is latched: the robot comes to rest and holds. Only a person can clear it."


# ---------------------------------------------------------------- words


def _who(party: Party | None) -> str:
    if party is None:
        return "nobody"
    return f"{'the page on ' if party.kind == 'page' else ''}{who(party.kind, party.name)}"


def _reason(code: str) -> str:
    return REASONS.get(code, f'The reason given: "{code}"' if code else "No reason was given.")


def _last_stop(stop: Event, now: float, latched: bool) -> str:
    still = "It is still stopped; a person must clear that." if latched else "That stop was cleared."
    return f"Last stop: {now - stop.taken:.0f} s ago by {_who(stop.by)}. {_reason(stop.reason)} {still}"


def _describe(state: State) -> str:
    volts, charge = state.battery.voltage, state.battery.charge
    about = "" if charge is None else f"about {charge:.0f} percent, "
    lines = [
        f"State: {state.status.replace('_', ' ')}. Posture: {state.posture.replace('_', ' ')}. "
        f"Motors: {state.force.replace('_', ' ')}.",
        f"In control: {_who(state.holder)}.",
        "Battery: not known." if volts is None else f"Battery: {about}{volts:.1f} V.",
        *(f"Warning{f' about {w.part}' if w.part else ''}: {WARNINGS.get(w.code, w.code)}" for w in state.warnings),
    ]
    if state.tilt:
        roll, pitch = (round(math.degrees(angle)) for angle in state.tilt)
        ways = [(pitch, "forward" if pitch > 0 else "back"), (roll, "right" if roll > 0 else "left")]
        leaning = ", ".join(f"{abs(angle)} degrees {way}" for angle, way in ways if angle)
        lines.append(f"Tilt of the body: {leaning or 'level'}.")
    for code in dict.fromkeys(state.cannot.values()):
        names = [ACTIONS[action] for action, why in state.cannot.items() if why == code and action in ACTIONS]
        if names:
            lines.append(f"Not possible now: {', '.join(names)}. {ERRORS[code].text if code in ERRORS else code}")
    if state.last_stop:
        lines.append(_last_stop(state.last_stop, state.taken, state.status == "stopped"))
    return "\n".join(lines)


def _explain(error: Exception) -> str:
    """One text for the assistant: what happened, how far a walk came, and what it can do."""
    text, moved = _reasoned(error), error.moved if isinstance(error, RobotError) else None
    if moved and any(moved):
        text += (
            f" Until then it had walked about {moved[0]:.2f} m forward, {moved[1]:.2f} m to the left, "
            f"turned {math.degrees(moved[2]):.0f} degrees to the left."
        )
    return text


def _reasoned(error: Exception) -> str:
    match error:
        case Stopped():
            return f"The robot was stopped by {_who(error.by)}. {_reason(error.reason)} A person must clear the stop."
        case ControlLost():
            by = f" by {_who(error.by)}" if error.by else ""
            return f"Control has ended{by}. {_reason(error.reason)} The robot settles. Ask again if it is still needed."
        case HeldByOther():
            return f"In control is {_who(error.holder)}. Ask with request_control."
        case NotArmed():
            return "The robot is not armed, and only the owner can arm it. Ask with request_control."
        case OutOfLimits():
            low, high = error.allowed
            return f"{error.joint} is outside its range: {low:g} to {high:g}."
        case _:
            return f"{error} (code {error.code})" if isinstance(error, RobotError) else str(error)


# ---------------------------------------------------------------- the server


def make_server() -> MCPServer[None]:
    session = Assistant()

    @contextlib.asynccontextmanager
    async def life(_: MCPServer[None]) -> AsyncGenerator[None]:
        try:
            yield
        finally:
            session.close()

    async def run[T](work: Callable[[], T]) -> T:
        """In a thread, so that stop works while the robot walks. Refusals become text the assistant can act on."""
        try:
            return await anyio.to_thread.run_sync(work, abandon_on_cancel=True)
        except (RobotError, TimeoutError, ValueError) as error:
            raise ToolError(_explain(error)) from error

    async def or_else[T](work: Callable[[], T], given_up: Callable[[], object]) -> T:
        """run, and `given_up` when the assistant cancels: the thread itself would go on."""
        try:
            return await run(work)
        except anyio.get_cancelled_exc_class():
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(given_up)
            raise

    server = MCPServer[None](
        "hexodus", version=__version__, instructions=INSTRUCTIONS, lifespan=life, log_level="WARNING"
    )

    @server.tool(annotations=READS)
    async def get_state() -> str:
        """What the robot does, who is in control, battery, tilt, warnings, and the last stop."""
        return await run(session.get_state)

    @server.tool(annotations=READS)
    async def get_meters() -> str:
        """For finding a fault: processor, GPU, memory, heat, card, network, sensors, rounds, lost answers, programs.

        One value a line. load: 0 to 1; memory, storage, written: bytes; clock: hertz, now and the most allowed;
        rate: a second; age, up, runs: seconds; lost: answers each servo did not give. What is not known is absent."""
        return await run(session.get_meters)

    @server.tool(annotations=READS, structured_output=False)
    async def take_picture() -> list[Any]:
        """One color picture from the robot's camera, and how old it is."""
        return await run(session.take_picture)

    @server.tool(annotations=KEEPS)
    async def save_picture() -> str:
        """Takes a picture and keeps it on the robot for the owner. You do not see it; for that, take_picture."""
        return await run(session.save_picture)

    @server.tool(annotations=KEEPS)
    async def record_video(seconds: VideoLength) -> str:
        """Begins a video, kept on the robot for the owner. Returns at once, so that the robot can move meanwhile.

        seconds: 1 to 1800. It ends by itself then. Only one can be recorded at a time."""
        return await run(lambda: session.record_video(seconds))

    @server.tool(annotations=KEEPS)
    async def end_video() -> str:
        """Ends the video that is being recorded, whoever began it. Without one nothing changes."""
        return await run(session.end_video)

    @server.tool(annotations=READS)
    async def look_around() -> str:
        """The nearest distance in eight directions, from the lidar. Backward it is not known."""
        return await run(session.look_around)

    @server.tool(annotations=MOVES)
    async def request_control(reason: Annotated[str, Field(min_length=1, max_length=200)]) -> str:
        """Asks the owner for permission to move the robot, on every open page. Waits up to 60 seconds for the answer.

        reason: what you want to do, in words the owner understands. It is shown to the owner."""
        return await or_else(lambda: session.request_control(reason), session.hang_up)

    @server.tool(annotations=MOVES)
    async def move(
        forward: Speed = 0,
        left: Speed = 0,
        turn: Speed = 0,
        seconds: Duration = None,
        meters: Amount = None,
        degrees: Amount = None,
        steps: Steps = None,
        gait: Literal["wave", "ripple", "tripod"] | None = None,
    ) -> str:
        """Walks for at most 10 seconds, after a sound, and returns when the robot stands still. It must stand first.

        forward, left: meters a second; backward and right are negative. 0.1 is usual; what is too fast is reduced.
        turn: degrees a second, to the left; 15 is usual.
        Then one end: seconds, 2 if none is given; meters, the way; degrees, the angle turned; or steps, in each of
        which every leg moves once. meters needs forward or left, degrees needs turn. All are above 0. With meters or
        degrees and no gait it walks at most about 0.1 forward and 0.07 to the side, to get there on a carpet too.
        gait: leave it out, and the robot chooses as fits the speed. wave: one foot in the air at a time, steady, at
        most 0.03 forward. ripple: two feet, at most 0.08. tripod: three feet, the fastest.
        The answer says how far it came, and whether that was measured with the lidar or calculated from the legs."""
        return await or_else(
            lambda: session.move(forward, left, turn, seconds, meters, degrees, steps, gait), session.release_control
        )

    @server.tool(annotations=MOVES)
    async def posture(to: Literal["stand", "lie_down"]) -> str:
        """Stands up or lies down. After lying down the motors are off and the permission has ended."""
        return await or_else(lambda: session.posture(to), session.release_control)

    @server.tool(annotations=ENDS)
    async def shut_down() -> str:
        """Lays the robot down and shuts its computer down. Use it only when a person asks you to turn the robot off,
        never on your own, and not to end a task or a fault. Needs control, as moving does.

        Only somebody at the robot can turn it on again. When it cannot lie down, as after a stop, nothing is shut
        down, and the answer says why."""
        return await or_else(session.shut_down, session.release_control)

    @server.tool(annotations=MOVES)
    async def release_control() -> str:
        """Gives control back when you are done moving."""
        return await run(session.release_control)

    @server.tool(annotations=MOVES)
    async def stop(reason: Annotated[str, BeforeValidator(str)] = "") -> str:  # no reason is refused
        """Stops the robot now, whoever moves it. Needs no permission. Only a person can clear the stop."""
        return await run(lambda: session.stop(reason))

    return server
