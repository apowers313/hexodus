"""The guard keeps its deadlines to the moment: in simulated time no computer is late, so nothing is forgiven here.

Whether the robot's own computer keeps them is measured on the robot: tests/board/check.py.
"""

import contextlib
import time

import pytest
from tests.guard.test_program import GUARD, WALK, Page, simulated

from hexodus.wire import clock

pytestmark = pytest.mark.skipif(GUARD is None, reason="the guard is not built: tools/check cpp")

ROUND = 1 / 30
WISH = 0.45  # seconds that a wish counts after it came
SILENT = 0.25  # seconds without a word of the board
WORD = 1 / 114  # seconds between two of them
MOMENT = 0.002  # seconds: a message on its way through the programs, and the time of its wire


def test_a_walk_ends_when_its_last_wish_does() -> None:
    with simulated() as robot, contextlib.closing(Page(robot)) as page:
        page.stand_up()
        for i in range(4):  # at several moments of a round
            page.until(lambda: page.state["status"] == "moving", **WALK)
            time.sleep(0.011 * i)
            page.hear()
            page.tell("wish", **WALK)
            last, lease, page.lease = clock.now(), page.lease, ""  # and it says nothing more
            page.until(lambda: page.state["status"] != "moving")
            assert WISH - MOMENT < page.state["now"] - last < WISH + MOMENT
            page.lease = lease
            page.until(lambda: page.state["status"] == "watching")
            assert page.ask("arm")["ok"]


def test_a_silent_board_is_known_in_the_next_round() -> None:
    for i in range(4):
        with simulated() as robot, contextlib.closing(Page(robot)) as page:
            page.until(lambda: page.state.get("status", "not_known") != "not_known")
            time.sleep(0.5 + 0.009 * i)
            robot.hardware.fault("board-silent")
            begun = clock.now()
            page.until(lambda: page.state["status"] == "not_known")
            assert SILENT - WORD - MOMENT < page.state["now"] - begun < SILENT + ROUND + MOMENT
