"""Pictures, scans and tables: one HTTP answer, or a WebSocket that asks again and again (sections 11.6 and 12.3).

The bytes are passed on without looking at them.
"""

import asyncio
import contextlib
from collections.abc import Mapping

from starlette.websockets import WebSocket, WebSocketDisconnect

from hexodus.wire import clock
from hexodus.wire.messages import MAX_TO_GUARD, Refusal, parse
from hexodus.wire.messages.sensors import Form, SensorError, SensorRequest
from hexodus.wire.sensors import Answer, SensorReader
from hexodus_robot import paths
from hexodus_robot.robotfile.model import Sensor
from hexodus_robot.web.connections import first
from hexodus_robot.web.meters import Seen
from hexodus_robot.web.refused import Refused, sentence

USUAL: Mapping[str, Form] = {"color": "jpeg", "gray": "raw", "depth": "raw", "scan": "raw"}
MOST_WAITING = 20  # requests on one connection that have no answer yet
FIRST_WAIT_MS = 5000  # a resting camera needs a moment

MEDIA = {"jpeg": "image/jpeg", "png": "image/png"}


def usual_form(kind: str) -> Form:
    return USUAL.get(kind, "table")


def sensor_error(refusal: Refusal) -> str:
    text = refusal.text or sentence(refusal.code)
    return SensorError(now=clock.now(), error=refusal.code, message=text).model_dump_json()


class Sensors:
    def __init__(self, sensors: list[Sensor], seen: Seen) -> None:
        self._known, self._seen = {sensor.name: sensor for sensor in sensors}, seen

    def _sensor(self, name: str) -> Sensor:
        """Only names of the robot file: nothing a client sends becomes a file name."""
        if name not in self._known:
            raise Refused("not_supported", "This robot has no sensor of that name.")
        return self._known[name]

    async def _ask(self, name: str, reader: SensorReader, request: SensorRequest) -> Answer:
        pace = self._seen.sensors[name]
        pace.asked(clock.now())
        try:
            answer = await reader.ask(request)
        except ConnectionError:
            pace.missing()
            raise _not_running() from None
        except Refusal as refusal:
            if refusal.code == "sensor_missing":
                pace.missing()
            raise
        except asyncio.CancelledError:
            pace.left()
            raise
        pace.add(answer.item.number, answer.item.taken)
        return answer

    async def _connect(self, sensor: Sensor) -> SensorReader:
        self._seen.sensors[sensor.name].asked(clock.now())
        try:
            return await SensorReader.connect(paths.sensor_socket(sensor.socket))
        except OSError:
            self._seen.sensors[sensor.name].missing()
            raise _not_running() from None

    async def one(self, name: str, kind: str, form: Form | None = None) -> Answer:
        """The newest item. Raises Refusal."""
        sensor = self._sensor(name)
        if kind not in sensor.kinds:
            raise Refused("not_supported", "This sensor does not have that kind of data.")
        reader = await self._connect(sensor)
        try:
            request = SensorRequest(want={kind: form or usual_form(kind)}, wait_ms=FIRST_WAIT_MS)
            return await self._ask(name, reader, request)
        finally:
            await reader.close()

    async def talk(self, socket: WebSocket, name: str) -> None:
        """Until the client closes: a request, its line, its bytes. A refusal leaves the connection open."""
        sensor = self._sensor(name)
        waiting: asyncio.Queue[str | None] = asyncio.Queue(MOST_WAITING)
        # Read beside the answers: who closes while a request waits for a picture gives back the place at once.
        with contextlib.suppress(WebSocketDisconnect):
            await first(_requests(socket, waiting), self._answers(socket, sensor, waiting))

    async def _answers(self, socket: WebSocket, sensor: Sensor, waiting: asyncio.Queue[str | None]) -> None:
        reader = None
        try:
            while True:
                text = await waiting.get()
                try:
                    if text is None or len(text) > MAX_TO_GUARD:
                        raise Refused("bad_message", "A request is one short line of text.")
                    request = parse("sensors.in", text)
                    if reader is None:
                        reader = await self._connect(sensor)
                    answer = await self._ask(sensor.name, reader, request)
                except Refusal as refusal:
                    if refusal.code == "sensor_missing" and reader:
                        await reader.close()  # perhaps its program has ended: the next request connects anew
                        reader = None
                    await socket.send_text(sensor_error(refusal))
                    continue
                await socket.send_text(answer.line.decode())
                for data in answer.data:
                    await socket.send_bytes(data)
        finally:
            if reader:
                with contextlib.suppress(OSError):
                    await reader.close()


async def _requests(socket: WebSocket, waiting: asyncio.Queue[str | None]) -> None:
    while (message := await socket.receive())["type"] != "websocket.disconnect":
        try:
            waiting.put_nowait(message.get("text"))
        except asyncio.QueueFull:
            raise Refused("busy", "Too many requests are waiting. Send the next one after the answer.") from None


def _not_running() -> Refused:
    return Refused(
        "sensor_missing", "This sensor's program is not responding. If it has ended, it restarts automatically."
    )
