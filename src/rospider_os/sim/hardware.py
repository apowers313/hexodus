"""What hangs on the computer's ports, in real time: board, lidar and camera, and the faults they can have."""

import contextlib
import fcntl
import os
import select
import struct
import sys
import termios
import threading
import tty
from collections.abc import Callable
from math import radians
from pathlib import Path

from hexodus.wire import clock
from rospider_os.robotfile import RobotFile
from rospider_os.settings import Joined
from rospider_os.sim.board import Board
from rospider_os.sim.body import ROOM, TOOTH, Body

UNREAD = 2000  # bytes that nobody fetches; older reports are thrown away, as a closed port would
REPLUGGED = 0.01  # longest sleep, so that a fault or a button counts soon


OF_ONE_SERVO = {
    "servo-silent": "a servo neither answers nor obeys",
    "servo-hot": "a servo warms by 3 C a second to the temperature at which the robot must lie down",
    "servo-exchanged": "a servo with another stored offset",
    "joint-blocked": "something holds a joint where it is",
    "cable-short": "a cable holds a joint 10 degrees before its upper limit, or where it is, if that is farther",
    "horn-off": "a servo is mounted one tooth (14 degrees) off. Begin it before the robot moves",
}
FAULTS = OF_ONE_SERVO | {
    "packets-damaged": "one packet in a hundred is damaged, in both directions",
    "packets-lost": "one packet in a hundred vanishes, in both directions",
    "board-silent": "the board's program hangs",
    "board-reset": "the board starts anew, once",
    "port-gone": "the USB cable of the board is pulled",
    "supply-off": "the servos have no power",
    "battery-low": "0.2 V below the voltage at which the robot must lie down",
    "battery-dip": "1 V below that voltage for 2 seconds",
    "tilt-silent": "the motion sensor sends nothing",
    "tilted": "the ground tilts by 40 degrees to one side",
    "lifted": "somebody holds the robot in the air",
    "carpet": "on this floor the robot comes three quarters of its way, or less, and turns left while it walks",
    "lidar-silent": "the lidar sends nothing",
    "camera-missing": "the plug of the camera is pulled",
}


class Port:
    """A pseudo terminal behind a link with a fixed name, like the names in /dev/rospider."""

    def __init__(self, link: Path) -> None:
        self._link = link
        self.fd, self._other = os.openpty()
        tty.setraw(self._other)
        os.set_blocking(self.fd, False)
        # Our own hand on the other end keeps the port alive while the program that uses it is restarted.
        new = link.with_name(link.name + ".new")
        new.unlink(missing_ok=True)
        new.symlink_to(os.ttyname(self._other))
        new.replace(link)

    def read(self) -> bytes:
        try:
            return os.read(self.fd, 65536)
        except BlockingIOError:
            return b""

    def write(self, data: bytes) -> None:
        unread = struct.unpack("i", fcntl.ioctl(self._other, termios.FIONREAD, bytes(4)))[0]
        if unread > UNREAD:
            termios.tcflush(self._other, termios.TCIFLUSH)
        with contextlib.suppress(BlockingIOError):
            os.write(self.fd, data)

    def forget_owner(self) -> None:
        """A program that took the port for itself alone and was killed no longer has it."""
        fcntl.ioctl(self._other, termios.TIOCNXCL)

    def close(self) -> None:
        self._link.unlink(missing_ok=True)
        os.close(self.fd)
        os.close(self._other)


class Hardware:
    """Runs in a thread of its own. `lock` protects board and body; take it for anything but the methods here."""

    def __init__(self, robot: RobotFile, urdf: str, joined: Joined, folder: Path, *, physics: bool = True) -> None:
        zero = [joined.joint[j.name].zero for j in robot.joint]
        self.lock = threading.RLock()
        self.late = 0.0  # seconds: the longest time this computer came too late
        self.body: Body
        self._folder = folder
        self.robot = robot
        self._later: list[tuple[float, Callable[[], None]]] = []
        self._end = threading.Event()
        self.broken: BaseException | None = None  # a mistake of the simulator's own; then nothing moves any more
        self._battery_low = self._battery_dips = False
        self.lidar = self.camera = None
        if physics:
            # MuJoCo is needed for this alone, so that everything else runs without it.
            from rospider_os.sim.camera import Camera
            from rospider_os.sim.lidar import Lidar
            from rospider_os.sim.world import World

            world = World(robot, urdf, zero, clock.now())
            self.body = world
            for sensor in robot.sensor:
                if "scan" in sensor.kinds:
                    self.lidar = Lidar(world, sensor)
                elif "color" in sensor.kinds:
                    self.camera = Camera(world, sensor.name, folder, sensor.rate, self.lock)
        else:
            self.body = Body(robot, zero, clock.now())
        self.board = Board(robot, self.body, joined)
        self._board_port: Port | None = Port(self.board_path)
        self._lidar_port = Port(self.lidar_path) if self.lidar else None
        self._thread = threading.Thread(target=self._run, name="hardware", daemon=True)

    @property
    def board_path(self) -> Path:
        """What the guard gets as --port."""
        return self._folder / "board"

    @property
    def lidar_path(self) -> Path:
        return self._folder / "lidar"

    @property
    def thread(self) -> int | None:
        """Its number for the system, once it runs."""
        return self._thread.native_id

    def start(self) -> None:
        self._thread.start()
        if self.camera:
            self.camera.start()

    def close(self) -> None:
        self._end.set()
        if self._thread.is_alive():
            self._thread.join()
            if self.camera:
                self.camera.close()
        for port in (self._board_port, self._lidar_port):
            if port:
                port.close()
        self.check_alive()

    def check_alive(self) -> None:
        if self.broken:
            raise RuntimeError(
                f"the simulated hardware stopped with a mistake of its own: {self.broken!r}"
            ) from self.broken

    def _run(self) -> None:
        sys.setswitchinterval(0.0005)  # other threads of this program must not hold up the wire
        until = clock.now()
        try:
            while not self._end.is_set():
                with self.lock:
                    # After the lock, because whoever holds it too long stops the wire as well.
                    self.late = max(self.late, clock.now() - until)
                    self._step()
                    due = self.board.next()
                    if self.lidar:
                        due = min(due, self.lidar.next())
                    fds = [self._board_port.fd] if self._board_port else []
                until = min(due, clock.now() + REPLUGGED)
                select.select(fds, [], [], max(0.0, until - clock.now()))
        except BaseException as problem:
            self.broken = problem

    def _step(self) -> None:
        now = clock.now()
        for entry in [e for e in self._later if e[0] <= now]:
            self._later.remove(entry)
            entry[1]()
        received = self.board.run(now)
        if self._board_port:
            if received:
                self._board_port.write(received)
            self.board.feed(self._board_port.read())
            self._board_port.forget_owner()
        if self.lidar and self._lidar_port:
            if packets := self.lidar.run(now):
                self._lidar_port.write(packets)
            self._lidar_port.forget_owner()

    # ---------------------------------------------------------------- hands of a person at the robot

    def press(self, button: int, seconds: float = 0.1) -> None:
        with self.lock:
            self.board.press(button, seconds)

    def angle(self, joint: str) -> float:
        with self.lock:
            return float(self.body.servos.angle[self.body.servos.names.index(joint)])

    def fault(self, name: str, joint: str = "") -> None:
        """Begins a fault of FAULTS. Raises ValueError for a name or a joint that does not exist."""
        self._change(name, joint, True)

    def clear(self, name: str, joint: str = "") -> None:
        self._change(name, joint, False)

    def check(self, name: str, joint: str = "") -> int:
        """The joint's place in the robot file; the first one when none is named. Raises ValueError."""
        names = self.body.servos.names
        if name not in FAULTS:
            raise ValueError(f"There is no fault {name!r}. There are: {', '.join(FAULTS)}")
        if joint and name not in OF_ONE_SERVO:
            raise ValueError(f"The fault {name} takes no joint")
        if joint and joint not in names:
            raise ValueError(f"{joint!r} is not a joint of this robot. There are: {', '.join(names)}")
        return names.index(joint) if joint else 0

    def _change(self, name: str, joint: str, on: bool) -> None:
        i = self.check(name, joint)
        with self.lock:
            if self._thread.is_alive():
                self._step()  # it happens now, also when that thread is late
            self._apply(name, i, on)

    def _apply(self, name: str, i: int, on: bool) -> None:
        board, servos = self.board, self.body.servos
        match name:
            case "servo-silent":
                servos.silent[i] = on
            case "servo-hot":
                limits = self.robot.joint[i].temperature
                hot = limits.lie_down + 1 if limits else float(servos.switch_off[i]) + 1
                servos.heated_to[i] = hot if on else ROOM + 5
            case "servo-exchanged":
                servos.offset[i] += 9 if on else -9
            case "joint-blocked":
                servos.blocked[i] = on
            case "cable-short":
                servos.tie(i, self.robot.joint[i].limits[1] - radians(10) if on else None)
            case "horn-off":
                servos.mount(i, TOOTH if on else -TOOTH)
            case "lifted":
                self.body.lifted = on
            case "packets-damaged":
                board.damaged = 0.01 if on else 0.0
            case "packets-lost":
                board.lost = 0.01 if on else 0.0
            case "board-silent" if on:
                board.hang()
            case "board-silent" | "board-reset":
                if on or board.hung:
                    board.reset()
            case "port-gone":
                self.plug(not on)
            case "supply-off":
                board.switch(not on)
            case "battery-low":
                self._battery_low = on
                self._set_battery()
            case "battery-dip":
                self._battery_dips = on
                self._set_battery()
                if on:
                    self._later.append((clock.now() + 2.0, lambda: self._apply(name, i, False)))
            case "tilt-silent":
                board.motion_sensor_works = not on
            case "tilted":
                self.body.tilt = (radians(40), 0.0) if on else (0.0, 0.0)
            case "carpet":
                self.body.carpet = on
            case "lidar-silent":
                if self.lidar:
                    self.lidar.works = not on
            case _:
                if self.camera:
                    self.camera.work(not on)

    def _set_battery(self) -> None:
        lowest = next((p.lie_down for p in self.robot.power.values() if p.lie_down), 9.6)  # there it must lie down
        self.board.battery = (
            lowest - 1 if self._battery_dips else lowest - 0.2 if self._battery_low else self.board.full
        )

    def plug(self, on: bool) -> None:
        """The USB cable of the board."""
        with self.lock:
            if on and not self._board_port:
                self._board_port = Port(self.board_path)
            elif not on and self._board_port:
                self._board_port.close()
                self._board_port = None
