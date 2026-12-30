# Decisions

Each file states one decision, what was rejected, and when to look at it again. An accepted record is never rewritten; a newer one replaces it.

- [1. The guard is a small program of its own, outside ROS](0001-guard-outside-ros.md)
- [2. Walking runs in its own program, and every plan carries a safe ending](0002-motion-separate-with-safe-ending.md)
- [3. One lease for the whole robot, kept by the guard, renewed by round numbers](0003-one-lease-kept-by-the-guard.md)
- [4. Stop holds, feet come down, and heat always wins](0004-what-stop-and-lie-down-do.md)
- [5. Programs on the robot talk over Unix stream sockets with one JSON object per line](0005-local-sockets-with-json-lines.md)
- [6. ROS 2 is offered completely, through one bridge, in a private network](0006-ros-2-through-one-bridge.md)
- [7. The board driver owns the timing of its wire](0007-driver-owns-the-wire-plan.md)
- [8. C++20 for guard and camera, Python for the rest, TypeScript for the page](0008-languages.md)
- [9. One read-only release, started by the host's systemd](0009-one-release-run-by-systemd.md)
- [10. The page is off until the setup file switches it on; then HTTPS with an own certificate and one password](0010-web-access.md)
- [11. Pictures are pulled one by one, as JPEG unless a program asks for raw](0011-pictures-jpeg-pull.md)
- [12. GPU code is a C library with a CPU version that is the reference](0012-compute-as-c-library.md)
- [13. One settings file for the owner; limits only get tighter](0013-one-settings-file-tighten-only.md)
- [14. The closed camera library runs in a program of its own](0014-camera-library-kept-apart.md)
- [15. The assistant comes in over SSH and moves only with permission](0015-assistant-over-ssh-with-permission.md)
- [16. The software never writes settings into servos](0016-no-servo-settings-written.md)
- [17. An update starts once on trial and returns by itself](0017-updates-with-a-trial-start.md)
- [18. We read the lidar ourselves](0018-own-lidar-reader.md)
- [19. One wish for the whole robot, and whoever sends a path steps through it](0019-one-wish-for-the-whole-robot.md)
- [20. The Nano's whole system is described by files and replaced as a whole](0020-the-card-described-by-files.md)
