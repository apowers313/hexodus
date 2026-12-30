# Changes

What changed for those who use the project: owners, and authors of programs. The names in backticks are public names.
A test compares them with the last release and asks for each that is new, changed or gone. A line with "to be removed"
marks what goes in the next minor release.

## Not released yet

The first release, 0.1.0.

- A safety program that checks every movement, stops the robot, and lets it lie down before servos get too hot or the battery is empty.
- Walking, a limb with gripper, and own gaits.
- A web page to drive, see, calibrate and update the robot.
- A Python package, ROS 2 topics, services and actions, and tools for an AI assistant that must ask before it moves the robot.
- Camera, lidar, features computed on the graphics processor, recordings of every movement.
- Updates that go back by themselves when the new release does not work.
- A simulator that runs all of it on a laptop.
- A complete system for the Jetson Nano, made from files.

Known limits:

- **No real robot has walked with it, and it has not moved a servo.** Times and forces come from the simulator.
- Jetson Orin Nano and Raspberry Pi 5 were never tried. Linux on 64-bit ARM is not tested by the automatic checks.
- The project has no signing keys yet, so the page cannot install updates.
- A joint that is held while it swings by only a few degrees is not noticed.
- Rarely, when the robot lies down after walking, two opposite feet catch on the floor and carry all its weight. A knee then cannot follow, and the robot stops with `joint_blocked`. Seen in the simulator.
- When the robot lies down, its limb may sink in front of the lidar, and standing up does not lift it. Move the limb first if your program uses the lidar.
- What else can go wrong: [SAFETY.md](SAFETY.md).
