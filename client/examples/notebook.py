"""A notebook, cell by cell. The robot may stand for up to 5 minutes between two cells.

On another computer than the robot, give the address: Robot("https://robot-7f3a.local:8443")."""

from rospider_client import Robot

# %% Connect. Running this cell again closes the earlier connection first
if "robot" in globals():
    globals()["robot"].close()
robot = Robot()
c = robot.control("notebook")

# %% Stand up
c.arm()
c.stand()

# %% Walk. The notebook's stop button ends this walk and keeps control
print(c.walk(forward=0.05, seconds=2))

# %% Finish
c.lie_down()
robot.close()
