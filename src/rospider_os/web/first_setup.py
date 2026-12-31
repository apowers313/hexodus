"""First setup in a browser, and joining a Wi-Fi (section 13.4).

This program has no right to change the password or the network. It checks who asks, and hands what was typed to the
network service of the host over network.sock, which checks it again. Without a password nothing but this answers.
"""

import asyncio
import hmac
import ipaddress
import json
import logging
import re
from pathlib import Path

from starlette.requests import HTTPConnection

from rospider_os import clock, paths
from rospider_os.messages import Refusal, http, parse
from rospider_os.messages.network import NetworkResult, Networks, NetworkTold
from rospider_os.transport import Lines, LineTooLong
from rospider_os.web.refused import Refused

ANSWER_WITHIN = 180.0  # seconds: joining takes up to a minute, and an earlier request may be before this one
OWN_ADDRESS, OWN_PORT = "192.168.7.1", 8081  # as in host/rospider_host/network.py; its firewall sends port 80 there
LOOK_ALIKES = str.maketrans("szgqub", "5299v8")

log = logging.getLogger(__name__)


def told() -> NetworkTold:
    """What the network service says. An older host has none: then there is nothing to set up here."""
    try:
        found = NetworkTold.model_validate_json((paths.run_dir() / "network.json").read_bytes())
    except FileNotFoundError:
        return NetworkTold(format=1)
    except (OSError, ValueError) as error:
        log.error("network.json cannot be read: %s", type(error).__name__)  # not the error: a code may stand in it
        return NetworkTold(format=1)
    if found.code and clock.now() > found.until:
        return NetworkTold(format=1, closed=True, failed=found.failed, network=found.network)
    return found


def same_code(typed: str, code: str) -> bool:
    """Capitals, spaces and hyphens do not count, and a look-alike that no code has is taken for the sign it is like."""
    plain = re.sub(r"[\W_]", "", typed.lower()).translate(LOOK_ALIKES)
    return bool(code) and hmac.compare_digest(plain.encode(), code.replace("-", "").encode())


def own_host(connection: HTTPConnection, name: str) -> bool:
    """Whether the browser asked for this robot. A foreign page that made its own name lead here is told by it."""
    host = connection.headers.get("host", "").lower()
    host = re.sub(r":\d+$", "", host).strip("[]")
    if host in (name.lower(), f"{name.lower()}.local", "localhost"):
        return True
    server = connection.scope.get("server") or ("", None)
    try:  # by a number: that at which it arrived
        return ipaddress.ip_address(host) == ipaddress.ip_address(str(server[0]).partition("%")[0])
    except ValueError:
        return False


async def ask(path: Path, **request: str) -> NetworkResult | Networks:
    """Raises Refused. The values are never logged or repeated."""
    try:
        line = parse("network.sock.in", json.dumps(request)).to_line()
        lines = await Lines.connect(path)
    except OSError:
        raise Refused("not_supported", "The host system of this robot cannot do that. Update it first.") from None
    try:
        async with asyncio.timeout(ANSWER_WITHIN):
            await lines.send(line)
            answer = parse("network.sock.out", await lines.read() or b"")
    except (TimeoutError, ConnectionError, LineTooLong, Refusal):
        raise Refused("internal", "The network service did not answer.") from None
    finally:
        await lines.close()
    if not answer.ok:
        raise Refused(answer.error or "internal", answer.message or "")
    return answer


async def set_up(path: Path, body: http.SetUp) -> None:
    more = {} if body.network is None else {"network": body.network, "wifi_password": body.wifi_password or ""}
    await ask(path, t="set_up", password=body.password, **more)


async def wifi_list(path: Path) -> http.WifiList:
    found = await ask(path, t="networks")
    if not isinstance(found, Networks):
        raise Refused("internal", "The network service did not answer.")
    return http.WifiList(card=found.card, networks=found.networks)
