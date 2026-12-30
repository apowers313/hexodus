"""A weak network between a client and the robot: a relay on loopback that passes on few bytes a second."""

import asyncio
import contextlib
import socket
from collections.abc import AsyncGenerator

PIECE = 1024  # bytes: the relay itself shall hold as little as the air does


@contextlib.asynccontextmanager
async def weak_network(port: int, bytes_per_second: float) -> AsyncGenerator[int]:
    """The port to use in place of `port`. The way to the robot is not slowed down."""
    tasks = set[asyncio.Task[None]]()

    async def passed_on(source: socket.socket, target: socket.socket, rate: float) -> None:
        loop = asyncio.get_running_loop()
        with contextlib.suppress(OSError):
            while data := await loop.sock_recv(source, PIECE):
                await loop.sock_sendall(target, data)
                await asyncio.sleep(len(data) / rate)
        with contextlib.suppress(OSError):
            target.shutdown(socket.SHUT_WR)

    async def relayed(client: socket.socket) -> None:
        with client, socket.socket() as robot:
            for end in (client, robot):
                end.setblocking(False)
            client.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 2 * PIECE)
            robot.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2 * PIECE)
            await asyncio.get_running_loop().sock_connect(robot, ("127.0.0.1", port))
            await asyncio.gather(passed_on(robot, client, bytes_per_second), passed_on(client, robot, 1e9))

    async def listen(listener: socket.socket) -> None:
        while True:
            client, _ = await asyncio.get_running_loop().sock_accept(listener)
            task = asyncio.create_task(relayed(client))
            tasks.add(task)

    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.setblocking(False)
        tasks.add(asyncio.create_task(listen(listener)))
        try:
            yield listener.getsockname()[1]
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
