"""The package against its published interface file, the table of codes, and the examples of messages."""

import ast
import dataclasses
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, get_args

import numpy as np
import pytest

import hexodus
from hexodus import (
    ConnectionLost,
    ControlEnd,
    ControlLost,
    Frame,
    HeldByOther,
    NotArmed,
    NotSignedIn,
    OutOfLimits,
    Party,
    Refused,
    RobotError,
    Stopped,
    Warn,
    aio,
    model,
)
from hexodus.errors import CLASSES, from_answer
from hexodus.wire.messages import guard

TREE = Path(__file__).parents[2]
SOURCE = TREE / "client/src/hexodus"
Function = ast.FunctionDef | ast.AsyncFunctionDef


def _classes(file: str) -> list[ast.ClassDef]:
    published = ast.parse((TREE / "docs/interfaces/hexodus" / file).read_text(encoding="utf-8"))
    return [node for node in published.body if isinstance(node, ast.ClassDef)]


CLASSES_IN_FILE, AWAITED = _classes("__init__.pyi"), _classes("aio.pyi")
CODES: dict[str, dict[str, Any]] = json.loads((TREE / "contracts/errors.json").read_text(encoding="utf-8"))


def _plain(text: str) -> str:
    """Names without their modules, and Kind written out alike."""
    return re.sub(r"\b(np|typing|types|collections\.abc|model|errors)\.", "", text).replace("'", "").replace('"', "")


def _signature(function: Function) -> str:
    returns = ast.unparse(function.returns) if function.returns else ""
    return _plain(f"{type(function).__name__} ({ast.unparse(function.args)}) -> {returns}")


def _fields(node: ast.ClassDef) -> dict[str, str]:
    """Fields and properties with their types."""
    found: dict[str, str] = {}
    for part in node.body:
        if isinstance(part, ast.AnnAssign):
            found[ast.unparse(part.target)] = _plain(ast.unparse(part.annotation))
        elif isinstance(part, ast.FunctionDef) and part.decorator_list and part.returns:
            found[part.name] = _plain(ast.unparse(part.returns))
    return found


def _source_class(real: type) -> ast.ClassDef:
    file = SOURCE / f"{real.__module__.removeprefix('hexodus.')}.py"
    nodes = ast.parse(file.read_text(encoding="utf-8")).body
    return next(node for node in nodes if isinstance(node, ast.ClassDef) and node.name == real.__name__)


@pytest.mark.parametrize("wanted", CLASSES_IN_FILE, ids=lambda node: node.name)
def test_class_is_as_published(wanted: ast.ClassDef) -> None:
    real: type = getattr(hexodus, wanted.name)
    source = _source_class(real)
    bases = [ast.unparse(base) for base in wanted.bases]
    assert [b.__name__ for b in real.__mro__[1:2]] == [b if b != "NamedTuple" else "tuple" for b in bases or ["object"]]
    fields, has = _fields(wanted), _fields(source)
    assert {name: has.get(name) for name in fields} == fields
    if dataclasses.is_dataclass(real):
        assert [f.name for f in dataclasses.fields(real)] == list(fields)
        assert "frozen=True" in ast.unparse(source.decorator_list[0])
    _has_the_methods(source, wanted)


def _has_the_methods(source: ast.ClassDef, wanted: ast.ClassDef) -> None:
    functions = {n.name: n for n in source.body if isinstance(n, Function)}
    for method in (n for n in wanted.body if isinstance(n, Function)):
        assert _signature(functions[method.name]) == _signature(method), method.name


@pytest.mark.parametrize("wanted", AWAITED, ids=lambda node: node.name)
def test_class_to_await_is_as_published(wanted: ast.ClassDef) -> None:
    source = _source_class(getattr(aio, wanted.name))
    fields, has = _fields(wanted), _fields(source)
    assert {name: has.get(name) for name in fields} == fields
    _has_the_methods(source, wanted)


def test_nothing_more_and_nothing_less_is_public() -> None:
    published = {node.name for node in CLASSES_IN_FILE} | {"Floats", "Kind"}
    assert set(hexodus.__all__) == published
    assert all(hasattr(hexodus, name) for name in published)
    assert set(aio.__all__) == {node.name for node in AWAITED}


# ------------------------------------------------------------------ codes


def test_every_code_with_a_class_of_its_own_is_in_the_table() -> None:
    assert set(CLASSES) <= set(CODES["errors"])


@pytest.mark.parametrize("code", [*CODES["errors"], "a_code_of_a_later_release"])
def test_every_code_becomes_an_error(code: str) -> None:
    for answer in ({"error": code}, {"code": code, "message": "No."}):
        error = from_answer(answer)
        assert error.code == code
        assert type(error) is CLASSES.get(code, Refused)
    assert issubclass(Stopped, ControlLost)
    assert issubclass(NotArmed, Refused)
    assert not issubclass(HeldByOther, Refused)
    assert all(issubclass(c, RobotError) for c in (ConnectionLost, NotSignedIn))


def test_reasons_named_in_the_interface_are_in_the_table() -> None:
    text = (TREE / "docs/interfaces/hexodus/__init__.pyi").read_text(encoding="utf-8")
    named = re.search(r"class ControlLost\(RobotError\): +# (.*)", text)
    assert named
    assert {r.strip() for r in named[1].split(",")} <= set(CODES["reasons"])


@pytest.mark.parametrize(
    ("part", "kind"),
    [("status", guard.Status), ("force", guard.Force), ("posture", guard.Posture), ("supply", guard.Supply)],
)
def test_the_words_of_a_state_are_those_of_the_robot(part: str, kind: Any) -> None:
    assert model.WORDS[part] == set(get_args(kind))


# ------------------------------------------------------------------ examples of messages


def _examples(file: str) -> Iterator[Any]:
    for one in json.loads((TREE / f"contracts/examples/{file}.json").read_text(encoding="utf-8"))["examples"]:
        if one["error"] is None and "message" in one:
            yield pytest.param(one["message"], id=one["name"])


@pytest.mark.parametrize("message", [*_examples("live.out"), *_examples("guard.out")])
def test_every_valid_message_is_understood(message: dict[str, Any]) -> None:
    later = {**message, "field_of_a_later_release": 1}
    if message["t"] == "state":
        state = model.state(later)
        assert state.taken == message["now"]
        assert len(state.joints.measured) == len(message["measured"])
        assert state.imu.gyro.shape == (len(message["imu"]), 3)
    elif message["t"] == "event":
        assert model.event(later).what == message["what"]
    elif message["t"] == "result" and not message["ok"]:
        error = from_answer(later)
        assert error.code == message["error"]
        if isinstance(error, OutOfLimits):
            assert (error.joint, list(error.allowed)) == (message["part"], message["allowed"])
        if isinstance(error, HeldByOther):
            assert error.holder.name == message["holder"]["name"]


def test_what_is_not_known_is_nan_or_none() -> None:
    example = next(p.values[0] for p in _examples("live.out") if p.id == "state after a start")
    state = model.state({**example, "status": "a_status_of_a_later_release"})
    assert state.status == "not_known"
    assert state.battery.voltage is None
    assert np.isnan(state.joints.measured[1])
    assert state.holder is None
    assert state.velocity == (0, 0, 0)


def test_a_state_with_everything() -> None:
    state = model.state(next(p.values[0] for p in _examples("live.out") if p.id == "state with everything"))
    assert state.holder == Party("page", "Desktop")
    assert state.last_stop
    assert (state.last_stop.what, state.last_stop.reason, state.last_stop.taken) == ("stopped", "joint_blocked", 4800.0)
    assert state.warnings == (Warn("servo_warm", "lf_upper", 71.0), Warn("battery_low", None, None))
    assert state.velocity.forward == 0.1
    assert (state.last_stop.part, state.supply, state.tilt, state.lie_down_in) == ("lf_hip", "on", (0.02, -0.01), 7.5)
    assert state.last_end == ControlEnd(4900.0, Party("program", "walk.py"), "taken_over", Party("page", "Desktop"))
    assert state.cannot == {"walk": "locked_hot"}, "no program may turn off the motors at any time"


def test_events_say_what_they_are_about() -> None:
    found = {p.id: model.event(p.values[0]) for p in _examples("live.out") if "event" in p.id}
    warning, refused = found["event warning"], found["event plan_refused"]
    assert (warning.reason, warning.part, warning.value) == ("servo_warm", "lf_hip", 71.0)
    assert (refused.reason, refused.part, refused.value) == ("speed", "lf_hip", None)


def test_a_frame_can_be_made_from_stored_values() -> None:
    frame = Frame(number=1, taken=2.0, frame="camera_color", gray=np.zeros((2, 3), np.uint8))
    assert frame.gray.shape == (2, 3)
    assert not hasattr(frame, "color")
    with pytest.raises(AttributeError, match="Ask for it"):
        _ = frame.depth
    with pytest.raises(dataclasses.FrozenInstanceError):
        frame.__setattr__("number", 2)
