"""Asks the update service on the host: one line, one answer (section 15.1)."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

from rospider_os.messages import Refusal, parse
from rospider_os.messages.update import Action, UpdateResult, UpdateStatus
from rospider_os.transport import Lines, LineTooLong
from rospider_os.web.refused import Refused

ANSWER_WITHIN = 60.0  # seconds: before accepting an action the service may ask guard and release page
PIECE = 65536


async def _ask(path: Path, action: str, version: str | None = None) -> tuple[Lines, UpdateStatus | UpdateResult]:
    request = parse("update.sock.in", _json(action, version))
    try:
        lines = await Lines.connect(path)
    except OSError:
        text = "The update service is not running. On a laptop there is none."
        raise Refused("not_supported", text) from None
    try:
        async with asyncio.timeout(ANSWER_WITHIN):
            await lines.send(request.to_line())
            line = await lines.read()
        answer = parse("update.sock.out", line or b"")
    except BaseException as error:
        await lines.close()
        if isinstance(error, (TimeoutError, ConnectionError, LineTooLong, Refusal)):
            raise Refused("internal", "The update service did not answer.") from None
        raise
    if not answer.ok:
        await lines.close()
        raise Refused(answer.error or "internal", answer.message or "")
    return lines, answer


def _json(action: str, version: str | None) -> str:
    return f'{{"t":"{action}"}}' if version is None else f'{{"t":"{action}","version":"{version}"}}'


async def status(path: Path) -> UpdateStatus:
    lines, answer = await _ask(path, "status")
    await lines.close()
    if not isinstance(answer, UpdateStatus):
        raise Refused("internal", "The update service did not answer.")
    return answer


async def act(path: Path, action: Action, version: str | None = None) -> UpdateResult:
    """Returns when it is accepted. Raises Refused."""
    lines, answer = await _ask(path, action, version)
    await lines.close()
    if not isinstance(answer, UpdateResult):
        raise Refused("internal", "The update service did not answer.")
    return answer


async def log_text(path: Path) -> AsyncIterator[bytes]:
    """The log lines of all programs, piece by piece."""
    lines, answer = await _ask(path, "logs")
    try:
        left = (answer.bytes or 0) if isinstance(answer, UpdateResult) else 0
        while left > 0:
            piece = await lines.read_bytes(min(left, PIECE))
            left -= len(piece)
            yield piece
    except asyncio.IncompleteReadError as error:
        yield error.partial + b"\n(The log ends here: the update service closed the connection.)\n"
    finally:
        await lines.close()
