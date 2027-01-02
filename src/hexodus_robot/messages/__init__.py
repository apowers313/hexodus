"""The messages that only our own programs use, and HTTP. The others are in hexodus.wire.messages.

Importing this package, or any part of it, teaches `parse` of the library these channels as well.

`python -m hexodus_robot.messages` writes the JSON Schemas and the table of hexodus.codes to contracts/.
"""

from hexodus.wire.messages import Message, guard
from hexodus.wire.messages.channels import CHANNELS
from hexodus_robot.messages import http, media, network, update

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

__all__ = ["CHANNELS", "HTTP"]
