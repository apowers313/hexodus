"""python -m hexodus_robot.web [--loopback PORT]

Listens on /run/hexodus/web/api.sock always; with HTTPS on port 8443 unless the setup file switched the page off, and
then on port 8080 to lead a browser there that came without https, if the host has the short address; with plain HTTP
for the first setup on the robot's own Wi-Fi, only while that is open (first_setup.py); and with --loopback in plain
HTTP on 127.0.0.1, for the simulator.
"""

import argparse
import asyncio
import contextlib
import ctypes
import logging
import signal
import socket
import sys
from collections.abc import Callable, Coroutine, Generator
from functools import partial
from pathlib import Path
from typing import Any, cast

import uvicorn

from hexodus.wire import clock
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.guard import State
from hexodus_robot import paths, settings
from hexodus_robot.messages.update import SetupResult
from hexodus_robot.transport import notify
from hexodus_robot.web import address, check, display, first_setup, updates
from hexodus_robot.web.app import Replay, Web, create_app, create_setup_app
from hexodus_robot.web.computer import addresses, has_wifi
from hexodus_robot.web.door import Door, Protocol, WebSocketProtocol, local_listener, network_listener

TIDY_SECONDS = 60.0
DISPLAY_SECONDS = 3.0
OWN_WIFI_SECONDS = 1.0
FIRST_CHECK_SECONDS = 20.0  # after the start: by then every program should run
FLAT_AGAIN_SECONDS = 60.0
AGAIN_SECONDS = 3.0
# A client that has vanished without closing is let go after 5 + 10 s, so that its place is free for its return. The
# answer to a ping waits behind a picture on its way, so this may not be much shorter.
PING_SECONDS, PONG_SECONDS = 5, 10

log = logging.getLogger(__name__)


class Server(uvicorn.Server):
    """Several of them run in one loop, so the signals are ours."""

    def __init__(self, config: uvicorn.Config) -> None:
        super().__init__(config)
        self.open = asyncio.Event()

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        yield

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets)
        self.open.set()


def make_server(web: Web, certificate: Path | None = None, app: Any = None) -> Server:
    key = certificate.with_name("certificate-key.pem") if certificate else None
    config = uvicorn.Config(
        app or create_app(web),
        http=cast("Any", partial(Protocol, web.door)),
        ws=WebSocketProtocol,
        lifespan="off",
        log_config=None,
        access_log=False,
        proxy_headers=False,  # nobody stands before us, so nobody may say who is calling
        server_header=False,
        ws_ping_interval=PING_SECONDS,
        ws_ping_timeout=PONG_SECONDS,
        ws_max_size=64 * 1024,
        ws_per_message_deflate=False,  # pictures do not shrink, and the processor is small
        timeout_graceful_shutdown=2,
        ssl_certfile=certificate,
        ssl_keyfile=key,
    )
    return Server(config)


def _listeners(port: int, door: Door) -> list[socket.socket]:
    found: list[socket.socket] = [network_listener("0.0.0.0", port, door)]
    try:
        found.append(network_listener("::", port, door))
    except OSError as error:
        log.info("No IPv6: %s", error)
    return found


def read_setup() -> SetupResult | None:
    """What the setup service says about the setup file. Without it the page stays off."""
    try:
        return SetupResult.model_validate_json((paths.run_dir() / "setup.json").read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        log.error("setup.json cannot be read, so the page stays off: %s", error)
        return None


# ---------------------------------------------------------------- what goes on beside the requests


async def _tidy(web: Web) -> None:
    while True:
        await web.access.tidy(web.connections.browsers(), web.connections.keys())
        await asyncio.to_thread(web.meters.see_programs)
        await asyncio.sleep(TIDY_SECONDS)


def _texts(web: Web) -> list[str]:
    found = [one for one in addresses().values() if one != first_setup.OWN_ADDRESS]
    return display.lines(
        web.info.name, found, web.setup, first_setup.told(),
        locked=web.locked, wifi=has_wifi(), short=web.short, renamed=address.renamed(web.info.name),
    )  # fmt: skip


async def show_address(web: Web) -> None:
    while True:
        texts = await asyncio.to_thread(_texts, web)
        for text in texts:
            shown = None
            while shown != web.own_text:  # once more when somebody put another one there meanwhile
                own, until = shown = web.own_text  # again each time: a guard that restarts has forgotten it
                with contextlib.suppress(Refusal):  # the guard is away: it is shown when it is back
                    await web.shared.show(own if clock.now() < until else text)
            await asyncio.sleep(DISPLAY_SECONDS)
            if await asyncio.to_thread(_texts, web) != texts:
                break  # what is new is shown at once


async def own_wifi_page(web: Web) -> None:
    """The plain page of the first setup: open exactly as long as the robot's own Wi-Fi is."""
    server: Server | None = None
    running: asyncio.Task[None] | None = None
    try:
        while True:
            told = first_setup.told()
            wanted = web.locked and told.own_wifi in ("open", "joined")
            if server and running and (not wanted or running.done()):
                server.should_exit = True
                await running
                server = running = None
            elif wanted and not server:
                try:
                    listener = network_listener(first_setup.OWN_ADDRESS, first_setup.OWN_PORT, web.door, told.interface)
                except OSError as error:  # the address is on its way
                    log.info("The page of the first setup waits: %s", error)
                else:
                    server = make_server(web, app=create_setup_app(web))
                    running = asyncio.create_task(server.serve([listener]))
            await asyncio.sleep(OWN_WIFI_SECONDS)
    finally:
        if server:
            server.should_exit = True


async def _alive() -> None:
    while True:
        notify("WATCHDOG=1")
        await asyncio.sleep(1)


async def _first_check(web: Web) -> None:
    await asyncio.sleep(FIRST_CHECK_SECONDS)
    log.info("System check:\n%s", check.as_text(await web.check()))
    await asyncio.Event().wait()


async def _lasting(work: Callable[[], Coroutine[Any, Any, None]]) -> None:
    """Nothing that goes on beside the requests may end the page and its Stop: after a mistake it begins again."""
    while True:
        try:
            await work()
        except Exception:
            log.exception("It begins again in %.0f s", AGAIN_SECONDS)
        await asyncio.sleep(AGAIN_SECONDS)


async def spare_the_battery(web: Web) -> None:
    """The guard judges the battery; only the host can shut the computer down (section 10.4)."""
    flat = asyncio.Event()

    def look(state: State, _: str) -> None:
        if any(warning.code == "battery_flat" for warning in state.warnings):
            flat.set()

    web.shared.on_state.append(look)
    while True:
        await flat.wait()
        log.warning("The battery is almost flat. The computer shuts down")
        try:
            await updates.act(web.update_socket, "power_off")
        except Refusal as refusal:
            log.error("The computer was not shut down: %s", refusal)
        await asyncio.sleep(FLAT_AGAIN_SECONDS)
        flat.clear()


async def serve(loopback: int | None = None, replay: Replay | None = None) -> None:
    """Until SIGTERM or SIGINT."""
    web = Web(settings.load_joined(), read_setup(), replay)
    local = paths.web_socket()
    listeners: list[socket.socket] = [local_listener(local, web.door)]
    if loopback is not None:
        listeners.append(network_listener("127.0.0.1", loopback, web.door))
    servers = [(make_server(web), listeners)]
    if certificate := web.certificate:
        try:
            secure = make_server(web, certificate)
            secure.config.load()
            servers.append((secure, _listeners(address.PORT, web.door)))
            if web.short:
                plain = make_server(
                    web, app=first_setup.without_https(web.info.name, address.of(web.info.name, web.short))
                )
                servers.append((plain, _listeners(address.PLAIN_PORT, web.door)))
        except OSError as error:  # ssl.SSLError is one of them
            log.error("The page cannot be opened to the network: %s", error)

    loop = asyncio.get_running_loop()

    def end() -> None:
        for server, _ in servers:
            server.should_exit = True

    for number in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(number, end)

    async def ready() -> None:
        for server, _ in servers:
            await server.open.wait()
        notify("READY=1")
        log.info("Ready: %s%s", local, f" and http://127.0.0.1:{loopback}" if loopback is not None else "")

    beside = [
        _alive,
        web.shared.run,
        *(partial(work, web) for work in (_tidy, show_address, own_wifi_page, _first_check, spare_the_battery)),
    ]
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(ready()), *(group.create_task(_lasting(work)) for work in beside)]
        try:
            await asyncio.gather(*(server.serve(sockets) for server, sockets in servers))
        finally:
            for task in tasks:
                task.cancel()
    local.unlink(missing_ok=True)


def own_mistakes(record: logging.LogRecord) -> bool:
    """Of the server's lines. What a stranger sends wrong is not worth one: he could push all others out of the log."""
    return record.levelno >= logging.ERROR and not record.getMessage().startswith("Invalid UTF-8")


def one_heap() -> None:
    """To be called before the first thread. Else the C library gives several threads a heap of their own, and what
    visitors had there does not come back: wave after wave this program grows past its ceiling (board.toml)."""
    m_arena_max = -8  # malloc.h
    ctypes.CDLL(None).mallopt(m_arena_max, 1)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m hexodus_robot.web", description=__doc__)
    parser.add_argument("--loopback", type=int, metavar="PORT", help="also plain HTTP on 127.0.0.1, for the simulator")
    chosen = parser.parse_args()
    one_heap()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    logging.getLogger("uvicorn.error").addFilter(own_mistakes)
    asyncio.run(serve(chosen.loopback))
    return 0


if __name__ == "__main__":
    sys.exit(main())
