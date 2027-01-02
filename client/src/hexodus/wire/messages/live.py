"""Messages of the WebSocket `live` (section 12.3): those of web.sock and a few of its own."""

from typing import Annotated, Literal

from pydantic import Field

from hexodus.wire.messages.common import ClientNumber, Maybe, Name, Reason, Speaker
from hexodus.wire.messages.guard import (
    AllowAssistant,
    Arm,
    ClearStop,
    Command,
    Event,
    GuardHello,
    Keep,
    LieDown,
    MotorsOff,
    Release,
    Result,
    RoundOnly,
    Stand,
    State,
    Stop,
    Take,
    Wish,
)


class LiveHello(Command):
    """First message of the client. Pages and the assistant have the name the robot knows them by."""

    t: Literal["hello"]
    name: Maybe[Name] = None
    rate: Annotated[int, Field(ge=0, le=30)] = 10  # states a second


class Ask(Command):
    """Assistant only. Answered after allow_assistant, not_now or 60 s."""

    t: Literal["ask"]
    reason: Reason


class NotNow(Command):
    """Page only: the answer to the event `asked`."""

    t: Literal["not_now"]
    client: ClientNumber


class Visible(Command):
    """Page only: sent at the start, at each change, and at least once a second while no other message is sent."""

    t: Literal["visible"]
    visible: bool


class LiveHelloAnswer(GuardHello):
    kind: Speaker
    name: Name
    interface: str  # version of the public interface, for example "1.0"


LiveCommand = Annotated[
    LiveHello
    | Take
    | Release
    | Keep
    | AllowAssistant
    | Arm
    | Wish
    | Stand
    | LieDown
    | MotorsOff
    | ClearStop
    | Stop
    | Ask
    | NotNow
    | Visible,
    Field(discriminator="t"),
]
LiveAnswer = Annotated[LiveHelloAnswer | RoundOnly | State | Event | Result, Field(discriminator="t")]
