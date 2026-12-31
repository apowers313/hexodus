"""Every message between the programs and to the outside: the only definition (record 0005).

Reading a line:   message = parse("web.sock.in", line)     raises Refusal(code, text)
Writing a line:   Stop(t="stop", v=1).to_line()

`python -m rospider_os.messages` writes the JSON Schemas and the table of errors.py to contracts/.
"""

from rospider_os.messages import guard, http, media, network, update
from rospider_os.messages.channels import CHANNELS, adapter, message_types, parse, stop_in
from rospider_os.messages.common import (
    MAX_FROM_GUARD,
    MAX_JOINTS,
    MAX_TO_GUARD,
    MAX_UPDATE_REQUEST,
    Message,
    Party,
    Refusal,
    Request,
    explain,
)

CHANNELS.update(
    {
        "recorder.sock.in": media.MediaRequest,
        "recorder.sock.out": media.MediaAnswer,
        "update.sock.in": update.UpdateRequest,
        "update.sock.out": update.UpdateAnswer,
        "network.sock.in": network.NetworkRequest,
        "network.sock.out": network.NetworkAnswer,
    }
)
HTTP: dict[str, type[Message]] = {
    model.__name__: model
    for model in vars(http).values()
    if isinstance(model, type) and issubclass(model, Message) and model.__module__ == http.__name__
} | {model.__name__: model for model in (guard.State, update.UpdateStatus, update.UpdateResult)}

__all__ = [
    "CHANNELS",
    "HTTP",
    "MAX_FROM_GUARD",
    "MAX_JOINTS",
    "MAX_TO_GUARD",
    "MAX_UPDATE_REQUEST",
    "Message",
    "Party",
    "Refusal",
    "Request",
    "adapter",
    "explain",
    "message_types",
    "parse",
    "stop_in",
]
