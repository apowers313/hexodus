# 13. One settings file for the owner; limits only get tighter

Status: accepted, 2026-12-29.

## Situation

Settings must be proper, checked and explained. No way may lead round a limit.

## Decision

One Pydantic model. Layers: defaults, board, robot, calibration, owner, secrets apart. TOML, because Python reads it without a further package. Limits are checked twice, by Python and by the guard, against values built into the release. The file is read at start. One with a mistake is refused as a whole, the last good settings stay in use, and the robot does not move until it is corrected: it may hold a tightened limit.

The range of a joint that the robot stores by itself only gets tighter too ([record 28](0028-the-robot-measures-its-joints-and-stores-what-two-ends-prove.md)). A zero point is no limit: it moves what an angle means, by one tooth at most for a knee and by 0.02 rad for the rest.

## Rejected

| Alternative | Why not |
|---|---|
| ROS parameters | Any ROS program could change them; useless without ROS |
| YAML | Fewer surprises in TOML, for example with `no` and `on` |
| Environment variables | No types, no explanation, and they leak into logs |
| Refusing to run after a mistake | A typing error would take the robot away until somebody reads a log |
| Editing in the page in the first release | Comfortable, but another way to be wrong. Later. Since 2026-12-31 the page sets one value that limits nothing: below which charge the robot warns |

## Consequences

A new kind of limit must be written in two languages. A limit that was tightened with a mistake in the file is not in force; page and system log say so. The setup file on the card is separate (record [0010](0010-web-access.md)), because it holds passwords and is read by the administrator only.

## Look at it again when

No occasion is foreseen.
