# Changes

What changed for those who use the project: owners, and authors of programs. The names in backticks are public names.
A test compares them with the last release and asks for each that is new, changed or gone. A line with "to be removed"
marks what goes in the next minor release.

## Not released yet

The first release, 0.1.0.

- The project is called Hexodus. Before, it was ROSpider OS. The Python library for your programs, `rospider_client`, is now `hexodus`: `from hexodus import Robot`, and `pip install` takes the wheel `hexodus`. `rospider_bridge` is `hexodus_bridge`, `rospider_msgs`, with the types of `control_state` and `take_control`, is `hexodus_msgs`, `rospider_compute.h` is `hexodus_compute.h`, and the variables `ROSPIDER_KEY`, `ROSPIDER_ADDRESS` and the like are `HEXODUS_KEY`, `HEXODUS_ADDRESS` and the like. Names on the robot, and `rospider_os`, stay for now. Programs of your own that import the old packages or read the old variables need the new names.
- A safety program that checks every movement, stops the robot, and lets it lie down before servos get too hot or the battery is empty.
- The project has a logo: a hexagon with an arrow leaving it. The page shows it in the browser tab and as the icon of the installed app. [The logo files and how to use them](brand/README.md).
- A new robot is set up in a browser, without a file: over a cable with the code on its display, or over a Wi-Fi that the robot opens itself. [First start](docs/how-to/first-start.md). The page tells why a Wi-Fi could not be joined, and **Settings**, **System** joins another one later; the robot keeps that one once you have opened the page through it, and until then switching it off and on brings back the earlier one. For programs: `GET setup`, `POST setup`, `GET wifi`, `POST wifi`, `SessionInfo.setup`, `SetUp`, `SetupInfo`, `WifiNetwork`, `WifiList`, `JoinWifi`, `NetworkInfo.can_join`, `WifiList.kept_when_opened`, and the errors `wifi_wrong_password`, `wifi_not_found`, `wifi_no_address` and `wifi_failed`. This needs a new host system; an older one goes on as before.
- In the setup file `page_password` is now `sign_in_password`, and `page = false` is `web_server = false`. The page is always there, locked until it has a password. The old names still work. The display and `result.txt` name the reason of a mistake, and a Wi-Fi that failed.
- Walking, an arm with gripper, and own gaits. Without other orders the arm is folded, with the camera level ahead. The gripper moves only by an order for the gripper: when a thing slips out, the jaws stay where they are.
- The gripper opens to 41 degrees at most, "100% open". Beyond 48 degrees the gears of its two fingers can part. One that is found farther open can always be closed.
- No order brings the arm into a leg, the body or the lidar, whoever gives it: page, Python, ROS, the assistant or an own gait. The answer is `own_body` with the part. Two things always go: lying down, and standing up with an arm that sank onto the robot while its motors were off. Both fold it.
- The robot knows its true size: the shapes in `robot.urdf` enclose every part, also the boards and the hood above the top plate, the servos and the camera. Before, some parts stood up to 43 mm out of them, and the arm could touch them. Orders that bring the arm so near are now refused with `own_body`. The jaws of the drawing meet when closed and stand 54 mm apart when open, on two links each: `gripper_left_bar_link` and `gripper_right_bar_link` with the joints `gripper_left_bar` and `gripper_right_bar` are new.
- Nobody needs to put the robot's limbs in place by hand. **Stand up**, `stand()` of a program and **Check servos** begin wherever legs and arm lie: the robot first raises and folds its arm and draws in its legs, as slowly as when it lies down, then goes on. Leave room above it. No joint that lies elsewhere keeps the robot from anything: not from turning on its motors, standing up, moving its arm, walking or lying down. What is beyond its range, in the way of the legs or off the floor comes back first, slowly, and the order follows. A joint that you push while the robot stands stays where you leave it (`joint_pushed`) and stops nothing; a short knock does not stop a walk. **Check servos** can begin with a robot that stands: it lies down first. Stop works throughout, and a robot that stands does not sink for it. For own robots: compile `robot.toml` again after a change of `robot.urdf`; `robot.json` now has its shapes.
- A web page to drive, see and update the robot. Its drawings show every servo where it is, with its number.
  - **Home** is the screen for driving: the camera picture over the whole window, and over it a map, the robot in three dimensions and the controls. It takes the place of the earlier Home and of **Drive**, whose address leads there. Map and robot can be closed, resized and moved to the other corner. The nearest object is marked on the map with its distance. On an upright phone a second **STOP** stands between the joysticks.
  - Four joysticks: the large pair walks, turns and raises the body, the small pair moves the arm and the gripper, all at once with four fingers, with the mouse too. A touch alone moves nothing; pushed farther is faster. Choose **Keyboard** for walking, body and arm side by side, each control with its key. The keys work with the joysticks too. A short press is one small step.
  - **Lying / Standing** is one switch: slide its knob all the way. It replaces the two buttons that were held. Enter asks first.
  - The speed is a slider. A higher speed chosen during a walk counts from the next push, a lower one at once.
  - **Settings**, **This device** chooses what Home shows first, puts the walk joystick at the right, or hides those of the arm. The switch for the keys is gone.
  - To take something from the floor: **Reach down**, a new stored position (`reach_down`, key =), brings the hand over the floor and opens the gripper. Then the small joysticks lead it: the right one also opens and closes the gripper. Two lines in the camera picture show where the jaws will come down, and nothing covers them.
  - Stored positions of the arm and the gripper go there after one click. The hand moves out, in, up and down, and stops before it hits a leg, the body, the lidar or the floor. Camera and open jaws count too, also while the legs walk. With the hand low under a strongly tilted body the robot walks only after the hand is raised.
  - The hand can be led by its handle, and a drag on the map walks. Space is STOP while the robot moves, like Esc. Both also stop it whenever a program, the assistant or another computer is in control, even while it pauses.
  - **Clear stop** is in sight on every screen as long as the robot is stopped, also after a reload, at the left end of the line under the bar. It does nothing in its first second, so that a second hurried press on STOP clears nothing. Where it has to wait it is dimmed, and a press on it says what to do first. What else can be done is under **Details**.
  - A short gap in the Wi-Fi does not take control away. The robot still comes to rest within half a second when it hears nothing; the next press moves it again. A page loses control after 3 seconds without a message, a program at once, as before.
  - **Signal** in the bar is the worse of the strength of the Wi-Fi and of the latency; a click says which. A caution appears only when driving suffers: when answers usually take more than 500 ms, or when nothing arrives for half a second twice within half a minute. A single late answer and a busy browser do not count.
  - The bar shows the warmest servo, measured by its own limit, or the count of active faults, which opens them. While the connection is lost it shows no old reading, but how long ago the last one came.
  - **Menu** opens the list of all screens. In a wide window the list stands beside the screen, except on **Home**, and can be hidden. It marks the part that has a fault and says when an update is there.
  - **Servos** is one screen for all 24: the robot in three dimensions with every servo in the color of its temperature, tables with temperature, angle, voltage or timeouts, and one servo in detail. A round handle beside the gripper leads the hand; the arm stops when you let go, and a sentence says why it goes no farther. The keys of the arm are on **Home**.
  - **Sensors** is one screen with the robot's computer as a section: what is compared stands in tables, and all of them are open. The temperature of the computer names its warmest zone, on a scale with the points where it slows down and switches off. The text for the small display is under **Settings**, **Robot**.
  - **Logs** is one list of faults, stops, movements and events, with a filter for each. It opens on the active faults when there are any, and says what the robot did and what to do. Addresses of the earlier screens lead to the new ones.
  - Video and lidar come back by themselves after a gap in the Wi-Fi or in the camera. "Lidar: no data" appears only when the robot says so.
  - The line in the camera picture and on the map shows where the robot will really be in 3 seconds, or after its steps, to scale. Programs read the speed that the gait walks at in `State.walking`, `Walking`.
  - Every temperature has a color that says how near its part is to its own highest temperature: blue at half of it or colder, purple between, red at it. So 60 C is cool for the computer, which bears 102 C, and hot for a servo at the end of the arm, which bears 65 C. Home and **Servos** show the robot with the color of every servo.
  - When the robot cannot be driven, the one action that works now stands on **Home** above the switch. A click on the state says what it means.
  - **Camera** shows the whole picture, with its controls beside it, also on a phone held sideways. **Take photo** and **Record video** are there and on **Home**; there also with the choices Until stopped, 1, 5 or 30 min.
  - **Media** is a grid of small pictures or a list, with the chosen one beside it, or over it on a phone. It renews itself, so a photo taken elsewhere appears without a reload.
  - A photo or video has its own address: reload and bookmarks show it again. An address that names nothing says so.
  - The robot in three dimensions stands as its joints are measured and moves as smoothly as the robot, to be turned with the mouse or a finger. Every visible part has its true size and place, and each of the 24 servos is a part of its own. For programs: `GET robot/model`.
  - Back leaves **Servos** at once, however many servos were looked at.
  - Before the first warning of the browser it says what to press in this browser, not in every one, and offers the robot's number for a computer on which the name does not open.
  - Its address is the name of the robot alone: `robot-7f3a.local`. The address with `:8443` still works. A robot with an older system on its card keeps that one.
  - It can be installed as an app from Chrome, Edge and Safari, and from Firefox on Windows. **Settings** shows how.
  - While the robot is off, the page opens in a browser that knows it, says so, and goes on by itself.
  - It says "Motors off" only when they are off, also of a robot that was stopped while it stood up. When the robot stops or lies down by itself, the page says why and what to do, and the reason stays in sight.
  - On a touch screen several fingers work at once: each control follows its own finger, and STOP, **Clear stop** and every other button work beside a control that is held. Two fingers no longer enlarge the page.
  - What was held when the robot was stopped, or when control or the connection was lost, does nothing afterward until it is pressed anew. So **Clear stop** never starts a motion.
  - A phone keeps its screen on while its page is in control, and nothing lies under its notch or home bar.
  - Lists and tables of the page are one line a row, so much more is in sight at once; under a finger every row and button is 44 pixels high. Safety rules and the settings file are tables. A press anywhere on the row of a switch turns it. What is dangerous, such as **Delete...**, stands at the far end of its row.
  - The light buttons (gripper, stored positions, **Level**) begin with the press, as their keys do.
  - **Settings** has six groups: **This device**, **Robot**, **Safety**, **System**, **Security** and **Maintenance**. On a narrow screen it is a list of the six, each with a line of its state. Addresses of the earlier sections lead there. What cannot be done now stays in its place, dimmed, and a press says why.
  - Larger text set in the browser makes the text of the page larger, and its rows, buttons and the top bar grow with it. **Text size** under **This device** does it for the page alone. **Keep screen awake** is a choice there, too.
  - The texts are shorter and use one name for one thing: IMU, latency, application key, "not responding". The sentences behind the codes of errors, reasons and warnings, which programs and the assistant receive too, are reworded with them; the codes are the same.
  - A silent lidar or camera stays a fault on every screen until it sends again.
  - Two computers of one kind get two names: "Linux PC" and "Linux PC 2".
  - Display and system check say when another computer in the network has the same name.
  - The part with the gripper is called the arm. Names in programs stay: `limb_yaw`, `rest_limb`, `limb_controller/follow_joint_trajectory`.
- A robot with a servo that does not answer stops, lies down once and lets go. You can also ask it to lie down. A calibration of the tilt sensor that was not taken at rest is refused.
- Nothing has to be calibrated. **Calibrate IMU** on the page is there for repairs. It replaced a calibration by hand: `JointCalibration`, `Calibration.joints` and `JointInfo.zero` are gone.
- A robot that stands with nobody in control lies down after 60 seconds. Set another time under **Settings**, **Robot**, or as `lie_down_after` in the owner's settings: 10 to 600. What is set on the page counts at once.
- The robot warns when its battery is below 10 percent. Set another percentage under **Settings**, **Robot**, or as `battery_warning` in the owner's settings: 5 to 50. When it refuses to walk and lies down for its battery does not change with it.
- Six chimes, one for each situation: ready after switching on, lies down to sleep, about to move, battery low, has to lie down now, something is wrong. What the page asks for stays silent. [What they mean](docs/how-to/sounds.md).
  - Change each one or turn it off, under **Settings**, **Robot**, or in the table `[chimes]` of the owner's settings: `ready`, `sleep`, `about_to_move`, `battery_low`, `must_lie_down`, `something_wrong`. `sounds = false` silences all. What is changed on the page counts at once.
  - For programs that speak to the web server as a page does: `GET chimes`, `POST chimes`, `POST chimes/check`, `POST chimes/play`, with `Chime`, `Chimes`, `ChimeRow`, `ChimeText`, `LibraryChime`, `SetChime`, and `ignored` of `SettingsReport`.
- The charge of the battery in percent, the strength of the Wi-Fi on every screen of the page, and a screen with all sensors. For programs: `charge` of `Battery`, `bars` of `NetworkInfo`, `Computer` with `computer()`, and the topic `imu/data`. [Which value is where](docs/reference/sensors.md).
- Photos and videos are kept on the robot. The page takes them, shows them in one list, plays, downloads and deletes them; programs and the assistant can take them too. A video lasts as long as you choose, or until you end it, and goes on when the page is closed. Pictures that an earlier version kept in the browser no longer appear.
- Application keys: your programs on another computer each get a key of their own, with a name, under **Settings**, **Security**. The list says when each was made and last used. Deleting a key ends the connections of its programs at once. The one key of an earlier version goes on working, as "Programs". For programs that speak to the web server as a page does: `GET application-keys`, `POST application-keys`, `POST application-keys/{key}`, `DELETE application-keys/{key}`, with `ApplicationKey`, `ApplicationKeys`, `NewApplicationKey` and `ApplicationKeyMade`.
- The measurements of a sensor say how often its connection had to be made again: `SensorMeters.reconnects`.
- A text of your own on the small display: `display()`, `POST display` (`DisplayText`), or the page.
- Walk a distance, turn by an angle or walk a number of steps: `walk` with `meters`, `radians` or `steps`, the ROS action `walk` (`Walk`), and `move` of the assistant with `meters`, `degrees` or `steps`. The answer is calculated from the legs: a foot that slips is not noticed.
  - A walk that ends early says how far it came: `moved` of `RobotError`. When the gait cannot go on, the code is `walk_ended`.
  - A walk can name its gait: `wave` has one foot in the air at a time, `ripple` two, `tripod` three. Python: `gait` of `Control.walk` and `Control.drive`, with `Description.gaits` and `Gait`; ROS: `gait` of the action `Walk` and the parameter `gait` for `cmd_vel`; the assistant: `gait` of `move`; messages: `gait` of a wish and `gaits` in `GET robot` (`GaitInfo`). One that is too slow for the speed walks slower and says so. Without a name the robot chooses as before.
  - For programs that send messages themselves: `until` (`Until`) of a wish, `walked` (`Walked`) in the state. For own gaits: `coasts` and `steps` of `Plan`.
- **Check servos** in the settings of the page: the robot tries all its servos by itself on the floor, legs and arm, and says for each, live, whether it passed or failed. While its page is not in front it pauses, for up to a minute. It stores no correction. Never tried on a real robot.
- A wish may name one `leg`, which then moves alone while the others stand; own gaits see it as `Wish.leg`.
- A Python package, ROS 2 topics, services and actions, and tools for an AI assistant that must ask before it moves the robot.
- Camera, lidar, features computed on the graphics processor, recordings of every movement.
- The nearest thing that the lidar sees, on the page and as `Scan.nearest`, is no longer a leg of the robot itself.
- Meters for finding a fault: processor, memory, GPU, temperatures, supply, card, network, sensors, lost answers of each servo (`lost`) and all programs, on the page, as `GET meters`, `Robot.meters`, `get_meters`, and as `computer` in the ROS diagnostics.
- An arm joint that somebody pushed far out while its motor was off no longer stops the robot after the motors are turned on. Its servo runs back to the limit that it has stored, by itself and fast, and the guard now expects it there. For programs that send messages themselves: `stored_limits` in the answer to `hello` and in the event `offsets`.
- A knee may be calibrated with its horn on the next tooth (14.4 degrees off); before, only a zero point of 1.15 degrees was taken. `robot.toml` has `ends`: where the metal of a joint ends it.
- Updates that go back by themselves when the new release does not work.
- A simulator that runs all of it on a laptop.
- A complete system for the Jetson Nano, made from files.
- A walking program, lidar program or recorder that hangs is started again by itself, the walking program after 10 seconds. The robot stops or stands on meanwhile.
- The recordings of the robot go on when the card is full: the oldest minutes go first, and pictures and videos leave room for the next ones.
- The robot takes a release from the page only when GitHub has built and signed it from this project. **Settings**, **Update** says from which repository and commit the software is.
- `deploy/side-load --unsigned` brings an own build over SSH. The robot calls it, for example, `1.3.0-own.3f2a91c0` and shows that it is not signed. Without `--unsigned`, `rospider_host add`, `host/install --release` and `card/build-system --release` refuse what has no right signature. For programs that speak to the web server as a page does: `Origin`, `UpdateStatus.origin`, `UpdateStatus.previous_origin`, `Newest.origin`.
- After going back, the page installs no release that is older than the newest signed one this robot had.
- An added release is kept until the next start; use it before.
- When the partition of the setup file is not found, nothing changes. Everything else on that partition is deleted at each start, as [its page](docs/how-to/setup-file.md) now says.
- The robot is switched off with its power switch, without a shutdown. [What a power cut can cost](docs/how-to/first-start.md#7-switch-it-off). On a Jetson Nano this needs a system built after 2026-12-31.
- A damaged calibration file no longer keeps the robot from moving; the system check names it. A wrong entry in it is not used, and named; **Set level** then leaves the file as it is.
- An assistant's permission to move the robot ends 3 seconds after the last page is hidden, also when that page stays open in the background.
- Somebody in your network without the password cannot use up the memory of the web server. A page or program that stands still gives its place back after 15 seconds.

Known limits:

- **One real robot has walked on the floor with it, for two minutes, on 2026-12-31:** ahead, back, to both sides and turning, on tiles, up to 0.15 m/s. Nearly all times and forces come from the simulator.
- **Never hold button K2 on the control board.** The board then moves the legs by itself. A stop, also one from button K1, is cleared on the page.
- Jetson Orin Nano and Raspberry Pi 5 were never tried. Linux on 64-bit ARM is not tested by the automatic checks.
- No release has been published yet, so the page finds no updates.
- A joint that is held while it swings by only a few degrees is not noticed.
- With a leg motor turned off, a foot that must stay down can still catch on the floor when the robot lies down after walking. It then stops with `joint_blocked`, except when heat or the battery is the reason.
- What else can go wrong: [SAFETY.md](SAFETY.md).
