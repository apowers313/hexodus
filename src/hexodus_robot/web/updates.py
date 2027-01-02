"""Asks the update service on the host: one line, one answer (section 15.1)."""

import asyncio
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hexodus.wire.lines import Lines, LineTooLong
from hexodus.wire.messages import Message, Refusal, parse
from hexodus_robot.messages.http import AskLogLines, LogLine, LogLines
from hexodus_robot.messages.update import Action, LoggedLine, LogsRequest, UpdateResult, UpdateStatus
from hexodus_robot.web.check import WORDS
from hexodus_robot.web.refused import Refused

ANSWER_WITHIN = 60.0  # seconds: before accepting an action the service may ask guard and release page
PIECE = 65536


async def _ask(path: Path, action: str, version: str | None = None) -> tuple[Lines, UpdateStatus | UpdateResult]:
    return await _send(path, parse("update.sock.in", _json(action, version)))


async def _send(path: Path, request: Message) -> tuple[Lines, UpdateStatus | UpdateResult]:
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


START = datetime(1970, 1, 1, tzinfo=UTC)
MICROSECOND = timedelta(microseconds=1)
_RESULT = re.compile(rf"({'|'.join(WORDS.values())}) +(\S.*)")
_RESULTS = {"ok": "ok", "WRONG": "wrong", "not checked": "not_checked"}
_LEVEL = re.compile(r"(INFO|WARNING|ERROR|CRITICAL) [\w.]+: ")


def _line(line: LoggedLine) -> LogLine:
    """As a person reads it: without the names of our modules, and the system check with its result."""
    time = (START + line.time * MICROSECOND).isoformat(timespec="microseconds").replace("+00:00", "Z")
    if line.part != "website":
        return LogLine(time=time, part=line.part, text=line.text)
    if checked := _RESULT.fullmatch(line.text):
        return LogLine.model_validate(
            {"time": time, "part": "system", "text": checked[2], "result": _RESULTS[checked[1]]}
        )
    text = _LEVEL.sub(lambda level: "" if level[1] == "INFO" else f"{level[1].capitalize()}: ", line.text, count=1)
    return LogLine(time=time, part="website", text=text)


async def log_lines(path: Path, ask: AskLogLines) -> LogLines:
    """Some lines of the log, newest first. Raises Refused."""
    before = ask.before and str((datetime.fromisoformat(ask.before) - START) // MICROSECOND)
    try:
        request = LogsRequest(t="logs", lines=str(ask.lines), before=before or None, part=ask.part)
    except ValueError:  # before 1970
        raise Refused("bad_message", "before: no such time") from None
    try:
        lines, answer = await _send(path, request)
    except Refused as refused:
        if refused.code != "bad_message":
            raise
        text = "This robot's system software is too old to show log lines here. Download the logs instead."
        raise Refused("needs_host", text) from None
    try:
        size = (answer.bytes or 0) if isinstance(answer, UpdateResult) else 0
        async with asyncio.timeout(ANSWER_WITHIN):
            data = await lines.read_bytes(size)
        found = [LoggedLine.model_validate_json(line) for line in data.splitlines()]
    except (TimeoutError, asyncio.IncompleteReadError, ValueError):
        raise Refused("internal", "The update service did not answer.") from None
    finally:
        await lines.close()
    more = len(found) >= ask.lines  # more than asked for: all lines of one time, which the host never divides
    if more and found[0].time != found[-1].time:
        # Lines written at once have one time. Those at the end may not be all of theirs: they come with the next ones
        found = [line for line in found if line.time != found[-1].time]
    shown = [_line(line) for line in found if line.text != "INFO __main__: System check:"]
    return LogLines(
        lines=[line for line in shown if ask.part in (None, line.part)],
        before=_line(found[-1]).time if more else None,
    )
