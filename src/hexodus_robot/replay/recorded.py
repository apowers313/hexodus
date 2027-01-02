"""What a recording holds, in the order of its times. Reads those of everything and the small ones of the ring."""

import json
import math
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple, Self

from mcap.exceptions import McapError
from mcap.reader import SeekingReader
from mcap.summary import Summary

from hexodus.wire.messages import Refusal, parse
from hexodus.wire.messages.guard import Event, GuardHello, State
from hexodus.wire.messages.sensors import Part, SensorItem
from hexodus_robot.recorder.store import FORMAT
from hexodus_robot.recorder.viewer import picture_data

BEFORE = "rospider"  # the word in recordings from before the rename


class NoRecording(Exception):
    """The file cannot be played; the text says why."""


class Picture(NamedTuple):
    """One exposure, with everything that was recorded of it by its kind."""

    parts: dict[str, tuple[Part, bytes]]


class Scan(NamedTuple):
    part: Part
    data: bytes


class Moment(NamedTuple):
    """Something that came at this time of the robot's clock: a message of the safety program, or of a sensor."""

    now: float
    name: str  # of the sensor; empty for the safety program
    what: State | Event | Picture | Scan


class Recorded:
    """A file, open as long as it is played."""

    def __init__(self, path: Path) -> None:
        """Raises NoRecording, and OSError."""
        self.path = path
        self._file = path.open("rb")
        try:
            self._look()
        except BaseException:
            self._file.close()
            raise

    def _look(self) -> None:
        path = self.path
        try:
            self._reader = SeekingReader(self._file)
            summary = self._reader.get_summary()
            metadata = {m.name: m.metadata for m in self._reader.iter_metadata()}
        except (McapError, OSError, ValueError, struct.error) as error:
            raise NoRecording(f"{path.name} is damaged, or no recording: {error}") from None
        if summary is None or summary.statistics is None or not summary.statistics.message_count:
            raise NoRecording(f"{path.name} has no proper end. The robot completes it when it starts the next time.")
        if (metadata.get("hexodus") or metadata.get(BEFORE, {})).get("format") != FORMAT:
            raise NoRecording(f"{path.name} is no recording of this robot software, or of a newer one.")
        self.offset = float(metadata["clock"]["offset"])  # from the robot's clock to the time of day
        self.about, self.settings = (metadata.get(name, {}).get("json") for name in ("about", "settings"))
        self._schemas = _kinds(summary)
        self.begin = summary.statistics.message_start_time / 1e9 - self.offset
        self.end = summary.statistics.message_end_time / 1e9 - self.offset
        self.hello = self._hello()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._file.close()

    def _hello(self) -> GuardHello:
        for _, _, message in self._reader.iter_messages(topics=["/hello"]):
            return parse("ros.sock.out", message.data)
        raise NoRecording(f"{self.path.name} does not say which robot it is of.")

    @property
    def sensors(self) -> dict[str, str]:
        """The names of those that were recorded -> "scan" or "color"."""
        return {name[1:]: kind for name, kind in self._schemas.items() if "/" not in name[1:]}

    def moments(self, since: float) -> Iterator[Moment]:
        """From this time of the robot's clock to the end. Blocks while it reads."""
        about: SensorItem | None = None
        parts: dict[str, tuple[Part, bytes]] = {}
        start = max(0, int((since + self.offset) * 1e9))
        for _, channel, message in self._reader.iter_messages(starting_at=start):
            now, topic = message.log_time / 1e9 - self.offset, channel.topic
            if topic in ("/state", "/event"):
                try:
                    yield Moment(now, "", parse("ros.sock.out", message.data))
                except Refusal:  # of a version that said it otherwise
                    continue
            elif self._schemas.get(topic) == "scan":
                yield Moment(now, topic[1:], scan(json.loads(message.data)))
            elif self._schemas.get(topic) == "color":
                about, parts = SensorItem.model_validate_json(message.data), {}
            elif about and topic.count("/") == 2:
                name, kind = topic[1:].split("/")
                part = next((p for p in about.parts if p.kind == kind), None)
                if part:
                    parts[kind] = part, picture_data(message.data, part.bytes)
                if len(parts) == len(about.parts):
                    yield Moment(now, name, Picture(parts))
                    about = None


def _kinds(summary: Summary) -> dict[str, str]:
    """The topics of sensors -> what stands in them."""
    known = {"foxglove.LaserScan": "scan", "hexodus.SensorItem": "color", f"{BEFORE}.SensorItem": "color"}
    return {
        channel.topic: known[name]
        for channel in summary.channels.values()
        if (name := summary.schemas[channel.schema_id].name) in known
    }


def scan(message: dict[str, Any]) -> Scan:
    """One scan, as the lidar program had given it."""
    ranges, strengths = ([math.nan if v is None else v for v in message[n]] for n in ("ranges", "intensities"))
    count = len(ranges)
    first, last = message["start_angle"], message["end_angle"]
    data = struct.pack(f"<{2 * count}f", *ranges, *strengths)
    fields = {"kind": "scan", "as": "raw", "bytes": len(data), "count": count, "first_angle": first}
    step = (last - first) / (count - 1) if count > 1 else 0.0
    return Scan(Part.model_validate(fields | {"step": step, "seconds": message["seconds"]}), data)
