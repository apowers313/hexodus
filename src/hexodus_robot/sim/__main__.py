"""A whole simulated robot on this computer. Type a command while it runs:

k1                  press the stop button of the control board
fault NAME [JOINT]  begin a fault
clear NAME [JOINT]  end it
quit                lie down and end, like Ctrl-C
"""

import argparse
import os
import select
import signal
import sys
from pathlib import Path

from hexodus.wire import clock
from hexodus_robot.sim import FAULTS, Simulation, SimulationFailed
from hexodus_robot.sim.host import Host
from hexodus_robot.sim.run import GIVE_UP
from hexodus_robot.tomlfile import FileRefused


def fault(text: str) -> tuple[str, str, float]:
    """NAME[:JOINT][@SECONDS]"""
    name, _, seconds = text.partition("@")
    name, _, joint = name.partition(":")
    if name not in FAULTS:
        raise argparse.ArgumentTypeError(f"there is no fault {name!r}")
    return name, joint, float(seconds or 0)


def arguments() -> argparse.ArgumentParser:
    faults = "\n".join(f"  {name:<19} {text}" for name, text in FAULTS.items())
    parser = argparse.ArgumentParser(
        prog="python -m hexodus_robot.sim",
        description=__doc__,
        epilog=f"faults:\n{faults}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--gait", type=Path, metavar="DIR", help="walk with an own gait: a folder with a class Body")
    parser.add_argument("--robot", type=Path, metavar="FILE", help="a robot.toml, with a robot.urdf beside it")
    parser.add_argument("--no-physics", action="store_true", help="servos alone: no weight, lidar or camera")
    parser.add_argument(
        "--fault",
        type=fault,
        action="append",
        default=[],
        metavar="NAME[:JOINT][@SECONDS]",
        help="begin a fault, SECONDS after the start",
    )
    parser.add_argument("--folder", type=Path, metavar="DIR", help="keep settings, recordings and logs in DIR")
    return parser


def obey(robot: Simulation, line: str) -> bool:
    """One typed command. False: end."""
    match line.split():
        case []:
            pass
        case ["quit"]:
            return False
        case ["k1"]:
            robot.hardware.press(1)
        case ["fault" | "clear" as change, name, *joint] if len(joint) < 2:
            try:
                (robot.hardware.fault if change == "fault" else robot.hardware.clear)(name, *joint)
            except ValueError as mistake:
                print(mistake)
        case _:
            print("Commands: k1, fault NAME [JOINT], clear NAME [JOINT], quit")
    return True


def stay(robot: Simulation, host: Host, faults: list[tuple[str, str, float]], ended: list[int]) -> None:
    """Until the person has enough, or shuts the robot down."""
    begin, told, typed = clock.now(), 0, b""
    crashed, given_up = set[str](), set[str]()
    keyboard = [sys.stdin.fileno()] if sys.stdin else []
    waiting = sorted(faults, key=lambda f: f[2])
    while not ended and not host.off.is_set():
        while waiting and clock.now() >= begin + waiting[0][2]:
            name, joint, _ = waiting.pop(0)
            robot.hardware.fault(name, joint)
            print(f"Fault {name} {joint}".rstrip(), flush=True)
        robot.hardware.check_alive()
        for name, program in robot.programs.items():
            if program.crashes and name not in crashed:
                crashed.add(name)
                print(f"The program {name} ended by a mistake and is started again:", flush=True)
                print(program.last_words(), flush=True)
            if program.failed and name not in given_up:
                given_up.add(name)
                print(f"The program {name} ended {GIVE_UP} times and stays away. Log: {program.log}", flush=True)
        violations = robot.judge.violations[told:]
        told += len(violations)
        for violation in violations:
            print(f"THE GUARD BROKE A RULE: {violation.text}", flush=True)
        if select.select(keyboard, [], [], 0.1)[0]:
            try:
                data = os.read(keyboard[0], 4096)
            except OSError:  # the terminal was closed
                data = b""
            if not data:  # no keyboard, as under a service: go on without
                keyboard = []
            *lines, typed = (typed + data).split(b"\n")
            if not all(obey(robot, line.decode(errors="replace")) for line in lines):
                return


def main() -> int:
    chosen = arguments().parse_args()
    ended: list[int] = []

    def end(number: int, _: object) -> None:
        if ended:  # a second Ctrl-C
            os._exit(1)  # the programs end with us
        ended.append(number)
        if number == signal.SIGHUP:  # the terminal was closed: nobody can read us
            nowhere = os.open(os.devnull, os.O_WRONLY)
            os.dup2(nowhere, 1)
            os.dup2(nowhere, 2)

    try:
        robot = Simulation(
            chosen.robot or "rospider", gait=chosen.gait, physics=not chosen.no_physics, folder=chosen.folder
        )
    except (FileRefused, FileNotFoundError, ModuleNotFoundError, SimulationFailed) as mistake:
        print(mistake, file=sys.stderr)
        return 1
    try:
        for name, joint, _ in chosen.fault:
            robot.hardware.check(name, joint)
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            if signal.getsignal(number) != signal.SIG_IGN:  # as nohup wants it
                signal.signal(number, end)
        robot.start()
        robot.wait()
        print(f"export HEXODUS_ADDRESS={robot.address}")
        print(f"export HEXODUS_KEY={robot.key}")
        print(f"export HEXODUS_RUN={robot.run}")  # for the ROS bridge, which uses the sockets in it
        print(f"Page: {robot.address}  password: {robot.password}")
        assistant = f"HEXODUS_ADDRESS={robot.address} HEXODUS_KEY={robot.assistant_key}"
        print(f"Assistant tools: {assistant} {sys.executable} -m hexodus_robot.mcp")
        print(f"Logs: {robot.logs}")
        print("Ready. Ctrl-C ends it; --help lists commands and faults.", flush=True)
        host = Host(robot.run)
        host.start()
        stay(robot, host, chosen.fault, ended)
        print("The robot was shut down." if host.off.is_set() else "The robot lies down.", flush=True)
        robot.close(orderly=True)
    except (SimulationFailed, ValueError, RuntimeError) as failure:
        print(failure, file=sys.stderr)
        return 1
    finally:
        robot.abandon()
    return 0


if __name__ == "__main__":
    sys.exit(main())
