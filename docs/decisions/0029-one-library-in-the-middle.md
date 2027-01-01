# 29. One library stands between all programs and the robot, and our own programs use it too

Status: built 2027-01-01 and tried in the simulator; the owner asked for it and has not yet agreed to each point, and it has not run on a robot. Changes [record 5](0005-local-sockets-with-json-lines.md), [record 10](0010-web-access.md) and [record 11](0011-pictures-jpeg-pull.md) in the points named below, together with [record 27](0027-programs-speak-to-the-safety-program.md).

## Situation

ROS bridge, web server, assistant's tools, recorder and Python library each had a connection of their own to the safety program. Movements were implemented twice, and sentences for errors, times and names of clients stood in up to four places, not always the same. Two robots made only for tests imitated the safety program and had to be changed with it.

## Decision

One Python library, `hexodus`, in three layers: what a program calls (`Robot`, and `hexodus.aio` to `await`), what joins the wishes (`moving.py`), and connections with their messages (`wire/`). Each of our programs takes the layer that it needs. The library knows none of them.

- It is shared code, not a shared process. Each program keeps its own connection and its own rights.
- The form to `await` is the only implementation; the one that waits hands its calls to it.
- While a call such as `walk()` waits, the library repeats its wish. Between calls only `keep` goes out.
- All checks stay in the safety program, in C++. The library checks only to give a better sentence earlier.
- Pydantic is a required package, because there is one set of message types.
- Programs on another computer stay. Their way through the web server is the one of the assistant's tools.

**One place for each fact:** sentences, reasons, serious warnings and names of clients in `codes.py`, from which C++ and the page get theirs; `FRESH_SECONDS` and `PERMISSION_SECONDS` beside the messages of the safety program; the least free space in `messages/http.py`. `tests/test_one_source.py` looks for a second one. The time after which a connection counts as lost stays two numbers on purpose: 2 s on the robot, 5 s from another computer, where a weak Wi-Fi may be silent for longer.

**Two reasons for a stop have new names:** `page_stop` for Stop on a page and `robot_button` for the button at the robot. Before they were `stop_button` and `button_k1`, and the first did not say which button. A stored old name is still understood.

**The tests of library, assistant and ROS use the safety program itself**, on the simulator without physics. What a real robot never does, such as a broken message, comes from a short script. Three imitations are left. The page's tests run in Node and in browsers; `tests/guard_answers.json` holds theirs to the real answers. The tests of the web server and of the walking program each have a small one that says what a test tells it to; beside them, the same programs are tested with the real one.

**The comparison of two releases is kept** (`tests/test_public.py`). Programs of others keep the library they were installed with while the robot is updated, so a name or message that changes by mistake breaks them without notice. The comparison takes seconds and needs no care between releases.

What changes in the older records:

| Record | Before | Now |
|---|---|---|
| 5 | The messages between our programs are internal | Those of `ros.sock`, of the sensors and `about.json` are public |
| 10 | A new program key ends the connections of the old one | Not those of programs on the robot, which need no key. Taking the account out of the groups shuts them out from their next start |
| 11 | The camera's socket is not offered to programs | The library reads it on the robot; programs elsewhere get pictures through the web server |

## Rejected

| Alternative | Why not |
|---|---|
| One process that all programs go through | Its crash or its delay would be everybody's; the safety program already is the one place where rights are decided |
| The library in C++ with a cover for Python | Everyone who uses it writes Python; the one program in C++ that matters does not use it |
| A second set of message types without Pydantic | Two sets drift apart; checking costs about the same as reading plain JSON |
| Dropping programs on another computer | It would save about 150 lines, which the assistant's tools need anyway |

## Consequences

The tests need the compiled safety program and take longer, because the robot really stands up and lies down. A walk from Python takes a little more of the processor than before; `docs/later.md` has the numbers and what to measure on the robot.

## Look at it again when

The library takes too much of the Nano's processor, or a program in another language wants to drive the robot.
