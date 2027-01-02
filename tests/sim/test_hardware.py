"""The real clock: ports, faults and the camera's socket."""

import contextlib
import json
import os
import select
import socket
import struct
import termios
import time
import tty
from collections.abc import Iterator
from fcntl import ioctl
from math import radians
from pathlib import Path

import pytest

from hexodus.wire import clock
from hexodus_robot import robotfile, settings
from hexodus_robot.settings import CalibrationFile, OwnerFile
from hexodus_robot.sim.body import Body
from hexodus_robot.sim.camera import SOCKET
from hexodus_robot.sim.hardware import FAULTS, Hardware
from hexodus_robot.sim.packets import Function, Parser, Sub, packet
from patience import HANG, until

ROBOT = robotfile.load_robot("rospider")
URDF = robotfile.urdf_text("rospider")
JOINED = settings.combine(
    ROBOT, OwnerFile(format=1, robot="rospider", board="laptop", power="lipo-3s"), CalibrationFile(format=1)
)


@pytest.fixture
def plain(tmp_path: Path) -> Iterator[Hardware]:
    hardware = Hardware(ROBOT, URDF, JOINED, tmp_path, physics=False)
    hardware.start()
    yield hardware
    hardware.close()


class Computer:
    """Opens the port as the guard does."""

    def __init__(self, path: Path) -> None:
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        ioctl(self.fd, termios.TIOCEXCL)
        tty.setraw(self.fd)
        termios.tcflush(self.fd, termios.TCIFLUSH)
        self._parser = Parser()

    def there(self) -> list[tuple[int, bytes]]:
        """What has come. Raises OSError when the port has gone."""
        got: list[tuple[int, bytes]] = []
        while select.select([self.fd], [], [], 0)[0]:
            data = os.read(self.fd, 4096)
            if not data:
                raise OSError("the port has gone")
            got += self._parser.feed(data)
        return got

    def ask(self, sub: Sub, number: int) -> bytes:
        os.write(self.fd, packet(5, bytes((sub, number))))
        while select.select([self.fd], [], [], HANG)[0]:
            for function, payload in self.there():
                if function == Function.SERVO_BUS:
                    return payload
        raise AssertionError("no answer")


def test_the_port_answers_in_real_time(plain: Hardware) -> None:
    computer = Computer(plain.board_path)
    with plain.lock:
        computer.there()
        last = plain.board.now
    counted, got = 0.0, list[int]()
    while counted < 2.2:
        until(lambda since=last: plain.board.now > since + 0.1)
        with plain.lock:
            new, seconds, last = computer.there(), plain.board.now - last, plain.board.now
        if seconds < 0.8:  # the port holds what comes in about a second: who reads later has lost some
            counted, got = counted + seconds, [*got, *(function for function, _ in new)]
    assert 107 * counted < got.count(Function.IMU) < 118 * counted
    assert abs(got.count(Function.SYSTEM) - counted) < 1
    began = time.monotonic()
    for i in range(100):
        assert computer.ask(Sub.POSITION, i % 24 + 1)[2] == 0
    assert time.monotonic() - began > 0.19  # 2.1 ms each
    os.close(computer.fd)


def test_a_killed_program_can_be_started_again(plain: Hardware) -> None:
    first = Computer(plain.board_path)
    assert first.ask(Sub.ID, 3)
    os.close(first.fd)  # never gave the port back

    def opened() -> Computer | None:
        with contextlib.suppress(OSError):  # it is still taken
            return Computer(plain.board_path)
        return None

    again = until(opened)
    assert again.ask(Sub.ID, 3)
    os.close(again.fd)


def test_the_cable_is_pulled_and_put_back(plain: Hardware) -> None:
    computer = Computer(plain.board_path)
    until(computer.there)
    plain.fault("port-gone")
    with pytest.raises(OSError):
        until(lambda: computer.there() and False)
    assert not plain.board_path.exists()
    os.close(computer.fd)
    plain.clear("port-gone")
    computer = Computer(plain.board_path)
    assert computer.ask(Sub.POSITION, 1)[2] == 0
    os.close(computer.fd)


def test_faults_begin_and_end(plain: Hardware) -> None:
    for name in FAULTS:
        plain.fault(name)
        plain.clear(name)
    assert plain.board.battery == plain.board.full
    assert (plain.body.servos.ends == Body(ROBOT).servos.ends).all()
    plain.fault("cable-short", "limb_elbow")
    assert plain.body.servos.ends[plain.check("cable-short", "limb_elbow")][1] == pytest.approx(1.9 - radians(10))
    with pytest.raises(ValueError, match="There is no fault 'x'"):
        plain.fault("x")
    with pytest.raises(ValueError, match="'knee' is not a joint"):
        plain.fault("servo-hot", "knee")
    with pytest.raises(ValueError, match="takes no joint"):
        plain.fault("tilted", "gripper")
    plain.fault("servo-silent", "gripper")
    reset = plain.board.now
    until(lambda: plain.board.now > reset + 1.2)
    computer = Computer(plain.board_path)
    assert computer.ask(Sub.POSITION, 24)[2] == 0xFF
    assert computer.ask(Sub.POSITION, 23)[2] == 0
    plain.fault("battery-dip")
    assert plain.board.battery == pytest.approx(8.6)
    until(lambda: plain.board.battery == plain.board.full)
    os.close(computer.fd)


def test_a_dip_does_not_heal_a_low_battery(plain: Hardware) -> None:
    plain.fault("battery-low")
    plain.fault("battery-dip")
    assert plain.board.battery == pytest.approx(8.6)
    plain.clear("battery-dip")
    assert plain.board.battery == pytest.approx(9.4)
    plain.clear("battery-low")
    assert plain.board.battery == plain.board.full


def test_waiting_for_the_lock_counts_as_late(plain: Hardware) -> None:
    with plain.lock:
        time.sleep(0.3)
    until(lambda: plain.late > 0.25)


def test_a_fault_lasts_as_long_as_it_was_given_also_when_the_computer_is_late(plain: Hardware) -> None:
    with plain.lock:  # so the thread of the hardware cannot run
        plain.fault("supply-off")
        begun = plain.board.now
        time.sleep(0.05)
        plain.clear("supply-off")
        assert plain.board.now - begun >= 0.05


def test_body_lidar_and_camera_together(tmp_path: Path) -> None:
    hardware = Hardware(ROBOT, URDF, JOINED, tmp_path)
    hardware.start()
    board, lidar = Computer(hardware.board_path), os.open(hardware.lidar_path, os.O_RDONLY | os.O_NOCTTY)
    until((tmp_path / SOCKET).exists)
    with socket.socket(socket.AF_UNIX) as camera:
        camera.connect(str(tmp_path / SOCKET))
        with camera.makefile("rb") as stream:
            taken, read = list[float](), list[float]()
            while len(taken) < 15:
                about = json.loads(stream.readline())
                assert about["color"] == 384000 and about["depth"] == 512000
                assert len(stream.read(about["color"] + about["depth"])) == 896000
                taken.append(about["taken"])
                read.append(clock.now())
            assert (taken[-1] - taken[0]) / 14 > 0.08  # ten a second
            assert all(there < new for there, new in zip(read, taken[2:], strict=False)), "an old picture waited"

    assert board.ask(Sub.POSITION, 5)[2] == 0
    volts = struct.unpack("<bH", board.ask(Sub.VOLTAGE, 5)[2:])[1]
    assert 11000 < volts < 11700
    data = b""
    while data.count(b"\x54\x2c") <= 5:
        assert select.select([lidar], [], [], HANG)[0]
        data += os.read(lidar, 4096)
    hardware.fault("camera-missing")
    until(lambda: not (tmp_path / SOCKET).exists())
    hardware.clear("camera-missing")
    until((tmp_path / SOCKET).exists)
    os.close(board.fd)
    os.close(lidar)
    hardware.close()
    assert not hardware.board.judge.violations
    assert not (tmp_path / SOCKET).exists()
    assert hardware.camera and not hardware.camera.error
