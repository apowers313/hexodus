# 2. Walking runs in its own program, and every plan carries a safe ending

Status: accepted, 2026-12-29.

## Situation

Walking code changes weekly. If it hangs or uses up memory, the heat watch must go on, and feet in the air must still come down. A robot left on three legs overheats.

## Decision

`motion` is a separate program. Each round it sends two targets and an ending of 2 to 5 way points, at most 0.9 s long, that leads to rest on all feet. The guard checks the whole plan and plays the ending when plans stop coming. What the rest of the stack relies on is a Python class, `Body`; our motion program loads it, also when it is an owner's own gait.

## Rejected

| Alternative | Why not |
|---|---|
| Walking inside the guard | One endless loop ends the heat watch |
| Guard freezes all joints when walking code fails | May leave three feet in the air |
| Guard works out itself where the feet go | Brings legs and gaits into the program that should rarely change; another robot would then change it |
| The socket as the contract for own gaits | Every gait author would write timing, memory locking and message format again |
| Guard checks that no foot is in the air | The guard does not know feet, and the simple form refuses a tilted body: 10 degrees over 0.24 m put feet 42 mm apart in height with all of them down (calculated) |
| Ending with one point per round, about 30 points | Ten times the data and checking, no benefit: joints move in straight lines between few points |

## Consequences

Every gait must be able to come to rest within 0.9 s at any moment. That suits slow walkers and excludes running robots. The guard cannot judge balance or whether feet are down; motion must, and is tested for it.

## Look at it again when

A robot needs balance from live feedback.
