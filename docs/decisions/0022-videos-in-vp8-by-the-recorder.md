# 22. The recorder makes videos, in VP8

Status: accepted, 2026-12-31. Record 0011 stays as it is: live pictures are still single JPEGs.

## Situation

The owner wants to record videos and to find pictures and videos on the robot, not in one browser. A video must go on when the page is closed, survive a power cut, and play in Chrome, Firefox and Safari without another program. The Nano walks at the same time, and no driver for its video encoder may be assumed: the system has a kernel of its own.

## Decision

The recorder keeps pictures and videos, because its account may write to the card already. `web` asks it over a socket and only reads the files. A small C++ program, `rospider-video`, turns the camera's JPEG pictures into VP8 with `libvpx`; the recorder writes them into a WebM file in portions of 2 s, each of which can be played alone. The program has one thread, the lowest priority, and rests as long as it works, so it never takes more than half of a core.

## Rejected

| Alternative | Why not |
|---|---|
| H.264 with x264 or OpenH264 | plays everywhere, but x264 has a license (GPL) that would extend to the program, and H.264 is covered by patents. Both packages come from the part of Ubuntu that its security team does not promise to maintain. A browser built without H.264 cannot play it |
| The camera's JPEG pictures one after the other in a file | costs nothing to make, but no browser plays it, and it is about three times as large |
| VP9 or AV1 | smaller files, but several times the work of VP8 for each picture |
| `ffmpeg` | brings a hundred libraries for one conversion |
| The encoder of the Nano | needs NVIDIA's driver, which this kernel does not have |
| Recording in the browser | ends with the page or the Wi-Fi |
| In the web program | it may not write such files, and its work must never delay a wish or a Stop |
| In the camera program | it runs with the maker's closed library and may not write to the card |

## Consequences

`libvpx` (BSD license, from Ubuntu's `main`) is linked into one program of the release. QuickTime on a Mac does not open WebM files; Safari and VLC do. A video has as many pictures a second as camera and computer manage, 15 at most. The cost on the Nano is calculated, not measured: see section 8.4 of the architecture.

## Look at it again when

A measurement on the Nano shows fewer than 5 pictures a second, or walking gets worse while a video is recorded, or a driver for the board's encoder exists in the open kernel.
