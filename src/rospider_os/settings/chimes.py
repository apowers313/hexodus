"""The chimes of the robot: when each is heard, the library to choose from, and how one is written (section 10.4).

Up means beginning, down means ending; major is good, minor needs something, a tritone is trouble.
"""

import re
from collections.abc import Mapping
from typing import NamedTuple

OFF = "off"
GAP = 0.02  # seconds of silence after a note, so that two equal ones are heard as two
SHORTEST, LONGEST_NOTE = 0.03, 0.99  # seconds: the buzzer counts in steps of 30 ms, and a tone lasts at most a second
LOWEST, HIGHEST = 100, 5000  # hertz that the buzzer is given
MOST_NOTES = 24

Notes = list[tuple[float, float, float]]  # when it begins, hertz, seconds


class Situation(NamedTuple):
    title: str
    longest: float  # seconds: the least time before the movement that it announces, or 3
    versions: tuple[str, ...]  # composed for it; the first one is the original


SITUATIONS: Mapping[str, Situation] = {
    "ready": Situation(
        "Ready after startup",
        3,
        ("C6:0.09 E6:0.09 G6:0.09 C7:0.27", "G6:0.09 C7:0.09 E7:0.09 -:0.06 C7:0.09 E7:0.27"),
    ),
    "sleep": Situation(
        "Lying down: no one in control",
        2,
        ("E7:0.12 D7:0.12 C7:0.15 G6:0.21 -:0.03 C6:0.42", "C7:0.12 G6:0.15 E6:0.21 C6:0.42"),
    ),
    "about_to_move": Situation(
        "A program is about to move the robot",
        0.5,
        ("G6:0.09 G6:0.09 C7:0.18", "C7:0.09 -:0.03 C7:0.09 -:0.03 E7:0.18"),
    ),
    "battery_low": Situation(
        "Battery low",
        3,
        ("Eb6:0.15 C6:0.24 -:0.24 Eb6:0.15 C6:0.24", "G6:0.12 Eb6:0.12 C6:0.3 -:0.18 Eb6:0.12 C6:0.3"),
    ),
    "must_lie_down": Situation(
        "Must lie down now",
        2,
        (
            "C7:0.21 G6:0.21 Eb6:0.21 C6:0.42",
            "C7:0.09 C7:0.09 C7:0.09 -:0.09 G6:0.15 Eb6:0.15 C6:0.33",
            "C7:0.12 B6:0.12 Bb6:0.12 A6:0.15 Ab6:0.18 G6:0.36",
            "E7:0.12 C7:0.12 E7:0.12 C7:0.12 -:0.06 G6:0.15 C6:0.33",
            "C7:0.12 A6:0.12 F#6:0.12 Eb6:0.12 C6:0.36",
        ),
    ),
    "something_wrong": Situation(
        "Stopped by a fault",
        3,
        (
            "F6:0.09 B6:0.09 F6:0.09 B6:0.09 F6:0.09 B6:0.18",
            "B6:0.09 F6:0.09 -:0.06 B6:0.09 F6:0.09 -:0.06 B6:0.09 F6:0.18",
        ),
    ),
}
LONGEST = max(situation.longest for situation in SITUATIONS.values())

_WORD = re.compile(r"(?:([A-G])([b#]?)([0-9])|-):([0-9]{0,2}(?:\.[0-9]{1,3})?)")
_STEPS = {"C": -9, "D": -7, "E": -5, "F": -4, "G": -2, "A": 0, "B": 2}  # half tones from A


class WrongChime(ValueError):
    """Says in plain words what is wrong."""


def parse(text: str, longest: float = LONGEST) -> Notes:
    """The notes of "C7:0.21 -:0.03 C6:0.42"; none for "off". Raises WrongChime."""
    if text.strip() == OFF:
        return []
    words = text.split()
    if len(words) > MOST_NOTES:
        raise WrongChime(f"has {len(words)} notes and rests, and {MOST_NOTES} are the most")
    notes: Notes = []
    at = 0.0
    for word in words:
        found = _WORD.fullmatch(word)
        if found is None or found[4] == "":
            example = "Write C6:0.2 for a note of 0.2 seconds and -:0.2 for a rest"
            raise WrongChime(f'has "{word[:20]}", which is neither. {example}')
        letter, sign, octave, seconds = found[1], found[2], found[3], float(found[4])
        if not SHORTEST <= seconds <= LONGEST_NOTE:
            raise WrongChime(f'has "{word}", and a note or rest lasts {SHORTEST} to {LONGEST_NOTE} seconds')
        if letter is None:
            at += seconds
            continue
        steps = _STEPS[letter] + {"b": -1, "": 0, "#": 1}[sign] + 12 * (int(octave) - 4)
        hertz = round(440 * 2 ** (steps / 12))
        if not LOWEST <= hertz <= HIGHEST:
            raise WrongChime(f'has "{word}", and the buzzer plays G#2 to D#8')
        notes.append((round(at, 3), hertz, seconds))
        at += seconds + GAP
    if not notes:
        raise WrongChime(f'has no note. Write "{OFF}" for silence')
    if seconds_of(notes) > longest:
        raise WrongChime(f"lasts {seconds_of(notes):.2f} seconds, and {longest:g} are the most here")
    return notes


def originals() -> dict[str, Notes]:
    return {name: parse(situation.versions[0]) for name, situation in SITUATIONS.items()}


def seconds_of(notes: Notes) -> float:
    return round(notes[-1][0] + notes[-1][2], 3) if notes else 0.0
