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

from rospider_host.files import Place, write_json
from rospider_host.update import Service
from rospider_os.messages import parse
from rospider_os.sim import Simulation
from rospider_os.sim.__main__ import obey
from rospider_os.sim.world import World
from rospider_os.transport import BlockingLines

RELEASE = "0.4.1"
PAGE = Path(__file__).resolve().parent.parent


def turn(robot: Simulation, end: str) -> None:
    """The owner's hands: every joint to its lower or upper end, or to the drawn pose."""
    servos = robot.hardware.body.servos
    with robot.hardware.lock:
        for i, joint in enumerate(robot.robot.joint):
            servos.angle[i] = servos.wanted[i] = {"lower": joint.limits[0], "upper": joint.limits[1], "zero": 0.0}[end]


def clear_stop(robot: Simulation) -> None:
    """As a page does it, and gone again at once."""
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
                    lines.send(json.dumps({"t": "clear_stop", "v": 1, "id": 1, "seen": message.round}).encode() + b"\n")


def home(robot: Simulation) -> None:
    """The robot lies without a stop where it began, and so does the loose block, whatever the test before left behind.
    Else each test walks it on, until a leg presses against furniture and the guard rightly calls a knee blocked."""
    for name in ("camera-missing", "lidar-silent"):
        obey(robot, f"clear {name}")
    state, end = robot.witness.state, time.monotonic() + 40
    while state.get("force") != "limp" or state["status"] == "stopped":  # with nobody in control it lies down by itself
        if time.monotonic() > end:
            raise TimeoutError(f"The robot does not come to rest: {state}")
        if state.get("status") == "stopped":
            clear_stop(robot)
        time.sleep(0.1)
        state = robot.witness.state
    body = robot.hardware.body
    if isinstance(body, World):
        with robot.hardware.lock:
            body.put_back()


def restart(robot: Simulation) -> int:
    """What systemd does for the update service: the programs join the settings and the calibration as they start."""
    subprocess.run(
        [sys.executable, "-m", "rospider_os.settings", "join"], env=robot.env, check=True, stdout=subprocess.DEVNULL
    )
    for name in robot.programs:
        robot.kill(name)
    return 0


def update_service(robot: Simulation, place: Place, connection: socket.socket) -> None:
    service = Service(place, connection)
    service.releases.stop = lambda: None
    service.releases.boot = lambda: restart(robot)
    service.serve()


def hand(robot: Simulation, connection: socket.socket) -> None:
    """One line of a test: `home`, `turn lower`, or a command of the simulator."""
    line = connection.recv(200).decode().strip()
    if line.startswith("turn "):
        turn(robot, line[5:])
    elif line == "home":
        home(robot)
    else:
        obey(robot, line)
    connection.sendall(b"done\n")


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


def test(what: str, physics: bool) -> int:
    with Simulation(physics=physics) as robot:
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
        command = ["npx", "playwright", "test", "--config", "simulated/playwright.config.ts", what]
        # Each half keeps its own evidence: a run empties the folder of the one before.
        command += ["--output", f"node_modules/.playwright-simulated/{what}", *sys.argv[1:]]
        code = subprocess.run(command, cwd=PAGE, env=os.environ | told, check=False).returncode
        for listener in listeners:
            listener.close()
    return code


def main() -> int:
    # Without weight nothing holds the joints while the hands turn them, as on a stand.
    return max(test("walking", physics=True), test("service", physics=False))


if __name__ == "__main__":
    sys.exit(main())
