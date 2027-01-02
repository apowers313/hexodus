"""The open WebSockets: how many each kind of client may have, and ending them when a key or password changes."""

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any, Literal, NamedTuple

from hexodus.wire.messages.common import Party, Speaker
from hexodus_robot.web.refused import Refused

Place = Literal["live", "sensors"]
# The guard has 16 places on web.sock (section 11.4), and one is taken by the shared connection. Programs and the
# assistant get so few of the others that 9 stay for pages (section 12.3).
MOST: dict[tuple[Speaker, Place], int] = {
    ("page", "live"): 9,
    ("program", "live"): 4,
    ("program", "sensors"): 4,
    ("assistant", "live"): 2,
    ("assistant", "sensors"): 1,
}


class Who(NamedTuple):
    """A client whose cookie or key has been checked."""

    kind: Speaker
    name: str
    browser: str = ""  # page only: the hash of its cookie
    key: str = ""  # program only: the hash of its key

    @property
    def party(self) -> Party:
        return Party(kind=self.kind, name=self.name)


async def first(*work: Coroutine[Any, Any, None]) -> None:
    """Runs all until one ends or fails; then ends the others. Raises what that one raised."""
    tasks = [asyncio.ensure_future(w) for w in work]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    for task in done:
        task.result()


class _Open(NamedTuple):
    who: Who
    place: Place
    end: asyncio.Future[None]


class Connections:
    def __init__(self) -> None:
        self._open: list[_Open] = []

    async def run(self, who: Who, place: Place, work: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """Raises Refused when there is no room, and when `end` ends this connection."""
        most = MOST.get((who.kind, place))
        if most is not None and sum(o.who.kind == who.kind and o.place == place for o in self._open) >= most:
            whose = {"page": "The robot's website is already open", "program": "Your programs are already connected"}
            said = whose.get(who.kind, "This key is already in use")
            raise Refused("busy", f"{said} {most} times. Close one of them first.")
        mine = _Open(who, place, asyncio.get_running_loop().create_future())
        self._open.append(mine)

        async def ended() -> None:
            await mine.end

        try:
            await first(work(), ended())
        finally:
            self._open.remove(mine)

    def end(self, which: Callable[[Who], bool], why: Refused) -> None:
        for one in self._open:
            if which(one.who) and not one.end.done():
                one.end.set_exception(why)

    def browsers(self) -> set[str]:
        """Those with an open page: their sign-in does not run out."""
        return {one.who.browser for one in self._open if one.who.browser}

    def keys(self) -> set[str]:
        """Those that a program uses now."""
        return {one.who.key for one in self._open if one.who.key}
