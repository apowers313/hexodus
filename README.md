<picture>
    <source media="(prefers-color-scheme: dark)" srcset="brand/logo/lockup/horizontal/svg/color-on-dark/hexodus-lockup-color-on-dark.svg">
    <img src="brand/logo/lockup/horizontal/svg/color-on-light/hexodus-lockup-color-on-light.svg" alt="Hexodus" width="320">
</picture>

# ROSpider OS

Free software that walks a small six-legged robot, shows what its camera and lidar see, and lets your own programs drive it.
It has a web page, a Python package, ROS 2, tools for an AI assistant, and a simulator, so that you can try all of it without a robot.

![The page while the simulated robot walks: camera picture, lidar map, the robot from the side, and the controls with their keys](docs/images/drive.png)

*The page, with the simulated robot walking.*

**This is an unofficial project. It is not made, checked or supported by Hiwonder.** ROSpider is the name of a robot that Hiwonder
makes and sells. This software replaces the software that comes with it.

**It is young.** **One real robot has walked on the floor with it, for two minutes, on 2026-12-31:** ahead, back, to both sides and turning, on tiles, up to 0.15 m/s. Nearly everything about walking was tried in
the simulator only. Read [SAFETY.md](SAFETY.md) before you let it near a robot.

## Start in five minutes, without a robot

You need Linux with git, curl, Python 3.12, 3.13 or 3.14, a C++20 compiler and Node.js 22 or newer. On Ubuntu 24.04 or newer,
`sudo apt install git curl g++ python3-venv` brings all but [Node.js](https://nodejs.org), which is too old in Ubuntu 24.04. Then:

```sh
git clone https://github.com/apowers313/rospider-os
cd rospider-os
tools/setup
tools/wheels
python3 -m venv ~/rospider
~/rospider/bin/pip install "$(ls dist/rospider_os-*.whl)[sim]" dist/rospider_client-*.whl
~/rospider/bin/python -m rospider_os.sim
```

`tools/setup` and `tools/wheels` fetch the tools into this folder and make the packages, because there are none to download yet.
The last line starts the robot and prints the address of the page and its password. Open the page, sign in, and hold the
button **Hold to stand up** until the robot stands. Then choose **Drive** and hold the key W.

[First walk in the simulator](docs/tutorials/simulator.md) goes on from here.

## With a robot

| Computer in the robot | State |
|---|---|
| [NVIDIA Jetson Nano](boards/jetson-nano/README.md), 4 GB | Runs in a real robot: page, camera, lidar, graphics processor, servos. It walked on the floor on 2026-12-31 |
| [NVIDIA Jetson Orin Nano](boards/jetson-orin/README.md) | Never tried |
| [Raspberry Pi 5](boards/raspberry-pi/README.md) | Never tried |
| [Laptop](boards/laptop/README.md), for the simulator | Used for every test, on x86-64. On 64-bit ARM it is not tested |

The way: [put it on a Jetson Nano](docs/how-to/jetson-nano.md), then [first start](docs/how-to/first-start.md).
The robot's old software stays on its old memory card.

## Where to read on

| You want to | Read |
|---|---|
| learn it step by step, or look something up | [the documentation](docs/README.md) |
| know how it works, and why | [ARCHITECTURE.md](ARCHITECTURE.md) |
| know what can go wrong with a real robot | [SAFETY.md](SAFETY.md) |
| report a security problem | [SECURITY.md](SECURITY.md) |
| change something | [CONTRIBUTING.md](CONTRIBUTING.md) |
| see what is new | [CHANGELOG.md](CHANGELOG.md) |

License: [Apache 2.0](LICENSE). Two headers from others are in [third_party](third_party/README.md), and the kernel patches for the
Nano are under the [GPL, version 2](boards/jetson-nano/kernel/COPYING).
