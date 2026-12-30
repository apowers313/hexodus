"""Pictures, scans and tables: one HTTP answer, or a WebSocket that asks again and again (sections 11.6 and 12.3).

The bytes are passed on without looking at them.
"""

import contextlib
from collections.abc import Mapping
from pathlib import Path

from starlette.websockets import WebSocket, WebSocketDisconnect

from rospider_os import clock
from rospider_os.messages import MAX_TO_GUARD, Refusal, parse
from rospider_os.messages.sensors import Form, SensorError, SensorRequest
from rospider_os.robotfile.model import Sensor
from rospider_os.transport import Answer, LineTooLong, SensorReader
from rospider_os.web.refused import Refused, sentence

USUAL: Mapping[str, Form] = {"color": "jpeg", "gray": "raw", "depth": "raw", "scan": "raw"}
FIRST_WAIT_MS = 5000  # a resting camera needs a moment

MEDIA = {"jpeg": "image/jpeg", "png": "image/png"}


def usual_form(kind: str) -> Form:
    return USUAL.get(kind, "table")


def sensor_error(refusal: Refusal) -> str:
    text = refusal.text or sentence(refusal.code)
    return SensorError(now=clock.now(), error=refusal.code, message=text).model_dump_json()


class Sensors:
    def __init__(self, folder: Path, sensors: list[Sensor]) -> None:
        self._folder = folder
        self._known = {sensor.name: sensor for sensor in sensors}

    def _sensor(self, name: str) -> Sensor:
        """Only names of the robot file: nothing a client sends becomes a file name."""
        if name not in self._known:
            raise Refused("not_supported", "This robot has no sensor of that name.")
        return self._known[name]

    async def _ask(self, reader: SensorReader, request: SensorRequest) -> Answer:
        try:
            return await reader.ask(request)
        except (ConnectionError, LineTooLong):
            raise _not_running() from None

    async def _connect(self, sensor: Sensor) -> SensorReader:
        try:
            return await SensorReader.connect(self._folder / sensor.socket)
        except OSError:
            raise _not_running() from None

    async def one(self, name: str, kind: str, form: Form | None = None) -> Answer:
        """The newest item. Raises Refusal."""
        sensor = self._sensor(name)
        if kind not in sensor.kinds:
            raise Refused("not_supported", "This sensor does not have that kind of data.")
        reader = await self._connect(sensor)
        try:
            request = SensorRequest(want={kind: form or usual_form(kind)}, wait_ms=FIRST_WAIT_MS)
            return await self._ask(reader, request)
        finally:
            await reader.close()

    async def talk(self, socket: WebSocket, name: str) -> None:
        """Until the client closes: a request, its line, its bytes. A refusal leaves the connection open."""
        sensor, reader = self._sensor(name), None
        try:
            while True:
                try:
                    message = await socket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    text = message.get("text")
                    if text is None or len(text) > MAX_TO_GUARD:
                        raise Refused("bad_message", "A request is one short line of text.")
                    request = parse("sensors.in", text)
                    if reader is None:
                        reader = await self._connect(sensor)
                    answer = await self._ask(reader, request)
                except Refusal as refusal:
                    if refusal.code == "sensor_missing" and reader:
                        await reader.close()  # perhaps its program has ended: the next request connects anew
                        reader = None
                    await socket.send_text(sensor_error(refusal))
                    continue
                await socket.send_text(answer.line.decode())
                for data in answer.data:
                    await socket.send_bytes(data)
        except WebSocketDisconnect:
            return
        finally:
            if reader:
                with contextlib.suppress(OSError):
                    await reader.close()


def _not_running() -> Refused:
    return Refused("sensor_missing", "The program of this sensor is not running. It starts again by itself.")
