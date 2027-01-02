"""What a common viewer needs to show our messages: a schema for each topic, and scans in a form it can draw.

As a program it writes contracts/recording.json, all that a recording promises: python -m hexodus_robot.recorder.viewer

State, events and the guard's `hello` are kept as they came. Viewers such as Lichtblick and Foxglove read JSON with a
schema, but only simple ones: no references, no lists inside lists. A field left out of the schema is still in the file
and shown as raw data.
"""

import json
import math
import struct
from collections.abc import Sequence
from typing import Any

from hexodus.wire.messages.guard import Event, GuardHello, State
from hexodus.wire.messages.sensors import Part, SensorItem
from hexodus.wire.sensors import Answer
from hexodus_robot.paths import TREE
from hexodus_robot.recorder.store import FORMAT

TOPICS = {"/hello": GuardHello, "/state": State, "/event": Event}

_NUMBER = {"type": "number"}
_NUMBERS = {"type": "array", "items": _NUMBER}


def _object(**fields: Any) -> dict[str, Any]:
    return {"type": "object", "properties": fields}


# The well-known type of that name, with three fields of ours at its end.
_SCAN = _object(
    timestamp=_object(sec={"type": "integer", "minimum": 0}, nsec={"type": "integer", "minimum": 0}),
    frame_id={"type": "string"},
    pose=_object(
        position=_object(x=_NUMBER, y=_NUMBER, z=_NUMBER),
        orientation=_object(x=_NUMBER, y=_NUMBER, z=_NUMBER, w=_NUMBER),
    ),
    start_angle=_NUMBER,
    end_angle=_NUMBER,
    ranges=_NUMBERS,
    intensities=_NUMBERS,
    number={"type": "integer", "minimum": 0},
    taken=_NUMBER,
    seconds=_NUMBER,
)


def _simple(schema: dict[str, Any], all_types: dict[str, Any]) -> dict[str, Any] | None:
    """The same type in the few words that viewers understand; None when it cannot be said in them."""
    if "$ref" in schema:
        schema = all_types[schema["$ref"].rsplit("/", 1)[-1]]
    choices = [c for c in schema.get("anyOf", []) if c.get("type") != "null"]
    if len(choices) == 1:
        return _simple(choices[0], all_types)
    match schema.get("type"):
        case "object":
            fields = {name: _simple(field, all_types) for name, field in schema.get("properties", {}).items()}
            return _object(**{name: field for name, field in fields.items() if field})
        case "array":
            item = _simple(schema["items"], all_types) if "items" in schema else None
            if item is None and schema.get("prefixItems"):  # a vector
                item = _simple(schema["prefixItems"][0], all_types)
            return {"type": "array", "items": item} if item and item["type"] != "array" else None
        case "boolean" | "string" | "number" | "integer" as name:
            return {"type": name} | ({"minimum": 0} if schema.get("minimum") == 0 else {})
        case _:
            return None


def schemas(scans: list[str]) -> dict[str, tuple[str, bytes]]:
    """Topic -> name and schema. `scans`: names of the sensors that give scans."""
    result = {f"/{name}": ("foxglove.LaserScan", _SCAN) for name in scans}
    for topic, model in TOPICS.items():
        full = model.model_json_schema()
        simple = _simple(full, full.get("$defs", {}))
        assert simple
        result[topic] = f"hexodus.{model.__name__}", simple
    return {topic: (name, json.dumps(schema).encode()) for topic, (name, schema) in result.items()}


def _list(values: Sequence[float], digits: int) -> list[float | None]:
    """JSON knows no "not a number"; null stands for "no value"."""
    return [round(v, digits) if math.isfinite(v) else None for v in values]


def scan(answer: Answer, offset: float) -> bytes:
    """One scan as JSON. offset: from the robot's clock to the time of day."""
    item, [part] = answer.item, answer.item.parts
    # Without numpy, which would take a quarter of this program's memory for this line alone.
    values = struct.unpack(f"<{len(answer.data[0]) // 4}f", answer.data[0])
    distances, strengths = values[: len(values) // 2], values[len(values) // 2 :]
    first, step = part.first_angle or 0.0, part.step or 0.0
    second, rest = divmod(max(0.0, item.taken + offset), 1)
    message = {
        "timestamp": {"sec": int(second), "nsec": int(rest * 1e9)},
        "frame_id": item.frame,
        "pose": {"position": {"x": 0, "y": 0, "z": 0}, "orientation": {"x": 0, "y": 0, "z": 0, "w": 1}},
        "start_angle": round(first, 5),
        "end_angle": round(first + step * (len(distances) - 1), 5),
        "ranges": _list(distances, 3),
        "intensities": _list(strengths, 0),
        "number": item.number,
        "taken": round(item.taken, 6),
        "seconds": part.seconds,
    }
    return json.dumps(message, separators=(",", ":")).encode()


# ---------------------------------------------------------------- pictures, as ROS 2 writes them

_HEADER = """================================================================================
MSG: std_msgs/Header
builtin_interfaces/Time stamp
string frame_id
================================================================================
MSG: builtin_interfaces/Time
int32 sec
uint32 nanosec
"""
_COLOR = f"std_msgs/Header header\nstring format\nuint8[] data\n{_HEADER}"
_DEPTH = f"""std_msgs/Header header
uint32 height
uint32 width
string encoding
uint8 is_bigendian
uint32 step
uint8[] data
{_HEADER}"""


def pictures(name: str) -> dict[str, tuple[str, str, bytes]]:
    """Topic -> name, kind and text of the schema, for the camera of that name.

    The pictures themselves are in the form of ROS 2, which viewers show and which adds 60 bytes to each.
    """
    full = SensorItem.model_json_schema(by_alias=True)
    about = _simple(full, full.get("$defs", {}))
    return {
        f"/{name}": ("hexodus.SensorItem", "jsonschema", json.dumps(about).encode()),
        f"/{name}/color": ("sensor_msgs/msg/CompressedImage", "ros2msg", _COLOR.encode()),
        f"/{name}/depth": ("sensor_msgs/msg/Image", "ros2msg", _DEPTH.encode()),
    }


def _text(text: str) -> bytes:
    """A string, and zeros up to the next number of four bytes."""
    data = text.encode() + b"\0"
    return struct.pack("<I", len(data)) + data + bytes(-len(data) % 4)


def picture(part: Part, data: bytes, frame: str, time: float) -> bytes:
    """A JPEG, or distances of 16 bits in millimeters, as a message of ROS 2. time: of the day."""
    second, rest = divmod(max(0.0, time), 1)
    head = b"\0\1\0\0" + struct.pack("<iI", int(second), int(rest * 1e9)) + _text(frame)
    if part.as_ == "jpeg":
        return head + _text("jpeg") + struct.pack("<I", len(data)) + data
    width, height = part.width or 0, part.height or 0
    size = struct.pack("<II", height, width)
    return head + size + struct.pack("<I6sBxII", 6, b"16UC1", 0, 2 * width, len(data)) + data


def picture_data(message: bytes, size: int) -> bytes:
    """The `size` bytes of a picture that `picture` has packed: they are its end."""
    return message[len(message) - size :]


def contract() -> str:
    """The format number and every field, also those that viewers do not understand."""
    topics = {topic: model.model_json_schema() for topic, model in TOPICS.items()} | {"/scan": _SCAN}
    # only in a recording of everything, for a camera of this name
    topics |= {
        topic: SensorItem.model_json_schema(by_alias=True) if kind == "jsonschema" else {"ros2msg": name}
        for topic, (name, kind, _) in pictures("camera").items()
    }
    return json.dumps({"format": FORMAT, "topics": topics}, indent=1) + "\n"


if __name__ == "__main__":
    (TREE / "contracts/recording.json").write_text(contract(), encoding="ascii")
