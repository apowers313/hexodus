"""The lidar program: python -m hexodus_robot.lidar [--port DEVICE]"""

import argparse
import asyncio
import contextlib
import fcntl
import logging
import os
import signal
import sys
import termios
from pathlib import Path

from hexodus.wire import clock
from hexodus.wire.messages.sensors import Form, Part
from hexodus_robot import paths, settings
from hexodus_robot.lidar.turns import Scan, Turns
from hexodus_robot.robotfile import load_robot
from hexodus_robot.transport import SensorServer, alive, notify

PORT = Path("/dev/hexodus/lidar")
SILENCE = 5.0  # seconds without a scan until the lidar counts as missing. After power-on it needs up to 3
EVERY = 0.02  # seconds from one look at the port to the next. Awake for each of its 420 packets a second, this program
# would need more of a processor for waking up than for its work
AGAIN = 1.0  # seconds until the port is tried again

log = logging.getLogger("lidar")


def open_port(path: Path) -> int:
    """230400 bit/s, 8 data bits, no parity, 1 stop bit, no flow control. Raises OSError.

    The lidar only sends, so the port is opened for reading alone, and no other program can open it meanwhile:
    two readers would take bytes from each other.
    """
    fd = os.open(path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        fcntl.ioctl(fd, termios.TIOCEXCL)
        one_byte = [b"\0"] * termios.NCCS
        one_byte[termios.VMIN] = b"\1"
        flags = termios.CS8 | termios.CREAD | termios.CLOCAL
        termios.tcsetattr(fd, termios.TCSANOW, [0, 0, flags, 0, termios.B230400, termios.B230400, one_byte])
        termios.tcflush(fd, termios.TCIFLUSH)
    except termios.error as error:
        os.close(fd)
        raise OSError(*error.args) from None
    except OSError:
        os.close(fd)
        raise
    return fd


def render(scan: Scan, kind: str, form: Form) -> tuple[Part, bytes]:
    data = scan.distances.astype("<f4").tobytes() + scan.strengths.astype("<f4").tobytes()
    part = Part.model_validate(
        {
            "kind": kind,
            "as": form,
            "bytes": len(data),
            "count": len(scan.distances),
            "first_angle": scan.first_angle,
            "step": scan.step,
            "seconds": scan.seconds,
        }
    )
    return part, data


async def _read(port: Path, turns: Turns, server: SensorServer[Scan]) -> str:
    """Publishes scans until the port fails or the lidar falls silent. Returns the reason."""
    try:
        fd = open_port(port)
    except OSError as error:
        return f"{port} cannot be opened: {error.strerror}"
    log.info("%s is open", port)
    try:
        until = clock.now() + SILENCE
        while True:
            await asyncio.sleep(EVERY)
            if clock.now() > until:
                return "No scan from the lidar for 5 seconds. Check its cable, and whether its head turns"
            try:
                data = os.read(fd, 4096)
            except BlockingIOError:
                continue
            if not data:
                return f"{port} was closed"
            for scan in turns.feed(data, clock.now()):
                server.publish(scan, scan.taken)
                until = clock.now() + SILENCE
    except OSError as error:
        return f"{port} failed: {error.strerror}"
    finally:
        os.close(fd)


async def run(port: Path) -> None:
    """Until it is canceled. A lidar that is missing is looked for again and again."""
    robot = load_robot(settings.load_joined().owner.robot)
    sensor = next((s for s in robot.sensor if "scan" in s.kinds), None)
    if sensor is None:
        log.info("This robot has no lidar")
        return
    server = SensorServer(paths.sensor_socket(sensor.socket), sensor.frame, {"scan": ("raw",)}, render)
    await server.start()
    notify("READY=1")
    living = asyncio.create_task(alive())
    said = ""
    try:
        while True:
            turns = Turns(sensor.blind)
            reason = await _read(port, turns, server)
            server.fail("sensor_missing", reason)
            if reason != said or turns.good:
                log.warning("%s (packets: %d good, %d damaged)", reason, turns.good, turns.bad)
            said = reason
            await asyncio.sleep(AGAIN)
    finally:
        living.cancel()
        await server.close()


async def _main(port: Path) -> None:
    task = asyncio.ensure_future(run(port))
    for number in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(number, task.cancel)
    with contextlib.suppress(asyncio.CancelledError):
        await task


if __name__ == "__main__":
    arguments = argparse.ArgumentParser(prog="python -m hexodus_robot.lidar", description="Offers the lidar's scans.")
    arguments.add_argument("--port", type=Path, default=PORT, help=f"serial port of the lidar (default: {PORT})")
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s", stream=sys.stderr)
    asyncio.run(_main(arguments.parse_args().port))
