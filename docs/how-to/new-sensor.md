# Add a new sensor

There are two ways. Take the first unless the sensor is to be part of this project.

| | You write | Who sees it |
|---|---|---|
| **For yourself** | a ROS program that reads the sensor and publishes a topic. [Start it with the robot](own-program.md) | ROS programs. Not the page, nor the Python package |
| **For the project** | a sensor program with the socket of all our sensors | page, Python, web interface, ROS and recordings, without further code when it gives a table of numbers |

This page is about the second way. The example measures the temperature of the room, with a made-up value in place of a device.

## 1. Write the program

A `SensorServer` answers everybody who asks. You give it the newest value and the time at which it was measured, and one function that turns a value into bytes. Save
this as `air.py`:

```python air.py
"""Air: the temperature of the room, once a second."""

import asyncio
import math
import struct

from hexodus.wire import clock
from hexodus_robot import paths
from hexodus.wire.messages.sensors import Column, Form, Part
from hexodus_robot.transport import SensorServer, notify


def measure() -> float:
    """Degrees Celsius. Your sensor is read here."""
    return 21.0 + math.sin(clock.now() / 60)


def render(degrees: float, kind: str, form: Form) -> tuple[Part, bytes]:
    data = struct.pack("<f", degrees)
    columns = [Column(name="degrees", type="f4")]
    return Part.model_validate({"kind": kind, "as": form, "bytes": len(data), "rows": 1, "columns": columns}), data


async def main() -> None:
    server = SensorServer[float](paths.sensor_socket("air.sock"), "base_link", {"air": ("table",)}, render)
    await server.start()
    notify("READY=1")  # tells systemd that the socket is open
    while True:
        server.publish(measure(), clock.now())
        await asyncio.sleep(0.5)


asyncio.run(main())
```

`air` is the *kind* of what the sensor gives, and `table` its form: rows with named columns. The types are written as in numpy; `f4` is a number of 4 bytes.
Pictures, scans and all other forms are in [section 11.6 of the architecture](../../ARCHITECTURE.md#116-sensors).

## 2. Tell the robot file

Every sensor is an entry in `robot.toml`. For a trial, copy the folder `robots/rospider`, and add at the end of the copied `robot.toml`:

```toml robot.toml
[[sensor]]
name = "air"
title = "Room air"
kinds = ["air"]
socket = "air.sock"
frame = "base_link"
rate = 2.0
```

`frame` is the link of `robot.urdf` where the sensor sits. Give a link of its own a box under `collision`, and the arm keeps off it; `rate` is how often it measures in a second.

## 3. Try it in the simulator

In the folder of this repository. git ignores `tmp/`.

```console
$ mkdir -p tmp
$ cp -r robots/rospider tmp/air-robot         # then add the lines above to tmp/air-robot/robot.toml
$ ~/hexodus/bin/python -m hexodus_robot.sim --robot tmp/air-robot/robot.toml
```

In a second terminal, paste the three `export` lines, and start the program with `~/hexodus/bin/python air.py`. The page now has an entry **Room air** at the side.
Programs read it by name:

```python read_air.py
import numpy as np
from hexodus import Robot

with Robot() as robot:
    item = robot.sensor("air").read("air", "table")
    degrees = np.frombuffer(item.data, "<f4")[0]
    print(f"{degrees:.1f} C, measured {robot.now() - item.taken:.1f} s ago")
```

## 4. Put it on the robot

These are changes in this repository, followed by a [new release](own-release.md) and `host/install`:

| File | Change |
|---|---|
| `src/hexodus_robot/air/__main__.py` | the program |
| `robots/<robot>/robot.toml` | the entry of step 2; then `python -m hexodus_robot.robotfile compile robots/<robot>/robot.toml` |
| `deploy/units/hexodus-air.service` | a copy of `hexodus-lidar.service` with the three names in it changed |
| `deploy/units/hexodus.target` | the new service in the list `Wants=` |
| `host/files/usr/lib/sysusers.d/hexodus.conf` | an account `hexodus-air` for the program |
| `host/files/usr/lib/tmpfiles.d/hexodus.conf` | its folder, `/run/hexodus/sensors/air` |
| `host/install` | the service in `OTHERS`, which gives it memory and processor cores; and in `DEVICE_OWNER` which account may open its serial port, if it has one |
| `boards/<board>/board.toml` | how much memory it may use |

`tools/check python` tests that robot file, units and accounts fit together. A device on the pins or on USB may need a rule of its own in `host/files/etc/udev/rules.d/`.
**Not tried:** nobody has added a third sensor to a real robot this way yet. Steps 1 to 3 are run by a test.
