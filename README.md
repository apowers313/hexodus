<picture>
    <source media="(prefers-color-scheme: dark)" srcset="brand/logo/lockup/horizontal/svg/color-on-dark/hexodus-lockup-color-on-dark.svg">
    <img src="brand/logo/lockup/horizontal/svg/color-on-light/hexodus-lockup-color-on-light.svg" alt="Hexodus" width="320">
</picture>

# Hexodus

Free software for the ROSpider, a small six-legged robot with an arm. It walks the robot, shows what its camera and lidar see, and lets your own programs drive it.
You drive it in a browser on a computer, tablet or phone. For programs there are a Python package, ROS 2 and tools for an AI assistant. A simulator lets you try all of it without a robot.

![Home while the robot walks ahead: the camera picture fills the screen, and over it lie a lidar map, a drawing of the robot, four joysticks, a row of signs and the red button STOP](docs/images/home.png)

*The website, with the made-up robot and room that the project uses for its tests.*

**This is an unofficial project. It is not made, checked or supported by Hiwonder.** ROSpider is the name of a robot that Hiwonder
makes and sells. This software replaces the software that comes with it.

**It is young.** One real robot has walked on the floor with it, for a few minutes on two days, up to 0.15 m/s, and with an earlier version than this one. Newer parts, such as picking things up, have run only in
the simulator. Read [SAFETY.md](SAFETY.md) before you let it near a robot.

## With a robot

You need a ROSpider with a Jetson Nano, a new memory card, and a computer that can write it. The robot's old software stays on its old card.

1. Read [SAFETY.md](SAFETY.md).
2. [Make the memory card](docs/how-to/jetson-nano.md).
3. [First start](docs/how-to/first-start.md): from the power switch to the first steps.
4. [Drive, pick something up, take photos](docs/how-to/drive.md).

Later: [update the robot](docs/how-to/update.md), and [when something does not work](docs/how-to/trouble.md).

| Computer in the robot | State |
|---|---|
| [NVIDIA Jetson Nano](boards/jetson-nano/README.md), 4 GB | Runs in a real robot: website, camera, lidar, graphics processor, servos |
| [NVIDIA Jetson Orin Nano](boards/jetson-orin/README.md) | Never tried |
| [Raspberry Pi 5](boards/raspberry-pi/README.md) | Never tried |
| [Laptop](boards/laptop/README.md), for the simulator | Used for every test, on x86-64. On 64-bit ARM it is not tested |

## Start in five minutes, without a robot

You need Linux with git, curl, Python 3.12, 3.13 or 3.14, a C++20 compiler and Node.js 22 or newer. On Ubuntu 24.04 or newer,
`sudo apt install git curl g++ python3-venv` brings all but [Node.js](https://nodejs.org), which is too old in Ubuntu 24.04. Then:

```sh
git clone https://github.com/apowers313/hexodus hexodus-source
cd hexodus-source
tools/setup
tools/wheels
python3 -m venv ~/hexodus
~/hexodus/bin/pip install "$(ls dist/hexodus_robot-*.whl)[sim]" dist/hexodus-*.whl
~/hexodus/bin/python -m hexodus_robot.sim
```

`tools/setup` and `tools/wheels` fetch the tools into this folder and make the packages, because they are not on the public Python index.
The last line starts the robot and prints the address of the page and its password. Open the page, sign in, and press
**Stand up**, the first sign in the row at the bottom. When the robot stands, hold the key W.

[First walk in the simulator](docs/tutorials/simulator.md) goes on from here.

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
