"""Sensor items to topics. A sensor is asked only while somebody listens to one of its topics."""

import asyncio
import contextlib
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from rospider_bridge import convert
from rospider_os.messages import Refusal
from rospider_os.messages.sensors import Form, Lens, Part, SensorRequest
from rospider_os.robotfile.model import Sensor
from rospider_os.transport import SensorReader

LOOK_EVERY = 0.2  # seconds between two looks whether somebody listens
TRY_EVERY = 1.0  # seconds after a sensor refused


class Topic(NamedTuple):
    kind: str
    form: Form
    out: Any  # publisher
    info: Any = None  # publisher of camera_info
    info_from: Any = None  # another publisher of the same picture: while that has listeners, it brings the camera_info


class Stream:
    """One connection to a sensor socket, for topics that shall come from the same item."""

    def __init__(
        self,
        sensor: Sensor,
        socket: Path,
        topics: list[Topic],
        send: Callable[[Any, Any, float, str], None],  # publisher, message, time, frame
        heard: Callable[[float], None],  # the robot's clock now
    ) -> None:
        self.name, self.problem = sensor.name, ""
        self._sensor, self._socket, self._topics = sensor, socket, topics
        self._send, self._heard = send, heard
        self._after: int | None = None
        self._lens: dict[str, Lens] = {}

    def _wanted(self) -> list[Topic]:
        return [topic for topic in self._topics if topic.out.get_subscription_count() > 0]

    async def run(self) -> None:
        while True:
            if not self._wanted():
                await asyncio.sleep(LOOK_EVERY)
                continue
            try:
                reader = await SensorReader.connect(self._socket)
            except OSError:
                self.problem = "The program of this sensor does not run."
                await asyncio.sleep(TRY_EVERY)
                continue
            try:
                await self._read(reader)
            except ConnectionError:
                self.problem = "The program of this sensor has ended."
            except (Refusal, ValueError, KeyError) as error:  # an answer that is none: start afresh
                self.problem = f"The program of this sensor sent something wrong: {error}"
                await asyncio.sleep(TRY_EVERY)
            finally:
                with contextlib.suppress(ConnectionError):
                    await reader.close()

    async def _read(self, reader: SensorReader) -> None:
        """Until nobody listens any more. The lens comes with the first answer of a connection only."""
        while wanted := self._wanted():
            try:
                answer = await reader.ask(SensorRequest(want={t.kind: t.form for t in wanted}, after=self._after))
            except Refusal as refusal:
                if refusal.code == "bad_message":
                    raise
                self.problem = refusal.code
                if refusal.code != "no_data":  # that one has waited already
                    await asyncio.sleep(TRY_EVERY)
                continue
            self._heard(answer.item.now)
            self.problem, self._after = "", answer.item.number
            for topic, part, data in zip(wanted, answer.item.parts, answer.data, strict=True):
                self._publish(topic, part, data, answer.item.taken, answer.item.frame)
                await asyncio.sleep(0)  # a picture is large; let a wish go first

    def _publish(self, topic: Topic, part: Part, data: bytes, taken: float, frame: str) -> None:
        if part.lens:
            self._lens[part.kind] = part.lens
        if part.kind == "scan":
            message, taken = convert.scan(part, data, taken, self._sensor.rate)
        elif part.as_ == "table":
            message = convert.table(part, data)
        elif part.as_ == "jpeg":
            message = convert.compressed(data)
        else:
            message = convert.picture(part, data)
        self._send(topic.out, message, taken, frame)
        if (
            topic.info
            and part.kind in self._lens
            and not (topic.info_from and topic.info_from.get_subscription_count() > 0)
        ):
            self._send(topic.info, convert.camera_info(part, self._lens[part.kind]), taken, frame)
