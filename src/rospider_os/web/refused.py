"""A refusal with everything the interface can say about it, for HTTP and for the last line of a WebSocket."""

from typing import Any

from rospider_os import clock
from rospider_os.errors import ERRORS
from rospider_os.messages import Refusal
from rospider_os.messages.guard import Result
from rospider_os.messages.http import ErrorBody, ErrorDetail


class Refused(Refusal):
    """more: part, allowed, holder, reason, by, as in ErrorDetail."""

    def __init__(self, code: str, text: str = "", **more: Any) -> None:
        super().__init__(code, text)
        self.more = more


def sentence(code: str) -> str:
    return ERRORS[code].text if code in ERRORS else "The robot refused this."


def error_body(refusal: Refusal) -> tuple[int, ErrorBody]:
    """HTTP status and body."""
    more = refusal.more if isinstance(refusal, Refused) else {}
    detail = ErrorDetail(code=refusal.code, message=refusal.text or sentence(refusal.code), **more)
    return ERRORS[refusal.code].http if refusal.code in ERRORS else 500, ErrorBody(error=detail)


def refused_result(refusal: Refusal, number: int | None = None) -> str:
    """The same as a `result` on live."""
    more = refusal.more if isinstance(refusal, Refused) else {}
    text = refusal.text or sentence(refusal.code)
    result = Result(t="result", now=clock.now(), id=number, ok=False, error=refusal.code, message=text, **more)
    return result.model_dump_json()
