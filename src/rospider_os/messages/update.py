"""What the host services and the release say to each other (sections 13.3 and 15.1).

update.sock: one request, one answer, then the service closes the connection.
An action is answered as soon as it is accepted or refused; how it goes on is read with `status`.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from hexodus.wire.messages.common import Code, Maybe, Message, One, Request, SignedVersion, Version

# What of the robot wrote a line of the log. system: everything that is none of the others.
LogPart = Literal["camera", "lidar", "walking", "safety", "website", "recorder", "wifi", "system"]
Action = Literal["check", "install", "go_back", "restart", "power_off", "logs"]


class StatusRequest(Request):
    t: Literal["status"]


class CheckRequest(Request):
    t: Literal["check"]


class InstallRequest(Request):
    t: Literal["install"]
    version: SignedVersion


class GoBackRequest(Request):
    t: Literal["go_back"]


class RestartRequest(Request):
    t: Literal["restart"]


class PowerOffRequest(Request):
    t: Literal["power_off"]


class LogsRequest(Request):
    """Alone all of the last 7 days as text. With `lines` only the newest so many, one `LoggedLine` each.
    When all of these have one time, all lines of that time."""

    t: Literal["logs"]
    lines: Maybe[Annotated[str, Field(pattern=r"^([1-9][0-9]?|[1-4][0-9][0-9]|500)$")]] = None
    before: Maybe[Annotated[str, Field(pattern=r"^[1-9][0-9]{0,16}$")]] = None  # microseconds since 1970
    part: Maybe[LogPart] = None

    @model_validator(mode="after")
    def _only_with_lines(self) -> Self:
        if self.lines is None and (self.before or self.part):
            raise ValueError("before and part need lines")
        return self


class LoggedLine(Message):
    """Follows the answer to `logs` with `lines`, newest first."""

    time: int  # microseconds since 1970
    part: LogPart
    text: str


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


class Origin(Message):
    """Who built a release. Signed: by GitHub, and the robot has checked it. Else: who put it on the robot."""

    signed: bool
    repository: Maybe[str] = None  # such as owner/name
    commit: Maybe[str] = None
    run: Maybe[str] = None  # address of the run at GitHub that built it
    by: Maybe[str] = None  # as the command said that put it there; no proof
    time: Maybe[str] = None  # when it was signed, or put there; RFC 3339


class Newest(Message):
    version: SignedVersion
    notes: str = ""
    host: int  # the host number it needs
    origin: Maybe[Origin] = None


class System(Message):
    """The operating system of the robot's computer. Left out of the status when it came with the card."""

    version: Maybe[Version] = None  # left out for one that its owner made from a folder
    origin: Origin


class UpdateStatus(Message):
    t: Literal["status"]
    ok: Literal[True]
    running: Version
    origin: Maybe[Origin] = None  # of the running release; left out when nobody recorded it, as before host 2
    good: Version
    previous: Maybe[Version] = None
    previous_origin: Maybe[Origin] = None
    system: Maybe[System] = None  # what card/put-on-spare wrote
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
