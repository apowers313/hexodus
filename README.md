# ROSpider OS

Open software for small walking robots, first for the ROSpider with a Jetson Nano: a safety program in C++, a gait,
a web page, Python programs, ROS 2, camera and lidar, updates that can go back, and a simulator for all of it.

It is young, and nobody has yet walked a real robot with it. Read [ARCHITECTURE.md](ARCHITECTURE.md) for how it works
and why.

## Working on it

On Linux, x86 or arm64, without root:

```sh
tools/setup                # fetches Python 3.14, compilers' helpers and packages into this folder
tools/setup --sandbox      # the same, and Ubuntu 26.04 with ROS 2 Lyrical for the ROS parts (about 3 GB)
tools/check                # every test and check; or some: tools/check python cpp page contracts docs ros
tools/dev COMMAND          # runs a command with these tools
```

A C++20 compiler and, for the page, Node.js 22 or newer come from your system.

License: [Apache 2.0](LICENSE). Two headers from others are in [third_party](third_party/README.md).
