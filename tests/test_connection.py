"""One connection to the safety program, as library, ROS bridge, web program, servo check and recorder use it."""

import asyncio
import json
import os
import select
import signal
import socket
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import pytest

from hexodus.wire import connection
from hexodus.wire.connection import Connection
from hexodus.wire.lines import Lines
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.guard import Event, GuardHello, Hello, Keep, Result, State, Stop
from hexodus_robot import paths
from hexodus_robot.paths import TREE
from hexodus_robot.sim import Simulation
from hexodus_robot.transport import LineServer
from patience import HANG, happens, until

EXAMPLES: dict[str, dict[str, Any]] = {
    e["name"]: e["message"]
    for e in json.loads((TREE / "contracts/examples/guard.out.json").read_text())["examples"]
    if e["error"] is None
}
HELLO = Hello(t="hello", v=1, name="test")
KEEP = Keep(t="keep", v=1, lease="abcdef", seen=0)
STOP = Stop(t="stop", v=1)


def line(message: dict[str, Any], **more: Any) -> bytes:
    return json.dumps(message | more).encode() + b"\n"


@asynccontextmanager
async def server(path: Path, talk: Callable[[Lines], Awaitable[None]], **more: Any) -> AsyncGenerator[None]:
    """A safety program that says hello and then does what `talk` does."""

    async def handle(lines: Lines) -> None:
        with suppress(ConnectionError):
            assert json.loads(await lines.read() or b"")["t"] == "hello"
            await lines.send(line(EXAMPLES["hello"]))
            await talk(lines)

    made = LineServer(path, handle, 4096, **more)
    await made.start()
    try:
        yield
    finally:
        await made.close()


async def until_closed(lines: Lines) -> None:
    while await lines.read() is not None:
        pass


async def test_messages_come_in_order_and_an_answer_goes_to_whoever_asked(tmp_path: Path) -> None:
    async def talk(lines: Lines) -> None:
        asked = json.loads(await lines.read() or b"")
        await lines.send(
            line(EXAMPLES["state with everything"], round=7), b"something else\n", b'{"t":"new","now":1}\n'
        )
        await lines.send(line({"t": "result", "now": 2.0, "id": 99, "ok": True}))
        await lines.send(line({"t": "result", "now": 2.0, "id": asked["id"], "ok": False, "error": "no_lease"}))
        await lines.send(line(EXAMPLES["event stopped"]))

    async with server(tmp_path / "a.sock", talk):
        found = await Connection.open(tmp_path / "a.sock", HELLO)
        assert found.hello.joints == EXAMPLES["hello"]["joints"]
        assert json.loads(found.line)["t"] == "hello"
        asked = asyncio.create_task(found.ask(KEEP))
        state = await found.hear()
        assert isinstance(state, State) and found.state is state and json.loads(found.line)["round"] == 7
        other = await found.hear()
        assert isinstance(other, Result) and other.id == 99  # nobody waits for it here
        assert isinstance(await found.hear(), Event)
        assert (await asked).error == "no_lease"
        with pytest.raises(Refusal, match="guard_silent"):
            await found.hear()
        with pytest.raises(Refusal, match="guard_silent"):
            await found.ask(KEEP)
        assert not found.offer(KEEP)
        await found.close()


async def test_silence_ends_it_for_everybody_who_waits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connection, "SILENT", 0.2)
    async with server(tmp_path / "a.sock", until_closed):
        found = await Connection.open(tmp_path / "a.sock", HELLO)
        asked = asyncio.create_task(found.ask(KEEP))
        with pytest.raises(Refusal, match="guard_silent") as silent:
            await found.hear()
        assert isinstance(silent.value.__cause__, TimeoutError)
        with pytest.raises(Refusal, match="guard_silent"):
            await asked
        await found.close()


async def test_a_program_that_was_held_up_does_not_call_the_other_side_silent(tmp_path: Path) -> None:
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(tmp_path / "late.sock"))
    listener.listen()
    lines = await Lines.connect(tmp_path / "late.sock")
    other, _ = listener.accept()

    def stand_still(line: bytes) -> None:
        """The whole program, until its time is over. Meanwhile a line comes."""
        other.sendall(line)
        begun = time.monotonic()
        until(lambda: time.monotonic() > begun + 0.05)

    hello = GuardHello.model_construct(round_seconds=1 / 30)
    found = Connection(lines, b"", hello, 0.01)
    reading = asyncio.create_task(found.read())
    await asyncio.sleep(0)
    stand_still(b"here\n")
    assert await reading == b"here"

    found = Connection(lines, b"", hello, HANG)
    hearing, asked = asyncio.create_task(found.hear()), asyncio.create_task(found.ask(KEEP, 0.04))
    await happens(lambda: select.select([other], [], [], 0)[0])
    stand_still(line({"t": "result", "now": 1.0, "id": 1, "ok": True}))
    assert (await asked).ok
    other.close()
    with pytest.raises(Refusal, match="guard_silent"):
        await hearing
    await found.close()
    listener.close()


async def test_one_of_which_nothing_is_understood_is_not_waited_for_for_ever(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A safety program of a later release: its states come all the time, with a status that this library lacks."""
    monkeypatch.setattr(connection, "SILENT", 0.2)

    async def talk(lines: Lines) -> None:
        while True:
            await lines.send(line(EXAMPLES["state with everything"], status="charging"))
            await asyncio.sleep(0.01)

    async with server(tmp_path / "a.sock", talk):
        found = await Connection.open(tmp_path / "a.sock", HELLO)
        with pytest.raises(Refusal, match="not understood"):
            async with asyncio.timeout(HANG):
                await found.hear()
        assert not found.offer(KEEP)
        await found.close()


async def test_an_answer_that_never_comes(tmp_path: Path) -> None:
    async def talk(lines: Lines) -> None:
        while True:
            await lines.send(line(EXAMPLES["state with everything"]))
            await asyncio.sleep(0.01)

    async with server(tmp_path / "a.sock", talk):
        found = await Connection.open(tmp_path / "a.sock", HELLO)

        async def listen() -> None:
            while True:
                await found.hear()

        listening = asyncio.create_task(listen())
        with pytest.raises(Refusal, match="guard_silent"):
            await found.ask(KEEP, 0.1)
        listening.cancel()
        await found.close()


async def test_nobody_there_and_no_room(tmp_path: Path) -> None:
    with pytest.raises(Refusal, match="guard_silent") as missing:
        await Connection.open(tmp_path / "a.sock", HELLO)
    assert isinstance(missing.value.__cause__, FileNotFoundError)
    busy = line({"t": "result", "now": 1.0, "ok": False, "error": "busy"})
    async with server(tmp_path / "a.sock", until_closed, refused=busy):
        open_ = [await Connection.open(tmp_path / "a.sock", HELLO) for _ in range(16)]
        with pytest.raises(Refusal, match="Too many") as full:
            await Connection.open(tmp_path / "a.sock", HELLO)
        assert full.value.code == "busy"
        for one in open_:
            await one.close()


def _built() -> bool:
    try:
        return paths.guard_program().is_file()
    except FileNotFoundError:
        return False


@asynccontextmanager
async def real() -> AsyncGenerator[Simulation]:
    robot = Simulation(physics=False, programs={"guard"})
    await asyncio.to_thread(robot.__enter__)
    try:
        yield robot
    finally:
        await asyncio.to_thread(robot.close)


@pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")
async def test_a_program_that_sends_all_the_time_survives_a_pause_of_the_real_one() -> None:
    """What waited in the socket meanwhile comes in one round."""
    async with real() as robot:
        found = await Connection.open(robot.run / "guard/ros.sock", HELLO)
        guard = robot.programs["guard"].pid
        assert guard
        os.kill(guard, signal.SIGSTOP)
        try:
            for _ in range(70):  # in turn, so this takes ten rounds
                await found.send(KEEP)
        finally:
            os.kill(guard, signal.SIGCONT)
        asked = asyncio.create_task(found.ask(KEEP))
        while not asked.done():
            await found.hear()
        assert (await asked).error
        await found.close()


@pytest.mark.skipif(not _built(), reason="the guard is not built: tools/check cpp")
async def test_the_real_one_takes_sixty_messages_at_once_and_a_stop_first() -> None:
    """It disconnects a client that sends more than 20 in a round."""
    async with real() as robot:
        found = await Connection.open(robot.run / "guard/ros.sock", HELLO)
        answered: list[str] = []

        async def ask(name: str, command: Keep | Stop) -> str | None:
            result = await found.ask(command)
            answered.append(name)
            return result.error

        async def listen() -> None:
            while True:
                await found.hear()

        listening = asyncio.create_task(listen())
        asked = [asyncio.create_task(ask(str(n), KEEP)) for n in range(60)]
        await asyncio.sleep(0)
        stop = asyncio.create_task(ask("stop", STOP))
        assert set(await asyncio.gather(*asked)) <= {"no_lease", "board_not_known"}  # the board may still be silent
        assert await stop is None
        assert answered.index("stop") < 30
        assert [n for n in answered if n != "stop"] == [str(n) for n in range(60)]
        assert not listening.done()
        listening.cancel()
        await found.close()
