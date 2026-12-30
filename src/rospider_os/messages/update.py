"""Messages of update.sock (section 15.1): one request, one answer, then the service closes the connection.

An action is answered as soon as it is accepted or refused; how it goes on is read with `status`.
"""

from typing import Annotated, Literal

from pydantic import Field

from rospider_os.messages.common import Code, Maybe, Message, Request, Version

Action = Literal["check", "install", "go_back", "restart", "power_off", "logs"]


class StatusRequest(Request):
    t: Literal["status"]


class CheckRequest(Request):
    t: Literal["check"]


class InstallRequest(Request):
    t: Literal["install"]
    version: Version


class GoBackRequest(Request):
    t: Literal["go_back"]


class RestartRequest(Request):
    t: Literal["restart"]


class PowerOffRequest(Request):
    t: Literal["power_off"]


class LogsRequest(Request):
    t: Literal["logs"]


UpdateRequest = Annotated[
    StatusRequest | CheckRequest | InstallRequest | GoBackRequest | RestartRequest | PowerOffRequest | LogsRequest,
    Field(discriminator="t"),
]


class LastAction(Message):
    action: Action
    ok: bool
    version: Maybe[Version] = None
    error: Maybe[Code] = None
    message: Maybe[str] = None  # for settings_refused: file, line and reason
    time: Maybe[str] = None  # wall-clock time, RFC 3339; left out while the clock is not set


class Newest(Message):
    version: Version
    notes: str = ""
    host: int  # the host number it needs


class UpdateStatus(Message):
    t: Literal["status"]
    ok: Literal[True]
    running: Version
    good: Version
    previous: Maybe[Version] = None
    trial: Maybe[Version] = None
    newest: Maybe[Newest] = None  # as of the last check
    host: int
    doing: Maybe[Action] = None
    step: Maybe[Literal["fetching", "checking", "starting", "on_trial"]] = None
    last: Maybe[LastAction] = None


class UpdateResult(Message):
    """For `logs`, `bytes` bytes of text follow the line."""

    t: Literal["result"]
    ok: bool
    error: Maybe[Code] = None
    message: Maybe[str] = None
    bytes: Maybe[int] = None


UpdateAnswer = Annotated[UpdateStatus | UpdateResult, Field(discriminator="t")]
