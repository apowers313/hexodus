# Read the recordings of the robot

The robot keeps what its safety program said while a servo held, and one minute more: state 30 times a second, every scan, and events always. Pictures are not among them: [record everything](#record-everything) for those. The pictures and videos that you take yourself are on the website, under **Media**; they lie in the folder `media/` beside the recordings.

**Where they are.** In `/var/lib/hexodus/recordings/` on the robot, one file a minute, the oldest go first. `faults/` holds the ten minutes before each of the last five faults. Every account of the robot may read them. Copy them over SSH, for example `scp -r ROBOT:/var/lib/hexodus/recordings .` The newest file is still being written, and most programs refuse it until its minute is over.

**Look at them.** They are MCAP files. Open one in Lichtblick or Foxglove: scans are drawn, all numbers can be plotted.

**Try it without a robot.** Start the simulator with `--folder tmp/robot`, and its recordings lie in `tmp/robot/var/recordings/`.

**Read them in a program.** `pip install mcap`; the Python of the simulator has it already. Save this as `read.py`, and start it with the name of a file, `python read.py FILE.mcap`:

```python
import json, sys, time
from mcap.reader import make_reader

joints = []
for _, channel, message in make_reader(open(sys.argv[1], "rb")).iter_messages():
    said = json.loads(message.data)
    if channel.topic == "/hello":
        joints = said["joints"]
    elif channel.topic == "/state":
        day = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(message.log_time / 1e9))
        print(day, said["status"], dict(zip(joints, said["measured"])))
```

| Topic | Holds |
|---|---|
| `/hello` | First in every file: `joints`, the order of all lists with one value a joint; `round_seconds`; `release` |
| `/state` | `status`, `measured`, `commanded`, `temperature`, `battery`, `tilt`, `moved` and more |
| `/event` | `what` happened, `by` whom, `reason`, `part` |
| `/scan` | One turn of the lidar, `foxglove.LaserScan`. The topic has the name of the sensor |

- Angles are radians, lengths meters, temperatures degrees Celsius. `null` stands for "no value".
- `now` and `taken` are seconds on the robot's own clock, which starts anew with the computer. The time of a message in the file is the time of day in UTC. The metadata `clock` holds the difference, `offset`. When the robot had no network, the time of day may be wrong; the number at the start of a file's name always gives the order.
- The metadata `hexodus` holds `format`, now `1`. In recordings from before the rename its name is `rospider`, and the pictures have the schema `rospider.SensorItem`. New fields may come without a new number, so ignore what you do not know. All fields stand in [contracts/recording.json](../../contracts/recording.json), all codes with their sentences in [contracts/errors.json](../../contracts/errors.json).

## Record everything

One file with all that the robot sees, feels and does, on one clock, also while the motors are off or the control board is silent: color pictures, depth, lidar, motion sensor, every servo with its asked and measured angle and its temperature, the battery, orders and events.

**It shows your home and who is in it.** It stays on the robot until somebody deletes it. Only who has signed in, or has an application key, can download it. While it runs, every screen of the website says so at the top.

- **Website:** **Media**, **Record everything**; also on **Home** behind the three dots, beside the length of a video. The same button stops it.
- **Python:** `name = robot.record_everything()`, `robot.end_recording()`, `robot.download(name, "walk.mcap")`.
- **HTTP:** `POST /api/v1/recording`, `POST /api/v1/recording/end`, not with the assistant's key; `GET /api/v1/recording` says how long, how large, and how many pictures were missed.

It ends after 30 minutes at the latest, or when the card is nearly full. Count on about 1.5 MB a second: 90 MB a minute, 2.7 GB in half an hour (calculated from the sizes of real pictures). A card with little space ends it earlier, and the website says why.

The file has the topics above and these:

| Topic | Holds |
|---|---|
| `/camera` | What the camera program said of each picture: `number`, `taken`, `lens`, `library` |
| `/camera/color` | `sensor_msgs/msg/CompressedImage`: the JPEG as the camera gave it |
| `/camera/depth` | `sensor_msgs/msg/Image`, `16UC1`: millimeters, nothing lost, 0 is "no value" |

**Which time is which.** The time of a message is when its content was `taken`, put on the time of day with one fixed difference for the whole file, `offset` in the metadata `clock`. For a picture, `taken` is when it had **come to the computer**, not when it was exposed: how much earlier that was has not been measured. `library` holds what the camera's own library says, `rgb_exposure` and `capture_timestamp`, unchanged and with units that are not known; it is left out when the library says nothing. A gap in `number` is a picture that was not recorded.

## Play a recording as if it were the robot

On your computer, in the folder of this project:

```sh
tools/dev python -m hexodus_robot.replay walk.mcap
```

It prints an address with a password for the browser, and the two settings for a Python program. The website then shows the recorded robot as it shows a live one: pictures, map, model, servos, events. At its foot are **Pause** and the place in the recording. Your own program sees `robot.states()`, `robot.camera` and `robot.lidar` as it would with the robot; `robot.replay(paused=True)` and `robot.replay(at=42)` stop it and send it elsewhere.

- Nothing can be steered: every order is refused with the code `replay`.
- All times are moved to now, so that programs which watch the age of what they get go on working. `robot.replay().time` is the time of day that is played.
- The load and temperature of the robot's computer are not in a recording; the website shows none.
- The small recordings of one minute can be played too, without pictures.
