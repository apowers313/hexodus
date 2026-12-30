"""The last stops, kept over restarts: why did it stop? (GET stops)"""

import asyncio
import logging
from pathlib import Path

from pydantic import ValidationError

from rospider_os.messages.guard import State
from rospider_os.messages.http import StopEntry, Stops
from rospider_os.web import files
from rospider_os.web.computer import wall_time

KEEP = 50

log = logging.getLogger(__name__)


class StopList:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._saving = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()
        self._stops: list[StopEntry] = []
        try:
            self._stops = Stops.model_validate_json(path.read_bytes()).stops[:KEEP]
        except FileNotFoundError:
            pass
        except (OSError, ValidationError):
            log.warning("%s cannot be read. The list of stops begins anew", path)

    @property
    def newest_first(self) -> Stops:
        return Stops(stops=self._stops)

    def see(self, state: State, boot: str) -> None:
        """The state carries the last stop, also one from before this program started."""
        stop = state.last_stop
        if stop is None:
            return
        last = self._stops[0] if self._stops else None
        if last and (last.boot, last.now, last.by, last.reason) == (boot, stop.now, stop.by, stop.reason):
            return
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
