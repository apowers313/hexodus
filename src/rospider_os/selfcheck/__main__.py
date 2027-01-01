"""The self-check in small steps, for its first trials on a robot:

    python -m rospider_os.selfcheck --joints lf_lower --touches 1 --past 3

Only the named joints move, with fewer touches and with targets no farther past a drawn end than so many degrees. It
says where each of them ended and the lowest voltage, and stores nothing. Ctrl-C ends it in order: the robot lies down.
It needs the account of the web program, and nobody else may be in control.
"""

import argparse
import asyncio
import math
import signal
import sys

from rospider_os import paths, robotfile, settings
from rospider_os.messages import MAX_FROM_GUARD, Refusal, parse
from rospider_os.messages.guard import GuardHello, WebHello
from rospider_os.selfcheck.check import TOUCHES, Check
from rospider_os.transport import Lines


def _options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m rospider_os.selfcheck", description=__doc__)
    parser.add_argument("--joints", required=True, help="their names, with commas, or 'all'")
    parser.add_argument("--touches", type=int, default=TOUCHES, choices=range(1, TOUCHES + 1))
    parser.add_argument("--past", type=float, default=3.0, metavar="DEGREES", help="past a drawn end at most (3)")
    return parser.parse_args()


async def _main(wanted: argparse.Namespace) -> int:
    joined = settings.join()
    robot = robotfile.load_robot(joined.owner.robot)
    names = {joint.name for joint in robot.joint}
    joints = names if wanted.joints == "all" else set(wanted.joints.split(","))
    if joints - names:
        sys.exit(f"The robot has no joint {', '.join(sorted(joints - names))}. It has {', '.join(sorted(names))}.")
    if wanted.past < 0:
        sys.exit("--past cannot be negative.")
    lines = await Lines.connect(paths.guard_socket("web"), MAX_FROM_GUARD)
    try:
        await lines.send(WebHello(t="hello", v=1, kind="program", name="Self-check").to_line())
        hello = parse("web.sock.out", await lines.read() or b"")
        assert isinstance(hello, GuardHello)
        check = Check(
            lines,
            hello,
            robot,
            settings.description(joined),
            zeros={name: joint.zero for name, joint in joined.joint.items()},
            only=joints,
            touches=wanted.touches,
            past=math.radians(wanted.past),
        )
        asyncio.get_running_loop().add_signal_handler(signal.SIGINT, lambda: setattr(check, "end", True))
        running, said = asyncio.create_task(check.run()), ""
        while not running.done():
            if check.doing != said:
                said = check.doing
                print(said, flush=True)
            await asyncio.wait([running], timeout=0.1)
        await running
    finally:
        await lines.close()
    for name in sorted(joints):
        found = check.found[name]
        ends = [f"{stop.why} at {math.degrees(stop.at):.1f}" if stop else "not reached" for stop in found.stops]
        text = " ".join(found.said) or found.text
        print(f"{name}: {found.result}; {ends[0]}, {ends[1]} degrees; lowest {check.volts.get(name)} V. {text}")
    print(check.ended or "All of it was done. Nothing was stored.")
    return 1 if check.ended else 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(_main(_options())))
    except (OSError, Refusal, settings.FileRefused) as error:
        sys.exit(f"The check could not begin: {error}")
