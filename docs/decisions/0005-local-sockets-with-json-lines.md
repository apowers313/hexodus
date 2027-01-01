# 5. Programs on the robot talk over Unix stream sockets with one JSON object per line

Status: accepted, 2026-12-29. The messages for programs are public since [record 29](0029-one-library-in-the-middle.md).

## Situation

Few programs, small messages, 30 a second. Needed: the caller's identity, instant notice when a partner dies, no waiting, readable logs, and a way through SSH.

## Decision

Unix stream sockets in `/run/rospider/guard/`, one per kind of caller. One JSON object per line, at most 4 KiB to the guard and 64 KiB from it. All times are on the robot's never-jumping clock, and every message says what it reads now. One schema source. Pictures use the same request line, followed by raw bytes.

## Rejected

| Alternative | Why not |
|---|---|
| ROS topics between our own programs | No identity, no notice of death, and ROS in every program |
| Packet sockets that keep message borders (`SOCK_SEQPACKET`) | Nicer to read from, but SSH forwards stream connections only (read in OpenSSH's source, `misc.c` and `channels.c`), and the bridge on a laptop needs forwarding |
| gRPC or Protobuf | Generated code and a further dependency for a handful of messages |
| Shared memory for everything | Fast, but no identity and hard to look into |

## Consequences

JSON costs some processor time, expected to be a few percent of a core. The cap: guard, camera, lidar. A fourth kind of socket with our messages needs a new record; the assistant's socket carries MCP.

## Look at it again when

JSON takes more than 5 percent of a core on the Nano.
