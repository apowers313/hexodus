"""For all tests, also those of the library: they run in simulated time (tests/simulated_time/README.md)."""

from session import pytest_configure, pytest_runtest_protocol

__all__ = ["pytest_configure", "pytest_runtest_protocol"]
