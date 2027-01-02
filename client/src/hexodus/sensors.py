"""Pictures, scans and other sensors (section 11.6).

They are pulled: each request gets the newest item, so a slow reader never lags.
"""

import contextlib
import io
import json
import math
import time
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NamedTuple, Protocol

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from websockets.exceptions import WebSocketException

from hexodus.errors import ConnectionLost, from_answer
from hexodus.own_body import OwnBody

Kind = Literal["color", "gray", "depth"] | str  # any other word: a table the camera program computes
LONGEST_WAIT = 10.0  # seconds: the most the robot waits in one request
GRACE = 0.2  # seconds for the way of question and answer


class Lens(NamedTuple):
    fx: float
    fy: float
    cx: float
    cy: float
    distortion: tuple[float, ...]


@dataclass(frozen=True, init=False, eq=False, repr=False)
class Frame:
    """One exposure. Asking for a part that was not requested raises AttributeError. The arrays are read-only."""

    number: int
    taken: float  # when it reached the robot's computer. The exposure was earlier, by how much is not measured
    frame: str  # link in the URDF
    color: NDArray[np.uint8]  # h x w x 3
    gray: NDArray[np.uint8]  # h x w
    depth: NDArray[np.float32]  # h x w, meters; nan: no value
    lens: Mapping[str, Lens]  # by kind

    def __init__(
        self,
        number: int,
        taken: float,
        frame: str,
        color: NDArray[np.uint8] | None = None,
        gray: NDArray[np.uint8] | None = None,
        depth: NDArray[np.float32] | None = None,
        lens: Mapping[str, Lens] | None = None,
        *,
        tables: Mapping[str, NDArray[np.void]] | None = None,
        jpeg: bytes | None = None,  # the color picture as it came
    ) -> None:
        pictures = {k: v for k, v in (("color", color), ("gray", gray), ("depth", depth)) if v is not None}
        # A frozen dataclass forbids `self.number = ...`.
        self.__dict__.update(
            number=number, taken=taken, frame=frame, lens=lens or {}, _tables=tables or {}, _jpeg=jpeg, **pictures
        )

    def __getattr__(self, name: str) -> Any:
        if name in ("color", "gray", "depth"):
            raise AttributeError(f'This frame has no {name}. Ask for it: frame("{name}")', name=name, obj=self)
        raise AttributeError(f"A frame has no {name}", name=name, obj=self)

    def __repr__(self) -> str:
        has = [k for k in ("color", "gray", "depth") if k in self.__dict__]
        return f"Frame(number={self.number}, taken={self.taken}, frame={self.frame!r}, has={[*has, *self._tables]})"

    def table(self, kind: str) -> NDArray[np.void]:
        """Named columns, for example table("features")["x"]."""
        if kind not in self._tables:
            raise AttributeError(f'This frame has no {kind}. Ask for it: frame("{kind}")', name=kind, obj=self)
        return self._tables[kind]

    def save(self, path: str) -> None:
        """The color picture; as it came when the name ends in .jpg."""
        if self._jpeg is not None and path.lower().endswith((".jpg", ".jpeg")):
            Path(path).write_bytes(self._jpeg)
        else:
            Image.fromarray(self.color).save(path)


@dataclass(frozen=True, eq=False)
class Scan:
    number: int
    taken: float  # first ray
    seconds: float  # first to last ray
    angles: NDArray[np.float32]  # counterclockwise from ahead
    ranges: NDArray[np.float32]  # nan: no value
    strength: NDArray[np.float32]
    own: NDArray[np.bool_]  # true: the ray met the robot itself, a leg for example
    floor: NDArray[np.bool_]  # true: the ray met the floor, because the body leans

    def nearest(self, start: float, end: float) -> float | None:
        """The smallest distance from angle `start` counterclockwise to `end`, neither of the robot nor of the floor.

        A ray that met the floor says nothing about what is behind.

        None: not known."""
        width = end - start if end >= start else (end - start) % math.tau
        there = (self.angles.astype(np.float64) - start) % math.tau <= width
        seen = self.ranges[there & ~self.own & ~self.floor & ~np.isnan(self.ranges)]
        return float(seen.min()) if seen.size else None


@dataclass(frozen=True)
class Item:
    number: int
    taken: float
    info: Mapping[str, object]  # the answer line of section 11.6
    data: bytes


class Connection(Protocol):
    """A WebSocket, or a sensor's own socket."""

    def send(self, text: str, /) -> None: ...
    def recv(self, timeout: float | None = None) -> str | bytes: ...


class Sensor:
    """Any sensor of the robot, also one for which this package has no class."""

    def __init__(
        self, name: str, connect: Callable[[], AbstractContextManager[Connection]], now: Callable[[], float]
    ) -> None:
        self.name, self._connect, self._now = name, connect, now

    def read(self, kind: str, form: str = "raw", timeout: float = 2) -> Item:
        """The first item taken after this call."""
        with contextlib.closing(self._items(kind, form, timeout)) as items:
            return next(items)

    def stream(self, kind: str, form: str = "raw", timeout: float = 2) -> Iterator[Item]:
        """One after the other; the newest wins."""
        return self._items(kind, form, timeout)

    def _items(self, kind: str, form: str, timeout: float) -> Generator[Item]:
        for line, data in self.sets({kind: form}, timeout):
            yield Item(line["number"], line["taken"], line, data[0])

    def sets(self, want: Mapping[str, str], timeout: float) -> Iterator[tuple[dict[str, Any], list[bytes]]]:
        """The answer line and the bytes of its parts, for several kinds of one item."""
        newer: dict[str, float] = {"taken_after": self._now()}
        try:
            # One connection for each loop: the robot sends the lens once on each, and threads do not mix.
            with self._connect() as connection:
                while True:
                    line = self._ask(connection, {"want": want, **newer}, timeout)
                    yield line, [_bytes(connection.recv(timeout=timeout + GRACE)) for _ in line["parts"]]
                    newer = {"after": line["number"]}
        except TimeoutError:
            raise TimeoutError(f"The sensor {self.name} sent nothing for {timeout:g} s") from None
        except (OSError, WebSocketException) as error:
            raise ConnectionLost(f"The connection to the sensor {self.name} ended: {error}") from error

    def _ask(self, connection: Connection, request: dict[str, object], timeout: float) -> dict[str, Any]:
        until = time.monotonic() + timeout
        while (rest := until - time.monotonic()) > 0:
            wait = min(rest, LONGEST_WAIT)
            with contextlib.suppress(
                OSError, WebSocketException
            ):  # closed already: the last line, read below, says why
                connection.send(json.dumps({**request, "wait_ms": math.ceil(wait * 1000)}))
            line = json.loads(connection.recv(timeout=wait + GRACE))
            if "error" not in line:
                return line
            if line["error"] != "no_data":
                raise from_answer(line)
        raise TimeoutError


def _bytes(message: str | bytes) -> bytes:
    if isinstance(message, str):
        raise ConnectionLost("The robot sent text where a picture was due")
    return message


class Camera:
    def __init__(self, sensor: Sensor) -> None:
        self._sensor = sensor

    def frame(self, *want: Kind, raw: bool = False, timeout: float = 10) -> Frame:
        """The first exposure after this call, with the kinds named; "color" when none is."""
        with contextlib.closing(self._frames(want, raw, timeout)) as frames:
            return next(frames)

    def frames(self, *want: Kind, raw: bool = False, timeout: float = 10) -> Iterator[Frame]:
        """One after the other; the newest wins. raw: color and depth without JPEG and PNG."""
        return self._frames(want, raw, timeout)

    def _frames(self, want: Sequence[Kind], raw: bool, timeout: float) -> Generator[Frame]:
        forms = {"color": "raw" if raw else "jpeg", "depth": "raw" if raw else "png", "gray": "raw"}
        lens: dict[str, Lens] = {}
        for line, data in self._sensor.sets({kind: forms.get(kind, "table") for kind in want or ("color",)}, timeout):
            for part in line["parts"]:
                if glass := part.get("lens"):
                    lens[part["kind"]] = Lens(
                        glass["fx"], glass["fy"], glass["cx"], glass["cy"], tuple(glass["distortion"])
                    )
            yield _frame(line, data, dict(lens))


def _frame(line: Mapping[str, Any], data: Sequence[bytes], lens: Mapping[str, Lens]) -> Frame:
    pictures: dict[str, NDArray[Any]] = {}
    tables: dict[str, NDArray[np.void]] = {}
    jpeg = None
    for part, content in zip(line["parts"], data, strict=True):
        kind, form = part["kind"], part["as"]
        if form == "table":
            columns = [
                (c["name"], "<" + c["type"], (c["count"],) if c.get("count", 1) > 1 else ()) for c in part["columns"]
            ]
            tables[kind] = np.frombuffer(content, np.dtype(columns))
        elif kind == "depth":
            pictures[kind] = _meters(_pixels(part, content, "<u2"))
        else:
            pictures[kind] = _pixels(part, content, "u1")
            jpeg = content if form == "jpeg" else jpeg
    return Frame(line["number"], line["taken"], line["frame"], lens=lens, tables=tables, jpeg=jpeg, **pictures)


def _pixels(part: Mapping[str, Any], content: bytes, dtype: str) -> NDArray[Any]:
    if part["as"] != "raw":
        return np.asarray(Image.open(io.BytesIO(content)))
    channels = (3,) if part["kind"] == "color" else ()
    return np.frombuffer(content, dtype).reshape(part["height"], part["width"], *channels)


def _meters(millimeters: NDArray[Any]) -> NDArray[np.float32]:
    depth = millimeters.astype(np.float32) / np.float32(1000)
    depth[millimeters == 0] = np.nan
    depth.flags.writeable = False
    return depth


class Joints(NamedTuple):
    """Their angles now. A joint of which only one is known has it in both."""

    measured: Mapping[str, float]
    ordered: Mapping[str, float]
    standing: bool


class Lidar:
    def __init__(self, sensor: Sensor, body: OwnBody, joints: Callable[[], Joints]) -> None:
        self._sensor, self._body, self._joints = sensor, body, joints

    def scan(self, timeout: float = 2) -> Scan:
        """The first scan begun after this call."""
        with contextlib.closing(self._scans(timeout)) as scans:
            return next(scans)

    def scans(self, timeout: float = 2) -> Iterator[Scan]:
        """One after the other; the newest wins."""
        return self._scans(timeout)

    def _scans(self, timeout: float) -> Generator[Scan]:
        for line, (data,) in self._sensor.sets({"scan": "raw"}, timeout):
            part = line["parts"][0]
            count = part["count"]
            values = np.frombuffer(data, "<f4")
            ranges = values[:count]
            angles = np.arange(count, dtype=np.float64) * float(part["step"]) + float(part["first_angle"])
            angles = angles.astype(np.float32)
            joints = self._joints()
            stands = (joints.measured, joints.ordered) if joints.standing else ()
            yield Scan(
                number=line["number"],
                taken=line["taken"],
                seconds=part["seconds"],
                angles=angles,
                ranges=ranges,
                strength=values[count:],
                own=self._body.among(angles, ranges, line["frame"], joints.measured),
                floor=self._body.on_floor(angles, ranges, line["frame"], *stands),
            )
