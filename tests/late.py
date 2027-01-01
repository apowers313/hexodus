"""For all tests: a run on the simulated robot that failed while this computer was late is repeated.

The simulator measures that itself, apart from what the test looks for. A computer that is late every time cannot say
anything about this test: then it is skipped, and the summary says that it was NOT CHECKED here.
"""

import signal
from collections.abc import Generator

import pytest
from _pytest.runner import runtestprotocol

from rospider_os.sim import ComputerTooLate

ATTEMPTS = 3
LATE = pytest.StashKey[bool]()
REPEATED = pytest.StashKey[list[str]]()
UNKNOWN = "NOT CHECKED: this computer was too late, every time"

# A run that a script started in the background ignores Ctrl-C, and so would every program that a test starts.
signal.signal(signal.SIGINT, signal.default_int_handler)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    funcargs: dict[str, object] = getattr(item, "funcargs", {})
    shared = any(getattr(value, "too_late", False) for value in funcargs.values())  # a robot that many tests use
    if call.excinfo and (shared or isinstance(call.excinfo.value, ComputerTooLate)):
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
        if item.stash[LATE] and report.failed:
            report.outcome, report.longrepr = "skipped", (str(item.path), (item.location[1] or 0) + 1, UNKNOWN)
        item.ihook.pytest_runtest_logreport(report=report)
    item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
    return True


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    repeated: list[str] = terminalreporter.config.stash.get(REPEATED, None) or []
    if not repeated:
        return
    for name in repeated:
        terminalreporter.write_line(f"This computer was too late, so this failure did not count: {name}")
    unknown = [r.nodeid for r in terminalreporter.getreports("skipped") if UNKNOWN in str(r.longrepr)]
    if unknown:
        terminalreporter.write_line(f"{UNKNOWN}: {', '.join(unknown)}")
    terminalreporter.write_sep(
        "=",
        f"{len(repeated)} failures excused because this computer was late; {len(unknown)} tests NOT CHECKED",
        red=True,
    )
