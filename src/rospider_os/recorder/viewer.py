"""What a common viewer needs to show our messages: a schema for each topic, and scans in a form it can draw.

As a program it writes contracts/recording.json, all that a recording promises: python -m rospider_os.recorder.viewer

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
from hexodus.wire.sensors import Answer
from rospider_os.paths import TREE
from rospider_os.recorder.store import FORMAT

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
        result[topic] = f"rospider.{model.__name__}", simple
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


def contract() -> str:
    """The format number and every field, also those that viewers do not understand."""
    topics = {topic: model.model_json_schema() for topic, model in TOPICS.items()} | {"/scan": _SCAN}
    return json.dumps({"format": FORMAT, "topics": topics}, indent=1) + "\n"


if __name__ == "__main__":
    (TREE / "contracts/recording.json").write_text(contract(), encoding="ascii")
