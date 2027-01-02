"""The web program of the robot, which also tells how much has passed on each line of a page: GET /counted.

Only here is it known what has arrived. A browser does not know it: Firefox counts wrongly in `bufferedAmount` for ever
after a message of the page and a ping of the robot have crossed.
"""

import json
import sys
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any
from urllib.parse import parse_qs

from hexodus_robot.web import __main__ as program
from hexodus_robot.web.app import Web, create_app

type Message = MutableMapping[str, Any]
type Receive = Callable[[], Awaitable[Message]]
type Send = Callable[[Message], Awaitable[None]]


def counted(web: Web) -> Callable[[Message, Receive, Send], Awaitable[None]]:
    app = create_app(web)
    lines: dict[str, dict[str, int]] = {}

    async def run(scope: Message, receive: Receive, send: Send) -> None:
        if scope.get("path") == "/counted":
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": json.dumps(lines).encode()})
            return
        name = parse_qs(scope.get("query_string", b"").decode()).get("line", [""])[0]
        if scope["type"] != "websocket" or not name:
            await app(scope, receive, send)
            return
        line = lines[name] = {"got": 0, "sent": 0}

        async def hears() -> Message:
            message = await receive()
            line["got"] += message["type"] == "websocket.receive"
            return message

        async def says(message: Message) -> None:
            line["sent"] += message["type"] == "websocket.send"
            await send(message)

        try:
            await app(scope, hears, says)
        finally:
            del lines[name]

    return run


if __name__ == "__main__":
    program.create_app = counted  # type: ignore[assignment]
    sys.exit(program.main())
