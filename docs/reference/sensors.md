# Sensors, display, lights and buttons

What the ROSpider has, and where to read or use it. The same value has the same name and unit everywhere; angles are radians
for programs and degrees on the website. "--" means: not there, and the last table says why.

## What the robot measures

| What | Page | Web interface | Python | ROS 2 | Assistant | Own gait |
|---|---|---|---|---|---|---|
| Tilt of the body: roll, pitch | Home, Sensors | `state.tilt` | `State.tilt` | `imu/data`, as an orientation without heading | `get_state` | -- |
| Turn rates and acceleration, about 114 samples a second | Sensors, the newest | `state.imu` | `State.imu` | `imu/data_raw` | -- | `Observation.imu` |
| Battery: charge in percent, about | bar, Home, Sensors | `state.battery.charge` | `State.battery.charge` | `battery_state`, `percentage`, from 0 to 1 as ROS counts | `get_state` | -- |
| Battery: volts | bar, a click; Sensors | `state.battery.voltage`; `judged`: mean of 10 s | `State.battery.voltage` | `battery_state`, `voltage` | `get_state` | -- |
| Each servo: angle | Servos | `state.measured` | `State.joints.measured` | `joint_states` | -- | `Observation.measured` |
| Each servo: temperature, volts | Servos; the temperatures of all on Home as colors | `state.temperature`, `state.voltage` | `State.joints` | `diagnostics` | warnings only | -- |
| Lidar | Lidar, Home | sensor `scan` | `Robot.lidar` | `scan` | `look_around` | -- |
| Camera: color, gray, depth, features | Camera, Home | sensor `camera` | `Robot.camera` | `camera/...` | `take_picture`, color | -- |
| Wi-Fi: name, dBm, bars from 1 to 4 | bar, a click; Sensors | `GET computer`, `network` | `Robot.computer()` | -- | -- | -- |
| Computer: temperature, load, memory, storage | Sensors | `GET computer` | `Robot.computer()` | `diagnostics`, `computer`, without storage | `get_meters` | -- |
| All meters of computer, sensors and programs, for finding a fault | Sensors | `GET meters` | `Robot.meters()` | `diagnostics`, `computer`: without card and network | `get_meters` | -- |
| Gamepad of the kit. Shown, never obeyed | Sensors, while it is on | `state.gamepad` | -- | `joy` | -- | -- |

## What shows, sounds or is pressed

| What | Who uses it |
|---|---|
| Small display (OLED), line 1 | the safety program: what the robot does |
| line 2 | name and address in turn. A text of yours: on the website under **Settings**, **Robot**, `POST display`, or `Robot.display()` |
| line 3 | the control board itself: volts of the battery |
| Buzzer | the safety program only: before it moves by itself, and when it needs somebody |
| Button K1 on the control board | Stop. The page, `state.last_stop` and `control_state` tell that it was this button |
| Button K2 on the control board | **Never hold it.** The board then moves the legs by itself |
| Buttons RST and BOOT on the control board | the board itself. RST restarts it, and meanwhile no servo is commanded: not while the robot stands |
| Buttons KEY1 and KEY2, and the light, on the board beside the computer | nobody |
| Lights LED1 to LED3 on the control board | nobody |
| Lights of servos, power and charger | the parts themselves |
| Microphone and loudspeaker of the kit | not connected |

## How the charge is worked out

There is no counter for the current, so the charge comes from the voltage, at one place: the safety program. It adds what the
present load is known to take away, follows with a time constant of 120 s, and looks the result up in a table of the robot file
(`charge` and `drop` under `[power.lipo-3s]` in [robot.toml](../../robots/rospider/robot.toml)).

- **A warning** comes below 10 percent, or what `battery_warning` in the settings says, and ends 5 points above that.
- **0 percent** is where the robot has lain down for its battery and does not stand up before it is charged. Until then the least is 1.
- **It is not known** in the first 10 s, with the servo supply off, and on a supply that is no battery.
- **It is about right, not exact.** The table is the middle of a published measurement and a table of the trade, not measured on this
  pack, and the board may read up to half a volt wrong. Near 11.4 V, 0.1 V is about 10 percent.
- Played over the recordings of one robot, it never moved by more than 5 percent within a minute while the robot stood up and walked.

## How strong the Wi-Fi is

The Wi-Fi card says with how many dBm it receives the access point. Nearer to 0 is stronger. 4 (strong) from -60 on, 3 (good) from -67,
2 (fair) from -75, else 1 (weak). These limits are rules of thumb, not measured on this robot. The page asks every 2 s.
The signal mark beside it in the bar is something else: how long a message takes from this page to the robot and back.

## What is left out, and why

| What | Why |
|---|---|
| Load or current of a servo | These servos do not tell it |
| Current of the battery, touch of the feet, compass | The robot has no such sensor |
| Wi-Fi in ROS | The ROS programs live in a network of their own that sees no Wi-Fi. Ask `GET computer` |
| Name of the Wi-Fi for the assistant | It is private |
| Battery, tilt and cameras in an own gait | A gait may not wait for them. Run a program beside it |
| Gamepad in Python | Nobody has asked for it |
| Buttons K2, KEY1, KEY2 as inputs | K2 is dangerous; the others have no task yet |
| Buzzer and lights for programs | A sound of the robot is a warning. It must not mean anything else |
| Speed of the fan | It always reads 0, also when the fan is driven |
