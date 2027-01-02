"""python -m hexodus_robot.robotfile check FILE...    says what is wrong with robot files
python -m hexodus_robot.robotfile compile FILE...  writes robot.json beside each, for the guard"""

import sys
from pathlib import Path

from hexodus_robot.robotfile import as_json, load
from hexodus_robot.tomlfile import FileRefused


def main(arguments: list[str]) -> int:
    if len(arguments) < 2 or arguments[0] not in ("check", "compile"):
        print(__doc__, file=sys.stderr)
        return 2
    failed = 0
    for name in arguments[1:]:
        path = Path(name)
        try:
            robot = load(path)
        except FileRefused as refused:
            print(refused, file=sys.stderr)
            failed = 1
            continue
        if arguments[0] == "compile":
            urdf = path.with_name("robot.urdf").read_text(encoding="utf-8")
            path.with_suffix(".json").write_text(as_json(robot, urdf), encoding="utf-8")
    return failed


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
