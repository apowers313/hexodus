"""One recording of everything, for the owner: beside what the ring holds, every picture of the camera with its depth,
and all of it also while the motors are off. Kept in recordings/media/ until deleted, as pictures and videos are.

media/recording-000014-20270102T101500Z.mcap      the topics of the ring, and /camera, /camera/color, /camera/depth

It goes on without a client: until somebody ends it, its time is up, or the card is nearly full.
"""

import asyncio
import contextlib
import logging
import os
import struct
import threading
import time
import zlib
from collections.abc import Callable, Mapping
from io import BytesIO
from pathlib import Path
from typing import IO, Any, Literal

from mcap.data_stream import ReadDataStream, RecordBuilder
from mcap.opcode import Opcode
from mcap.records import (
    Channel,
    Chunk,
    ChunkIndex,
    DataEnd,
    Footer,
    Message,
    Metadata,
    MetadataIndex,
    Schema,
    Statistics,
)
from mcap.stream_reader import breakup_chunk
from mcap.writer import Writer

from hexodus.wire import clock
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.sensors import Form, SensorRequest
from hexodus.wire.sensors import Answer, SensorReader
from hexodus_robot import settings
from hexodus_robot.messages.http import LONGEST_VIDEO, RecordingNow, RecordingState, VideoEnd
from hexodus_robot.recorder import viewer
from hexodus_robot.recorder.store import FORMAT, LARGEST, Item

FLUSH = 2.0  # seconds between two writes of what is small: what a power cut can cost
AGAIN = 0.5  # seconds until a camera that gives nothing is asked again
CHUNK = 1 << 21  # bytes before packing, about four pictures with depth. Each costs memory until the file is finished
WAITING = 4_000_000  # bytes of state and scans that may wait for a slow card
MAGIC = b"\x89MCAP0\r\n"

log = logging.getLogger("everything")
type Why = Literal["asked", "time", "no_space", "failed"]


class Damaged(Exception):
    """Nothing in the file can be read."""


class Recording:
    """One file while it is written. Pictures go to it one by one, so a slow card costs pictures and never memory."""

    def __init__(self, path: Path, longest: float) -> None:
        self.path, self.longest, self.begun = path, longest, clock.now()
        self.waiting = False  # the camera gives nothing now
        self.pictures = self.missed = 0
        self.end = asyncio.Event()
        self.task: asyncio.Task[None] | None = None
        self._items: list[Item] = []
        self._size = 0
        self._lock = threading.Lock()  # round the writer: pictures and state come from two threads
        self._file: IO[bytes] | None = None
        self._writer: Writer | None = None
        self._channels: dict[str, int] = {}
        self._offset = 0.0
        self._lenses: dict[str, Any] = {}  # only the first answer on a connection has them

    def now(self) -> RecordingNow:
        size = self._file.tell() if self._file and not self._file.closed else 0
        return RecordingNow(
            name=self.path.name,
            seconds=round(clock.now() - self.begun, 1),
            longest=self.longest,
            bytes=size,
            pictures=self.pictures,
            missed=self.missed,
            waiting=self.waiting,
        )

    def add(self, item: Item) -> None:
        if self._size < WAITING or item.topic == "/event":
            self._items.append(item)
            self._size += len(item.data)

    # ------------------------------------------------------------ in threads

    def open(self, schemas: Mapping[str, tuple[str, bytes]], camera: str | None, hello: Item | None) -> None:
        """Raises OSError."""
        about = {"about": settings.about_path().read_text(), "settings": settings.joined_path().read_text()}
        self._file = self.path.open("xb")
        self._writer = writer = Writer(self._file, chunk_size=CHUNK)
        writer.start(library="hexodus")
        for topic, (name, schema) in schemas.items():
            self._channels[topic] = writer.register_channel(
                topic, "json", writer.register_schema(name, "jsonschema", schema)
            )
        for topic, (name, encoding, schema) in viewer.pictures(camera).items() if camera else ():
            form = "json" if encoding == "jsonschema" else "cdr"
            self._channels[topic] = writer.register_channel(topic, form, writer.register_schema(name, encoding, schema))
        self._offset = time.time() - clock.now()
        writer.add_metadata("hexodus", {"format": FORMAT})
        writer.add_metadata("clock", {"offset": repr(self._offset)})
        for name, text in about.items():  # so that the robot can be shown as it was, also by another computer
            writer.add_metadata(name, {"json": text})
        if hello:
            self._put(hello.topic, clock.now(), hello.data)
        self._bring()

    def _put(self, topic: str, now: float, data: bytes, number: int = 0) -> None:
        assert self._writer
        when = max(0, round((now + self._offset) * 1e9))
        self._writer.add_message(self._channels[topic], when, data, when, number)

    def picture(self, name: str, answer: Answer) -> None:
        item = answer.item
        self._lenses |= {part.kind: part.lens for part in item.parts if part.lens}
        about = item.model_copy(
            update={"parts": [p.model_copy(update={"lens": self._lenses.get(p.kind)}) for p in item.parts]}
        )
        with self._lock:
            if not self._writer:
                return  # it has just ended
            self._put(f"/{name}", item.taken, about.model_dump_json(by_alias=True).encode(), item.number)
            for part, data in zip(item.parts, answer.data, strict=True):
                message = viewer.picture(part, data, item.frame, item.taken + self._offset)
                self._put(f"/{name}/{part.kind}", item.taken, message, item.number)
        self.pictures += 1

    def _bring(self) -> int:
        """What has come goes to the operating system. Returns the file to be brought to the card."""
        items, self._items, self._size = self._items, [], 0
        for item in items:
            self._put(item.topic, item.now, item.data)
        assert self._writer
        assert self._file
        self._writer.flush()
        self._file.flush()
        return self._file.fileno()

    def flush(self) -> None:
        with self._lock:
            number = self._bring()
        os.fsync(number)  # without the lock: a card can take a second, and meanwhile pictures go on

    def close(self) -> None:
        with self._lock:
            if not self._writer or not self._file:
                return
            with self._file:
                try:
                    self._bring()
                    self._writer.finish()
                    self._file.flush()
                    os.fsync(self._file.fileno())
                finally:
                    self._writer = None


class Everything:
    """What the recorder hears is passed on here; while somebody has asked for a recording it is kept."""

    def __init__(
        self,
        schemas: Mapping[str, tuple[str, bytes]],
        camera: tuple[str, Path, list[str]] | None,  # name, socket, kinds
        room: Callable[[], int],
    ) -> None:
        self._schemas, self._camera, self._room = schemas, camera, room
        self.hello: Item | None = None
        self.recording: Recording | None = None
        self._last: VideoEnd | None = None

    def add(self, item: Item) -> None:
        if item.topic == "/hello":
            self.hello = item
        if self.recording:
            self.recording.add(item)

    def state(self) -> RecordingState:
        return RecordingState(recording=self.recording.now() if self.recording else None, last=self._last)

    async def begin(self, path: Path, seconds: float | None) -> None:
        """Raises OSError."""
        recording = Recording(path, min(seconds or LONGEST_VIDEO, LONGEST_VIDEO))
        name = self._camera[0] if self._camera else None
        try:
            await asyncio.to_thread(recording.open, self._schemas, name, self.hello)
        except BaseException:
            await asyncio.to_thread(path.unlink, missing_ok=True)
            raise
        self.recording = recording
        recording.task = asyncio.create_task(self._record(recording))

    async def end(self) -> None:
        """Returns when the file is finished."""
        if (recording := self.recording) and recording.task:
            recording.end.set()
            await asyncio.wait([recording.task])

    async def close(self) -> None:
        if (recording := self.recording) and recording.task:
            recording.task.cancel()
            await asyncio.wait([recording.task])

    async def _record(self, recording: Recording) -> None:
        why: Why = "failed"
        pictures = asyncio.create_task(self._pictures(recording, *self._camera)) if self._camera else None
        try:
            why = await self._until(recording, pictures)
        except OSError as error:
            log.warning("%s ended: %s", recording.path.name, error.strerror or error)
        finally:
            if pictures:
                pictures.cancel()
            try:
                await asyncio.shield(asyncio.to_thread(self._finish, recording))
            finally:
                self._last, self.recording = VideoEnd(name=recording.path.name, why=why), None

    def _finish(self, recording: Recording) -> None:
        try:
            recording.close()
        except OSError as error:  # what is on the card already is finished at the next start
            log.warning("%s could not be finished: %s", recording.path.name, error.strerror)

    async def _until(self, recording: Recording, pictures: asyncio.Task[None] | None) -> Why:
        """Raises OSError when the card fails."""
        while True:
            left = recording.begun + recording.longest - clock.now()
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(max(0.0, min(FLUSH, left))):
                    await recording.end.wait()
            if recording.end.is_set():
                return "asked"
            if clock.now() >= recording.begun + recording.longest:
                return "time"
            if pictures and pictures.done():
                pictures.result()
            await asyncio.to_thread(recording.flush)
            if await asyncio.to_thread(self._room) <= 0:
                return "no_space"

    async def _pictures(self, recording: Recording, name: str, socket: Path, kinds: list[str]) -> None:
        """Every picture, until canceled. Raises OSError when the card fails."""
        want: dict[str, Form] = {"color": "jpeg"}
        if "depth" in kinds:
            want["depth"] = "raw"
        reader: SensorReader | None = None
        last: int | None = None
        try:
            while True:
                try:
                    reader = reader or await SensorReader.connect(socket)
                    answer = await reader.ask(SensorRequest(want=want, after=last, wait_ms=1000))
                except (OSError, Refusal) as error:
                    if not recording.waiting:
                        log.info("%s waits for the camera: %s", recording.path.name, error)
                    recording.waiting = True
                    if isinstance(error, OSError) and reader:
                        await reader.close()
                        reader = None
                    await asyncio.sleep(AGAIN)
                    continue
                recording.waiting = False
                # the numbers begin again with the camera program
                recording.missed += max(0, answer.item.number - last - 1) if last is not None else 0
                last = answer.item.number
                begun = clock.now()
                await asyncio.to_thread(recording.picture, name, answer)
                # It rests as long as it has worked: never more than half of a core, whatever the camera gives.
                await asyncio.sleep(clock.now() - begun)
        finally:
            if reader:
                await reader.close()


# ---------------------------------------------------------------- what a power cut left


def complete(path: Path) -> int:
    """Gives a file that was cut off its end, in place: one of some gigabytes is not copied. Returns its messages.

    Everything up to the last whole chunk stays. Raises Damaged when there is none, and OSError.
    """
    with path.open("r+b") as file:
        if file.read(len(MAGIC)) != MAGIC:
            raise Damaged
        schemas, channels = dict[int, Schema](), dict[int, Channel]()
        chunks, metadata = list[ChunkIndex](), list[MetadataIndex]()
        counts = dict[int, int]()
        size, good = path.stat().st_size, file.tell()
        while record := _next(file, size):
            kind, start, length = record
            if kind == Opcode.CHUNK:
                try:
                    chunk = Chunk.read(ReadDataStream(BytesIO(file.read(length))))
                    found = breakup_chunk(chunk, validate_crc=True) if not channels or _near(start, size) else []
                except Exception:  # damaged bytes: the library raises many types
                    break
                schemas |= {r.id: r for r in found if isinstance(r, Schema)}
                channels |= {r.id: r for r in found if isinstance(r, Channel)}
                here = _indexes(file, size)
                if here is None or (found and not _true(file, here, found)):
                    break
                offsets, numbers, index_length = here
                for channel, number in numbers.items():
                    counts[channel] = counts.get(channel, 0) + number
                chunks.append(
                    ChunkIndex(
                        chunk_length=length + 9,
                        chunk_start_offset=start,
                        compression=chunk.compression,
                        compressed_size=len(chunk.data),
                        message_end_time=chunk.message_end_time,
                        message_index_length=index_length,
                        message_index_offsets=offsets,
                        message_start_time=chunk.message_start_time,
                        uncompressed_size=chunk.uncompressed_size,
                    )
                )
            elif kind == Opcode.METADATA:
                try:
                    name = Metadata.read(ReadDataStream(BytesIO(file.read(length)))).name
                except Exception:
                    break
                metadata.append(MetadataIndex(offset=start, length=length + 9, name=name))
            elif kind != Opcode.HEADER:
                break  # the end was being written
            file.seek(good := max(file.tell(), start + 9 + length))
        if not chunks:
            raise Damaged
        file.seek(good)
        file.write(_end(good, schemas, channels, chunks, metadata, counts))
        file.truncate()
        file.flush()
        os.fsync(file.fileno())
    return sum(counts.values())


def _near(start: int, size: int) -> bool:
    """Whether this part may not have come to the card whole. Before it, everything had been brought there."""
    return size - start < 1 << 25


def _next(file: IO[bytes], size: int) -> tuple[int, int, int] | None:
    """Kind, place and length of the record that begins here; then the file stands at its content."""
    start = file.tell()
    head = file.read(9)
    if len(head) < 9:
        return None
    kind, length = struct.unpack("<BQ", head)
    return (kind, start, length) if length <= LARGEST and start + 9 + length <= size else None


def _indexes(file: IO[bytes], size: int) -> tuple[dict[int, int], dict[int, int], int] | None:
    """The lists of messages behind a chunk: where each channel's is, how many it has, and the length of all."""
    offsets, numbers, begin = dict[int, int](), dict[int, int](), file.tell()
    while True:
        here = file.tell()
        record = _next(file, size)
        if not record or record[0] != Opcode.MESSAGE_INDEX:
            file.seek(here)
            # A chunk always has messages. One without their lists was the last, and is not whole.
            return (offsets, numbers, here - begin) if offsets else None
        channel, length = struct.unpack("<HI", file.read(6))
        offsets[channel], numbers[channel] = here, length // 16
        file.seek(here + 9 + record[2])


def _true(file: IO[bytes], here: tuple[dict[int, int], dict[int, int], int], found: list[Any]) -> bool:
    """Whether the lists lead to the messages of their chunk: they stand behind it, so they can be cut off alone."""
    offsets, numbers, _ = here
    behind, packed = file.tell(), RecordBuilder()
    messages, listed = set[tuple[int, int, int]](), set[tuple[int, int, int]]()
    for record in found:
        if isinstance(record, Message):
            messages.add((record.channel_id, record.log_time, packed.count))
        record.write(packed)
    for channel, at in offsets.items():
        file.seek(at + 15)
        rows = struct.iter_unpack("<QQ", file.read(16 * numbers[channel]))
        listed |= {(channel, when, where) for when, where in rows}
    file.seek(behind)
    return messages == listed


def _end(
    start: int,
    schemas: dict[int, Schema],
    channels: dict[int, Channel],
    chunks: list[ChunkIndex],
    metadata: list[MetadataIndex],
    counts: dict[int, int],
) -> bytes:
    """What stands behind the last chunk of a finished file."""
    end, summary = RecordBuilder(), RecordBuilder()
    DataEnd(0).write(end)
    first = end.end()
    statistics = Statistics(
        attachment_count=0,
        channel_count=len(channels),
        channel_message_counts=counts,
        chunk_count=len(chunks),
        message_count=sum(counts.values()),
        metadata_count=len(metadata),
        message_start_time=min(c.message_start_time for c in chunks),
        message_end_time=max(c.message_end_time for c in chunks),
        schema_count=len(schemas),
    )
    for record in (*schemas.values(), *channels.values(), statistics, *chunks, *metadata):
        record.write(summary)
    data = summary.end()
    where = start + len(first)
    check = zlib.crc32(struct.pack("<BQQQ", Opcode.FOOTER, 20, where, 0), zlib.crc32(data))
    Footer(summary_start=where, summary_offset_start=0, summary_crc=check).write(end)
    return bytes(first) + bytes(data) + bytes(end.end()) + MAGIC
