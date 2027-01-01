# 27. A program on the robot speaks to the safety program itself, without web server and key

Status: built 2027-01-01 and tried in the simulator; the owner has not yet agreed to it, and it has not run on a robot. Changes [record 10](0010-web-access.md) in one point and uses what [record 11](0011-pictures-jpeg-pull.md) kept in reserve.

## Situation

The Python library went through the web server also on the robot. So an owner's program stopped when the web server did, and needed a key that protects against nobody there. ROS programs never had this detour.

## Decision

Without an address, `Robot()` opens the robot's own sockets: `ros.sock`, which already allowed what a program may do, and those of camera and lidar. What the robot is, it reads from `about.json`. Two groups of the system give the right, `rospider-ros` and `rospider-sensors`; only an administrator puts an account into them. In `hello` the program says that it is one, so that the page does not take it for ROS, and at most 12 of the 16 places are for programs.

With an address, and always for the assistant, the way leads through the web server as before: the assistant's permission is a question on the owner's pages, which only the web server can ask. Programs on another computer stay; their way is the one the assistant needs anyway.

Pictures and videos kept on the robot, meters, computer and display belong to the web server and keep the key.

All rules stay in the safety program. It does not trust the library, and checks a program that comes here like one that comes through the web server.

## Rejected

| Alternative | Why not |
|---|---|
| A socket of its own for programs | The rights are those of the bridge; one more door to guard |
| To fall back to the web server when the sockets cannot be opened | Two ways that are taken by chance are hard to understand. The error says which groups are missing |
| To ask the kernel who calls, in place of the key for the album | Through an SSH tunnel every program of the owner's laptop looks like the owner |

## Consequences

A new program key no longer shuts out a program on the robot; taking its account out of the groups does, from its next start. An owner's program keeps the library it was installed with while the robot is updated, so the messages of `ros.sock`, those of the sensors and `about.json` are public now, and `tests/test_public.py` compares them.

## Look at it again when

Programs of somebody else than the owner run on the robot.
