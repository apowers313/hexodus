"""Writes contracts/tools.json: the name of each tool and what it takes."""

import asyncio
import json

from hexodus_robot.mcp.tools import make_server
from hexodus_robot.paths import TREE
from mcp import Client


async def text() -> str:
    async with Client(make_server()) as client:
        tools = (await client.list_tools()).tools
    return json.dumps({tool.name: tool.input_schema for tool in tools}, indent=1) + "\n"


if __name__ == "__main__":
    (TREE / "contracts/tools.json").write_text(asyncio.run(text()), encoding="ascii")
