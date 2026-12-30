# 3. One lease for the whole robot, kept by the guard, renewed by round numbers

Status: accepted, 2026-12-29.

## Situation

The robot has one owner, but several clients can be connected at once: the owner's laptop and desktop, a program, the assistant. Commands must never mix, a silent client must stop the robot, and commands delayed by a network must do nothing. Clocks of computers differ.

## Decision

The guard keeps one lease with a random name. Each wish carries that name and the newest round number its sender has seen. It is valid until 0.45 s after arrival, at most 0.5 s after that round. While the robot stands still, a message `keep` holds the lease for up to 5 minutes after the client's last command. Each door has its own socket; file permissions and the kernel say who is calling. In the web interface a lease belongs to one `live` connection, for which `web` has one connection to the guard. A page takes a free lease as part of standing up, of "Keep standing" and of clearing a stop, and may take it over from any other client after the robot has settled. Programs and the assistant never take it from another.

## Rejected

| Alternative | Why not |
|---|---|
| Lease in the web server, or a separate arbiter program | Two truths about who drives; ROS would go round it |
| Time stamps | Need equal clocks |
| A separate sign of life for motion | Can go on while commands are stuck. For a standing robot see section 10.1 of the architecture |
| Control taken by an HTTP request | Such a request has no lasting connection whose end could end the lease |
| One connection from `web` for all its clients | One flooding client would cut off all of them |
| One lease for legs and one for the limb | They share wire, battery and balance |
| `twist_mux` with priorities | Chooses by topic, does not know who is speaking |

## Consequences

Clients must listen to round numbers in order to drive. Everything that can lead to motion goes over the WebSocket `live`; HTTP keeps reading, settings and Stop. A network with more than about 0.4 s of delay cannot drive the robot, which is intended.

## Look at it again when

A program must move the limb while the owner walks the robot.
