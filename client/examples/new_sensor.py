"""Read a sensor by its name and kind. So you read one that this package has no class for.

The lidar stands in here, because every ROSpider has one. For yours, put its name and kind, which the first line
prints, in place of the two words "scan". The bytes are described in item.info.
"""

import numpy as np

from rospider_client import Robot

with Robot() as robot:
    print(dict(robot.description.sensors))
    item = robot.sensor("scan").read("scan")
    print(item.info)
    print(np.frombuffer(item.data, np.float32)[:10])
