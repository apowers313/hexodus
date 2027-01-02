"""Pictures, videos and recordings: the recorder does what is asked, and this program reads the files (section 12.3)."""

import asyncio
from typing import Any, Literal

from fastapi.responses import FileResponse

from hexodus.wire.lines import Lines, LineTooLong
from hexodus.wire.messages import Message, parse
from hexodus_robot import paths
from hexodus_robot.messages.media import MediaAnswer, MediaRefused
from hexodus_robot.web.refused import Refused

LONGEST_LIST = 4_000_000  # bytes: about 25,000 files
ANSWER = 25.0  # seconds: a resting camera and a slow card together


async def ask_recorder(request: Message, want: Literal["list", "file", "video", "recording", ""] = "") -> Any:
    """What the answer holds under that name. Raises Refused."""
    try:
        async with asyncio.timeout(ANSWER):
            lines = await Lines.connect(paths.recorder_socket(), LONGEST_LIST)
            try:
                await lines.send(request.to_line())
                line = await lines.read()
            finally:
                await lines.close()
    except (OSError, LineTooLong):  # TimeoutError is an OSError
        line = None
    if line is None:
        raise Refused("recorder_missing")
    answer: MediaAnswer = parse("recorder.sock.out", line)
    if isinstance(answer, MediaRefused):
        raise Refused(answer.error, answer.message)
    return getattr(answer, want) if want else None


async def media_file(name: str, cover: bool = False) -> FileResponse:
    """`name` has the form of MEDIA_NAME."""
    path = paths.media_dir() / name
    if cover and path.suffix == ".webm":
        path = path.with_name(path.name + ".jpg")
    elif cover and path.suffix == ".mcap":
        raise Refused("not_found", "A recording has no picture to show.")
    if not await asyncio.to_thread(path.is_file):
        raise Refused("not_found", "The robot has no picture, video or recording of that name.")
    return FileResponse(path, media_type=_TYPES[path.suffix])


_TYPES = {".jpg": "image/jpeg", ".webm": "video/webm", ".mcap": "application/octet-stream"}
