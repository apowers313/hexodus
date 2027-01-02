"""How far the robot really comes, on tiles and on a carpet: what the walking program adds to the gait, with weight."""

import dataclasses

import pytest
from tests.robots.floor import DT, ROBOT, Floor, Place, went

from hexodus_robot.motion import MotionSettings, legged

OWN = MotionSettings(0.15)
Velocity = tuple[float, float, float]


def share(velocity: Velocity, seconds: float, carpet: bool) -> tuple[float, Place]:
    """The part of its way that the gait alone comes, and where it is then."""
    floor = Floor(legged.Body(ROBOT, OWN), carpet)
    before, wish = floor.place(), dataclasses.replace(floor.still(), velocity=velocity)
    for _ in range(round(seconds / DT)):
        floor.go(wish)
    for _ in range(40):
        floor.go(floor.still())
    place = went(before, floor.place())
    main = max(range(3), key=lambda i: abs(velocity[i]))
    still = [plan.velocity_estimate[main] == 0 for plan in floor.plans[:-40]]
    assert not any(still), "it broke off its steps on the way"
    return place[main] / (sum(plan.velocity_estimate[main] for plan in floor.plans) * DT), place


def test_the_carpet_holds_the_robot_back_as_in_the_recordings() -> None:
    assert share((0.05, 0.0, 0.0), 10, carpet=False)[0] > 0.9
    ahead, place = share((0.05, 0.0, 0.0), 10, carpet=True)
    assert ahead == pytest.approx(0.74, abs=0.03)
    assert place.turn == pytest.approx(0.11, abs=0.03)  # to the left
    assert share((0.0, 0.0, 0.25), 6, carpet=True)[0] == pytest.approx(0.77, abs=0.05)


@pytest.mark.parametrize("velocity", [(0.0, 0.04, 0.0), (0.0, -0.04, 0.0), (0.0, 0.03, 0.0), (0.0, 0.06, 0.0)])
def test_aside_it_lifts_its_feet_out_of_the_carpet_as_ahead(velocity: Velocity) -> None:
    """With the lift of 12 mm that the gait once had here it came 52 % of the way; on the real carpet 44 to 52 %."""
    assert share(velocity, 10, carpet=True)[0] > 0.68
