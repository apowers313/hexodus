"""Give way to a person, and say why the robot does not walk."""

from rospider_client import ConnectionLost, ControlLost, HeldByOther, Refused, Robot, Stopped

with Robot() as robot:
    try:
        with robot.control("walker") as c:
            c.arm()
            c.stand()
            c.walk(forward=0.1, seconds=30)
    except HeldByOther as held:
        print("in control:", held.holder.name)
    except Stopped as stop:
        print("a person must clear this:", stop.reason)
    except ControlLost as lost:
        print("control ended:", lost.reason, lost.by and lost.by.name)
    except Refused as no:
        print("not now:", no.code)
    except ConnectionLost:
        print("no connection")
