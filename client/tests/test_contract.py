"""The package against its published interface file, the table of codes, and the examples of messages."""

import ast
import dataclasses
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import rospider_client
from rospider_client import (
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
    model,
)
from rospider_client.errors import CLASSES, from_answer

TREE = Path(__file__).parents[2]
SOURCE = TREE / "client/src/rospider_client"
INTERFACE = ast.parse((TREE / "docs/interfaces/rospider_client/__init__.pyi").read_text(encoding="utf-8"))
CLASSES_IN_FILE = [node for node in INTERFACE.body if isinstance(node, ast.ClassDef)]
CODES: dict[str, dict[str, Any]] = json.loads((TREE / "contracts/errors.json").read_text(encoding="utf-8"))


def _plain(text: str) -> str:
    """Names without their modules, and Kind written out alike."""
    return re.sub(r"\b(np|typing|types|collections\.abc|model|errors)\.", "", text).replace("'", "").replace('"', "")


def _signature(function: ast.FunctionDef) -> str:
    returns = ast.unparse(function.returns) if function.returns else ""
    return _plain(f"({ast.unparse(function.args)}) -> {returns}")


def _fields(node: ast.ClassDef) -> dict[str, str]:
    """Fields and properties with their types."""
    found: dict[str, str] = {}
    for part in node.body:
        if isinstance(part, ast.AnnAssign):
            found[ast.unparse(part.target)] = _plain(ast.unparse(part.annotation))
        elif isinstance(part, ast.FunctionDef) and part.decorator_list and part.returns:
            found[part.name] = _plain(ast.unparse(part.returns))
    return found


def _source_class(name: str) -> ast.ClassDef:
    for file in SOURCE.glob("*.py"):
        for node in ast.parse(file.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ClassDef) and node.name == name:
                return node
    raise AssertionError(f"{name} is not in the package")


@pytest.mark.parametrize("wanted", CLASSES_IN_FILE, ids=lambda node: node.name)
def test_class_is_as_published(wanted: ast.ClassDef) -> None:
    real: type = getattr(rospider_client, wanted.name)
    source = _source_class(wanted.name)
    bases = [ast.unparse(base) for base in wanted.bases]
    assert [b.__name__ for b in real.__mro__[1:2]] == [b if b != "NamedTuple" else "tuple" for b in bases or ["object"]]
    fields, has = _fields(wanted), _fields(source)
    assert {name: has.get(name) for name in fields} == fields
    if dataclasses.is_dataclass(real):
        assert [f.name for f in dataclasses.fields(real)] == list(fields)
        assert "frozen=True" in ast.unparse(source.decorator_list[0])
    functions = {n.name: n for n in source.body if isinstance(n, ast.FunctionDef)}
    for method in (n for n in wanted.body if isinstance(n, ast.FunctionDef)):
        assert _signature(functions[method.name]) == _signature(method), method.name


def test_nothing_more_and_nothing_less_is_public() -> None:
    published = {node.name for node in CLASSES_IN_FILE} | {"Floats", "Kind"}
    assert set(rospider_client.__all__) == published
    assert all(hasattr(rospider_client, name) for name in published)


def test_the_package_stands_alone() -> None:
    # moving.py is not public, and the others may not use it, until the files it needs are here (tests/test_layers.py)
    for file in set(SOURCE.glob("*.py")) - {SOURCE / "moving.py"}:
        assert not {"rospider_os", "rospider_client.moving"} & {
            part
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8")))
            for name in (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or "", *(f"{node.module}.{a.name}" for a in node.names)]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            for part in (name.split(".")[0], name)
        }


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
    text = (TREE / "docs/interfaces/rospider_client/__init__.pyi").read_text(encoding="utf-8")
    named = re.search(r"class ControlLost\(RobotError\): +# (.*)", text)
    assert named
    assert {r.strip() for r in named[1].split(",")} <= set(CODES["reasons"])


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
