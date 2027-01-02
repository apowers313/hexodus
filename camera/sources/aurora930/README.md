# Depth camera Aurora 930

The camera needs a compiled library of its maker, Deptrum. It is not free software, so this project passes neither the
library nor its headers on. `rospider-camera` reaches it through an adapter, a small library with the plain C interface
`adapter.h`, which is compiled on the robot from `adapter.cpp`.

```sh
sudo camera/sources/aurora930/build LIBRARY_FOLDER /opt/rospider/camera
```

`LIBRARY_FOLDER` holds `include/deptrum/` and `lib/`. In the archive tried it is
`ext/deptrum-stream-aurora900-linux-aarch64-v1.1.19-18.04`.

| | |
|---|---|
| Version tried on a robot | library 1.1.19 for 64-bit ARM. Rates: [the Jetson Nano](../../../boards/jetson-nano/README.md) |
| Archive | `deptrum-ros-driver-aurora930-aarch64-0.2.1001-source.tar.gz`, from the [manufacturer's shared folder](https://drive.google.com/drive/folders/1rrcmmeSR_RMuhvtFnmy8zZQXzp5e3sA0) |
| SHA-256 of the archive | `0baa8ca2a595347aaa8041f871c8e85b6a74f2e78065b74e65e081825e2faaba` |

- Compile inside the release's file tree or with an older C++ library than the release has, never with a newer one.
- The script may run while the camera program does. The program takes the new files after a restart.
- The library needs `libgomp.so.1` in the release, and the right to open the USB device 3251:1930.
- Without the adapter `rospider-camera` runs and answers every request with `not_installed`.
- When the camera falls off its cable, the library says nothing. The program sees it in `/sys/bus/usb/devices` within
  0.2 s of the last picture and opens the camera again as soon as it is back. Seen on a robot (2026-12-31): the kernel
  needs 1 to 5 s to find the camera again, the library 1.5 s to start.
- The time of a picture is the moment when it reached the computer. Exposure, working out the depth and transfer lie
  before it; how long they take is not measured.
- Beside it the library gives two numbers, `rgb_exposure` and `capture_timestamp`. They are passed on as `library` in
  each answer, as they are: their units, and whether this camera fills them at all, are not known. An adapter compiled
  before this was added goes on working without them; compile it again to have them.
- The adapter asks for color and depth at 640 by 400, with depth laid over color and in millimeters. It changes nothing
  that is stored in the camera.
