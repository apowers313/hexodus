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
tools/check all            # also the slow ones, the page in three browsers and the packages on every Python
tools/dev COMMAND          # runs a command with these tools
```

`tools/check python cpp page docs ros` runs only those named. Everything lies in this folder; to take it away, delete the folder.

`tools/dev python -m rospider_os.sim` starts the simulator from the source. It needs the compiled programs, which `tools/check python` makes.

## Change something

- [ARCHITECTURE.md](ARCHITECTURE.md) tells how the parts fit together: sections 1 to 6 in half an hour. A change that goes against it, or against a [decision](docs/decisions/README.md), begins with an issue.
- Take the smallest change that does the work.
- **Behavior and its document change together.** A new command or code block on a page is run by a test, or by you.
- **A fault is repaired where it starts**, with a test that fails without the repair. A check is never made weaker to let something pass.
- **Public names** are those of Python, ROS, web, tools, settings and codes. One that is new, changed or gone is named in backticks in [CHANGELOG.md](CHANGELOG.md). A test asks for it.
- Some files are made from the code and must be made again after a change. The tests say which, and with which command.
- **What touches `guard/` or `motion/`** needs a run on a real robot, on a stand, before a release: `tests/robot/joint_check.py` ([how](docs/how-to/first-start.md#check-all-joints-before-every-new-version)). Say in the pull request whether you did that.
- Plain ASCII, American spelling. No names of persons, addresses of your network, or keys.
- Do not copy code or texts of a robot's maker. Facts you may use, with their source.

By sending a change you agree that it is published under the [Apache License 2.0](LICENSE). Kernel patches are under the GPL, version 2.
