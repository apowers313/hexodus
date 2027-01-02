# Documentation

## Your robot, step by step

For somebody who has a ROSpider and is new to all of this. Follow them in this order:

1. [Safety](../SAFETY.md)
2. [Make the memory card](how-to/jetson-nano.md), and add the camera
3. [First start](how-to/first-start.md): set it up in a browser, stand up, walk, switch off
4. [Drive, pick something up, take photos](how-to/drive.md)
5. [Update the robot](how-to/update.md)
6. [When something does not work](how-to/trouble.md)

## Tutorials: learn by doing

None of the four needs a robot.

1. [First walk in the simulator](tutorials/simulator.md)
2. [First program in Python](tutorials/python.md)
3. [First ROS 2 program](tutorials/ros.md)
4. [Your own gait](tutorials/own-gait.md)

## How to

| With the robot | |
|---|---|
| [What its chimes mean, and other ones](how-to/sounds.md) | also turn one off |
| [The setup file](how-to/setup-file.md) | SSH keys, several robots, certificate, a forgotten password, a lost laptop |
| [Connect an assistant](how-to/assistant.md) | an AI that sees, and may move the robot when you allow it |
| [Start your own program with the robot](how-to/own-program.md) | Python or ROS 2, also a changed file of ours |
| [Read the recordings](how-to/recordings.md) | what happened before a fall; record everything, and play it as if it were the robot |
| [Replace a servo, or start again on a new card](how-to/repair.md) | also check the servos, and save your own files |

| Extend it | |
|---|---|
| [Your own code on the GPU](how-to/own-gpu-code.md) | |
| [A new sensor](how-to/new-sensor.md) | |
| [A new computer board](how-to/new-board.md) | |
| [A new robot](how-to/new-robot.md) | |

| Maintain it | |
|---|---|
| [Put a release on the robot over SSH](how-to/own-release.md) | |
| [Update the kernel of the Nano](how-to/kernel.md) | |
| [Check a new version on a real robot](how-to/check-on-the-robot.md) | on a stand, before it walks |
| [Make a release](how-to/release.md) | |
| [What is left for later](later.md) | put off on purpose, by topic |

## Look up

| | |
|---|---|
| Python | [`hexodus`](interfaces/hexodus/__init__.pyi) for programs, [`hexodus.aio`](interfaces/hexodus/aio.pyi) for those with an event loop, [`hexodus_robot.motion`](interfaces/hexodus_motion/__init__.pyi) for gaits, [15 examples](../client/examples) |
| [ROS 2](reference/ros.md) | topics, services, actions |
| [Sensors, display, lights, buttons](reference/sensors.md) | what the robot has, and where to read it |
| [Web interface](reference/web.md) | for programs in other languages |
| [Tools of the assistant](reference/assistant-tools.md) | |
| [Settings](reference/settings.md) | what `/etc/hexodus/robot.toml` may hold |
| [Setup file](reference/setup-file.md) | what `setup.toml` on the memory card may hold |
| [Codes](reference/codes.md) | errors, reasons, warnings, events |
| [The simulator](../src/hexodus_robot/sim/README.md) | options, faults, use in tests |

## Understand

[ARCHITECTURE.md](../ARCHITECTURE.md) tells how the parts work together. Short [decision records](decisions/README.md) tell why it is so
and what was rejected. [Requirements](requirements.md) and the [design of the page](page-design.md) came first.
