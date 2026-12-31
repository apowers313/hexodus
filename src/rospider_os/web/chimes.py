"""The part "Sounds" of the page: what the robot's buzzer plays when, and trying it."""

from rospider_os import settings
from rospider_os.messages import http as bodies
from rospider_os.settings import FileRefused, Joined
from rospider_os.settings.chimes import LONGEST, SITUATIONS, WrongChime, parse, seconds_of
from rospider_os.web.guard import Shared
from rospider_os.web.refused import Refused


def _longest(situation: str | None) -> float:
    if situation is None:
        return LONGEST
    if situation not in SITUATIONS:
        raise Refused("bad_message", "situation: the robot knows no such one")
    return SITUATIONS[situation].longest


def read(asked: bodies.ChimeText) -> bodies.Chime:
    longest = _longest(asked.situation)
    try:
        notes = parse(asked.chime, longest)
    except WrongChime as wrong:
        return bodies.Chime(chime=asked.chime, notes=[], seconds=0, problem=_sentence(wrong))
    return bodies.Chime(chime=asked.chime, notes=notes, seconds=seconds_of(notes))


def _sentence(wrong: WrongChime) -> str:
    return f"This {wrong}."


def report(joined: Joined) -> bodies.Chimes:
    following, now = settings.next_chimes(joined), joined.owner.chimes.model_dump()
    wrong = {mistake.path: str(mistake) for mistake in settings.ignored(joined)}
    rows = [
        bodies.ChimeRow(
            name=name,
            title=situation.title,
            longest=situation.longest,
            now=now[name],
            next=read(bodies.ChimeText(chime=following[name])),
            original=situation.versions[0],
            problem=wrong.get(f"chimes.{name}"),
        )
        for name, situation in SITUATIONS.items()
    ]
    library = [
        bodies.LibraryChime(title=f"{situation.title}, {number}", chime=read(bodies.ChimeText(chime=text)))
        for situation in SITUATIONS.values()
        for number, text in enumerate(situation.versions, 1)
    ]
    return bodies.Chimes(sounds=joined.owner.sounds, situations=rows, library=library)


def store(asked: bodies.SetChime) -> None:
    _longest(asked.situation)
    try:
        settings.store_chime(asked.situation, asked.chime)
    except WrongChime as wrong:
        raise Refused("bad_message", _sentence(wrong)) from None
    except FileRefused as refused:
        text = f"The chime was not stored. First correct the settings file: {refused.mistakes[0]}"
        raise Refused("settings_refused", text) from None
    except OSError:
        raise Refused("no_space", "The robot could not store that. Its card may be full or damaged.") from None


async def play(asked: bodies.ChimeText, joined: Joined, shared: Shared) -> None:
    if not joined.owner.sounds:
        raise Refused("not_supported", "The robot's settings file silences it: sounds = false.")
    found = read(asked)
    if found.problem or not found.notes:
        raise Refused("bad_message", found.problem or "There is nothing to hear.")
    try:
        await shared.try_chime(parse(asked.chime))
    except Refused as refused:
        if refused.code == "busy":
            raise Refused("busy", "The robot is playing a chime of its own. Try again in a moment.") from None
        raise
