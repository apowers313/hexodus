"""python -m hexodus_robot.settings check [FILE]   says what is wrong with the settings, by default the robot's own
python -m hexodus_robot.settings join           writes the checked settings for all programs; done before they start
python -m hexodus_robot.settings reference      prints the list of all settings"""

import sys
from pathlib import Path

from hexodus_robot.settings import ignored, join, join_and_store, mistakes, reference
from hexodus_robot.tomlfile import FileRefused


def main(arguments: list[str]) -> int:
    match arguments:
        case ["check"] | ["check", _]:
            try:
                joined = join(Path(arguments[1]) if len(arguments) > 1 else None)
            except FileRefused as refused:
                print(refused, file=sys.stderr)
                return 1
            wrong = ignored(joined)
            for mistake in wrong:
                print(mistake, file=sys.stderr)
            print("The robot moves, and what is named above is not used." if wrong else "The settings are right.")
        case ["join"]:
            joined = join_and_store()
            for mistake in (*mistakes(joined), *ignored(joined)):
                print(mistake, file=sys.stderr)
        case ["reference"]:
            print(reference.markdown(), end="")
        case _:
            print(__doc__, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
