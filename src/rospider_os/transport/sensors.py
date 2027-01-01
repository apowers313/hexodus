"""The reader's end of a sensor socket (section 11.6)."""

import asyncio
from pathlib import Path
from typing import NamedTuple, Self

from rospider_os.messages.channels import parse
from rospider_os.messages.common import Refusal
from rospider_os.messages.sensors import SensorAnswer, SensorError, SensorItem, SensorRequest
from rospider_os.transport.lines import Lines, LineTooLong

ANSWER = 3.0  # seconds beyond the time that a request may wait: a program that has not answered by then hangs


class Answer(NamedTuple):
    line: bytes  # as it came, for a reader that passes it on
    item: SensorItem
    data: list[bytes]  # one for each of item.parts


class SensorReader:
    """One connection to a sensor socket; one request at a time."""

    def __init__(self, lines: Lines) -> None:
        self._lines = lines

    @classmethod
    async def connect(cls, path: Path) -> Self:
        """Raises OSError when the sensor program does not run."""
        return cls(await Lines.connect(path))

    async def ask(self, request: SensorRequest) -> Answer:
        """Raises Refusal with the sensor's code, and ConnectionError when the program ends, hangs or sends something
        that is no answer. Then this connection is of no use any more."""
        try:
            async with asyncio.timeout(request.wait_ms / 1000 + ANSWER):
                return await self._ask(request)
        except ConnectionError:
            raise
        except (OSError, LineTooLong, asyncio.IncompleteReadError) as error:  # TimeoutError is an OSError
            raise ConnectionResetError(f"The sensor program gives no answer: {error!r}") from None

    async def _ask(self, request: SensorRequest) -> Answer:
        await self._lines.send(request.to_line())
        line = await self._lines.read()
        if line is None:
            raise ConnectionResetError("The sensor program has ended")
        try:
            answer: SensorAnswer = parse("sensors.out", line)
        except Refusal as refusal:
            raise ConnectionResetError(f"The sensor program sent a line that is no answer: {refusal.text}") from None
        if isinstance(answer, SensorError):
            raise Refusal(answer.error, answer.message or "")
        if [(part.kind, part.as_) for part in answer.parts] != list(request.want.items()):
            raise ConnectionResetError("The sensor program sent something that was not asked for")
        return Answer(line, answer, [await self._lines.read_bytes(part.bytes) for part in answer.parts])

    async def close(self) -> None:
        await self._lines.close()
