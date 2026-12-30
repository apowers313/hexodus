# Laptop or test server

**Status: used for every test of the project** (Linux on x86-64). Linux on arm64 is built and not tested.

There is no host to set up: guard, page, motion and simulator run from the Python package, without a container and without ROS. See the README at the top of this repository. `deploy/build-release --board laptop` makes a release for this type of computer; it serves to test the build, and as a file tree with ROS 2.
