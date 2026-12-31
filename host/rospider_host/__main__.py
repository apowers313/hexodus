"""python3 -m rospider_host setup          applies the setup file (at every start of the computer)
python3 -m rospider_host start          starts the good release, or once the one on trial (at every start)
python3 -m rospider_host judge          checks a release on trial (started by systemd)
python3 -m rospider_host end-trial     goes back when that check was ended without a result (started by systemd)
python3 -m rospider_host healthy        says what is wrong with the robot's programs (asked by a new system)
python3 -m rospider_host network       first setup in a browser, and joining a Wi-Fi (started by systemd)
python3 -m rospider_host serve          answers one request of the web program (started by systemd)
python3 -m rospider_host add FILE.list  puts a release on this computer, also an own build
python3 -m rospider_host use VERSION    tries a release that is on this computer; the first one is started for good

The last two are for the administrator over SSH: sudo PYTHONPATH=/usr/lib/rospider-host python3 -m rospider_host ..."""

import sys
from pathlib import Path

from rospider_host import network, setup, trial, update
from rospider_host.files import Place, ToolFailed
from rospider_host.releases import VERSION, Failed, Releases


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
        case ["add", file]:
            version = Releases(place).add(Path(file))
            print(f"Release {version} is on this computer. Use it before you switch the robot off, or add it again.")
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
