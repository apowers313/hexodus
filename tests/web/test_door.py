"""More connections than there is room for, most of them from somebody who has not signed in."""

import asyncio
import socket
from contextlib import suppress

import pytest
from tests.web.fakes import KEY, Robot, hear, say, until

from rospider_os.web import __main__ as program
from rospider_os.web import door


async def _silent(robot: Robot, count: int) -> list[socket.socket]:
    """Connections that never say anything."""
    loop, made = asyncio.get_running_loop(), list[socket.socket]()
    for _ in range(count):
        one = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        one.setblocking(False)
        await loop.sock_connect(one, str(robot.socket))
        made.append(one)
        await asyncio.sleep(0)  # the program under test runs in this loop too
    return made


async def test_silent_strangers_take_nothing_from_the_owner(robot: Robot) -> None:
    page = await robot.page()
    async with robot.connect(page=page) as mine, robot.connect(key=KEY) as program:
        for socket_ in (mine, program):
            await say(socket_, "hello")
            await hear(socket_, "hello")
        strangers = await _silent(robot, 3 * door.MOST)
        assert len(robot.web.door.guests) < 2 * door.MOST
        for client in (page, robot.client(KEY)):  # one connection from before, and a new one
            assert (await client.post("stop")).status_code == 204
        for socket_ in (mine, program):
            await say(socket_, "stop", id=1)
            await hear(socket_, "result", id=1)
        for one in strangers:
            one.close()
    await until(lambda: len(robot.web.door.guests) <= 2)


async def test_a_stranger_who_breaks_off_does_not_fill_the_log(robot: Robot, caplog: pytest.LogCaptureFixture) -> None:
    for path in ("login", "setup"):
        (one,) = await _silent(robot, 1)
        head = f"POST /api/v1/{path} HTTP/1.1\r\nHost: robot\r\nOrigin: http://robot\r\nContent-Length: 100\r\n\r\n"
        await asyncio.get_running_loop().sock_sendall(one, head.encode() + b"{")
        await until(lambda: robot.web.door.guests)
        one.close()
        await until(lambda: not robot.web.door.guests)
    assert (await robot.client().get("session")).status_code == 200  # by now it would stand there
    assert not caplog.records


def _guest(room: door.Door, address: str, since: float, rank: int = 0) -> tuple[door.Guest, bool]:
    guest = door.Guest(socket.AF_UNIX, socket.SOCK_STREAM)
    guest.door, guest.address, guest.since, guest.rank = room, address, since, rank
    return guest, room.welcome(guest)


def test_who_goes_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(door, "MOST", 4)
    monkeypatch.setattr(door, "A_BROWSER", 1)
    room = door.Door()
    page, _ = _guest(room, "a", 0, door.PAGE)
    key, _ = _guest(room, "b", 1, 1)
    single, _ = _guest(room, "c", 2)
    many = [_guest(room, "d", 3 + i)[0] for i in range(3)]
    assert [g.leaving for g in many] == [True, True, False] and not single.leaving
    everybody = [page, key, single, *many]
    for i in range(3):
        everybody.append(_guest(room, "e", 10 + i, door.PAGE)[0])
    assert key.leaving and single.leaving and not page.leaving
    for guest in everybody:
        guest.close()
    assert not room.guests
    full = [_guest(room, "a", i, door.PAGE)[0] for i in range(4)]
    late, stays = _guest(room, "z", 9)
    assert not stays and not any(g.leaving for g in full)
    for guest in (*full, late):
        guest.close()


def test_many_addresses_do_not_push_out_a_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(door, "MOST", 10)
    room = door.Door()
    everybody = [_guest(room, f"stranger {i}", i)[0] for i in range(10)]
    owner = [_guest(room, "owner", 10 + i)[0] for i in range(3)]
    everybody += [_guest(room, f"stranger {i}", 20 + i)[0] for i in range(6)]
    assert not any(guest.leaving for guest in owner)
    for guest in (*everybody, *owner):
        guest.close()


def test_strangers_have_only_a_part_of_the_room(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each can make the program hold much before it has said who it is."""
    monkeypatch.setattr(door, "MOST", 10)
    monkeypatch.setattr(door, "STRANGERS", 3)
    room = door.Door()
    signed_in = [_guest(room, "owner", i, door.PAGE)[0] for i in range(5)]
    strangers = [_guest(room, f"stranger {i}", 10 + i)[0] for i in range(5)]
    assert [g.leaving for g in strangers] == [True, True, False, False, False]
    assert not any(g.leaving for g in signed_in)
    for guest in (*signed_in, *strangers):
        guest.close()


async def test_nothing_beside_the_requests_ends_the_program(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(program, "AGAIN_SECONDS", 0)
    tries = 0

    async def fails() -> None:
        nonlocal tries
        tries += 1
        raise OSError(24, "Too many open files")

    with suppress(TimeoutError):
        async with asyncio.timeout(0.1):
            await program._lasting(fails)  # pyright: ignore[reportPrivateUsage]
    assert tries > 1
