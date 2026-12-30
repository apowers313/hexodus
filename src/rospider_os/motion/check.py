"""python -m rospider_os.motion.check [GAIT] [--robot NAME]: may this gait move a robot?"""

import argparse
import sys
from pathlib import Path

from rospider_os.motion import gaits, trial


def main() -> int:
    arguments = argparse.ArgumentParser(prog="python -m rospider_os.motion.check", description=__doc__)
    arguments.add_argument(
        "gait", nargs="?", default=gaits.OURS, help='"legged", the name of a gait in the settings folder, or a folder'
    )
    arguments.add_argument("--robot", metavar="NAME", help="a robot of the release, in place of that in the settings")
    given = arguments.parse_args()
    folder = Path(given.gait)
    try:
        body = gaits.load_folder(folder) if folder.is_dir() else gaits.load(given.gait)
        trial.check(body, given.robot)
    except (gaits.GaitMissing, trial.GaitFailed) as error:
        print(error, file=sys.stderr)
        return 1
    except FileNotFoundError as error:
        print(f"{error}. Name a robot with --robot, for example --robot rospider", file=sys.stderr)
        return 2
    print("This gait may move a robot.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
