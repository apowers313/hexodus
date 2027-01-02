"""All addresses of the web program: /api/v1 and the page (section 12.3)."""

import asyncio
import gzip
import json
import logging
import os
import platform
from collections.abc import AsyncIterator, Awaitable, Callable, MutableMapping, Sequence
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, cast
from urllib.parse import quote

from fastapi import Depends, FastAPI, Query, Request, Response, Security, WebSocket
from fastapi import Path as InPath
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.security import APIKeyCookie, HTTPBearer
from pydantic import ValidationError
from pydantic.json_schema import models_json_schema
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect, HTTPConnection
from starlette.websockets import WebSocketDisconnect

from hexodus.wire import clock
from hexodus.wire.messages import Message, Refusal, explain
from hexodus.wire.messages.guard import State
from hexodus.wire.messages.sensors import Form
from hexodus.wire.sensors import Answer
from hexodus_robot import __version__, paths, robotfile, settings
from hexodus_robot.messages import http as bodies
from hexodus_robot.messages.media import (
    AskRecording,
    AskVideo,
    DeleteMedia,
    EndRecording,
    EndVideo,
    ListMedia,
    RecordEverything,
    RecordVideo,
    TakePicture,
)
from hexodus_robot.messages.network import NetworkTold
from hexodus_robot.messages.update import SetupResult, UpdateResult, UpdateStatus
from hexodus_robot.meters import Reader as MeterReader
from hexodus_robot.settings import Joined, reference
from hexodus_robot.web import address, calibration, check, chimes, first_setup, meters, updates
from hexodus_robot.web.access import COOKIE, COOKIE_SECONDS, Access
from hexodus_robot.web.computer import Computer, interface_has, room_folder
from hexodus_robot.web.connections import Connections, Who
from hexodus_robot.web.door import Door
from hexodus_robot.web.guard import Shared
from hexodus_robot.web.live import Live
from hexodus_robot.web.media import ask_recorder, media_file
from hexodus_robot.web.refused import Refused, error_body, refused_result
from hexodus_robot.web.selfcheck import SelfCheck
from hexodus_robot.web.sensors import MEDIA, Sensors, sensor_error, usual_form
from hexodus_robot.web.stops import StopList

API = "/api/v1"
MAX_BODY = 64 * 1024
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; "
    "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

LAID_DOWN = 10.0  # seconds after which the assistant's permission to lay the robot down no longer shuts it down
# Seconds after which a robot that still answers has not shut down. One that is silent may still be at work: systemd
# gives every program that hangs so long, and only the text on the display says that all have ended.
OFF_WITHIN = 90.0
OWN_BUILD = "HEXODUS_OWN_BUILD"  # set by whoever puts changed files over those of the release (section 18)
log = logging.getLogger(__name__)


class Replay(Protocol):
    """A recording that is played in place of a robot (python -m hexodus_robot.replay)."""

    def state(self) -> bodies.ReplayState: ...
    def set(self, wanted: bodies.SetReplay) -> bodies.ReplayState: ...


class Web:
    """Everything the program holds while it runs. Settings are read once, at the start."""

    def __init__(self, joined: Joined, setup: SetupResult | None = None, replay: Replay | None = None) -> None:
        self.replay = replay
        own = paths.var_dir() / "web"
        own.mkdir(parents=True, exist_ok=True)
        self.secrets = paths.etc_dir() / "secrets/web"
        self.joined, self.setup = joined, setup
        self.robot = robotfile.load_robot(joined.owner.robot)
        about = settings.load_about()
        self.info, self.urdf = about.robot, about.urdf
        if os.environ.get(OWN_BUILD):
            self.info = self.info.model_copy(update={"own_build": True})
        self.short = address.is_short()
        model = robotfile.model_text(joined.owner.robot)
        self.model = gzip.compress(model.encode(), mtime=0) if model else b""  # a quarter of the way over a weak Wi-Fi
        self.access = Access(self.secrets)
        self.connections = Connections()
        self.door = Door()
        self.shared = Shared(paths.guard_socket("web"))
        if (seconds := settings.lie_down_after(joined)) != joined.owner.lie_down_after:
            self.lies_down_after(seconds)  # set on the page since the guard's file was written
        self.chimes = settings.next_chimes(joined)  # the same for these: what is heard now, by situation
        self.shared.chimes = {n: c for n, c in self.chimes.items() if c != getattr(joined.owner.chimes, n)}
        self.live = Live(paths.guard_socket("web"), self.shared)
        self.seen = meters.Seen()
        self.sensors = Sensors(self.robot.sensor, self.seen)
        self.meters = MeterReader(room_folder())
        self.shared.on_state.append(self.seen.state)
        self.computer = Computer(self.info.board, room_folder())
        self.own_text: tuple[str, float] = ("", 0.0)  # what somebody put on the display, and until when
        self.stops = StopList(own / "stops.json")
        self.shared.on_state.append(lambda state, _: self.stops.see(state, self.shared.boot, self.shared.cleared))
        self.update_socket = paths.run_dir() / "update.sock"
        self.self_check = SelfCheck(
            paths.guard_socket("web"),
            self.shared,
            joined,
            self.robot,
            own / "self-check.json",
            lambda: updates.act(self.update_socket, "restart"),
        )
        self.shared.on_state.append(lambda state, _: self.self_check.see(state))
        self.network_socket = paths.run_dir() / "network.sock"
        self._keeping: asyncio.Task[None] | None = None

    def lies_down_after(self, seconds: float) -> None:
        """What GET robot says, and every guard hears that starts from now on."""
        self.info = self.info.model_copy(update={"lie_down_after": seconds})
        self.shared.lie_down_after = seconds

    def sounds_like(self, situation: str, chime: str) -> None:
        """The same for a chime."""
        self.chimes[situation] = self.shared.chimes[situation] = chime

    @property
    def certificate(self) -> Path | None:
        return self.secrets / "certificate.pem" if self.setup and self.setup.page else None

    @property
    def locked(self) -> bool:
        """A robot that shows its page to the network and has no password yet: nothing answers but its first setup."""
        return self.setup is not None and self.setup.page and not self.access.has_password

    def page_came(self, connection: HTTPConnection) -> None:
        """A signed-in one. When it came through a Wi-Fi that the host has only in memory, the owner can reach the
        robot there, and the host may store it."""
        interface, (address, _) = first_setup.told().to_keep, connection.scope.get("server") or ("", None)
        if interface and not self._keeping and interface_has(interface, str(address)):
            self._keeping = asyncio.create_task(self._keep_wifi())

    async def _keep_wifi(self) -> None:
        try:
            await first_setup.ask(self.network_socket, t="keep")
        except Refused as refused:  # the next request of a page asks again
            log.warning("The new Wi-Fi could not be stored: %s", refused)
        finally:
            self._keeping = None

    async def check(self) -> bodies.CheckReport:
        return await check.check(self.shared, self.sensors, self.robot, self.joined, self.certificate)

    async def log_file(self) -> AsyncIterator[bytes]:
        """What somebody needs who is asked for help. It holds no secret: none is ever logged or in the settings."""
        yield (await self._log_head()).encode("utf-8", "replace")
        try:
            async for piece in updates.log_text(self.update_socket):
                yield piece
        except Refusal as refusal:
            yield f"Not available: {refusal.text or refusal.code}\n".encode()

    async def _log_head(self) -> str:
        report = await self.check()
        calibrated = settings.calibration_path()
        faults = paths.var_dir() / "recordings/faults"

        def files() -> tuple[str, str]:
            try:
                text = calibrated.read_text(encoding="utf-8") if calibrated.exists() else "none"
            except (OSError, UnicodeDecodeError) as error:
                text = f"cannot be read: {error}"
            try:
                newest = str(max(faults.iterdir(), default="none"))
            except OSError:
                newest = "none"
            return text, newest

        measured, newest = await asyncio.to_thread(files)
        rows = [f"{row.path} = {row.value}  ({row.origin})" for row in reference.rows(self.joined)]
        stops = [
            f"{s.time or f'{s.now:.1f} s after start {s.boot[:8]}'}  {s.by.kind} {s.by.name}: {s.reason} {s.part or ''}"
            for s in self.stops.newest_first.stops
        ]
        parts = {
            "Robot": [
                f"Hexodus {__version__}{', own build' if self.info.own_build else ''}",
                f"Robot: {self.info.title}",
                f"Board: {self.info.board}",
                f"Kernel: {platform.release()} {platform.machine()}",
            ],
            "System check": [check.as_text(report)],
            "Settings in use": rows,
            "Calibration": [measured],
            "Newest recording of a fault": [newest],
            "Last stops, newest first": stops or ["none"],
            "Log of the last 7 days": [],
        }
        return "".join(
            f"== {title}\n" + "".join(f"{line}\n" for line in lines) + "\n" for title, lines in parts.items()
        )


# ---------------------------------------------------------------- who may do what

_cookie = APIKeyCookie(name=COOKIE, scheme_name="page", description="A signed-in browser", auto_error=False)
_bearer = HTTPBearer(scheme_name="key", description="Authorization: Bearer KEY", auto_error=False)


def _web(connection: HTTPConnection) -> Web:
    return connection.app.state.web


def _own_address(connection: HTTPConnection) -> bool | None:
    """Whether a browser sent this from the robot's own page. None: no browser."""
    origin = connection.headers.get("origin")
    if origin is None:
        return None
    scheme = "https" if connection.scope["scheme"] in ("https", "wss") else "http"
    return origin.lower() == f"{scheme}://{connection.headers.get('host', '')}".lower()


def _identify(connection: HTTPConnection) -> Who:
    if _web(connection).locked:
        raise Refused("not_signed_in", "This robot has no password yet. Set it up in a browser first.")
    who = _web(connection).access.identify(connection)
    if who is None:
        raise Refused("not_signed_in")
    connection.state.signed_in(who.kind)
    if who.kind == "page":
        _web(connection).page_came(connection)
    return who


def _checked_origin(request: Request, who: Who | None) -> None:
    """A changing request of a browser comes from the page itself, or from a foreign page that must not do it."""
    if request.method not in ("GET", "HEAD"):
        own = _own_address(request)
        if own is False or (own is None and who and who.kind == "page"):
            raise Refused("not_allowed", "This request did not come from the robot's own page.")


def _anybody(request: Request) -> None:
    _checked_origin(request, None)


async def _page(request: Request, _: Annotated[str | None, Security(_cookie)] = None) -> Who:
    who = _identify(request)
    if who.kind != "page":
        raise Refused("not_allowed", "Only a signed-in page may do that.")
    _checked_origin(request, who)
    return who


async def _reader(
    request: Request, _: Annotated[str | None, Security(_cookie)] = None, __: Annotated[Any, Security(_bearer)] = None
) -> Who:
    """Page, program or assistant."""
    who = _identify(request)
    _checked_origin(request, who)
    return who


async def _page_or_program(who: Annotated[Who, Depends(_reader)]) -> Who:
    if who.kind == "assistant":
        raise Refused("not_allowed")
    return who


Page = Annotated[Who, Depends(_page)]
PageOrProgram = Annotated[Who, Depends(_page_or_program)]
Reader = Annotated[Who, Depends(_reader)]


# ---------------------------------------------------------------- bodies


async def _read(request: Request) -> bytes:
    """Called only after the sign-in has been checked, and never more than fits. Raises Refused."""
    data = bytearray()
    try:
        async for piece in request.stream():
            data += piece
            if len(data) > MAX_BODY:
                raise Refused("bad_message", "The request is too long.")
    except ClientDisconnect:  # not our mistake: a stranger could fill the log with it
        raise Refused("bad_message", "The request was cut off.") from None
    return bytes(data)


def _parse[M: Message](data: bytes, model: type[M]) -> M:
    try:
        return model.model_validate_json(data)
    except ValidationError as error:
        raise Refused("bad_message", explain(error)) from None


async def _body[M: Message](request: Request, model: type[M]) -> M:
    return _parse(await _read(request), model)


def _takes(model: type[Message], required: bool = True) -> dict[str, Any]:
    """The body in the OpenAPI file."""
    schema = {"$ref": f"#/components/schemas/{model.__name__}"}
    return {"requestBody": {"required": required, "content": {"application/json": {"schema": schema}}}}


def _json(message: Message) -> Response:
    return Response(message.model_dump_json(by_alias=True), media_type="application/json")


def _address(request: Request) -> str:
    return request.client.host if request.client else ""


# ---------------------------------------------------------------- the addresses


def _only_looked_at(connection: HTTPConnection) -> None:
    """Of a recording nothing is changed, taken, stored or stopped: who tries is told that it is no robot."""
    allowed = {f"{API}/{name}" for name in ("login", "logout", "replay")}
    if connection.scope.get("method", "GET") not in ("GET", "HEAD") and connection.url.path not in allowed:
        raise Refused("replay")


def create_app(web: Web) -> FastAPI:
    app = FastAPI(
        title="Hexodus",
        version=bodies.INTERFACE,
        openapi_url=None,
        separate_input_output_schemas=False,
        responses={"default": {"model": bodies.ErrorBody, "description": "Refused"}},
    )
    app.state.web = web
    if web.replay:
        app.router.dependencies.append(Depends(_only_looked_at))
    app.add_middleware(_Headers)
    app.add_exception_handler(Refusal, _refused)
    app.add_exception_handler(RequestValidationError, _wrong_address)
    app.add_exception_handler(HTTPException, _no_such)
    app.add_exception_handler(Exception, _own_mistake)
    _access_routes(app, web)
    _robot_routes(app, web)
    _media_routes(app)
    _replay_routes(app, web)
    _care_routes(app, web)
    _sockets(app, web)
    _page_files(app, web)
    app.openapi = lambda: _openapi(app)
    return app


KeyId = Annotated[str, InPath(pattern=r"^[0-9a-f]{16}$")]


def _access_routes(app: FastAPI, web: Web) -> None:
    access, connections = web.access, web.connections

    @app.get(f"{API}/session", response_model=bodies.SessionInfo, dependencies=[Depends(_anybody)])
    async def get_session(request: Request) -> Response:
        """The robot's name, and whether this browser is signed in."""
        who = None if web.locked else access.identify(request)
        if who is None or who.kind != "page":
            told = first_setup.told() if web.locked else None
            setup = "code" if told and told.code else "closed" if told and told.closed else None
            return _json(bodies.SessionInfo(name=web.info.name, signed_in=False, setup=setup))
        web.page_came(request)
        answer = _json(
            bodies.SessionInfo(
                name=web.info.name,
                signed_in=True,
                computer=who.name,
                assistant=access.has_assistant,
            )
        )
        _set_cookie(request, answer, request.cookies[COOKIE])  # the browser counts anew
        return answer

    @app.post(f"{API}/login", status_code=204, openapi_extra=_takes(bodies.Login), dependencies=[Depends(_anybody)])
    async def login(request: Request) -> Response:
        """Signs this browser in; the answer sets the cookie."""
        body = await _body(request, bodies.Login)
        before = access.identify(request)
        replaced = before.browser if before else ""
        cookie = await access.sign_in(
            _address(request), body.password, body.name, replaced, gone=request.is_disconnected
        )
        answer = Response(status_code=204)
        _set_cookie(request, answer, cookie)
        return answer

    @app.post(f"{API}/setup", status_code=204, openapi_extra=_takes(bodies.SetUp), dependencies=[Depends(_anybody)])
    async def set_up(request: Request) -> Response:
        """The first setup: with the code on the robot's display, a password is set and this browser is signed in."""
        if not first_setup.own_host(request, web.info.name):
            raise Refused("not_allowed", "Open the robot's page at the address on its display.")
        body = await _body(request, bodies.SetUp)
        if not web.locked:
            raise Refused("not_allowed", "This robot has a password now. Sign in with it.")
        access.count_try(_address(request))
        if not (code := first_setup.told().code):
            raise Refused("not_allowed", "Setup is closed. Switch the robot off and on.")
        if not first_setup.same_code(body.code or "", code):
            log.warning("A setup from %s had a wrong code", _address(request) or "the local socket")
            raise Refused("not_signed_in", "That is not the code on the display.")
        await first_setup.set_up(web.network_socket, bodies.SetUp(password=body.password))
        answer = Response(status_code=204)
        _set_cookie(request, answer, await access.let_in(body.name or "Computer"))
        return answer

    @app.post(f"{API}/logout", status_code=204)
    async def logout(who: Page, request: Request) -> Response:
        """Signs this browser out and closes its connections. With `no_space` it is signed out too, but only until the
        next start of the robot: the message says what to do."""
        answer = Response(status_code=204)
        try:
            await access.sign_out(who.browser)
        except Refused as refused:
            answer = await _refused(request, refused)
        connections.end(lambda w: w.browser == who.browser, Refused("not_signed_in"))
        answer.delete_cookie(COOKIE)
        return answer

    @app.post(f"{API}/computer-name", status_code=204, openapi_extra=_takes(bodies.ComputerName))
    async def computer_name(who: Page, request: Request) -> None:
        """The name under which the others see this browser's computer."""
        await access.rename(who, (await _body(request, bodies.ComputerName)).name)

    @app.post(f"{API}/password", status_code=204, openapi_extra=_takes(bodies.NewPassword))
    async def password(who: Page, request: Request) -> None:
        """A new password. Signs out all other browsers."""
        body = await _body(request, bodies.NewPassword)
        await access.change_password(who, body.current, body.new)
        new = Refused("not_signed_in", "The password was changed. Sign in again.", reason="new_key")
        connections.end(lambda w: w.kind == "page" and w.browser != who.browser, new)

    # ---- application keys

    def end_old_keys() -> None:
        """Whatever a program had open with a key that was replaced or deleted."""
        why = Refused("not_signed_in", "This application key was replaced or deleted.", reason="new_key")
        connections.end(lambda w: w.kind == "program" and not access.counts(w.key), why)

    @app.get(f"{API}/application-keys", response_model=bodies.ApplicationKeys)
    async def get_keys(_: Page) -> Response:
        """The keys with which programs sign in: their names and when each was made and last used, never the keys."""
        return _json(bodies.ApplicationKeys(keys=access.keys(connections.keys())))

    @app.post(
        f"{API}/application-keys",
        response_model=bodies.ApplicationKeyMade,
        openapi_extra=_takes(bodies.NewApplicationKey),
    )
    async def new_key(_: Page, request: Request) -> Response:
        """One more key, shown once. The others go on working."""
        body = await _body(request, bodies.NewApplicationKey)
        return _json(bodies.ApplicationKeyMade(key=await access.new_key(body.name)))

    @app.post(f"{API}/application-keys/{{key}}", response_model=bodies.ApplicationKeyMade)
    async def replace_key(_: Page, key: KeyId) -> Response:
        """Another key in the place of this one, shown once. The old one stops working and its connections end."""
        try:
            return _json(bodies.ApplicationKeyMade(key=await access.replace_key(key)))
        finally:
            end_old_keys()

    @app.delete(f"{API}/application-keys/{{key}}", status_code=204)
    async def delete_key(_: Page, key: KeyId) -> None:
        """The key stops working and its connections end."""
        try:
            await access.delete_key(key)
        finally:
            end_old_keys()


def create_setup_app(web: Web) -> FastAPI:
    """The one plain page of the robot's own Wi-Fi: whoever is there has typed the code of the display already.

    It knows its own files and the first setup, and nothing of the robot: no state, no camera, no control."""
    app = FastAPI(openapi_url=None)
    app.state.web = web
    app.add_middleware(_Headers)
    app.add_exception_handler(Refusal, _refused)
    app.add_exception_handler(HTTPException, _no_such)
    app.add_exception_handler(Exception, _own_mistake)

    def here(request: Request) -> NetworkTold:
        """Raises Refused for a page from elsewhere: its name, not the robot's number, stands in Host or Origin."""
        right = request.headers.get("host", "") == first_setup.OWN_ADDRESS
        if request.method not in ("GET", "HEAD"):
            right = right and request.headers.get("origin", "") == f"http://{first_setup.OWN_ADDRESS}"
        if not right:
            raise Refused("not_allowed", f"Open the robot's page at http://{first_setup.OWN_ADDRESS}")
        told = first_setup.told()
        if not web.locked or told.own_wifi not in ("open", "joined"):
            raise Refused("not_allowed", "Setup is over. Look at the robot's display.")
        return told

    @app.get(f"{API}/session")
    async def session(_: Annotated[NetworkTold, Depends(here)]) -> Response:
        return _json(bodies.SessionInfo(name=web.info.name, signed_in=False, setup="own_wifi"))

    @app.get(f"{API}/setup")
    async def look(told: Annotated[NetworkTold, Depends(here)]) -> Response:
        return _json(
            bodies.SetupInfo(
                code=told.wifi_code,
                page=address.to_open(web.info.name, web.short),
                networks=told.networks,
                failed=told.failed,
                network=told.network,
                password_kept=told.password_kept,
            )
        )

    @app.post(f"{API}/setup", status_code=204, dependencies=[Depends(here)])
    async def set_up(request: Request) -> None:
        body = await _body(request, bodies.SetUp)
        if body.network is None:
            raise Refused("bad_message", "Choose a Wi-Fi.")
        await first_setup.set_up(web.network_socket, body)

    _page_files(app, web, dependencies=[Depends(here)])
    return app


def _set_cookie(request: Request, answer: Response, value: str) -> None:
    # Without https the robot listens for this computer only: the SSH tunnel and the simulator.
    secure = request.url.scheme == "https"
    answer.set_cookie(COOKIE, value, max_age=COOKIE_SECONDS, httponly=True, secure=secure, samesite="strict")


def _robot_routes(app: FastAPI, web: Web) -> None:
    @app.get(f"{API}/state", response_model=State)
    async def get_state(_: Reader) -> Response:
        """The newest state of the robot."""
        return _json(web.shared.state)

    @app.get(f"{API}/stops", response_model=bodies.Stops)
    async def get_stops(_: Reader) -> Response:
        """The last stops with their reasons, newest first."""
        return _json(web.stops.newest_first)

    @app.get(f"{API}/robot", response_model=bodies.RobotInfo)
    async def get_robot(_: Reader) -> Response:
        """What this robot is and has."""
        return _json(web.info)

    @app.get(f"{API}/robot/urdf", response_class=Response, responses={200: {"content": {"application/xml": {}}}})
    async def get_urdf(_: Reader) -> Response:
        """The drawing of the robot."""
        return Response(web.urdf, media_type="application/xml")

    @app.get(f"{API}/robot/model", response_class=Response, responses={200: {"content": {"application/json": {}}}})
    async def get_model(_: Reader, request: Request) -> Response:
        """What the robot looks like, part by part, for the page: its form may change. Not every robot has one."""
        if not web.model:
            raise HTTPException(404)
        if "gzip" in request.headers.get("accept-encoding", ""):
            return Response(web.model, media_type="application/json", headers={"Content-Encoding": "gzip"})
        return Response(gzip.decompress(web.model), media_type="application/json")

    @app.get(f"{API}/computer", response_model=bodies.ComputerInfo)
    async def get_computer(_: PageOrProgram) -> Response:
        """The computer in the robot."""
        _not_recorded(web)
        return _json(await asyncio.to_thread(web.computer.info))

    @app.get(f"{API}/meters", response_model=bodies.Meters)
    async def get_meters(_: Reader) -> Response:
        """How computer, sensors and programs are doing, for finding a fault. Measured only when asked."""
        _not_recorded(web)
        names = [sensor.name for sensor in web.robot.sensor]
        return _json(await meters.read(web.meters, web.seen, web.shared, names))

    @app.post(f"{API}/display", status_code=204, openapi_extra=_takes(bodies.DisplayText))
    async def display(_: PageOrProgram, request: Request) -> None:
        """Shows a text on the robot's small display for some seconds, in place of its name and address."""
        body = await _body(request, bodies.DisplayText)
        await web.shared.show(body.text)
        web.own_text = (body.text, clock.now() + body.seconds if body.text else 0.0)

    @app.post(f"{API}/stop", status_code=204, openapi_extra=_takes(bodies.StopRequest, required=False))
    async def stop(who: Reader, request: Request) -> None:
        """Stop. Answered when the stop is latched, which is before the robot is at rest."""
        reason = ""
        if data := await _read(request):
            try:
                reason = _parse(data, bodies.StopRequest).reason
            except Refused as refused:
                log.info("Stop with a body that is wrong, obeyed all the same: %s", refused.text)
        await web.shared.stop(who.party, reason)

    @app.get(
        f"{API}/sensors/{{name}}/{{kind}}",
        response_class=Response,
        responses={
            200: {
                "description": "The bytes. The header Robot-Item holds the line that describes them.",
                "content": {"application/octet-stream": {}, "image/jpeg": {}, "image/png": {}},
                "headers": {"Robot-Item": {"schema": {"type": "string"}}},
            }
        },
    )
    async def get_sensor(
        who: Reader,
        name: Annotated[str, InPath(max_length=40)],
        kind: Annotated[str, InPath(max_length=40)],
        form: Annotated[Form | None, Query(alias="as")] = None,
    ) -> Response:
        """The newest item of a sensor. Left out, `as` is jpeg for color, table for computed kinds, else raw."""
        found: list[Answer] = []

        async def ask() -> None:
            found.append(await web.sensors.one(name, kind, form))

        await web.connections.run(who, "sensors", ask)  # it opens a connection to the sensor like a WebSocket does
        (answer,) = found
        media = MEDIA.get(form or usual_form(kind), "application/octet-stream")
        return Response(answer.data[0], media_type=media, headers={"Robot-Item": answer.line.decode()})


MediaName = Annotated[str, InPath(pattern=bodies.MEDIA_NAME)]  # so nothing a client sends leads out of the folder


def _media_routes(app: FastAPI) -> None:
    """The recorder takes, keeps and deletes; this program only reads (section 6)."""

    @app.get(f"{API}/media", response_model=bodies.MediaList)
    async def get_media(_: PageOrProgram) -> Response:
        """The pictures, videos and recordings on the robot, newest first."""
        return _json(await ask_recorder(ListMedia(t="list"), "list"))

    @app.post(f"{API}/media/picture", response_model=bodies.MediaFile)
    async def take_picture(_: Reader) -> Response:
        """Takes a picture with the robot's camera and keeps it on the robot."""
        return _json(await ask_recorder(TakePicture(t="picture"), "file"))

    @app.get(f"{API}/video", response_model=bodies.VideoState)
    async def get_video(_: Reader) -> Response:
        """Whether a video is being recorded, for how long, and why the last one ended."""
        return _json(await ask_recorder(AskVideo(t="video_state"), "video"))

    @app.post(f"{API}/video", response_model=bodies.VideoState, openapi_extra=_takes(bodies.NewVideo, required=False))
    async def record_video(_: Reader, request: Request) -> Response:
        """Begins a video. It goes on without this client, until its time is up or its end is asked for."""
        data = await _read(request)
        seconds = _parse(data, bodies.NewVideo).seconds if data else None
        return _json(await ask_recorder(RecordVideo(t="video", seconds=seconds), "video"))

    @app.post(f"{API}/video/end", response_model=bodies.VideoState)
    async def end_video(_: Reader) -> Response:
        """Ends the video. Answered when its file is finished; without a video nothing changes."""
        return _json(await ask_recorder(EndVideo(t="end_video"), "video"))

    @app.get(f"{API}/recording", response_model=bodies.RecordingState)
    async def get_recording(_: Reader) -> Response:
        """Whether everything is being recorded, for how long, and why the last recording ended."""
        return _json(await ask_recorder(AskRecording(t="recording_state"), "recording"))

    @app.post(
        f"{API}/recording",
        response_model=bodies.RecordingState,
        openapi_extra=_takes(bodies.NewRecording, required=False),
    )
    async def record_everything(_: PageOrProgram, request: Request) -> Response:
        """Begins one file with color pictures, depth, lidar, motion sensor, servos, orders and events. It goes on
        without this client, until its time is up or its end is asked for."""
        data = await _read(request)
        seconds = _parse(data, bodies.NewRecording).seconds if data else None
        return _json(await ask_recorder(RecordEverything(t="recording", seconds=seconds), "recording"))

    @app.post(f"{API}/recording/end", response_model=bodies.RecordingState)
    async def end_recording(_: PageOrProgram) -> Response:
        """Ends the recording. Answered when its file is finished; without a recording nothing changes."""
        return _json(await ask_recorder(EndRecording(t="end_recording"), "recording"))

    @app.get(
        f"{API}/media/{{name}}",
        response_class=Response,
        responses={
            200: {"content": {"image/jpeg": {}, "video/webm": {}, "application/octet-stream": {}}},
            206: {"description": "A part"},
        },
    )
    async def get_media_file(_: PageOrProgram, name: MediaName) -> Response:
        """One picture, video or recording. A part of it with the header Range."""
        return await media_file(name)

    @app.get(
        f"{API}/media/{{name}}/cover",
        response_class=Response,
        responses={200: {"content": {"image/jpeg": {}}}},
    )
    async def get_media_cover(_: PageOrProgram, name: MediaName) -> Response:
        """A picture to show in a list: the picture itself, or the first one of a video."""
        return await media_file(name, cover=True)

    @app.delete(f"{API}/media/{{name}}", status_code=204)
    async def delete_media(_: Page, name: MediaName) -> None:
        """Deletes it from the robot. It cannot be brought back."""
        await ask_recorder(DeleteMedia(t="delete", name=name))


def _not_recorded(web: Web) -> None:
    """What this computer measures of itself says nothing of the robot that was recorded."""
    if web.replay:
        raise Refused("replay", "What the robot's computer did is not in the recording.")


def _replay_routes(app: FastAPI, web: Web) -> None:
    def played() -> Replay:
        if web.replay is None:
            raise Refused("not_found", "This is the robot and not a recording.")
        return web.replay

    @app.get(f"{API}/replay", response_model=bodies.ReplayState)
    async def get_replay(_: Reader) -> Response:
        """Where a recording is that is played in place of a robot. A robot itself answers `not_found`."""
        return _json(played().state())

    @app.post(f"{API}/replay", response_model=bodies.ReplayState, openapi_extra=_takes(bodies.SetReplay))
    async def set_replay(_: Reader, request: Request) -> Response:
        """Pauses the recording that is played, lets it go on, or sends it to another place."""
        return _json(played().set(await _body(request, bodies.SetReplay)))


def _care_routes(app: FastAPI, web: Web) -> None:
    @app.get(f"{API}/settings", response_model=bodies.SettingsReport)
    async def get_settings(_: Page) -> Response:
        """The settings in use with their origin, and the mistakes for which a file was refused."""
        percent = await asyncio.to_thread(settings.battery_warning, web.joined)
        wrong, ignored = (
            [
                bodies.Mistake(
                    file=m.file, line=m.line, path=m.path or None, reason=m.reason, allowed=m.allowed or None
                )
                for m in found
            ]
            for found in (settings.mistakes(web.joined), settings.ignored(web.joined))
        )
        return _json(
            bodies.SettingsReport(
                values=reference.rows(web.joined), mistakes=wrong, ignored=ignored, battery_warning=percent
            )
        )

    @app.post(f"{API}/settings/battery-warning", status_code=204, openapi_extra=_takes(bodies.SetBatteryWarning))
    async def post_battery_warning(_: Page, request: Request) -> None:
        """Below which charge the robot warns. It counts from the next start of the programs, and rules nothing else."""
        body = await _body(request, bodies.SetBatteryWarning)
        try:
            await asyncio.to_thread(settings.store_battery_warning, body.percent, web.joined)
        except OSError:
            text = "The robot could not store that. Its card may be full or damaged."
            raise Refused("no_space", text) from None

    @app.post(f"{API}/settings/lie-down-after", status_code=204, openapi_extra=_takes(bodies.SetLieDownAfter))
    async def post_lie_down_after(_: Page, request: Request) -> None:
        """How long the robot stands with nobody in control before it lies down by itself. It counts at once."""
        body = await _body(request, bodies.SetLieDownAfter)
        try:
            await asyncio.to_thread(settings.store_lie_down_after, body.seconds, web.joined)
        except OSError:
            text = "The robot could not store that. Its card may be full or damaged."
            raise Refused("no_space", text) from None
        web.lies_down_after(body.seconds)
        await web.shared.tell_lie_down_after()

    @app.get(f"{API}/chimes", response_model=bodies.Chimes)
    async def get_chimes(_: Page) -> Response:
        """When the robot is heard and with which notes, and the chimes to choose from."""
        return _json(await asyncio.to_thread(chimes.report, web.joined, web.chimes))

    @app.post(f"{API}/chimes", status_code=204, openapi_extra=_takes(bodies.SetChime))
    async def post_chime(_: Page, request: Request) -> None:
        """Another chime for a situation, or none. It counts at once."""
        body = await _body(request, bodies.SetChime)
        await asyncio.to_thread(chimes.store, body)
        web.sounds_like(body.situation, body.chime)
        await web.shared.tell_chimes()

    @app.post(f"{API}/chimes/check", response_model=bodies.Chime, openapi_extra=_takes(bodies.ChimeText))
    async def check_chime(_: Page, request: Request) -> Response:
        """The notes of a chime, or what is wrong with it. Nothing is stored or heard."""
        return _json(chimes.read(await _body(request, bodies.ChimeText)))

    @app.post(f"{API}/chimes/play", status_code=204, openapi_extra=_takes(bodies.ChimeText))
    async def play_chime(_: Page, request: Request) -> None:
        """Lets the robot play a chime once. Refused while it plays one of its own; one of its own cuts it off."""
        await chimes.play(await _body(request, bodies.ChimeText), web.joined, web.shared)

    @app.get(f"{API}/check", response_model=bodies.CheckReport)
    async def get_check(_: Page) -> Response:
        """The system check, done now. It can take some seconds, because the sensors are asked."""
        return _json(await web.check())

    @app.get(f"{API}/logs", response_class=StreamingResponse, responses={200: {"content": {"text/plain": {}}}})
    async def get_logs(_: Page) -> Response:
        """Everything somebody needs who is asked for help, as one text file without secrets."""
        name = {"Content-Disposition": 'attachment; filename="hexodus-log.txt"'}
        return StreamingResponse(web.log_file(), media_type="text/plain; charset=utf-8", headers=name)

    @app.get(f"{API}/logs/lines", response_model=bodies.LogLines)
    async def get_log_lines(_: Page, ask: Annotated[bodies.AskLogLines, Query()]) -> Response:
        """Some lines of the same log, newest first: what each of the robot's programs wrote, and the system check at
        the start. Older ones with `before`."""
        return _json(await updates.log_lines(web.update_socket, ask))

    @app.post(f"{API}/calibration", status_code=204, openapi_extra=_takes(bodies.Calibration))
    async def post_calibration(_: Page, request: Request) -> None:
        """Stores what the tilt sensor reads on level ground. It counts from the next start of the programs."""
        body = await _body(request, bodies.Calibration)
        calibration.check_state(web.shared.state)
        await calibration.store(body, web.robot)

    @app.get(f"{API}/wifi", response_model=bodies.WifiList)
    async def get_wifi(_: Page) -> Response:
        """The Wi-Fi networks that the robot sees now. It takes some seconds."""
        return _json(await first_setup.wifi_list(web.network_socket))

    @app.post(f"{API}/wifi", status_code=204, openapi_extra=_takes(bodies.JoinWifi))
    async def join_wifi(_: Page, request: Request) -> None:
        """Joins a Wi-Fi, with all motors off. Answered when the robot is in it, or not: up to a minute."""
        await first_setup.join(web.network_socket, await _body(request, bodies.JoinWifi))

    @app.post(f"{API}/wifi/forget", status_code=204, openapi_extra=_takes(bodies.ForgetWifi))
    async def forget_wifi(_: Page, request: Request) -> None:
        """Takes a known Wi-Fi away. `wifi_in_use` and `wifi_last` say what follows, and nothing has changed: ask the
        person, then send the same again with that code in `confirmed`."""
        await first_setup.forget(web.network_socket, await _body(request, bodies.ForgetWifi))

    @app.get(f"{API}/self-check", response_model=bodies.SelfCheck)
    async def get_self_check(_: Page) -> Response:
        """The self-check of the servos: how it goes on for each, or its last result. While it runs, ask once a second:
        when no page has asked for 5 seconds it pauses before the next movement, and after a minute more it ends."""
        return _json(web.self_check.seen())

    @app.post(f"{API}/self-check", status_code=204)
    async def start_self_check(_: Page) -> None:
        """The robot turns all its servos through their range by itself, which takes about a quarter of an hour. Nobody
        may be in control. What it finds out about a zero point it stores, and then the programs restart."""
        await web.self_check.start()

    @app.post(f"{API}/self-check/end", status_code=204)
    async def end_self_check(_: Page) -> None:
        """Ends it in order: the robot lies down. To halt the robot, use Stop."""
        web.self_check.end()

    @app.post(f"{API}/self-check/undo", status_code=204)
    async def undo_self_check(_: Page) -> None:
        """Takes back everything that the robot set by itself, with the motors off. Then the programs restart."""
        await web.self_check.undo()

    @app.get(f"{API}/update", response_model=UpdateStatus)
    async def get_update(_: Page) -> Response:
        """The releases on the card, and how an action goes on."""
        return _json(await updates.status(web.update_socket))

    @app.post(f"{API}/update/install", response_model=UpdateResult, openapi_extra=_takes(bodies.InstallUpdate))
    async def install(_: Page, request: Request) -> Response:
        """Fetches, checks and tries a newer release."""
        body = await _body(request, bodies.InstallUpdate)
        return _json(await updates.act(web.update_socket, "install", body.version))

    @app.post(f"{API}/update/power-off", response_model=bodies.ShutDown)
    async def power_off(who: Reader) -> Response:
        """Shuts the robot's computer down; only somebody at the robot can turn it on again. The robot must lie with its
        motors off, and nobody be in control. The assistant may do it only right after it had control and laid the robot
        down."""
        state = await web.shared.nobody("Somebody is in control of the robot. It was not shut down.")
        if who.kind == "assistant":  # its permission ends as the robot lies, so what it did with it counts
            end = state.last_end
            if not (end and (end.who, end.reason) == (who.party, "lay_down") and state.now - end.now < LAID_DOWN):
                raise Refused("not_allowed", "The assistant needs permission, and lays the robot down first.")
        await updates.act(web.update_socket, "power_off")  # the host asks the guard whether all motors are off
        log.warning("The %s %s shuts the computer down", who.kind, who.name)
        return _json(bodies.ShutDown(within=OFF_WITHIN))

    @app.post(f"{API}/update/{{action}}", response_model=UpdateResult)
    async def update(_: Page, action: Literal["check", "go-back", "restart"]) -> Response:
        """Look for a release; try the one before; restart the programs."""
        known: dict[str, Literal["check", "go_back", "restart"]] = {
            "check": "check", "go-back": "go_back", "restart": "restart",
        }  # fmt: skip
        return _json(await updates.act(web.update_socket, known[action]))


# ---------------------------------------------------------------- WebSockets


def _sockets(app: FastAPI, web: Web) -> None:
    @app.websocket(f"{API}/live")
    async def live(socket: WebSocket) -> None:
        await _serve(web, socket, "live", lambda who: web.live.talk(socket, who), refused_result)

    @app.websocket(f"{API}/sensors/{{name}}")
    async def sensors(socket: WebSocket, name: str) -> None:
        await _serve(web, socket, "sensors", lambda _: web.sensors.talk(socket, name), sensor_error)


async def _serve(
    web: Web,
    socket: WebSocket,
    place: Literal["live", "sensors"],
    talk: Callable[[Who], Any],
    last_line: Callable[[Refusal], str],
) -> None:
    """A browser cannot read why a WebSocket was refused. So it is accepted, told, and closed."""
    own = _own_address(socket)
    if own is False:
        await socket.close()  # before accepting, this is the answer 403
        return
    await socket.accept()
    try:
        try:
            who = _identify(socket)
            if who.kind == "page" and own is None:
                raise Refused("not_allowed", "This connection did not come from the robot's own page.")
            await web.connections.run(who, place, lambda: talk(who))
        except Refusal as refusal:
            async with asyncio.timeout(1):
                await socket.send_text(last_line(refusal))
        await socket.close()
    except (WebSocketDisconnect, RuntimeError, TimeoutError) as error:
        # Gone, or too slow for its last line. Starlette says RuntimeError when the client closed first.
        log.debug("A WebSocket ended: %s", error)


# ---------------------------------------------------------------- the page itself


def _page_files(app: FastAPI, web: Web, dependencies: Sequence[Any] = ()) -> None:
    @app.get("/manifest.webmanifest", include_in_schema=False, dependencies=dependencies)
    def manifest() -> Response:
        """What a browser needs to install the page. The app is named after the robot: two robots, two names."""
        if (found := _page_file("manifest.webmanifest")) is None:
            raise HTTPException(404)
        told = json.loads(found[0].read_text(encoding="ascii")) | {"name": web.info.name, "short_name": web.info.name}
        return Response(json.dumps(told), media_type="application/manifest+json", headers={"Cache-Control": found[1]})

    @app.get("/{path:path}", include_in_schema=False, dependencies=dependencies)
    async def page(path: str, request: Request) -> Response:
        # One robot is one address, else a browser takes it for two apps. Who comes by number keeps the number.
        long = address.of(web.info.name, short=False).removeprefix("https://").lower()
        if web.short and not path.startswith("api/") and request.headers.get("host", "").lower() == long:
            return RedirectResponse(f"{address.of(web.info.name, short=True)}/{quote(path)}", 307)
        found = None if path.startswith("api/") else await asyncio.to_thread(_page_file, path)
        if found is None:
            raise HTTPException(404)
        file, kept = found
        return _PageFile(file, headers={"Cache-Control": kept})


class _PageFile(FileResponse):
    """Sent to anybody. A piece that a stranger does not take is held several times until he is gone."""

    chunk_size = 16 * 1024


def _page_file(path: str) -> tuple[Path, str] | None:
    """A file of the built page and how long a browser may keep it. Every screen of the page is index.html."""
    folder = paths.page_dir().resolve()
    try:
        file = (folder / path).resolve()
    except ValueError:  # a zero byte
        return None
    if not file.is_relative_to(folder):
        return None
    if file.is_file():
        return file, "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
    start = folder / "index.html"
    # The screen of a picture or video is named after its file.
    missing = "." in path.rpartition("/")[2] and not path.startswith("media/")
    return None if missing or not start.is_file() else (start, "no-cache")


type _Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
type _Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]


class _Headers:
    """Puts the rules for the browser on every answer."""

    def __init__(self, app: Any) -> None:
        self._app = app

    async def __call__(self, scope: MutableMapping[str, Any], receive: _Receive, send: _Send) -> None:
        async def with_headers(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                headers = cast("list[tuple[bytes, bytes]]", list(message.get("headers", [])))
                known = {name.lower() for name, _ in headers}
                more = HEADERS if b"cache-control" in known else HEADERS | {"Cache-Control": "no-store"}
                message["headers"] = headers + [(k.lower().encode(), v.encode()) for k, v in more.items()]
            await send(message)

        await self._app(scope, receive, with_headers if scope["type"] == "http" else send)


# ---------------------------------------------------------------- refusals


async def _refused(_: Request, error: Exception) -> Response:
    assert isinstance(error, Refusal)
    code, body = error_body(error)
    return Response(body.model_dump_json(), code, media_type="application/json")


async def _no_such(_: Request, error: Exception) -> Response:
    assert isinstance(error, HTTPException)
    body = error_body(Refused("not_supported", "The robot has no such address."))[1]
    return Response(body.model_dump_json(), error.status_code, media_type="application/json")


async def _wrong_address(_: Request, error: Exception) -> Response:
    assert isinstance(error, RequestValidationError)
    first = error.errors()[0]
    status, body = error_body(Refused("bad_message", f"{first['loc'][-1]}: {first['msg']}"))
    return Response(body.model_dump_json(), status, media_type="application/json")


async def _own_mistake(_: Request, __: Exception) -> Response:
    status, body = error_body(Refused("internal"))  # uvicorn writes the traceback to the log
    return Response(body.model_dump_json(), status, media_type="application/json")


# ---------------------------------------------------------------- OpenAPI


def _openapi(app: FastAPI) -> dict[str, Any]:
    """FastAPI does not see the bodies, because we read them ourselves after the sign-in."""
    made = get_openapi(title=app.title, version=app.version, routes=app.routes, separate_input_output_schemas=False)
    taken = [
        bodies.Login,
        bodies.ComputerName,
        bodies.NewPassword,
        bodies.NewApplicationKey,
        bodies.StopRequest,
        bodies.Calibration,
        bodies.DisplayText,
        bodies.NewVideo,
        bodies.NewRecording,
        bodies.SetReplay,
        bodies.SetBatteryWarning,
        bodies.SetLieDownAfter,
        bodies.SetChime,
        bodies.ChimeText,
        bodies.SetUp,
        bodies.SetupInfo,  # only on the robot's own Wi-Fi, so it has no address here
        bodies.JoinWifi,
        bodies.ForgetWifi,
    ]
    models = [(model, "validation") for model in (*taken, bodies.InstallUpdate)]
    _, more = models_json_schema(cast("Any", models), ref_template="#/components/schemas/{model}")
    made["components"]["schemas"] |= more["$defs"]
    made["components"]["schemas"] = dict(sorted(made["components"]["schemas"].items()))
    return json.loads(json.dumps(made))
