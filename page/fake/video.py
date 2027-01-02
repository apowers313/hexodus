"""Makes page/fake/video.webm, the video that the fake robot has: a square that moves for 3 seconds.
In the root: tools/dev python page/fake/video.py. Needs hexodus-video: tools/check cpp."""

import io
import struct
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from hexodus_robot import paths
from hexodus_robot.recorder import webm

SIZE = (160, 100)
program = paths.video_program()
assert program
asked = b""
for n in range(30):
    picture = Image.new("RGB", SIZE, (40, 90, 110))
    ImageDraw.Draw(picture).rectangle((n * 4, 35, n * 4 + 30, 65), fill=(240, 240, 240))
    jpeg = io.BytesIO()
    picture.save(jpeg, "JPEG", quality=85, subsampling="4:2:0")
    asked += (b"-" if n % 20 else b"k") + struct.pack("<II", n * 100, jpeg.tell()) + jpeg.getvalue()
said = io.BytesIO(subprocess.run([program], input=asked, capture_output=True, check=True).stdout)
made = [webm.Picture(n * 100, said.read(struct.unpack("<I", said.read(4))[0])) for n in range(30)]
path = Path(__file__).with_suffix(".webm")
path.write_bytes(webm.head(*SIZE) + webm.cluster(made[:20]) + webm.cluster(made[20:]))
print(webm.complete(path), "s", path.stat().st_size, "bytes")
