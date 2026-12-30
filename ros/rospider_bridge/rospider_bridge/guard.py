"""The one connection to the guard."""

import asyncio
from collections.abc import Callable
from pathlib import Path

from rospider_os.messages import Refusal, parse
from rospider_os.messages.guard import Command, Event, GuardHello, Hello, Result, State
from rospider_os.transport import Lines, LineTooLong

SILENT = 2.0  # seconds without a line, while a state should come every round: the guard hangs
ANSWER_WITHIN = 10.0  # seconds. `arm` waits for all joints, `take` until the robot has settled


class Guard:
    """Sends commands and gives each its answer. States, events and answers nobody waits for go to `heard`."""

    def __init__(self, path: Path, name: str, heard: Callable[[GuardHello | State | Event | Result], None]) -> None:
        self._path, self._name, self._heard = path, name, heard
        self._lines: Lines | None = None
        self._waiting: dict[int, asyncio.Future[Result]] = {}
        self._number = 0

    def next_id(self) -> int:
        self._number += 1
        return self._number

    async def run(self) -> None:
        """One connection, from its start to its end. Raises OSError when the guard does not run, or hangs."""
        lines = await Lines.connect(self._path)
        try:
            await lines.send(Hello(t="hello", v=1, name=self._name).to_line())
            self._lines = lines
            while (line := await asyncio.wait_for(lines.read(), SILENT)) is not None:
                try:
                    message = parse("ros.sock.out", line)
                except Refusal:
                    continue  # of a later version; a state that is not understood is one that is missing
                waiting = self._waiting.pop(message.id, None) if isinstance(message, Result) and message.id else None
                if waiting is None:
                    self._heard(message)
                elif not waiting.done():
                    waiting.set_result(message)
        except LineTooLong:
            pass
        finally:
            self._lines = None
            for future in self._waiting.values():
                if not future.done():
                    future.set_exception(ConnectionResetError("The guard has closed the connection"))
            self._waiting.clear()
            await lines.close()

    def send(self, command: Command) -> bool:
        """At once or not at all: a command that waited would be old. False: it was not sent."""
        return self._lines is not None and self._lines.offer(command.to_line())

    async def ask(self, command: Command) -> Result:
        """The answer to one command. Raises Refusal with guard_silent when none comes."""
        number = self.next_id()
        waiting = self._waiting[number] = asyncio.get_running_loop().create_future()
        try:
            if self._lines is None:
                raise Refusal("guard_silent")
            await self._lines.send(command.model_copy(update={"id": number}).to_line())
            async with asyncio.timeout(ANSWER_WITHIN):
                return await waiting
        except (TimeoutError, ConnectionError):
            raise Refusal("guard_silent") from None
        finally:
            self._waiting.pop(number, None)
