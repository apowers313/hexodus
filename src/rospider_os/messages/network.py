"""What the network service of the host and the web program say to each other (section 13.4).

network.json: what the web program shows. network.sock: one request, one answer, then the service closes the connection.
"""

from typing import Annotated, Literal

from pydantic import Field

from hexodus.wire.messages.common import Code, Maybe, Message, One, Request, Seconds

Kind = Literal["password", "open", "user_name", "other"]
Failure = Literal["wrong_password", "not_found", "no_address", "failed"]
Password = Annotated[str, Field(max_length=1024)]
WifiName = Annotated[str, Field(min_length=1, max_length=32)]


class WifiNetwork(Message):
    name: str
    signal: int  # dBm
    kind: Kind  # how it lets somebody in. The robot can join the first only


class NetworkTold(Message):
    """/run/rospider/network.json. Readable for the web program alone, because the codes are in it."""

    format: One
    code: str = ""  # shown on the display and typed in a browser. Empty: there is a password, or the hour is over
    wifi_code: str = ""  # the password of the robot's own Wi-Fi
    until: Seconds = 0  # on the clock since the start of the computer: then the codes end
    closed: bool = False  # no password, and the hour is over
    own_wifi: Literal["off", "open", "joined", "joining"] = "off"  # joined: by a computer. joining: another Wi-Fi
    interface: str = ""  # of the robot's own Wi-Fi
    networks: list[WifiNetwork] = Field(default_factory=list[WifiNetwork])
    failed: Maybe[Failure] = None  # why the robot is not in its Wi-Fi
    network: str = ""  # which one that is
    to_keep: str = ""  # the interface of a Wi-Fi in memory only, until `keep`. An older host stores each at once
    password_kept: bool = False  # the robot's password was typed before that failure, and need not be typed again


class NetworksRequest(Request):
    t: Literal["networks"]


class SetUpRequest(Request):
    """Only while the robot has no password. With a Wi-Fi exactly while the robot's own Wi-Fi is open."""

    t: Literal["set_up"]
    password: Password
    network: Maybe[WifiName] = None
    wifi_password: Maybe[Password] = None


class JoinRequest(Request):
    """Only when the robot has a password, and with all motors off. Answered when the robot is in it, or not.
    `try`: the Wi-Fi stays in memory until `keep`, so a start brings back the earlier one. `join`, for an older host:
    it is stored at once."""

    t: Literal["join", "try"]
    network: WifiName
    wifi_password: Password


class KeepRequest(Request):
    """A signed-in page came through the Wi-Fi that was tried: it is stored."""

    t: Literal["keep"]


class ForgetRequest(Request):
    """Takes a known Wi-Fi away. Refused with `wifi_in_use` or `wifi_last` unless `confirmed` is that code."""

    t: Literal["forget"]
    network: WifiName
    confirmed: Literal["", "wifi_in_use", "wifi_last"]


NetworkRequest = Annotated[
    NetworksRequest | SetUpRequest | JoinRequest | KeepRequest | ForgetRequest, Field(discriminator="t")
]


class KnownWifi(Message):
    name: str
    in_use: bool  # the robot is in it now


class Networks(Message):
    t: Literal["networks"]
    ok: Literal[True]
    card: bool  # false: this computer has no Wi-Fi
    networks: list[WifiNetwork]
    kept_when_opened: Maybe[bool] = None  # this host knows `try`
    known: Maybe[list[KnownWifi]] = None  # those stored on the card. Left out: this host cannot take one away


class NetworkResult(Message):
    t: Literal["result"]
    ok: bool
    error: Maybe[Code] = None
    message: Maybe[str] = None


NetworkAnswer = Annotated[Networks | NetworkResult, Field(discriminator="t")]
