"""Tries the page on the whole simulated robot: real guard, walking, web, lidar and camera program, and the host's real
update service. In place of systemd this program starts them anew.

In page/: npm run simulated [-- ARGUMENTS OF PLAYWRIGHT]     after: npm run build. The guard must be built.
"""

import contextlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from hexodus.wire.lines import BlockingLines
from hexodus.wire.messages import parse
from hexodus_host.files import Place, write_json
from hexodus_host.update import Service
from hexodus_robot.sim import Simulation
from hexodus_robot.sim.__main__ import obey
from hexodus_robot.sim.world import World

RELEASE = "0.4.1"
PAGE = Path(__file__).resolve().parent.parent


def ask_as_page(robot: Simulation, what: str) -> None:
    """One request as a page makes it, and gone again at once."""
    lines = BlockingLines(robot.run / "guard/web.sock")
    with contextlib.closing(lines):
        lines.send(b'{"t":"hello","v":1,"kind":"page","name":"Home"}\n')
        end, asked = time.monotonic() + 3, False
        while time.monotonic() < end:
            for line in lines.wait(0.1):
                message = parse("web.sock.out", line)
                if message.t == "result":
                    return
                if message.t == "state" and not asked:
                    asked = True
                    lines.send(json.dumps({"t": what, "v": 1, "id": 1, "seen": message.round}).encode() + b"\n")


def home(robot: Simulation) -> None:
    """The robot lies without a stop where it began, and so does the loose block, whatever the test before left behind.
    Else each test walks it on, until a leg presses against furniture and the guard rightly calls a knee blocked."""
    for name in ("camera-missing", "lidar-silent"):
        obey(robot, f"clear {name}")
    state = robot.witness.state
    while state.get("force") != "limp" or state["status"] == "stopped":
        if state.get("status") == "stopped":
            ask_as_page(robot, "clear_stop")
        elif state.get("status") in ("watching", "ready"):  # by itself it would lie down only after a minute
            ask_as_page(robot, "lie_down")
        time.sleep(0.1)
        state = robot.witness.state
    body = robot.hardware.body
    body.servos.sag[:] = 0.0
    if isinstance(body, World):
        with robot.hardware.lock:
            body.put_back()


def restart(robot: Simulation) -> int:
    """What systemd does for the update service: the programs join the settings and the calibration as they start."""
    subprocess.run(
        [sys.executable, "-m", "hexodus_robot.settings", "join"], env=robot.env, check=True, stdout=subprocess.DEVNULL
    )
    for name in robot.programs:
        robot.kill(name)
    return 0


def update_service(robot: Simulation, place: Place, connection: socket.socket) -> None:
    service = Service(place, connection)
    service.releases.stop = lambda: None
    service.releases.boot = lambda: restart(robot)
    service._power_off = service._accept  # never this computer  # pyright: ignore[reportPrivateUsage]
    service.serve()


# Simulated time stands still while anybody works, so while this waits for the next step without sleeping. It goes on
# by as many milliseconds as a line says, and freely when the other side is gone.
STEPS = """
import os, select, time
os.write(1, b"\\n")
while True:
    while not select.select([0], [], [], 0)[0]:
        os.sched_yield()  # others first
    line = os.read(0, 20)
    if not line:
        break
    time.sleep(int(line) / 1000)
    os.write(1, b"\\n")
"""


def hand(robot: Simulation, connection: socket.socket) -> None:
    """One line of a test: `home`, `until it rests`, `round`, `time`, `sag JOINT RADIANS`, or one of the simulator."""
    line, answer = connection.recv(200).decode().strip(), "done"
    if line == "time":
        subprocess.run([sys.executable, "-c", STEPS], stdin=connection, stdout=connection, check=False)
        return
    if line == "home":
        home(robot)
    elif line == "until it rests":
        while robot.witness.state.get("status") in ("moving", "settling"):
            time.sleep(0.05)
    elif line == "round":
        answer = str(robot.witness.state["round"])
    elif line.startswith("sag "):
        _, joint, radians = line.split()
        servos = robot.hardware.body.servos
        with robot.hardware.lock:
            servos.sag[servos.names.index(joint)] = float(radians)
    else:
        obey(robot, line)
    connection.sendall(f"{answer}\n".encode())


def listen(path: Path, answer: Callable[[socket.socket], None]) -> socket.socket:
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(path))
    listener.listen()

    def accept() -> None:
        with contextlib.suppress(OSError):
            while True:
                connection, _ = listener.accept()
                threading.Thread(target=serve, args=(connection,), daemon=True).start()

    def serve(connection: socket.socket) -> None:
        with connection:
            answer(connection)

    threading.Thread(target=accept, daemon=True).start()
    return listener


class Counted(Simulation):
    def _commands(self, guard: str, physics: bool) -> dict[str, list[str]]:
        found = super()._commands(guard, physics)
        python, _, _, *more = found["web"]
        return found | {"web": [python, str(PAGE / "simulated/counted.py"), *more]}


def test(*what: str, physics: bool) -> int:
    with Counted(physics=physics) as robot:
        place = Place(robot.folder / "host")
        place.run = robot.run
        for folder in (place.host_run, place.host_var, place.host_etc):
            folder.mkdir(parents=True)
        write_json(place.host_etc / "host.json", {"board": "laptop"})
        (place.host_etc / "release-page").write_text("http://127.0.0.1:9\n")  # nobody answers there
        (place.host_run / "running").write_text(RELEASE + "\n")
        hands = robot.run / "hand.sock"
        listeners = [
            listen(robot.run / "update.sock", lambda c: update_service(robot, place, c)),
            listen(hands, lambda c: hand(robot, c)),
        ]
        told = {"PAGE_ADDRESS": robot.address, "PAGE_PASSWORD": robot.password, "PAGE_HAND": str(hands)}
        command = ["npx", "playwright", "test", "--config", "simulated/playwright.config.ts", *what]
        # Each half keeps its own evidence: a run empties the folder of the one before.
        command += ["--output", f"node_modules/.playwright-simulated/{what[0]}", *sys.argv[1:]]
        # The browser and the tests keep the real clock; only the robot waits when this computer is late.
        real = {name: value for name, value in os.environ.items() if name not in ("LD_PRELOAD", "SIMULATED_TIME")}
        code = subprocess.run(command, cwd=PAGE, env=real | told, check=False).returncode
        for listener in listeners:
            listener.close()
    return code


def main() -> int:
    return max(test("walking", "pickup", physics=True), test("service", physics=False))


if __name__ == "__main__":
    sys.exit(main())
