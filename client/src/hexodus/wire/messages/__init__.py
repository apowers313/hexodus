"""The messages that pass between a program and the robot: the only definition (record 0005).

Reading a line:   message = parse("web.sock.in", line)     raises Refusal(code, text)
Writing a line:   Stop(t="stop", v=1).to_line()
"""

from hexodus.wire.messages.channels import adapter, message_types, parse, stop_in
from hexodus.wire.messages.common import (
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

__all__ = [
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
