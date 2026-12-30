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
from pathlib import Path
from typing import IO, NamedTuple

from mcap.exceptions import McapError
from mcap.reader import SeekingReader
from mcap.records import Channel, Message, Metadata, Schema
from mcap.stream_reader import StreamReader
from mcap.summary import Summary
from mcap.writer import Writer

FILE_SECONDS = 60.0
FAULT_SECONDS = 600.0  # how much is set aside
AFTER_FAULT = 10.0  # seconds that still belong to a fault
FAULTS = 5
FREE = 2_000_000_000  # bytes that stay free on the card
AGAIN = 60.0  # seconds without writing after the card has failed
CHUNK = 1 << 20  # bytes: more than one flush holds. A chunk is what a power cut can cost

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
        """Repairs what a power cut left behind."""
        try:
            self._faults.mkdir(parents=True, exist_ok=True)
            for left in self._folder.rglob("*.part"):
                left.unlink()
            for path in self._ring():
                if not _summary(path):
                    self._repair(path)
            for path in self._faults.glob("*/*.mcap"):  # those whose name in the ring is gone
                if not _summary(path):
                    self._repair(path)
            names = [p.name for p in (*self._ring(), *self._faults.glob("*"), *self._faults.glob("*/*"))]
            self._number = max((int(n[:8]) for n in names if re.match(r"\d{8}-", n)), default=0)
        except OSError as error:
            self._failed(error)

    def write(self, items: Iterable[Item], now: float) -> None:
        """Writes, and brings to the card, what has come since the last call."""
        items = list(items)
        if self._writer and now - self._opened > FILE_SECONDS:
            self.close()
        if not items or now < self._quiet_until:
            return
        try:
            if self._free(self._folder) < FREE:
                self.close()
                self._say("Recording rests: the card has less than 2 GB of free space")
                return
            if self._writer is None:
                self._open(now)
            for item in items:
                self._add(item)
            assert self._writer
            assert self._file
            self._writer.flush()
            os.fsync(self._file.fileno())
            self._say("")
        except OSError as error:
            self._failed(error, now)

    def head(self, item: Item) -> None:
        """What every file begins with, so that it can be read alone: the guard's `hello`."""
        self._head = item
        if self._writer:
            self._add(item)

    def set_aside(self, reason: str, now: float) -> None:
        """Keeps the last ten minutes, and what still follows, until five newer faults have come."""
        if self._fault and now - self._fault[0] < AFTER_FAULT:
            return  # one fault often brings another
        try:
            files, seconds = list[Path](), 0.0
            for path in reversed(self._ring()):
                files.append(path)
                seconds += _seconds(path)
                if seconds >= FAULT_SECONDS:
                    break
            # Named after its own place in the order, for a fault may come while no file is open.
            word = reason if re.fullmatch(r"[a-z0-9_]{1,40}", reason) else "fault"
            self._number += 1
            folder = self._faults / f"{self._number:08}-{self._stamp()}-{word}"
            folder.mkdir()
            for path in files:
                (folder / path.name).hardlink_to(path)
            self._fault = now, folder
            for old in sorted(self._faults.iterdir())[:-FAULTS]:
                shutil.rmtree(old)
            log.info("The last minutes are set aside in %s", folder)
        except OSError as error:
            self._failed(error, now)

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

    def _stamp(self) -> str:
        return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(max(0.0, self._wall())))

    def _open(self, now: float) -> None:
        self._make_room()
        self._number += 1
        self._path = self._folder / f"{self._number:08}-{self._stamp()}.mcap"
        self._file = self._path.open("xb")
        if self._fault and now - self._fault[0] < AFTER_FAULT:
            (self._fault[1] / self._path.name).hardlink_to(self._path)
        self._opened, self._offset = now, self._wall() - now
        self._writer = Writer(self._file, chunk_size=CHUNK)
        self._writer.start(library="rospider-os")
        self._channels = {}
        for topic, (name, schema) in self._schemas.items():
            number = self._writer.register_schema(name, "jsonschema", schema)
            self._channels[topic] = self._writer.register_channel(topic, "json", number)
        self._writer.add_metadata("clock", {"offset": repr(self._offset)})  # log time minus the robot's `now`
        if self._head:
            self._add(self._head._replace(now=now))

    def _add(self, item: Item) -> None:
        assert self._writer
        when = max(0, round((item.now + self._offset) * 1e9))
        self._writer.add_message(self._channels[item.topic], when, item.data, when)

    def _make_room(self) -> None:
        """The oldest go first. A file that is also set aside frees nothing, so the next one goes too."""
        sizes = {s.st_ino: s.st_size for s in (p.stat() for p in self._folder.rglob("*.mcap"))}
        total = sum(sizes.values())
        for path in self._ring():
            if total <= self._keep:
                return
            about = path.stat()
            path.unlink()
            if about.st_nlink == 1:
                total -= about.st_size

    def _repair(self, path: Path) -> None:
        """Rewrites a file that has no proper end with all that can be read of it, under each of its names."""
        names = [path, *(p for p in self._faults.glob(f"*/{path.name}") if p != path)]
        part = path.with_suffix(".part")
        with path.open("rb") as damaged, part.open("wb") as whole:
            count = _copy(damaged, whole)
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
        part.unlink(missing_ok=True)
        log.warning("%s had no proper end: %d messages were saved", path.name, count)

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


def _seconds(path: Path) -> float:
    """From the first message to the last. The file being written has no statistics yet and counts as nothing."""
    summary = _summary(path)
    if summary is None or summary.statistics is None:
        return 0.0
    return (summary.statistics.message_end_time - summary.statistics.message_start_time) / 1e9


def _copy(damaged: IO[bytes], whole: IO[bytes]) -> int:
    """Copies all messages up to the first damage. Returns their number."""
    writer = Writer(whole, chunk_size=CHUNK)
    writer.start(library="rospider-os")
    schemas, channels, count = dict[int, int](), dict[int, int](), 0
    try:
        for record in StreamReader(damaged, validate_crcs=True, record_size_limit=1 << 26).records:
            match record:
                case Schema() if record.id not in schemas:
                    schemas[record.id] = writer.register_schema(record.name, record.encoding, record.data)
                case Channel() if record.id not in channels:
                    channels[record.id] = writer.register_channel(
                        record.topic, record.message_encoding, schemas[record.schema_id], record.metadata
                    )
                case Metadata():
                    writer.add_metadata(record.name, record.metadata)
                case Message():
                    writer.add_message(channels[record.channel_id], record.log_time, record.data, record.publish_time)
                    count += 1
                case _:
                    pass
    except Exception as error:  # zeros, half a record, a damaged chunk: the library raises many types
        log.info("Reading stopped: %s", type(error).__name__)
    writer.finish()
    return count
