"""The way to the robot through its web server: address, key, certificate, HTTP, WebSockets.

The only way from another computer and for the assistant. On the robot programs need it only for what the web server
alone has: pictures and videos that are kept, meters and the display.
"""

import contextlib
import ipaddress
import json
import os
import ssl
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, NamedTuple, cast
from urllib.parse import urlsplit

import httpx
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.client import connect as connect_async
from websockets.asyncio.client import unix_connect as unix_connect_async
from websockets.exceptions import ConnectionClosed, WebSocketException
from websockets.sync.client import connect, unix_connect
from websockets.sync.connection import Connection as Socket

from hexodus.errors import ConnectionLost, NotSignedIn, Refused, RobotError, from_answer
from hexodus.wire.connection import Connection
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.live import LiveHello

LOCAL_SOCKET = "/run/rospider/web/api.sock"
API = "/api/v1/"
INTERFACE = "1"  # the major version this package speaks (section 15.3)
SILENCE = 5.0  # seconds without any message: the robot sends 30 a second
OPENING = 10.0  # seconds
LARGEST = 64 * 1024 * 1024  # bytes in one message


class Address(NamedTuple):
    url: str
    socket: str | None  # a Unix socket: on the robot, or forwarded by SSH
    ssl: ssl.SSLContext | None


def find_address(given: str | None) -> Address:
    text = given or LOCAL_SOCKET
    if text.startswith("/"):
        return Address("http://localhost", text, None)
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.path.strip("/"):
        raise ValueError(f"{text} is not an address like https://robot-7f3a.local")
    url = f"{parts.scheme}://{parts.netloc}"
    if parts.scheme == "https":
        return Address(url, None, _trust())
    if not _this_computer(parts.hostname):
        raise ValueError("http is only for this computer, because it would show the key to others. Use https")
    return Address(url, None, None)


def _this_computer(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _trust() -> ssl.SSLContext:
    """Trusts the robot's certificate and nothing else."""
    file = Path(os.environ.get("HEXODUS_CERTIFICATE") or Path.home() / ".config/rospider/certificate.pem")
    try:
        context = ssl.create_default_context(cafile=str(file))
    except (OSError, ssl.SSLError) as error:
        raise ConnectionLost(
            f"The robot's certificate cannot be read from {file}: {error}. Copy it from the robot over SSH, "
            "as the guide for the page says, or name the file in HEXODUS_CERTIFICATE."
        ) from error
    # The key that signed it is gone, so the certificate itself is the anchor. Python 3.13 does this by itself.
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    return context


def find_key(given: str | None) -> str:
    if key := given or os.environ.get("HEXODUS_KEY"):
        return key.strip()
    file = Path.home() / ".config/rospider/key"
    try:
        if file.stat().st_mode & 0o077:
            raise NotSignedIn(f"Others can read the key in {file}. Run: chmod 600 {file}")
        return file.read_text(encoding="utf-8").strip()
    except OSError:
        raise NotSignedIn(
            f"No application key. Make one on the robot's website, under Settings, Security, and put it into {file}, "
            "into the variable HEXODUS_KEY, or into Robot(key=...)."
        ) from None


def _refusal(answer: httpx.Response) -> RobotError:
    try:
        return from_answer(answer.json()["error"])
    except (ValueError, KeyError, TypeError):
        return ConnectionLost(f"No answer of a robot, but HTTP {answer.status_code}")


class LiveLines:
    """`live` as wire.connection reads and writes lines."""

    def __init__(self, socket: ClientConnection) -> None:
        self._socket = socket

    async def read(self) -> bytes | None:
        try:
            return await self._socket.recv(decode=False)
        except ConnectionClosed:
            return None

    async def send(self, *parts: bytes) -> None:
        try:
            await self._socket.send(b"".join(parts).decode())
        except ConnectionClosed as closed:
            raise ConnectionResetError(str(closed)) from None

    def offer(self, line: bytes) -> bool:
        """Nobody sends this way what may be left out."""
        return False

    async def close(self) -> None:
        try:
            await self._socket.close()
        finally:
            self._socket.transport.abort()  # also when the wait for the other side is interrupted


class Web:
    """One robot behind its web server."""

    def __init__(self, address: Address, key: str) -> None:
        self._address, self._headers = address, {"Authorization": f"Bearer {key}"}
        self._http = httpx.Client(
            base_url=address.url,
            headers=self._headers,
            transport=httpx.HTTPTransport(uds=address.socket, verify=address.ssl or True),
            timeout=OPENING,
            trust_env=False,  # the robot is near: no proxy, and no password from .netrc
        )

    @property
    def web(self) -> "Web":
        return self

    def close(self) -> None:
        self._http.close()

    # ------------------------------------------------------------ the connection of a Link

    async def open(self, name: str) -> Connection:
        """Raises RobotError."""
        try:
            lines = LiveLines(await (unix_connect_async if self._address.socket else connect_async)(**self._to("live")))
        except (OSError, WebSocketException) as error:
            where = self._address.socket or self._address.url
            raise ConnectionLost(f"No connection to the robot at {where}: {error}") from error
        with contextlib.suppress(ConnectionError):  # closed already: the last line, which is read now, says why
            await lines.send(LiveHello(t="hello", v=1, name=name, rate=30).to_line())
        try:
            found = await Connection.greeted(lines, "live.out", SILENCE)
        except Refusal as refusal:
            raise from_answer({"error": refusal.code, "message": refusal.text}) from refusal
        interface = str(json.loads(found.line)["interface"])
        if interface.split(".")[0] != INTERFACE:
            await found.close()
            text = f"The robot speaks version {interface} of the interface, this package version {INTERFACE}. "
            raise Refused(text + "Install the hexodus that fits the robot's release.", "not_supported")
        return found

    def about(self) -> tuple[dict[str, Any], str]:
        """What the robot is, and its drawing."""
        return self.http("GET", "robot").json(), self.http("GET", "robot/urdf").text

    def sensor(self, name: str) -> AbstractContextManager[Socket]:
        """A WebSocket. It connects when this is called or entered; the version of websockets decides."""
        made = cast("Callable[..., AbstractContextManager[Socket]]", unix_connect if self._address.socket else connect)
        return made(**self._to(f"sensors/{name}"))

    def stop(self, reason: str, seconds: float) -> None:
        """On a connection of its own."""
        self.http("POST", "stop", {"reason": reason}, seconds)

    def _to(self, path: str) -> dict[str, Any]:
        """What both clients of websockets take."""
        return {
            **({"path": self._address.socket} if self._address.socket else {}),
            "uri": f"ws{self._address.url[4:]}{API}{path}",
            "ssl": self._address.ssl,
            "proxy": None,
            "additional_headers": self._headers,
            "compression": None,  # pictures are compressed already, and the rest is small
            "open_timeout": OPENING,
            "close_timeout": 1,
            "max_size": LARGEST,
        }

    # ------------------------------------------------------------ HTTP

    def http(self, method: str, path: str, body: object = None, timeout: float = OPENING) -> httpx.Response:
        try:
            answer = self._http.request(method, API + path, json=body, timeout=timeout)
        except httpx.HTTPError as error:
            raise ConnectionLost(f"The web server of the robot does not answer: {error}") from error
        if answer.is_success:
            return answer
        raise _refusal(answer)

    def download(self, path: str, to: str) -> None:
        """Into a file, piece by piece."""
        try:
            with self._http.stream("GET", API + path, timeout=OPENING) as answer:
                if answer.is_success:
                    with Path(to).open("wb") as file:
                        for piece in answer.iter_bytes():
                            file.write(piece)
                    return
                answer.read()
        except httpx.HTTPError as error:
            raise ConnectionLost(f"The web server of the robot does not answer: {error}") from error
        raise _refusal(answer)
