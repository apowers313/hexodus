# Contributing

Thank you for looking. Reports from real robots help most, because the project owns only one, with a Jetson Nano.

## Report a fault

1. On the page: **Settings**, **Download logs**. The file holds the log lines of the last days and the state of the robot. Passwords and keys are not in it. Read it before you publish
   it: it names your computers and the robot.
2. Open an issue with this file. Say what you did, what you expected and what happened. For a robot that moved wrongly, add the
   [recording](docs/how-to/recordings.md) of that minute.

Something about security goes [another way](SECURITY.md).

A board nobody has tried yet becomes "reported" when you run `tests/board/check.py` on it and send what it prints: [a new board](docs/how-to/new-board.md).

## Set up

On Linux, x86-64 or 64-bit ARM, without administrator rights. A C++20 compiler and Node.js 22 or newer come from your system.

```sh
tools/setup                # fetches Python 3.14, helpers of the compiler and packages into this folder
tools/setup --sandbox      # the same, and Ubuntu 26.04 with ROS 2 Lyrical for the ROS parts (about 3 GB)
tools/check                # the usual checks
tools/check all            # also the slow ones, the page in three browsers, the packages on every Python, and power cuts
tools/dev COMMAND          # runs a command with these tools
```

`tools/check python cpp page docs ros` runs only those named. `tools/check power`, on x86-64 only, [cuts the power](ARCHITECTURE.md#171-cutting-the-power) of an emulated computer; run it after a change of what is written to the card. Everything lies in this folder; to take it away, delete the folder.

`tools/dev python -m rospider_os.sim` starts the simulator from the source. It needs the compiled programs, which `tools/check python` makes.

## Tests do not measure the computer

A test runs on a laptop, on a small computer of GitHub and beside other work. None may fail because the computer is slow.

- **No upper limit on seconds that went by**, no factor for slow computers, no second try as a cure. A lower limit is fine: "not before 0.5 s" holds everywhere.
- **Cost is work, compared inside one run.** Count lines, messages, wake-ups or bytes, early and late or at two sizes: `test_a_plan_costs_the_same_however_long_the_robot_walks`. "Nothing is done" is proved by counting, too.
- **Behavior is what happened**, and in which order: which of two outcomes came, which reason was given, what was still open. Where the code takes a clock, turn it yourself.
- **Wait for a condition**, never for a number of seconds, with `until` (or `happens` beside asyncio) of `client/tests/patience.py`. To let a robot do something for a while, `pause` counts rounds of the guard.
- **To show that something does not happen**, let something happen that comes later in the same order, and see that the first did not.
- **One limit ends a hang**: `HANG` in the same file, 15 minutes for one wait, which judges nothing. No wait, process, request or socket has a limit of its own. Libraries hide some: give `httpx` and a WebSocket `HANG`, too.
- **Compare a rate with what was offered meanwhile**, and a delay with the rounds of the guard. On a computer that is late, these are late too.
- **A time that the robot must keep is measured on the robot**: `tests/board/check.py` and `tests/robot/key_to_servo.py`. Move it there and say so in [section 19](ARCHITECTURE.md#19-scenarios-and-result), so that the promise is not lost.

`tests/test_steady.py` refuses fixed sleeps, limits, deadlines and compared seconds in tests and their helpers, also in the programs that they hold as text. No comment switches it off. What may stay, as a stand-in that plays something slow, is a line with its reason in that file's `EXCEPTIONS`.

**The tests in Python run in simulated time** ([how](tests/simulated_time/README.md)): the clock stands still while any program works, and jumps ahead when all wait. So the real safety program is held to its deadlines in full, on any computer, and no failure is excused or repeated. The rules above still hold for tests in a browser, in C++ and in the ROS sandbox, which live in real time, and they keep the others readable.

## Change something

- [ARCHITECTURE.md](ARCHITECTURE.md) tells how the parts fit together: sections 1 to 6 in half an hour. A change that goes against it, or against a [decision](docs/decisions/README.md), begins with an issue.
- Take the smallest change that does the work.
- **Behavior and its document change together.** A new command or code block on a page is run by a test, or by you.
- **A fault is repaired where it starts**, with a test that fails without the repair. A check is never made weaker to let something pass.
- **Public names** are those of Python, ROS, web, tools, settings and codes. One that is new, changed or gone is named in backticks in [CHANGELOG.md](CHANGELOG.md). A test asks for it.
- Some files are made from the code and must be made again after a change. The tests say which, and with which command.
- **What touches `guard/` or `motion/`** needs a run on a real robot, on a stand, before a release: `tests/robot/joint_check.py` ([how](docs/how-to/first-start.md#check-all-joints-before-every-new-version)) for the servos, with the safety program stopped; then through the safety program `tests/robot/key_to_servo.py` ([how](docs/how-to/first-start.md#is-it-fast-enough)) and [section 5 of First start](docs/how-to/first-start.md#5-stand-up-still-on-the-stand). Say in the pull request whether you did that.
- Plain ASCII, American spelling. No names of persons, addresses of your network, or keys.
- Another robot needs [its files](docs/how-to/new-robot.md), and nothing in `guard/` when it has the same control board. How the feet step before a lie-down is worked out there, in `guard/core/way_down.cpp`, for legs with three joints like those of the ROSpider.
- Do not copy code or texts of a robot's maker. Facts you may use, with their source.

By sending a change you agree that it is published under the [Apache License 2.0](LICENSE). Kernel patches are under the GPL, version 2.
