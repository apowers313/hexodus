# 19. One wish for the whole robot, and whoever sends a path steps through it

Status: accepted, 2026-12-30.

## Situation

Page, Python and ROS offer walking, body height and tilt, limb, gripper and timed joint paths. Silence must stop all of them. Programs want to walk and move the limb at once, and some want to control joints in a loop.

## Decision

One message carries body speed, pose, limb and gripper joints, and the time in which the joints reach their targets. Every part is optional: a missing speed is zero, a missing pose or joint keeps the target it has had since arming. A path is never sent as a whole. The sender steps through it, 10 to 30 times a second.

Python has three levels on this: calls that wait until done, one streaming call `drive`, and an own gait inside `motion` for all joints. Leg joints cannot stand in a wish; a field in the robot file, `direct`, says which joints can.

## Rejected

| Alternative | Why not |
|---|---|
| A path stored in motion, guard or web | It needs identity, progress, cancel and memory, and it would go on after the client had died |
| A separate call or message for joints | Both are the same wish; two would raise the question which one replaces the other |
| Leg joints streamed from ordinary programs | Motion would have to find a balanced way to rest from any leg position a program had reached, and the guard does not check balance. An own gait serves this use |

## Consequences

A path from a ROS action goes on after the program behind it has died, because ROS does not tell the bridge; it runs to its end unless canceled or stopped. A path over a slow network ends when the network does.

## Look at it again when

Somebody needs leg joints from an ordinary program and an own gait does not serve.
