# 6. ROS 2 is offered completely, through one bridge, in a private network

Status: accepted, 2026-12-29.

## Situation

ROS 2 is a must. A new release comes every year, transports open network ports, and nothing else should have to change.

## Decision

`ros-bridge` is the only place where ROS types meet ours. It runs in a network that holds nothing but loopback, or on a laptop through SSH. Standard message types, two own ones. All ROS programs together are one client. No service clears a stop.

## Rejected

| Alternative | Why not |
|---|---|
| ROS inside camera, web and motion | Four programs change with every ROS release |
| ROS on the robot's network with a firewall only | One wrong setting opens it; Zenoh's router listens on all addresses by default |
| DDS security (SROS 2) | Keys and policies for every node: upkeep for two people, and still no lease |
| Own message type for picture features | `PointCloud2` with named columns is read by existing tools |

## Consequences

One more copy of each picture for ROS subscribers. The bridge is Python first; its picture part becomes C++ if it needs more than half a core.

## Look at it again when

Most users turn out to be ROS users who need raw pictures all the time.
