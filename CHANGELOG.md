# Changes

What changed for those who use the project: owners, and authors of programs. The names in backticks are public names.
A test compares them with the last release and asks for each that is new, changed or gone. A line with "to be removed"
marks what goes in the next minor release.

## Not released yet

The first release, 0.1.0.

- A safety program that checks every movement, stops the robot, and lets it lie down before servos get too hot or the battery is empty.
- Walking, an arm with gripper, and own gaits.
- A web page to drive, see and update the robot.
  - **Drive** has walking, body and arm side by side, each control with its key, and several work together. A short press is one small step.
  - Stored positions of the arm and the gripper go there after one click. The hand moves out, in, up and down, and stops before it hits a leg, the body, the lidar or the floor.
  - Hand, body and walking can also be dragged in the pictures. Space is STOP while the robot moves, like Esc.
  - Video and lidar come back by themselves after a gap in the Wi-Fi or in the camera. "Lidar isn't sending data" appears only when the robot says so.
  - Home shows the temperature of every servo in color, under **Temperatures**.
  - **Take picture** gives a file in the downloads of the browser. A click on a servo in the drawing selects that servo. Back leaves **Legs** at once.
  - Its address is the name of the robot alone: `robot-7f3a.local`. The address with `:8443` still works. A robot with an older system on its card keeps that one.
  - It can be installed as an app from Chrome, Edge and Safari, and from Firefox on Windows. **Settings** shows how.
  - While the robot is off, the page opens in a browser that knows it, says so, and goes on by itself.
  - Display and system check say when another computer in the network has the same name.
  - The part with the gripper is called the arm. Names in programs stay: `limb_yaw`, `rest_limb`, `limb_controller/follow_joint_trajectory`.
- Nothing has to be calibrated. **Set level** on the page is there for repairs. It replaced a calibration by hand: `JointCalibration`, `Calibration.joints` and `JointInfo.zero` are gone.
- Short beeps before the robot moves without an order from the page, and none for what the page asks. `sounds = false` in the owner's settings silences them.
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
