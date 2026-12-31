# What the robot's chimes mean, and how to change them

| You hear | The robot | What to do |
|---|---|---|
| a chord up | was switched on and is ready | |
| a slow chord down | lies down, because nobody needs it, or because its programs end | nothing, or take control within 2 seconds to keep it standing |
| two equal notes and a higher one | is about to move, for a program or the assistant | keep your hands away |
| two falling notes, twice | has a low battery; again every 5 minutes | charge it soon |
| four heavy steps down, perhaps more than once | has to lie down now: too hot, or the battery is empty | let it lie, then see what the page says |
| a fast, jagged up and down | has stopped by itself, for example at a blocked leg | look at the robot, then at the page |

What you order on a page is silent. If the robot was switched on and plays no chord, look at the page: it says what is wrong.

## Change one or turn it off

1. On the page: **Settings**, **Sounds**.
2. Switch a chime off, or choose another one. **Hear it here** plays it on your computer, **Hear it on the robot** on the robot.
3. Lay the robot down with its motors off and press **Restart programs**. Until then it plays the earlier chimes.

**Back to the original** brings back what the robot was delivered with.

If you turn off "It lies down to sleep", "It has to lie down now", "It is about to move" or "Something is wrong", the robot moves or stops
without a sound. It still waits as long before it moves.

## Your own notes

Choose **Own notes** and write one word for each note:

```
C7:0.21 G6:0.21 -:0.03 C6:0.42
```

- `C7:0.21` is the note C in octave 7 for 0.21 seconds. `F#6` and `Eb6` are half tones. `-:0.03` is a rest.
- Notes go from `G#2` to `D#8`.
- A note or rest lasts 0.03 to 0.99 seconds. The buzzer counts in steps of 0.03.
- At most 24 notes and rests. A chime must fit into the time before the movement: 0.5 seconds for "It is about to move", 2 for "It lies down
  to sleep" and "It has to lie down now", 3 for the others.

## In the settings file

The same can stand in `/etc/rospider/robot.toml`. What you set on the page counts more than this file.

```toml
[chimes]
ready = "C6:0.2 G6:0.4"
battery_low = "off"
```

The names are `ready`, `sleep`, `about_to_move`, `battery_low`, `must_lie_down` and `something_wrong`. `sounds = false`, above all tables,
silences all of them. A chime with a mistake never keeps the robot from moving: it plays the original, and the page names the line.
