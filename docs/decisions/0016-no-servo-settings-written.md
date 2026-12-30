# 16. The software never writes settings into servos

Status: accepted, 2026-12-29.

## Situation

A servo stores its number, offset and limits for good. A wrong number given to all servos at once makes them all answer together, and repairing that means taking the robot apart.

## Decision

The driver has no commands that write them. Zero points live in the calibration file, beside the offset read from each servo, so an exchanged servo is noticed.

## Rejected

| Alternative | Why not |
|---|---|
| Writing offsets into the servos, as is common | The software could no longer tell what is stored where |
| Storing narrow limits in the leg servos now | The true ranges are not measured. Afterward it is worth doing, by a separate tool: it would be the only barrier that works without the computer |

## Consequences

Exchanging a servo needs a separate tool while the robot software is stopped: the program in `rebuild/servo-setup.md` of the published ROSpider specification.

## Look at it again when

Joint ranges are measured, and the owner agrees.
