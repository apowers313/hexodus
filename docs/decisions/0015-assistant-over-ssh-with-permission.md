# 15. The assistant comes in over SSH and moves only with permission

Status: accepted, 2026-12-29.

## Situation

An assistant acts on its own judgment and can be misled by what it reads. It should be useful and harmless.

## Decision

MCP over the input and output of an SSH command. An account of its own, whose key can do nothing but join the session to a local socket. systemd starts the assistant server program behind it, once per connection, under another account and with the same limits as every program. The setup file names the key. A few tools; motion only while the owner allows it: for 10 minutes, on any signed-in page, 10 s at a time, after a sound. The permission ends on Stop, when a page takes control, when the robot has lain down, and 3 s after the last visible page is gone. No motion while nobody has the page open. When the time is over the assistant asks again.

## Rejected

| Alternative | Why not |
|---|---|
| MCP over HTTP | A further port and login |
| SSH starts the program itself | A forced command runs through the account's shell, which our accounts do not have, and the least trusted client would be the only program without systemd's limits |
| An ordinary SSH key | Would be a full shell |
| Asking before each movement | People stop reading after the third question; a time window is clearer |
| No motion at all | Safe, but gives up what makes it useful |

## Consequences

The assistant's computer needs SSH. An assistant that lives in a browser cannot connect.

## Look at it again when

Assistants without SSH matter to users.
