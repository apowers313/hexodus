"""The connection through the web server, without a robot."""

import asyncio

from websockets.asyncio.client import connect
from websockets.asyncio.server import ServerConnection, serve

from hexodus.remote import LiveLines


async def test_closing_that_is_interrupted_leaves_no_socket_open() -> None:
    """A lost connection is closed by the library and then by the caller too: the second ends the wait of the first."""
    over = asyncio.Event()

    async def deaf(socket: ServerConnection) -> None:
        socket.transport.pause_reading()
        await socket.send("deaf")
        await over.wait()
        socket.transport.abort()

    async with serve(deaf, "127.0.0.1", 0) as server:
        socket = await connect(f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}")
        lines = LiveLines(socket)
        assert await lines.read() == b"deaf"
        closing = asyncio.create_task(lines.close())
        await asyncio.sleep(0.05)
        assert not closing.done()
        closing.cancel()
        await asyncio.wait([closing])
        closed = socket.transport.is_closing()
        over.set()
        assert closed
