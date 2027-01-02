"""For all tests, also those of the library: they run in simulated time (tests/simulated_time/README.md)."""

import os

import pytest

from session import pytest_configure, pytest_runtest_protocol

__all__ = ["pytest_collection_modifyitems", "pytest_configure", "pytest_runtest_protocol"]


@pytest.hookimpl(trylast=True)  # after -m has chosen
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """PART=2/4 runs the second of four parts. GitHub runs all parts at once, each on a computer of its own."""
    part, parts = map(int, (os.environ.get("PART") or "1/1").split("/"))
    if not 1 <= part <= parts:
        raise pytest.UsageError(f"PART={part}/{parts}: there is no such part")
    config.hook.pytest_deselected(items=[item for n, item in enumerate(items) if n % parts != part - 1])
    items[:] = items[part - 1 :: parts]
