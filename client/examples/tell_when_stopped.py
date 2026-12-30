"""Tell somebody what happens to the robot, above all when it stops. It runs until Ctrl-C and moves nothing."""

import contextlib
import time

from rospider_client import Robot

with Robot() as robot, contextlib.suppress(KeyboardInterrupt):
    wall = time.time() - robot.now()
    print("watching", robot.description.name, flush=True)
    for event in robot.events():
        print(time.ctime(event.taken + wall), event.what, event.reason, event.by and event.by.name, flush=True)
