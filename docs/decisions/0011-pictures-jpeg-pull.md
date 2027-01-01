# 11. Pictures are pulled one by one, as JPEG unless a program asks for raw

Status: accepted, 2026-12-29. A program on the robot reads the camera's socket since [record 29](0029-one-library-in-the-middle.md).

## Situation

A slow viewer must delay nobody, and an unwatched camera should cost nothing.

## Decision

A reader asks for the next picture after the last one it got, and receives the newest. A request may name several kinds; all parts of the answer belong to one exposure. One JPEG serves all viewers. A program may ask for unaltered pictures, which `web` passes on without reading them. Pictures have a connection of their own.

## Rejected

| Alternative | Why not |
|---|---|
| H.264 over WebRTC | A quarter of the data or less and somewhat less delay, but another program, more ports and a hardware encoder for each board |
| Endless JPEG stream (MJPEG) | Cannot skip pictures for a slow viewer; trouble in Safari |
| Offering the camera's socket to the owner's programs as an interface | A second door and a second public protocol for the same data. Possible later behind the same Python calls, if the load in `web` is too high |
| Pushing with queues | Old pictures pile up |

## Consequences

About 0.4 MB/s per viewer at full rate; gray pictures without compression 2.6 MB/s (calculated). Fine in one room, poor on weak Wi-Fi.

## Look at it again when

Weak Wi-Fi is a common complaint, or there are several cameras.
