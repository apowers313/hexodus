# 7. The board driver owns the timing of its wire

Status: accepted, 2026-12-29.

## Situation

The servo wire is the slowest part. What fits into a round depends on the control board, which may be exchanged.

## Decision

The interface is `begin_round(targets, move_time, wanted readings)`. Which readings fit, their order, and holding back moves while the board is behind, are the driver's business. The driver also reports a servo supply that is off; a short gap in the motion data, which may be a short loss of that supply, is judged by the guard's core. Joints are of kind `position` or `velocity`; the second is reserved.

## Rejected

| Alternative | Why not |
|---|---|
| Wire plan in the guard, driver only sends packets | A board that reads all joints at once would change the guard |
| Position only | A wheel cannot hold its last target; adding it later would break the interface |
| Driver plug-ins loaded at run time | No second driver exists; it is compiled in |

## Consequences

The simulated board must exist once per control board, because it speaks packets. That is what lets the real driver run in tests.

## Look at it again when

A second control board has been added. Then these facts of the ROSpider's board move out of the general code too: `kMotionGone` and `kMotionLate` and the name of the button K1 in `guard/core/core.cpp`, and the limits of the buzzer in `guard/drivers/driver.hpp`.
