"""What the host services and the release say to each other (sections 13.3 and 15.1).

update.sock: one request, one answer, then the service closes the connection.
An action is answered as soon as it is accepted or refused; how it goes on is read with `status`.
"""

from typing import Annotated, Literal

from pydantic import Field

from rospider_os.messages.common import Code, Maybe, Message, One, Request, Version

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


class SetupResult(Message):
    """/run/rospider/setup.json, written by the setup service at every start before our programs (section 13.3)."""

    format: One
    page: bool  # the page may be reached over the network
    ok: bool  # the setup file was applied, or had not changed
    message: str = ""  # else: line and reason, never the text of the line
    short: str = ""  # the reason once more, for the 18 signs of the robot's display


UpdateAnswer = Annotated[UpdateStatus | UpdateResult, Field(discriminator="t")]
