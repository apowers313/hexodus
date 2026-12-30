"""Reads a TOML file into a model and tells every mistake with file, line, reason and allowed range."""

import json
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple, cast

from pydantic import BaseModel, ConfigDict, ValidationError

Key = tuple[str | int, ...]


class FileModel(BaseModel):
    """Exact types, finite numbers, and unknown names are mistakes."""

    model_config = ConfigDict(strict=True, allow_inf_nan=False, frozen=True, extra="forbid")


class Mistake(NamedTuple):
    file: str
    line: int | None
    path: str
    reason: str
    allowed: str = ""

    def __str__(self) -> str:
        where = f"{self.file}, line {self.line}" if self.line else self.file
        name = f"{self.path} " if self.path else ""
        allowed = f"; allowed: {self.allowed}" if self.allowed else ""
        return f"{where}: {name}{self.reason}{allowed}"


class FileRefused(Exception):
    """The file holds at least one mistake and is not used at all."""

    def __init__(self, mistakes: list[Mistake]) -> None:
        super().__init__("\n".join(str(m) for m in mistakes))
        self.mistakes = mistakes


class TomlFile:
    """The text of one file: its data, and the line on which each name stands."""

    def __init__(self, path: Path, shown: str | None = None) -> None:
        self.name = shown or str(path)
        try:
            text = path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
        except OSError as error:
            raise FileRefused([Mistake(self.name, None, "", f"cannot be read: {error.strerror}")]) from None
        except UnicodeDecodeError as error:
            line = error.object[: error.start].count(b"\n") + 1
            raise FileRefused([Mistake(self.name, line, "", "is not plain text (UTF-8)")]) from None
        try:
            self.data: dict[str, Any] = tomllib.loads(text)
        except tomllib.TOMLDecodeError as error:
            raise FileRefused([self._syntax(text, str(error))]) from None
        except (ValueError, RecursionError):  # not said by TOML but by Python, and without a line
            reason = "cannot be understood: a number is too long, or brackets are nested too deeply"
            raise FileRefused([Mistake(self.name, None, "", reason)]) from None
        self.lines = _lines(text)

    def _syntax(self, text: str, said: str) -> Mistake:
        reason, _, place = said.partition(" (at ")
        words = place.replace(",", "").split()
        line = int(words[1]) if len(words) > 1 and words[0] == "line" else text.count("\n") + 1
        return Mistake(self.name, line, "", f"cannot be understood: {reason[:1].lower()}{reason[1:]}")

    def mistake(self, path: Key, reason: str, allowed: str = "") -> Mistake:
        """A mistake at a name, or at the nearest name above it that the file holds."""
        near = path
        while near and near not in self.lines:
            near = near[:-1]
        return Mistake(self.name, self.lines.get(near), show(path), reason, allowed)

    def read[M: BaseModel](self, model: type[M]) -> M:
        """The checked content. Raises FileRefused with all mistakes."""
        try:
            return model.model_validate_json(json.dumps(self.data, default=str))
        except ValidationError as error:
            found = error.errors(include_url=False, include_input=False)
            raise FileRefused([self._explain(cast("Mapping[str, Any]", e)) for e in found]) from None

    def _explain(self, error: Mapping[str, Any]) -> Mistake:
        kind, path, context = error["type"], tuple(error["loc"]), error.get("ctx", {})
        if kind == "extra_forbidden":
            return self.mistake(path, "is not a known name")
        if kind == "missing":
            return self.mistake(path, "is missing")
        if kind == "value_error":
            wrong = context["error"]
            if isinstance(wrong, At):
                return self.mistake((*path, *wrong.path), str(wrong), wrong.allowed)
            return self.mistake(path, str(wrong))
        signs = {"ge": "at least", "gt": "more than", "le": "at most", "lt": "less than"}
        allowed = " and ".join(f"{word} {context[sign]}" for sign, word in signs.items() if sign in context)
        if allowed:
            return self.mistake(path, "is out of range", allowed)
        if kind == "literal_error":
            return self.mistake(path, "is not one of the known values", context["expected"].replace("'", '"'))
        text = str(error["msg"])
        return self.mistake(path, text[:1].lower() + text[1:])


class At(ValueError):
    """Raised by checks of a model: a mistake at a name below the model."""

    def __init__(self, path: Key, reason: str, allowed: str = "") -> None:
        super().__init__(reason)
        self.path = path
        self.allowed = allowed


def show(path: Key) -> str:
    """("joint", 2, "limits") -> "joint[3].limits": people count from one."""
    text = ""
    for part in path:
        text += f"[{part + 1}]" if isinstance(part, int) else f".{part}" if text else part
    return text


def _lines(text: str) -> dict[Key, int]:
    """Path of each name -> its line. Every statement of the file is parsed on its own to find its names."""
    found: dict[Key, int] = {}
    table: Key = ()
    counts: dict[Key, int] = {}
    waiting, start = "", 1
    for number, line in enumerate(text.split("\n"), 1):
        if not waiting:
            start = number
        waiting += line + "\n"
        try:
            part = tomllib.loads(waiting)
        except tomllib.TOMLDecodeError:
            continue  # goes on in the next line, as in a long array
        is_header = waiting.lstrip().startswith("[")
        waiting = ""
        if is_header:
            table = _header(part, counts)
            found.setdefault(table, start)
            continue
        for path in _names(part):
            found.setdefault((*table, *path), start)
    return found


def _header(part: dict[str, Any], counts: dict[Key, int]) -> Key:
    """The path of [a.b] or [[a.b]]; below a list of tables it is the newest one."""
    path: list[str | int] = []
    here: Any = part
    while isinstance(here, dict) and here:
        name, here = next(iter(cast("dict[str, Any]", here).items()))
        path.append(name)
        key = tuple(path)
        if isinstance(here, list):  # [[name]]
            counts[key] = counts.get(key, -1) + 1
        if key in counts:
            path.append(counts[key])
    return tuple(path)


def _names(value: Any, path: Key = ()) -> list[Key]:
    if isinstance(value, dict):
        items: list[tuple[str | int, Any]] = list(cast("dict[str, Any]", value).items())
    elif isinstance(value, list):
        items = list(enumerate(cast("list[Any]", value)))
    else:
        return []
    found: list[Key] = []
    for name, below in items:
        found += [(*path, name), *_names(below, (*path, name))]
    return found
