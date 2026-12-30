# 8. C++20 for guard and camera, Python for the rest, TypeScript for the page

Status: accepted, 2026-12-29.

## Situation

Few languages for two people. The guard must keep time under load; walking code changes weekly; Python is a must.

## Decision

C++20 where time or a C library demands it; Python 3.12 to 3.14 elsewhere.

## Rejected

| Alternative | Why not |
|---|---|
| Everything in Python | Pauses and memory make the guard's promise harder to prove under full load |
| Rust for the guard | Well suited, but a further language for one program |
| Walking in C++ | The wire is the limit, not the processor: about 30 microseconds a round on a desktop |
| Page without a framework | Possible, but state, reconnection and accessibility would be written by hand |

## Consequences

The guard runs under memory checkers and random input in every build. The same rules for a plan exist in two languages, on purpose: the guard believes nobody. `tests/both_sides.json` holds examples that both are tested with.

## Look at it again when

More than 1 in 1,000 plans comes late on the Nano; then the motion library moves to C++ behind the same socket.
