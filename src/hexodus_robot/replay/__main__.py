"""python -m hexodus_robot.replay RECORDING.mcap [--port PORT] [--paused]

Shows a recording as if it were a robot: on the website at 127.0.0.1, and to every Python program that gets this address
and key. It can be paused and sent to another place; nothing can be steered. The file is only read, and everything else
lies in a folder that is deleted at the end.
"""

import argparse
import asyncio
import contextlib
import hashlib
import json
import logging
import os
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

from pydantic import ValidationError

from hexodus_robot import paths, settings
from hexodus_robot.messages.about import About
from hexodus_robot.replay.player import Player
from hexodus_robot.replay.recorded import NoRecording, Recorded
from hexodus_robot.robotfile import load_robot
from hexodus_robot.web import __main__ as web
from hexodus_robot.web.access import hash_password

PORT = 9720


def prepare(recorded: Recorded, folder: Path, password: str, key: str) -> None:
    """The folders that the web program of this robot had. Raises NoRecording."""
    for name in ("run", "etc", "var"):
        (folder / name).mkdir()
        os.environ[f"HEXODUS_{name.upper()}"] = str(folder / name)
    own = paths.etc_dir() / "secrets/web"
    own.mkdir(parents=True)
    (own / "password").write_text(hash_password(password) + "\n", encoding="ascii")
    (own / "program-key").write_text(hashlib.sha256(key.encode()).hexdigest() + "\n", encoding="ascii")
    (folder / "run/settings").mkdir()
    try:
        if recorded.about and recorded.settings:
            settings.joined_path().write_text(recorded.settings, encoding="utf-8")
            settings.about_path().write_text(recorded.about, encoding="utf-8")
        else:  # a small recording of the ring: the robot as it is delivered
            robot = load_robot(recorded.hello.robot)
            lines = [f"robot = {json.dumps(robot.name)}", 'board = "laptop"', f'power = "{next(iter(robot.power))}"']
            settings.owner_path().write_text("\n".join(["format = 1", *lines, ""]), encoding="utf-8")
            settings.join_and_store()
        about, _ = settings.load_about(), settings.load_joined()
        load_robot(recorded.hello.robot)
    except (OSError, ValidationError) as error:
        text = f"This version cannot read the settings in {recorded.path.name}, which is of version "
        raise NoRecording(f"{text}{recorded.hello.release}: {error}") from None
    played = about.robot.model_copy(update={"replay": recorded.path.name})
    told = About(robot=played, urdf=about.urdf, sockets=about.sockets)
    settings.about_path().write_text(told.model_dump_json(), encoding="utf-8")


async def play(recorded: Recorded, port: int, paused: bool) -> None:
    """Until SIGTERM or SIGINT."""
    player = Player(recorded, load_robot(recorded.hello.robot).sensor, paused=paused)
    playing = asyncio.create_task(player.run())
    serving = asyncio.create_task(web.serve(port, player))
    await asyncio.wait([playing, serving], return_when=asyncio.FIRST_COMPLETED)
    for task in (playing, serving):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m hexodus_robot.replay", description=__doc__)
    parser.add_argument("recording", type=Path, metavar="RECORDING.mcap")
    parser.add_argument("--port", type=int, default=PORT, help=f"on 127.0.0.1; {PORT} without it")
    parser.add_argument("--paused", action="store_true", help="begins with a pause")
    chosen = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    password, key = secrets.token_urlsafe(12), secrets.token_urlsafe(24)
    folder = Path(tempfile.mkdtemp(prefix="hexodus-"))  # short: a path of a socket has at most 107 characters
    try:
        with Recorded(chosen.recording) as recorded:
            prepare(recorded, folder, password, key)
            address = f"http://127.0.0.1:{chosen.port}"
            print(f"Page: {address}  password: {password}")
            print(f"Programs: HEXODUS_ADDRESS={address} HEXODUS_KEY={key}", flush=True)
            asyncio.run(play(recorded, chosen.port, chosen.paused))
    except (NoRecording, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
