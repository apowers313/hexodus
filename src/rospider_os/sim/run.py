"""A whole robot in one folder: the real programs, and simulated hardware on their ports."""

import base64
import contextlib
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
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from rospider_os import clock, paths, robotfile, settings
from rospider_os.robotfile import RobotFile
from rospider_os.settings import CalibrationFile, JointCalibration, Tilt
from rospider_os.sim.board import REST_ACCELERATION, REST_TURN
from rospider_os.sim.body import GRAVITY, stored_offset
from rospider_os.sim.hardware import Hardware
from rospider_os.transport import BlockingLines, LineTooLong

BOARD = "laptop"
AGAIN = 0.2  # seconds until a program that ended by itself is started again, as systemd does
GIVE_UP = 10  # starts without success in a row; then the program stays away
LONG = 5.0  # seconds: a program that ran this long was a success
LIE_DOWN = 20.0  # seconds that the guard may take to lie down and end
ZEROS = (0.004, -0.007, 0.002, 0.009, -0.003)  # radians: no two servos are mounted alike


class SimulationFailed(Exception):
    """The guard did something it must never do, or a program could not run."""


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

    @property
    def pid(self) -> int | None:
        return self._process.pid if self._process and self._process.poll() is None else None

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
            self._failures = 0 if now - self._since > LONG else self._failures + 1
            self.failed = self._failures >= GIVE_UP
            self.finished = code == 0 or self.failed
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
            self.finished = True
            process = self._process
        if not process:
            return
        if seconds > 0:
            process.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(seconds)
        process.kill()
        process.wait()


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
            while not self._ending.is_set():
                for line in lines.wait(0.1):
                    self._take(json.loads(line))
        finally:
            lines.close()

    def _take(self, message: dict[str, Any]) -> None:
        status = message.get("status") if message["t"] == "state" else None
        if message["t"] == "state":
            self.state = message
        elif message["t"] == "event":
            self.events.append(message)
            status = "ready" if message["what"] == "armed" else None
        if status:
            with self._hardware.lock:
                self._hardware.board.judge.guard_is(clock.now(), status)

    def close(self) -> None:
        self._ending.set()
        self.join()


def free_port() -> int:
    """A free one between 9000 and 9999."""
    for port in secrets.SystemRandom().sample(range(9000, 10000), 1000):
        with socket.socket() as probe, contextlib.suppress(OSError):
            probe.bind(("127.0.0.1", port))
            return port
    raise SimulationFailed("No port between 9000 and 9999 is free")


class Simulation:
    """with Simulation() as robot: ... Raises SimulationFailed at the end when a target broke a rule.

    robot:    a name of the release, or the path of a robot.toml with a robot.urdf beside it
    gait:     folder of an own gait
    physics:  False: servos alone, without weight, lidar and camera. Faster to start
    owner:    more lines for the owner's settings (robot.toml)
    folder:   where everything lies. Without it a new one, which is deleted when all went well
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
        self.run = Path(tempfile.mkdtemp(prefix="rospider-", dir=memory if os.access(memory, os.W_OK) else None))
        self._temporary = folder is None
        self.key, self.password = secrets.token_urlsafe(24), secrets.token_urlsafe(12)
        self.port = free_port()
        self._closed = False
        self._ending = threading.Event()
        self.env = self._environment()
        try:
            self.robot = self._prepare(robot, gait, owner)
            self.joined = settings.load_joined(self.run / "settings.json")
            urdf = (self._robot_dir / "robot.urdf").read_text(encoding="utf-8")
            guard = str(paths.guard_program()) if programs is None or "guard" in programs else ""
            self.hardware = Hardware(self.robot, urdf, self.joined, self.run, physics=physics)
        except BaseException:
            self._tidy()
            raise
        self.board, self.judge = self.hardware.board, self.hardware.board.judge
        self.witness = Witness(self.run / "watch.sock", self.hardware)
        self.programs = {
            name: Program(name, command, self.env, self.logs / f"{name}.log")
            for name, command in self._commands(guard, physics).items()
            if programs is None or name in programs
        }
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
            "ROSPIDER_RUN": str(self.run),
            "ROSPIDER_ETC": str(self.folder / "etc"),
            "ROSPIDER_VAR": str(self.folder / "var"),
            "ROSPIDER_ROBOTS": str(self.folder / "robots"),
            "ROSPIDER_ADDRESS": self.address,
            "ROSPIDER_KEY": self.key,
            "PYTHONPATH": os.pathsep.join(filter(None, search)),
        }

    def _prepare(self, given: str | Path, gait: Path | None, owner: str) -> RobotFile:
        """The files that the robot's card holds after setup and calibration."""
        for name in ("etc", "var", "robots", "logs"):
            (self.folder / name).mkdir(parents=True, exist_ok=True)
        if isinstance(given, Path):
            robot = robotfile.load(given)
            self._robot_dir = self.folder / "robots" / robot.name
            self._robot_dir.mkdir(exist_ok=True)
            shutil.copy(given, self._robot_dir / "robot.toml")
            shutil.copy(given.with_name("robot.urdf"), self._robot_dir / "robot.urdf")
            (self._robot_dir / "robot.json").write_text(robotfile.as_json(robot), encoding="utf-8")
        else:
            robot = robotfile.load_robot(given)
            self._robot_dir = paths.robot_dir(given)

        etc = self.folder / "etc"
        lines = ["format = 1", f'robot = "{robot.name}"', f'board = "{BOARD}"', f'power = "{next(iter(robot.power))}"']
        if gait:
            if not (gait / "__init__.py").is_file():
                raise FileNotFoundError(f"{gait} is not a gait: it has no __init__.py with a class Body")
            name = "own"
            shutil.rmtree(etc / "gaits" / name, ignore_errors=True)
            shutil.copytree(gait, etc / "gaits" / name, ignore=shutil.ignore_patterns("__pycache__"))
            lines += ["[motion]", f'program = "{name}"']
        (etc / "robot.toml").write_text("\n".join([*lines, owner]) + "\n", encoding="utf-8")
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
        for name, text in (("password", line), ("program-key", hashlib.sha256(self.key.encode()).hexdigest())):
            path = folder / "web" / name
            path.touch(0o600)
            path.write_text(text + "\n", encoding="ascii")

    def _calibrate(self, robot: RobotFile) -> None:
        """The robot is delivered calibrated: full ranges, and the small errors that a calibration finds."""
        if (self.folder / "var/calibration.toml").exists():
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
        lines = ["format = 1"]
        for name, own in measured.joint.items():
            lines += [f"[joint.{name}]", f"range = {list(own.range)}", f"zero = {own.zero}", f"offset = {own.offset}"]
        if tilt := measured.tilt:
            lines += ["[tilt]", f"acceleration = {list(tilt.acceleration)}", f"turn = {list(tilt.turn)}"]
        (self.folder / "var/calibration.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _join(self) -> None:
        command = [sys.executable, "-m", "rospider_os.settings", "join"]
        done = subprocess.run(command, env=self.env, capture_output=True, text=True, check=False)
        if done.returncode or done.stderr:
            raise SimulationFailed(f"The settings were refused:\n{done.stderr.strip()}")

    def _commands(self, guard: str, physics: bool) -> dict[str, list[str]]:
        files = ["--robot", str(self._robot_dir / "robot.json"), "--settings", str(self.run / "settings.json")]
        files += ["--run", str(self.run)]
        found: dict[str, list[str]] = {}
        found["guard"] = [guard, *files, "--port", str(self.hardware.board_path)]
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
            found["camera"] = (
                [program, "--source", "simulated", *files]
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
            for program in self.programs.values():
                program.look()

    def wait(self, seconds: float = 20.0) -> None:
        """Until the guard knows its robot and the web program listens. Raises SimulationFailed."""
        until = clock.now() + seconds
        while not self._ready():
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
        said: list[str] = []
        for program in programs or self.programs.values():
            if program.log.exists() and (text := program.log.read_text(encoding="utf-8", errors="replace").strip()):
                said.append(f"--- {program.name}\n" + "\n".join(text.splitlines()[-15:]))
        return "\n".join(said)

    def kill(self, name: str) -> None:
        """Ends one program without warning. It is started again."""
        if pid := self.programs[name].pid:
            os.kill(pid, signal.SIGKILL)

    # ---------------------------------------------------------------- the end

    def close(self, *, orderly: bool = False) -> None:
        """orderly: as when the computer shuts down. The guard lies down first. Raises SimulationFailed."""
        if self._closed:
            return
        self._stop(orderly)
        if self.judge.violations:
            found = "\n".join(f"  {v.time:.3f} {v.text}" for v in self.judge.violations)
            raise SimulationFailed(f"The guard broke a rule. Logs: {self.logs}\n{found}")
        self._tidy()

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
        self.hardware.close()
        shutil.rmtree(self.run, ignore_errors=True)

    def _tidy(self) -> None:
        shutil.rmtree(self.run, ignore_errors=True)
        if self._temporary:
            shutil.rmtree(self.folder, ignore_errors=True)

    def __enter__(self) -> Self:
        self.start()
        try:
            self.wait()
        except BaseException:
            self.abandon()
            raise
        return self

    def __exit__(
        self, kind: type[BaseException] | None, problem: BaseException | None, _: TracebackType | None
    ) -> None:
        if problem:  # what the test found comes first; the judge adds to it
            problem.add_note(f"Logs of the simulated robot: {self.logs}")
            rounds = self.witness.state.get("counters", {}).get("longest_round_us", 0) / 1000
            problem.add_note(
                f"This computer was late by up to {self.hardware.late * 1000:.0f} ms; longest round of the guard: "
                f"{rounds:.0f} ms. A run that was late by more than a round does not count: repeat it"
            )
            for violation in self.judge.violations:
                problem.add_note(f"The guard broke a rule: {violation.text}")
            self.abandon()
        else:
            self.close()
