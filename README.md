# ROSpider OS

Open software for small walking robots, first for the ROSpider with a Jetson Nano: a safety program in C++, a gait,
a web page, Python programs, ROS 2, camera and lidar, updates that can go back, and a simulator for all of it.

It is young, and nobody has yet walked a real robot with it. Read [ARCHITECTURE.md](ARCHITECTURE.md) for how it works
and why.

## Try it without a robot

On Linux, x86 or arm64, with a C++20 compiler and Node.js 22 or newer from your system. There is no package to download
yet, so make it from this folder; then install it as any other, for Python 3.12, 3.13 or 3.14:

```sh
tools/setup
tools/wheels
python3 -m venv ~/rospider
~/rospider/bin/pip install "$(ls dist/rospider_os-*.whl)[sim]" dist/rospider_client-*.whl
~/rospider/bin/python -m rospider_os.sim
```

It prints the address of the page with its password, and two lines that begin with `export`. Open the page, sign in, and
let the robot stand up and walk. To drive it from Python, paste the two lines into a second terminal and run

```sh
~/rospider/bin/python client/examples/first_ten_lines.py
```

[The simulator](src/rospider_os/sim/README.md) has more: faults, own gaits, other robots. [The client](client/README.md)
tells what a program can do, and [client/examples](client/examples) holds complete programs, up to an own gait.

## Working on it

On Linux, x86 or arm64, without root:

```sh
tools/setup                # fetches Python 3.14, compilers' helpers and packages into this folder
tools/setup --sandbox      # the same, and Ubuntu 26.04 with ROS 2 Lyrical for the ROS parts (about 3 GB)
tools/check                # the usual tests; or some: tools/check python cpp page contracts docs ros
tools/check all            # also the slow ones, the page in three browsers and the packages on every Python
tools/dev COMMAND          # runs a command with these tools
```

A C++20 compiler and, for the page, Node.js 22 or newer come from your system.

License: [Apache 2.0](LICENSE). Two headers from others are in [third_party](third_party/README.md).
