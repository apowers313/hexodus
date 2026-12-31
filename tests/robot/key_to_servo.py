#!/usr/bin/env python3
"""How long from the press of a key to a new target for the servos? 95 of 100 must take less than 100 ms (Q25).

    python3 tests/robot/key_to_servo.py [--times 40]

It walks, a moment at a time, so the robot belongs ON A STAND with its feet in the air, and somebody at the switch.
Start it on the computer from which the robot is driven, with the project's rospider-client installed and
ROSPIDER_ADDRESS and ROSPIDER_KEY set. It stands up, presses again and again at every moment of a round, and lies down.
The end is the time at which the guard sent the first changed target to the control board.
The exit code is 0 only when the time was kept.
"""

import argparse
import statistics
import sys
import time

from rospider_client import Robot
from rospider_client.robot import Control

MOST = 0.1  # seconds


def ways(robot: Robot, control: Control, times: int) -> list[float]:
    """The robot stands. Seconds from each press to the first new target."""
    found: list[float] = []
    states = robot.states(30)
    for i in range(times):
        time.sleep(0.1 + i % 20 * 0.0137)  # at every moment of a round
        before = robot.state()
        pressed = robot.now()
        control.drive(forward=0.05)
        for state in states:
            if state.round > before.round and any(abs(state.joints.commanded - before.joints.commanded) > 1e-6):
                found.append(state.taken - pressed)
                break
        control.walk(seconds=0)  # to rest
    return found


def main() -> int:
    arguments = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    arguments.add_argument("--times", type=int, default=40)
    given = arguments.parse_args()
    if input('Is the robot on a stand, all feet in the air? Then type "go": ').strip() != "go":
        return 2
    with Robot() as robot, robot.control("key to servo") as control:
        control.arm()
        control.stand()
        found = ways(robot, control, given.times)
        control.lie_down()
    kept = statistics.quantiles(found, n=20)[-1]
    print(f"The middle one took {1000 * statistics.median(found):.0f} ms, 95 of 100 less than {1000 * kept:.0f} ms.")
    print("Good" if kept < MOST else f"TOO SLOW: {1000 * MOST:.0f} ms are promised")
    return 0 if kept < MOST else 1


if __name__ == "__main__":
    sys.exit(main())
