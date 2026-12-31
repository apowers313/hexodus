"""Types and rules shared by all messages (sections 11.4 and 12.3)."""

import re
from typing import Annotated, Any, Literal, TypeVar

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    ValidationInfo,
    model_serializer,
)
from pydantic.json_schema import SkipJsonSchema

MAX_JOINTS = 64
MAX_TO_GUARD = 4096  # bytes in one line to the guard, line end included
MAX_FROM_GUARD = 65536
MAX_UPDATE_REQUEST = 200

# Counters stay below 2^53, so that JavaScript reads them exactly.
_BIG = 2**53 - 1
# No control characters, no line breaks, nothing that turns the direction of writing.
_PRINTABLE = r"[^\u0000-\u001f\u007f-\u009f\u2028-\u202e\u2066-\u2069]"

_UNPRINTABLE = re.compile(r"[\u0000-\u001f\u007f-\u009f\u2028-\u202e\u2066-\u2069\ud800-\udfff]")

T = TypeVar("T")


def _not_null[V](value: V, info: ValidationInfo) -> V:
    if value is None and info.mode == "json":
        raise ValueError("null is not allowed; leave the field out")
    return value


# A field that may be left out. In Python that is None; in JSON it is absent, never null.
Maybe = Annotated[T | SkipJsonSchema[None], AfterValidator(_not_null)]
One = Annotated[int, Field(ge=1, le=1)]  # version of the message format; not Literal[1], which lets `true` pass
Round = Annotated[int, Field(ge=0, le=_BIG)]
Id = Annotated[int, Field(ge=0, le=_BIG)]
ClientNumber = Annotated[int, Field(ge=1, le=_BIG)]
Lease = Annotated[str, Field(pattern=r"^[0-9a-f]{6,32}$")]
Code = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
JointName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
_NAME, _REASON = f"^{_PRINTABLE}{{1,40}}$", f"^{_PRINTABLE}{{0,200}}$"
Name = Annotated[str, Field(pattern=_NAME)]
Reason = Annotated[str, Field(pattern=_REASON)]
Text = Annotated[str, Field(max_length=1000)]
_NUMBER = r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})"
SignedVersion = Annotated[str, Field(pattern=f"^{_NUMBER}$")]
# An own build, which nobody has signed, carries the beginning of its checksum: 1.3.0-own.3f2a91c0
Version = Annotated[str, Field(pattern=rf"^{_NUMBER}(-own\.[0-9a-f]{{8}})?$")]
Seconds = Annotated[float, Field(ge=0)]
Vector = tuple[float, float, float]
Joints = Annotated[list[float], Field(min_length=1, max_length=MAX_JOINTS)]
Measured = Annotated[list[float | None], Field(max_length=MAX_JOINTS)]
# taken, three turn rates (rad/s), three accelerations (m/s2), in the axes of the body
ImuSample = tuple[float, float, float, float, float, float, float]

Kind = Literal["page", "program", "ros", "assistant", "button", "guard"]
Speaker = Literal["page", "program", "assistant"]  # whom the web program may speak for


class Message(BaseModel):
    """Exact types, finite numbers only. A field that does not apply is left out, never null."""

    model_config = ConfigDict(strict=True, allow_inf_nan=False, frozen=True, extra="ignore")

    @model_serializer(mode="wrap")
    def _leave_out_empty(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return {key: value for key, value in handler(self).items() if value is not None}

    def to_line(self) -> bytes:
        """The message as it goes over a socket: one line of JSON."""
        return self.model_dump_json(by_alias=True).encode() + b"\n"


class Request(Message):
    """A message to the robot: unknown fields are refused by name (section 15.3)."""

    model_config = ConfigDict(extra="forbid")


class Party(Message):
    """Who: a kind and the name of a computer or program, never of a person."""

    kind: Kind
    name: Name


class Refusal(Exception):
    """A request that is refused with a code of errors.ERRORS."""

    def __init__(self, code: str, text: str = "") -> None:
        super().__init__(f"{code}: {text}" if text else code)
        self.code = code
        self.text = text


def as_reason(text: str) -> str:
    """Words of others made to fit Reason."""
    return _UNPRINTABLE.sub(" ", text)[:200]


_IN_WORDS = {
    _NAME: "A name has 1 to 40 printable characters, without line breaks",
    _REASON: "A reason has at most 200 printable characters, without line breaks",
}


def explain(error: ValidationError) -> str:
    """The first mistake in one line, without the value: it may be long or secret."""
    first = error.errors(include_url=False, include_input=False)[0]
    where = ".".join(str(part) for part in first["loc"] if part != "constrained-str")
    text = _IN_WORDS.get(first.get("ctx", {}).get("pattern", ""), first["msg"])
    return f"{where}: {text}" if where else text
