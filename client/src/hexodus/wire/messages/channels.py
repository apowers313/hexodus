"""Reading a message by the channel it came on: those of the safety program, of `live` and of the sensors.

hexodus_robot.messages adds the channels that only our own programs use."""

import contextlib
import json
from functools import cache
from typing import Any, get_args

from pydantic import TypeAdapter, ValidationError

from hexodus.wire.messages import guard, live, sensors
from hexodus.wire.messages.common import Refusal, as_reason, explain

# channel.direction -> type. "in" is toward the robot's side: guard, web program, sensor.
CHANNELS: dict[str, Any] = {
    "web.sock.in": guard.WebCommand,
    "web.sock.out": guard.ClientAnswer,
    "ros.sock.in": guard.RosCommand,
    "ros.sock.out": guard.ClientAnswer,
    "watch.sock.in": guard.WatchCommand,
    "watch.sock.out": guard.ClientAnswer,
    "service.sock.in": guard.ServiceCommand,
    "service.sock.out": guard.ServiceAnswer,
    "motion.sock.in": guard.MotionCommand,
    "motion.sock.out": guard.MotionAnswer,
    "live.in": live.LiveCommand,
    "live.out": live.LiveAnswer,
    "sensors.in": sensors.SensorRequest,
    "sensors.out": sensors.SensorAnswer,
}


@cache
def adapter(channel: str) -> TypeAdapter[Any]:
    """Validator and schema of one channel and direction, for example "live.out"."""
    return TypeAdapter(CHANNELS[channel])


def message_types(channel: str) -> list[str]:
    """The values of `t` on a channel; empty for the sensor lines, which have none."""
    union = get_args(CHANNELS[channel])
    models = get_args(union[0]) if union and hasattr(union[0], "__args__") else ()
    return [get_args(m.model_fields["t"].annotation)[0] for m in models if "t" in m.model_fields]


@cache
def _known_commands() -> frozenset[str]:
    guarded = ("web.sock.in", "ros.sock.in", "watch.sock.in", "service.sock.in", "motion.sock.in", "live.in")
    return frozenset(t for channel in guarded for t in message_types(channel))


def stop_in(channel: str, line: bytes | str) -> Any:
    """The Stop in a line, without what is wrong in it and with a reason made to fit. None: it holds no Stop."""
    try:
        found: Any = json.loads(line, strict=False)
        if found["t"] != "stop" or "stop" not in message_types(channel):
            return None
    except (ValueError, RecursionError, TypeError, KeyError):
        return None
    reason = found.get("reason")
    stop = {"t": "stop", "v": 1, "reason": as_reason(reason) if isinstance(reason, str) else ""}
    for field in ("id", "by"):
        with contextlib.suppress(ValidationError):
            if field in found:
                adapter(channel).validate_json(json.dumps(stop | {field: found[field]}))
                stop[field] = found[field]
    return adapter(channel).validate_json(json.dumps(stop))


def parse(channel: str, line: bytes | str, *, exact: bool = False) -> Any:
    """One message. A command that exists but not on this channel is `not_allowed`; anything else wrong `bad_message`.

    A Stop is obeyed whatever else is wrong in its message.

    exact: also refuse unknown fields where readers normally ignore them; for tests of a writer.
    """
    try:
        return adapter(channel).validate_json(line, extra="forbid" if exact else None)
    except ValidationError as error:
        if not exact and (stop := stop_in(channel, line)):
            return stop
        first = error.errors(include_url=False, include_input=False)[0]
        tag = first.get("ctx", {}).get("tag")
        if first["type"] == "union_tag_invalid" and tag in _known_commands():
            raise Refusal("not_allowed", f"{tag} cannot be sent here") from None
        raise Refusal("bad_message", explain(error)) from None
