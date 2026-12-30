"""For all tests: a run on the simulated robot in which this computer was late is repeated and does not count."""

from collections.abc import Generator

import pytest
from _pytest.runner import runtestprotocol

from rospider_os.sim import ComputerTooLate

ATTEMPTS = 3
LATE = pytest.StashKey[bool]()
REPEATED = pytest.StashKey[list[str]]()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    if call.excinfo and isinstance(call.excinfo.value, ComputerTooLate):
        item.stash[LATE] = True
    return (yield)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None) -> bool:
    item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
    reports: list[pytest.TestReport] = []
    for _ in range(ATTEMPTS):
        item.stash[LATE] = False
        reports = runtestprotocol(item, log=False, nextitem=nextitem)
        if not item.stash[LATE]:
            break
        item.config.stash.setdefault(REPEATED, []).append(item.nodeid)
    for report in reports:
        item.ihook.pytest_runtest_logreport(report=report)
    item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
    return True


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    repeated: list[str] = terminalreporter.config.stash.get(REPEATED, None) or []
    for name in repeated:
        terminalreporter.write_line(f"This computer was too late, so this run did not count: {name}")
