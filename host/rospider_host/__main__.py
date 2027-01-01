"""python3 -m rospider_host setup          applies the setup file (at every start of the computer)
python3 -m rospider_host start          starts the good release, or once the one on trial (at every start)
python3 -m rospider_host judge          checks a release on trial (started by systemd)
python3 -m rospider_host end-trial     goes back when that check was ended without a result (started by systemd)
python3 -m rospider_host healthy        says what is wrong with the robot's programs (asked by a new system)
python3 -m rospider_host network       first setup in a browser, and joining a Wi-Fi (started by systemd)
python3 -m rospider_host serve          answers one request of the web program (started by systemd)
python3 -m rospider_host status         says which release runs and who built it
python3 -m rospider_host add [--unsigned [--by WHO]] FILE.list
                                        puts a release on this computer; --unsigned: an own build, without a signature
python3 -m rospider_host check-system [--unsigned] FILE.list
                                        checks a packed system and prints where it lies and is from (card/put-on-spare)
python3 -m rospider_host use VERSION    tries a release that is on this computer; the first one is started for good

For the administrator over SSH: sudo PYTHONPATH=/usr/lib/rospider-host python3 -m rospider_host ..."""

import json
import os
import socket
import sys
from pathlib import Path

from rospider_host import network, origin, setup, trial, update
from rospider_host.files import Failed, Place, ToolFailed, read_json
from rospider_host.releases import VERSION, Releases


def status(place: Place) -> None:
    releases = Releases(place)
    notes = releases.notes()
    names = dict.fromkeys(version for version in (releases.running() or notes.good, notes.previous) if version)
    for version in names:
        for name, text in origin.told(version, releases.origin(version)):
            print(f"{name:<21}{text}")
        print()
    if system := read_json(place.host_etc / "system.json"):
        for name, text in origin.told(system.get("version", "own build"), system["origin"]):
            print(f"{'System' if name == 'Version' else name:<21}{text}")
    if not names:
        print("There is no release on this computer yet.")


def add(place: Place, file: str, unsigned_by: str = "") -> None:
    version = Releases(place).add(Path(file), unsigned_by)
    print(f"Release {version} is on this computer. Use it before you switch the robot off, or add it again.")


def check_system(place: Place, file: str, unsigned_by: str = "") -> None:
    packed, about = Releases(place).check_system(Path(file), unsigned_by)
    print(packed, json.dumps(about), sep="\n")


def who() -> str:
    """A note for the owner and no proof."""
    return f"{os.environ.get('SUDO_USER') or 'root'}@{socket.gethostname()}"


def main(arguments: list[str], place: Place) -> int:
    match arguments:
        case ["setup"]:
            return setup.main(place)
        case ["start"]:
            return Releases(place).boot()
        case ["judge"]:
            return trial.main(place)
        case ["end-trial"]:
            Releases(place).finish_trial()
        case ["healthy"]:
            print(trial.healthy(place), end="")
        case ["network"]:
            return network.main(place)
        case ["serve"]:
            return update.main(place)
        case ["status"]:
            status(place)
        case ["add", "--unsigned", "--by", by, file]:
            add(place, file, by)
        case ["add", "--unsigned", file]:
            add(place, file, who())
        case ["add", file] if not file.startswith("-"):
            add(place, file)
        case ["check-system", "--unsigned", file]:
            check_system(place, file, who())
        case ["check-system", file] if not file.startswith("-"):
            check_system(place, file)
        case ["use", version] if VERSION.fullmatch(version):
            trial.remember_sensors(place)
            Releases(place).use(version)
        case _:
            print(__doc__, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:], Place()))
    except (Failed, ToolFailed, OSError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
