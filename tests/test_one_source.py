"""What several programs say or keep to stands once (docs/decisions/0029-one-library-in-the-middle.md)."""

import ast
import json
import re
from pathlib import Path

import pytest

from hexodus import codes
from hexodus.wire.messages import guard
from hexodus.wire.messages.common import Kind
from rospider_os.messages.http import LEAST_FREE
from rospider_os.paths import TREE

OWN_WORDS = {  # tables beside the one in codes.py, and why
    "src/rospider_os/selfcheck/check.py": "to somebody who stands beside the robot and has just pressed Check servos",
}
CODES = codes.ERRORS.keys() | codes.REASONS.keys() | codes.WARNINGS.keys()
TABLE = TREE / "client/src/hexodus/codes.py"
FILES = [
    p
    for folder in ("client/src", "src", "ros/hexodus_bridge/hexodus_bridge")
    for p in (TREE / folder).rglob("*.py")
    if p != TABLE
]


def _tables(text: str) -> list[int]:
    """Lines where a table of our codes begins: two or more of them, with a sentence for each or as a set."""
    found: list[int] = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Dict):
            pairs = zip(node.keys, node.values, strict=True)
            keys = [k for k, v in pairs if isinstance(v, ast.Constant) and " " in str(v.value)]
        elif isinstance(node, ast.Set):
            keys = node.elts if all(isinstance(e, ast.Constant) and e.value in codes.SEVERE for e in node.elts) else []
        else:
            continue
        if sum(isinstance(key, ast.Constant) and key.value in CODES for key in keys) > 1:
            found.append(node.lineno)
    return found


def test_every_code_has_a_sentence() -> None:
    texts = [error.text for error in codes.ERRORS.values()]
    for table in (codes.REASONS, codes.WARNINGS, codes.BUSY, codes.EVENTS, codes.PLAN_CHECKS):
        texts += table.values()
    assert [text for text in texts if not re.fullmatch(r"[A-Z].*\.", text)] == []
    assert set(codes.SEVERE) <= codes.WARNINGS.keys() and set(codes.RENAMED.values()) <= codes.REASONS.keys()
    assert codes.SPEAKERS.keys() == set(Kind.__args__)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(TREE).as_posix())
def test_no_program_has_sentences_for_codes_of_its_own(path: Path) -> None:
    name = path.relative_to(TREE).as_posix()
    assert name in OWN_WORDS or not _tables(path.read_text(encoding="utf-8")), "use hexodus.codes"


def test_a_table_is_noticed() -> None:
    assert _tables('A = {"busy": "Not now.", "tilted": "It leans."}') == [1]
    assert _tables('A = {"servo_hot", "tilted"}') == [1]
    assert _tables('A = {"busy": 409, "tilted": 409}') == []


def test_the_times_of_the_safety_program() -> None:
    text = (TREE / "guard/core/authority.hpp").read_text(encoding="ascii")
    times = {name: float(value) for name, value in re.findall(r"double k(\w+)Seconds = ([\d.]+);", text)}
    assert f"for {times['Idle'] / 60:g} minutes" in codes.REASONS["idle"]
    assert times["Fresh"] == guard.FRESH_SECONDS and times["Permission"] == guard.PERMISSION_SECONDS


def test_the_page_says_from_when_on_nothing_is_recorded() -> None:
    text = (TREE / "page/src/robot/meters.ts").read_text(encoding="utf-8")
    found = re.search(r"const RECORDS = (\S+);", text)
    assert found and float(found[1]) == LEAST_FREE
    assert f"At least {LEAST_FREE / 1e9:g} GB free" in text


def test_who_is_in_control_is_said_alike() -> None:
    assert json.loads((TREE / "contracts/errors.json").read_text(encoding="ascii"))["speakers"] == codes.SPEAKERS
    assert codes.in_control("program", "walk.py") == "Program walk.py is in control."
    assert codes.in_control("assistant", "Assistant") == "The assistant is in control."
    assert codes.in_control("page", "my laptop") == "my laptop is in control."
