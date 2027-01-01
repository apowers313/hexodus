"""The WebSocket `live`: one connection to the guard for each client, and the assistant's question (section 12.3)."""

import asyncio
import contextlib
import json
import logging
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from starlette.websockets import WebSocket, WebSocketDisconnect

from hexodus.wire import clock
from hexodus.wire.lines import Lines, Rate
from hexodus.wire.messages import MAX_TO_GUARD, Refusal, parse, stop_in
from hexodus.wire.messages.guard import Command, Event, GuardHello, Result, State, Stop, WebHello
from hexodus.wire.messages.live import Ask, LiveHello, LiveHelloAnswer, NotNow, Visible
from rospider_os.web import INTERFACE
from rospider_os.web.connections import Who, first
from rospider_os.web.guard import Shared, connect, its_turn, number_of, read
from rospider_os.web.refused import Refused, refused_result, sentence

HELLO_WITHIN = 5.0  # seconds
# The guard disconnects a client that sends 20 messages in a round. After a gap in the network they come in a
# bundle, so they are passed on more slowly instead. A Stop does not wait for the others and has a number of its own.
A_ROUND = 7
STOPS_A_ROUND = 3
MOST_UNSENT = 1000  # messages of a client that wait for their round: many more than a gap in the network can hold back
MOST_WAITING = 100  # events that a slow client has not taken yet
QUESTION_SECONDS = 60.0
# Without a visible page the assistant's permission ends. A page that has said nothing for so long counts as gone: it
# may have vanished without closing.
UNSEEN_SECONDS = 3.0
# With what the robot is busy, where its state says it.
BUSY = {
    "lying_down": "The robot is lying down. Try again when it lies.",
    "settling": "The robot is still coming to rest. Try again in a moment.",
}

log = logging.getLogger(__name__)


class Outbox:
    """What waits for one client: every event and result, but of round and state only the newest."""

    def __init__(self) -> None:
        self._must: deque[str] = deque()
        self._newest: dict[str, str] = {}
        self._wake, self._full = asyncio.Event(), asyncio.Event()

    def add(self, line: str) -> None:
        self._must.append(line)
        self._wake.set()
        if len(self._must) > MOST_WAITING:
            self._full.set()

    async def overrun(self) -> None:
        """Raises Refused when the client has stopped reading."""
        await self._full.wait()
        raise Refused("busy", f"The connection is too slow: {MOST_WAITING} events are waiting.")

    def renew(self, kind: str, line: str) -> None:
        self._newest[kind] = line
        self._wake.set()

    async def run(self, socket: WebSocket) -> None:
        with contextlib.suppress(WebSocketDisconnect):
            await self._run(socket)
        await asyncio.Event().wait()  # the end comes when what the client sent before it closed has been passed on

    async def _run(self, socket: WebSocket) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            await self.flush(socket)
            for kind in list(self._newest):
                await socket.send_text(self._newest.pop(kind))

    async def flush(self, socket: WebSocket) -> None:
        while self._must:
            await socket.send_text(self._must.popleft())


@dataclass(eq=False)
class Client:
    who: Who
    number: int  # as the guard counts
    every: float | None  # seconds from state to state; None: no states
    outbox: Outbox = field(default_factory=Outbox)
    visible: bool = False
    heard: float = 0.0  # when its last message came
    due: float = 0.0

    def offer_state(self, now: float, line: str, tolerance: float) -> None:
        if self.every is not None and now + tolerance >= self.due:
            self.due = max(self.due, now) + self.every
            self.outbox.renew("state", line)


@dataclass(eq=False)
class Question:
    asker: Client
    id: int | None
    line: str  # the event `asked`, also for a page that comes later
    timer: asyncio.TimerHandle


class Live:
    def __init__(self, path: Path, shared: Shared) -> None:
        self._path, self._shared = path, shared
        self._clients: set[Client] = set()
        self._question: Question | None = None
        self._seen = clock.now()  # when a visible page was last heard
        self._tolerance = 0.0
        self._ending: asyncio.Task[None] | None = None
        shared.on_state.append(self._on_state)

    def _on_state(self, state: State, line: str) -> None:
        for client in self._clients:
            client.offer_state(state.now, line, self._tolerance)
        if state.permission and clock.now() - self._seen >= UNSEEN_SECONDS and self._ending is None:
            self._ending = asyncio.create_task(self._end_permission())

    async def _end_permission(self) -> None:
        with contextlib.suppress(Refusal):  # it is tried again with the next state
            await self._shared.end_permission()
        self._ending = None

    # ------------------------------------------------------------ one client

    async def talk(self, socket: WebSocket, who: Who) -> None:
        """Until the client closes. Raises Refusal when the robot ends the connection."""
        hello = await self._hello(socket, who)
        name = who.name if who.kind != "program" else hello.name or who.name
        who = who._replace(name=name)
        lines, answer = await connect(self._path, WebHello(t="hello", v=1, kind=who.kind, name=name, state=False))
        client = Client(who, answer.client, 1 / hello.rate if hello.rate else None)
        self._tolerance = answer.round_seconds / 2
        client.outbox.add(_hello_answer(answer, who))
        self._clients.add(client)
        if self._question and who.kind == "page":
            client.outbox.add(self._question.line)
        try:
            waiting: asyncio.Queue[Command | None] = asyncio.Queue(MOST_UNSENT)
            await first(
                self._from_client(socket, client, lines, waiting, answer.round_seconds),
                self._pass_on(client, lines, waiting, answer.round_seconds),
                self._from_guard(client, lines),
                client.outbox.run(socket),
                client.outbox.overrun(),
            )
        except ConnectionError:
            raise Refused("guard_silent") from None
        except Refusal:
            with contextlib.suppress(TimeoutError):  # a slow client does not get them any more
                async with asyncio.timeout(1):
                    await client.outbox.flush(socket)
            raise
        finally:
            self._clients.discard(client)
            if self._question and self._question.asker is client:
                self._end_question("gone")
            await lines.close()

    async def _hello(self, socket: WebSocket, who: Who) -> LiveHello:
        try:
            async with asyncio.timeout(HELLO_WITHIN):
                while True:
                    text = await _receive(socket)
                    message = parse("live.in", text)
                    if isinstance(message, LiveHello):
                        return message
                    if not isinstance(message, Stop):
                        raise Refused("bad_message", "The first message must be hello.")
                    await self._shared.stop(who.party, message.reason)
                    if message.id is not None:
                        await socket.send_text(_done(message.id))
        except TimeoutError:
            raise Refused("bad_message", "No hello came within 5 seconds.") from None

    async def _from_client(
        self,
        socket: WebSocket,
        client: Client,
        lines: Lines,
        waiting: asyncio.Queue[Command | None],
        round_seconds: float,
    ) -> None:
        """Reads at once whatever comes. A Stop goes to the guard ahead of everything that waits (section 11.4)."""
        rate = Rate(STOPS_A_ROUND, round_seconds)
        while True:
            try:
                text = await _receive(socket)
            except WebSocketDisconnect:
                await waiting.put(None)  # what it sent before it closed still counts
                await asyncio.Event().wait()
                return
            client.heard = clock.now()
            if client.visible:
                self._seen = client.heard
            try:
                message: Command = parse("live.in", text)
                if isinstance(message, Stop):
                    await its_turn(rate, round_seconds)
                    await lines.send(_line(message))
                else:
                    waiting.put_nowait(message)
            except asyncio.QueueFull:
                raise Refused("busy", "This client sends more than the robot can take.") from None
            except Refusal as refusal:
                client.outbox.add(refused_result(refusal, number_of(text)))

    async def _pass_on(
        self, client: Client, lines: Lines, waiting: asyncio.Queue[Command | None], round_seconds: float
    ) -> None:
        rate = Rate(A_ROUND, round_seconds)
        while (message := await waiting.get()) is not None:
            await its_turn(rate, round_seconds)
            try:
                match message:
                    case LiveHello():
                        raise Refused("bad_message", "hello comes once.")
                    case Ask():
                        self._ask(client, message)
                    case NotNow():
                        self._only(client, "page")
                        if self._question and self._question.asker.number == message.client:
                            self._end_question("not_now")
                        _confirm(client, message.id)
                    case Visible():
                        self._only(client, "page")
                        client.visible = message.visible
                        if message.visible:
                            self._seen = clock.now()
                        _confirm(client, message.id)
                    case _:
                        await lines.send(_line(message))
            except Refusal as refusal:
                client.outbox.add(refused_result(refusal, message.id))

    @staticmethod
    def _only(client: Client, kind: str) -> None:
        if client.who.kind != kind:
            raise Refused("not_allowed")

    async def _from_guard(self, client: Client, lines: Lines) -> None:
        while True:
            line = await read(lines)
            kind = json.loads(line)["t"]
            if kind == "round":
                client.outbox.renew("round", line.decode())
            elif kind == "event":
                client.outbox.add(line.decode())
                event: Event = parse("live.out", line)
                if event.what == "control_given" and self._question and self._question.asker is client:
                    self._end_question("allowed")
            elif kind == "result":
                client.outbox.add(self._with_sentence(line))

    def _with_sentence(self, line: bytes) -> str:
        """The guard sends codes; people get words."""
        result: Result = parse("live.out", line)
        if result.ok or not result.error or result.message:
            return line.decode()
        text = sentence(result.error)
        if result.error == "busy":
            text = BUSY.get(self._shared.status, text)
        if result.holder:
            name = {"page": result.holder.name, "assistant": "The assistant"}.get(
                result.holder.kind, f"Program {result.holder.name}"
            )
            text = f"{name} is in control."
        return result.model_copy(update={"message": text}).model_dump_json()

    # ------------------------------------------------------------ the assistant's question

    def _ask(self, client: Client, ask: Ask) -> None:
        self._only(client, "assistant")
        if self._question:
            raise Refused("busy", "Another question is still open.")
        if not any(c.visible and clock.now() - c.heard < UNSEEN_SECONDS for c in self._clients):
            raise Refused("not_allowed", "No page of the owner is open. Ask the owner to open one.")
        line = self._event("asked", client, by=client.who.party, reason=ask.reason)
        timer = asyncio.get_running_loop().call_later(QUESTION_SECONDS, self._end_question, "timeout")
        self._question = Question(client, ask.id, line, timer)
        self._tell_pages(line)

    def _end_question(self, reason: str) -> None:
        question, self._question = self._question, None
        if question is None:
            return
        question.timer.cancel()
        self._tell_pages(self._event("ask_ended", question.asker, reason=reason))
        if reason == "allowed":
            _confirm(question.asker, question.id)
        else:
            words = {"not_now": "The owner said not now.", "timeout": "Nobody answered within 60 seconds."}
            refused = Refused("not_allowed", words.get(reason, ""), reason=reason)
            question.asker.outbox.add(refused_result(refused, question.id))

    def _event(self, what: str, client: Client, **more: object) -> str:
        fields = {"t": "event", "now": clock.now(), "round": self._shared.round, "what": what, "client": client.number}
        return Event.model_validate(fields | more).model_dump_json()

    def _tell_pages(self, line: str) -> None:
        for client in self._clients:
            if client.who.kind == "page":
                client.outbox.add(line)


async def _receive(socket: WebSocket) -> str:
    message = await socket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    text = message.get("text")
    if text is None:
        raise Refused("bad_message", "Messages are text.")
    if len(text.encode()) > MAX_TO_GUARD and not stop_in("live.in", text):  # a Stop is passed on without its excess
        raise Refused("bad_message", "The message is too long.")
    return text


def _line(message: Command) -> bytes:
    """Written anew, so that the guard gets one plain line whatever the client's looked like. Raises Refused."""
    line = message.model_dump_json(exclude_unset=True).encode() + b"\n"
    if len(line) > MAX_TO_GUARD:
        raise Refused("bad_message", "The message is too long.")
    return line


def _hello_answer(hello: GuardHello, who: Who) -> str:
    fields = hello.model_dump() | {"kind": who.kind, "name": who.name, "interface": INTERFACE}
    return LiveHelloAnswer.model_validate_json(json.dumps(fields)).model_dump_json()


def _done(number: int) -> str:
    return Result(t="result", now=clock.now(), id=number, ok=True).model_dump_json()


def _confirm(client: Client, number: int | None) -> None:
    if number is not None:
        client.outbox.add(_done(number))
