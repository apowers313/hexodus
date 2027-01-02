# Changes

What changed for those who use the project: owners, and authors of programs. The website shows the newest part under **Settings**, **System**. The names in backticks are public names.
A test compares them with the last release and asks for each that is new, changed or gone. A line with "to be removed"
marks what goes in the next minor release.

## Not released yet

The first public version. It replaces the software of a Hiwonder ROSpider with a Jetson Nano. The robot's old software stays on its old memory card.

What you can do:

- The names on the robot are Hexodus too: its folders, such as `/etc/hexodus` and that of `Motion.program`, its units and programs, such as `hexodus-guard`, the account `hexodus-assistant`, and the files of a release. The package of the robot's own programs, `rospider_os`, is `hexodus_robot`: the simulator starts with `python -m hexodus_robot.sim`. On your computer the library reads key and certificate from `~/.config/hexodus`, no longer from `~/.config/rospider`: move the two files there. In `hexodus_compute.h` every name begins with `hexodus_compute_` or `HEXODUS_COMPUTE_`, no longer with `rc_` or `RC_`; what does the work is unchanged. Recordings name the format under `hexodus` and the pictures `hexodus.SensorItem`; those from before are still played. A robot takes this version only as a whole new system, not as an update: `host/install` refuses a system that has the old names. Gaits and programs of your own that import the old packages are carried over unchanged and need the new names.
- Set the robot up in a browser, over a Wi-Fi that it opens itself or over a network cable.
- Drive it from a computer, tablet or phone, with joysticks or keys, while you see its camera and a map of what its lidar measures. Joysticks are faster the farther you push them.
- Move its arm and gripper, and pick things up from the floor with one button that you hold.
- Take photos and videos, and record everything that the robot sees, feels and does in one file, to look at it later or to play it as if it were the robot.
- See every servo, sensor and fault, with what to do about it, and download the logs.
- Let it walk a distance or turn by an angle: it measures its way with the lidar.
- Write your own programs in Python or ROS 2, on the robot or on your computer, make your own gait, and let an AI assistant look and, when you allow it, walk.
- Try all of it without a robot, in the simulator.

What keeps it safe:

- STOP on every screen, which stays until somebody clears it.
- A safety program that checks every movement, whoever orders it. It keeps the arm away from legs and body, stops when a leg is blocked or the robot tilts, and lies down before servos get too hot or the battery is empty.
- The robot lies down when nobody has been in control for a minute.
- Updates are taken only when GitHub built and signed them for this project. One that does not work is taken back by itself.
- Nothing has to be shut down: lay the robot down and turn its power switch off. After a power cut the card is checked and repaired at the next start.

Known limits:

- One real robot has walked with this software, for a few minutes, up to 0.15 m/s, and with an earlier version than this one. Picking up, recording everything, shutting down from the website and the repair of the card have run only in the simulator or in tests.
- STOP is not an emergency stop. Only the power switch is, and then the robot drops.
- Never hold button K2 on the control board: the board then moves the legs by itself.
- The robot does not see stairs, table edges or low things, and does not avoid anything by itself.
- The camera needs a library from its maker, which you download yourself.
- Other computers than the Jetson Nano in the robot were never tried.
