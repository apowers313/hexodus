"""GET meters: the reading of the computer, and what this program sees go by: sensors, voltage, rounds, lost answers."""

import asyncio
from collections import defaultdict, deque

from hexodus.wire import clock
from hexodus.wire.messages import Refusal
from hexodus.wire.messages.guard import State
from hexodus_robot.messages.http import Meters, SensorMeters
from hexodus_robot.meters import Reader
from hexodus_robot.web.guard import Shared

WINDOW = 5.0  # seconds over which a rate counts
STUCK = 2.0  # seconds without a new item: then the rate is 0 if somebody waits for one
NOBODY = 10.0  # seconds after the last question: nobody reads this sensor
MINUTE = 60.0


class Pace:
    """How often a sensor gives something new. Items have numbers, so those that nobody took count as well."""

    def __init__(self) -> None:
        self._items: deque[tuple[int, float]] = deque()  # number, taken
        self._asked = float("-inf")
        self._waited_for = False
        self._missing, self._reconnects = False, 0

    def asked(self, now: float) -> None:
        self._asked, self._waited_for = now, True

    def left(self) -> None:
        """Who asked has gone without an answer: that says nothing about the sensor."""
        self._waited_for = False

    def missing(self) -> None:
        """Its program said that the sensor is gone, or is gone itself."""
        self._missing = bool(self._items)

    def add(self, number: int, taken: float) -> None:
        if self._items:
            last, when = self._items[-1]
            if number < last or (number == last and taken > when):
                self._items.clear()  # the program of the sensor has started again, and counts from 1
                self._missing = True
        self._reconnects += self._missing
        self._missing = False
        if not self._items or number > self._items[-1][0]:
            self._items.append((number, taken))
        while taken - self._items[0][1] > WINDOW:
            self._items.popleft()
        self._asked, self._waited_for = max(self._asked, taken), False

    def silent_at(self, now: float) -> bool:
        return not self._items or now - self._items[-1][1] > STUCK

    def meters(self, now: float) -> SensorMeters:
        silent = self.silent_at(now)
        if not self._items:
            return SensorMeters(rate=0 if self._waited_for and now - self._asked <= NOBODY else None)
        if now - self._asked > NOBODY or (silent and not self._waited_for):
            return SensorMeters(reconnects=self._reconnects)
        (first, begin), (last, end) = self._items[0], self._items[-1]
        rate = (last - first) / (end - begin) if end > begin else None
        return SensorMeters(rate=0 if silent else rate, age=max(0.0, now - end), reconnects=self._reconnects)


class Seen:
    """Costs a few steps for each state, 30 times a second."""

    def __init__(self) -> None:
        self.sensors: defaultdict[str, Pace] = defaultdict(Pace)
        self._volts: deque[tuple[float, float]] = deque()  # taken, volts
        self._samples = 0

    def state(self, state: State, _: str) -> None:
        if state.battery.voltage is not None and state.battery.taken is not None:
            self.battery(state.battery.voltage, state.battery.taken)
        if state.imu:
            pace, self._samples = self.sensors["imu"], self._samples + len(state.imu)
            if pace.silent_at(state.imu[-1][0]):  # it is always wanted, so a gap is a loss
                pace.missing()
            pace.add(self._samples, state.imu[-1][0])

    def battery(self, volts: float, taken: float) -> None:
        if not self._volts or taken > self._volts[-1][0]:
            self._volts.append((taken, volts))
        while taken - self._volts[0][0] > MINUTE:
            self._volts.popleft()

    def lowest(self, now: float) -> float | None:
        return min((volts for taken, volts in self._volts if now - taken <= MINUTE), default=None)


async def read(reader: Reader, seen: Seen, shared: Shared, sensors: list[str]) -> Meters:
    found = await asyncio.to_thread(reader.read)
    now = clock.now()
    seen.sensors["imu"].asked(now)  # it is always wanted: nothing from it is silence
    more: dict[str, object] = {
        "battery_lowest": seen.lowest(now),
        "sensors": {name: seen.sensors[name].meters(now) for name in ("imu", *sensors)},
    }
    try:
        state = shared.state
    except Refusal:
        return found.model_copy(update=more)
    lost = dict(zip(shared.joints, state.lost or [], strict=False))
    return found.model_copy(update=more | {"counters": state.counters, "lost": lost})
