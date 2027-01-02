"""The bytes, against the worked examples of the public specification."""

import pytest

from hexodus_robot.sim.packets import Function, Parser, Sub, lidar_packet, packet


@pytest.mark.parametrize(
    ("function", "payload", "expected"),
    [
        (Function.SERVO_BUS, "05 01", "AA 55 05 02 05 01 6F"),
        (Function.SERVO_BUS, "01 05 00 F4 01", "AA 55 05 05 01 05 00 F4 01 92"),
        (Function.SERVO_BUS, "01 E8 03 01 17 F4 01", "AA 55 05 07 01 E8 03 01 17 F4 01 6E"),
        (Function.SYSTEM, "04 17 2B", "AA 55 00 03 04 17 2B 97"),
        (Function.BUTTON, "01 20", "AA 55 06 02 01 20 A1"),
        (Function.DISPLAY, "01 05 48 45 4C 4C 4F", "AA 55 0A 07 01 05 48 45 4C 4C 4F E7"),
    ],
)
def test_packets(function: int, payload: str, expected: str) -> None:
    assert packet(function, bytes.fromhex(payload)) == bytes.fromhex(expected)
    assert list(Parser().feed(bytes.fromhex(expected))) == [(function, bytes.fromhex(payload))]


def test_parser_finds_its_way_back() -> None:
    parser, good = Parser(), packet(Function.SERVO_BUS, bytes((Sub.POSITION, 1)))
    damaged = good[:-1] + bytes((good[-1] ^ 1,))
    assert len(list(parser.feed(b"\x00\x55" + good + damaged + good))) == 2
    assert parser.damaged == 1
    assert not list(parser.feed(b"\xaa" + good))  # as the board
    assert not list(parser.feed(b"\xaa\x55\x0b"))  # an unknown function ends the packet there
    assert [found for byte in good for found in parser.feed(bytes((byte,)))] == [(5, b"\x05\x01")]


def test_lidar_packet() -> None:
    """Packet A of the specification: 359 to 6.92 degrees at ten turns a second."""
    data = lidar_packet(3600, 359.0, 6.92, [(1000 + 10 * i, 200 + i) for i in range(12)], 1234)
    assert len(data) == 47
    assert data[:9] == bytes.fromhex("54 2C 10 0E 3C 8C E8 03 C8")
    assert data[-5:] == bytes.fromhex("B4 02 D2 04 EE")
