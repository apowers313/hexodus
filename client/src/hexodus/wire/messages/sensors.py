"""Request and answer lines of the sensor sockets and of the WebSocket sensors/{name} (section 11.6)."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from hexodus.wire.messages.common import Code, Maybe, Message, Request, Round, Seconds

Form = Literal["raw", "jpeg", "png", "table"]
LARGEST = (
    8 * 1024 * 1024
)  # bytes of all parts of one item. A reader holds them in memory; color of 1280 x 720 has 2.8 MB
_Size = Annotated[int, Field(ge=0, le=LARGEST)]


class SensorRequest(Request):
    """Asks for the newest item after number `after`, or for one taken after the time `taken_after`."""

    want: Annotated[dict[Code, Form], Field(min_length=1, max_length=8)]
    after: Maybe[Round] = None
    taken_after: Maybe[Seconds] = None
    wait_ms: Annotated[int, Field(ge=0, le=10000)] = 500

    @model_validator(mode="after")
    def _one_of_two(self) -> Self:
        if self.after is not None and self.taken_after is not None:
            raise ValueError("give after or taken_after, not both")
        return self


class Lens(Message):
    fx: float
    fy: float
    cx: float
    cy: float
    distortion: list[float]


class Column(Message):
    name: Code
    type: Literal["f4", "f8", "u1", "u2", "u4", "i1", "i2", "i4"]  # little endian, as numpy names them
    count: Annotated[int, Field(ge=1, le=4096)] = 1


class Part(Message):
    """What the bytes of one part are. Parts follow the line in the order of the list, without gaps."""

    kind: Code
    as_: Form = Field(alias="as")
    bytes: _Size
    # pictures: color raw is RGB, gray raw 8 bits, depth raw 16 bits little endian in millimeters, 0 is "no value"
    width: Maybe[_Size] = None
    height: Maybe[_Size] = None
    lens: Maybe[Lens] = None  # in the first answer on a connection
    # tables: `rows` records of the columns, without gaps
    rows: Maybe[_Size] = None
    columns: Maybe[list[Column]] = None
    by: Maybe[Literal["cuda", "cpu"]] = None
    # scan: `count` distances in meters, then `count` strengths, 32-bit floats, "not a number" for no value
    count: Maybe[_Size] = None
    first_angle: Maybe[float] = None  # radians, counterclockwise from ahead, in the sensor's frame
    step: Maybe[float] = None  # negative when the head turns clockwise: the rays stand in the order of measuring
    seconds: Maybe[Seconds] = None  # from the first ray to the last

    @model_validator(mode="after")
    def _whole_scan(self) -> Self:
        if self.kind == "scan" and (self.count is None or self.bytes != 8 * self.count):
            raise ValueError("a scan has 8 bytes for each of its points")
        return self


class LibraryFacts(Message):
    """What the library of the camera's maker says of the pictures, as it says it. The units are not known."""

    rgb_exposure: int
    capture_timestamp: int


class SensorItem(Message):
    number: Round
    now: Seconds
    taken: Seconds  # of pictures: when they had come to the computer, and not when they were exposed
    frame: str  # a link of robot.urdf
    library: Maybe[LibraryFacts] = None  # left out when there are none
    parts: Annotated[list[Part], Field(min_length=1, max_length=8)]

    @model_validator(mode="after")
    def _fits(self) -> Self:
        if sum(part.bytes for part in self.parts) > LARGEST:
            raise ValueError(f"the parts have more than {LARGEST} bytes together")
        return self


class SensorError(Message):
    """No bytes follow. The connection stays open."""

    now: Seconds
    error: Code
    message: Maybe[str] = None


SensorAnswer = SensorItem | SensorError
