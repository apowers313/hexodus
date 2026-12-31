# Changes

What changed for those who use the project: owners, and authors of programs. The names in backticks are public names.
A test compares them with the last release and asks for each that is new, changed or gone. A line with "to be removed"
marks what goes in the next minor release.

## Not released yet

The first release, 0.1.0.

- A safety program that checks every movement, stops the robot, and lets it lie down before servos get too hot or the battery is empty.
- Walking, a limb with gripper, and own gaits. Without other orders the limb is folded, with the camera level ahead.
- A web page to drive, see and update the robot.
- A robot that stands with nobody in control lies down after 60 seconds. `lie_down_after` in the owner's settings changes that: 10 to 600.
- A short melody before the robot lies down by itself, two notes before any other movement that the page did not ask for, and none for what the page asks. `sounds = false` in the owner's settings silences them.
- Nothing has to be calibrated. A calibration on the page is there for repairs.
- **Check servos** in the settings of the page: the robot tries all its servos by itself on the floor, legs and arm, and says for each whether it needs attention. It stores no correction. Never tried on a real robot.
- A wish may name one `leg`, which then moves alone while the others stand; own gaits see it as `Wish.leg`.
- A Python package, ROS 2 topics, services and actions, and tools for an AI assistant that must ask before it moves the robot.
- Camera, lidar, features computed on the graphics processor, recordings of every movement.
- Updates that go back by themselves when the new release does not work.
- A simulator that runs all of it on a laptop.
- A complete system for the Jetson Nano, made from files.

Known limits:

- **One real robot has walked on the floor with it, for two minutes, on 2026-12-31:** ahead, back, to both sides and turning, on tiles, up to 0.15 m/s. Nearly all times and forces come from the simulator.
- **Never hold button K2 on the control board.** The board then moves the legs by itself. A stop, also one from button K1, is cleared on the page.
- Jetson Orin Nano and Raspberry Pi 5 were never tried. Linux on 64-bit ARM is not tested by the automatic checks.
- The project has no signing keys yet, so the page cannot install updates.
- A joint that is held while it swings by only a few degrees is not noticed.
- With a leg motor turned off, a foot that must stay down can still catch on the floor when the robot lies down after walking. It then stops with `joint_blocked`, except when heat or the battery is the reason.
- What else can go wrong: [SAFETY.md](SAFETY.md).
