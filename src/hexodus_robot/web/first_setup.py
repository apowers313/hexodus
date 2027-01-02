"""First setup in a browser, and joining a Wi-Fi (section 13.4).

This program has no right to change the password or the network. It checks who asks, and hands what was typed to the
network service of the host over network.sock, which checks it again. Without a password nothing but this answers.
"""

import asyncio
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import re
from base64 import b64encode
from pathlib import Path

from starlette.requests import HTTPConnection
from starlette.responses import HTMLResponse, RedirectResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from hexodus.wire import clock
from hexodus.wire.lines import Lines, LineTooLong
from hexodus.wire.messages import Refusal, parse
from hexodus_robot import paths
from hexodus_robot.messages import http
from hexodus_robot.messages.network import NetworkResult, Networks, NetworkTold
from hexodus_robot.web import address
from hexodus_robot.web.computer import addresses, interface_has
from hexodus_robot.web.refused import Refused

ANSWER_WITHIN = 180.0  # seconds: joining takes up to a minute, and an earlier request may be before this one
OWN_ADDRESS, OWN_PORT = "192.168.7.1", 8081  # as in host/hexodus_host/network.py; its firewall sends port 80 there
# Requests that wait for the network service. It does one after the other and goes on when whoever asked has gone.
_places = asyncio.Semaphore(4)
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


def by_number(connection: HTTPConnection) -> str:
    """The number that the browser asked for, as an address of the web has it, when that is where it arrived."""
    host = re.sub(r":\d+$", "", connection.headers.get("host", "")).strip("[]")
    server = connection.scope.get("server") or ("", None)
    try:
        found = ipaddress.ip_address(host)
        if found != ipaddress.ip_address(str(server[0]).partition("%")[0]):
            return ""
    except ValueError:
        return ""
    return str(found) if found.version == 4 else f"[{found}]"


def own_host(connection: HTTPConnection, name: str) -> bool:
    """Whether the browser asked for this robot. A foreign page that made its own name lead here is told by it."""
    host = connection.headers.get("host", "").lower()
    host = re.sub(r":\d+$", "", host).strip("[]")
    names = [one.lower() for one in (name, address.renamed(name)) if one]
    if host in (*names, *(f"{one}.local" for one in names), "localhost"):
        return True
    return bool(by_number(connection))


async def ask(path: Path, **request: str) -> NetworkResult | Networks:
    """Raises Refused. The values are never logged or repeated."""
    if _places.locked():
        raise Refused("busy", "The robot is still busy with its networks. Try again in a moment.")
    async with _places:
        return await _ask(path, request)


async def _ask(path: Path, request: dict[str, str]) -> NetworkResult | Networks:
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
    return http.WifiList(
        card=found.card, networks=found.networks, kept_when_opened=found.kept_when_opened, known=found.known
    )


async def join(path: Path, body: http.JoinWifi) -> None:
    """The Wi-Fi is kept when a signed-in page came through it (Web.page_came), with an older host at once."""
    try:
        await ask(path, t="try", network=body.network, wifi_password=body.password)
    except Refused as refused:
        if refused.code != "bad_message" or refused.text:
            raise
        await ask(path, t="join", network=body.network, wifi_password=body.password)


async def forget(path: Path, body: http.ForgetWifi) -> None:
    try:
        await ask(path, t="forget", network=body.network, confirmed=body.confirmed or "")
    except Refused as refused:
        if refused.code != "bad_message" or refused.text:
            raise
        raise Refused("not_supported", "The host system of this robot cannot do that. Update it first.") from None


def way_on(browser: str, there: str) -> str:
    """What to press on the warning of this browser, by its User-Agent header. Of an unknown one: what it may be."""
    steps = {
        "Edge": f'"Advanced", then "Continue to {there}"',
        "Firefox": '"Advanced", then "Accept the Risk and Continue"',
        "Safari": '"Show Details", then "visit this website"',
        "Chrome": f'"Advanced", then "Proceed to {there}"',
    }
    marks = {"Edge": r" EdgA?/", "Firefox": r" Firefox/", "Safari": r" Version/.* Safari/", "Chrome": r" Chrome/"}
    # Others name themselves beside Chrome or Safari. So do Chrome, Edge and Firefox on an iPhone or iPad (CriOS,
    # EdgiOS, FxiOS): Safari is inside, but they may show a warning of their own.
    if not re.search(r"OPR/|Vivaldi/|YaBrowser/|SamsungBrowser/|CriOS/|EdgiOS/|FxiOS/|; wv\)", browser):
        for which, mark in marks.items():
            if re.search(mark, browser):
                return f"<p>Choose {steps[which]}.</p>"
    return "<ul>" + "".join(f"<li>{which}: {step}.</li>" for which, step in steps.items()) + "</ul>"


def before_warning(name: str, page: str, browser: str = "", number: str = "") -> HTMLResponse:
    """What a browser gets that came without https: our own words, before its red ones.

    A browser that has accepted the certificate can reach `page`, and goes on by itself. `number`: the robot's, for a
    computer on which the name does not lead on."""
    name, page = html.escape(name), html.escape(page)
    shown = page.removeprefix("https://")
    by_its_number = (
        f'<p>If that does not open, use the robot\'s number instead:</p><p><a href="https://{number}/">{number}</a></p>\n'
        if number
        else ""
    )
    script = 'const a=document.querySelector("a").href;fetch(a,{mode:"no-cors"}).then(()=>location.replace(a),()=>{})'
    proof = b64encode(hashlib.sha256(script.encode()).digest()).decode()
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>{name}</title>
<meta name="viewport" content="width=device-width"><meta name="color-scheme" content="light dark">
<style>body{{max-width:38rem;margin:2rem auto;padding:0 1rem;font:1rem/1.45 sans-serif}}a{{display:inline-block;
padding:.8rem 1.2rem;border:2px solid;border-radius:5px;font-weight:600;text-decoration:none}}</style>
<h1>{name}</h1>
<p>Your browser has never met this robot, so on the next screen it warns that the connection is "not private".
For a device in your own home that is expected.</p>
{way_on(browser, shown)}
<p>Do this for this address only. Never for a website on the internet.</p>
<p><a href="{page}/">Continue</a></p>
{by_its_number}<script>{script}</script></html>""",
        headers={
            "Content-Security-Policy": f"default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{proof}'; "
            "connect-src https:; frame-ancestors 'none'",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


def hangs_at_a_name(browser: str) -> bool:
    """Apple's browser engine, also inside Chrome, Edge and Firefox on an iPhone or iPad. For a name whose certificate
    it does not know it shows no warning and waits for good (Safari 27.2, 2027-01-02). For a number it does warn."""
    return bool(re.search(r" Version/.* Safari/|CriOS/|EdgiOS/|FxiOS/", browser))


def number_here(scope: Scope) -> str:
    """The robot's IPv4 number in the network through which this came."""
    arrived = str((scope.get("server") or ("", None))[0])
    return next((number for interface, number in addresses().items() if interface_has(interface, arrived)), "")


def without_https(name: str, page: str) -> ASGIApp:
    """All that answers on the plain port in a network: the way to `page`, whatever is asked. For programs only that.

    Who came by the robot's number keeps it: the name may not work on that computer. Apple's browsers are led to it."""

    async def answer(scope: Scope, receive: Receive, send: Send) -> None:
        number = by_number(HTTPConnection(scope)) if scope["type"] == "http" else ""
        read = scope["type"] == "http" and scope["method"] in ("GET", "HEAD") and not scope["path"].startswith("/api/")
        if read:
            browser = HTTPConnection(scope).headers.get("user-agent", "")
            if hangs_at_a_name(browser):
                number = number or number_here(scope)
            there = f"https://{number}" if number else page
            await before_warning(name, there, browser, "" if number else number_here(scope))(scope, receive, send)
        else:
            there = f"https://{number}" if number else page
            await RedirectResponse(f"{there}/", 307)(scope, receive, send)

    return answer
