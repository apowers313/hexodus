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
- The charge of the battery in percent, the strength of the Wi-Fi and the tilt of the body on every screen of the page, and a screen with all sensors. For programs: `charge` of `Battery`, `bars` of `NetworkInfo`, `Computer` with `computer()`, and the topic `imu/data`. [Which value is where](docs/reference/sensors.md).
- A text of your own on the small display: `display()`, `POST display` (`DisplayText`), or the page.
- A Python package, ROS 2 topics, services and actions, and tools for an AI assistant that must ask before it moves the robot.
- Camera, lidar, features computed on the graphics processor, recordings of every movement.
- Meters for finding a fault: processor, memory, GPU, temperatures, supply, card, network, sensors, lost answers of each servo (`lost`) and all programs, on the page, as `GET meters`, `Robot.meters`, `get_meters`, and as `computer` in the ROS diagnostics.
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
