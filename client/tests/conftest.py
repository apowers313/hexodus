from collections.abc import Iterator

import pytest

from fake_robot import KEY, FakeRobot


@pytest.fixture
def fake() -> Iterator[FakeRobot]:
    yield FakeRobot()


@pytest.fixture
def served(fake: FakeRobot, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeRobot]:
    """A running fake; Robot() without arguments finds it."""
    with fake.serve() as address:
        monkeypatch.setenv("ROSPIDER_ADDRESS", address)
        monkeypatch.setenv("ROSPIDER_KEY", KEY)
        yield fake
