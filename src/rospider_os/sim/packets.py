"""The bytes of the control board and of the lidar.

Written from the public ROSpider specification (api/control-board-serial-protocol.md, api/lidar-serial-protocol.md),
apart from the guard's own code in C++: two readings of one document, so that a mistake shows.
"""

import struct
from collections.abc import Iterator, Sequence
from enum import IntEnum


class Function(IntEnum):
    """Third byte of a packet: which part of the board is meant."""

    SYSTEM = 0x00
    LIGHT = 0x01
    BUZZER = 0x02
    MOTORS = 0x03
    PULSE_SERVOS = 0x04
    SERVO_BUS = 0x05
    BUTTON = 0x06
    IMU = 0x07
    GAMEPAD = 0x08
    RADIO = 0x09
    DISPLAY = 0x0A


class Sub(IntEnum):
    """First byte of the payload of SERVO_BUS."""

    MOVE = 0x01
    STOP = 0x03
    POSITION = 0x05
    VOLTAGE = 0x07
    TEMPERATURE = 0x09
    RELEASE = 0x0B  # the maker's library calls it "enable torque"
    HOLD = 0x0C
    HOLDING = 0x0D
    SET_ID = 0x10
    ID = 0x12
    SET_OFFSET = 0x20
    OFFSET = 0x22
    SAVE_OFFSET = 0x24
    SET_ANGLE_LIMITS = 0x30
    ANGLE_LIMITS = 0x32
    SET_VOLTAGE_LIMITS = 0x34
    VOLTAGE_LIMITS = 0x36
    SET_TEMPERATURE_LIMIT = 0x38
    TEMPERATURE_LIMIT = 0x3A


# Reads, and how the value in the reply is packed.
READS = {
    Sub.POSITION: "<h",
    Sub.VOLTAGE: "<H",
    Sub.TEMPERATURE: "<B",
    Sub.HOLDING: "<b",
    Sub.ID: "<B",
    Sub.OFFSET: "<b",
    Sub.ANGLE_LIMITS: "<HH",
    Sub.VOLTAGE_LIMITS: "<HH",
    Sub.TEMPERATURE_LIMIT: "<B",
}
# What would change a servo for good. The driver has no such packets (record 0016).
STORES = {
    Sub.SET_ID,
    Sub.SET_OFFSET,
    Sub.SAVE_OFFSET,
    Sub.SET_ANGLE_LIMITS,
    Sub.SET_VOLTAGE_LIMITS,
    Sub.SET_TEMPERATURE_LIMIT,
}


def _table(polynomial: int, *, low_bit_first: bool) -> bytes:
    table = bytearray()
    for crc in range(256):
        for _ in range(8):
            if low_bit_first:
                crc = (crc >> 1) ^ (polynomial if crc & 1 else 0)
            else:
                crc = ((crc << 1) & 0xFF) ^ (polynomial if crc & 0x80 else 0)
        table.append(crc)
    return bytes(table)


_BOARD_CRC = _table(0x8C, low_bit_first=True)
_LIDAR_CRC = _table(0x4D, low_bit_first=False)


def _crc(table: bytes, data: bytes) -> int:
    crc = 0
    for byte in data:
        crc = table[crc ^ byte]
    return crc


def packet(function: int, payload: bytes) -> bytes:
    """One packet of the control board, in either direction."""
    body = bytes((function, len(payload))) + payload
    return b"\xaa\x55" + body + bytes((_crc(_BOARD_CRC, body),))


class Parser:
    """Finds packets the way the board's program does, with its weakness: AA AA 55 loses a packet."""

    def __init__(self) -> None:
        self._state, self._body = 0, bytearray()
        self.damaged = 0

    def feed(self, data: bytes) -> Iterator[tuple[int, bytes]]:
        for byte in data:
            if self._state == 0:
                self._state = 1 if byte == 0xAA else 0
            elif self._state == 1:
                self._state = 2 if byte == 0x55 else 0
                self._body.clear()
            elif self._state == 2:
                self._state = 3 if byte <= Function.DISPLAY else 0
                self._body.append(byte)
            else:
                self._body.append(byte)
                if self._state == 3:
                    self._state = 4
                elif len(self._body) == self._body[1] + 3:
                    self._state = 0
                    body = bytes(self._body[:-1])
                    if _crc(_BOARD_CRC, body) == self._body[-1]:
                        yield body[0], body[2:]
                    else:
                        self.damaged += 1


LIDAR_POINTS = 12
LIDAR_PACKET = 47


def lidar_packet(speed: float, start: float, end: float, points: Sequence[tuple[int, int]], milliseconds: int) -> bytes:
    """Degrees a second, degrees clockwise from ahead, 12 points of (millimeters, strength), the lidar's own clock."""
    data = struct.pack("<BBHH", 0x54, 0x2C, round(speed), round(start * 100) % 36000)
    data += b"".join(struct.pack("<HB", *point) for point in points)
    data += struct.pack("<HH", round(end * 100) % 36000, milliseconds % 30000)
    return data + bytes((_crc(_LIDAR_CRC, data),))
