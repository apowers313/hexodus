"""Pictures, videos and recordings for the owner, kept in recordings/media/ until deleted.

media/picture-000012-20261230T211405Z.jpg          the number gives the order, also when the clock was wrong
media/video-000013-20261230T211500Z.webm           and beside it .jpg, its first picture
media/recording-000014-20261230T212000Z.mcap       everything at once (everything.py)

A video goes on without a client: until somebody ends it, its time is up, or the card is nearly full.
"""

import asyncio
import contextlib
import logging
import os
import pwd
import re
import struct
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, NamedTuple, Self

from hexodus.codes import ERRORS
from hexodus.wire import clock
from hexodus.wire.lines import Lines, LineTooLong
from hexodus.wire.messages import MAX_TO_GUARD, Message, Refusal, parse
from hexodus.wire.messages.sensors import SensorRequest
from hexodus.wire.sensors import Answer, SensorReader
from hexodus_robot import files, paths
from hexodus_robot.messages.http import (
    LONGEST_VIDEO,
    MEDIA_NAME,
    MediaFile,
    MediaList,
    RecordingState,
    VideoEnd,
    VideoNow,
    VideoState,
)
from hexodus_robot.messages.media import (
    AskRecording,
    AskVideo,
    DeleteMedia,
    EndRecording,
    EndVideo,
    ListMedia,
    MediaDone,
    MediaRefused,
    RecordEverything,
    RecordVideo,
    TakePicture,
)
from hexodus_robot.recorder import everything as whole
from hexodus_robot.recorder import store, webm
from hexodus_robot.recorder.everything import Everything
from hexodus_robot.transport import LineServer

CLUSTER = 2.0  # seconds between two writes: what a power cut can cost
CAMERA_WAKES = 8000  # milliseconds: a resting camera needs a moment
AGAIN = 0.5  # seconds until a camera that is gone is looked for again
SHORTEST = 1 / 15  # seconds between two pictures of a video
ENCODER = 10.0  # seconds: a program that needs longer for one picture hangs
NAME = re.compile(MEDIA_NAME)
STAMP = "%Y%m%dT%H%M%SZ"
KINDS: dict[str, Literal["picture", "video", "recording"]] = {".jpg": "picture", ".webm": "video", ".mcap": "recording"}

log = logging.getLogger("media")


class _Encoder:
    """hexodus-video: one JPEG in, one VP8 picture out."""

    def __init__(self, process: asyncio.subprocess.Process) -> None:
        self._process = process

    @classmethod
    async def start(cls) -> Self:
        program = paths.video_program()
        if program is None:
            raise Refusal("not_supported", "The program that makes videos is not installed here.")
        pipe = asyncio.subprocess.PIPE
        try:
            return cls(await asyncio.create_subprocess_exec(program, stdin=pipe, stdout=pipe))
        except OSError as error:
            raise Refusal("internal", f"The program that makes videos cannot start: {error.strerror}") from None

    async def turn(self, jpeg: bytes, at: int, alone: bool) -> bytes:
        """Empty when the picture could not be used. Raises OSError when the program has ended or hangs."""
        assert self._process.stdin
        assert self._process.stdout
        try:
            async with asyncio.timeout(ENCODER):
                self._process.stdin.write((b"k" if alone else b"-") + struct.pack("<II", at, len(jpeg)) + jpeg)
                await self._process.stdin.drain()
                (size,) = struct.unpack("<I", await self._process.stdout.readexactly(4))
                return await self._process.stdout.readexactly(size)
        except asyncio.IncompleteReadError:
            raise ConnectionResetError("it has ended") from None

    async def close(self) -> None:
        with contextlib.suppress(ProcessLookupError):
            self._process.kill()  # it keeps nothing that would be lost
        await self._process.communicate()  # not wait(): with an answer that nobody read, that would never return


class _Video:
    """One video while it is being recorded."""

    def __init__(self, path: Path, longest: float) -> None:
        self.path, self.longest = path, longest
        self.begun = clock.now()
        self.waiting = False
        self.end = asyncio.Event()
        self.task: asyncio.Task[None] | None = None

    def now(self) -> VideoNow:
        passed = round(clock.now() - self.begun, 1)
        return VideoNow(name=self.path.name, seconds=passed, longest=self.longest, waiting=self.waiting)


class _First(NamedTuple):
    encoder: _Encoder
    reader: SensorReader
    answer: Answer


class Media:
    """Raises Refusal for what cannot be done. Files are touched in threads: a card can take a second."""

    def __init__(
        self,
        folder: Path,
        camera: Path | None,  # its socket
        room: Callable[[], int],  # bytes that may still be written
        everything: Everything | None = None,
        *,
        clock_set: Callable[[], bool] = clock.is_set,
    ) -> None:
        self._folder, self._camera, self._room, self._clock_set = folder, camera, room, clock_set
        self._everything = everything or Everything({}, None, room)
        self._video: _Video | None = None
        self._last: VideoEnd | None = None
        self._number = 0
        self._begins = asyncio.Lock()  # one picture or beginning at a time
        self._lengths: dict[str, float] = {}

    # ------------------------------------------------------------ files

    def start(self) -> None:
        """Repairs what a power cut left. Blocking. Raises OSError when there can be no folder."""
        self._folder.mkdir(parents=True, exist_ok=True)
        for path in self._folder.iterdir():
            try:
                if path.suffix == ".new":
                    path.unlink()
                elif NAME.match(path.name) and path.suffix != ".jpg" and _length(path) is None:
                    self._finish(path)
            except OSError as error:
                log.warning("%s could not be repaired: %s", path.name, error.strerror)
            except Exception:  # one strange file never keeps the others, or the recorder, from working
                log.exception("%s could not be repaired", path.name)

    def _finish(self, path: Path) -> None:
        try:
            if path.suffix == ".mcap":
                log.warning("%s had no proper end: %d messages were saved", path.name, whole.complete(path))
            else:
                log.info("%s: %.0f s", path.name, webm.complete(path))
        except (webm.Damaged, whole.Damaged):
            log.warning("%s holds nothing and is deleted", path.name)
            _remove(path)

    def files(self) -> list[MediaFile]:
        """Newest first."""
        found = [f for path in self._folder.glob("*-*") if NAME.match(path.name) and (f := self._about(path))]
        return sorted(found, key=lambda f: f.name.split("-")[1], reverse=True)

    def _about(self, path: Path) -> MediaFile | None:
        try:
            size = path.stat().st_size
            if path.suffix != ".jpg" and path.name not in self._lengths and (length := _length(path)):
                self._lengths[path.name] = length
        except OSError:
            return None  # deleted meanwhile
        stamp = path.stem.split("-", 2)[2]
        return MediaFile(
            name=path.name,
            kind=KINDS[path.suffix],
            bytes=size,
            time=None if stamp == "no-date" else f"{datetime.strptime(stamp, STAMP).isoformat()}Z",
            seconds=self._lengths.get(path.name),
        )

    def _new(self, kind: str, ending: str) -> Path:
        numbers = [int(p.name.split("-")[1]) for p in self._folder.iterdir() if NAME.match(p.name)]
        self._number = 1 + max(self._number, *numbers, 0)
        stamp = datetime.fromtimestamp(time.time(), UTC).strftime(STAMP) if self._clock_set() else "no-date"
        return self._folder / f"{kind}-{self._number:06}-{stamp}.{ending}"

    async def _need_room(self) -> None:
        if await asyncio.to_thread(self._room) <= 0:
            raise Refusal(
                "no_space", "The robot's storage is nearly full. Delete pictures, videos or recordings first."
            )

    # ------------------------------------------------------------ what can be asked for

    async def everything(self) -> MediaList:
        found, room = await asyncio.to_thread(lambda: (self.files(), self._room()))
        return MediaList(files=found, room=max(0, room))

    def state(self) -> VideoState:
        return VideoState(video=self._video.now() if self._video else None, last=self._last)

    async def picture(self) -> MediaFile:
        async with self._begins:
            await self._need_room()
            reader = await self._connect()
            try:
                answer = await _ask(reader, CAMERA_WAKES)
            finally:
                await reader.close()
            with _card():
                path = await asyncio.to_thread(self._new, "picture", "jpg")
                await asyncio.to_thread(files.write, path, answer.data[0], 0o644)
        file = self._about(path)
        assert file
        return file

    async def begin(self, seconds: float | None) -> VideoState:
        """Returns when the first picture is there."""
        async with self._begins:
            if self._video:
                raise Refusal("busy", "A video is being recorded already.")
            await self._need_room()
            first = await self._first()
            try:
                with _card():
                    path = await asyncio.to_thread(self._new, "video", "webm")
                    part = first.answer.item.parts[0]
                    await asyncio.to_thread(files.write, path, webm.head(part.width or 0, part.height or 0), 0o644)
                    await asyncio.to_thread(files.write, _cover(path), first.answer.data[0], 0o644)
            except BaseException:
                await first.encoder.close()
                await first.reader.close()
                raise
            self._video = _Video(path, min(seconds or LONGEST_VIDEO, LONGEST_VIDEO))
            self._video.task = asyncio.create_task(self._record(self._video, first))
            return self.state()

    async def end(self) -> VideoState:
        """Returns when the file is finished. Without a video it changes nothing."""
        if (video := self._video) and video.task:
            video.end.set()
            await asyncio.wait([video.task])
        return self.state()

    async def delete(self, name: str) -> None:
        made = self._everything.recording
        if name in {p.path.name for p in (self._video, made) if p}:
            raise Refusal("busy", "This is still being recorded. End it first.")
        with _card():
            if not await asyncio.to_thread(_remove, self._folder / name):
                raise Refusal("not_found", "The robot has no picture, video or recording of that name.")

    async def close(self) -> None:
        if (video := self._video) and video.task:
            video.task.cancel()
            await asyncio.wait([video.task])
        await self._everything.close()

    # ------------------------------------------------------------ everything

    def recording(self) -> RecordingState:
        return self._everything.state()

    async def record(self, seconds: float | None) -> RecordingState:
        async with self._begins:
            if self._everything.recording:
                raise Refusal("busy", "Everything is being recorded already.")
            await self._need_room()
            with _card():
                path = await asyncio.to_thread(self._new, "recording", "mcap")
                await self._everything.begin(path, seconds)
            return self.recording()

    async def end_recording(self) -> RecordingState:
        """Returns when the file is finished. Without a recording it changes nothing."""
        await self._everything.end()
        return self.recording()

    # ------------------------------------------------------------ one video

    async def _connect(self) -> SensorReader:
        if self._camera is None:
            raise Refusal("not_supported", "This robot has no camera.")
        try:
            return await SensorReader.connect(self._camera)
        except OSError:
            raise Refusal(
                "sensor_missing", "The camera program is not responding. It restarts automatically."
            ) from None

    async def _first(self) -> _First:
        encoder = await _Encoder.start()
        try:
            reader = await self._connect()
            try:
                return _First(encoder, reader, await _ask(reader, CAMERA_WAKES))
            except BaseException:
                await reader.close()
                raise
        except BaseException:
            await encoder.close()
            raise

    async def _record(self, video: _Video, first: _First) -> None:
        why: Literal["asked", "time", "no_space", "failed"] = "failed"
        waiting: list[webm.Picture] = []  # not yet on the card
        try:
            why = await self._pictures(video, first, waiting)
        except OSError as error:
            log.warning("%s ended: %s", video.path.name, error.strerror or error)
        finally:
            try:
                await asyncio.shield(asyncio.to_thread(self._close, video.path, waiting))
            finally:
                await first.encoder.close()
                self._last, self._video = VideoEnd(name=video.path.name, why=why), None

    def _close(self, path: Path, waiting: list[webm.Picture]) -> None:
        try:
            if waiting:
                _append(path, waiting)
            self._finish(path)
        except OSError as error:  # what is on the card already is finished at the next start
            log.warning("%s could not be finished: %s", path.name, error.strerror)

    async def _pictures(
        self, video: _Video, first: _First, waiting: list[webm.Picture]
    ) -> Literal["asked", "time", "no_space"]:
        """Until the video ends. Raises OSError when the card or the encoder fails."""
        reader: SensorReader | None = first.reader
        answer: Answer | None = first.answer
        start = first.answer.item.taken
        try:
            while True:
                if answer:
                    at = max(round((answer.item.taken - start) * 1000), 0)
                    if waiting and at - waiting[0].at >= CLUSTER * 1000:
                        await _bring(video.path, waiting)
                        if await asyncio.to_thread(self._room) <= 0:
                            return "no_space"
                    begun = clock.now()
                    if data := await first.encoder.turn(answer.data[0], at, not waiting):
                        waiting.append(webm.Picture(at, data))
                    took = clock.now() - begun
                    # It rests as long as it has worked: never more than half of a core, whatever the camera gives.
                    pause = max(took, SHORTEST - took)
                else:
                    pause = AGAIN
                left = video.begun + video.longest - clock.now()
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(max(0.0, min(pause, left))):
                        await video.end.wait()
                if video.end.is_set():
                    return "asked"
                if clock.now() >= video.begun + video.longest:
                    return "time"
                after = answer.item.number if answer else None
                try:
                    reader = reader or await self._connect()
                    answer = await _ask(reader, 1000, after)
                    video.waiting = False
                except Refusal as refusal:
                    if not video.waiting:
                        log.info("%s waits for the camera: %s", video.path.name, refusal)
                    video.waiting, answer = True, None
                    if refusal.code == "sensor_missing" and reader:
                        await reader.close()
                        reader = None
        finally:
            if reader:
                await reader.close()


async def _ask(reader: SensorReader, wait_ms: int, after: int | None = None) -> Answer:
    try:
        return await reader.ask(SensorRequest(want={"color": "jpeg"}, after=after, wait_ms=wait_ms))
    except ConnectionError:
        raise Refusal("sensor_missing", "The camera program is not responding. It restarts automatically.") from None


@contextlib.contextmanager
def _card() -> Any:
    try:
        yield
    except OSError as error:
        log.warning("The card: %s", error.strerror)
        raise Refusal("no_space", f"The robot's storage cannot be written: {error.strerror}.") from None


def _cover(video: Path) -> Path:
    return video.with_name(video.name + ".jpg")


def _length(path: Path) -> float | None:
    """None: it has no end yet."""
    if path.suffix == ".mcap":
        return store.length(path)
    try:
        return webm.seconds(path)
    except webm.Damaged:
        return None


def _append(path: Path, pictures: list[webm.Picture]) -> None:
    with path.open("ab") as file:
        file.write(webm.cluster(pictures))
        file.flush()
        os.fsync(file.fileno())


async def _bring(path: Path, waiting: list[webm.Picture]) -> None:
    """Empties `waiting` onto the card. When this program ends meanwhile, the write is waited for and not done again."""
    work = asyncio.ensure_future(asyncio.to_thread(_append, path, waiting.copy()))
    try:
        await asyncio.shield(work)
    finally:
        await asyncio.wait([work])
        if not work.exception():
            waiting.clear()


def _remove(path: Path) -> bool:
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    _cover(path).unlink(missing_ok=True)
    files.sync_folder(path.parent)
    return True


# ---------------------------------------------------------------- the socket


def _welcome() -> set[int]:
    """Who may ask: the web program, which knows who has signed in. Without its account, as in a test, ourselves."""
    with contextlib.suppress(KeyError):
        return {pwd.getpwnam("hexodus-web").pw_uid, os.getuid()}
    return {os.getuid()}


async def serve(media: Media) -> None:
    """For as long as the recorder runs. What goes wrong here never costs the recording of the robot's data."""
    welcome = _welcome()

    async def handle(lines: Lines) -> None:
        if lines.peer not in welcome:
            log.warning("The account %s may not ask for pictures and videos", lines.peer)
            return
        try:
            line = await lines.read()
            if line is None:
                return
            answer: Message = await _answer(media, parse("recorder.sock.in", line))
        except LineTooLong:
            return
        except Refusal as refusal:
            answer = MediaRefused(t="refused", error=refusal.code, message=refusal.text or ERRORS[refusal.code].text)
        except Exception:
            log.exception("A mistake of our own")
            answer = MediaRefused(t="refused", error="internal", message=ERRORS["internal"].text)
        await lines.send(answer.to_line())

    server = LineServer(paths.recorder_socket(), handle, MAX_TO_GUARD, mode=0o666)
    try:
        await asyncio.to_thread(media.start)
        await server.start()
    except OSError as error:
        log.error("Pictures and videos cannot be kept: %s", error)
        return
    try:
        await asyncio.Event().wait()
    finally:
        await server.close()
        await media.close()


async def _answer(media: Media, request: object) -> MediaDone:
    match request:
        case ListMedia():
            return MediaDone(t="done", list=await media.everything())
        case TakePicture():
            return MediaDone(t="done", file=await media.picture())
        case RecordVideo():
            return MediaDone(t="done", video=await media.begin(request.seconds))
        case EndVideo():
            return MediaDone(t="done", video=await media.end())
        case AskVideo():
            return MediaDone(t="done", video=media.state())
        case RecordEverything():
            return MediaDone(t="done", recording=await media.record(request.seconds))
        case EndRecording():
            return MediaDone(t="done", recording=await media.end_recording())
        case AskRecording():
            return MediaDone(t="done", recording=media.recording())
        case DeleteMedia():
            await media.delete(request.name)
            return MediaDone(t="done")
        case _:
            raise AssertionError(request)
