# 1. The guard is a small program of its own, outside ROS

Status: accepted, 2026-12-29.

## Situation

One program must hold the limits, the lease and the watch over heat and battery, and no client may go round it. ROS 2 is a must for users, and `ros2_control` is its standard motion loop.

## Decision

The guard is a plain C++ program without ROS and without network. It alone opens the control board's port. ROS programs reach it through a bridge.

## Rejected

| Alternative | Why not |
|---|---|
| `ros2_control` with our own hardware plug-in | It removed older methods inside the life of the Lyrical release (merged 2026-10-07, listed as breaking under 6.12.0 in https://github.com/ros-controls/ros2_control/blob/master/hardware_interface/CHANGELOG.rst; known from the project's research, not opened again), so a routine package update can force a rewrite of the program that keeps the servos safe. It also expects fresh feedback from all joints each round, which this servo wire cannot give |
| Guard as a ROS node | Any program in the ROS network can publish on any topic, and a topic does not say who did. ROS start-up, threads and memory would sit in the safety program |
| Safety inside the control board's firmware | The real cure for a dead computer, but another skill and another project. The published firmware also differs from what is on the board |

## Consequences

No tuning tools of `ros2_control`. The bridge must be complete. A new ROS release does not touch the guard.

## Look at it again when

The robot gets joints with fast feedback, or board firmware with a time limit exists.
