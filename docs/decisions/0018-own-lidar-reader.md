# 18. We read the lidar ourselves

Status: accepted, 2026-12-29.

## Situation

The lidar sends 47-byte packets that are fully documented. Its line is 86 percent full.

## Decision

An own reader of about 200 lines, with recorded bytes as test.

## Rejected

| Alternative | Why not |
|---|---|
| `ldlidar_stl_ros2` and `ldrobot-lidar-ros2` | ROS nodes, not in the Lyrical package index under a `ldlidar` name, little maintained; page and Python client would not see the scan without ROS |

## Consequences

Another lidar means another reader, unless it has a ROS driver and only ROS programs need it.

## Look at it again when

A lidar with a complicated protocol is used.
