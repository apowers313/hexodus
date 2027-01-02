"""The message models, their schemas and the shared examples in contracts/."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from hexodus.codes import ERRORS, EVENTS, PLAN_CHECKS, REASONS, WARNINGS, Error
from hexodus.wire.messages import MAX_TO_GUARD, Refusal, message_types, parse
from hexodus_robot.messages import CHANNELS, HTTP, __main__
from hexodus_robot.messages.update import SetupResult
from hexodus_robot.paths import TREE

CONTRACTS = TREE / "contracts"


def _examples() -> list[Any]:
    found: list[Any] = []
    for path in sorted((CONTRACTS / "examples").glob("*.json")):
        content = json.loads(path.read_text(encoding="ascii"))
        for channel in content["channels"]:
            for example in content["examples"]:
                found.append(pytest.param(channel, example, id=f"{channel}: {example['name']}"))
    return found


EXAMPLES = _examples()
BEYOND_SCHEMA = {
    "more bytes than a reader takes",
    "both kinds of after",  # a rule between two fields
    "a part without lines",
    "a time with a line break",
    "version with a line break",  # JSON Schema refuses it; the checker here uses Python's `$`, which does not
}


def _line(example: dict[str, Any]) -> str:
    return example["text"] if "text" in example else json.dumps(example["message"])


@pytest.mark.parametrize(("channel", "example"), EXAMPLES)
def test_example(channel: str, example: dict[str, Any]) -> None:
    line = _line(example)
    if example["error"]:
        with pytest.raises(Refusal) as refused:
            parse(channel, line)
        assert refused.value.code == example["error"]
        assert refused.value.text
        return
    message = parse(channel, line)
    again = parse(channel, message.to_line())
    assert again == message
    assert b"null" not in message.to_line().replace(b",null", b"").replace(b"[null", b"[")


@pytest.mark.parametrize(("channel", "example"), EXAMPLES)
def test_schema_agrees(channel: str, example: dict[str, Any]) -> None:
    """The schemas say the same as the models, but for what JSON Schema cannot say."""
    schema = json.loads((CONTRACTS / "schemas" / f"{channel}.json").read_text(encoding="ascii"))
    if (
        "message" not in example
        or example["name"] in BEYOND_SCHEMA
        or example["name"].startswith("obeyed all the same")
    ):
        return
    checker: Any = Draft202012Validator(schema)
    assert checker.is_valid(example["message"]) == (example["error"] is None)


@pytest.mark.parametrize("channel", ["live.in", "web.sock.in", "ros.sock.in", "watch.sock.in"])
def test_a_stop_is_obeyed_with_what_can_be_read_of_it(channel: str) -> None:
    said = {"reason": "a\nb" + "x" * 300, "id": 7, "why": "newer", "by": {"kind": "king"}}
    stop = parse(channel, json.dumps({"t": "stop"} | said))
    assert (stop.t, stop.id, stop.reason) == ("stop", 7, "a b" + "x" * 197)
    assert not getattr(stop, "by", None)
    with pytest.raises(Refusal, match="bad_message"):
        parse(channel, json.dumps({"t": "stop"} | said), exact=True)


def test_a_wrong_name_is_explained_in_words() -> None:
    for name in ("", "x" * 41, "a\nb"):
        with pytest.raises(Refusal) as refused:
            parse("live.in", json.dumps({"t": "take", "v": 1, "seen": 1, "name": name}))
        assert refused.value.text == "take.name: A name has 1 to 40 printable characters, without line breaks"


def test_every_message_has_an_example() -> None:
    seen: set[tuple[str, str]] = set()
    refused: set[str] = set()
    for param in EXAMPLES:
        channel, example = param.values
        if example["error"]:
            refused.add(channel)
        elif "message" in example:
            seen.add((channel, example["message"].get("t", "")))
    assert {(channel, t) for channel in CHANNELS for t in message_types(channel)} <= seen
    assert refused == set(CHANNELS)


def test_contract_files_are_current(tmp_path: Path) -> None:
    """If this fails: tools/dev python -m hexodus_robot.messages"""
    texts = __main__.schemas()
    folder = CONTRACTS / "schemas"
    assert {p.name for p in folder.glob("*")} == set(texts)
    assert {name: (folder / name).read_text(encoding="ascii") for name in texts} == texts
    assert (CONTRACTS / "errors.json").read_text(encoding="ascii") == __main__.errors_json()
    assert (CONTRACTS / "errors.hpp").read_text(encoding="ascii") == __main__.errors_hpp()


def test_the_longest_plan_of_the_rospider_fits_in_a_line() -> None:
    joints = [-1.2345] * 24
    plan = {
        "t": "plan", "v": 1, "for": 2**53 - 1, "lease": "0" * 32, "q1": joints, "q2": joints,
        "ending": [{"s": 0.1234, "q": joints} for _ in range(5)],
        "velocity_estimate": [-0.1234] * 3, "done": False, "gripped": False,
    }  # fmt: skip
    line = parse("motion.sock.in", json.dumps(plan)).to_line()
    assert len(line) <= MAX_TO_GUARD


def test_codes_are_plain() -> None:
    tables = (ERRORS, REASONS, WARNINGS, EVENTS, PLAN_CHECKS)
    for table in tables:
        for code, entry in table.items():
            text = entry.text if isinstance(entry, Error) else entry
            assert code.replace("_", "").isalnum() and code.islower() and len(code) <= 40
            assert text.endswith(".") and text.isascii()


def test_exact_reading_finds_a_misspelled_field_of_a_writer() -> None:
    line = '{"t":"result","now":1.0,"ok":true,"eror":"busy"}'
    parse("web.sock.out", line)
    with pytest.raises(Refusal, match="eror"):
        parse("web.sock.out", line, exact=True)


def test_http_bodies() -> None:
    body = HTTP["ErrorBody"].model_validate_json(
        '{"error":{"code":"held_by_other","message":"Somebody else.","holder":{"kind":"page","name":"Desktop"}}}'
    )
    assert "reason" not in body.model_dump()["error"]
    with pytest.raises(ValueError, match="at least 15"):
        HTTP["NewPassword"].model_validate_json('{"current":"a","new":"short"}')


def test_setup_result_is_read_as_documented() -> None:
    text = (TREE / "ARCHITECTURE.md").read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if line.startswith('{"format":1,"page":'))
    assert SetupResult.model_validate_json(line).page


def test_every_http_answer_has_a_schema() -> None:
    named = {"State", "UpdateStatus", "UpdateResult", "SessionInfo", "ComputerInfo", "RobotInfo"}
    schema = json.loads((CONTRACTS / "schemas/http.json").read_text(encoding="ascii"))
    assert named <= set(HTTP) and named <= set(schema["$defs"])


def test_every_code_of_the_design_exists() -> None:
    """The table "Why a command is refused" of section 11.4 and the list of 12.3 name known codes only."""
    text = (TREE / "ARCHITECTURE.md").read_text(encoding="utf-8")
    table = text.split("**Why a command is refused**")[1].split("\n\n")[1]
    codes = {re.findall(r"`(\w+)`", row.split("|")[2])[0] for row in table.splitlines()[2:]}
    listed = re.findall(
        r"`(\w+)`", text.split("Error codes are part of the interface:")[1].split(". The full table")[0]
    )
    assert codes and codes <= set(ERRORS)
    assert codes <= set(listed) <= set(ERRORS)
