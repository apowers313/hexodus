# Read the recordings of the robot

The robot keeps what its safety program said while a servo held, and one minute more: state 30 times a second, every scan, and events always. Pictures are not among them. The pictures and videos that you take yourself are on the website, under **Media**; they lie in the folder `media/` beside the recordings.

**Where they are.** In `/var/lib/rospider/recordings/` on the robot, one file a minute, the oldest go first. `faults/` holds the ten minutes before each of the last five faults. Every account of the robot may read them. Copy them over SSH, for example `scp -r ROBOT:/var/lib/rospider/recordings .` The newest file is still being written, and most programs refuse it until its minute is over.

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
- The metadata `rospider` holds `format`, now `1`. New fields may come without a new number, so ignore what you do not know. All fields stand in [contracts/recording.json](../../contracts/recording.json), all codes with their sentences in [contracts/errors.json](../../contracts/errors.json).
