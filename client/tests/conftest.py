from collections.abc import Iterator

import pytest

from hexodus import Robot
from script import KEY, Script
from simulated import SimulatedRobot, built


@pytest.fixture(scope="module")  # not longer: its time would go on beside all that comes later, and cost as much
def _simulated() -> Iterator[SimulatedRobot]:
    if not built():
        pytest.skip("the guard is not built: tools/check cpp")
    with SimulatedRobot() as robot:
        yield robot


@pytest.fixture
def real(_simulated: SimulatedRobot, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimulatedRobot]:
    """A running robot; Robot() without arguments finds it. Nobody is in control. It may stand or lie."""
    _simulated.leave()
    for name in ("HEXODUS_ADDRESS", "HEXODUS_KEY"):
        monkeypatch.setenv(name, _simulated.sim.env[name])
    yield _simulated


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Iterator[Script]:
    """Robot() without arguments finds this one instead."""
    script = Script()
    with script.serve() as address:
        monkeypatch.setenv("HEXODUS_ADDRESS", address)
        monkeypatch.setenv("HEXODUS_KEY", KEY)
        yield script


@pytest.fixture
def scripted(script: Script) -> Iterator[Robot]:
    with Robot() as robot:
        yield robot
