"""The recordings on the card: a ring of short MCAP files, and faults set aside.

recordings/00000123-20261230T141022Z.mcap                     a minute each; the number gives the order, not the clock
recordings/faults/00000124-20261230T141101Z-joint_blocked/    the last ten minutes before a fault

A file set aside is a second name of the file in the ring (a hard link), so it costs no space while both exist.
Nothing here knows a socket: the caller passes in the time, and runs this in a thread because a card can be slow.
"""

import contextlib
import logging
import os
import re
import shutil
import struct
import time
from collections.abc import Callable, Iterable, Mapping
from io import BytesIO
from pathlib import Path
from typing import IO, NamedTuple

from mcap.data_stream import ReadDataStream
from mcap.exceptions import McapError
from mcap.opcode import Opcode
from mcap.reader import SeekingReader
from mcap.records import Channel, Chunk, McapRecord, Message, Metadata, Schema
from mcap.stream_reader import breakup_chunk
from mcap.summary import Summary
from mcap.writer import Writer

from hexodus_robot.messages.http import LEAST_FREE

FORMAT = "1"  # a higher number: a reader of the old files cannot read the new ones (docs/how-to/recordings.md)
FILE_SECONDS = 60.0
FAULT_SECONDS = 600.0  # how much is set aside
AFTER_FAULT = 10.0  # seconds that still belong to a fault
FAULTS = 5
NEXT = 1 << 25  # bytes that pictures and old files leave for the next minutes of the ring; one takes about 6 MB
AGAIN = 60.0  # seconds without writing after the card has failed
CHUNK = 1 << 20  # bytes: more than one flush holds. A chunk is what a power cut can cost
LARGEST = 1 << 26  # bytes of one record; a larger number is damage
NUMBER = re.compile(r"(\d{8})-")
FAULT = re.compile(r"\d{8}-\d{8}T\d{6}Z-[a-z0-9_]+")  # our folders. What else lies beside them is not ours to delete

log = logging.getLogger("recorder")


class Item(NamedTuple):
    topic: str
    now: float  # on the robot's clock
    data: bytes  # one JSON object


def _free(folder: Path) -> int:
    return shutil.disk_usage(folder).free


class Store:
    """Raises nothing: a card that is full or broken costs recordings, never the program."""

    def __init__(
        self,
        folder: Path,
        keep: int,  # bytes
        schemas: Mapping[str, tuple[str, bytes]],  # topic -> name and JSON Schema
        *,
        wall: Callable[[], float] = time.time,
        free: Callable[[Path], int] = _free,
    ) -> None:
        self._folder, self._faults = folder, folder / "faults"
        self._keep, self._schemas, self._wall, self._free = keep, schemas, wall, free
        self._file: IO[bytes] | None = None
        self._writer: Writer | None = None
        self._path = folder
        self._channels: dict[str, int] = {}
        self._opened = 0.0
        self._offset = 0.0  # from the robot's clock to the time of day, fixed for one file
        self._head: Item | None = None
        self._fault: tuple[float, Path] | None = None  # the newest one: when, and its folder
        self._quiet_until = float("-inf")
        self._said = ""
        self._number = 0

    def start(self) -> None:
        """Repairs what a power cut left behind. One bad file does not keep the others from it."""
        try:
            self._faults.mkdir(parents=True, exist_ok=True)
            for left in (*self._folder.glob("*.part"), *self._faults.glob("*/*.part")):
                left.unlink()
            for folder in self._faults.iterdir():  # cut off before its first file: it would take the place of a fault
                if FAULT.fullmatch(folder.name) and not any(folder.iterdir()):
                    folder.rmdir()
        except OSError as error:
            self._failed(error)
        # The second part finds those whose name in the ring is gone.
        for path in [*self._ring(), *self._faults.glob("*/*.mcap")]:
            try:
                if path.exists() and not _summary(path):
                    self._repair(path)
            except OSError as error:
                log.warning("%s could not be repaired: %s", path.name, error.strerror)

    def write(self, items: Iterable[Item], now: float) -> bool:
        """Writes, and brings to the card, what has come since the last call. False: nothing was written."""
        items = list(items)
        if self._writer and now - self._opened > FILE_SECONDS:
            self.close()
        if not items or now < self._quiet_until:
            return False
        try:
            if self._free(self._folder) < LEAST_FREE:
                self._make_room()
            if self._free(self._folder) < LEAST_FREE:
                self.close()
                self._say(f"Recording rests: the card has less than {LEAST_FREE / 1e9:g} GB of free space")
                return False
            if self._writer is None:
                self._open(now)
            for item in items:
                self._add(item)
            assert self._writer
            assert self._file
            self._writer.flush()
            os.fsync(self._file.fileno())
            self._say("")
            return True
        except OSError as error:
            self._failed(error, now)
            return False

    def head(self, item: Item) -> None:
        """What every file begins with, so that it can be read alone: the guard's `hello`."""
        self._head = item
        if self._writer:
            self._add(item)

    def set_aside(self, reason: str, now: float) -> None:
        """Keeps the last ten minutes, and what still follows, until five newer faults have come.

        To be called when the fault itself has been written. A failure here does not disturb the recording.
        """
        if self._fault and now - self._fault[0] < AFTER_FAULT:
            return  # one fault often brings another
        files, seconds = list[Path](), 0.0
        for path in reversed(self._ring()):
            files.append(path)
            seconds += length(path) or 0.0
            if seconds >= FAULT_SECONDS:
                break
        # Named after its own place in the order, for a fault may come while no file is open.
        word = reason if re.fullmatch(r"[a-z0-9_]{1,40}", reason) else "fault"
        folder = self._faults / f"{self._next()}-{self._stamp()}-{word}"
        try:
            folder.mkdir()
            for path in files:
                (folder / path.name).hardlink_to(path)
        except OSError as error:
            log.warning("The minutes before the fault %s could not be set aside: %s", word, error.strerror)
            shutil.rmtree(folder, ignore_errors=True)
            return
        self._fault = now, folder
        log.info("The last minutes are set aside in %s", folder)
        for old in sorted(p for p in self._faults.glob("*") if FAULT.fullmatch(p.name))[:-FAULTS]:
            shutil.rmtree(old, ignore_errors=True)

    def close(self) -> None:
        """Completes the open file, so that every reader can jump about in it."""
        writer, file = self._writer, self._file
        self._writer = self._file = None
        if writer is None or file is None:
            return
        try:
            with file:
                writer.finish()
                file.flush()
                os.fsync(file.fileno())
        except OSError as error:
            self._failed(error)

    # ------------------------------------------------------------

    def _ring(self) -> list[Path]:
        return sorted(self._folder.glob("*.mcap"))

    def _next(self) -> str:
        """The next number in the order: above all that are there, whatever went wrong before."""
        there = [p.name for p in (*self._ring(), *self._faults.glob("*"), *self._faults.glob("*/*"))]
        self._number = 1 + max(self._number, *(int(m[1]) for name in there if (m := NUMBER.match(name))), 0)
        return f"{self._number:08}"

    def _stamp(self) -> str:
        return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(max(0.0, self._wall())))

    def _open(self, now: float) -> None:
        self._make_room()
        self._path = self._folder / f"{self._next()}-{self._stamp()}.mcap"
        self._file = self._path.open("xb")
        if self._fault and now - self._fault[0] < AFTER_FAULT:
            try:
                (self._fault[1] / self._path.name).hardlink_to(self._path)
            except OSError as error:
                log.warning("What follows the fault could not be set aside: %s", error.strerror)
        self._opened, self._offset = now, self._wall() - now
        self._writer = Writer(self._file, chunk_size=CHUNK)
        self._writer.start(library="hexodus")
        self._channels = {}
        for topic, (name, schema) in self._schemas.items():
            number = self._writer.register_schema(name, "jsonschema", schema)
            self._channels[topic] = self._writer.register_channel(topic, "json", number)
        self._writer.add_metadata("hexodus", {"format": FORMAT})
        self._writer.add_metadata("clock", {"offset": repr(self._offset)})  # log time minus the robot's `now`
        if self._head:
            self._add(self._head._replace(now=now))

    def _add(self, item: Item) -> None:
        assert self._writer
        when = max(0, round((item.now + self._offset) * 1e9))
        self._writer.add_message(self._channels[item.topic], when, item.data, when)

    def room(self) -> int:
        """Bytes that other things may still take without a loss for the recordings: these keep room to grow."""
        return self._free(self._folder) - LEAST_FREE - NEXT - max(0, self._keep - self._total())

    def _total(self) -> int:
        sizes = dict[int, int]()
        # not those in media/, which somebody has asked for
        for path in (*self._ring(), *self._faults.glob("*/*.mcap")):
            with contextlib.suppress(FileNotFoundError):  # called from another thread too, while old ones go
                about = path.stat()
                sizes[about.st_ino] = about.st_size
        return sum(sizes.values())

    def _make_room(self) -> None:
        """The oldest go first, whether the ring has all that it may take or something else has filled the card.

        A file that is also set aside frees nothing, so the next one goes too. Never the file that is open.
        """
        old = [(p, p.stat()) for p in self._ring() if self._writer is None or p != self._path]
        short = LEAST_FREE + NEXT - self._free(self._folder)
        if short > sum(about.st_size for _, about in old if about.st_nlink == 1):
            short = 0  # all of them would not be enough: then old minutes are better than none
        over = max(short, self._total() - self._keep)
        for path, about in old:
            if over <= 0:
                return
            path.unlink()
            if about.st_nlink == 1:
                over -= about.st_size

    def _repair(self, path: Path) -> None:
        """Rewrites a file that has no proper end with all that can be read of it, under each of its names."""
        names = [path, *(p for p in self._faults.glob(f"*/{path.name}") if p != path)]
        part = path.with_suffix(".part")
        try:
            with path.open("rb") as damaged, part.open("wb") as whole:
                count, lost = _copy(damaged, whole)
                whole.flush()
                os.fsync(whole.fileno())
            for name in reversed(names):  # the ring last: while its file is damaged, the next start repairs again
                if not count:
                    name.unlink()
                elif name != path:
                    other = name.with_suffix(".part")
                    other.hardlink_to(part)
                    other.replace(name)
                else:
                    part.replace(path)
        finally:
            for name in names:
                name.with_suffix(".part").unlink(missing_ok=True)
        log.warning("%s had no proper end: %d messages were saved, %d damaged places left out", path.name, count, lost)

    def _failed(self, error: OSError, now: float | None = None) -> None:
        self._writer, file, self._file = None, self._file, None
        if file:
            with contextlib.suppress(OSError):
                file.close()
        if now is not None:
            self._quiet_until = now + AGAIN
        self._say(f"Recordings cannot be written: {error.strerror}")

    def _say(self, text: str) -> None:
        """Once for each change."""
        if text != self._said:
            log.warning("%s", text or "Recording goes on")
        self._said = text


def _summary(path: Path) -> Summary | None:
    """What stands at the end of a complete file; None when the end is missing or damaged. Raises OSError."""
    with path.open("rb") as file:
        try:
            return SeekingReader(file).get_summary()
        except (McapError, ValueError, struct.error):  # the library raises all three for damaged bytes
            return None


def length(path: Path) -> float | None:
    """Seconds from the first message to the last. None for a file without its end, as the one being written."""
    try:
        summary = _summary(path)
    except OSError:
        return None
    if summary is None or summary.statistics is None:
        return None
    return (summary.statistics.message_end_time - summary.statistics.message_start_time) / 1e9


def _copy(damaged: IO[bytes], whole: IO[bytes]) -> tuple[int, int]:
    """Copies all messages that can be read. Returns their number and that of the damaged places.

    Every record begins with its length, so a damaged one is passed over. Only a damaged length ends the search.
    The first portion of a file names the topics; without it the others cannot be read. Raises OSError.
    """
    writer = Writer(whole, chunk_size=CHUNK)
    writer.start(library="hexodus")
    schemas, channels, count, lost = dict[int, int](), dict[int, int](), 0, 0
    damaged.seek(8)  # the mark at the beginning
    while (start := damaged.read(9)) and start[0] not in (Opcode.DATA_END, Opcode.FOOTER):
        length = int.from_bytes(start[1:], "little")
        body = damaged.read(length) if len(start) == 9 and start[0] and length <= LARGEST else b""
        if len(body) < length or not body:
            lost += 1
            break
        try:
            records = _records(start[0], body)
        except Exception:  # damaged bytes: the library raises many types
            lost += 1
            continue
        for record in records:
            match record:
                case Schema() if record.id not in schemas:
                    schemas[record.id] = writer.register_schema(record.name, record.encoding, record.data)
                case Channel() if record.id not in channels and record.schema_id in schemas:
                    channels[record.id] = writer.register_channel(
                        record.topic, record.message_encoding, schemas[record.schema_id], record.metadata
                    )
                case Metadata():
                    writer.add_metadata(record.name, record.metadata)
                case Message() if record.channel_id in channels:
                    writer.add_message(channels[record.channel_id], record.log_time, record.data, record.publish_time)
                    count += 1
                case _:
                    pass
    writer.finish()
    return count, lost


def _records(kind: int, body: bytes) -> list[McapRecord]:
    """What a record of a file of ours holds."""
    stream = ReadDataStream(BytesIO(body))
    if kind == Opcode.CHUNK:
        return breakup_chunk(Chunk.read(stream), validate_crc=True)
    return [Metadata.read(stream)] if kind == Opcode.METADATA else []
