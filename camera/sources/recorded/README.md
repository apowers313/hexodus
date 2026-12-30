# Recorded pictures

`rospider-camera --source recorded --path FOLDER` plays sets of pictures from a folder, again and again, as if a camera
sent them. `client/examples/record_pictures.py` writes such a folder with the Python client.

```text
recording.json    {"format":1,"rate":10.0,"lens":{"fx":450.0,"fy":450.0,"cx":320.0,"cy":200.0,"distortion":[0,0,0,0,0]}}
000001.jpg        the color picture, as the robot sent it: a JPEG with 4:2:0 color, width and height even
000001.depth      the depth picture of the same exposure, as the robot sent it with the form "raw": 16 bits a pixel,
                  little endian, millimeters, 0 for "no value"; as wide and high as the color picture
000002.jpg        ...
```

- Sets are played in the order of their names. A `.jpg` without its `.depth` is an error, and so is a depth picture of
  another size. The names may be anything that sorts.
- `rate` is the number of sets a second, above 0 and at most 60.
- `lens` is that of the color picture, as the first answer on a sensor connection gives it. The depth picture has the same
  one without `distortion`.
- The brightness (`gray`) of a recording is that of the JPEG. It differs a little from what the camera delivered.
