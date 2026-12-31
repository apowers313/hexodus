# Changes

What changed for those who use the project: owners, and authors of programs. The names in backticks are public names.
A test compares them with the last release and asks for each that is new, changed or gone. A line with "to be removed"
marks what goes in the next minor release.

## Not released yet

The first release, 0.1.0.

- A safety program that checks every movement, stops the robot, and lets it lie down before servos get too hot or the battery is empty.
- Walking, a limb with gripper, and own gaits.
- A web page to drive, see and update the robot.
- Nothing has to be calibrated. A calibration on the page is there for repairs.
- A Python package, ROS 2 topics, services and actions, and tools for an AI assistant that must ask before it moves the robot.
- Camera, lidar, features computed on the graphics processor, recordings of every movement.
- Updates that go back by themselves when the new release does not work.
- A simulator that runs all of it on a laptop.
- A complete system for the Jetson Nano, made from files.
- The robot is switched off with its power switch, without a shutdown. [What a power cut can cost](docs/how-to/first-start.md#6-switch-it-off). On a Jetson Nano this needs a system built after 2026-12-31.
- A damaged calibration file no longer keeps the robot from moving; the system check names it.

Known limits:

- **One real robot has walked on the floor with it, for two minutes, on 2026-12-31:** ahead, back, to both sides and turning, on tiles, up to 0.15 m/s. Nearly all times and forces come from the simulator.
- **Never hold button K2 on the control board.** The board then moves the legs by itself. A stop, also one from button K1, is cleared on the page.
- Jetson Orin Nano and Raspberry Pi 5 were never tried. Linux on 64-bit ARM is not tested by the automatic checks.
- The project has no signing keys yet, so the page cannot install updates.
- A joint that is held while it swings by only a few degrees is not noticed.
- With a leg motor turned off, a foot that must stay down can still catch on the floor when the robot lies down after walking. It then stops with `joint_blocked`, except when heat or the battery is the reason.
- What else can go wrong: [SAFETY.md](SAFETY.md).
