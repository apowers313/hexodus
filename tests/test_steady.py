"""No test may fail because the computer is slow (CONTRIBUTING.md, "Tests do not measure the computer")."""

import ast

import pytest

from rospider_os.paths import TREE

CLOCKS = {"monotonic", "perf_counter", "process_time", "thread_time", "time", "now"}


def _passed(node: ast.expr) -> bool:
    """A time that went by: a difference with a clock that is read right here."""
    return (
        isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Sub)
        and any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in CLOCKS
            for n in ast.walk(node)
        )
    )


def _number(node: ast.expr) -> bool:
    return all(isinstance(n, ast.Constant | ast.BinOp | ast.operator) for n in ast.walk(node))


def limits(text: str) -> list[int]:
    """The lines that assert that less than a number of seconds went by."""
    found: list[int] = []
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.Assert):
            continue
        for one in ast.walk(node.test):
            if isinstance(one, ast.Compare):
                sides = [one.left, *one.comparators]
                for left, how, right in zip(sides, one.ops, sides[1:], strict=False):
                    small, large = (left, right) if isinstance(how, ast.Lt | ast.LtE) else (right, left)
                    if not isinstance(how, ast.Eq | ast.NotEq) and _passed(small) and _number(large):
                        found.append(node.lineno)
    return found


@pytest.mark.parametrize(
    ("line", "wrong"),
    [
        ("assert time.monotonic() - begun < 1.5", True),
        ("assert 0.5 < clock.now() - begun < 1.5", True),
        ("assert 2 * 3 > time.time() - begun", True),
        ("assert time.monotonic() - begun > 0.5", False),
        ("assert way < 0.1 * (time.monotonic() - begun)", False),
        ("assert time.monotonic() < end", False),
    ],
)
def test_the_search(line: str, wrong: bool) -> None:
    assert bool(limits(line)) == wrong


def test_no_test_sets_a_limit_on_time_that_went_by() -> None:
    files = [f for folder in ("tests", "client/tests", "ros") for f in (TREE / folder).rglob("*.py")]
    found = [f"{file.relative_to(TREE)}:{n}" for file in files for n in limits(file.read_text(encoding="utf-8"))]
    assert len(files) > 50
    assert not found, 'see CONTRIBUTING.md, "Tests do not measure the computer"'
