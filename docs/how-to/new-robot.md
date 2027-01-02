# Use another robot

A robot is described by two files, not by code: `robot.toml` (joints, limits, how it stands up and lies down, sensors) and `robot.urdf`
(its shape, in the format that ROS uses too). This is enough when its control board speaks the protocol of the ROSpider's.

**No second real robot has been tried.** The project tests this with a made-up one,
[tests/robots/small](../../tests/robots/small/robot.toml): four legs with two joints each, and nothing else.

## 1. Begin with a robot that works

```console
$ mkdir -p tmp
$ cp -r tests/robots/small tmp/my-robot
$ ~/hexodus/bin/python -m hexodus_robot.sim --robot tmp/my-robot/robot.toml
```

Open the page. This robot stands up and lies down. It cannot walk, because its file names no gait.

## 2. Make it yours, one part at a time

After each change:

```console
$ ~/hexodus/bin/python -m hexodus_robot.robotfile check tmp/my-robot/robot.toml
tmp/my-robot/robot.toml, line 13: joint[1].speed is missing
tmp/my-robot/robot.toml, line 20: joint[1].spead is not a known name
```

Here somebody wrote `spead` for `speed`. It says nothing when all is well. Take the parts in this order:

1. **Joints**: `[[joint]]` with the number of the servo, its direction, and limits in radians. Begin with narrow limits.
2. **The drawing**: `robot.urdf` with the same names of joints. The page draws its boxes, cylinders and spheres; of a link that has only a file with a drawing
   (`mesh`) it shows the shapes under `collision`. If joints are `direct`, as those of an arm, the safety program keeps them off
   the rest of the robot with the boxes, cylinders and spheres under `collision`. A mesh there counts as nothing.
   To show every part as it looks, put a `model.json` beside it; `robots/rospider/make_model.py` writes that of the ROSpider and says what is in it.
3. **`pose_list.stand` and `pose_list.lie_down`**: poses one after the other. The safety program plays them itself, so the robot can
   lie down without a gait. With `[[leg]]` entries it also lets the feet step to where the first pose of `lie_down` has them; without, it draws them in over the floor.
4. **`[power]`**: at which voltages it refuses to walk and lies down. This protects the battery. Take the numbers from its data sheet. With `charge` (volts at rest and percent) and `drop` (volts lost under load) it also tells how full the battery is and warns when it gets low; both may be left out.
5. **Sensors**, if it has any: [a new sensor](new-sensor.md).

[robots/rospider/robot.toml](../../robots/rospider/robot.toml) shows every entry in use, and
[section 11.2 of the architecture](../../ARCHITECTURE.md#112-robot-description) explains them.

## 3. Put it into the project

Move the folder to `robots/`, and write the file for the safety program, which reads JSON:

```sh
tools/dev python -m hexodus_robot.robotfile compile robots/my-robot/robot.toml
```

## 4. Let it walk

With three joints a leg, describe each leg with `[[leg]]`, add the limits of the body, and write `motion = "legged"`. Our gait was written for six
legs. Any other robot needs [its own gait](../tutorials/own-gait.md). In both cases ask whether it may walk:

```console
$ tools/dev python -m hexodus_robot.motion.check legged --robot my-robot
```

## 5. The real one

[Build a release](own-release.md) and run `host/install` with `--robot my-robot`. Then begin [on a stand](first-start.md).

## Another control board

It needs a driver in C++ beside [guard/drivers/rospider_board](../../guard/drivers). That is part of the safety program: it must know
when a command arrived, and stop at once. [Section 11.1](../../ARCHITECTURE.md#111-device-driver-between-limiter-and-control-board) says what it must do.
