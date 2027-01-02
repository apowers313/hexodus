"""The last stops, kept over restarts: why did it stop? (GET stops)"""

import asyncio
import logging
from pathlib import Path

from pydantic import ValidationError

from hexodus.codes import RENAMED
from hexodus.wire.messages.guard import State
from hexodus_robot import files
from hexodus_robot.messages.http import StopEntry, Stops
from hexodus_robot.web.computer import wall_time

KEEP = 50

log = logging.getLogger(__name__)


class StopList:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._saving = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()
        self._stops: list[StopEntry] = []
        self._causes: set[tuple[str, str, str]] = set()  # of the stop that is latched, or was latched last
        self._cleared = -1  # nothing seen yet
        self._seen = -1.0
        try:
            stored = Stops.model_validate_json(path.read_bytes()).stops[:KEEP]
            self._stops = [s.model_copy(update={"reason": RENAMED.get(s.reason, s.reason)}) for s in stored]
        except FileNotFoundError:
            pass
        except (OSError, ValidationError):
            log.warning("%s cannot be read. The list of stops begins anew", path)

    @property
    def newest_first(self) -> Stops:
        return Stops(stops=self._stops)

    def see(self, state: State, boot: str, cleared: int) -> None:
        """The state carries the last stop, also one from before this program started.

        `cleared` grows when a stop is cleared. Until then a Stop that is only repeated is no new entry, or it would
        push the first cause out of the list.
        """
        stop = state.last_stop
        if stop is None:
            return
        if stop.now == self._seen:
            return
        first, self._seen = self._cleared < 0, stop.now
        if cleared != self._cleared:
            self._cleared = cleared
            self._causes.clear()
        cause = stop.by.kind, stop.by.name, stop.reason if stop.by.kind == "guard" else ""
        if cause in self._causes:
            return
        self._causes.add(cause)
        last = self._stops[0] if self._stops else None
        if first and last and (last.boot, last.by, last.reason) == (boot, stop.by, stop.reason):
            return  # listed before this program was restarted
        entry = StopEntry(
            boot=boot, now=stop.now, time=wall_time(stop.now), by=stop.by, reason=stop.reason, part=stop.part
        )
        self._stops = [entry, *self._stops][:KEEP]
        log.warning("Stopped by %s %s: %s %s", stop.by.kind, stop.by.name, stop.reason, stop.part or "")
        task = asyncio.create_task(self._save())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _save(self) -> None:
        async with self._saving:
            text = self.newest_first.model_dump_json(indent=1)
            try:
                await asyncio.to_thread(files.write, self._path, text)
            except OSError as error:
                log.warning("The list of stops cannot be stored: %s", error)
