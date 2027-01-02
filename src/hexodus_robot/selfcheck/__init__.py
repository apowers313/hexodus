"""The robot tries each of its servos by itself, as an ordinary client of the guard: limb while lying, legs standing."""

from hexodus_robot.selfcheck.check import Check, Found, takes

__all__ = ["Check", "Found", "takes"]
