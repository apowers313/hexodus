"""How a chime is written, and what the robot offers."""

import pytest

from hexodus_robot.settings.chimes import SITUATIONS, WrongChime, parse, seconds_of


def test_the_notes_of_a_chime() -> None:
    assert parse("C7:0.21 G6:.21 -:0.03 Eb6:0.2") == [(0.0, 2093, 0.21), (0.23, 1568, 0.21), (0.49, 1245, 0.2)]
    assert parse("A4:0.5 F#6:0.03 Gb6:0.03 Cb7:0.03") == [
        (0.0, 440, 0.5), (0.52, 1480, 0.03), (0.57, 1480, 0.03), (0.62, 1976, 0.03),
    ]  # fmt: skip
    assert parse(" off ") == []


def test_every_version_fits_its_situation() -> None:
    for name, situation in SITUATIONS.items():
        assert situation.versions, name
        for text in situation.versions:
            assert 0 < seconds_of(parse(text, situation.longest)) <= situation.longest


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("", "no note"),
        ("-:0.5", "no note"),
        ("C6", '"C6", which is neither'),
        ("C6:", "neither"),
        ("H6:0.2", "neither"),
        ("c6:0.2", "neither"),
        ("C6:-0.2", "neither"),
        ("C6:nan", "neither"),
        ("C6:0.2,E6:0.2", "neither"),
        ("C\u0666:0.2", "neither"),
        ("C6:0.02", "0.03 to 0.99"),
        ("C6:1", "0.03 to 0.99"),
        ("-:0", "0.03 to 0.99"),
        ("G2:0.2", "G#2 to D#8"),
        ("E8:0.2", "G#2 to D#8"),
        ("C6:0.03 " * 25, "25 notes and rests"),
        ("C6:0.99 C6:0.99 C6:0.99", "lasts 3.01 seconds, and 3"),
    ],
)
def test_what_is_wrong_is_said(text: str, said: str) -> None:
    with pytest.raises(WrongChime, match=said):
        parse(text)


def test_the_time_before_the_movement_is_the_limit() -> None:
    parse("C6:0.24 C6:0.24", 0.5)
    with pytest.raises(WrongChime, match=r"lasts 0\.51 seconds, and 0\.5"):
        parse("C6:0.24 C6:0.25", 0.5)
