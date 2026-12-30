# The simulated robot

`python -m rospider_os.sim` starts a whole robot on a laptop: the real guard, walking program, web program, lidar program,
recorder and camera program, and in place of the hardware a simulated control board, lidar, camera and body.
Everything lives in a folder of its own and listens on loopback only.

## The simulated camera: format for `rospider-camera --source simulated`

The simulator listens on the Unix stream socket **`camera-sim.sock` in the folder given with `--run`**. It plays the part of
the camera library.

- **Connected means started.** From the connection on, the simulator sends one set about ten times a second, without being
  asked. Closing the connection means "stop": the simulator draws nothing while nobody is connected. One reader at a time.
- **No socket, a refused connection or an end of file means "no camera"**: answer requests with `sensor_missing` and try
  again every second or so. The fault `camera-missing` does this.
- A slow reader gets fewer sets, never old ones.

One set is one line of JSON (at most 1 KiB, ending in a line feed), followed directly by the bytes of the color picture
and then by those of the depth picture:

```json
{"taken":5123.881,"width":640,"height":400,"color":384000,"depth":512000,"lens":{"fx":422.0,"fy":423.0,"cx":319.5,"cy":199.5,"distortion":[0.0,0.0,0.0,0.0,0.0]}}
```

| Field | Meaning |
|---|---|
| `taken` | seconds on the robot's never-jumping clock (`CLOCK_MONOTONIC`) |
| `width`, `height` | of both pictures, which show the same view. Both are even |
| `color` | number of bytes, always `width * height * 3 / 2`. **NV12**, as the ROSpider's camera delivers it: `height` rows of brightness (Y), then `height / 2` rows of alternating Cb and Cr. Values cover the full range 0 to 255 with the BT.601 factors, as in JPEG |
| `depth` | number of bytes, always `width * height * 2`: unsigned 16 bits, little endian, millimeters along the axis of the camera; 0 is "no value" |
| `lens` | the same for both pictures, as `lens` in section 11.6 |

A reader ignores fields it does not know.
