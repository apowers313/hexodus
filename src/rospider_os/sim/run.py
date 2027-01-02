"""A whole robot in one folder: the real programs, and simulated hardware on their ports."""

import base64
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from pathlib import Path
from types import TracebackType
from typing import Any, Self, cast

from hexodus.wire import clock
from hexodus.wire.lines import BlockingLines, LineTooLong
from rospider_os import paths, robotfile, settings
from rospider_os.robotfile import RobotFile
from rospider_os.settings import CalibrationFile, JointCalibration, Tilt
from rospider_os.sim.board import REST_ACCELERATION, REST_TURN
from rospider_os.sim.body import GRAVITY, stored_offset
from rospider_os.sim.hardware import Hardware
from rospider_os.tomlfile import TomlFile

BOARD = "laptop"
AGAIN = 0.2  # seconds until a program that ended by itself is started again, as systemd does
GIVE_UP = 10  # starts without success in a row; then the program stays away
LONG = 5.0  # seconds: a program that ran this long was a success
LIE_DOWN = 20.0  # seconds that the guard may take to lie down and end
GAIT = "own"  # the name that a gait given with --gait gets in the settings
ROOM = 1 << 20  # bytes: what the folder of the sockets may come to need
ALIVE = "alive"  # a file in the folder of the sockets, locked as long as its simulator runs
NOT_COUNTED = "A failure on a computer so late does not count: repeat the test."
ZEROS = (0.004, -0.007, 0.002, 0.009, -0.003)  # radians: no two servos are mounted alike


class SimulationFailed(Exception):
    """The guard did something it must never do, or a program could not run."""


class ComputerTooLate(SimulationFailed):
    """The run failed, and this computer was late by more than a round. That may be why: repeat it (section 17)."""


class Program:
    """One of the robot's programs, started again when it ends by itself."""

    def __init__(self, name: str, command: list[str], env: dict[str, str], log: Path) -> None:
        self.name, self.log = name, log
        self._command, self._env = command, env
        self._process: subprocess.Popen[bytes] | None = None
        self._since = self._ended = float("-inf")
        self._failures = 0
        self._lock = threading.Lock()  # the supervisor starts, another thread ends
        self.starts = 0
        self.finished = False  # it ended with success, or could not be kept running
        self.failed = False
        self.crashes = 0

    @property
    def pid(self) -> int | None:
        return self._process.pid if self._process and self._process.poll() is None else None

    @property
    def in_trouble(self) -> bool:
        """It ended by its own mistake, and has not run well since."""
        with self._lock:
            return self._failures > 0 and not (self.pid and clock.now() - self._since > LONG)

    def last_words(self) -> str:
        """The end of its log."""
        text = self.log.read_text(encoding="utf-8", errors="replace").strip() if self.log.exists() else ""
        return f"--- {self.name}\n" + "\n".join(text.splitlines()[-15:]) if text else ""

    def look(self) -> None:
        """Starts it when it does not run."""
        with self._lock:
            self._look(clock.now())

    def _look(self, now: float) -> None:
        if self.finished or self.pid:
            return
        if self._process:
            code, self._process = self._process.returncode, None
            self._ended = now
            if code == -signal.SIGKILL:  # somebody else's doing: a test, or the computer
                return
            if code == 0:
                self.finished = True
                return
            self.crashes += 1
            self._failures = 0 if now - self._since > LONG else self._failures + 1
            self.finished = self.failed = self._failures >= GIVE_UP
        elif now - self._ended >= AGAIN:
            self._start()

    def _start(self) -> None:
        # When the simulator is killed, its programs must not live on without a robot.
        wrapper = ["setpriv", "--pdeathsig", "KILL"] if shutil.which("setpriv") else []
        with self.log.open("ab") as log:
            self._process = subprocess.Popen(
                wrapper + self._command,
                env=self._env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,  # Ctrl-C is for the simulator, which ends them in order
            )
        self._since = clock.now()
        self.starts += 1

    def end(self, seconds: float) -> None:
        """Asks it to end, and ends it after that time."""
        with self._lock:
            self.finished, self._failures = True, 0
            process = self._process
        if not process:
            return
        if seconds > 0:
            process.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(seconds)
        process.kill()
        process.wait()


class Queue:
    """How long processes or threads had something to do and this computer no processor for them."""

    def __init__(self) -> None:
        self._before: dict[int, float] = {}

    def longest(self, numbers: list[int | None]) -> float:
        """Seconds since the last call, for the one that waited longest. One that is new counts from now on."""
        now: dict[int, float] = {}
        for number in filter(None, numbers):
            with contextlib.suppress(OSError, IndexError):  # it has ended; or a kernel that does not tell
                text = Path(f"/proc/{number}/schedstat").read_text(encoding="ascii")
                now[number] = int(text.split()[1]) / 1e9
        before, self._before = self._before, now
        return max((seconds - before[number] for number, seconds in now.items() if number in before), default=0.0)


class Witness(threading.Thread):
    """Listens on watch.sock, so that the judge knows what the guard believes."""

    def __init__(self, path: Path, hardware: Hardware) -> None:
        super().__init__(name="witness", daemon=True)
        self._path, self._hardware = path, hardware
        self._ending = threading.Event()
        self.state: dict[str, Any] = {}
        self.events: list[dict[str, Any]] = []

    def run(self) -> None:
        while not self._ending.wait(0.05):
            with contextlib.suppress(OSError, LineTooLong):
                self._listen()

    def _listen(self) -> None:
        lines = BlockingLines(self._path)
        try:
            lines.send(b'{"t":"hello","v":1,"name":"simulator"}\n')
            ending = False
            while not ending:
                ending = self._ending.is_set()  # then once more, for what was said before the end
                for line in lines.wait(0.0 if ending else 0.1):
                    self._take(json.loads(line))
        finally:
            lines.close()

    def _take(self, message: dict[str, Any]) -> None:
        status = message.get("status") if message["t"] == "state" else None
        if message["t"] == "state":
            self.state = message
        elif message["t"] == "event":
            self.events.append(message)
            status = "armed" if message["what"] == "armed" else None
        if status:
            with self._hardware.lock:
                self._hardware.board.judge.guard_is(message["now"], status, message.get("supply", ""))

    def close(self) -> None:
        self._ending.set()
        self.join()


def hold_port() -> socket.socket:
    """Takes a free one between 9000 and 9999. While this socket is open no other simulator takes it, and only a program
    that allows a shared address, as the web program does, can listen there."""
    for port in secrets.SystemRandom().sample(range(9000, 10000), 1000):
        holder = socket.socket()
        try:
            holder.bind(("127.0.0.1", port))
            holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # afterward: bind must fail on a shared one
            return holder
        except OSError:
            holder.close()
    raise SimulationFailed("No port between 9000 and 9999 is free")


def _sweep(memory: Path) -> None:
    """Removes what simulators left in memory that were killed."""
    for note in memory.glob(f"rospider-*/{ALIVE}"):
        with contextlib.suppress(OSError), note.open() as file:
            if time.time() - note.stat().st_mtime > 60:  # a younger one may be about to lock it
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)  # BlockingIOError: it runs
                shutil.rmtree(note.parent, ignore_errors=True)


def _program(data: dict[str, Any]) -> object:
    motion = data.get("motion")
    return cast("dict[str, Any]", motion).get("program") if isinstance(motion, dict) else None


def _with_own_gait(path: Path, file: TomlFile) -> str:
    """The same text with another motion.program."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    program = f'program = "{GAIT}"'
    if line := file.lines.get(("motion", "program")):
        lines[line - 1] = program
    elif line := file.lines.get(("motion",)):
        lines.insert(line, program)
    else:
        lines += ["", "[motion]", program]
    text = "\n".join(lines) + "\n"
    with contextlib.suppress(tomllib.TOMLDecodeError):
        new = tomllib.loads(text)
        if _program(new) == GAIT and new.keys() == file.data.keys() | {"motion"}:
            return text
    raise SimulationFailed(f"{path}: write {program} under [motion] yourself; it is written in a way we cannot change")


class Simulation:
    """with Simulation() as robot: ... Raises SimulationFailed at the end when a target broke a rule.

    robot:    a name of the release, or the path of a robot.toml with a robot.urdf beside it
    gait:     folder of an own gait
    physics:  False: servos alone, without weight, lidar and camera. Faster to start
    owner:    more lines for the owner's settings (robot.toml) of a new folder
    folder:   where everything lies; settings and calibration that it holds already are used. Without it a new one,
              which is deleted when all went well
    programs: which of them to start. Without it all that exist
    """

    def __init__(
        self,
        robot: str | Path = "rospider",
        *,
        gait: Path | None = None,
        physics: bool = True,
        owner: str = "",
        folder: Path | None = None,
        programs: set[str] | None = None,
    ) -> None:
        self.folder = folder.resolve() if folder else Path(tempfile.mkdtemp(prefix="rospider-"))
        # Sockets and joined settings, as /run/rospider: in memory, so that a busy disk does not hold up the guard.
        # And short, because the path of a socket has at most 107 characters.
        memory = Path("/dev/shm")
        _sweep(memory)
        if not os.access(memory, os.W_OK) or shutil.disk_usage(memory).free < ROOM:
            memory = Path(tempfile.gettempdir())
            _sweep(memory)
        self.run = Path(tempfile.mkdtemp(prefix="rospider-", dir=memory))
        self._alive = (self.run / ALIVE).open("w")
        fcntl.flock(self._alive, fcntl.LOCK_EX)
        self._temporary = folder is None
        self.key, self.assistant_key = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        self.password = secrets.token_urlsafe(12)
        self._port = hold_port()
        self.port: int = self._port.getsockname()[1]
        self._closed = False
        self._ending = threading.Event()
        self.env = self._environment()
        try:
            self.robot = self._prepare(robot, gait, owner)
            self.joined = settings.load_joined(self.run / "settings/settings.json")
            urdf = (self._robot_dir / "robot.urdf").read_text(encoding="utf-8")
            guard = str(paths.guard_program()) if programs is None or "guard" in programs else ""
            self.hardware = Hardware(self.robot, urdf, self.joined, self.run, physics=physics)
        except BaseException:
            self._tidy()
            raise
        self.board, self.judge = self.hardware.board, self.hardware.board.judge
        self.witness = Witness(self.run / "guard/watch.sock", self.hardware)
        self.programs = {
            name: Program(name, command, self.env, self.logs / f"{name}.log")
            for name, command in self._commands(guard, physics).items()
            if programs is None or name in programs
        }
        self._queue = Queue()
        self._supervisor = threading.Thread(target=self._supervise, name="supervisor", daemon=True)

    # ---------------------------------------------------------------- before the start

    @property
    def logs(self) -> Path:
        return self.folder / "logs"

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _environment(self) -> dict[str, str]:
        """What a program of the robot, a client or a test needs to find this robot."""
        search = [str(paths.PACKAGE.parent), os.environ.get("PYTHONPATH", "")]
        return os.environ | {
            "HEXODUS_RUN": str(self.run),
            "HEXODUS_ETC": str(self.folder / "etc"),
            "HEXODUS_VAR": str(self.folder / "var"),
            "HEXODUS_ROBOTS": str(self.folder / "robots"),
            "HEXODUS_ADDRESS": self.address,
            "HEXODUS_KEY": self.key,
            "PYTHONPATH": os.pathsep.join(filter(None, search)),
        }

    def _write_settings(self, path: Path, robot: RobotFile, *, own_gait: bool, owner: str) -> None:
        """What the owner wrote into a folder used before stays; only the gait may change."""
        if not path.exists():
            lines = ["format = 1", f'robot = "{robot.name}"', f'board = "{BOARD}"']
            lines.append(f'power = "{next(iter(robot.power))}"')
            if own_gait:
                lines += ["[motion]", f'program = "{GAIT}"']
            path.write_text("\n".join([*lines, owner]) + "\n", encoding="utf-8")
            return
        if owner:
            raise ValueError(f"{path} exists already: write further settings into it")
        file = TomlFile(path)
        if (name := file.data.get("robot")) != robot.name:
            raise SimulationFailed(f"{self.folder} belongs to the robot {name!r}, not to {robot.name!r}. Take another.")
        if own_gait and _program(file.data) != GAIT:
            path.write_text(_with_own_gait(path, file), encoding="utf-8")

    def _prepare(self, given: str | Path, gait: Path | None, owner: str) -> RobotFile:
        """The files that the robot's card holds after setup and calibration."""
        if gait and not (gait / "__init__.py").is_file():
            raise FileNotFoundError(f"{gait} is not a gait: it has no __init__.py with a class Body")
        for name in ("etc", "var/web", "robots", "logs"):
            (self.folder / name).mkdir(parents=True, exist_ok=True)
        if isinstance(given, Path):
            robot = robotfile.load(given)
            self._robot_dir = self.folder / "robots" / robot.name
            self._robot_dir.mkdir(exist_ok=True)
            shutil.copy(given, self._robot_dir / "robot.toml")
            urdf = given.with_name("robot.urdf").read_text(encoding="utf-8")
            (self._robot_dir / "robot.urdf").write_text(urdf, encoding="utf-8")
            (self._robot_dir / "robot.json").write_text(robotfile.as_json(robot, urdf), encoding="utf-8")
        else:
            robot = robotfile.load_robot(given)
            self._robot_dir = paths.robot_dir(given)

        etc = self.folder / "etc"
        self._write_settings(etc / "robot.toml", robot, own_gait=bool(gait), owner=owner)
        if gait:
            shutil.rmtree(etc / "gaits" / GAIT, ignore_errors=True)
            shutil.copytree(gait, etc / "gaits" / GAIT, ignore=shutil.ignore_patterns("__pycache__"))
        self._write_keys(etc / "secrets")
        (self.run / "setup.json").write_text('{"format":1,"page":false,"ok":true,"message":""}\n', encoding="utf-8")
        self._calibrate(robot)
        self._join()
        return robot

    def _write_keys(self, folder: Path) -> None:
        (folder / "web").mkdir(parents=True, exist_ok=True)
        salt = os.urandom(16)
        found = hashlib.scrypt(
            self.password.encode(), salt=salt, n=16384, r=8, p=5, dklen=32, maxmem=64 * 1024 * 1024
        )  # section 13.3 fixes these numbers
        line = "$".join(["scrypt", "16384", "8", "5", *(base64.b64encode(b).decode() for b in (salt, found))])
        keys = {"program-key": self.key, "assistant-key": self.assistant_key}
        hashes = {name: hashlib.sha256(key.encode()).hexdigest() for name, key in keys.items()}
        for name, text in ({"password": line} | hashes).items():
            path = folder / "web" / name
            path.touch(0o600)
            path.write_text(text + "\n", encoding="ascii")

    def _calibrate(self, robot: RobotFile) -> None:
        """The robot is delivered calibrated: full ranges, and the small errors that a calibration finds."""
        if (self.folder / "var/web/calibration.toml").exists():
            return  # a folder used before: its robot stays the same
        measured = CalibrationFile(
            format=1,
            joint={
                joint.name: JointCalibration(
                    range=joint.limits,
                    zero=max(-joint.zero_within, min(joint.zero_within, ZEROS[i % len(ZEROS)])),
                    offset=stored_offset(i),
                )
                for i, joint in enumerate(robot.joint)
            },
            tilt=Tilt(
                acceleration=(REST_ACCELERATION[0], REST_ACCELERATION[1], REST_ACCELERATION[2] + GRAVITY),
                turn=REST_TURN,
            ),
        )
        text = settings.calibration_text(measured)
        (self.folder / "var/web/calibration.toml").write_text(text, encoding="utf-8")

    def _join(self) -> None:
        command = [sys.executable, "-m", "rospider_os.settings", "join"]
        done = subprocess.run(command, env=self.env, capture_output=True, text=True, check=False)
        if done.returncode or done.stderr:
            raise SimulationFailed(f"The settings were refused:\n{done.stderr.strip()}")

    def _commands(self, guard: str, physics: bool) -> dict[str, list[str]]:
        files = ["--robot", str(self._robot_dir / "robot.json"), "--settings", str(self.run / "settings/settings.json")]
        found: dict[str, list[str]] = {}
        found["guard"] = [guard, *files, "--run", str(self.run / "guard"), "--port", str(self.hardware.board_path)]
        python = {"motion": [], "web": ["--loopback", str(self.port)], "recorder": []}
        kinds = {kind for sensor in self.robot.sensor for kind in sensor.kinds} if physics else set[str]()
        if "scan" in kinds:
            python["lidar"] = ["--port", str(self.hardware.lidar_path)]
        for name, more in python.items():
            if importlib.util.find_spec(f"rospider_os.{name}.__main__"):
                found[name] = [sys.executable, "-m", f"rospider_os.{name}", *more]
        if "color" in kinds:
            built = [paths.PACKAGE / "bin/rospider-camera", paths.TREE / "build/dev/camera/rospider-camera"]
            program = next((str(p) for p in built if p.is_file()), None)
            name = next(s.socket for s in self.robot.sensor if "color" in s.kinds)
            camera = self.run / "sensors" / Path(name).stem
            found["camera"] = (
                [program, "--source", "simulated", *files, "--run", str(camera), "--path", str(self.run)]
                if program
                else [sys.executable, "-m", "rospider_os.sim.pictures"]
            )
        return found

    # ---------------------------------------------------------------- while it runs

    def start(self) -> None:
        self.hardware.start()
        self.witness.start()
        self._supervisor.start()

    def _supervise(self) -> None:
        # They are started from this thread, because they are killed when the thread that started them ends.
        while not self._ending.wait(0.05):
            if self.hardware.broken:  # nobody shall wait for a robot that is dead
                for program in self.programs.values():
                    program.end(0)
                return
            for program in self.programs.values():
                program.look()
            waited = self._queue.longest([self.hardware.thread, *(program.pid for program in self.programs.values())])
            with self.hardware.lock:
                self.hardware.late = max(self.hardware.late, waited)

    def wait(self, seconds: float = 60.0) -> None:
        """Until the guard knows its robot and the web program listens. Raises SimulationFailed."""
        until = clock.now() + seconds
        while not self._ready():
            self.hardware.check_alive()
            failed = [p for p in self.programs.values() if p.failed]
            if failed or clock.now() > until:
                names = ", ".join(p.name for p in failed) or "The robot"
                raise SimulationFailed(f"{names} did not start.\n{self.last_words(failed or None)}")
            self._ending.wait(0.05)

    def _ready(self) -> bool:
        if "guard" in self.programs and self.witness.state.get("status", "not_known") == "not_known":
            return False
        if "web" in self.programs:
            with socket.socket() as probe:
                return probe.connect_ex(("127.0.0.1", self.port)) == 0
        return True

    def last_words(self, programs: list[Program] | None = None) -> str:
        """The end of the logs."""
        return "\n".join(filter(None, (p.last_words() for p in programs or self.programs.values())))

    def kill(self, name: str) -> None:
        """Ends one program without warning. It is started again."""
        if pid := self.programs[name].pid:
            os.kill(pid, signal.SIGKILL)

    # ---------------------------------------------------------------- the end

    def close(self, *, orderly: bool = False) -> None:
        """orderly: as when the computer shuts down. The guard lies down first. Raises SimulationFailed."""
        if self._closed:
            return
        troubled = [p for p in self.programs.values() if p.in_trouble]
        self._stop(orderly)
        found = [f"Logs: {self.logs}"]
        if self.judge.violations:
            found.append("The guard broke a rule:")
            found += [f"  {v.time:.3f} {v.text}" for v in self.judge.violations]
        if troubled:
            names = ", ".join(p.name for p in troubled)
            found.append(f"Ended by a mistake of its own: {names}\n{self.last_words(troubled)}")
        if len(found) == 1:
            self._tidy()  # also when this computer was late: all has held in spite of it
        elif self._excused(troubled):
            raise ComputerTooLate("\n".join([self._lateness(), NOT_COUNTED, *found]))
        else:
            raise SimulationFailed("\n".join(found))

    @property
    def too_late(self) -> bool:
        return self.hardware.late > self.robot.round_seconds

    def _excused(self, troubled: list[Program]) -> bool:
        """Whether a failure of this run may come from the delay alone. Not when a program ended by its own mistake, nor
        when a target broke a limit whenever it arrived."""
        return self.too_late and not troubled and not any(v.certain for v in self.judge.violations)

    def _lateness(self) -> str:
        rounds = self.witness.state.get("counters", {}).get("longest_round_us", 0) / 1000
        return (
            f"This computer was late by up to {self.hardware.late * 1000:.0f} ms; longest round of the guard: "
            f"{rounds:.0f} ms."
        )

    def abandon(self) -> None:
        """Ends what still runs, without a judgment. The logs stay."""
        if not self._closed:
            self._stop(False)

    def _stop(self, orderly: bool) -> None:
        self._closed = True
        rest = list(self.programs.values())
        if guard := self.programs.get("guard"):
            guard.end(LIE_DOWN if orderly else 0)
        for program in rest:
            program.end(5.0 if orderly else 0)
        self._ending.set()
        if self._supervisor.is_alive():
            self._supervisor.join()
        if self.witness.is_alive():
            self.witness.close()
        self.judge.settle()
        try:
            self.hardware.close()
        finally:
            self._port.close()
            self._alive.close()
            shutil.rmtree(self.run, ignore_errors=True)

    def _tidy(self) -> None:
        self._port.close()
        self._alive.close()
        shutil.rmtree(self.run, ignore_errors=True)
        if self._temporary:
            shutil.rmtree(self.folder, ignore_errors=True)

    def __enter__(self) -> Self:
        self.start()
        try:
            self.wait()
        except BaseException as problem:
            self._explain(problem)
            raise
        return self

    def __exit__(
        self, kind: type[BaseException] | None, problem: BaseException | None, _: TracebackType | None
    ) -> None:
        if problem:  # what the test found comes first; the judge adds to it
            self._explain(problem)
        else:
            self.close()

    def _explain(self, problem: BaseException) -> None:
        """Ends the run and adds what it knows. Raises ComputerTooLate when the problem proves nothing."""
        excused = self._excused([p for p in self.programs.values() if p.in_trouble])
        self.abandon()
        excused = excused and self._excused([])  # the judge has judged the end, too
        problem.add_note(f"Logs of the simulated robot: {self.logs}")
        problem.add_note(self._lateness())
        for violation in self.judge.violations:
            problem.add_note(f"The guard broke a rule: {violation.text}")
        if excused and not isinstance(problem, (KeyboardInterrupt, SystemExit)):
            raise ComputerTooLate(f"{self._lateness()}\n{NOT_COUNTED}") from problem
